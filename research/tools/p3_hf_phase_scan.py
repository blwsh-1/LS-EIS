# -*- coding: utf-8 -*-
"""P3：hf_phase 阈值（6/8/10/12°）扫描 + 软证据量化（只读，不改生产）。

语料（全为只读）：
  - 140 条合成谱：research/synth_bank/synth_140_20261220.jsonl（真值标签 K1L）
  - 22 条真实谱：new_models_regress.load_real22()（2EMC1-1 系列为已知感抗）
  - 80 条扩充真实谱：route_auto_real_ext_p9_8deg.json（2E/3E/AZ31）

标签口径（两种都算，报告中以「anyL」为主）：
  - label_series: 最终选中 V-K*-ZARC-L（串联 L 模型）
  - label_anyL : 最终选中模型含感抗元件（-L / arcRL / arcLpar / 2arc-LR …）
    合成 140 用真值 K1L；real22 用「2EMC1-1 前缀」；ext80 用最终选中模型。
  「任何感抗」标签也覆盖弧内 L 族（P-arcRL/P-3arcRL/P-arcLpar/P-2arc-LR）——
  这些谱确实需要 L 元件，掌纹（含 L 候选）理应给它们开绿灯，不算误触发。

判据（与 fit_pipeline._detect_L / fit_route.route_models 一致）：
  rule1 = 最高 3 点 Im>0 ≥ 2
  rule2 = hf_phase（高频 20% 点相位中位，至少 4 点）> th
  并集 = rule1 or rule2（auto_L 在池中无带 L 模型时任一命中即补 -L）

输出：research/synth_bank/p3_hf_phase_scan.json
用法：python research/tools/p3_hf_phase_scan.py
"""
from __future__ import annotations

import json
import statistics as st
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
OUTJ = BANK / 'p3_hf_phase_scan.json'
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
                str(ROOT / 'research' / 'tools')]

THRS = (6.0, 8.0, 10.0, 12.0)


def _has_L(model: str) -> bool:
    """模型名是否含感抗元件（串联 L 或弧内 L / 并联 L∥R）。"""
    m = str(model or '')
    return (m.endswith('-L') or m.endswith('-LR') or 'arcRL' in m
            or 'arcLpar' in m or 'arcL' in m)


def _feat(f, z):
    import fit_route as fr
    f = np.asarray(f, float)
    z = np.asarray(z, complex)
    o = np.argsort(f)
    f, z = f[o], z[o]
    ft = fr.extract_features(f, z)
    return dict(n=int(f.size), top3=int(np.sum(z[-3:].imag > 0)),
                hf_phase=float(ft['hf_phase']))


def _load_synth():
    rows = [json.loads(l) for l in
            (BANK / 'synth_140_20261220.jsonl').read_text(encoding='utf-8')
            .splitlines() if l.strip()]
    out = []
    for r in rows:
        d = _feat(r['f'], np.asarray(r['zre'], float)
                  + 1j * np.asarray(r['zim'], float))
        d.update(tag=r['id'], label_series=(r.get('circuit') == 'K1L'),
                 label_anyL=(r.get('circuit') == 'K1L'),
                 circuit=r.get('circuit'))
        out.append(d)
    return out


def _load_real22():
    import new_models_regress as nmr
    out = []
    for s in nmr.load_real22():
        d = _feat(s['f'], np.asarray(s['zre'], float)
                  + 1j * np.asarray(s['zim'], float))
        lab = str(s['tag']).startswith('2EMC1-1')
        d.update(tag=s['tag'], label_series=lab, label_anyL=lab)
        out.append(d)
    return out


def _load_ext80():
    import route_real_ext_eval as R
    res = json.loads((BANK / 'route_auto_real_ext_p9_8deg.json')
                     .read_text(encoding='utf-8'))
    out = []
    for sp in R.build_specs():
        t = sp['tag']
        r = res.get(t) or {}
        ch = r.get('chosen') or ''
        d = _feat(sp['f'], np.asarray(sp['zre']) + 1j * np.asarray(sp['zim']))
        d.update(tag=t, label_series=ch.endswith('-L'),
                 label_anyL=_has_L(ch), chosen=(ch or None),
                 state=r.get('state'), rwp=r.get('rwp_w_chosen'),
                 secs=r.get('secs'),
                 fits_n=(r.get('route') or {}).get('actual_fits'),
                 pick=sp.get('pick'),
                 src=('AZ31' if t.startswith('AZ31')
                      else ('2E' if t.startswith('2E') else '3E')))
        out.append(d)
    return out, res


def _ext_effect(ext80, res):
    """选中 -L 的谱：若去掉 -L 候选，最优可采纳非 L 候选比 chosen 差多少。"""
    deg = []
    for d in ext80:
        if not (d.get('chosen') or '').endswith('-L'):
            continue
        fits = (res[d['tag']] or {}).get('fits') or []
        ok = [x for x in fits if isinstance(x, dict) and not x.get('skipped')
              and not x.get('hard') and x.get('rwp_w') is not None]
        nl = [x for x in ok if not str(x['model']).endswith('-L')]
        if not nl or not d.get('rwp'):
            continue
        best = min(x['rwp_w'] for x in nl)
        deg.append(dict(tag=d['tag'], src=d['src'], hf=d['hf_phase'],
                        top3=d['top3'], chosen=d['chosen'],
                        rwp=round(float(d['rwp']), 4),
                        best_nonL=round(float(best), 4),
                        ratio=round(float(best) / float(d['rwp']), 3)))
    return deg


def _scan_rows(rows, label_key):
    pos = [r for r in rows if r[label_key]]
    neg = [r for r in rows if not r[label_key]]
    per = []
    for th in THRS:
        def hit(r, th=th):
            return (r['top3'] >= 2) or (r['hf_phase'] > th)
        tp = [r for r in pos if hit(r)]
        fp = [r for r in neg if hit(r)]
        t2p = [r for r in pos if r['hf_phase'] > th]
        t2n = [r for r in neg if r['hf_phase'] > th]
        t1p = [r for r in pos if r['top3'] >= 2]
        t1n = [r for r in neg if r['top3'] >= 2]
        per.append(dict(
            th=th,
            union_tp=len(tp), union_fp=len(fp),
            union_recall=round(len(tp) / max(len(pos), 1), 4),
            union_false=round(len(fp) / max(len(neg), 1), 4),
            rule1_tp=len(t1p), rule1_fp=len(t1n),
            rule2_tp=len(t2p), rule2_fp=len(t2n),
            rule2_recall=round(len(t2p) / max(len(pos), 1), 4),
            rule2_false=round(len(t2n) / max(len(neg), 1), 4),
            rule2_only=[r['tag'] for r in rows
                        if r['hf_phase'] > th and r['top3'] < 2],
            fp_tags=[r['tag'] for r in fp],
            pool_L=[bool(hit(r)) for r in rows]))
    return pos, neg, per


def main():
    syn = _load_synth()
    real = _load_real22()
    ext, res = _load_ext80()
    p9 = json.loads((BANK / 'route_auto_synth140_p9_stageb.json')
                    .read_text(encoding='utf-8'))
    r22p = json.loads((BANK / 'route_auto_real22_p9_stageb.json')
                      .read_text(encoding='utf-8'))

    corpora = dict(synth140=syn, real22=real, ext80=ext)
    out = dict(
        note='P3 hf_phase 阈值扫描：rule1（top3 Im>0≥2）与 rule2（hf>th）的'
             '召回/误触发/有效池变化；8° 定位为候选触发条件，非物理判据',
        thr=list(THRS), corpora={})

    for name, rows in corpora.items():
        c = dict(n=len(rows))
        # 主口径 anyL；串联 -L 口径也存
        for label_key, sub in (('anyL', 'anyL'), ('series', 'series')):
            pos, neg, per = _scan_rows(rows, 'label_' + label_key)
            base = per[THRS.index(8.0)]['pool_L']
            chg = {}
            for p in per:
                chg[str(int(p['th']))] = [
                    rows[i]['tag'] for i in range(len(rows))
                    if p['pool_L'][i] != base[i]]
                del p['pool_L']
            c[sub] = dict(
                n_pos=len(pos), n_neg=len(neg), rows=per,
                pool_changed_vs_8=chg,
                hf_pos_range=([round(min(r['hf_phase'] for r in pos), 1),
                               round(max(r['hf_phase'] for r in pos), 1)]
                              if pos else None),
                hf_neg_range=([round(min(r['hf_phase'] for r in neg), 1),
                               round(max(r['hf_phase'] for r in neg), 1)]
                              if neg else None),
                top3_pos_ge2=sum(1 for r in pos if r['top3'] >= 2),
                top3_neg_ge2=sum(1 for r in neg if r['top3'] >= 2))
        c['rule2_only_all'] = [t for sub in ('anyL', 'series')
                               for p in c[sub]['rows']
                               for t in p['rule2_only']]
        out['corpora'][name] = c

    # 实际耗时（归档实测，8° 现行配置）
    def _med(vals):
        vals = [v for v in vals if isinstance(v, (int, float))]
        return round(float(st.median(vals)), 2) if vals else None
    syn_secs = [v.get('secs') for v in p9.values()]
    r22_secs = [v.get('secs') for v in r22p.values()]
    ext_secs = [r.get('secs') for r in ext]
    ext_states = {}
    for g in ('2E', '3E', 'AZ31'):
        sub = [r for r in ext if r['src'] == g]
        ext_states[g] = dict(n=len(sub), states={
            s: sum(1 for r in sub if r['state'] == s) for s in ('A', 'B', 'C')},
            chosen_L=sum(1 for r in sub if r['label_series']),
            anyL=sum(1 for r in sub if r['label_anyL']))
    out['timing'] = dict(
        note='阈值不改有效首轮池 → 拟合次数/时间与 8° 相同（同机同日归档）',
        synth140=dict(median=_med(syn_secs),
                      mean=round(float(np.mean(syn_secs)), 2),
                      early_median=_med([v.get('secs') for v in p9.values()
                                         if (v.get('route') or {}).get('early_stop')]),
                      full_median=_med([v.get('secs') for v in p9.values()
                                        if (v.get('route') or {}).get('search_scope') == 'full_pool']),
                      n=len(syn_secs)),
        real22=dict(median=_med(r22_secs),
                    mean=round(float(np.mean(r22_secs)), 2), n=len(r22_secs)),
        ext80=dict(median=_med(ext_secs),
                   mean=round(float(np.mean(ext_secs)), 2),
                   min=round(float(min(ext_secs)), 2),
                   max=round(float(max(ext_secs)), 2), n=len(ext_secs)))

    # 扩充真实谱：选中 -L 的谱，若去掉 -L 候选的退化（phase-only 的代价）
    deg = _ext_effect(ext, res)
    miss_phase = [d for d in deg if d['hf'] <= 8.0]
    by_src = {}
    for g in ('2E', '3E', 'AZ31'):
        sub = [d for d in deg if d['src'] == g]
        by_src[g] = dict(
            n=len(sub),
            miss_phase=sum(1 for d in sub if d['hf'] <= 8.0),
            median_ratio=(round(float(st.median([d['ratio'] for d in sub])), 3)
                          if sub else None),
            worst=(round(float(max(d['ratio'] for d in sub)), 2) if sub else None))
    out['ext80_L_effect'] = deg
    out['ext80_summary'] = dict(
        n_L_chosen=len(deg), phase_miss_but_rule1=len(miss_phase),
        median_gain_ratio_if_no_L=(
            round(float(st.median([d['ratio'] for d in miss_phase])), 3)
            if miss_phase else None),
        worst=round(float(max((d['ratio'] for d in deg), default=1.0)), 2),
        n_ratio_gt_1_2=sum(1 for d in deg if d['ratio'] > 1.2),
        by_src=by_src)
    out['ext80_states'] = ext_states

    OUTJ.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                    encoding='utf-8')
    for name, c in out['corpora'].items():
        print('==', name, 'n', c['n'])
        for sub in ('anyL', 'series'):
            s = c[sub]
            print('  [%s] pos %d neg %d hf_pos %s hf_neg %s top3 pos>=2 %d neg>=2 %d'
                  % (sub, s['n_pos'], s['n_neg'], s['hf_pos_range'],
                     s['hf_neg_range'], s['top3_pos_ge2'], s['top3_neg_ge2']))
            for p in s['rows']:
                print('   th=%4.0f union tp=%-3d fp=%-3d recall=%.2f false=%.2f | r1 %d/%d | r2 %d/%d | r2only=%d | pool_chg=%d'
                      % (p['th'], p['union_tp'], p['union_fp'], p['union_recall'],
                         p['union_false'], p['rule1_tp'], p['rule1_fp'],
                         p['rule2_tp'], p['rule2_fp'], len(p['rule2_only']),
                         len(s['pool_changed_vs_8'][str(int(p['th']))])))
    print('timing', out['timing'])
    print('ext80 summary', out['ext80_summary'])
    print('ext80 states', ext_states)
    print('wrote', OUTJ)


if __name__ == '__main__':
    main()

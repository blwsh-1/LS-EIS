# -*- coding: utf-8 -*-
"""Stage D5 Shadow 结果汇总：读 staged_d5_complexity_shadow.json，输出
  research/synth_bank/staged_d5_complexity_tables.json   （复杂度元数据 + 归约表）
  research/synth_bank/staged_d5_complexity_shadow_summary.json （聚合统计）
  research/reports/staged_d5_tables.md                  （报告用表格）
"""
from __future__ import annotations

import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
BANK = ROOT / 'research' / 'synth_bank'
REP = ROOT / 'research' / 'reports'
SRC = BANK / 'staged_d5_complexity_shadow.json'
CORPORA = ['synth140', 'gaps20', 'real22', 'moo3_14']


def _fam(model):
    if not model:
        return None
    return str(model).split('-')[0].split('_')[0][0] if model[0] in 'VPXNTM' else 'other'


def _fam2(model):
    if not model:
        return None
    if model.startswith('V-'):
        return 'V'
    if model.startswith('X-'):
        return 'X'
    if model.startswith('N-'):
        return 'N'
    if model.startswith('P-'):
        return 'P'
    if model.startswith('T'):
        return 'T'
    if model.startswith('M'):
        return 'M'
    return 'other'


def dump_tables():
    import fit_complexity as fcx
    tb = fcx.tables()
    models = {}
    for name, d in tb['models'].items():
        x = dict(d)
        x['structural_load'] = fcx._structural_load(d)
        x['parsimony_key'] = list(fcx.parsimony_key(name)[:6])
        models[name] = x
    rel = tb['reductions']
    out = dict(
        n_models=len(models),
        nparam_dist=dict(Counter(v['nparam'] for v in models.values())),
        family_counts=dict(Counter(v['family'] for v in models.values())),
        reduction_kind_counts=dict(Counter(
            r['kind'] for lst in rel.values() for r in lst)),
        models=models,
        reductions=rel,
    )
    (BANK / 'staged_d5_complexity_tables.json').write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    return out


def _pct(a, b):
    return (100.0 * a / b) if b else None


def analyze(data):
    results = data['results']
    summary = dict(n_total=len(results),
                   corpora={}, examples_strict={}, examples_alt={})
    for corpus in CORPORA:
        recs = [v for k, v in results.items()
                if v.get('corpus') == corpus and not v.get('error')]
        if not recs:
            continue
        errs = [v for v in results.values()
                if v.get('corpus') == corpus and v.get('error')]
        n = len(recs)
        states = Counter(v.get('state') for v in recs)
        ch = [v for v in recs if v.get('shadow_changed')]
        kinds = Counter(v.get('shadow_change_kind') for v in ch)
        strict = [v for v in ch if v.get('shadow_change_kind') == 'strict_simpler']
        alt = [v for v in ch if v.get('shadow_change_kind') == 'complexity_equivalent_alt']
        none_ = [v for v in ch if v.get('shadow_change_kind') == 'prod_none']
        ev = Counter(v.get('evidence') for v in recs)
        sev = sum(1 for v in recs if v.get('severe_identifiability'))
        caut = sum(1 for v in recs if v.get('identifiability_caution'))
        tie_ns = [v.get('tie_n') or 0 for v in recs]
        adm_ns = [v.get('n_admissible') or 0 for v in recs]
        np_ch = [v.get('nparam_chosen') for v in recs
                 if v.get('nparam_chosen') is not None]
        np_sh = [v.get('shadow_nparam') for v in recs
                 if v.get('shadow_nparam') is not None]
        strict_dn = [v['shadow_nparam'] - v['nparam_chosen'] for v in strict
                     if v.get('shadow_nparam') is not None
                     and v.get('nparam_chosen') is not None]
        drwp = [v['rwp_delta_pct'] for v in strict
                if v.get('rwp_delta_pct') is not None]
        # 按状态、按 chosen 家族
        by_state_ch = dict(Counter(v.get('state') for v in ch))
        by_fam_prod = dict(Counter(_fam2(v.get('chosen')) for v in recs))
        by_fam_sh = dict(Counter(_fam2(v.get('shadow_chosen')) for v in recs))
        by_fam_strict = dict(Counter(_fam2(v.get('chosen')) for v in strict))
        secs = [v.get('secs') or 0 for v in recs]
        corpus_sum = dict(
            n=n, n_error=len(errs),
            states=dict(states),
            shadow_changed=len(ch), shadow_changed_rate=_pct(len(ch), n),
            kind=dict(kinds),
            strict_simpler=len(strict),
            alt_equivalent=len(alt),
            prod_none=len(none_),
            evidence=dict(ev),
            severe_identifiability=sev,
            identifiability_caution=caut,
            tie_n_mean=(round(statistics.mean(tie_ns), 2) if tie_ns else None),
            tie_gt1=sum(1 for x in tie_ns if x and x > 1),
            n_admissible_mean=(round(statistics.mean(adm_ns), 2) if adm_ns else None),
            nparam_chosen_mean=(round(statistics.mean(np_ch), 2) if np_ch else None),
            nparam_shadow_mean=(round(statistics.mean(np_sh), 2) if np_sh else None),
            strict_dn_total=sum(strict_dn),
            strict_dn_mean=(round(statistics.mean(strict_dn), 2) if strict_dn else None),
            strict_drwp_median=(round(statistics.median(drwp), 2) if drwp else None),
            strict_drwp_max=(round(max(drwp), 2) if drwp else None),
            strict_drwp_worse5=sum(1 for x in drwp if x > 5),
            strict_drwp_better5=sum(1 for x in drwp if x < -5),
            by_state_changed=by_state_ch,
            fam_prod=by_fam_prod, fam_shadow=by_fam_sh,
            fam_strict_changed=by_fam_strict,
            sum_secs=round(sum(secs), 1),
            shadow_targets=dict(Counter(v.get('shadow_chosen') for v in strict)),
        )
        summary['corpora'][corpus] = corpus_sum
        ex = []
        for v in sorted(strict, key=lambda x: (x.get('rwp_delta_pct') or 0)):
            ex.append(dict(
                tag=v['tag'], chosen=v['chosen'], state=v['state'],
                nparam=v.get('nparam_chosen'), shadow=v['shadow_chosen'],
                shadow_nparam=v.get('shadow_nparam'),
                rwp=v.get('rwp_w_chosen'), shadow_rwp=v.get('shadow_rwp_w'),
                rwp_delta_pct=v.get('rwp_delta_pct'),
                delta_bic=v.get('delta_bic_vs_simpler'),
                best_simpler=v.get('best_simpler'),
                evidence=v.get('evidence'),
                direct=[r for r in (v.get('direct_reductions') or [])
                        if r.get('model') == v.get('shadow_chosen')],
            ))
        summary['examples_strict'][corpus] = ex
        summary['examples_alt'][corpus] = [
            dict(tag=v['tag'], chosen=v['chosen'], shadow=v['shadow_chosen'],
                 state=v['state'], rwp=v.get('rwp_w_chosen'),
                 shadow_rwp=v.get('shadow_rwp_w'),
                 rwp_delta_pct=v.get('rwp_delta_pct'),
                 delta_bic=v.get('delta_bic_shadow_vs_chosen'))
            for v in sorted(alt, key=lambda x: (x.get('rwp_delta_pct') or 0))
        ]
    (BANK / 'staged_d5_complexity_shadow_summary.json').write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')
    return summary


def recompute_records(data):
    """用当前 fit_complexity 元数据重算 shadow 选择与准入证据（不重拟合）。

    worker 记录已保存 admissible_info（每个可采纳候选的 model/nparam/load/bic），
    因此 T17 感抗元数据修正、严格降维分级修正后可直接后处理重算；
    shadow_rwp_w 只有 shadow==chosen 或沿用同一 shadow 时才可保留，否则置 None。
    """
    import fit_complexity as fcx
    res = data.get('results') or {}
    n_changed = 0
    for key, rec in res.items():
        if not isinstance(rec, dict) or rec.get('error'):
            continue
        adms = rec.get('admissible_info') or []
        prod = rec.get('chosen')
        bmap = {x['model']: x.get('bic') for x in adms
                if x.get('bic') is not None}
        old_shadow = rec.get('shadow_chosen')
        old_shadow_rwp = rec.get('shadow_rwp_w')
        if bmap:
            best_bic = min(bmap.values())
            tie = [m for m, b in bmap.items() if b - best_bic < 6.0]
            shadow = min(tie, key=fcx.parsimony_key)
        else:
            shadow = None
            best_bic = None
            tie = []
        rec['best_model'] = (min(bmap, key=lambda m: bmap[m]) if bmap else None)
        rec['best_bic'] = (round(best_bic, 3) if best_bic is not None else None)
        rec['tie_n'] = len(tie)
        rec['n_admissible'] = len(bmap)
        rec['shadow_chosen'] = shadow
        rec['shadow_nparam'] = (
            (fcx.describe(shadow) or {}).get('nparam') if shadow else None)
        rec['shadow_bic'] = (bmap.get(shadow) if shadow else None)
        rec['delta_bic_shadow_vs_chosen'] = (
            round(bmap[shadow] - bmap[prod], 3)
            if (shadow and prod and prod in bmap and shadow in bmap) else None)
        if shadow is None:
            rec['shadow_rwp_w'] = None
            rec['rwp_delta_pct'] = None
        elif prod and shadow == prod:
            rec['shadow_rwp_w'] = rec.get('rwp_w_chosen')
        elif shadow == old_shadow and old_shadow_rwp is not None:
            rec['shadow_rwp_w'] = old_shadow_rwp
        else:
            rec['shadow_rwp_w'] = None
        if rec.get('rwp_w_chosen') and rec.get('shadow_rwp_w'):
            rec['rwp_delta_pct'] = round(
                100.0 * (rec['shadow_rwp_w'] / rec['rwp_w_chosen'] - 1.0), 3)
        else:
            rec['rwp_delta_pct'] = None
        if prod is None:
            rec['shadow_changed'] = bool(shadow)
            rec['shadow_change_kind'] = 'prod_none' if shadow else None
        elif shadow is not None and shadow != prod:
            rec['shadow_changed'] = True
            ks, kp = fcx._complexity6(shadow), fcx._complexity6(prod)
            if ks[0] < kp[0] or (ks[0] == kp[0] and ks[1] < kp[1]):
                rec['shadow_change_kind'] = 'strict_simpler'
            elif ks[0] == kp[0] and ks[1] == kp[1]:
                rec['shadow_change_kind'] = 'complexity_equivalent_alt'
            else:
                rec['shadow_change_kind'] = 'other_alt'
        else:
            rec['shadow_changed'] = False
            rec['shadow_change_kind'] = None
        # ---- 准入证据重算 ----
        if not prod or prod not in bmap:
            rec['evidence'] = None if not prod else rec.get('evidence')
            continue
        dp = fcx.describe(prod) or {}
        rec['nparam_chosen'] = dp.get('nparam')
        rec['bic_chosen'] = bmap.get(prod)
        kp6 = fcx._complexity6(prod)
        simpler = [m for m in bmap
                   if m != prod and fcx._complexity6(m) < kp6]
        if simpler:
            bs = min(simpler, key=lambda m: bmap[m])
            rec['best_simpler'] = bs
            rec['best_simpler_bic'] = bmap[bs]
            delta = round(bmap[prod] - bmap[bs], 3)
            rec['delta_bic_vs_simpler'] = delta
            rec['evidence'] = ('supported' if delta <= -6.0
                               else 'indistinguishable' if delta < 6.0
                               else 'contradicted')
        else:
            rec['best_simpler'] = None
            rec['best_simpler_bic'] = None
            rec['delta_bic_vs_simpler'] = None
            rec['evidence'] = 'only_admissible'
        rels = {r['model']: r for r in fcx.reductions_of(prod)}
        direct = []
        for m in bmap:
            if m in rels:
                direct.append(dict(
                    model=m, relation=rels[m]['relation'],
                    kind=rels[m]['kind'],
                    delta_bic=round(bmap[prod] - bmap[m], 3),
                ))
        direct.sort(key=lambda r: r['delta_bic'])
        rec['direct_reductions'] = direct
        n_changed += 1
    data.setdefault('meta', {})['recomputed_with_metadata_fix'] = True
    data['meta']['n_recomputed'] = n_changed
    return data


def md_tables(summary, tables):
    L = []
    L.append('# Stage D5 Shadow 复杂度受控选择：数据表\n')
    L.append('> 数据：`research/synth_bank/staged_d5_complexity_shadow.json`；'
             '由 `research/tools/staged_d5_shadow_analyze.py` 生成。\n')
    L.append('## T1 复杂度元数据概览\n')
    L.append('- 模型总数：%d；家族：%s' % (
        tables['n_models'],
        '、'.join('%s=%d' % (k, v) for k, v in sorted(tables['family_counts'].items()))))
    L.append('- 参数量分布：%s' % '，'.join(
        '%d 参=%d 个' % (k, v) for k, v in sorted(tables['nparam_dist'].items())))
    L.append('- 结构归约关系：%s\n' % '，'.join(
        '%s=%d' % (k, v) for k, v in sorted(tables['reduction_kind_counts'].items())))
    L.append('## T2 Shadow 总表（按语料）\n')
    L.append('| 语料 | n | 状态 A/B/C/D | 近优 tie>1 | 可采纳均值 | shadow_changed | 严格降维 | 同复杂度换族 | 证据支持 | 不可区分 | 仅候选 | 严重不可辨识 | 一般告警 |')
    L.append('|---|---|---|---|---|---|---|---|---|---|---|---|---|')
    for c in CORPORA:
        s = summary['corpora'].get(c)
        if not s:
            continue
        st = s['states']
        L.append('| %s | %d | %s | %d | %.1f | %d（%.1f%%） | %d | %d | %d | %d | %d | %d | %d |' % (
            c, s['n'],
            '/'.join(str(st.get(k, 0)) for k in ('A', 'B', 'C', 'D')),
            s['tie_gt1'], s['n_admissible_mean'] or 0,
            s['shadow_changed'], s['shadow_changed_rate'] or 0,
            s['strict_simpler'], s['alt_equivalent'],
            s['evidence'].get('supported', 0),
            s['evidence'].get('indistinguishable', 0),
            s['evidence'].get('only_admissible', 0),
            s['severe_identifiability'], s['identifiability_caution']))
    L.append('')
    L.append('## T3 严格降维（shadow 比生产 chosen 更简）的后果\n')
    L.append('| 语料 | 严格降维数 | 平均少参数 | Δ参数量合计 | Rwp 变化中位% | 最大恶化% | 恶化>5% 条数 | 改善>5% 条数 | 降维去向（Top） |')
    L.append('|---|---|---|---|---|---|---|---|---|')
    for c in CORPORA:
        s = summary['corpora'].get(c)
        if not s:
            continue
        tg = '、'.join('%s×%d' % (k, v) for k, v in
                       sorted(s['shadow_targets'].items(), key=lambda x: -x[1])[:6])
        L.append('| %s | %d | %s | %s | %s | %s | %d | %d | %s |' % (
            c, s['strict_simpler'],
            ('%.2f' % s['strict_dn_mean']) if s['strict_dn_mean'] is not None else '—',
            s['strict_dn_total'],
            ('%.2f' % s['strict_drwp_median']) if s['strict_drwp_median'] is not None else '—',
            ('%.2f' % s['strict_drwp_max']) if s['strict_drwp_max'] is not None else '—',
            s['strict_drwp_worse5'], s['strict_drwp_better5'], tg or '—'))
    L.append('')
    L.append('## T4 生产 chosen 家族分布 vs Shadow 推荐家族分布\n')
    L.append('| 语料 | 生产 V/X/N/P/T/M | shadow V/X/N/P/T/M | 严格降维前家族 |')
    L.append('|---|---|---|---|')
    for c in CORPORA:
        s = summary['corpora'].get(c)
        if not s:
            continue
        def famstr(d):
            return '/'.join(str((d or {}).get(k, 0)) for k in ('V', 'X', 'N', 'P', 'T', 'M'))
        L.append('| %s | %s | %s | %s |' % (
            c, famstr(s['fam_prod']), famstr(s['fam_shadow']),
            famstr(s['fam_strict_changed'])))
    L.append('')
    for c in CORPORA:
        ex = summary['examples_strict'].get(c) or []
        if not ex:
            continue
        L.append('## T5-%s 严格降维逐条（%d 条）\n' % (c, len(ex)))
        L.append('| 谱 | 生产 chosen | 态 | k | Shadow | k | Rwp | Shadow Rwp | ΔRwp% | ΔBIC vs 最简 | 直接归约 |')
        L.append('|---|---|---|---|---|---|---|---|---|---|---|')
        for e in ex:
            rel = ('%s(%s)' % (e['direct'][0]['relation'], e['direct'][0]['kind'])
                   if e.get('direct') else '—')
            L.append('| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |' % (
                e['tag'], e['chosen'], e['state'], e.get('nparam'),
                e['shadow'], e.get('shadow_nparam'),
                e.get('rwp'), e.get('shadow_rwp'), e.get('rwp_delta_pct'),
                e.get('delta_bic'), rel))
        L.append('')
    for c in CORPORA:
        al = summary['examples_alt'].get(c) or []
        if not al:
            continue
        L.append('## T6-%s 同复杂度换族/同负载候选（%d 条，不属严格降维）\n' % (c, len(al)))
        L.append('| 谱 | 生产 chosen | 态 | Shadow | Rwp | Shadow Rwp | ΔRwp% | ΔBIC(shadow-chosen) |')
        L.append('|---|---|---|---|---|---|---|---|')
        for e in al:
            L.append('| %s | %s | %s | %s | %s | %s | %s | %s |' % (
                e['tag'], e['chosen'], e['state'], e['shadow'],
                e.get('rwp'), e.get('shadow_rwp'),
                e.get('rwp_delta_pct'), e.get('delta_bic')))
        L.append('')
    (REP / 'staged_d5_tables.md').write_text('\n'.join(L) + '\n', encoding='utf-8')
    return '\n'.join(L)


def main():
    tb = dump_tables()
    data = json.loads(SRC.read_text(encoding='utf-8'))
    data = recompute_records(data)
    SRC.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    summary = analyze(data)
    md_tables(summary, tb)
    print(json.dumps({c: {k: v for k, v in s.items()
                          if k in ('n', 'states', 'shadow_changed',
                                   'shadow_changed_rate', 'kind', 'evidence',
                                   'severe_identifiability',
                                   'identifiability_caution', 'tie_gt1',
                                   'n_admissible_mean', 'strict_drwp_worse5')}
                      for c, s in summary['corpora'].items()},
                     ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()

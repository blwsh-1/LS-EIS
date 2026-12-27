# -*- coding: utf-8 -*-
"""MoO3 14 条序列（OER 0.7–1.3V 7 档 + 环氧化 0.7–1.3V 7 档）：
先补齐 OER-0.7V 的 AUTO 结果，再做跨条件共识分析。

跨条件共识指标（每条谱独立拟合，按可用候选集做 BIC 权重）：
  - 每条谱取 admissible（过硬门）候选，计算相对最小 BIC 的 ΔBIC；
  - w_m(s) = exp(-0.5·ΔBIC_m) / Σ_j exp(-0.5·ΔBIC_j)（仅 admissible）；
  - 对 14 条谱累加：support=Σ_s w_m(s)（等效“跨条件支持度”，0–14）；
  - coverage=该模型在多少条谱里 admissible；top3=进入 BIC 前三的次数；
  - robust_rwp = 在 admissible 时 rwp/best_rwp 的中位。
输出：research/synth_bank/route_auto_moo3_series.json / moo3_consensus.json
"""
from __future__ import annotations

import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
STATE = Path(r'C:/Users/chiyu/AppData/Local/ls_fit/workspace/state.json')
EXIST = ROOT / 'research' / 'synth_bank' / 'route_auto_real22.json'
OUT_SER = ROOT / 'research' / 'synth_bank' / 'route_auto_moo3_series.json'
OUT_CON = ROOT / 'research' / 'synth_bank' / 'moo3_consensus.json'


def series_tags():
    """按电位排序的 14 条（不含 _clean 重复）。"""
    oer = [f'MoO3-OER-{v}V' for v in ('0.7', '0.8', '0.9', '1.0', '1.1', '1.2', '1.3')]
    ox = [f'MoO3-环氧化-{v}' for v in ('0.7V', '0.8V', '0.9V', '1V', '1.1V',
                                       '1.2V', '1.3V')]
    return [('OER', t) for t in oer] + [('环氧化', t) for t in ox]


def _fit_one(tag, spec):
    sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import fit_engine as fe
    f = np.asarray(spec['f'], float)
    zre = np.asarray(spec['zre'], float)
    zim = np.asarray(spec['zim'], float)
    t0 = time.time()
    res = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
    secs = time.time() - t0
    dec = res.get('dec') or {}
    ch = res.get('chosen')
    rtab = (res.get('fits') or {}).get(ch) or {}
    fits = []
    for m, d in (res.get('fits') or {}).items():
        fits.append(dict(model=m,
                         rwp_w=(round(float(d['rwp_w']), 4)
                                if d.get('rwp_w') is not None else None),
                         bic=(round(float(d['bic']), 2)
                              if d.get('bic') is not None else None),
                         hard=(list((dec.get('gates') or {}).get(m, {}).get('hard') or [])
                               if isinstance((dec.get('gates') or {}).get(m), dict)
                               else [])))
    return dict(tag=tag, chosen=ch, state=dec.get('state'),
                state_label=dec.get('state_label'),
                state_note=str(dec.get('state_note') or ''),
                rwp_w_chosen=(round(float(rtab['rwp_w']), 4)
                              if rtab.get('rwp_w') is not None else None),
                admissible=list(dec.get('admissible') or []),
                equivalent=list(dec.get('equivalent') or []),
                n_admissible=len(dec.get('admissible') or []),
                n_equivalent=len(dec.get('equivalent') or []),
                secs=round(secs, 2), route=dec.get('route'),
                reason=str(dec.get('reason') or '')[:400], fits=fits)


def main():
    sp = json.loads(STATE.read_text(encoding='utf-8'))['spectra']
    exist = json.loads(EXIST.read_text(encoding='utf-8'))
    out = {}
    for kind, tag in series_tags():
        if tag in exist and exist[tag].get('state'):
            rec = dict(exist[tag]); rec['series'] = kind; rec['tag'] = tag
            out[tag] = rec
        else:
            print('missing, fit:', tag, flush=True)
            spec = sp[tag]
            rec = _fit_one(tag, spec)
            rec['series'] = kind
            out[tag] = rec
            print('  ->', rec['state'], rec['chosen'], rec['rwp_w_chosen'],
                  rec['secs'], flush=True)
    OUT_SER.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                       encoding='utf-8')

    # ---- 共识指标 ----
    rows = []
    stats = defaultdict(lambda: dict(support=0.0, cov=0, top3=0, dists=[],
                                     ratios=[]))
    for kind, tag in series_tags():
        r = out[tag]
        adm = set(r.get('admissible') or [])
        fits = [f for f in (r.get('fits') or [])
                if f.get('model') in adm and f.get('bic') is not None
                and np.isfinite(f['bic'])]
        fits.sort(key=lambda x: x['bic'])
        if not fits:
            rows.append(dict(tag=tag, series=kind, error='no admissible'))
            continue
        b0 = fits[0]['bic']
        best_rwp = min((f['rwp_w'] for f in fits
                        if f.get('rwp_w') is not None), default=None)
        ws = np.exp(-0.5 * np.array([f['bic'] - b0 for f in fits]))
        ws = ws / max(ws.sum(), 1e-300)
        for i, f in enumerate(fits):
            m = f['model']
            s = stats[m]
            s['support'] += float(ws[i])
            s['cov'] += 1
            if i < 3:
                s['top3'] += 1
            s['dists'].append(round(f['bic'] - b0, 2))
            if f.get('rwp_w') and best_rwp:
                s['ratios'].append(f['rwp_w'] / best_rwp)
        rows.append(dict(
            tag=tag, series=kind, state=r['state'], chosen=r['chosen'],
            rwp=r['rwp_w_chosen'], n_adm=len(fits),
            top=[(f['model'], round(f['bic'] - b0, 2), f['rwp_w'])
                 for f in fits[:5]],
            equiv=r.get('equivalent'),
            adms=sorted(adm)))
    cons = []
    for m, s in stats.items():
        cons.append(dict(
            model=m, support=round(s['support'], 3), coverage=s['cov'],
            top3=s['top3'],
            med_dBIC=(round(float(np.median(s['dists'])), 2)
                      if s['dists'] else None),
            mean_dBIC=(round(float(np.mean(s['dists'])), 2)
                       if s['dists'] else None),
            med_rwp_ratio=(round(float(np.median(s['ratios'])), 3)
                           if s['ratios'] else None),
        ))
    cons.sort(key=lambda x: (-x['support'], -x['coverage'],
                             -x['top3'], x['mean_dBIC'] or 1e9))
    payload = dict(rows=rows, consensus=cons)
    OUT_CON.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                       encoding='utf-8')
    print('\nstates:', {k: sum(1 for v in out.values()
                              if v.get('state') == k)
                        for k in ('A', 'B', 'C', 'D')})
    print('\n== per-spectrum top5 admissible (by BIC) ==')
    for r in rows:
        if r.get('error'):
            print(r['tag'], r['error']); continue
        print(f"{r['tag']:20s} {r['state']} {str(r['chosen']):16s} "
              f"rwp={r['rwp']} n_adm={r['n_adm']} | " + '; '.join(
                  f"{m}({d},{rw})" for m, d, rw in r['top']))
    print('\n== consensus top 15 (support, coverage, top3, med_dBIC, rwp_ratio) ==')
    for c in cons[:15]:
        print(c)
    print('\nwrote', OUT_SER, OUT_CON)


if __name__ == '__main__':
    main()

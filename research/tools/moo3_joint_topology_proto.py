#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""MoO3 两组电位序列：多谱联合分析第一阶段原型（共享拓扑，参数独立）。

- 组：OER 7 条、环氧化 7 条，分开处理（不把加苯乙烯前后混成共享拓扑）。
- 候选拓扑：单谱 AUTO 已选出的拓扑 ∪ 常用基线拓扑（均需存在于 MODELS）。
- 对每个 (组, 拓扑) 在 7 条谱上分别做固定拓扑独立拟合（joint_fit）。
- 对照：单谱独立 AUTO 基线（来自 p9_measure_moo3.json；缺失时现场跑但很慢）。

产物：research/synth_bank/moo3_joint_topology_proto.json
用法：runtime/python.exe research/tools/moo3_joint_topology_proto.py --workers 6
"""
from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'research' / 'tools'), str(ROOT / 'app' / 'panel'),
                str(ROOT / 'app')]
BANK = ROOT / 'research' / 'synth_bank'
OUT = BANK / 'moo3_joint_topology_proto.json'
MEASURE = BANK / 'p9_measure_moo3.json'

SERIES = {
    'OER': ['MoO3-OER-0.7V', 'MoO3-OER-0.8V', 'MoO3-OER-0.9V',
            'MoO3-OER-1.0V', 'MoO3-OER-1.1V', 'MoO3-OER-1.2V',
            'MoO3-OER-1.3V'],
    'EPO': ['MoO3-环氧化-0.7V', 'MoO3-环氧化-0.8V', 'MoO3-环氧化-0.9V',
            'MoO3-环氧化-1V', 'MoO3-环氧化-1.1V', 'MoO3-环氧化-1.2V',
            'MoO3-环氧化-1.3V'],
}
BASE_MODELS = ['V-K1-ZARC', 'V-K1-ZARC-W', 'V-K2-ZARC', 'V-K2-ZARC-W',
               'P-arcRL', 'P-2arc-LR', 'P-arcLpar', 'P-3branch',
               'P-par2-W', 'P-arcRL-mix', 'N-nested1-Ws', 'V-K1-ZARC-Ws']

_SPEC = None


def _init_worker():
    global _SPEC
    import moo3_d4_boundary as mb
    _SPEC = mb.load_spectra()


def _task(args):
    tag, model = args
    import numpy as np
    import joint_fit as jf
    sp = _SPEC[tag]
    f = np.asarray(sp['f'], float)
    z = np.asarray(sp['zre'], float) - 1j * np.asarray(sp['nzim'], float)
    return jf.fit_topology_one(f, z, model, sid=tag, n_starts=None)


def _candidate_models(measure):
    import fit_models as fm
    ms = list(BASE_MODELS)
    try:
        ab = json.loads((BANK / 'moo3_vs_auto_ab.json').read_text(
            encoding='utf-8'))
        for v in (ab.get('results') or {}).values():
            c = ((v.get('AUTO') or {}).get('chosen'))
            if c:
                ms.append(c)
    except Exception:
        pass
    if measure:
        for r in measure.get('results') or []:
            c = ((r.get('AUTO') or {}).get('chosen'))
            if c:
                ms.append(c)
    out = []
    for m in ms:
        if m and m in fm.MODELS and m not in out:
            out.append(m)
    return out


def _single_from_measure(measure, group):
    rows = []
    by_tag = {r['tag']: r for r in (measure or {}).get('results') or []}
    for tag in SERIES[group]:
        a = (by_tag.get(tag) or {}).get('AUTO') or {}
        rows.append(dict(sid=tag, chosen=a.get('chosen'), state=a.get('state'),
                         rwp_w=a.get('chosen_rwp_w'),
                         bic=a.get('chosen_bic')))
    chosen = [r['chosen'] for r in rows if r.get('chosen')]
    return dict(n=len(rows), rows=rows,
                distinct_topologies=sorted(set(chosen)),
                n_distinct=len(set(chosen)),
                states={s: sum(1 for r in rows if r.get('state') == s)
                        for s in sorted({str(r.get('state')) for r in rows})})


def main(argv=None):
    workers = 6
    if argv:
        for i, a in enumerate(argv):
            if a == '--workers' and i + 1 < len(argv):
                workers = max(1, int(argv[i + 1]))
    import fit_models as fm
    import joint_fit as jf
    measure = None
    if MEASURE.exists():
        measure = json.loads(MEASURE.read_text(encoding='utf-8'))
    models = _candidate_models(measure)
    print('models:', len(models), models, flush=True)
    tasks = [(tag, m) for g in SERIES for tag in SERIES[g] for m in models]
    t0 = time.time()
    rows = []
    with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker) as ex:
        for i, r in enumerate(ex.map(_task, tasks)):
            rows.append(r)
            if (i + 1) % 20 == 0 or i + 1 == len(tasks):
                print(f'  {i+1}/{len(tasks)} rows  ({time.time()-t0:.1f}s)',
                      flush=True)
    wall = time.time() - t0
    # 汇总
    by_gm = {}
    for r in rows:
        g = 'OER' if r['sid'].startswith('MoO3-OER') else 'EPO'
        by_gm.setdefault((g, r['model']), []).append(r)
    out_groups = {}
    for g in SERIES:
        sums = []
        for m in models:
            rr = by_gm.get((g, m)) or []
            if len(rr) == len(SERIES[g]):
                sums.append(jf.summarize_rows(rr, m))
        sums.sort(key=lambda s: (-int(s['n_pass']),
                                 float(s['bic_sum'])
                                 if s.get('bic_sum') is not None else 1e99,
                                 s['model']))
        for i, s in enumerate(sums):
            s['rank'] = i + 1
        sa = _single_from_measure(measure, g) if measure else None
        best_pass = jf.best_shared_topology(sums)
        bic_ok = [s for s in sums if s.get('bic_sum') is not None
                  and s['n_ok'] == s['n']]
        best_bic = (min(bic_ok, key=lambda s: s['bic_sum'])
                    if bic_ok else None)
        out_groups[g] = dict(
            n=len(SERIES[g]),
            models=[s['model'] for s in sums],
            single_auto=sa,
            best_common=best_pass,
            best_by_bic=((dict(model=best_bic['model'],
                               bic_sum=best_bic['bic_sum'],
                               n_pass=best_bic['n_pass'])
                          if best_bic else None)),
            summaries=sums,
        )
    data = dict(
        meta=dict(generated='2026-12-30', wall_s=round(wall, 1),
                  workers=workers, models=models,
                  method=('固定拓扑 T 在每条谱上独立拟合（auto_L=False, '
                          'n_starts=自动）；passed = 生产硬门全空且拟合完成；'
                          'bic_sum = 各谱 BIC 之和；单谱 AUTO 基线取自 '
                          'p9_measure_moo3.json')),
        groups=out_groups,
    )
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    print(f'WROTE {OUT} wall={wall:.1f}s', flush=True)
    for g in SERIES:
        og = out_groups[g]
        print(f'== {g}: single AUTO distinct={set(og["single_auto"]["distinct_topologies"] if og["single_auto"] else [])}')
        for s in og['summaries'][:8]:
            print(f'  {s["rank"]:>2} {s["model"]:<20} pass {s["n_pass"]}/{s["n"]} '
                  f'bic_sum={s["bic_sum"]} rwp_mean={s["rwp_w_mean"]}', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

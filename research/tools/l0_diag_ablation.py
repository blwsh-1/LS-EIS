# -*- coding: utf-8 -*-
"""L0 诊断成本消融（额外工程项 #1，2027-01-01）。

`fit_sched.l0_one()` 以 `diag=True` 调 `fit_cache.fit_one_cached`，注释称
「k 次差分，耗时 <1%」但从未实测；本脚本在 3 个数据集上对同一谱做
diag=True / diag=False 两次完整 L0 遍历（全部 universe 模型、无缓存、无预算闸），
配对记录墙钟与逐模型 elapsed，并校验两次结果（rwp_w / bic / status / at_bound）
逐位一致（diag 只加诊断字段，不应影响优化）。

口径：
  - 数据集：real22（22）、moo3（14）、synth004（14，每个真值电路取首条，共 14）；
  - 顺序：奇偶谱交替（A→B / B→A），降低漂移与温度偏置；
  - 缓存：BMDRT_FIT_CACHE_DIR=''（无磁盘）+ 每次运行前 fit_cache.reset()；
  - 预算：budget_s=0（不截断），params() 用生产默认（含按族起点 NA=4/P=8）。

输出：research/synth_bank/l0_diag_ablation.json
"""
from __future__ import annotations

import argparse
import json
import os
import statistics as st
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
           str(ROOT / 'research' / 'tools')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

OUT = ROOT / 'research' / 'synth_bank' / 'l0_diag_ablation.json'


def _load_real22():
    import real_eis_subset as rs
    return {r['tag']: (r['f'], r['zre'], r['zim'])
            for r in rs.load_subset()}


def _load_moo3():
    import moo3_d4_boundary as mb
    S = mb.load_spectra()
    return {tag: (sp['f'], sp['zre'], -sp['nzim'])
            for tag, sp in S.items()}


def _load_synth_sample(n_circuits=14):
    rows = [json.loads(l) for l in open(
        ROOT / 'research' / 'synth_bank' / 'synth_140_20261220.jsonl',
        encoding='utf-8') if l.strip()]
    seen, out = set(), {}
    for r in rows:
        c = r['circuit']
        if c in seen:
            continue
        seen.add(c)
        out['synth:' + r['id']] = (r['f'], r['zre'], r['zim'])
        if len(out) >= n_circuits:
            break
    return out


def load_inputs(which):
    if which == 'real22':
        return _load_real22()
    if which == 'moo3':
        return _load_moo3()
    if which == 'synth':
        return _load_synth_sample()
    if which == 'stress':
        # 复用 sched_eval 的 6 条压力谱（moo3+real22 混合）
        m, r = _load_moo3(), _load_real22()
        spec = [('moo3', k) for k in list(m)[:3]] + \
               [('real22', k) for k in list(r)[:3]]
        return {f'{s}:{k}': (m if s == 'moo3' else r)[k] for s, k in spec}
    raise KeyError(which)


def work(task):
    which, tag, f, zre, zim, first = task
    os.environ['BMDRT_FIT_CACHE_DIR'] = ''
    for _p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app')):
        if _p not in sys.path:
            sys.path.insert(0, _p)
    import numpy as np
    import fit_cache as fc
    import fit_sched as fs
    import model_registry as mr

    U = list(mr.universe())
    f = np.asarray(f, float)
    z = np.asarray(zre, float) + 1j * np.asarray(zim, float)
    orig = fc.fit_one_cached

    def _run(diag_val):
        def wrapped(w, zz, model, n_starts=None, seed=0, diag=True, **kw):
            return orig(w, zz, model, n_starts=n_starts, seed=seed,
                        diag=diag_val, **kw)
        fc.fit_one_cached = wrapped
        fc.reset()
        try:
            t0 = time.perf_counter()
            s = fs.l0_screen(f, z, models=U, budget_s=0)
            wall = time.perf_counter() - t0
        finally:
            fc.fit_one_cached = orig
        recs = s['records']
        return dict(wall=wall, recs=recs, truncated=bool(s.get('truncated')))

    order = [('T', True), ('F', False)]
    if not first:
        order = order[::-1]
    res = {}
    for key, dv in order:
        # 每步前清一下 GC/缓存噪声
        res[key] = _run(dv)
    a, b = res['T'], res['F']
    ra, rb = a['recs'], b['recs']
    n = len(U)
    diff = 0
    for m in U:
        x = ra.get(m) or {}
        y = rb.get(m) or {}
        for kk in ('rwp_w', 'bic', 'status', 'at_bound'):
            if x.get(kk) != y.get(kk):
                diff += 1
                break
    # 逐模型 elapsed（diag 侧）
    per_model = {}
    for m in U:
        x = ra.get(m) or {}
        y = rb.get(m) or {}
        per_model[m] = dict(
            t_diag=float(x.get('elapsed_s') or 0.0),
            t_nodiag=float(y.get('elapsed_s') or 0.0),
            status=x.get('status'),
            pre_hard_n=len(x.get('pre_hard') or []),
        )
    return dict(dataset=which, tag=tag,
                order='T->F' if first else 'F->T',
                n_models=n,
                t_diag=round(a['wall'], 3),
                t_nodiag=round(b['wall'], 3),
                delta=round(a['wall'] - b['wall'], 3),
                ratio=round(a['wall'] / max(b['wall'], 1e-9), 4),
                field_diff=diff,
                truncated=a['truncated'] or b['truncated'],
                per_model=per_model)


def summarize(rows):
    out = {}
    for ds in sorted({r['dataset'] for r in rows}):
        sub = [r for r in rows if r['dataset'] == ds]
        td = [r['t_diag'] for r in sub]
        tn = [r['t_nodiag'] for r in sub]
        dl = [r['delta'] for r in sub]
        rt = [r['ratio'] for r in sub]
        out[ds] = dict(
            n=len(sub),
            t_diag_mean=round(st.mean(td), 2),
            t_nodiag_mean=round(st.mean(tn), 2),
            delta_mean=round(st.mean(dl), 2),
            delta_median=round(st.median(dl), 2),
            delta_min=round(min(dl), 2),
            delta_max=round(max(dl), 2),
            ratio_mean=round(st.mean(rt), 4),
            ratio_median=round(st.median(rt), 4),
            pct_of_diag_mean=round(100.0 * st.mean(dl) / max(st.mean(td), 1e-9), 2),
            field_diff_total=sum(r['field_diff'] for r in sub),
            truncated=sum(1 for r in sub if r['truncated']),
        )
    # 逐模型平均 diag 成本（跨全部谱）
    per = {}
    for r in rows:
        for m, v in r['per_model'].items():
            d = per.setdefault(m, [0.0, 0.0, 0])
            d[0] += v['t_diag']
            d[1] += v['t_nodiag']
            d[2] += 1
    pm = []
    for m, (td, tn, cnt) in per.items():
        pm.append(dict(model=m,
                       t_diag=round(td / max(cnt, 1), 4),
                       t_nodiag=round(tn / max(cnt, 1), 4),
                       delta=round((td - tn) / max(cnt, 1), 4),
                       ratio=round(td / max(tn, 1e-9), 4)))
    pm.sort(key=lambda x: -x['delta'])
    out['_per_model_top20'] = pm[:20]
    out['_per_model_bottom5'] = pm[-5:]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--datasets', default='real22,moo3,synth')
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--out', default=str(OUT))
    args = ap.parse_args()
    tasks = []
    for which in args.datasets.split(','):
        data = load_inputs(which)
        for i, (tag, (f, zre, zim)) in enumerate(data.items()):
            tasks.append((which, tag, list(f), list(zre), list(zim), i % 2 == 0))
    rows = []
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(work, t) for t in tasks]
        for fu in as_completed(futs):
            r = fu.result()
            rows.append(r)
            print('%-8s %-46s diag=%.2f nodiag=%.2f d=%+.2f (%.3fx) diff=%d'
                  % (r['dataset'], r['tag'][:46], r['t_diag'], r['t_nodiag'],
                     r['delta'], r['ratio'], r['field_diff']), flush=True)
    rows.sort(key=lambda r: (r['dataset'], r['tag']))
    summ = summarize(rows)
    summary = {k: v for k, v in summ.items() if not k.startswith('_')}
    out = dict(
        meta=dict(generated='2027-01-01',
                  script='research/tools/l0_diag_ablation.py',
                  workers=args.workers, datasets=args.datasets,
                  policy='l0_screen(models=U0, budget_s=0), cache off, '
                         'alternating T->F / F->T',
                  n_tasks=len(rows), wall_s=round(time.time() - t0, 1)),
        summary=summary,
        per_model_top20=summ.get('_per_model_top20') or [],
        per_model_bottom5=summ.get('_per_model_bottom5') or [],
        rows=rows,
    )
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1),
                              encoding='utf-8')
    print('WALL', round(time.time() - t0, 1), 's ->', args.out)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print('top delta models:')
    for x in (summ.get('_per_model_top20') or [])[:10]:
        print('  ', x)


if __name__ == '__main__':
    main()

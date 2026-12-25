# -*- coding: utf-8 -*-
"""门控普查：生产 AUTO 全池拟合中，R 参数贴上界（退化/开路支路）却未硬剔的拟合。

背景（2026-12-25）：
  `fit_decide.decide` 对 custom=True 的库模型（V-* / P-* / T-* 等）的
  「参数贴上界」只写 warn 不硬剔；对「R 贴上界」甚至没有任何硬门，只有
  arc_at_lo（贴下界）。结果 R1/R2/R3 被推到 1e7（开路/失效支路）的退化
  最优仍可在 admissible 里、甚至成为 chosen。
  本脚本对 route 语料（synth140 + gaps20）重跑生产 `fit_spectrum(models=['AUTO'])`，
  保存每个候选拟合的 params / hard / warn / rwp_w / 有效 bounds 上的贴界标记，
  供后续统计「R@hi 且 hard 空」的规模、是否进入 admissible/chosen、以及
  若把 R@hi 升为硬门会对 chosen/state 产生什么影响。

输出：research/synth_bank/census_custom_bound_fits.json
"""
from __future__ import annotations

import json
import os
# 单线程 BLAS：8 并发 × OpenBLAS 默认多线程会吃光内存（实测 OpenBLAS MemBlas error）
for _k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
           'NUMEXPR_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
    os.environ.setdefault(_k, '1')

import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
OUT = BANK / 'census_custom_bound_fits.json'
PARTIAL = BANK / 'census_custom_bound_fits.partial.json'
LOG = BANK / '_census_custom_bound.log'


def _worker(task):
    kind, rid, f, zre, zim = task
    try:
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
        import numpy as np
        import fit_engine as fe
        import fit_models as fm
        t0 = time.time()
        res = fe.fit_spectrum(np.asarray(f, float), np.asarray(zre, float),
                              np.asarray(zim, float), models=['AUTO'], auto=True)
        secs = time.time() - t0
        dec = res.get('dec') or {}
        fits = res.get('fits') or {}
        f_arr = np.asarray(f, float)
        w_arr = 2 * np.pi * f_arr
        z_arr = np.asarray(zre, float) + 1j * np.asarray(zim, float)
        gates = dec.get('gates') or {}
        out_fits = {}
        for m, d in fits.items():
            if not isinstance(d, dict):
                continue
            md = fm.MODELS.get(m) or {}
            pn = list(md.get('param_names') or [])
            p = d.get('p')
            params = d.get('params')
            if isinstance(params, dict):
                params = {k: float(v) for k, v in params.items()
                          if isinstance(v, (int, float)) or hasattr(v, '__float__')}
            else:
                params = {}
            if (not params) and p is not None and pn:
                params = {nm: float(v) for nm, v in zip(pn, p)}
            g = gates.get(m) or {}
            hard = list(g.get('hard') or d.get('hard') or [])
            warn = list(g.get('warn') or d.get('warn') or [])
            at_hi, at_lo = [], []
            try:
                b = md.get('bounds')
                if callable(b):
                    lo, hi = b(w_arr, z_arr)
                else:
                    lo, hi = b
                for nm, l, h in zip(pn, lo, hi):
                    v = params.get(nm)
                    if v is None:
                        continue
                    if h is not None and h > 0 and v >= float(h) * (1 - 1e-3):
                        at_hi.append([nm, float(v), float(h)])
                    if l is not None:
                        l = float(l)
                        if (l > 0 and v <= l * (1 + 1e-3)) or (l == 0 and v <= 1e-12):
                            at_lo.append([nm, float(v), l])
            except Exception:
                pass
            out_fits[m] = dict(
                rwp_w=(round(float(d['rwp_w']), 5) if d.get('rwp_w') is not None else None),
                bic=(round(float(d['bic']), 3) if d.get('bic') is not None else None),
                hard=hard, warn=warn,
                params=params,
                rel_se={k: round(float(v), 5) for k, v in (d.get('rel_se') or {}).items()},
                at_hi=at_hi, at_lo=at_lo,
                skipped=bool(d.get('skipped')),
                skip_reason=d.get('skip_reason'),
                frac_best=(round(float(d['frac_best']), 3)
                           if d.get('frac_best') is not None else None),
                custom=bool(md.get('custom')),
                family=md.get('family') or m.split('-')[0].split('_')[0],
            )
        rtab = fits.get(dec.get('chosen')) or {}
        return rid, dict(
            rid=rid, kind=kind, secs=round(secs, 2),
            chosen=dec.get('chosen'), state=dec.get('state'),
            winner=dec.get('winner'),
            rwp_w_chosen=(float(rtab['rwp_w']) if rtab.get('rwp_w') is not None else None),
            admissible=list(dec.get('admissible') or []),
            equivalent=list(dec.get('equivalent') or []),
            search_complete=(dec.get('route') or {}).get('search_complete'),
            fits=out_fits,
        )
    except Exception:
        return rid, dict(rid=rid, kind=kind, error=traceback.format_exc()[-1200:])


def _rows():
    rows = []
    with open(BANK / 'synth_140_20261220.jsonl', encoding='utf-8') as fh:
        for ln in fh:
            if ln.strip():
                r = json.loads(ln)
                rows.append(('synth140', r['id'], r['f'], r['zre'], r['zim']))
    sys.path[:0] = [str(ROOT / 'research' / 'tools'), str(ROOT / 'app' / 'panel'),
                    str(ROOT / 'app')]
    import gap_circuits_probe as gcp
    for i, (key, cid, spec, desc, params) in enumerate(gcp.CASES):
        md, pn, f, zc, zn = gcp.synth(spec, params, gcp.SEED0 + i)
        rows.append(('gaps20', cid, f.tolist(), zn.real.tolist(), zn.imag.tolist()))
    return rows


def main():
    rows = _rows()
    print(f'census rows: {len(rows)}', flush=True)
    tasks = [('auto', rid, f, zre, zim) for kind, rid, f, zre, zim in rows]
    kind_of = {rid: kind for kind, rid, *_ in rows}
    out = {}
    t0 = time.time()
    failed = []
    with ProcessPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(_worker, t) for t in tasks]
        for i, fu in enumerate(as_completed(futs), 1):
            rid, r = fu.result()
            r['kind'] = kind_of.get(rid, r.get('kind'))
            if r.get('error'):
                failed.append(rid)
            out[rid] = r
            if i % 10 == 0 or i == len(futs):
                PARTIAL.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                                   encoding='utf-8')
                print(f'  {i}/{len(futs)}  {time.time()-t0:.0f}s  fail={len(failed)}',
                      flush=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    try:
        PARTIAL.unlink()
    except Exception:
        pass
    print('wrote', OUT, 'n', len(out), 'failed', failed, 'wall', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

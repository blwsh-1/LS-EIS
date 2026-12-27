# -*- coding: utf-8 -*-
"""定位残余不一致：同一 chunk 任务分别跑原 _bootstrap_chunk 与审计 _run_chunk，逐 replicate 对比。"""
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

for _k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
           'NUMEXPR_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
    os.environ.setdefault(_k, '1')

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]

TAG = 'MoO3-OER-0.8V'
BLK = 4
BIDX = 1
CI = 1


def make_task(tag, blk, ci, b_idx):
    import numpy as np
    import staged_d7_3_b_crosstopo as s
    import staged_d7_3_bootstrap_rss_audit as au
    bdoc = json.loads((BANK / 'staged_d7_3_b.json').read_text(encoding='utf-8'))
    cache = json.loads((BANK / 'staged_d7_3_b_foldcache.json').read_text(encoding='utf-8'))
    fits_cache = {}
    for ks, v in cache['fits_out'].items():
        tpart, cpart, kpart, mpart = ks.split('|', 3)
        fits_cache[(tpart, cpart, int(kpart), mpart)] = v
    tasks_all = {t[1]: t for t in s._load_tasks()}
    t = tasks_all[tag]
    f = np.sort(np.asarray(t[3], float))
    z = np.asarray(t[4], float)[np.argsort(t[3])] + 1j * np.asarray(t[5], float)[np.argsort(t[3])]
    w = 2 * np.pi * f
    info = bdoc['results'][tag]
    mL, mN = info['L_model'], info['b_models'][0]
    folds = s._make_folds(f, s.GUARD_DEC, s.K_FOLDS, 4)
    fpts = [{m: fits_cache[(tag, 'main', fl['k'], m)].get('p')
             for m in (mL, mN) if not fits_cache[(tag, 'main', fl['k'], m)].get('failed')}
            for fl in folds]
    seed = 20261224 + (b_idx * au.CHUNKS) * 100 + ci
    task = dict(pair_key=(tag, 'B', mN, blk), chunk_id=ci,
                chunk_key=((tag, 'B', mN, blk), ci),
                L=mL, nonL=mN, folds=folds, fold_pts=fpts,
                w=w.tolist(), z=z.tolist(), block=blk, B=au.B_PER_CHUNK, seed=seed)
    return task, mL, mN


def run_one(kind):
    import numpy as np
    import staged_d7_3_b_crosstopo as s
    import staged_d7_3_bootstrap_rss_audit as au
    task, mL, mN = make_task(TAG, BLK, CI, BIDX)
    if kind == 'orig':
        ck, res = s._bootstrap_chunk(task)
        # reps_by_fold: fold idx -> list of diff (nan if failed)
        out = {}
        for fi in range(4):
            out[fi] = [float(x) for x in res['reps_by_fold'][str(fi)]]
        return kind, out, None
    else:
        ck, res = au._run_chunk(task)
        assert res.get('error') is None, res.get('error')
        rows = res['rows']
        B = 75
        out = {}
        for fi in range(4):
            out[fi] = [float('nan') if r['diff_mean_se'] is None else float(r['diff_mean_se'])
                       for r in rows[fi * B:(fi + 1) * B]]
        return kind, out, None


if __name__ == '__main__':
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=2) as ex:
        res = dict((k, o) for k, o, _ in ex.map(run_one, ['orig', 'audit']))
    import math
    for fi in range(4):
        a = res['orig'][fi]; b = res['audit'][fi]
        ndiff = 0
        for r in range(len(a)):
            x, y = a[r], b[r]
            if math.isnan(x) and math.isnan(y):
                continue
            if math.isnan(x) != math.isnan(y) or abs(x - y) > 0:
                ndiff += 1
                if ndiff <= 5:
                    print(f'fold{fi} rep{r}: orig={x!r} audit={y!r} diff={None if (math.isnan(x) or math.isnan(y)) else x-y}')
        print(f'fold{fi}: n_exact_diff={ndiff}/{len(a)}')
    print('wall', round(time.time() - t0, 1))

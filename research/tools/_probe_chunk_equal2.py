# -*- coding: utf-8 -*-
"""逐 chunk 对比：原 _bootstrap_chunk 与 v2 审计 replicate 记录（定位残余差异起源）。"""
import json
import math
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

BLOCK_IDX = {2: 0, 4: 1, 8: 2}
TARGETS = [('MoO3-OER-0.8V', 4), ('MoO3-环氧化-0.7V', 4), ('S076_arc3RL_v5', 2)]


def _run(args):
    tag, blk, ci = args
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
    seed = 20261224 + (BLOCK_IDX[blk] * au.CHUNKS) * 100 + ci
    task = dict(pair_key=(tag, 'B', mN, blk), chunk_id=ci,
                chunk_key=((tag, 'B', mN, blk), ci),
                L=mL, nonL=mN, folds=folds, fold_pts=fpts,
                w=w.tolist(), z=z.tolist(), block=blk, B=au.B_PER_CHUNK, seed=seed)
    t0 = time.time()
    ck, res = s._bootstrap_chunk(task)
    if res.get('error'):
        return tag, blk, ci, None, res.get('error'), time.time() - t0
    out = {fi: [float(x) for x in res['reps_by_fold'][str(fi)]] for fi in range(4)}
    return tag, blk, ci, out, None, time.time() - t0


def main():
    t0 = time.time()
    rep = json.loads((BANK / 'staged_d7_3_b_rss_audit_replicates.json').read_text(encoding='utf-8'))
    jobs = [(tag, blk, ci) for tag, blk in TARGETS for ci in range(4)]
    dump = {}
    with ProcessPoolExecutor(max_workers=8) as ex:
        for tag, blk, ci, out, err, dt in ex.map(_run, jobs):
            dump[f'{tag}|{blk}|{ci}'] = out
            (BANK / '_probe_chunk_equal2_out.json').write_text(json.dumps(dump), encoding='utf-8')
            if err:
                print(f'{tag} b{blk} c{ci}: ERROR {err}', flush=True)
                continue
            rows = rep[tag][str(blk)]   # [fold][column] -> list[300]
            bad = 0
            first = None
            for fi in range(4):
                col = rows[fi]['diff_mean_se']
                for r in range(75):
                    a = out[fi][r]
                    bv = col[ci * 75 + r]
                    an = math.isnan(a)
                    bn = bv is None
                    if an and bn:
                        continue
                    if an != bn or abs(a - float(bv)) > 0:
                        bad += 1
                        if first is None:
                            first = (fi, ci * 75 + r, a, bv)
            print(f'{tag} b{blk} c{ci}: diff {bad}/300 first={first} ({dt:.0f}s)', flush=True)
    print('wall', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

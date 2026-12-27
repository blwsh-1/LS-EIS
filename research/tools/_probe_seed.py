# -*- coding: utf-8 -*-
"""临时诊断：定位 staged_d7_3_b.json 已发布区间的 bootstrap 种子偏移。"""
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor

for _k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ.setdefault(_k, '1')

ROOT = __import__('pathlib').Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
import staged_d7_3_b_crosstopo as s

PUB_CI = None
BDOC = None
FC = None
TASK = None


def _init():
    global PUB_CI, BDOC, FC, TASK
    BDOC = json.loads((ROOT / 'research' / 'synth_bank' / 'staged_d7_3_b.json').read_text(encoding='utf-8'))
    PUB_CI = BDOC['results']['S069_arcRL_v8']['pair_comparisons'][0]['block_sensitivity']['4']['ci']
    cache = json.loads((ROOT / 'research' / 'synth_bank' / 'staged_d7_3_b_foldcache.json').read_text(encoding='utf-8'))
    FC = {(k.split('|')[0], k.split('|')[1], int(k.split('|')[2]), k.split('|')[3]): v
          for k, v in cache['fits_out'].items()}
    TASK = {x[1]: x for x in s._load_tasks()}['S069_arcRL_v8']


def run_offset(job0):
    import numpy as np
    _init()
    f = np.sort(np.asarray(TASK[3], float))
    z = np.asarray(TASK[4], float)[np.argsort(TASK[3])] + 1j * np.asarray(TASK[5], float)[np.argsort(TASK[3])]
    w = 2 * np.pi * f
    mL = BDOC['results']['S069_arcRL_v8']['L_model']
    mN = BDOC['results']['S069_arcRL_v8']['b_models'][0]
    folds = s._make_folds(f, s.GUARD_DEC, s.K_FOLDS, 4)
    fpts = [{m: FC[('S069_arcRL_v8', 'main', k, m)].get('p') for m in (mL, mN)} for k in range(4)]
    chunks = []
    for ci in range(4):
        task = dict(pair_key=('S069_arcRL_v8', 'B', mN, 4), chunk_id=ci,
                    chunk_key=(('S069_arcRL_v8', 'B', mN, 4), ci),
                    L=mL, nonL=mN, folds=folds, fold_pts=fpts, w=w, z=z,
                    B=75, block=4, seed=20261224 + (job0 + ci) * 100 + ci)
        ck, res = s._bootstrap_chunk(task)
        chunks.append(dict(chunk_id=ci, reps_by_fold=res['reps_by_fold'], fold_meta=res['fold_meta']))
    meta_base = dict(n_folds_total=4, L_model=mL, nonL_model=mN, cfg='main', B_requested=300, block_length=4)
    agg = s._aggregate_boot_chunks(chunks, meta_base)
    ci_v = agg['reliable_pooled_ci']
    return job0, ci_v, max(abs(ci_v[0] - PUB_CI[0]), abs(ci_v[1] - PUB_CI[1])), agg['median_diff']


if __name__ == '__main__':
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=8) as ex:
        for j0, ci_v, d, med in sorted(ex.map(run_offset, [0, 4, 8, 12, 16, 20, 24, 28, 32])):
            print(f'job0={j0:2d} ci={[round(x, 6) for x in ci_v]} diff={d:.6f} median={round(med, 6)}', flush=True)
    print('wall', round(time.time() - t0, 1))

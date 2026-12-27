# -*- coding: utf-8 -*-
"""临时核验：修正审计脚本 chunk 种子（原脚本 seed 只随 chunk 偏移 +ci，不随 ci*100 漂移）
后用 S069 b4 单块重放，检查能否逐位复现阶段 B 发布 CI。"""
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

TAG = 'S069_arcRL_v8'
BLK = 4
BIDX = 1  # BLOCKS=(2,4,8) 中 4 的下标


def build_job(args):
    ci, = args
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
    t = tasks_all[TAG]
    f = np.sort(np.asarray(t[3], float))
    z = np.asarray(t[4], float)[np.argsort(t[3])] + 1j * np.asarray(t[5], float)[np.argsort(t[3])]
    w = 2 * np.pi * f
    info = bdoc['results'][TAG]
    mL, mN = info['L_model'], info['b_models'][0]
    folds = s._make_folds(f, s.GUARD_DEC, s.K_FOLDS, 4)
    fpts = [{m: fits_cache[(TAG, 'main', fl['k'], m)].get('p')
             for m in (mL, mN) if not fits_cache[(TAG, 'main', fl['k'], m)].get('failed')}
            for fl in folds]
    job_idx = BIDX * au.CHUNKS          # 修正：同一 block 内 job_idx 固定（原脚本 len(boot_jobs)）
    seed = 20261224 + job_idx * 100 + ci
    task = dict(pair_key=(TAG, 'B', mN, BLK), chunk_id=ci,
                chunk_key=((TAG, 'B', mN, BLK), ci),
                L=mL, nonL=mN, folds=folds, fold_pts=fpts,
                w=w.tolist(), z=z.tolist(), block=BLK, B=au.B_PER_CHUNK, seed=seed)
    ck, res = au._run_chunk(task)
    return ci, seed, res


def main():
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=4) as ex:
        out = list(ex.map(build_job, [(ci,) for ci in range(4)]))
    out.sort(key=lambda x: x[0])
    B = 75
    reps_by_fold = {}
    fold_meta = []
    for ci, seed, res in out:
        assert res.get('error') is None, res.get('error')
        for fi in range(4):
            reps_by_fold.setdefault(str(fi), [])
        # rows 按 fold 顺序、每折 B 条
        rows = res['rows']
        assert len(rows) == 4 * B, len(rows)
        for fi in range(4):
            chunk_rows = rows[fi * B:(fi + 1) * B]
            arr = [float('nan') if r['diff_mean_se'] is None else float(r['diff_mean_se'])
                   for r in chunk_rows]
            reps_by_fold[str(fi)] += arr
    # 组装与原 _aggregate_boot_chunks 一致的 chunk 结构
    chunks = []
    fold_meta = [dict(fold_id=fi, reference_model=None, reference_train_wrms_pct=None,
                      bootstrap_reference_unreliable=False, n_boot_fail_L=0, n_boot_fail_N=0)
                 for fi in range(4)]
    # 注意 reps_by_fold 需分 chunk 传入；这里单块聚合 4 个单独 chunk 更接近原实现：
    # 直接整体当 1 个 chunk（chunk_id=0, B=300）与按 4 个 chunk 结果数学等价
    chunks.append(dict(chunk_id=0, reps_by_fold=reps_by_fold, fold_meta=fold_meta))
    import staged_d7_3_b_crosstopo as s
    meta = dict(n_folds_total=4, L_model='P-arcRL', nonL_model='P-2arc-Win',
                cfg='main', B_requested=300, block_length=BLK)
    agg = s._aggregate_boot_chunks(chunks, meta)
    bdoc = json.loads((BANK / 'staged_d7_3_b.json').read_text(encoding='utf-8'))
    pub = bdoc['results'][TAG]['pair_comparisons'][0]['block_sensitivity']['4']
    ci_new = agg['reliable_pooled_ci']
    ci_pub = pub['ci']
    print('new ci', ci_new)
    print('pub ci', ci_pub)
    print('max abs diff vs published ci:',
          max(abs(ci_new[0] - ci_pub[0]), abs(ci_new[1] - ci_pub[1])))
    print('new mci', agg['median_ci'], 'pub mci', pub['median_ci'])
    print('new median', agg['median_diff'], 'pub median', pub['median_diff'])
    print('new probL', agg['prob_L_better'], 'pub', pub['prob_L_better'])
    print('wall', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

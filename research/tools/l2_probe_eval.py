# -*- coding: utf-8 -*-
"""P44：L2 定向补起点探针评估（Q15 靶标与 Q15 分歧谱对照）。

默认评估 Q15 漏优盆地 4 条主靶标（ID0059/ID0350/ID0875/ID0991）；
`--subset changed27` 评估 Q15 回放中 chosen/state 发生变化的全部谱；
`--subset all107` 评估全部 107 条 Q15 回放样本（较慢，需默认磁盘缓存）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
OUT = BANK / 'l2_probe_eval.json'
SAMPLE = BANK / 'q15_shadow_sample.json'
ROWS = BANK / 'q15_shadow_replay_rows.json'

PRIMARY = [
    'manifest:zenodo_15795175:ID0059',
    'manifest:zenodo_15795175:ID0350',
    'manifest:zenodo_15795175:ID0875',
    'manifest:zenodo_15795175:ID0991',
]


def changed_tags():
    rows = json.loads(ROWS.read_text(encoding='utf-8'))
    tags = []
    for v in rows.values():
        s = v['summary']
        if (not s.get('same_chosen')) or s.get('prod_state') != s.get('sh_state'):
            tags.append(s['tag'])
    return sorted(tags)


def _one(task):
    idx, entry = task
    sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import numpy as np
    import fit_sched as fs

    for k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
        os.environ[k] = '1'
    os.environ['BMDRT_SEED_MODE'] = 'model'
    f = np.asarray(entry['f'], float)
    zre = np.asarray(entry['zre'], float)
    zim = np.asarray(entry['zim'], float)
    t0 = time.time()
    r = fs.fit_spectrum_sched(f, zre, zim, auto=True, l0_budget_s=300.0)
    wall = time.time() - t0
    dec = r.get('dec') or {}
    fits = r.get('fits') or {}
    ch = r.get('chosen')
    ft = fits.get(ch) or {}
    s = r.get('sched') or {}
    cov = r.get('coverage') or {}
    l2 = s.get('l2') or {}
    return idx, entry['tag'], dict(
        chosen=ch, state=dec.get('state'),
        bic=(round(float(ft['bic']), 3) if ft.get('bic') is not None else None),
        rwp_w=ft.get('rwp_w'), wall_s=round(wall, 2),
        l1_pool=list(s.get('l1_pool') or []),
        promoted_new=list(l2.get('promoted_new') or []),
        l2=dict(policy=l2.get('policy'), probed=l2.get('probed'),
                improved=l2.get('improved'),
                promoted_new=l2.get('promoted_new'),
                starts_used=l2.get('starts_used'),
                elapsed_s=l2.get('elapsed_s'),
                truncated=l2.get('truncated')),
        l0_elapsed_s=s.get('l0_elapsed_s'),
        l2_elapsed_s=s.get('l2_elapsed_s'),
        l1_elapsed_s=s.get('l1_elapsed_s'),
        stage=cov.get('stage'),
        l2_truncated=cov.get('l2_truncated'),
        reasons={m: reason for m, reason in (s.get('reasons') or {}).items()
                 if 'l2_probe' in (reason or [])},
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--subset', default='primary',
                    choices=['primary', 'changed27', 'rest67', 'all107'])
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--tag', default='')
    ap.add_argument('--out', default='')
    args = ap.parse_args()
    out_path = Path(args.out) if args.out else (
        BANK / f'l2_probe_eval_{args.subset}.json')

    sample = json.loads(SAMPLE.read_text(encoding='utf-8'))['items']
    rows = json.loads(ROWS.read_text(encoding='utf-8'))
    old_by_tag = {v['summary']['tag']: v['summary'] for v in rows.values()}
    if args.subset == 'primary':
        tags = PRIMARY
    elif args.subset == 'changed27':
        tags = changed_tags()
    elif args.subset == 'rest67':
        ch = set(changed_tags())
        tags = [e['tag'] for e in sample if e['tag'] not in ch]
    else:
        tags = [e['tag'] for e in sample]
    if args.tag:
        tags = [t for t in tags if t == args.tag]
    idx_of = {e['tag']: i for i, e in enumerate(sample)}
    tasks = [(idx_of[t], sample[idx_of[t]]) for t in tags if t in idx_of]
    missing = [t for t in tags if t not in idx_of]
    print(f'subset={args.subset} n={len(tasks)} missing={len(missing)}', flush=True)

    out = dict(meta=dict(subset=args.subset, tag=args.tag, workers=args.workers,
                         started=time.strftime('%Y-%m-%d %H:%M:%S'),
                         script='research/tools/l2_probe_eval.py',
                         cache_dir=os.environ.get('BMDRT_FIT_CACHE_DIR')),
               rows={})
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=max(1, args.workers)) as ex:
        futs = {ex.submit(_one, t): t[1] for t in tasks}
        for i, fu in enumerate(as_completed(futs), 1):
            idx, tag, rec = fu.result()
            old = old_by_tag.get(tag) or {}
            rec['prod'] = dict(chosen=old.get('prod_chosen'),
                               state=old.get('prod_state'),
                               bic=old.get('prod_bic'))
            rec['old_shadow'] = dict(chosen=old.get('sh_chosen'),
                                     state=old.get('sh_state'),
                                     bic=old.get('sh_bic'))
            out['rows'][tag] = rec
            print(f'[{i}/{len(tasks)}] {tag[:52]} new={rec["chosen"]}/'
                  f'{rec["state"]} bic={rec["bic"]} '
                  f'old={rec["old_shadow"]["chosen"]}/'
                  f'{rec["old_shadow"]["state"]} '
                  f'l2_prom={rec["promoted_new"]} w={rec["wall_s"]}s',
                  flush=True)
    out['meta']['elapsed_s'] = round(time.time() - t0, 1)
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                        encoding='utf-8')
    print('saved', out_path, 'elapsed', out['meta']['elapsed_s'])


if __name__ == '__main__':
    main()

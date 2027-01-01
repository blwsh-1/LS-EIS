# -*- coding: utf-8 -*-
"""Q6 批二扩池无缓存配对计时（16 条真实谱分层抽样：real22 10 + moo3 6）。

OFF（BMDRT_Q6_POOL=0）与 ON（默认）在独立子任务/交替顺序下跑，
BMDRT_FIT_CACHE_DIR='' 且每次任务前 fit_cache.reset()，计时无跨任务缓存复用。
输出：research/synth_bank/q6_timing_uncached.json
"""
from __future__ import annotations

import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def work(task):
    tag, mode, f, zre, zim = task
    sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    os.environ['BMDRT_FIT_CACHE_DIR'] = ''
    if mode == 'off':
        os.environ['BMDRT_Q6_POOL'] = '0'
    else:
        os.environ.pop('BMDRT_Q6_POOL', None)
    import numpy as np
    import fit_cache as fc
    import fit_engine as fe
    fc.reset()
    t0 = time.time()
    r = fe.fit_spectrum(np.asarray(f, float), np.asarray(zre, float),
                        np.asarray(zim, float), models=['AUTO'], auto=True)
    wall = time.time() - t0
    dec = r.get('dec') or {}
    fits = r.get('fits') or {}
    n_ran = sum(1 for x in fits.values()
                if isinstance(x, dict) and not x.get('skipped') and x.get('p') is not None)
    return tag, mode, dict(
        chosen=r.get('chosen'), state=dec.get('state'), wall_s=round(wall, 2),
        n_ran=n_ran, fit_counts=r.get('fit_counts'),
        early_stop=bool((dec.get('route') or {}).get('early_stop')),
        escalated=bool((dec.get('route') or {}).get('escalated')),
    )


def main():
    sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                    str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import real_eis_subset as rs
    import moo3_d4_boundary as mb
    items = []
    sub = rs.load_subset()
    # 均匀抽 10 条 real22
    for i in range(0, 22, 2):
        r = sub[i]
        items.append(('real22:' + r['tag'], r['f'], r['zre'], r['zim']))
    S = mb.load_spectra()
    keys = sorted(S)
    for i in range(0, len(keys), 2):
        k = keys[i]
        sp = S[k]
        items.append(('moo3:' + k, sp['f'], sp['zre'], -sp['nzim']))
    tasks = []
    for idx, (tag, f, zre, zim) in enumerate(items):
        order = ('off', 'on') if idx % 2 == 0 else ('on', 'off')
        for m in order:
            tasks.append((tag, m, f, zre, zim))
    out = dict(meta=dict(n_items=len(items), workers=6,
                         started=time.strftime('%Y-%m-%d %H:%M:%S')),
               rows={})
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(work, t) for t in tasks]
        done = 0
        for fu in as_completed(futs):
            tag, mode, rec = fu.result()
            out['rows'].setdefault(tag, {})[mode] = rec
            done += 1
            print(f'[{done}/{len(tasks)}] {tag} {mode} {rec["wall_s"]}s '
                  f'{rec["chosen"]}/{rec["state"]} fits={rec["n_ran"]}', flush=True)
    pairs = [(v['off']['wall_s'], v['on']['wall_s'])
             for v in out['rows'].values() if 'off' in v and 'on' in v]
    import statistics as st
    off_m = st.mean(p[0] for p in pairs)
    on_m = st.mean(p[1] for p in pairs)
    out['summary'] = dict(
        n_pairs=len(pairs),
        off_wall_mean=round(off_m, 2), on_wall_mean=round(on_m, 2),
        ratio_of_means=round(on_m / off_m, 3),
        median_pair_ratio=round(st.median(p[1] / p[0] for p in pairs), 3),
        off_fits_mean=round(st.mean(v['off']['n_ran'] for v in out['rows'].values()), 2),
        on_fits_mean=round(st.mean(v['on']['n_ran'] for v in out['rows'].values()), 2),
        elapsed_s=round(time.time() - t0, 1),
    )
    (ROOT / 'research' / 'synth_bank' / 'q6_timing_uncached.json').write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print('SUMMARY', json.dumps(out['summary'], ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()

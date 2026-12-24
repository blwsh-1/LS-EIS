# -*- coding: utf-8 -*-
"""Stage D7 v2 Shadow 回放：AUTO_REAL（全池、无早停）+ BMDRT_D7_V2=1。

为什么用 AUTO_REAL：AUTO(p9_v1) 在 synth140/gaps20 上大量 early_stop，
D7 门关 L-chosen 的 40 条里 35 条 unrun 含非 L 模型，best_nonL 不完整，
l_advantage_valid 会失真。AUTO_REAL 总是跑满池，比较才有效。

语料：real45 + gaps20 + synth140 = 205 条。
输出：research/synth_bank/staged_d7_v2_shadow.json（含每条的 d7_v2 报告）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

for _k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
           'NUMEXPR_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
    os.environ.setdefault(_k, '1')

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
OUT = BANK / 'staged_d7_v2_shadow.json'
PART = BANK / 'staged_d7_v2_shadow.partial.json'


def _load_tasks(corpus='all'):
    sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                    str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import route_prod_eval as rpe
    import staged_d6_auto_real_shadow as sh

    tasks = []
    if corpus in ('all', 'real45'):
        for s in sh.load_specs():
            tasks.append(('real45', s['tag'], s.get('source') or s.get('corpus'),
                          list(map(float, s['f'])),
                          list(map(float, s['zre'])),
                          list(map(float, s['zim']))))
    if corpus in ('all', 'gaps20'):
        for rid, f, zre, zim in rpe._gap_rows():
            tasks.append(('gaps20', rid, 'gaps20', list(map(float, f)),
                          list(map(float, zre)), list(map(float, zim))))
    if corpus in ('all', 'synth140'):
        for rid, f, zre, zim in rpe._synth_rows():
            tasks.append(('synth140', rid, 'synth140', list(map(float, f)),
                          list(map(float, zre)), list(map(float, zim))))
    return tasks


def _worker(task):
    corpus, tag, sub, f, zre, zim = task
    try:
        os.environ['BMDRT_D7_V2'] = '1'
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
        import numpy as np
        import fit_engine as fe

        f = np.asarray(f, float)
        zre = np.asarray(zre, float)
        zim = np.asarray(zim, float)
        t0 = time.time()
        res = fe.fit_spectrum(f, zre, zim, models=['AUTO_REAL'], auto=True)
        secs = time.time() - t0
        dec = res.get('dec') or {}
        rt = dec.get('route') or {}
        ch = res.get('chosen')
        fits = res.get('fits') or {}
        ft = fits.get(ch) or {}
        d7 = rt.get('d7_v2') or {}
        v2ch = d7.get('v2_chosen')
        ft2 = fits.get(v2ch) or {}
        return tag, dict(
            corpus=corpus, sub=sub, tag=tag,
            chosen=ch, state=dec.get('state'),
            rwp_w_chosen=(round(float(ft['rwp_w']), 4)
                          if ft.get('rwp_w') is not None else None),
            bic_chosen=(round(float(ft['bic']), 2)
                        if ft.get('bic') is not None else None),
            v2_chosen=v2ch,
            v2_rwp_w=(round(float(ft2['rwp_w']), 4)
                      if ft2.get('rwp_w') is not None else None),
            v2_bic=(round(float(ft2['bic']), 2)
                    if ft2.get('bic') is not None else None),
            admissible=list(dec.get('admissible') or []),
            search_complete=rt.get('search_complete'),
            early_stop=rt.get('early_stop'),
            pool_n=len(rt.get('pool_models') or []),
            d7_v2=d7,
            secs=round(secs, 2),
            error=None,
        )
    except Exception:
        return tag, dict(corpus=corpus, sub=sub, tag=tag,
                         error=traceback.format_exc()[-900:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--corpus', default='all',
                    choices=['all', 'real45', 'gaps20', 'synth140'])
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--limit', type=int, default=None)
    ap.add_argument('--tags', default=None, help='逗号分隔，只跑指定 tag')
    ap.add_argument('--fresh', action='store_true')
    ap.add_argument('--out', default=str(OUT))
    a = ap.parse_args()
    tasks = _load_tasks(a.corpus)
    if a.tags:
        want = {x.strip() for x in a.tags.split(',') if x.strip()}
        tasks = [t for t in tasks if t[1] in want]
    if a.limit:
        tasks = tasks[:a.limit]
    out = Path(a.out)
    part = out.with_suffix('.partial.json')
    done = {}
    if not a.fresh:
        for p in (out, part):
            if p.exists():
                try:
                    done.update(json.loads(p.read_text(encoding='utf-8')).get('results') or {})
                except Exception:
                    pass
    todo = [t for t in tasks if t[1] not in done]
    print(f'tasks {len(tasks)}, todo {len(todo)}', flush=True)
    t0 = time.time()
    if todo:
        with ProcessPoolExecutor(max_workers=a.workers) as ex:
            futs = [ex.submit(_worker, t) for t in todo]
            for i, fu in enumerate(as_completed(futs), 1):
                tag, r = fu.result()
                done[tag] = r
                if i % 5 == 0 or i == len(futs):
                    part.write_text(json.dumps(dict(meta=dict(partial=True),
                                                    results=done),
                                               ensure_ascii=False, indent=1),
                                    encoding='utf-8')
                    print(f'  {i}/{len(futs)}  {time.time()-t0:.0f}s', flush=True)
    meta = dict(script='staged_d7_v2_shadow.py', generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                corpus=a.corpus, n=len(done), wall_secs=round(time.time() - t0, 1),
                model='AUTO_REAL', env='BMDRT_D7_V2=1')
    out.write_text(json.dumps(dict(meta=meta, results=done),
                              ensure_ascii=False, indent=1), encoding='utf-8')
    errs = [k for k, v in done.items() if v.get('error')]
    print('wrote', out, 'n', len(done), 'errors', len(errs), 'wall', meta['wall_secs'])
    for k in errs[:5]:
        print('ERR', k, done[k].get('error'))


if __name__ == '__main__':
    main()

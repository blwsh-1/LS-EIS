# -*- coding: utf-8 -*-
"""Stage D6 shadow 评估：AUTO（p9_v1）vs AUTO_REAL（D6 v0）逐条对比。

语料：
  · 既有 23 条真实谱（real22 + MoO3-OER-0.7V，去重；与 D6 设计标定同源）
  · 新入库真实谱代表性子集 22 条（research/real_eis，见 real_eis_subset.py）
共 45 条。

每条谱分别跑 models=['AUTO'] 与 models=['AUTO_REAL']（独立 fit_cache.reset），
记录 chosen/state/rwp_w、搜索边界、evidence、data_quality、QSER-W shadow、
耗时，以及两者逐条差异（预期 AUTO_REAL 主判决与 AUTO 0 差异）。

输出：research/synth_bank/staged_d6_auto_real_shadow.json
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
STATE = Path(r'C:/Users/chiyu/AppData/Local/ls_fit/workspace/state.json')
OUT = BANK / 'staged_d6_auto_real_shadow.json'
PART = BANK / 'staged_d6_auto_real_shadow.partial.json'


def load_specs():
    sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                    str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import new_models_regress as nmr
    import real_eis_subset as sub
    out = []
    seen = set()
    for s in nmr.load_real22():
        if s['tag'] in seen:
            continue
        seen.add(s['tag'])
        out.append(dict(tag=s['tag'], corpus='real22', source='real22',
                        note='', f=s['f'], zre=s['zre'], zim=s['zim']))
    sp = json.loads(STATE.read_text(encoding='utf-8'))['spectra']
    if 'MoO3-OER-0.7V' in sp and 'MoO3-OER-0.7V' not in seen:
        s = sp['MoO3-OER-0.7V']
        out.append(dict(tag='MoO3-OER-0.7V', corpus='moo3_14', source='state',
                        note='', f=s['f'], zre=s['zre'], zim=s['zim']))
        seen.add('MoO3-OER-0.7V')
    for r in sub.load_subset():
        if r['tag'] in seen:
            continue
        seen.add(r['tag'])
        out.append(dict(tag=r['tag'], corpus='real_eis_new',
                        source=r['source'], note=r['note'],
                        f=r['f'], zre=r['zre'], zim=r['zim']))
    return out


def _r(v, nd=4):
    try:
        x = float(v)
        return round(x, nd) if x == x and abs(x) != float('inf') else None
    except (TypeError, ValueError):
        return None


def _summ(res, secs, keep_route=True):
    dec = res.get('dec') or {}
    fits = res.get('fits') or {}
    ch = res.get('chosen')
    ft = fits.get(ch) or {}
    rt = dec.get('route') or {}
    return dict(
        chosen=ch, state=dec.get('state'), state_note=str(dec.get('state_note') or '')[:300],
        rwp_w_chosen=_r(ft.get('rwp_w'), 4),
        bic_chosen=_r(ft.get('bic'), 2),
        admissible=list(dec.get('admissible') or []),
        equivalent=list(dec.get('equivalent') or []),
        secs=round(secs, 2),
        early_stop=rt.get('early_stop'),
        search_scope=rt.get('search_scope'),
        search_complete=rt.get('search_complete'),
        policy=rt.get('policy'),
        mode=rt.get('mode'),
        route=rt if keep_route else None,
    )


def _worker(task):
    tag, corpus, source, note, f, zre, zim = task
    try:
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
        import numpy as np
        import fit_engine as fe
        import fit_cache as fc
        f = np.asarray(f, float)
        zre = np.asarray(zre, float)
        zim = np.asarray(zim, float)
        # ---- AUTO (p9_v1) ----
        fc.reset()
        t0 = time.time()
        res_a = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
        secs_a = time.time() - t0
        a = _summ(res_a, secs_a, keep_route=False)
        a['route'] = {k: (res_a.get('dec') or {}).get('route', {}).get(k)
                      for k in ('policy', 'search_scope', 'search_complete',
                                'early_stop', 'actual_fits', 'esc_pool_n',
                                'unrun_models', 'diagnostics')}
        # ---- AUTO_REAL (D6 v0) ----
        fc.reset()
        t0 = time.time()
        res_r = fe.fit_spectrum(f, zre, zim, models=['AUTO_REAL'], auto=True)
        secs_r = time.time() - t0
        ar = _summ(res_r, secs_r, keep_route=True)
        rt = (res_r.get('dec') or {}).get('route') or {}
        same_chosen = (a['chosen'] == ar['chosen'])
        same_state = (a['state'] == ar['state'])
        d_rwp = None
        if a['rwp_w_chosen'] is not None and ar['rwp_w_chosen'] is not None:
            d_rwp = round(ar['rwp_w_chosen'] - a['rwp_w_chosen'], 6)
        return tag, dict(
            tag=tag, corpus=corpus, source=source, note=note,
            n_points=int(f.size), f_min=_r(f.min(), 6), f_max=_r(f.max(), 3),
            auto=a, auto_real=ar,
            same_chosen=same_chosen, same_state=same_state,
            delta_rwp_w=d_rwp,
            auto_real_secs=round(secs_r, 2), auto_secs=round(secs_a, 2),
            timings=dict(fit=rt.get('fit_secs'), dq=rt.get('data_quality_secs'),
                         shadow=rt.get('shadow_secs')),
        )
    except Exception:
        return tag, dict(tag=tag, corpus=corpus, source=source, note=note,
                         error=traceback.format_exc()[-900:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--fresh', action='store_true')
    ap.add_argument('--only-corpus', default=None)
    a = ap.parse_args()
    specs = load_specs()
    if a.only_corpus:
        specs = [s for s in specs if s['corpus'] == a.only_corpus]
    done = {}
    if not a.fresh:
        for p in (OUT, PART):
            if p.exists():
                try:
                    done.update(json.loads(p.read_text(encoding='utf-8')).get('results') or {})
                except Exception:
                    pass
    tasks = [(s['tag'], s['corpus'], s['source'], s['note'],
              list(map(float, s['f'])), list(map(float, s['zre'])),
              list(map(float, s['zim']))) for s in specs if s['tag'] not in done]
    print('specs', len(specs), 'done', len(done), 'todo', len(tasks), flush=True)
    t0 = time.time()
    results = dict(done)
    if tasks:
        with ProcessPoolExecutor(max_workers=a.workers) as ex:
            futs = [ex.submit(_worker, t) for t in tasks]
            for i, fu in enumerate(as_completed(futs), 1):
                tag, rec = fu.result()
                results[tag] = rec
                if i % 3 == 0 or i == len(futs):
                    PART.write_text(json.dumps(
                        dict(meta=dict(n=len(results)), results=results),
                        ensure_ascii=False, indent=1), encoding='utf-8')
                    print('  %d/%d  %.0fs' % (i, len(tasks), time.time() - t0),
                          flush=True)
    payload = dict(meta=dict(script='staged_d6_auto_real_shadow.py',
                             generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                             n=len(results),
                             wall_secs=round(time.time() - t0, 1)),
                   results=results)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    errs = [k for k, v in results.items() if v.get('error')]
    print('wrote', OUT, 'n', len(results), 'errors', len(errs),
          'wall', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

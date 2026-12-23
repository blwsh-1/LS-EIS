# -*- coding: utf-8 -*-
"""MoO3 14 条序列 A/B：直接跑 V 族 vs 自动决策（AUTO / p9_v1）。

同一 14 条谱（OER 0.7–1.3V 7 档 + 环氧化 0.7–1.3V 7 档，不含 _clean），
每条在两个路径下各跑一次，记录耗时、chosen、state、rwp_w_chosen、拟合次数、
route 元数据与采纳集合。worker 内成对顺序执行以减小机器负载漂移。

用法：
    python research/tools/moo3_vs_auto_ab.py --workers 6
输出：research/synth_bank/moo3_vs_auto_ab.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

for _k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
           'NUMEXPR_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
    os.environ.setdefault(_k, '1')

ROOT = Path(__file__).resolve().parents[2]
STATE = Path(r'C:/Users/chiyu/AppData/Local/ls_fit/workspace/state.json')
OUT = ROOT / 'research' / 'synth_bank' / 'moo3_vs_auto_ab.json'


def series_tags():
    oer = ['MoO3-OER-%sV' % v for v in ('0.7', '0.8', '0.9', '1.0',
                                         '1.1', '1.2', '1.3')]
    ox = ['MoO3-环氧化-%s' % v for v in ('0.7V', '0.8V', '0.9V', '1V',
                                         '1.1V', '1.2V', '1.3V')]
    return [('OER', t) for t in oer] + [('环氧化', t) for t in ox]


def _one(tag, f, zre, zim, models):
    sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import numpy as np
    import fit_engine as fe
    import fit_cache as fc
    fc.reset()
    t0 = time.time()
    res = fe.fit_spectrum(np.asarray(f, float), np.asarray(zre, float),
                          np.asarray(zim, float), models=models, auto=True)
    secs = time.time() - t0
    dec = res.get('dec') or {}
    ch = res.get('chosen')
    rtab = (res.get('fits') or {}).get(ch) or {}
    r = dec.get('route') or {}
    return dict(
        tag=tag, models=models,
        chosen=ch, state=dec.get('state'),
        state_label=dec.get('state_label'),
        rwp_w_chosen=(round(float(rtab['rwp_w']), 4)
                      if rtab.get('rwp_w') is not None else None),
        bic_chosen=(round(float(rtab['bic']), 2)
                    if rtab.get('bic') is not None else None),
        n_fits=len(res.get('fits') or {}),
        fit_counts=res.get('fit_counts'),
        admissible=list(dec.get('admissible') or []),
        equivalent=list(dec.get('equivalent') or []),
        n_admissible=len(dec.get('admissible') or []),
        n_equivalent=len(dec.get('equivalent') or []),
        secs=round(secs, 2),
        policy=r.get('policy'),
        route=r,
        reason=str(dec.get('reason') or '')[:400],
    )


def _worker(task):
    kind, tag, f, zre, zim = task
    try:
        rv = _one(tag, f, zre, zim, ['V'])
        ra = _one(tag, f, zre, zim, ['AUTO'])
        return tag, dict(series=kind, V=rv, AUTO=ra)
    except Exception:
        import traceback
        return tag, dict(series=kind, error=traceback.format_exc()[-800:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=6)
    a = ap.parse_args()
    sp = json.loads(STATE.read_text(encoding='utf-8'))['spectra']
    tasks = []
    for kind, tag in series_tags():
        s = sp.get(tag) if isinstance(sp, dict) else None
        if not s:
            raise SystemExit('missing spectrum: %s' % tag)
        tasks.append((kind, tag, s['f'], s['zre'], s['zim']))
    t0 = time.time()
    out = {}
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(_worker, t) for t in tasks]
        for i, fu in enumerate(as_completed(futs), 1):
            tag, rec = fu.result()
            out[tag] = rec
            v, au = rec.get('V'), rec.get('AUTO')
            if v and au:
                print('[%2d/%2d] %-18s V %-18s %-4s rwp=%-7s %5.1fs | '
                      'AUTO %-18s %-4s rwp=%-7s %5.1fs' % (
                          i, len(tasks), tag,
                          v['chosen'], v['state'], v['rwp_w_chosen'], v['secs'],
                          au['chosen'], au['state'], au['rwp_w_chosen'],
                          au['secs']), flush=True)
            else:
                print('[%2d/%2d] %-18s ERROR %s' % (i, len(tasks), tag,
                                                    rec.get('error', '')),
                      flush=True)
    wall = time.time() - t0
    ordered = {}
    for _, tag in series_tags():
        ordered[tag] = out[tag]
    payload = dict(summary=dict(n=len(ordered), workers=a.workers,
                                wall_s=round(wall, 1),
                                sum_secs_V=round(sum(x['V']['secs']
                                                     for x in ordered.values()), 1),
                                sum_secs_AUTO=round(sum(x['AUTO']['secs']
                                                        for x in ordered.values()), 1)),
                   results=ordered)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    print('\nwrote', OUT, 'wall', round(wall, 1), 's',
          'sum V', payload['summary']['sum_secs_V'],
          'sum AUTO', payload['summary']['sum_secs_AUTO'])


if __name__ == '__main__':
    main()

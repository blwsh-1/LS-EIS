# -*- coding: utf-8 -*-
"""生产 AUTO 指纹路由离线评估：直接走 fit_spectrum(models=['AUTO'])。

  --gaps  20 条唯一缺口谱（gap_circuits_probe.CASES 去重），对比旧 33 池基线；
  --synth 140 条合成谱（synth_140_20261220.jsonl），对比 UNION14 oracle 与
          首轮/扩池、耗时；可选 --limit 限制条数做冒烟。

输出：research/synth_bank/route_auto_{gaps20,synth140}.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _worker(task):
    kind, tid, f, zre, zim = task
    try:
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
        import numpy as np
        import fit_engine as fe
        t0 = time.time()
        res = fe.fit_spectrum(np.asarray(f, float), np.asarray(zre, float),
                              np.asarray(zim, float), models=['AUTO'], auto=True)
        secs = time.time() - t0
        try:
            import fit_cache as _fc
            _cs = _fc.stats()
        except Exception:
            _cs = None
        dec = res.get('dec') or {}
        ch = res.get('chosen')
        rtab = (res.get('fits') or {}).get(ch) or {}
        return tid, dict(
            id=tid, chosen=ch, state=dec.get('state'),
            rwp_w_chosen=(round(float(rtab['rwp_w']), 4)
                          if rtab.get('rwp_w') is not None else None),
            secs=round(secs, 2),
            route=dec.get('route'),
            reason=str(dec.get('reason') or '')[:400],
            n_fits=len(res.get('fits') or {}),
            fit_counts=res.get('fit_counts'),
            cache_stat=_cs,
        )
    except Exception:
        return tid, dict(id=tid, error=traceback.format_exc()[-600:])


def _gap_rows():
    sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
                    str(ROOT / 'research' / 'tools')]
    import numpy as np
    import gap_circuits_probe as gcp
    out = []
    for i, (key, cid, spec, desc, params) in enumerate(gcp.CASES):
        md, pn, f, zc, zn = gcp.synth(spec, params, gcp.SEED0 + i)
        out.append((cid, np.asarray(f, float).tolist(),
                    np.asarray(zn.real, float).tolist(),
                    np.asarray(zn.imag, float).tolist()))
    return out


def _synth_rows(limit=None, every=None, circuit=None):
    rows = []
    with open(ROOT / 'research' / 'synth_bank' / 'synth_140_20261220.jsonl',
              encoding='utf-8') as fh:
        for ln in fh:
            if ln.strip():
                rows.append(json.loads(ln))
    if circuit:
        rows = [r for r in rows if r.get('circuit') == circuit]
    if every:
        rows = rows[::int(every)]
    if limit:
        rows = rows[:int(limit)]
    return [(r['id'], r['f'], r['zre'], r['zim']) for r in rows]


def run(kind, workers=7, limit=None, every=None, circuit=None, out=None):
    if kind == 'gaps':
        rows = _gap_rows()
        out = out or str(ROOT / 'research' / 'synth_bank' / 'route_auto_gaps20.json')
    else:
        rows = _synth_rows(limit=limit, every=every, circuit=circuit)
        out = out or str(ROOT / 'research' / 'synth_bank' / 'route_auto_synth140.json')
        if every:
            out = str(out).replace('.json', f'_every{every}.json')
        if circuit:
            out = str(out).replace('.json', f'_{circuit}.json')
    tasks = [('auto', rid, f, zre, zim) for rid, f, zre, zim in rows]
    res = {}
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_worker, t) for t in tasks]
        for i, fu in enumerate(as_completed(futs), 1):
            tid, r = fu.result()
            res[tid] = r
            if i % 10 == 0 or i == len(futs):
                print(f'  {i}/{len(futs)}  {time.time()-t0:.0f}s', flush=True)
    Path(out).write_text(json.dumps(res, ensure_ascii=False, indent=1),
                         encoding='utf-8')
    errs = [k for k, v in res.items() if v.get('error')]
    print('wrote', out, 'n', len(res), 'errors', len(errs), 'wall', round(time.time() - t0, 1))
    return res


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--gaps', action='store_true')
    ap.add_argument('--synth', action='store_true')
    ap.add_argument('--workers', type=int, default=7)
    ap.add_argument('--limit', type=int, default=None)
    ap.add_argument('--every', type=int, default=None)
    ap.add_argument('--circuit', default=None)
    ap.add_argument('--out', default=None)
    a = ap.parse_args(argv)
    if a.gaps:
        run('gaps', workers=a.workers, out=a.out)
    if a.synth:
        run('synth', workers=a.workers, limit=a.limit, every=a.every,
            circuit=a.circuit, out=a.out)


if __name__ == '__main__':
    main()

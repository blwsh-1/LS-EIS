# -*- coding: utf-8 -*-
"""真实谱 AUTO 路由评估：22 条（13 MoO3 + 9 2EMC1-1），保存状态/等价/原因。

用法：python research/tools/route_real_eval.py --workers 4 [--out ...]
输出：research/synth_bank/route_auto_real22.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _worker(task):
    tag, f, zre, zim = task
    try:
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
        import numpy as np
        import fit_engine as fe
        t0 = time.time()
        res = fe.fit_spectrum(np.asarray(f, float), np.asarray(zre, float),
                              np.asarray(zim, float), models=['AUTO'],
                              auto=True)
        secs = time.time() - t0
        dec = res.get('dec') or {}
        ch = res.get('chosen')
        rtab = (res.get('fits') or {}).get(ch) or {}
        fit_rows = []
        for m, d in (res.get('fits') or {}).items():
            fit_rows.append(dict(
                model=m, rwp_w=(round(float(d['rwp_w']), 4)
                                if d.get('rwp_w') is not None else None),
                bic=(round(float(d['bic']), 2)
                     if d.get('bic') is not None else None),
                hard=(list((dec.get('gates') or {}).get(m, {}).get('hard') or [])
                      if isinstance((dec.get('gates') or {}).get(m), dict)
                      else []),
                verdict=((dec.get('ranking') or [{}])[0].get('verdict')
                         if False else None),
            ))
        return tag, dict(
            tag=tag, chosen=ch, state=dec.get('state'),
            state_label=dec.get('state_label'),
            state_note=str(dec.get('state_note') or ''),
            rwp_w_chosen=(round(float(rtab['rwp_w']), 4)
                          if rtab.get('rwp_w') is not None else None),
            admissible=list(dec.get('admissible') or []),
            equivalent=list(dec.get('equivalent') or []),
            n_admissible=len(dec.get('admissible') or []),
            n_equivalent=len(dec.get('equivalent') or []),
            secs=round(secs, 2),
            route=dec.get('route'),
            reason=str(dec.get('reason') or '')[:400],
            fits=fit_rows,
        )
    except Exception:
        import traceback
        return tag, dict(tag=tag, error=traceback.format_exc()[-600:])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--out', default=str(ROOT / 'research' / 'synth_bank'
                                         / 'route_auto_real22.json'))
    a = ap.parse_args(argv)
    sys.path[:0] = [str(ROOT / 'research' / 'tools'), str(ROOT / 'app' / 'panel'),
                    str(ROOT / 'app')]
    import numpy as np
    import new_models_regress as nmr
    specs = nmr.load_real22()
    print('real spectra', len(specs), flush=True)
    tasks = [(s['tag'], np.asarray(s['f'], float).tolist(),
              np.asarray(s['zre'], float).tolist(),
              np.asarray(s['zim'], float).tolist()) for s in specs]
    out = {}
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(_worker, t) for t in tasks]
        for fu in as_completed(futs):
            tid, r = fu.result()
            out[tid] = r
            print(f"{tid:24s} {str(r.get('state')):2s} "
                  f"{str(r.get('chosen')):16s} "
                  f"rwp={r.get('rwp_w_chosen')} "
                  f"equiv={r.get('n_equivalent')} "
                  f"adm={r.get('n_admissible')} "
                  f"esc={(r.get('route') or {}).get('escalated')} "
                  f"{r.get('secs')}s {'ERR' if r.get('error') else ''}",
                  flush=True)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1),
                           encoding='utf-8')
    print('wrote', a.out, 'n', len(out), 'wall', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

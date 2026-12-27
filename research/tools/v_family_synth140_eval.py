# -*- coding: utf-8 -*-
"""合成 140 条：V 族默认池（models=['V']，含 auto_L 按需补 -L）对照评估。

输出：research/synth_bank/v_family_synth140_eval.json
用法：python research/tools/v_family_synth140_eval.py --workers 5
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
OUT = BANK / 'v_family_synth140_eval.json'
PARTIAL = BANK / 'v_family_synth140_eval.partial.json'


def _f(x):
    try:
        v = float(x)
        return v if (v == v and abs(v) != float('inf')) else None
    except (TypeError, ValueError):
        return None


def _load_rows():
    rows = []
    with open(BANK / 'synth_140_20261220.jsonl', encoding='utf-8') as fh:
        for ln in fh:
            if ln.strip():
                rows.append(json.loads(ln))
    return rows


def _worker(task):
    rid, circuit, f, zre, zim = task
    try:
        for p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app')):
            if p not in sys.path:
                sys.path.insert(0, p)
        import fit_engine as fe
        import fit_cache as fc
        fc.reset()
        t0 = time.time()
        res = fe.fit_spectrum(f, zre, zim, models=['V'], auto=True)
        secs = time.time() - t0
        dec = res.get('dec') or {}
        fits = res.get('fits') or {}
        gates = dec.get('gates') or {}
        out_fits = {}
        for m, d in fits.items():
            if not isinstance(d, dict):
                continue
            g = gates.get(m) or {}
            out_fits[m] = dict(
                rwp_w=_f(d.get('rwp_w')), rwp=_f(d.get('rwp')),
                bic=_f(d.get('bic')), skipped=bool(d.get('skipped')),
                hard=list((g or {}).get('hard') or []),
                warn=list((g or {}).get('warn') or [])[:3])
        ch = res.get('chosen')
        chf = fits.get(ch) or {}
        return rid, dict(
            circuit=circuit, rid=rid, chosen=ch, state=dec.get('state'),
            state_note=str(dec.get('state_note') or '')[:300],
            admissible=list(dec.get('admissible') or []),
            equivalent=list(dec.get('equivalent') or []),
            rwp_w_chosen=_f(chf.get('rwp_w')),
            bic_chosen=_f(chf.get('bic')),
            auto_L=bool(dec.get('auto_L') or (res.get('dec') or {}).get('auto_L')),
            n_pool=len(fits), fits=out_fits, secs=round(secs, 2))
    except Exception:
        return rid, dict(circuit=circuit, rid=rid,
                         error=traceback.format_exc()[-1500:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=5)
    a = ap.parse_args()
    rows = _load_rows()
    tasks = [(r['id'], r['circuit'], list(map(float, r['f'])),
              list(map(float, r['zre'])), list(map(float, r['zim'])))
             for r in rows]
    out = {}
    if PARTIAL.exists():
        try:
            out = json.loads(PARTIAL.read_text(encoding='utf-8'))
        except Exception:
            out = {}
    todo = [t for t in tasks if t[0] not in out]
    print(f'total={len(tasks)} done={len(out)} todo={len(todo)}', flush=True)
    t0 = time.time()
    failed = []
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(_worker, t) for t in todo]
        for i, fu in enumerate(as_completed(futs), 1):
            rid, rec = fu.result()
            if rec.get('error'):
                failed.append(rid)
            out[rid] = rec
            if i % 10 == 0 or i == len(futs):
                PARTIAL.write_text(json.dumps(out, ensure_ascii=False),
                                   encoding='utf-8')
                print(f'  {i}/{len(futs)} {time.time()-t0:.0f}s fail={len(failed)}',
                      flush=True)
    OUT.write_text(json.dumps(dict(
        meta=dict(generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                  n=len(out), models=['V'], corpus='synth140',
                  wall_secs=round(time.time() - t0, 1), failed=failed,
                  script='v_family_synth140_eval.py'),
        results=out), ensure_ascii=False, indent=1), encoding='utf-8')
    try:
        PARTIAL.unlink()
    except Exception:
        pass
    print('wrote', OUT, 'n', len(out), 'failed', failed,
          'wall', round(time.time() - t0, 1), flush=True)


if __name__ == '__main__':
    main()

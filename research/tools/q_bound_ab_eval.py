# -*- coding: utf-8 -*-
"""Track 1 A/B：V 族 Q 下界口径（默认 tau_lo/r_max vs BMDRT_V_Q_ENV_EXP=0.3 旧口径）
在 205 条语料（synth140 + gaps20 + real45）上的 AUTO 判决快照。

用法（A/B 两次独立进程运行；Q 口径由环境变量控制，worker 继承）：
  BMDRT_V_Q_ENV_EXP=0.3 python research/tools/q_bound_ab_eval.py --out ..._old.json --workers 5
  python research/tools/q_bound_ab_eval.py --out ..._new.json --workers 5
输出：research/synth_bank/q_bound_ab_old.json / q_bound_ab_new.json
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


def _rows(corpus):
    sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                    str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    out = []
    if corpus in ('synth140', 'all'):
        with open(BANK / 'synth_140_20261220.jsonl', encoding='utf-8') as fh:
            for ln in fh:
                if not ln.strip():
                    continue
                r = json.loads(ln)
                out.append(('synth140', r['id'], r['f'], r['zre'], r['zim']))
    if corpus in ('gaps20', 'all'):
        import gap_circuits_probe as gcp
        for i, (key, cid, spec, desc, params) in enumerate(gcp.CASES):
            md, pn, f, zc, zn = gcp.synth(spec, params, gcp.SEED0 + i)
            out.append(('gaps20', cid, list(map(float, f)),
                        list(map(float, zn.real)), list(map(float, zn.imag))))
    if corpus in ('real45', 'all'):
        import staged_d6_auto_real_shadow as sh
        for s in sh.load_specs():
            out.append(('real45', s['tag'], list(map(float, s['f'])),
                        list(map(float, s['zre'])), list(map(float, s['zim']))))
    return out


def _worker(task):
    kind, rid, f, zre, zim = task
    try:
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
        import numpy as np
        import fit_engine as fe
        f = np.asarray(f, float)
        zre = np.asarray(zre, float)
        zim = np.asarray(zim, float)
        t0 = time.time()
        res = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
        secs = time.time() - t0
        dec = res.get('dec') or {}
        fits = res.get('fits') or {}
        ch = res.get('chosen') or dec.get('chosen')
        ft = fits.get(ch) or {}
        gates = dec.get('gates') or {}
        rt = dec.get('route') or {}
        out_fits = {}
        for m, d in fits.items():
            if not isinstance(d, dict):
                continue
            g = gates.get(m) or {}
            out_fits[m] = dict(
                rwp=(round(float(d['rwp_w']), 5)
                     if d.get('rwp_w') is not None else None),
                bic=(round(float(d['bic']), 3)
                     if d.get('bic') is not None else None),
                hard=list(g.get('hard') or d.get('hard') or []),
                skipped=bool(d.get('skipped')),
            )
        p = ft.get('p')
        pn = []
        try:
            import fit_models as fm
            pn = list((fm.MODELS.get(ch) or {}).get('param_names') or [])
        except Exception:
            pass
        params_chosen = ({nm: round(float(v), 6) for nm, v in zip(pn, p)}
                         if p is not None and pn else None)
        entry = dict(
            kind=kind, rid=rid, chosen=ch, state=dec.get('state'),
            state_note=str(dec.get('state_note') or '')[:260],
            surrogate=dec.get('surrogate'),
            x_window_risk=dec.get('x_window_risk'),
            x_state_cap=dec.get('x_state_cap'),
            frac_best_chosen=(round(float(ft['frac_best']), 4)
                              if ft.get('frac_best') is not None else None),
            rwp_w_chosen=(round(float(ft['rwp_w']), 5)
                          if ft.get('rwp_w') is not None else None),
            bic_chosen=(round(float(ft['bic']), 3)
                        if ft.get('bic') is not None else None),
            admissible=list(dec.get('admissible') or []),
            equivalent=list(dec.get('equivalent') or []),
            route={k: rt.get(k) for k in (
                'escalated', 'early_stop', 'search_complete', 'selected_from',
                'actual_fits', 'esc_pool_n', 'unrun_models')},
            params_chosen=params_chosen,
            fits=out_fits, secs=round(secs, 2),
        )
        return rid, entry
    except Exception:
        return rid, dict(kind=kind, rid=rid, error=traceback.format_exc()[-1500:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--corpus', default='all',
                    choices=['synth140', 'gaps20', 'real45', 'all'])
    ap.add_argument('--out', required=True)
    ap.add_argument('--workers', type=int, default=5)
    a = ap.parse_args()
    rows = _rows(a.corpus)
    out_path = Path(a.out)
    partial = out_path.with_suffix('.partial.json')
    qenv = os.environ.get('BMDRT_V_Q_ENV_EXP', '')
    meta = dict(corpus=a.corpus, n=len(rows), q_env_exp=(qenv or 'default(1.0)'),
                generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                script='q_bound_ab_eval.py')
    print(f'rows={len(rows)} q_env={meta["q_env_exp"]} workers={a.workers}',
          flush=True)
    tasks = [t for t in rows]
    out = {}
    t0 = time.time()
    failed = []
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(_worker, t) for t in tasks]
        for i, fu in enumerate(as_completed(futs), 1):
            rid, r = fu.result()
            if r.get('error'):
                failed.append(rid)
            out[rid] = r
            if i % 10 == 0 or i == len(futs):
                partial.write_text(json.dumps(dict(meta=meta, results=out),
                                              ensure_ascii=False),
                                   encoding='utf-8')
                print(f'  {i}/{len(futs)} {time.time()-t0:.0f}s fail={len(failed)}',
                      flush=True)
    meta['wall_secs'] = round(time.time() - t0, 1)
    meta['failed'] = failed
    out_path.write_text(json.dumps(dict(meta=meta, results=out),
                                   ensure_ascii=False, indent=1),
                        encoding='utf-8')
    try:
        partial.unlink()
    except Exception:
        pass
    print('wrote', out_path, 'n', len(out), 'wall', meta['wall_secs'],
          'failed', failed, flush=True)


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""Stage D2/D3：8 条 chosen 变化 + 2 条 A 态升级的独立审计（只读）。

D2：对 8 条 chosen 变化谱，shadow AB 全量 AUTO 重跑，输出新 chosen 的
    参数可辨识性（rel_se/max_corr/cond/identifiable/frac_best/warn/hard）、
    与同条件 V/X 对照的等价与门控对称性、3 组 seed 多起点稳定性。
D3：对 2 条 state 升级谱，逐项核对 A 态条件与全部诊断，并列出存在更低
    BIC 但被硬门排除的候选。

输出：stage_d_d2_chosen.json / stage_d_d3_state_upgrades.json
"""
from __future__ import annotations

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


def _f(x, nd=6):
    try:
        v = float(x)
        return round(v, nd) if v == v and abs(v) != float('inf') else None
    except (TypeError, ValueError):
        return None


def _fit_diag(d, g):
    return dict(
        rwp_w=_f(d.get('rwp_w')), bic=_f(d.get('bic'), 3),
        frac_best=_f(d.get('frac_best'), 4),
        max_corr=_f(d.get('max_corr'), 4),
        cond_number=_f(d.get('cond_number'), 2),
        rel_se={k: _f(v, 4) for k, v in (d.get('rel_se') or {}).items()},
        ci95=d.get('ci95'), ci_outside=d.get('ci_outside'),
        identifiable=d.get('identifiable'),
        q_bound=d.get('q_bound'), rs_at_lo=d.get('rs_at_lo'),
        arc_at_lo=d.get('arc_at_lo'),
        opt={k: d.get('opt', {}).get(k) for k in
             ('converged', 'n_starts', 'n_starts_planned', 'n_unconv')},
        hard=list(g.get('hard') or []), warn=list(g.get('warn') or []),
        peak_out=list(g.get('peak_out') or []),
        candidate_window=g.get('candidate_window'),
        params={k: _f(v, 8) for k, v in (d.get('params') or {}).items()
                if isinstance(v, (int, float))},
    )


def _worker(task):
    rid, f, zre, zim, base_entry, shadow_entry = task
    try:
        os.environ['BMDRT_POOL_PARITY'] = '1'
        os.environ['BMDRT_WINDOW_GATE_SHADOW'] = '1'
        for p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app')):
            if p not in sys.path:
                sys.path.insert(0, p)
        import numpy as np
        import fit_engine as fe
        import fit_core as fc
        import fit_decide as fd
        import fit_models as fm
        f = np.asarray(f, float); zre = np.asarray(zre, float); zim = np.asarray(zim, float)
        o = np.argsort(f); f, z = f[o], (zre + 1j * zim)[o]
        w = 2 * np.pi * f
        res = fe.fit_spectrum(f, z.real, z.imag, models=['AUTO'], auto=True)
        dec = res.get('dec') or {}
        fits = res.get('fits') or {}
        gates = dec.get('gates') or {}
        ch = res.get('chosen')
        # 多起点稳定性：新 chosen 3 组 seed
        seeds = []
        if ch:
            for seed in (0, 11, 29):
                r = fc.fit_one(w, z, ch, n_starts=6, seed=seed, diag=True)
                seeds.append(dict(seed=seed, rwp_w=_f(r.get('rmse_w'), 5),
                                  bic=_f(r.get('bic'), 3),
                                  max_corr=_f(r.get('max_corr'), 4),
                                  params={k: _f(v, 8) for k, v in
                                          (r.get('params') or {}).items()
                                          if isinstance(v, (int, float))}))
        # 更低 BIC 但被硬门排除的候选
        ch_bic = (fits.get(ch) or {}).get('bic')
        better_gated = []
        for m, d in fits.items():
            b = d.get('bic')
            if b is not None and ch_bic is not None and b < ch_bic - 0.5:
                better_gated.append(dict(model=m, bic=_f(b, 3),
                                         rwp_w=_f(d.get('rwp_w')),
                                         hard=list((gates.get(m) or {}).get('hard') or [])))
        better_gated.sort(key=lambda x: x['bic'])
        # V/X 同构对照（V-K2-ZARC-W vs X-QSER-K2-ZARC-W）
        pair = {}
        for m in ('V-K2-ZARC-W', 'X-QSER-K2-ZARC-W', 'V-K1-ZARC-W',
                  'X-QSER-K1-ZARC-W'):
            if m in fits:
                pair[m] = _fit_diag(fits[m], gates.get(m) or {})
                pair[m]['sigma1_or_diff'] = _f(
                    (fits[m].get('params') or {}).get('sigma1'), 8)
        return rid, dict(
            chosen=ch, state=dec.get('state'),
            state_note=str(dec.get('state_note') or '')[:400],
            base_chosen=base_entry.get('chosen'), base_state=base_entry.get('state'),
            base_rwp=base_entry.get('rwp_w_chosen'),
            shadow_rwp=shadow_entry.get('rwp_w_chosen'),
            admissible=list(dec.get('admissible') or []),
            equivalent=list(dec.get('equivalent') or []),
            surrogate=dec.get('surrogate'), x_state_cap=dec.get('x_state_cap'),
            x_window_risk=dec.get('x_window_risk'),
            diagnostics=fd._diagnostics(dec, dec.get('state') or 'A', f=f, z=z),
            chosen_diag=_fit_diag(fits.get(ch) or {}, gates.get(ch) or {}),
            seed_stability=seeds,
            better_bic_gated=better_gated[:12],
            pair_diag=pair,
            circuit_new=str((fm.MODELS.get(ch) or {}).get('circuit') or ''),
            circuit_old=str((fm.MODELS.get(base_entry.get('chosen')) or {}).get('circuit') or ''),
        )
    except Exception:
        return rid, dict(error=traceback.format_exc()[-1200:])


def main():
    sys.path[:0] = [str(ROOT / 'research' / 'tools')]
    import q_bound_ab_eval as qb
    base = json.loads((BANK / 'x_integrated_eval.json').read_text(
        encoding='utf-8'))['results']
    shad = json.loads((BANK / 'stage_ab_shadow_205.json').read_text(
        encoding='utf-8'))['results']
    diff = json.loads((BANK / 'stage_ab_shadow_diff.json').read_text(
        encoding='utf-8'))['changes']
    changed = [r['rid'] for r in diff if r.get('chosen_changed')]
    upgraded = [r['rid'] for r in diff if r.get('state_changed')]
    data = {rid: (f, zre, zim) for _, rid, f, zre, zim in qb._rows('all')}
    t0 = time.time()
    out = {}
    tasks = [(rid, *data[rid], base[rid], shad[rid]) for rid in changed]
    with ProcessPoolExecutor(max_workers=4) as ex:
        for fu in as_completed([ex.submit(_worker, t) for t in tasks]):
            rid, rec = fu.result()
            out[rid] = rec
            print('D2', rid, rec.get('chosen'), rec.get('state'),
                  'ERR' if rec.get('error') else '', flush=True)
    p2 = BANK / 'stage_d_d2_chosen.json'
    p2.write_text(json.dumps(dict(meta=dict(script='stage_d_d2_d3_audit.py',
                                            part='D2', wall_secs=round(time.time()-t0, 1)),
                                  n=len(out), results=out),
                             ensure_ascii=False, indent=1), encoding='utf-8')
    p3 = BANK / 'stage_d_d3_state_upgrades.json'
    p3.write_text(json.dumps(dict(meta=dict(script='stage_d_d2_d3_audit.py',
                                            part='D3', wall_secs=round(time.time()-t0, 1)),
                                  n=len(upgraded),
                                  results={rid: out[rid] for rid in upgraded}),
                             ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', p2, p3, 'wall', round(time.time()-t0, 1))


if __name__ == '__main__':
    main()

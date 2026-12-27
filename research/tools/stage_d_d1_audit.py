# -*- coding: utf-8 -*-
"""Stage D1：28 次新增硬门逐条核验（只读，不改生产代码/门控/开关）。

Phase 1：对 24 条涉及谱用 shadow AB 全量 AUTO 重跑，提取每条新增硬门的
         触发参数、候选级窗口证据、Rwp/BIC、可辨识性诊断与放行对照。
Phase 2：对 6 个边界案例（2 条 admissible 被移除 + 4 条拟合优于 chosen 但
         另有硬门）做 3 组不同 seed 的多起点反事实重拟合，检验触发稳定性。

输出：research/synth_bank/stage_d_d1_hard_gates.json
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
OUT = BANK / 'stage_d_d1_hard_gates.json'
XMODELS = ('X-QSER-K1-ZARC-W', 'X-QSER-K2-ZARC-W')


def _f(x, nd=6):
    try:
        v = float(x)
        return round(v, nd) if v == v and abs(v) != float('inf') else None
    except (TypeError, ValueError):
        return None


def _new_gates(base, shadow):
    fa, fb = base.get('fits') or {}, shadow.get('fits') or {}
    ba, bb = base.get('admissible') or [], shadow.get('admissible') or []
    out = []
    for m in XMODELS:
        ha = set(map(str, (fa.get(m) or {}).get('hard') or []))
        hb = set(map(str, (fb.get(m) or {}).get('hard') or []))
        for h in sorted(hb - ha):
            out.append(dict(model=m, gate=h.split('（')[0], detail=h,
                            other_hard=sorted(x for x in hb if x != h),
                            base_admissible=m in ba,
                            shadow_admissible=m in bb))
    return out


def _all_rows():
    import q_bound_ab_eval as qb
    return qb._rows('all')


def _worker(task):
    rid, f, zre, zim, base_entry, new_list = task
    try:
        os.environ['BMDRT_POOL_PARITY'] = '1'
        os.environ['BMDRT_WINDOW_GATE_SHADOW'] = '1'
        for p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app')):
            if p not in sys.path:
                sys.path.insert(0, p)
        import numpy as np
        import fit_engine as fe
        import fit_decide as fd
        f = np.asarray(f, float)
        zre = np.asarray(zre, float)
        zim = np.asarray(zim, float)
        res = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
        dec = res.get('dec') or {}
        fits = res.get('fits') or {}
        gates = dec.get('gates') or {}
        dg = fd._diagnostics(dec, dec.get('state') or 'A', f=f,
                             z=np.asarray(zre) + 1j * np.asarray(zim))
        ch = res.get('chosen')
        ch_rwp = _f((fits.get(ch) or {}).get('rwp_w'))
        rows = []
        for ng in new_list:
            m = ng['model']
            d = fits.get(m) or {}
            g = gates.get(m) or {}
            cw = g.get('candidate_window') or {}
            p = d.get('params') or {}
            rows.append(dict(
                rid=rid, model=m, gate=ng['gate'], detail=ng['detail'],
                other_hard=ng['other_hard'],
                trigger=dict(
                    tau_sep_dec=_f(g.get('tau_sep'), 4),
                    slowest_name=cw.get('slowest_name'),
                    slowest_source=cw.get('slowest_source'),
                    slowest_peak_hz=_f(cw.get('slowest_peak_hz'), 6),
                    f_min=_f(cw.get('f_min'), 6),
                    extrapolation_ratio=_f(cw.get('extrapolation_ratio'), 3),
                    in_window_support=cw.get('in_window_support'),
                    scales=[dict(name=s.get('name'), source=s.get('source'),
                                 tau=_f(s.get('tau'), 6),
                                 peak_hz=_f(s.get('peak_hz'), 6))
                            for s in (cw.get('scales') or [])],
                    params={k: _f(v, 8) for k, v in p.items()
                            if isinstance(v, (int, float, np.floating))},
                ),
                diag=dict(
                    rwp_w=_f(d.get('rwp_w')), bic=_f(d.get('bic'), 3),
                    frac_best=_f(d.get('frac_best'), 4),
                    max_corr=_f(d.get('max_corr'), 4),
                    cond_number=_f(d.get('cond_number'), 2),
                    rel_se={k: _f(v, 4) for k, v in
                            (d.get('rel_se') or {}).items()},
                    identifiable=d.get('identifiable'),
                    warn=list(g.get('warn') or []),
                    band=d.get('band'),
                    peak_out=list(g.get('peak_out') or []),
                ),
                ref=dict(
                    base_admissible=ng['base_admissible'],
                    shadow_admissible=ng['shadow_admissible'],
                    base_chosen=base_entry.get('chosen'),
                    base_chosen_rwp=base_entry.get('rwp_w_chosen'),
                    shadow_chosen=ch, shadow_chosen_rwp=ch_rwp,
                    rwp_delta_vs_chosen=(None if d.get('rwp_w') is None
                                         or ch_rwp is None else
                                         _f(d['rwp_w'] - ch_rwp, 4)),
                    better_rwp_than_chosen=bool(
                        d.get('rwp_w') is not None and ch_rwp is not None
                        and d['rwp_w'] < ch_rwp - 1e-9),
                    independent_band_evidence=bool(
                        dg.get('window_insufficient')),
                    gate_decisive_for_admission=bool(
                        ng['base_admissible'] and not ng['shadow_admissible']),
                    other_hard_gate_exists=bool(ng['other_hard']),
                ),
            ))
        return rows
    except Exception:
        return [dict(rid=rid, error=traceback.format_exc()[-1200:])]


def _seed_probe(task):
    rid, f, zre, zim, model = task
    try:
        os.environ['BMDRT_POOL_PARITY'] = '1'
        os.environ['BMDRT_WINDOW_GATE_SHADOW'] = '1'
        for p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app')):
            if p not in sys.path:
                sys.path.insert(0, p)
        import numpy as np
        import fit_core as fc
        import fit_decide as fd
        f = np.asarray(f, float); zre = np.asarray(zre, float); zim = np.asarray(zim, float)
        o = np.argsort(f); f, z = f[o], (zre + 1j * zim)[o]
        w = 2 * np.pi * f
        out = []
        for seed in (0, 11, 29):
            r = fc.fit_one(w, z, model, n_starts=6, seed=seed, diag=True)
            p = r['params']
            cw = fd.candidate_window_evidence(model, p, f)
            ids, taus = fd._tau_list(p, model)
            tsep = (float(np.log10(max(taus) / min(taus)))
                    if len(taus) >= 2 and min(taus) > 0 else None)
            out.append(dict(seed=seed, rwp_w=_f(r.get('rmse_w'), 5),
                            bic=_f(r.get('bic'), 3),
                            params={k: _f(v, 8) for k, v in p.items()},
                            slowest_peak_hz=_f(cw.get('slowest_peak_hz'), 6),
                            extrapolation_ratio=_f(cw.get('extrapolation_ratio'), 3),
                            tau_sep_dec=_f(tsep, 4),
                            max_corr=_f(r.get('max_corr'), 4),
                            rel_se={k: _f(v, 4) for k, v in
                                    (r.get('rel_se') or {}).items()},
                            n_unconv=(r.get('opt') or {}).get('n_unconv')))
        return rid, model, out
    except Exception:
        return rid, model, dict(error=traceback.format_exc()[-1200:])


def main():
    sys.path[:0] = [str(ROOT / 'research' / 'tools')]
    base = json.loads((BANK / 'x_integrated_eval.json').read_text(
        encoding='utf-8'))['results']
    shad = json.loads((BANK / 'stage_ab_shadow_205.json').read_text(
        encoding='utf-8'))['results']
    rows_map = {}
    for rid in sorted(base):
        ng = _new_gates(base[rid], shad[rid])
        if ng:
            rows_map[rid] = ng
    print('new gates', sum(len(v) for v in rows_map.values()),
          'spectra', len(rows_map), flush=True)
    data = {rid: (f, zre, zim) for _, rid, f, zre, zim in _all_rows()}
    t0 = time.time()
    tasks = [(rid, *data[rid], base[rid], ng) for rid, ng in rows_map.items()]
    items = []
    with ProcessPoolExecutor(max_workers=6) as ex:
        for fu in as_completed([ex.submit(_worker, t) for t in tasks]):
            items.extend(fu.result())
    items.sort(key=lambda r: (r['rid'], r['model'], r['gate']))
    assert len(items) == 28, len(items)

    # 边界案例：2 条 admissible 被移除 + 4 条拟合优于 chosen 但另有硬门
    boundary = []
    for r in items:
        if r['ref']['gate_decisive_for_admission'] or \
                (r['ref']['better_rwp_than_chosen'] and r['ref']['other_hard_gate_exists']):
            boundary.append((r['rid'], data[r['rid']], r['model']))
    print('boundary probes', len(boundary), flush=True)
    probes = {}
    with ProcessPoolExecutor(max_workers=4) as ex:
        for fu in as_completed([ex.submit(_seed_probe, (rid, *fzi, m))
                                for rid, fzi, m in boundary]):
            rid, m, out = fu.result()
            probes[f'{rid}|{m}'] = out

    summary = dict(
        total_new_gates=len(items),
        by_gate={g: sum(1 for r in items if r['gate'] == g)
                 for g in sorted({r['gate'].split('（')[0] for r in items})},
        decisive_for_admission=[f"{r['rid']}|{r['model']}" for r in items
                                if r['ref']['gate_decisive_for_admission']],
        redundant_with_other_hard=sum(1 for r in items
                                      if r['ref']['other_hard_gate_exists']),
        better_rwp_than_chosen=[f"{r['rid']}|{r['model']}" for r in items
                                if r['ref']['better_rwp_than_chosen']],
        independent_band_evidence=sum(1 for r in items
                                      if r['ref']['independent_band_evidence']),
        boundary_probes=len(probes),
        wall_secs=round(time.time() - t0, 1),
    )
    OUT.write_text(json.dumps(dict(meta=dict(script='stage_d_d1_audit.py',
                                             flags=['BMDRT_POOL_PARITY=1',
                                                    'BMDRT_WINDOW_GATE_SHADOW=1']),
                                   summary=summary, items=items,
                                   boundary_seed_probes=probes),
                              ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print('wrote', OUT, 'wall', summary['wall_secs'])


if __name__ == '__main__':
    main()

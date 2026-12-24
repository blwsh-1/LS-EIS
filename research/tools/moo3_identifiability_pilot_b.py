# -*- coding: utf-8 -*-
"""Part B（修正虚部符号后）：对 Rs 贴下界的最优被剔模型做数据侧约束重拟合。

约束两种：
  fix   : Rs = rs_hf（数据最高 3 点 Re 中位数，生产 Rs 参考门同一口径）
  floor : Rs >= 0.98 * rs_hf
起点：原拟合 p（Rs 置约束值）+ "把 Rs 增量转移到 R1" 的守恒起点 + 随机扰动。
只读研究；不修改生产代码。
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

for _k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
           'NUMEXPR_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
    os.environ.setdefault(_k, '1')

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
OUT = BANK / 'moo3_identifiability_pilot.json'


def constrained(tag, model, base_p, rs_hf, mode, n_starts=16, seed=5):
    import fit_models as fm
    import fit_core as fc
    import moo3_d4_boundary as mb
    from scipy.optimize import least_squares
    t0 = time.time()
    s = mb.load_spectra()[tag]
    f = np.asarray(s['f'], float)
    z = np.asarray(s['zre'], float) - 1j * np.asarray(s['nzim'], float)   # Z = Zre + j Zim, Zim = -(-Z'')
    w = 2 * np.pi * f
    m = fm.MODELS[model]
    pn = list(m['param_names']); ri = pn.index('Rs')
    b = m['bounds'](w, z) if callable(m['bounds']) else m['bounds']
    lo = np.array(b[0], float); hi = np.array(b[1], float)
    p_orig = np.asarray(base_p, float)
    tf = fc._param_transform(m, lo, hi, enabled=fc.LOGSPACE_FIT)
    mask, enc, dec = tf['mask'], tf['encode'], tf['decode']
    lo_e, hi_e = enc(lo), enc(hi)
    wt = fc._weights_for_z(z)
    wsum2 = float(np.sum(np.abs(z * wt) ** 2))
    n = 2 * len(z); k = m['nparam']
    rwp = lambda pp: float(np.sqrt(np.sum(np.abs((m['z'](w, pp) - z) * wt) ** 2) / wsum2) * 100)

    if mode == 'fix':
        lo2, hi2 = lo.copy(), hi.copy()
        lo2[ri] = rs_hf * (1 - 1e-9); hi2[ri] = rs_hf * (1 + 1e-9)
        lo_e2, hi_e2 = enc(lo2), enc(hi2)
        free = [i for i in range(len(pn)) if i != ri]
        y_rs = float(np.log10(rs_hf) if mask[ri] else rs_hf)

        def solve(p0):
            ybase = enc(np.clip(p0, lo2, hi2)).copy(); ybase[ri] = y_rs

            def resid(yf):
                y = ybase.copy(); y[free] = yf
                r = (m['z'](w, dec(y)) - z) * wt
                return np.concatenate([r.real, r.imag])
            sol = least_squares(resid, np.clip(ybase[free], lo_e2[free], hi_e2[free]),
                                bounds=(lo_e2[free], hi_e2[free]), max_nfev=3000,
                                xtol=1e-11, ftol=1e-11, gtol=1e-11, x_scale='jac')
            y = ybase.copy(); y[free] = sol.x
            return float(sol.cost), dec(y)
        p_pin = p_orig.copy(); p_pin[ri] = rs_hf
        starts = [p_pin.copy()]
        q = p_pin.copy(); delta = rs_hf - p_orig[ri]
        if 'R1' in pn:
            j = pn.index('R1'); q[j] = np.clip(p_orig[j] - delta, lo[j], hi[j])
            starts.append(q.copy())
    else:  # floor
        lo2 = lo.copy(); hi2 = hi.copy(); lo2[ri] = max(lo[ri], 0.98 * rs_hf)
        lo_e2 = enc(lo2)
        free = list(range(len(pn)))

        def solve(p0):
            y0 = enc(np.clip(p0, lo2, hi))

            def resid(y):
                r = (m['z'](w, dec(y)) - z) * wt
                return np.concatenate([r.real, r.imag])
            sol = least_squares(resid, np.clip(y0, lo_e2, hi_e), bounds=(lo_e2, hi_e),
                                max_nfev=3000, xtol=1e-11, ftol=1e-11, gtol=1e-11, x_scale='jac')
            return float(sol.cost), dec(sol.x)
        starts = [p_orig.copy()]
        q = p_orig.copy(); delta = max(0.0, 0.98 * rs_hf - p_orig[ri]); q[ri] = max(p_orig[ri], 0.98 * rs_hf)
        if 'R1' in pn:
            j = pn.index('R1'); q[j] = np.clip(p_orig[j] - delta, lo[j], hi[j])
            starts.append(q.copy())

    rng = np.random.default_rng(seed)
    for kk in range(n_starts - len(starts)):
        sc = (0.1, 0.25, 0.5, 0.8, 1.2)[kk % 5]
        q = starts[1 if len(starts) > 1 else 0].copy()
        for j in free:
            if pn[j].startswith('n'):
                q[j] = np.clip(q[j] + rng.normal(0, 0.05 * sc), lo2[j], hi2[j])
            else:
                q[j] = np.clip(q[j] * np.exp(rng.normal(0, sc)), lo2[j], hi2[j])
        starts.append(q)
    best = None; costs = []
    for q in starts:
        try:
            c, p = solve(q)
            costs.append(c)
            if best is None or c < best[0]:
                best = (c, p)
        except Exception:
            costs.append(np.inf)
    if best is None:
        return dict(tag=tag, model=model, mode=mode, error='all starts failed')
    c, p = best
    # rel_se 计算（自由列；与 fit_decore._diag_from_p 同公式）
    import fit_core as fc2
    free_diag = [i for i in range(len(pn)) if not (mode == 'fix' and i == ri)]
    jac = np.zeros((n, len(free_diag)), float)
    for col, j in enumerate(free_diag):
        h = fc2.JAC_REL_STEP * abs(p[j]) if abs(p[j]) > 0 else 1e-6
        pp = p.copy(); pm = p.copy()
        pp[j] = min(max(p[j] + h, lo[j]), hi[j]); pm[j] = min(max(p[j] - h, lo[j]), hi[j])
        den = float(pp[j] - pm[j])
        if den == 0:
            continue
        rp = (m['z'](w, pp) - z) * wt; rm = (m['z'](w, pm) - z) * wt
        jac[:, col] = (np.concatenate([rp.real, rp.imag]) - np.concatenate([rm.real, rm.imag])) / den
    pf = p[free_diag]; pscale = np.maximum(np.abs(pf), 1e-30)
    Js = jac * pscale[None, :]
    C = np.linalg.pinv(Js.T @ Js, rcond=1e-12) * np.outer(pscale, pscale)
    s2 = 2.0 * c / max(n - k, 1)
    rel = {pn[j]: float(np.sqrt(max(C[col, col], 0)) * np.sqrt(s2) / max(abs(p[j]), 1e-30))
           for col, j in enumerate(free_diag)}
    ns = [p[i] for i, nm in enumerate(pn) if fc._cpe_index_name(nm)]
    hard = []
    if any(v <= 0.32 or v > 1.0 for v in ns):
        hard.append('CPE 指数贴界')
    for nm3, v3 in rel.items():
        if nm3.startswith('R') and v3 > 0.5:
            hard.append(f'{nm3} 标准误 ±{100*v3:.0f}%')
    rw = rwp(p)
    rss_w = (rw / 100.0) ** 2 * wsum2
    bic = float(n * np.log(max(rss_w / n, 1e-30)) + k * np.log(n))
    return dict(tag=tag, model=model, mode=mode, rs_hf=rs_hf, rs_fit=float(p[ri]),
                rwp_w=round(rw, 4), bic=round(bic, 2), baseline_rwp=round(rwp(p_orig), 4),
                rel_se_R={k_: round(v_, 3) for k_, v_ in rel.items() if k_.startswith('R')},
                params={k_: float(v_) for k_, v_ in zip(pn, p)},
                at_bound_params=[pn[i] for i in range(len(pn))
                                 if (lo[i] > 0 and p[i] <= lo[i] * 1.02) or p[i] >= hi[i] * 0.98],
                hard_after=hard, secs=round(time.time() - t0, 1))


def _work(job):
    tag, model, base_p, rs_hf, mode = job
    try:
        return constrained(tag, model, base_p, rs_hf, mode)
    except Exception:
        return dict(tag=tag, model=model, mode=mode, error=traceback.format_exc()[-400:])


def main():
    doc = json.loads(OUT.read_text(encoding='utf-8'))
    bases = doc.get('baselines') or []
    jobs = []
    for b in bases:
        if not b.get('p'):
            continue
        for mode in ('fix', 'floor'):
            jobs.append((b['tag'], b['model'], b['p'], b['rs_hf'], mode))
    with ProcessPoolExecutor(max_workers=8) as ex:
        res = list(ex.map(_work, jobs))
    for r in res:
        print({k: r.get(k) for k in ('tag', 'model', 'mode', 'baseline_rwp', 'rwp_w', 'rs_fit', 'rs_hf',
                                     'rel_se_R', 'at_bound_params', 'hard_after', 'secs', 'error') if k in r}, flush=True)
    doc['part_b_constrained'] = res
    doc['part_b_note'] = ('v2：修正虚部符号后用生产同款 z=zre - j*nzim；约束 Rs=rs_hf 或 Rs>=0.98*rs_hf；'
                          '起点含 p_orig 置约束 + Rs→R1 转移守恒起点 + 随机扰动')
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print('updated', OUT)


if __name__ == '__main__':
    main()

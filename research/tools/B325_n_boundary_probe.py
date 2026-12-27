# -*- coding: utf-8 -*-
"""n 边界探针：ZARC 与 RC 在 n∈[0.98,1] 的可辨识性与收益。

目的（B-3.2.6 前置证据，不改生产代码）：
  1. `rel_se(n)` 在 n 接近 1 时是否真的飙升——决定 CPE 硬门该按
     「n 的数值」还是「n 的可辨识性」判；
  2. ΔBIC(RC−ZARC) 何时穿过 6——决定降维门槛与内联窗口是否可能相交；
  3. 干净 n=1.0 时 ZARC 的 n 是否贴上界、标准误是否仍偏小
     （若是，SE 判据在 n=1 端失效，必须补「贴上界」判据）。

固定条件与 T8-a/b/c 完全一致：mid 网格(0.1–1e5, 80 点)、Rs=10、R=200、
τ=20 ms、seed=3301、60 dB、pool 与调用参数同 T8。只有 n 变。
噪声抽样模式与其他 n 共用（draw_sha1 应相同）。

用法：python B325_n_boundary_probe.py
输出：B325_n_boundary_probe.json
"""
import argparse
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, r'D:\bmdrt_fit\panel'):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import make_b325_matrix_batch1 as gen   # noqa: E402
import run_b325_batch1 as ex            # noqa: E402
import fit_engine as fe                 # noqa: E402

OUT_DEFAULT = os.path.join(HERE, 'B325_n_boundary_probe.json')
N_LIST = [0.98, 0.985, 0.99, 0.995, 0.998, 1.0]
POOL = ['V-K1-RC', 'V-K1-ZARC', 'V-K2-RC', 'V-K2-ZARC']
RS, R, TAU = 10.0, 200.0, 0.02
SEED = 3301
GRID = gen.GRIDS['mid']
N_BOUND_LO, N_BOUND_HI = 0.3, 1.0


def truth_params(n):
    """τ = (R·Q)^(1/n) ⇒ Q = τ^n / R。"""
    return dict(Rs=RS, R1=R, Q1=float(TAU ** n / R), n1=float(n))


def zarc_z(w, p):
    return p['Rs'] + p['R1'] / (1.0 + (1j * w * TAU) ** p['n1'])


def rc_z(w, p):
    return p['Rs'] + p['R1'] / (1.0 + 1j * w * p['R1'] * p['C1'])


def rel_rwp(z_fit, z_ref):
    den = np.maximum(np.abs(z_ref), 1e-300)
    return 100.0 * float(np.sqrt(np.mean(np.abs(z_fit - z_ref) ** 2 / den ** 2)))


def finite(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if np.isfinite(x) else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--snr', type=float, default=60.0)
    ap.add_argument('--out', default=OUT_DEFAULT)
    args = ap.parse_args()
    snr = args.snr
    w = 2 * np.pi * GRID
    rows = []
    for n in N_LIST:
        p_true = truth_params(n)
        z_true = np.asarray(zarc_z(w, p_true), complex)
        z_obs, obs_sha, draw_sha = gen.noisy_obs(z_true, snr, SEED)
        floor, expected = gen.rwp_budget(z_true, snr, 4)
        budget = max(3.0 * expected, 0.5)

        t0 = time.time()
        out = ex.call_fit_spectrum(GRID, z_obs.real, z_obs.imag,
                                   models=list(POOL), n_starts=10,
                                   auto=True, auto_L=False, zim_sign=1)
        dt = time.time() - t0
        dec, fits = out['dec'], out['fits']
        gates = dec.get('gates') or {}

        z_fit = fits.get('V-K1-ZARC') or {}
        rc_fit = fits.get('V-K1-RC') or {}
        p_z = z_fit.get('params') or {}
        p_rc = rc_fit.get('params') or {}
        se = z_fit.get('rel_se') or {}

        row = dict(
            n_truth=n,
            Q1=p_true['Q1'],
            obs_sha1=obs_sha, noise_draw_sha1=draw_sha,
            chosen=dec.get('chosen'),
            reason=dec.get('reason'),
            zarc=dict(
                n_fit=finite(p_z.get('n1')),
                rel_se_n1=finite(se.get('n1')),
                bic=finite(z_fit.get('bic')),
                rss_w=finite(z_fit.get('rss_w')),
                rwp_w=finite(z_fit.get('rwp_w')),
                rwp_vs_truth=finite(rel_rwp(
                    zarc_z(w, p_z), z_true)) if p_z.get('R1') else None,
                rel_se_R1=finite(se.get('R1')),
                hard=list((gates.get('V-K1-ZARC') or {}).get('hard') or []),
                warn=list((gates.get('V-K1-ZARC') or {}).get('warn') or []),
                n_at_upper=bool(p_z.get('n1') is not None
                                and float(p_z['n1']) >= N_BOUND_HI - 1e-3),
            ),
            rc=dict(
                bic=finite(rc_fit.get('bic')),
                rss_w=finite(rc_fit.get('rss_w')),
                rwp_w=finite(rc_fit.get('rwp_w')),
                rwp_vs_truth=finite(rel_rwp(
                    rc_z(w, p_rc), z_true)) if p_rc.get('C1') else None,
                params={k: finite(v) for k, v in p_rc.items()},
                hard=list((gates.get('V-K1-RC') or {}).get('hard') or []),
            ),
            delta_bic_rc_minus_zarc=None,
            budget=dict(noise_floor=floor, expected_fit=expected,
                        rwp_max=budget, nparam=4, n_points=int(len(GRID))),
            bic_best=(min(fits, key=lambda m: fits[m]['bic'])
                      if fits else None),
            elapsed_s=dt,
        )
        if row['zarc']['bic'] is not None and row['rc']['bic'] is not None:
            row['delta_bic_rc_minus_zarc'] = \
                row['rc']['bic'] - row['zarc']['bic']
        rows.append(row)
        print('n=%.3f  chosen=%-12s n_fit=%s rel_se=%s ΔBIC=%s'
              % (n, row['chosen'],
                 ('%.4f' % row['zarc']['n_fit']) if row['zarc']['n_fit'] else '-',
                 ('%.4f' % row['zarc']['rel_se_n1']) if row['zarc']['rel_se_n1'] is not None else '-',
                 ('%.1f' % row['delta_bic_rc_minus_zarc'])
                 if row['delta_bic_rc_minus_zarc'] is not None else '-'),
              flush=True)

    doc = dict(stage='B-3.2.6-pre', kind='N_BOUNDARY_PROBE',
               mode='EXECUTED_NO_PRODUCTION_CHANGE',
               note='只读生产代码；仅调用 fit_spectrum 探针，不改判据。',
               source_audit=ex.source_audit('n 边界探针执行时记录。'),
               fixed=dict(grid='mid', f_min=0.1, f_max=1e5, n_points=int(len(GRID)),
                          Rs=RS, R=R, tau=TAU, seed=SEED, snr_db=snr,
                          pool=POOL, n_starts=10,
                          n_fit_bounds=[N_BOUND_LO, N_BOUND_HI]),
               n_list=N_LIST, n_fit_calls=len(rows), rows=rows)
    with open(args.out, 'w', encoding='utf-8') as fh:
        json.dump(doc, fh, indent=2, ensure_ascii=False)
    print('written', args.out)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

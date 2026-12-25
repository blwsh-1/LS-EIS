# -*- coding: utf-8 -*-
"""R/Rs 贴有效上界硬门测试（2026-12-25 门控普查落地）。

覆盖：
1. custom 静态 bounds 模型（P-arcLpar）R2 贴上界 1e7 → hard 含「R2 贴上界」，不可被选；
   同一模型 R2 在界内 → 正常可被选，不加该门。
2. 非 custom 静态 bounds 模型（N-nested2-R）R2 贴上界 → 同样硬剔（覆盖全部模型）。
3. callable bounds 的 V 族：`_effective_bounds` 按谱的 w/z 求值，不用静态 1e7。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import fit_decide as fd
import fit_models as fm


def _q(R, fpk, n):
    return 1.0 / (R * (2 * np.pi * fpk) ** n)


def _mock_fit(m, vals, f):
    md = fm.MODELS[m]
    pn = md['param_names']
    p = np.array([vals[k] for k in pn], float)
    w = 2 * np.pi * f
    z = md['z'](w, p)
    fit = dict(
        params={k: float(vals[k]) for k in pn}, p=p, bic=-900.0, rmse=0.003,
        rwp=0.4, rwp_w=0.4, acf=0.05, zmodel=z,
        rel_se={k: 0.01 for k in pn}, max_corr=0.9, cond_number=1e3,
        q_bound=False, rs_at_lo=False, arc_at_lo=[], frac_best=1.0,
        opt={'converged': True}, band={'mid': 0.4}, skipped=False)
    return fit, z


def _hard(dec, m):
    return (dec.get('gates', {}).get(m) or {}).get('hard') or []


def test_custom_r_at_hi_is_hard_gate():
    f = np.logspace(-1, 5, 61)
    vals = dict(Rs=10.0, R1=40.0, Q1=_q(40.0, 10.0, 0.85), n1=0.85,
                L1=1e-4, R2=1e7)
    fit, z = _mock_fit('P-arcLpar', vals, f)
    dec = fd.decide({'P-arcLpar': fit}, z, f_peak=20.0, f=f,
                    allow_extrapolate=False, style='bmdrt')
    hard = _hard(dec, 'P-arcLpar')
    assert any('R2 贴上界' in h for h in hard), hard
    assert dec['chosen'] is None, dec['chosen']


def test_custom_r_inside_bound_not_gated():
    f = np.logspace(-1, 5, 61)
    vals = dict(Rs=10.0, R1=40.0, Q1=_q(40.0, 10.0, 0.85), n1=0.85,
                L1=1e-4, R2=500.0)
    fit, z = _mock_fit('P-arcLpar', vals, f)
    dec = fd.decide({'P-arcLpar': fit}, z, f_peak=20.0, f=f,
                    allow_extrapolate=False, style='bmdrt')
    hard = _hard(dec, 'P-arcLpar')
    assert not any('贴上界' in h for h in hard), hard
    assert dec['chosen'] == 'P-arcLpar', (dec['chosen'], hard)


def test_noncustom_r_at_hi_is_hard_gate():
    f = np.logspace(-1, 5, 61)
    vals = dict(Rs=10.0, R1=100.0, Q1=_q(100.0, 100.0, 0.9), n1=0.9,
                R2=1e7, Q2=_q(1e7, 0.1, 0.85), n2=0.85)
    fit, z = _mock_fit('N-nested2-R', vals, f)
    dec = fd.decide({'N-nested2-R': fit}, z, f_peak=20.0, f=f,
                    allow_extrapolate=False, style='bmdrt')
    hard = _hard(dec, 'N-nested2-R')
    assert any('R2 贴上界' in h for h in hard), hard
    assert dec['chosen'] is None, dec['chosen']


def test_effective_bounds_callable_uses_spectrum():
    f = np.logspace(-1, 5, 61)
    w = 2 * np.pi * f
    z = 10.0 + 1.0 / (1.0 + 1j * w * 1e-3)
    lo, hi = fd._effective_bounds(fm.MODELS['V-K2-ZARC'], f, z)
    assert lo is not None and hi is not None and len(hi) == 7
    # V 族 R 上界由谱尺度决定（min(1e7, 10·max|Z|)），不是静态 1e7
    assert hi[1] < 1e6 and hi[1] == min(1e7, 10.0 * float(np.max(np.abs(z))))


if __name__ == '__main__':
    test_custom_r_at_hi_is_hard_gate()
    test_custom_r_inside_bound_not_gated()
    test_noncustom_r_at_hi_is_hard_gate()
    test_effective_bounds_callable_uses_spectrum()
    print('ok')

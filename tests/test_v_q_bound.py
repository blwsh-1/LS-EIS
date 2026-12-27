# -*- coding: utf-8 -*-
"""V 族 Q 下界包络测试（Track 1，2026-12-27）。

覆盖：
1. 默认口径 Q_lo = tau_lo / r_max（n=1 端最小包络，与 _register_rc 一致），
   不再是 tau_lo**0.3 / r_max；
2. 环境变量 BMDRT_V_Q_ENV_EXP=0.3 能回旧口径（A/B 对照用，默认不影响）；
3. 合成 S007 式真值（Q 仅 1.11× 旧下界）在新口径下距下界留足余量，
   不会被「Q 贴界」误判。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import fit_models as fm


def _bounds_q(md, f, z):
    lo, hi = md['bounds'](2 * np.pi * np.asarray(f, float),
                          np.asarray(z, complex))
    pn = md['param_names']
    return {nm: (float(l), float(h)) for nm, l, h in zip(pn, lo, hi)}


def test_v_q_lower_bound_formula_new_vs_env_old():
    md = fm.MODELS['V-K1-ZARC']
    f = np.logspace(0, 5, 61)
    z = np.full_like(f, 200.0 + 0j)
    w = 2 * np.pi * f
    zmax = float(np.max(np.abs(z)))
    r_max = 10.0 * zmax
    tau_lo = 1.0 / float(np.max(w)) / 10.0
    old = os.environ.get('BMDRT_V_Q_ENV_EXP')
    try:
        os.environ.pop('BMDRT_V_Q_ENV_EXP', None)
        q_new = _bounds_q(md, f, z)['Q1'][0]
        assert np.isclose(q_new, tau_lo / r_max, rtol=1e-9), (q_new, tau_lo / r_max)
        os.environ['BMDRT_V_Q_ENV_EXP'] = '0.3'
        q_old = _bounds_q(md, f, z)['Q1'][0]
        assert np.isclose(q_old, tau_lo ** 0.3 / r_max, rtol=1e-9), q_old
        assert q_old > q_new * 1e3, (q_old, q_new)
    finally:
        if old is None:
            os.environ.pop('BMDRT_V_Q_ENV_EXP', None)
        else:
            os.environ['BMDRT_V_Q_ENV_EXP'] = old


def test_s007_truth_ok_under_new_bound_but_edge_under_old():
    md = fm.MODELS['V-K1-ZARC']
    f = np.logspace(0, 5, 61)
    # S007 真值量级：R1=215.45, Q1=4.5577e-6, n1=0.807；滤波近似 z≈Rs+R1
    z = np.full_like(f, 221.0 + 0j)
    q_truth = 4.5577e-6
    old = os.environ.get('BMDRT_V_Q_ENV_EXP')
    try:
        os.environ.pop('BMDRT_V_Q_ENV_EXP', None)
        lo, hi = _bounds_q(md, f, z)['Q1']
        frac = ((np.log10(q_truth) - np.log10(lo))
                / (np.log10(hi) - np.log10(lo)))
        assert frac > 0.05, frac          # 新口径：远离下界
        os.environ['BMDRT_V_Q_ENV_EXP'] = '0.3'
        lo0, hi0 = _bounds_q(md, f, z)['Q1']
        frac0 = ((np.log10(q_truth) - np.log10(lo0))
                 / (np.log10(hi0) - np.log10(lo0)))
        assert frac0 < 0.02, frac0        # 旧口径：真值落在 2% 贴界区
    finally:
        if old is None:
            os.environ.pop('BMDRT_V_Q_ENV_EXP', None)
        else:
            os.environ['BMDRT_V_Q_ENV_EXP'] = old

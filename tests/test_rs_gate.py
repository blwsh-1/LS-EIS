# -*- coding: utf-8 -*-
"""Rs 高频参考门与 detect_L 回退测试（2026-12-20）。

背景：独立版没有 bmdrt 的 bm_real，`_detect_L` 此前恒 False → auto_L 永不触发，
强感抗谱 V 池里没有 V-K*-L 候选；即便有，高频点 Im Z>>Re Z 时
median(Re z[-3:]) 被噪声主导，Rs 偏差门又把正确模型整池硬剔（9 条复杂谱 #8）。

覆盖：
1. `_detect_L` 在含串联 L 谱上 True、纯容抗谱上 False
2. `decide`：高频感抗端（Im z[-3:]>0 过半）时 Rs 偏差降级为告警、不硬剔，
   正确模型仍被选中；换回容抗端（参考有效）同一候选按原规则被硬剔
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
import fit_pipeline as fp
import fit_models as fm
from circuit_builder import build_circuit


def _q(R, fpk, n):
    return 1.0 / (R * (2 * np.pi * fpk) ** n)


def _inductive_case():
    md = build_circuit('R+L+(Q|R)')
    pn = md['param_names']
    vals = dict(Rs=10.0, L1=2e-4, R1=350.0, Q1=_q(350, 20, 0.90), n1=0.90)
    f = np.logspace(-2, 6, 61)
    z0 = md['z'](2 * np.pi * f, [vals[k] for k in pn])
    rng = np.random.default_rng(20261212)
    z = z0 * (1 + 0.003 * (rng.standard_normal(z0.shape)
                           + 1j * rng.standard_normal(z0.shape)))
    return f, z, vals, md, pn


def test_detect_L_fallback():
    f, z, *_ = _inductive_case()
    assert fp._detect_L(f, z) is True, '强串联 L 谱应判含感抗'
    md = build_circuit('R+(Q|R)')
    pn = md['param_names']
    v = dict(Rs=10.0, R1=300.0, Q1=_q(300, 10, 0.9), n1=0.9)
    f2 = np.logspace(-2, 5, 61)
    z2 = md['z'](2 * np.pi * f2, [v[k] for k in pn])
    assert fp._detect_L(f2, z2) is False, '纯容抗谱不应判含感抗'


def _mock_fits(md, vals, pn, z):
    m = 'V-K1-ZARC-L'
    p = np.array([vals[k] for k in pn], float)
    zm = md['z'](2 * np.pi * np.logspace(-2, 6, 61), p)
    fit = dict(
        params=dict(vals), p=p, bic=-500.0, rmse=0.0030,
        rwp=0.38, rwp_w=0.38, acf=0.05, zmodel=zm,
        rel_se={'Rs': 0.01, 'R1': 0.02, 'Q1': 0.03, 'n1': 0.02, 'L1': 0.01},
        max_corr=0.9, cond_number=1e3, q_bound=False, rs_at_lo=False,
        arc_at_lo=[], frac_best=1.0, opt={'converged': True},
        band={'mid': 0.38}, skipped=False)
    return {m: fit}, m


def test_rs_gate_downgraded_on_inductive_tail():
    f, z, vals, md, pn = _inductive_case()
    fits, m = _mock_fits(md, vals, pn, z)
    dec = fd.decide(fits, z, f_peak=20.0, f=f, allow_extrapolate=False,
                    style='bmdrt')
    hard = (dec.get('gates', {}).get(m) or {}).get('hard') or []
    assert not any('Rs 偏差' in h for h in hard), hard
    assert dec['chosen'] == m, (dec['chosen'], hard)
    warn = (dec['gates'][m] or {}).get('warn') or []
    assert any('高频感抗端' in w for w in warn), warn


def test_rs_gate_still_hard_on_capacitive_tail():
    f, z, vals, md, pn = _inductive_case()
    zc = z.real - 1j * z.imag          # 高频为容抗端（Im<0），rs_hf 参考有效
    fits, m = _mock_fits(md, vals, pn, zc)
    dec = fd.decide(fits, zc, f_peak=20.0, f=f, allow_extrapolate=False,
                    style='bmdrt')
    hard = (dec.get('gates', {}).get(m) or {}).get('hard') or []
    assert any('Rs 偏差' in h for h in hard), hard
    assert dec['chosen'] is None, dec['chosen']


if __name__ == '__main__':
    for _n, _fn in list(globals().items()):
        if _n.startswith('test_') and callable(_fn):
            _fn()
            print('PASS', _n)

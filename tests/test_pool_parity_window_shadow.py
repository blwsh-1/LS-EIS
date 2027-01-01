# -*- coding: utf-8 -*-
"""Stage A/B 对等性与窗口门控影子验证测试（2026-12-27 复核意见）。

全部开关默认关闭，不改生产默认行为；本测试用 try/finally 复原环境。
覆盖：
1. Stage A 候选池对等：默认池不含 V-K2-ZARC-W；BMDRT_POOL_PARITY=1 时
   V-K2-ZARC-W 与 X-QSER-K2-ZARC-W 同入 batch2（同数据/权重/预算/门控），
   且既有模型 seed 编号不漂移（parity 新增模型单独 900+ 槽位）。
2. Stage B 拓扑无关窗口证据接口：candidate_relaxation_scales /
   candidate_window_evidence 给 V 特殊弧与普通弧不同参数映射但同一判决标准；
   默认 X 特殊弧免检 _slow_tau/_tau_list，BMDRT_WINDOW_GATE_SHADOW=1 后
   X 与 V 在相同窗口证据下同时触发弧尾外推硬门。
3. 候选级风险不升级为整谱 window_insufficient（D1 语义收紧保持）。
4. σ→0 退化等价与 K1/K2 特殊弧尺度来源标记。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import numpy as np
import fit_decide as fd
import fit_models as fm
import fit_route as fr


def _env(key, val):
    old = os.environ.get(key)
    if val is None:
        os.environ.pop(key, None)
    else:
        os.environ[key] = val
    return old


def test_stage_a_pool_parity_default_off_and_batch2():
    _p = _env('BMDRT_POOL_PARITY', None)
    _q = _env('BMDRT_Q6_POOL', '0')
    try:
        assert not fr.pool_parity_enabled()
        pool_def, b1, b2 = fr.escalation_batches()
        assert 'V-K2-ZARC-W' not in pool_def
        assert 'X-QSER-K2-ZARC-W' in b2 and 'X-QSER-K2-ZARC-W' not in b1
    finally:
        _env('BMDRT_POOL_PARITY', _p)
        _env('BMDRT_Q6_POOL', _q)

    # parity=1 且 Q6=0：V-K2-ZARC-W 由 parity 补入批二，池 +1
    _p = _env('BMDRT_POOL_PARITY', '1')
    _q = _env('BMDRT_Q6_POOL', '0')
    try:
        assert fr.pool_parity_enabled()
        pool, b1, b2 = fr.escalation_batches()
        assert 'V-K2-ZARC-W' in pool and pool_def
        assert 'V-K2-ZARC-W' in b2 and 'V-K2-ZARC-W' not in b1
        assert len(pool) == len(pool_def) + 1
        assert sum(1 for m in pool if m.startswith('X-')) == 2
    finally:
        _env('BMDRT_POOL_PARITY', _p)
        _env('BMDRT_Q6_POOL', _q)

    # Q6 默认开：V-K2-ZARC-W 已在 Q6 批二证据池中（兼作 V 对等对照），
    # parity 开关不再改变池集合与大小；X 模型共 4 个（原 2 + Q6 新增 2）。
    pool_q6, b1q, b2q = fr.escalation_batches()
    assert 'V-K2-ZARC-W' in pool_q6 and 'V-K2-ZARC-W' in b2q
    assert sum(1 for m in pool_q6 if m.startswith('X-')) == 4


def test_stage_a_parity_does_not_shift_existing_seeds():
    """同谱同 seed_basis，开/关 parity 时既有模型 rwp 逐位一致。"""
    import fit_pipeline as fp
    f = np.logspace(-1, 5, 25)
    w = 2 * np.pi * f
    z = 5 + 100 / (1 + (1j * w * 100 * 1e-4) ** 0.9)
    rng = np.random.default_rng(11)
    z = z * (1 + 0.005 * (rng.standard_normal(f.size)
                          + 1j * rng.standard_normal(f.size)))
    models = ['V-K1-ZARC', 'V-K2-ZARC-W', 'P-arcRL',
              'X-QSER-K1-ZARC-W', 'X-QSER-K2-ZARC-W']
    old = _env('BMDRT_POOL_PARITY', None)
    try:
        a = fp.fit_spectrum(f, z.real, z.imag, models=models, auto=False,
                            n_starts=2, seed_basis=models)
    finally:
        _env('BMDRT_POOL_PARITY', old)
    old = _env('BMDRT_POOL_PARITY', '1')
    try:
        b = fp.fit_spectrum(f, z.real, z.imag, models=models, auto=False,
                            n_starts=2, seed_basis=models)
    finally:
        _env('BMDRT_POOL_PARITY', old)
    for m in models:
        assert a['fits'][m]['rwp_w'] == b['fits'][m]['rwp_w'], m


def test_stage_b_relaxation_scales_and_evidence_interface():
    f = np.logspace(-1, 5, 61)
    p_x = dict(Rs=9.0, R1=13002.2, Q1=4.98e-4, n1=0.7863, sigma1=126.8)
    p_v = dict(Rs=9.0, R1=13002.2, Q1=4.98e-4, n1=0.7863)
    sx = fd.candidate_relaxation_scales('X-QSER-K1-ZARC-W', p_x)
    sv = fd.candidate_relaxation_scales('V-K1-ZARC-W', p_v)
    assert sx and sv
    assert sx[0]['source'] == 'x_formal' and sv[0]['source'] == 'zarc'
    assert abs(sx[0]['tau'] - sv[0]['tau']) < 1e-9  # 同参数映射同尺度
    ex = fd.candidate_window_evidence('X-QSER-K1-ZARC-W', p_x, f)
    ev = fd.candidate_window_evidence('V-K1-ZARC-W', p_v, f)
    assert ex['tail_risk'] and ev['tail_risk']
    assert ex['in_window_support'] == ev['in_window_support'] == 'outside'
    assert ex['slowest_peak_hz'] < float(np.min(f)) / 2.0
    # C 弧与扩散有限 τ 也纳入同一接口
    sc = fd.candidate_relaxation_scales('P-par2-W', dict(R1=200.0, C1=1e-3))
    assert sc and sc[0]['source'] == 'rc'
    sd = fd.candidate_relaxation_scales('N-nested1-Ws', dict(taus1=3.0))
    assert sd and sd[0]['source'] == 'diff_tau'


def test_stage_b_x_special_arc_no_longer_exempt_under_shadow():
    """同窗口证据下 X 与 V 接受同一弧尾外推硬门；默认仍保持免检。"""
    import fit_pipeline as fp
    f = np.logspace(-1, 5, 61)
    w = 2 * np.pi * f
    p = np.array([9.0, 13002.2, 4.982e-4, 0.78627, 126.78])
    z = fm.MODELS['X-QSER-K1-ZARC-W']['z'](w, p)
    rng = np.random.default_rng(3)
    z = z * (1 + 0.003 * (rng.standard_normal(f.size)
                          + 1j * rng.standard_normal(f.size)))
    models = ['X-QSER-K1-ZARC-W', 'V-K1-ZARC-W']

    old = _env('BMDRT_WINDOW_GATE_SHADOW', None)
    try:
        assert not fd.window_gate_shadow_enabled()
        r0 = fp.fit_spectrum(f, z.real, z.imag, models=models, auto=True,
                             n_starts=2)
        g0 = r0['dec']['gates']
        assert any('弧尾外推' in h for h in g0['V-K1-ZARC-W']['hard'])
        assert not any('弧尾外推' in h for h in g0['X-QSER-K1-ZARC-W']['hard'])
        assert r0['dec']['chosen'] == 'X-QSER-K1-ZARC-W'
    finally:
        _env('BMDRT_WINDOW_GATE_SHADOW', old)

    old = _env('BMDRT_WINDOW_GATE_SHADOW', '1')
    try:
        assert fd.window_gate_shadow_enabled()
        r1 = fp.fit_spectrum(f, z.real, z.imag, models=models, auto=True,
                             n_starts=2)
        g1 = r1['dec']['gates']
        for m in models:
            assert any('弧尾外推' in h for h in g1[m]['hard']), (m, g1[m])
            cw = g1[m]['candidate_window']
            assert cw is not None and cw['tail_risk'] is True
        assert g1['X-QSER-K1-ZARC-W']['candidate_window']['slowest_source'] \
            == 'x_formal'
        # 候选级风险不得升级为整谱 window_insufficient
        dg = r1['dec']['state'] if 'state' in r1['dec'] else \
            fd.result_state(r1['dec'], f=f, z=z)
        # 本例两候选都被剔 → 无独立数据峰位证据时 diagnostics 仍只标候选级风险
        diag = fd._diagnostics(r1['dec'], 'C' if r1['dec']['chosen'] is None
                               else 'B', f=f, z=z)
        assert diag['window_risk_candidate_seen'] is True
    finally:
        _env('BMDRT_WINDOW_GATE_SHADOW', old)


def test_candidate_risk_does_not_upgrade_whole_spectrum():
    """一个候选弧尾外推、另一个健康时，整谱不得被判 window_insufficient。"""
    f = np.logspace(-1, 5, 61)
    z = 5 + 100 / (1 + (1j * 2 * np.pi * f * 0.01) ** 0.85)
    dec = dict(
        chosen='V-K1-ZARC-W', winner='V-K1-ZARC-W',
        gates={
            'X-QSER-K1-ZARC-W': dict(hard=['弧尾外推（模拟）'], warn=[]),
            'V-K1-ZARC-W': dict(hard=[], warn=[]),
        },
        ranking=[], keep=[], adopt=None,
    )
    d = fd._diagnostics(dec, 'A', f=f, z=z)
    assert d['window_risk_candidate_seen'] is True
    assert d['window_insufficient'] is False


def test_degenerate_sigma_zero_equivalence():
    """X-QSER 在扩散振幅 σ→0 时与同 K 的 V-K-ZARC 恒等（退化等价）。"""
    f = np.logspace(-1, 5, 61)
    w = 2 * np.pi * f
    for k in (1, 2):
        xm = f'X-QSER-K{k}-ZARC-W'
        vm = f'V-K{k}-ZARC-W'
        md = fm.MODELS[xm]
        names = md['param_names']
        base = dict(Rs=8.0, sigma1=0.0)
        for i in range(1, k + 1):
            base[f'R{i}'] = 80.0 + 40 * i
            base[f'Q{i}'] = 3e-4 / i
            base[f'n{i}'] = 0.8 + 0.03 * i
        px = np.array([base[n] for n in names], float)
        pn = list(fm.MODELS[vm]['param_names'])
        pv = np.array([base[n] for n in pn], float)
        zx = md['z'](w, px)
        zv = fm.MODELS[vm]['z'](w, pv)
        rel = float(np.max(np.abs(zx - zv) / np.maximum(np.abs(zv), 1e-30)))
        assert rel < 1e-10, (xm, vm, rel)

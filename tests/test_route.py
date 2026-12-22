# -*- coding: utf-8 -*-
"""指纹路由（AUTO）、混合池 auto_L、并联 (L|R) 初值的单元测试。"""
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / 'app' / 'panel', ROOT / 'app'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import fit_engine as fe          # noqa: E402
import fit_models as fm          # noqa: E402
import fit_route as fr           # noqa: E402


def _curve(model, f, **ov):
    w = 2 * np.pi * f
    md = fm.MODELS[model]
    pn = list(md['param_names'])
    zref = 5 + 100 / (1 + 1j * w * 1e-2)
    p = np.array(md['init'](w, zref), float)
    d = dict(zip(pn, p))
    d.update(ov)
    return md['z'](w, np.array([d[k] for k in pn]))


def test_series_l_feature_and_rule():
    f = np.logspace(-2, 5, 61)
    z0 = _curve('V-K1-ZARC', f)
    zl = _curve('V-K1-ZARC-L', f, L1=1e-4)
    ft0 = fr.extract_features(f, z0)
    ftl = fr.extract_features(f, zl)
    assert ftl['hf_phase'] > 8 and ft0['hf_phase'] <= 8, (ft0, ftl)
    sel0, _, fl0, _ = fr.route_models(f, z0)
    sell, _, fll, _ = fr.route_models(f, zl)
    assert not fl0.get('series_L') and all('-L' not in m for m in sel0)
    assert fll.get('series_L')
    for m in ('V-K1-ZARC-L', 'V-K2-ZARC-L', 'V-K3-ZARC-L'):
        assert m in sell, (m, sell)
    for m in ('V-K1-ZARC', 'V-K2-ZARC', 'V-K3-ZARC'):
        assert m in sell


def test_warburg_rule():
    f = np.logspace(-2, 5, 61)
    z = _curve('V-K1-ZARC-W', f)
    sel, why, flags, ft = fr.route_models(f, z)
    assert flags.get('warb'), ft
    assert 'V-K1-ZARC-W' in sel and 'P-RW' in sel
    z0 = _curve('V-K1-ZARC', f)
    _, _, fl0, _ = fr.route_models(f, z0)
    assert not fl0.get('warb')


def test_loop_rule():
    f = np.logspace(-2, 5, 61)
    z = _curve('P-arcRL', f, R3=10, L1=0.5)
    sel, why, flags, ft = fr.route_models(f, z)
    assert flags.get('loop'), ft
    assert ft['loop_amp'] > 0.02 and ft['loop_pts'] >= 2
    assert 'P-arcRL' in sel and 'P-3arcRL' in sel
    z0 = _curve('V-K1-ZARC', f)
    _, _, fl0, _ = fr.route_models(f, z0)
    assert not fl0.get('loop')


def test_need_escalate_policy():
    fits = {'m': {'rwp_w': 0.3}}
    r = dict(chosen='m', fits=fits)
    esc, why, meta = fr.need_escalate(dict(r, dec={'state': 'A'}),
                                      {'noise_est': 0.4})
    assert not esc, (esc, why)
    esc, why, _ = fr.need_escalate(dict(r, dec={'state': 'B'}),
                                   {'noise_est': 0.4})
    assert not esc, 'B 态但残差远低于阈值不应扩池'
    esc, why, _ = fr.need_escalate(dict(chosen='m', fits={'m': {'rwp_w': 1.2}},
                                        dec={'state': 'B'}),
                                   {'noise_est': 0.4})
    assert esc, 'B 态且残差 > 0.7×阈值应扩池'
    esc, why, _ = fr.need_escalate(dict(r, dec={'state': 'C'}),
                                   {'noise_est': 0.4})
    assert esc
    esc, why, _ = fr.need_escalate(dict(chosen=None, fits={},
                                        dec={'state': None}),
                                   {'noise_est': 0.4})
    assert esc


def test_auto_token_smoke():
    f = np.logspace(-1, 5, 51)
    rng = np.random.default_rng(7)
    z = _curve('V-K1-ZARC', f, Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9)
    z = z * (1 + 0.0015 * (rng.standard_normal(f.size)
                           + 1j * rng.standard_normal(f.size)))
    res = fe.fit_spectrum(f, z.real, z.imag, models=['AUTO'], auto=True,
                          n_starts=4)
    dec = res['dec']
    rt = dec.get('route') or {}
    assert rt.get('token') == 'AUTO', rt
    assert 'V-K1-ZARC' in rt.get('first_pool', []), rt
    assert res['chosen'] == 'V-K1-ZARC', (res['chosen'], dec.get('reason'))
    assert rt.get('escalated') is False, rt
    assert '指纹路由' in dec.get('reason', '')
    assert dec.get('unsampled_families') and 'X' in dec['unsampled_families']


def test_auto_escalation_branch():
    """强制扩池分支：只把扩池池缩小为 2 个模型，路径与元数据可测。"""
    f = np.logspace(-1, 5, 51)
    z = _curve('V-K1-ZARC', f, Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9)
    orig_need, orig_pool = fr.need_escalate, fr.escalation_pool
    orig_b = fr.escalation_batches
    try:
        fr.need_escalate = lambda res, ft: (
            True, ['forced'], {'state': 'C', 'rwp': 2.0, 'thr': 0.55})
        fr.escalation_pool = lambda extra=None, ft=None: ['V-K1-ZARC',
                                                          'V-K1-ZARC-W']
        fr.escalation_batches = lambda extra=None, ft=None: (
            ['V-K1-ZARC', 'V-K1-ZARC-W'], ['V-K1-ZARC', 'V-K1-ZARC-W'], [])
        res = fe.fit_spectrum(f, z.real, z.imag, models=['AUTO'], auto=True,
                              n_starts=4)
        dec = res['dec']
        rt = dec.get('route') or {}
        assert rt.get('escalated') is True, rt
        assert rt.get('esc_pool_n') == 2, rt
        assert '二档筛选池 2 模型' in dec.get('reason', ''), dec.get('reason')
        assert set(res['fits']) >= {'V-K1-ZARC', 'V-K1-ZARC-W'}
        # 分批元数据字段齐全（首轮/扩池/批一/批二/实跑/缓存/早停/来源）
        for k in ('first_n', 'esc_pool_n', 'batch1_n', 'batch2_n',
                  'batch1_ran', 'batch2_ran', 'actual_fits', 'cache_hits',
                  'early_stop', 'selected_from', 'final_selected'):
            assert k in rt, (k, rt)
        assert rt['batch2_n'] == 0 and rt['early_stop'] is False, rt
    finally:
        fr.need_escalate, fr.escalation_pool = orig_need, orig_pool
        fr.escalation_batches = orig_b


def test_mixed_pool_auto_l_adds_l():
    """混合池（V + P）也能在 detect_L 命中时补 V-K*-L（修 auto_L 盲区）。"""
    f = np.logspace(-2, 5, 61)
    z = _curve('V-K1-ZARC-L', f, Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9, L1=1e-4)
    res = fe.fit_spectrum(f, z.real, z.imag,
                          models=['V-K1-ZARC', 'P-RW'], auto=True, n_starts=4)
    assert res['dec'].get('auto_L') is True
    assert 'V-K1-ZARC-L' in res['fits']
    assert res['chosen'] == 'V-K1-ZARC-L', res['chosen']


def test_parallel_l_init_is_topology_aware():
    """(L|R) 并联支路的 L 初值不能再落到 1e-9（应 ≈ R/ω_mid）。"""
    import ls_topo
    m = ls_topo.compile_spec('R+(Q|R)+(Q|R)+(L|R)')
    f = np.logspace(-1, 5, 61)
    w = 2 * np.pi * f
    z = _curve('P-2arc-LR', f, L1=0.0955, R3=60.0)
    p = m.init_from(w, z)
    d = dict(zip(m.names, p))
    omid = math.sqrt(float(w.min()) * float(w.max()))
    span = float(np.ptp(z.real))
    expect = max(span / 2.0, 1e-3) / omid
    assert d['L1'] > 1e-3, d
    assert abs(d['L1'] - expect) / expect < 0.05, (d['L1'], expect)
    # 串联 L 仍走原口径（高频 Im/ω）
    m2 = ls_topo.compile_spec('R+(Q|R)+L')
    z2 = _curve('V-K1-ZARC-L', f, Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9,
                L1=1e-4)
    d2 = dict(zip(m2.names, m2.init_from(w, z2)))
    assert 0.5e-4 < d2['L1'] < 2e-4, d2


def test_p_arc_l_drt_structured_starts():
    """P 弧内 RL（Q,n,R 布局）的 DRT 结构化起点：L 挂高频弧 + 4 档 L 初值。

    修复前 P-3arcRL 在 S079 这类 fc>fp（无 Im>0 回环）的谱上只靠随机起点
    撞盆地（0.9–2.1%，随池内 seed 变），修复后单模型 0.43% A。
    """
    import fit_decide as fd
    assert fd._drt_p_layout('P-3arcRL') == [1, 2, 3]
    assert fd._drt_p_layout('P-arcRL') == [1, 2]
    assert fd._drt_p_layout('P-arcRL1') == [1]
    assert fd._drt_p_layout('P-3branch') is None
    assert fd._drt_p_layout('V-K3-ZARC') is None

    f = np.logspace(-1, 5, 51)
    w = 2 * np.pi * f
    md = fm.MODELS['P-3arcRL']
    pn = list(md['param_names'])
    d = dict(Rs=10.0, R1=66.86, Q1=0.00214, n1=0.9223, R2=251.19,
             Q2=4e-5, n2=0.8806, R3=161.26, Q3=2e-5, n3=0.7827, L1=0.0368)
    z = md['z'](w, np.array([d[n] for n in pn], float))
    res = fe.fit_spectrum(f, z.real, z.imag, models=['P-3arcRL'], auto=True)
    assert res['chosen'] == 'P-3arcRL', res['chosen']
    assert res['fits']['P-3arcRL']['rwp_w'] < 1.0, res['fits']['P-3arcRL']['rwp_w']
    rt = res['fits']['P-3arcRL'].get('opt') or {}
    # 结构化起点计入了 n_struct（DRT 4 + base/随机兜底）
    assert (rt.get('n_struct') or 0) >= 4, rt


def test_p39_parallel_l_model():
    """P-arcLpar（弧内并联 L∥R，PPT P39）入库，单模型在自己拓扑上到噪声底。"""
    import fit_decide as fd
    assert 'P-arcLpar' in fm.FAMILY_MODELS['P']
    assert fd._drt_p_layout('P-arcLpar') is None   # L 在中间，不走末弧 L1 布局
    md = fm.MODELS['P-arcLpar']
    assert md['circuit'] == 'R+(Q|(R+(L|R)))'
    f = np.logspace(-1, 5, 51)
    w = 2 * np.pi * f
    pn = list(md['param_names'])
    d = dict(Rs=10.0, Q1=1e-3, n1=0.9, R1=50.0, L1=0.5, R2=100.0)
    z = md['z'](w, np.array([d[n] for n in pn], float))
    res = fe.fit_spectrum(f, z.real, z.imag, models=['P-arcLpar'], auto=True)
    assert res['chosen'] == 'P-arcLpar', res['chosen']
    assert res['fits']['P-arcLpar']['rwp_w'] < 1.5, res['fits']['P-arcLpar']['rwp_w']


def test_need_escalate_threshold_policy():
    """P9 决策表：C/D 必扩；Rwp > max(1.40·ne, 0.5) 扩；A/B 干净可停。

    旧口径（0.95·ne，无否决）已被 p9_v1 替换：旧 d2 噪声估计对光滑低噪谱
    高估 1.36–1.87×，导致 0.95 乘子既误扩（ne 高）又放过 G14/G15 类
    （d2 虚高 → 阈值虚高但 rwp 没到）。新口径用局域二次噪声 + 1.40 乘子
    + 残差结构否决，见 P9 任务书 §2–§3。
    """
    # B 态、ne=0.9 → 阈值 max(1.26,0.5)；rwp=0.85 在阈值下，不扩
    res = dict(chosen='m', fits={'m': {'rwp_w': 0.85}}, dec={'state': 'B'})
    esc, why, meta = fr.need_escalate(res, {'noise_est': 0.9})
    assert not esc and abs(meta['thr'] - 1.26) < 1e-9, (esc, why, meta)
    assert meta['why'] == 'stop' and meta['k'] == 1.40, meta
    # 同噪声，rwp=1.30 超阈值 → 扩（rwp 分支）
    res = dict(chosen='m', fits={'m': {'rwp_w': 1.30}}, dec={'state': 'B'})
    esc, why, meta = fr.need_escalate(res, {'noise_est': 0.9})
    assert esc and meta['why'] == 'rwp', (esc, why, meta)
    # A 态、ne=0.3 → 1.40×0.3=0.42 低于 floor，阈值 0.5；0.7 超阈值 → 扩
    res = dict(chosen='m', fits={'m': {'rwp_w': 0.7}}, dec={'state': 'A'})
    esc, why, meta = fr.need_escalate(res, {'noise_est': 0.3})
    assert esc and meta['thr'] == 0.5 and meta['why'] == 'rwp', (esc, why, meta)
    # C/D 态无论残差多低都要扩池
    for st in ('C', 'D', None):
        res = dict(chosen='m', fits={'m': {'rwp_w': 0.1}}, dec={'state': st})
        esc, _, meta = fr.need_escalate(res, {'noise_est': 0.9})
        assert esc and meta['why'] == 'hard', (st, meta)
    # 缺口谱 G14/G15 的首轮值（局域二次噪声 0.260/0.364）仍必须扩池
    for rwp, ne in ((0.5963, 0.260), (0.7303, 0.364)):
        res = dict(chosen='m', fits={'m': {'rwp_w': rwp}}, dec={'state': 'A'})
        esc, _, meta = fr.need_escalate(res, {'noise_est': ne})
        assert esc, (rwp, ne, meta)


def test_noise_est_local_beats_d2():
    """局域二次+杠杆校正噪声估计：0.3/0.6/1.0% 三层比值中位≈1，旧 d2 高估。"""
    rng = np.random.default_rng(11)
    f = np.logspace(-1, 5, 51)
    w = 2 * np.pi * f
    zc = 5 + 100 / (1 + 1j * w * 1e-2)
    ratios = []
    for lvl in (0.003, 0.006, 0.010):
        vals = []
        for _ in range(40):
            z = zc * (1 + lvl * (rng.standard_normal(f.size)
                                 + 1j * rng.standard_normal(f.size)))
            ne = fr.noise_est_local(f, z)
            vals.append(ne / (lvl * 100.0))
        med = float(np.median(vals))
        ratios.append(med)
        assert 0.75 < med < 1.35, (lvl, med)
        assert fr.noise_est_d2(f, z) > fr.noise_est_local(f, z), lvl
    # n < 5 返回 None（调用方回退 d2）
    assert fr.noise_est_local(f[:4], zc[:4]) is None
    # 特征里同时给出新旧两口径，noise_est 采用局域二次
    z = zc * (1 + 0.006 * (rng.standard_normal(f.size)
                           + 1j * rng.standard_normal(f.size)))
    ft = fr.extract_features(f, z)
    assert ft['noise_est'] is not None and ft['noise_d2'] is not None
    assert ft['noise_est'] < ft['noise_d2'], ft


def test_need_escalate_residual_veto():
    """A 态早停必须由残差结构提供否决：干净残差不扩，结构命中必扩。

    在一条精确的 V-K1-ZARC 曲线上人为叠加不同形状的「残差」当 zmodel，
    检查 acf/band/trend/run 指标与 veto 命中是否按口径触发。
    """
    f = np.logspace(-1, 5, 51)
    z = _curve('V-K1-ZARC', f, Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9)
    ft = {'noise_est': 0.4}
    # (1) 白噪声残差（≈噪声底）：A 且 rwp 低 → 不扩
    rng = np.random.default_rng(3)
    zm = z * (1 + 0.003 * (rng.standard_normal(f.size)
                           + 1j * rng.standard_normal(f.size)))
    res = dict(f=f, z=z, chosen='m', dec={'state': 'A'},
               fits={'m': {'rwp_w': 0.30, 'zmodel': zm}})
    esc, why, meta = fr.need_escalate(res, ft)
    assert not esc, (esc, why, meta)
    assert meta['veto'] == [] and meta['resid'] is not None, meta
    # (1b) 幅度在噪声底以内的「残差」：形状指标再高也不否决（幅度地板）
    zm0 = z * (1 + 0.0015 * np.sin(np.pi * np.linspace(0, 1, f.size)))
    res0 = dict(f=f, z=z, chosen='m', dec={'state': 'A'},
                fits={'m': {'rwp_w': 0.30, 'zmodel': zm0}})
    esc0, why0, meta0 = fr.need_escalate(res0, ft)
    assert not esc0 and meta0['veto'] == [], (esc0, why0, meta0)
    # (2) 中频弧形系统残差（零均值、强自相关、幅度≈噪声的 2 倍）：rwp 低也
    #     命中形状否决 → 扩
    u = np.linspace(0, 1, f.size)
    dev = 0.008 * np.sin(np.pi * u) * (1 + 0.0j)
    zm2 = z * (1 + dev + 0.0j)
    res2 = dict(f=f, z=z, chosen='m', dec={'state': 'A'},
                fits={'m': {'rwp_w': 0.30, 'zmodel': zm2}})
    esc2, why2, meta2 = fr.need_escalate(res2, ft)
    assert meta2['veto'], meta2
    assert esc2 and meta2['why'] == 'veto', (esc2, why2, meta2)
    # (3) B 态同样受否决约束（B 不享受 A 态早停）
    res3 = dict(res2, dec={'state': 'B'})
    esc3, why3, meta3 = fr.need_escalate(res3, ft)
    assert esc3 and meta3['why'] == 'veto', (esc3, why3, meta3)
    # (4) 低频尾部单调趋势：trend 命中
    dev_t = 0.012 * (u - 0.5)
    zm4 = z * (1 + dev_t)
    res4 = dict(f=f, z=z, chosen='m', dec={'state': 'A'},
                fits={'m': {'rwp_w': 0.30, 'zmodel': zm4}})
    esc4, _, meta4 = fr.need_escalate(res4, ft)
    assert 'trend' in meta4['veto'], meta4
    # (5) 残差结构阈值口径（与反事实脚本一致，联合校准点 0.65/2.5/0.30/0.28）
    assert fr.veto_reason(dict(acf=0.64, bmr_loc=1.5, trend=0.1, run=0.1)) == []
    assert fr.veto_reason(dict(acf=0.65, bmr_loc=1.5, trend=0.1,
                               run=0.1)) == ['acf']
    assert fr.veto_reason(dict(acf=0.1, bmr_loc=2.5, trend=0.30,
                               run=0.28)) == ['bmr', 'trend', 'run']
    # 幅度在噪声底内（bmr<1）→ 形状指标不否决
    assert fr.veto_reason(dict(acf=0.9, bmr_loc=0.8, trend=0.9,
                               run=0.9)) == []


def test_p9_rollback_switch(monkeypatch=None):
    """BMDRT_ROUTE_P9=0 回退旧口径（0.95·ne、无否决）。"""
    import os
    old = os.environ.get('BMDRT_ROUTE_P9')
    try:
        os.environ['BMDRT_ROUTE_P9'] = '0'
        res = dict(chosen='m', fits={'m': {'rwp_w': 0.87}}, dec={'state': 'B'})
        esc, why, meta = fr.need_escalate(res, {'noise_est': 0.9})
        assert esc and abs(meta['thr'] - 0.855) < 1e-9, (esc, why, meta)
        assert meta['why'] == 'rwp' and meta['veto'] == [], meta
        ft = fr.extract_features(np.logspace(-1, 5, 51),
                                 _curve('V-K1-ZARC', np.logspace(-1, 5, 51)))
        assert ft['noise_est'] == ft['noise_d2'], ft
    finally:
        if old is None:
            os.environ.pop('BMDRT_ROUTE_P9', None)
        else:
            os.environ['BMDRT_ROUTE_P9'] = old


def test_escalation_pool_screened_core_not_full():
    """二档筛选池：P 族非 W 模型（含不可辨识弧内 L）+ 少量 V/NA 核心；
    阻塞/电容尾时才剔除 W 类 P 模型；绝不等于 V+NA+P 全族。"""
    pool = fr.escalation_pool()
    assert 15 <= len(pool) <= 20, (len(pool), pool)
    for m in ('P-arcRL', 'P-3arcRL', 'P-arcRL1', 'P-arcLpar',
              'P-3branch', 'P-ads', 'P-RW', 'T17_bmdrt_nested1',
              'T16_bmdrt_nested2', 'N-nested2-R', 'V-K1-ZARC-W'):
        assert m in pool, m
    assert all(m in fm.MODELS for m in pool)
    # 全族模型不应整族进二档：K2/K3 扩散组合、RC、K4 等明显无关不常驻
    for m in ('V-K2-ZARC-Ws', 'V-K4-ZARC', 'V-K1-RC', 'V-K1-ZARC-L',
              'X-RSER-K1-ZARC-W', 'T18_bmdrt_nested3'):
        assert m not in pool, m
    # 明确阻塞/电容尾：剔除要求 Warburg 尾的 P 模型（明显矛盾），弧内 L 仍保留
    pool_b = fr.escalation_pool(ft={'blocked': True})
    assert len(pool_b) == len(pool) - 3, pool_b
    for m in ('P-RW', 'P-2arc-Win', 'P-par2-W'):
        assert m not in pool_b, m
    for m in ('P-arcRL', 'P-3arcRL', 'P-arcLpar'):
        assert m in pool_b, m
    # extra（首轮候选）并入，去重且存在
    p2 = fr.escalation_pool(extra=['V-K1-ZARC', 'P-arcRL', 'V-K1-ZARC'],
                            ft={'blocked': True})
    assert 'V-K1-ZARC' in p2 and p2.count('P-arcRL') == 1

def test_detect_L_phase_rule_no_kk_fallback():
    """P9 P0-3：detect_L 只看高频符号/相位，不再用 Lin-KK L_fit 回退触发。

    K1L 谱（hf_phase 远高于 8°）必命中；纯容抗谱（hf_phase≈0）不命中，
    即使 Lin-KK 自由拟合给 L_fit 为正也不补；dec 里 kk_diag 只作诊断。
    """
    import fit_pipeline as fp
    f = np.logspace(-2, 5, 61)
    z0 = _curve('V-K1-ZARC', f, Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9)
    zl = _curve('V-K1-ZARC-L', f, Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9, L1=1e-4)
    assert fp._detect_L(f, zl) is True
    assert fp._detect_L(f, z0) is False
    # 纯容抗谱（hf_phase≈0、最高3点 Im<0）上模拟 Lin-KK 给正 L_fit：
    # 旧口径会回退触发设为 True；P9 起必须仍为 False
    hp = float(np.degrees(np.median(np.angle(z0[-max(4, int(0.2 * f.size)):]))))
    assert hp < 8.0, hp
    import ls_kk
    orig = ls_kk.lin_kk
    try:
        ls_kk.lin_kk = lambda *a, **k: {'L_fit': 1e-3, 'C_fit': None}
        assert fp._detect_L(f, z0) is False, 'Lin-KK 回退触发必须已移除'
    finally:
        ls_kk.lin_kk = orig
    kd = fp._kk_diag(f, z0)
    assert kd and 'L_fit' in kd and 'P9' in kd.get('note', ''), kd


def test_detect_L_missing_hf_or_short_window():
    """高频点缺失（只剩低频段）或点数不足：不崩溃、按现有判据给结论。"""
    import fit_pipeline as fp
    f = np.logspace(-2, 5, 61)
    z0 = _curve('V-K1-ZARC', f, Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9)
    zl = _curve('V-K1-ZARC-L', f, Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9, L1=1e-4)
    # 截掉最高频 25% 点（感抗信息在高频；剩 46 点仍含部分高频）
    k = int(0.75 * f.size)
    assert isinstance(fp._detect_L(f[:k], zl[:k]), bool)
    # 极短频窗（5 点）：不崩
    assert isinstance(fp._detect_L(f[:5], z0[:5]), bool)
    assert isinstance(fp._detect_L(f[:2], z0[:2]), bool)
    # 纯短路数据（3 点 Im>0 过半）→ 命中最高3点判据
    f3 = np.array([1e3, 1e4, 1e5])
    z3 = np.array([1 + 1j, 1 + 2j, 1 + 3j], complex)
    assert fp._detect_L(f3, z3) is True


def test_auto_l_records_diag_and_reason():
    """AUTO 路由下 auto_L 的 reason 与 kk_diag 字段落到 dec。"""
    f = np.logspace(-1, 5, 51)
    z = _curve('V-K1-ZARC-L', f, Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9, L1=1e-4)
    # 单轮混合池（不走 AUTO 扩池），dec 即首轮结果
    res = fe.fit_spectrum(f, z.real, z.imag, models=['V-K1-ZARC', 'P-RW'],
                          auto=True, n_starts=4)
    dec = res['dec']
    assert dec.get('auto_L') is True, dec.get('reason')
    assert 'Im>0' in (dec.get('auto_L_why') or '') or '相位' in (
        dec.get('auto_L_why') or ''), dec.get('auto_L_why')
    assert '8° 非物理结论' in dec.get('reason', ''), dec.get('reason')
    kd = dec.get('kk_diag')
    assert kd and 'L_fit' in kd, kd

def test_fit_cache_key_and_hits():
    """统一拟合缓存：同谱同配置命中、深拷贝隔离、配置/种子不同则不同键。"""
    import fit_cache as fc
    from fit_core import fit_one
    f = np.logspace(-1, 5, 51)
    w = 2 * np.pi * f
    md = fm.MODELS['V-K1-ZARC']
    pn = list(md['param_names'])
    zref = 5 + 100 / (1 + 1j * w * 1e-2)
    p = md['init'](w, zref)
    z = md['z'](w, np.asarray(p, float))
    fc.reset()
    k1 = fc.fit_cache_key(f, z, 'V-K1-ZARC', n_starts=4, seed=101)
    k2 = fc.fit_cache_key(f, z, 'V-K1-ZARC', n_starts=4, seed=101)
    k3 = fc.fit_cache_key(f, z, 'V-K1-ZARC', n_starts=4, seed=102)
    k4 = fc.fit_cache_key(f, z, 'V-K2-ZARC', n_starts=4, seed=101)
    assert k1 == k2 and k1 != k3 and k1 != k4, (k1, k3, k4)
    a = fc.fit_one_cached(w, z, 'V-K1-ZARC', n_starts=4, seed=101)
    b = fc.fit_one_cached(w, z, 'V-K1-ZARC', n_starts=4, seed=101)
    assert a.get('cache_hit') is False and b.get('cache_hit') is True
    assert a['bic'] == b['bic'] and np.allclose(a['p'], b['p'])
    a['p'][0] = -999.0
    assert b['p'][0] != -999.0, '命中必须返回深拷贝'
    st = fc.stats()
    assert st['hits'] == 1 and st['misses'] == 1 and st['size'] == 1, st
    # 键含预处理/模型/算法版本：版本号变则整批失效
    old_prep = fc.PREP_VERSION
    try:
        fc.PREP_VERSION = 'test_bump'
        k5 = fc.fit_cache_key(f, z, 'V-K1-ZARC', n_starts=4, seed=101)
        assert k5 != k1
        assert fc.fit_one_cached(w, z, 'V-K1-ZARC', n_starts=4,
                                 seed=101).get('cache_hit') is False
    finally:
        fc.PREP_VERSION = old_prep


def test_fit_cache_key_absolute_scale_and_constraints():
    """Stage A 缓存键补全：绝对尺度、顺序、参数约束、算法开关都要进键。

    7 项口径（对应用户审查清单）：
      1) 同谱同配置命中（已有 test_fit_cache_key_and_hits 覆盖，这里复核）；
      2) f×10 不得命中（旧 `_q` 按自身 max 归一化 → 曾碰撞）；
      3) Z×100 不得命中；
      4) 改频率顺序（同一组值重排）不得命中；
      5) 改参数约束（模型 bounds 变化）不得命中；
      6) 改预处理版本（PREP_VERSION bump）不得命中；
      7) seed 变化正确隔离（不同 seed 不同键、同 seed 命中）。
    另外：算法开关（fit_core.LOGSPACE_FIT）切换也必须换键，防 env 切了却
    复用旧解。
    """
    import fit_cache as fc
    import fit_core as fcore
    f = np.logspace(-1, 5, 41)
    w = 2 * np.pi * f
    md = fm.MODELS['V-K1-ZARC']
    pn = list(md['param_names'])
    zref = 5 + 100 / (1 + 1j * w * 1e-2)
    p = md['init'](w, zref)
    z = md['z'](w, np.asarray(p, float))

    k0 = fc.fit_cache_key(f, z, 'V-K1-ZARC', n_starts=4, seed=101)
    # 1) 重复同输入 → 同键；2) f×10；3) Z×100；4) 顺序变化
    assert k0 == fc.fit_cache_key(f, z, 'V-K1-ZARC', n_starts=4, seed=101)
    assert k0 != fc.fit_cache_key(f * 10, z, 'V-K1-ZARC', n_starts=4, seed=101), \
        'f×10 必须换键（旧键按自身 max 归一化会碰撞）'
    assert k0 != fc.fit_cache_key(f, z * 100, 'V-K1-ZARC', n_starts=4,
                                  seed=101), 'Z×100 必须换键'
    assert k0 != fc.fit_cache_key(f[::-1], z[::-1], 'V-K1-ZARC', n_starts=4,
                                  seed=101), '顺序变化必须换键'
    assert k0 != fc.fit_cache_key(f, z[::-1], 'V-K1-ZARC', n_starts=4,
                                  seed=101), '仅 z 顺序变化也须换键'
    # 7) seed 隔离
    assert k0 != fc.fit_cache_key(f, z, 'V-K1-ZARC', n_starts=4, seed=102)
    # 5) 参数约束：改 bounds（静态列表）→ 换键
    md0 = fm.MODELS['V-K1-ZARC']
    old_b = md0['bounds']
    try:
        lo, hi = old_b(w, z)
        md0['bounds'] = (list(lo), [x * 2 for x in hi])
        k_b = fc.fit_cache_key(f, z, 'V-K1-ZARC', n_starts=4, seed=101)
        assert k_b != k0, 'bounds 变化必须换键'
        md0['bounds'] = old_b
        assert fc.fit_cache_key(f, z, 'V-K1-ZARC', n_starts=4,
                                seed=101) == k0, 'bounds 恢复后键应复原'
    finally:
        md0['bounds'] = old_b
    # 6) 预处理版本
    old_prep = fc.PREP_VERSION
    try:
        fc.PREP_VERSION = 'stageA_test_bump'
        assert fc.fit_cache_key(f, z, 'V-K1-ZARC', n_starts=4,
                                seed=101) != k0
    finally:
        fc.PREP_VERSION = old_prep
    # 算法开关（env 切换）也必须换键
    old_ls = fcore.LOGSPACE_FIT
    try:
        fcore.LOGSPACE_FIT = not old_ls
        assert fc.fit_cache_key(f, z, 'V-K1-ZARC', n_starts=4,
                                seed=101) != k0, 'LOGSPACE_FIT 切换必须换键'
    finally:
        fcore.LOGSPACE_FIT = old_ls
    # 端到端：f×10 / Z×100 不得命中缓存
    fc.reset()
    a = fc.fit_one_cached(w, z, 'V-K1-ZARC', n_starts=4, seed=101)
    b = fc.fit_one_cached(w * 10, z, 'V-K1-ZARC', n_starts=4, seed=101)
    c = fc.fit_one_cached(w, z * 100, 'V-K1-ZARC', n_starts=4, seed=101)
    assert a.get('cache_hit') is False
    assert b.get('cache_hit') is False, 'f×10 不得命中旧缓存'
    assert c.get('cache_hit') is False, 'Z×100 不得命中旧缓存'
    st = fc.stats()
    assert st['hits'] == 0 and st['misses'] == 3 and st['size'] == 3, st
    # 同输入第二次命中
    d = fc.fit_one_cached(w, z, 'V-K1-ZARC', n_starts=4, seed=101)
    assert d.get('cache_hit') is True


def test_p9_rollback_full_behavior():
    """Stage A 回滚完整性：BMDRT_ROUTE_P9=0 须恢复旧版候选池/判据/route 字段。

    覆盖旧测试只测 need_escalate 阈值的缺口：
      - `_detect_L` 回滚走旧 bm_real/Lin-KK 回退（非感抗谱也补 -L）；
      - `escalation_pool` 回滚保持 8400856 的 core→extra 顺序；
      - `route` 字段集回到旧版 12 个（无 confidence/noise_d2/veto/early_stop）；
      - `need_escalate` 回滚 why 列表为旧版两条独立判断语义。
    """
    import os
    import fit_pipeline as fp
    old = os.environ.get('BMDRT_ROUTE_P9')
    f = np.logspace(-2, 5, 61)
    z0 = _curve('V-K1-ZARC', f, Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9)
    zl = _curve('V-K1-ZARC-L', f, Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9, L1=1e-4)
    try:
        os.environ['BMDRT_ROUTE_P9'] = '0'
        # 1) 旧 detect_L：Lin-KK 回退在纯容抗谱上也可能判 True（旧行为）
        assert fp._detect_L(f, zl) is True
        assert isinstance(fp._detect_L(f, z0), bool)
        # 2) 旧池顺序：core 在前、extra 在后
        pool = fr.escalation_pool(extra=['V-K1-ZARC'], ft={'blocked': False})
        assert pool[0] == 'P-3branch', pool[:3]
        assert pool.index('V-K1-ZARC') > pool.index('N-nested2-R')
        # 3) 旧 pool 与 P9 pool 集合相同（只差顺序）
        os.environ['BMDRT_ROUTE_P9'] = '1'
        pool_p9 = fr.escalation_pool(extra=['V-K1-ZARC'],
                                     ft={'blocked': False})
        assert set(pool) == set(pool_p9) and pool != pool_p9
        # 4) 旧 need_escalate why 语义：C 态 + 超阈值会同时列出两条
        os.environ['BMDRT_ROUTE_P9'] = '0'
        res = dict(chosen='m', fits={'m': {'rwp_w': 2.0}}, dec={'state': 'C'})
        esc, why, meta = fr.need_escalate(res, {'noise_est': 0.5})
        assert esc and len(why) == 2 and meta['veto'] == [], (esc, why, meta)
        # 5) 端到端：回滚 route 字段集 = 旧版 12 键，无 P9 字段
        import fit_engine as fe
        z = z0 * (1 + 0.0015 * (np.random.default_rng(7).standard_normal(61)
                                + 1j * np.random.default_rng(8).standard_normal(61)))
        r = fe.fit_spectrum(f, z.real, z.imag, models=['AUTO'], auto=True,
                            n_starts=4)
        rt = r['dec'].get('route') or {}
        assert rt.get('policy') == 'fingerprint_v3', rt.get('policy')
        old_keys = {'token', 'policy', 'flags', 'first_pool', 'first_n', 'why',
                    'noise_est', 'threshold', 'first_state', 'first_rwp',
                    'escalated', 'esc_reason'}
        assert set(rt.keys()) == old_keys, sorted(rt.keys())
        assert 'confidence' not in (rt.get('flags') or {})
        assert 'detect_L 判含感抗' in r['dec'].get('reason', '') or \
            '指纹路由' in r['dec'].get('reason', '')
    finally:
        if old is None:
            os.environ.pop('BMDRT_ROUTE_P9', None)
        else:
            os.environ['BMDRT_ROUTE_P9'] = old


def test_escalation_batches_split():
    """二档池拆批：批一 13 个核心 + 首轮，批二 7 个剩余；合起来等于旧 pool。"""
    pool = fr.escalation_pool()
    p2, b1, b2 = fr.escalation_batches()
    assert p2 == pool and len(p2) == len(b1) + len(b2), (len(p2), len(b1), len(b2))
    for m in ('P-arcRL', 'P-3arcRL', 'P-arcRL1', 'P-arcLpar', 'P-3branch',
              'P-ads', 'P-arcRL-mix', 'P-2arc-LR', 'V-K1-ZARC-W',
              'N-nested1-W', 'N-nested1-Ws', 'T16_bmdrt_nested2',
              'T17_bmdrt_nested1'):
        assert m in b1, m
    for m in ('P-RW', 'P-2arc-Win', 'P-par2-W', 'N-nested2-R',
              'N-nested1-Wo', 'P-4branch', 'T15_bmdrt_adr'):
        assert m in b2, m
    # 首轮候选并入批一；blocked 时 W 类从批二剔除
    _p, b1x, b2x = fr.escalation_batches(extra=['V-K1-ZARC', 'P-arcRL'],
                                         ft={'blocked': True})
    assert 'V-K1-ZARC' in b1x and b1x.count('P-arcRL') == 1
    assert not (set(b2x) & {'P-RW', 'P-2arc-Win', 'P-par2-W'})


def test_early_stop_check_rules():
    """批一早停判据：残差干净 + Rwp 达标 + 批内无更优解释 + 首轮 A 稳定。"""
    f = np.logspace(-1, 5, 51)
    z = _curve('V-K1-ZARC', f, Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9)
    ft = {'noise_est': 0.4}
    rng = np.random.default_rng(17)
    zm = z * (1 + 0.002 * (rng.standard_normal(f.size)
                           + 1j * rng.standard_normal(f.size)))
    res = dict(f=f, z=z, chosen='m', dec={'state': 'A',
                                          'admissible': ['m', 'n']},
               fits={'m': {'rwp_w': 0.35, 'zmodel': zm},
                     'n': {'rwp_w': 0.365, 'zmodel': zm}})
    ok, fail, meta = fr.early_stop_check(res, ft)
    assert ok and fail == [], (fail, meta)
    # 批内存在明显更优候选（超过 10% 差距）→ 不停
    res['fits']['n']['rwp_w'] = 0.30
    ok, fail, meta = fr.early_stop_check(res, ft)
    assert not ok and any('批内最优' in x for x in fail), (fail, meta)
    # Rwp 高于 1.50×噪声 → 不停（0.4×1.5=0.6，故取 0.70）
    res['fits']['m']['rwp_w'] = 0.70
    res['fits']['n']['rwp_w'] = 0.70
    ok, fail, meta = fr.early_stop_check(res, ft)
    assert not ok and any('Rwp' in x for x in fail), (fail, meta)
    # 残差结构未清 → 不停
    res['fits']['m']['rwp_w'] = 0.35
    res['fits']['n']['rwp_w'] = 0.35
    zbad = z * (1 + 0.02 * np.sin(np.pi * np.linspace(0, 1, f.size)))
    res['fits']['m']['zmodel'] = zbad
    ok, fail, meta = fr.early_stop_check(res, ft)
    assert not ok and any('残差结构未清' in x for x in fail), (fail, meta)
    # 首轮 A 态 chosen 变了 → 不停
    res['fits']['m']['zmodel'] = zm
    ok, fail, meta = fr.early_stop_check(
        res, ft, first=dict(state='A', chosen='other', rwp=0.35),
        first_pool=['other', 'm'])
    assert not ok and any('chosen 变化' in x for x in fail), (fail, meta)
    # 非 A/B 态 → 不停
    res['dec']['state'] = 'C'
    ok, fail, _ = fr.early_stop_check(res, ft)
    assert not ok

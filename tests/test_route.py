# -*- coding: utf-8 -*-
"""指纹路由（AUTO）、混合池 auto_L、并联 (L|R) 初值的单元测试。"""
import math
import os
import sys
from pathlib import Path

import numpy as np

# task 5：磁盘拟合缓存默认开启；本文件断言「首次必须 miss / 命中计数」，
# 独立运行时也不能读到上一轮留在 data/cache 的条目（run_all 已统一关闭）。
os.environ.setdefault('BMDRT_FIT_CACHE_DIR', '')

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
    # Q5（q5_v1）：低噪声区（ne<0.5）的 B 态（候选不可区分）不再单独允许停
    esc, why, meta = fr.need_escalate(dict(r, dec={'state': 'B'}),
                                      {'noise_est': 0.4})
    assert esc and meta['why'] == 'uncertain', (esc, why, meta)
    # ne>=0.5 时 B 态仍可按 rwp 停
    esc, why, _ = fr.need_escalate(dict(r, dec={'state': 'B'}),
                                   {'noise_est': 0.6})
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
    assert 26 <= len(pool) <= 30, (len(pool), pool)  # Q6 批二扩池后默认 28
    for m in ('P-arcRL', 'P-3arcRL', 'P-arcRL1', 'P-arcLpar',
              'P-3branch', 'P-ads', 'P-RW', 'T17_bmdrt_nested1',
              'T16_bmdrt_nested2', 'N-nested2-R', 'V-K1-ZARC-W',
              'X-QSER-K1-ZARC-W', 'X-QSER-K2-ZARC-W'):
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
    # task 5：缓存键/命中写进 result_meta，随结果可追溯
    assert a['cache_source'] == 'fit' and b['cache_source'] == 'mem', (
        a.get('cache_source'), b.get('cache_source'))
    ca, cb = a['result_meta'].get('cache'), b['result_meta'].get('cache')
    assert ca and cb and ca['key'] == cb['key'] == a.get('cache_key')
    assert ca['hit'] is False and cb['hit'] is True, (ca, cb)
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
        # 3) 旧 pool 与 P9 pool：回滚池保持旧集合（不含 2026-12-27 接入的 X），
        #    P9 池 = 回滚池 ∪ X_POOL_MODELS（顺序也不同）
        os.environ['BMDRT_ROUTE_P9'] = '1'
        pool_p9 = fr.escalation_pool(extra=['V-K1-ZARC'],
                                     ft={'blocked': False})
        assert set(pool_p9) == (set(pool) | set(fr.X_POOL_MODELS)
                               | set(fr.Q6_B2_MODELS)), (
            sorted(set(pool_p9) - set(pool)), sorted(set(pool) - set(pool_p9)))
        assert pool != pool_p9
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
    """二档池拆批：批一核心 14 + 3 哨兵 + 首轮，批二 3 低优先级；合起来等于旧 pool。

    Stage B（2026-12-22）：必要竞争哨兵 N-nested2-R / P-2arc-Win / P-par2-W
    进批一；Track 2（2026-12-27）把 N-nested1-Wo 从批二升入批一；剩余低优先级
    P-4branch / T15 / P-RW 留批二。
    """
    pool = fr.escalation_pool()
    p2, b1, b2 = fr.escalation_batches()
    assert p2 == pool and len(p2) == len(b1) + len(b2), (len(p2), len(b1), len(b2))
    for m in ('P-arcRL', 'P-3arcRL', 'P-arcRL1', 'P-arcLpar', 'P-3branch',
              'P-ads', 'P-arcRL-mix', 'P-2arc-LR', 'V-K1-ZARC-W',
              'N-nested1-W', 'N-nested1-Ws', 'N-nested1-Wo',
              'T16_bmdrt_nested2', 'T17_bmdrt_nested1'):
        assert m in b1, m
    # 必要竞争哨兵在批一（未跑不得宣称已排除）
    for m in fr.SENTINEL_MODELS:
        assert m in b1, m
    assert 'N-nested2-R' in b1 and 'P-2arc-Win' in b1 and 'P-par2-W' in b1
    for m in ('P-RW', 'P-4branch', 'T15_bmdrt_adr',
              'X-QSER-K1-ZARC-W', 'X-QSER-K2-ZARC-W'):
        assert m in b2, m
    assert 'N-nested1-Wo' not in b2
    assert len(b1) == 17 and len(b2) == 11 and len(p2) == 28, (len(b1), len(b2))
    for m in fr.Q6_B2_MODELS:
        assert m in b2 and m not in b1, m
    # Q6 回滚：BMDRT_Q6_POOL=0 恢复 b1=17 / b2=5 / pool=22
    _old_q6 = os.environ.get('BMDRT_Q6_POOL')
    os.environ['BMDRT_Q6_POOL'] = '0'
    try:
        _pq, b1q, b2q = fr.escalation_batches()
        assert len(b1q) == 17 and len(b2q) == 5 and len(_pq) == 22
        assert all(m not in _pq for m in fr.Q6_B2_MODELS)
    finally:
        if _old_q6 is None:
            os.environ.pop('BMDRT_Q6_POOL', None)
        else:
            os.environ['BMDRT_Q6_POOL'] = _old_q6
    assert set(b1) | set(b2) == set(p2) and not (set(b1) & set(b2))
    # 首轮候选并入批一；blocked 时 W 类（含哨兵 P-2arc-Win）从池里剔除
    _p, b1x, b2x = fr.escalation_batches(extra=['V-K1-ZARC', 'P-arcRL'],
                                         ft={'blocked': True})
    assert 'V-K1-ZARC' in b1x and b1x.count('P-arcRL') == 1
    assert not (set(b1x) & {'P-RW', 'P-2arc-Win', 'P-par2-W'})
    assert not (set(b2x) & {'P-RW', 'P-2arc-Win', 'P-par2-W'})
    assert 'N-nested2-R' in b1x, 'NA 哨兵不受 blocked 影响'


def test_early_stop_check_rules():
    """批一早停判据：残差干净 + Rwp 达标 + 批内无更优解释 + 首轮 A 稳定
    + Stage B 必要竞争哨兵已跑（未跑不得宣称已排除）。"""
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
    # Stage B：哨兵没跑 → 不能宣称已排除竞争拓扑（默认哨兵集合）
    ok, fail, meta = fr.early_stop_check(res, ft)
    assert not ok and meta.get('competition_ok') is False, (fail, meta)
    assert set(meta.get('unrun_sentinels') or []) == set(fr.SENTINEL_MODELS)
    assert any('哨兵未运行' in x for x in fail), fail
    assert meta.get('stopped_by') == 'competition'
    # 哨兵都跑了（rwp 不比 chosen 好）→ 通过
    res['fits']['N-nested2-R'] = {'rwp_w': 0.42, 'zmodel': zm}
    res['fits']['P-2arc-Win'] = {'rwp_w': 0.45, 'zmodel': zm}
    res['fits']['P-par2-W'] = {'rwp_w': 0.46, 'zmodel': zm}
    ok, fail, meta = fr.early_stop_check(res, ft)
    assert ok and fail == [], (fail, meta)
    assert meta.get('competition_ok') is True and meta['unrun_sentinels'] == []
    assert meta['competition']['best_model'] == 'm'
    assert all(c[0] != 'm' for c in meta['competition']['competitors'])
    # 哨兵里有一个被剪枝（skipped）→ 视为没跑 → 不停
    res['fits']['N-nested2-R'] = {'rwp_w': None, 'skipped': True}
    ok, fail, meta = fr.early_stop_check(res, ft)
    assert not ok and 'N-nested2-R' in meta['unrun_sentinels'], (fail, meta)
    res['fits']['N-nested2-R'] = {'rwp_w': 0.42, 'zmodel': zm}
    # 批内存在明显更优候选（超过 10% 差距）→ 不停
    res['fits']['n']['rwp_w'] = 0.30
    ok, fail, meta = fr.early_stop_check(res, ft)
    assert not ok and any('批内最优' in x for x in fail), (fail, meta)
    # 哨兵 rwp 明显优于 chosen（>10%）且可采纳 → 批内最优/竞争集合都抓到
    res['fits']['n']['rwp_w'] = 0.36
    res['fits']['N-nested2-R']['rwp_w'] = 0.30
    res['dec']['admissible'] = ['m', 'n', 'N-nested2-R']
    ok, fail, meta = fr.early_stop_check(res, ft)
    assert not ok and any('批内最优' in x for x in fail), (fail, meta)
    assert any(c[0] == 'N-nested2-R' for c in meta['competition']['competitors'])
    assert meta['competition']['best_model'] == 'N-nested2-R'
    res['fits']['N-nested2-R']['rwp_w'] = 0.42
    res['dec']['admissible'] = ['m', 'n']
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
    # 非 A/B 态 → 不停；此时哨兵已跑，不得把已跑哨兵写成未跑
    res['dec']['state'] = 'C'
    ok, fail, meta = fr.early_stop_check(res, ft)
    assert not ok and meta.get('stopped_by') == 'state'
    assert meta['unrun_sentinels'] == [] and meta['competition_ok'] is True, meta
    # 状态 C 且哨兵确实未跑 → 照实列出（保持保守口径）
    res_c = dict(res, fits={'m': {'rwp_w': 0.35, 'zmodel': zm}},
                 dec={'state': 'C', 'admissible': []})
    ok, fail, meta = fr.early_stop_check(res_c, ft)
    assert not ok and set(meta['unrun_sentinels']) == set(fr.SENTINEL_MODELS)
    assert meta['competition_ok'] is False
    # 硬门剔除的候选不算竞争（gates.hard 非空 → 不在可采纳集合）
    res['dec']['state'] = 'A'
    res['dec']['admissible'] = ['m']
    res['fits']['n']['rwp_w'] = 0.30
    res['fits']['n']['zmodel'] = zm
    res['dec']['gates'] = {'n': {'hard': ['多起点不稳']}}
    ok, fail, meta = fr.early_stop_check(res, ft)
    assert ok, (fail, meta)
    assert all(c[0] != 'n' for c in meta['competition']['competitors'])


def test_early_stop_sentinel_blocks_search_claim():
    """Stage B：未跑哨兵的池不能早停宣称『搜索完成』；池里没有的哨兵不要求。

    blocked 边界的 P-2arc-Win 不在池里（证据矛盾剔除），只要求 N-nested2-R。
    """
    f = np.logspace(-1, 5, 51)
    z = _curve('V-K1-ZARC', f, Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9)
    ft = {'noise_est': 0.4}
    rng = np.random.default_rng(17)
    zm = z * (1 + 0.002 * (rng.standard_normal(f.size)
                           + 1j * rng.standard_normal(f.size)))
    res = dict(f=f, z=z, chosen='m', dec={'state': 'A', 'admissible': ['m']},
               fits={'m': {'rwp_w': 0.35, 'zmodel': zm},
                     'N-nested2-R': {'rwp_w': 0.40, 'zmodel': zm}})
    ok, fail, meta = fr.early_stop_check(res, ft,
                                         sentinels=('N-nested2-R',))
    assert ok and meta['competition_ok'] is True, (fail, meta)
    # 池里给了 sentinels 但模型未出现在 fits → 未跑
    ok, fail, meta = fr.early_stop_check(
        res, ft, sentinels=('N-nested2-R', 'P-2arc-Win'))
    assert not ok and meta['unrun_sentinels'] == ['P-2arc-Win'], (fail, meta)


# ---------------------------------------------------------------------------
# Stage B 永久回归与人工构造测试（早停保护升级）
# ---------------------------------------------------------------------------
def _fixture(name):
    """读取 tests/fixtures/<name>（S066/S097 固件谱 + 真值，供永久回归）。"""
    import json
    p = Path(__file__).resolve().parent / 'fixtures' / name
    return json.loads(p.read_text(encoding='utf-8'))


def test_s066_early_stop_regression():
    """S066_arcRL_v5：早停保护的永久回归样本（Stage B P1）。

    批一最好 P-3branch B 1.4326 > 早停线 1.314（1.5×0.876）→ 不停 → 跑批二；
    批二 N-nested2-R A 1.4508 按状态优先取代批一 B（A 优于 B）；
    若把 1.50 放宽到 1.70 会误停，此测试即守住该边界。
    2026-12-25：R/Rs 贴有效上界硬门后 P-3branch（R2=1e7）被硬剔，不再进入
    早停竞争集；chosen/状态/早停结果不变，竞争基准改为 N-nested2-R 1.4508。

    同时守住 Stage B：哨兵 N-nested2-R / P-2arc-Win 已在批一（b1 20 个，
    含 2026-12-27 Track 2 升入的 N-nested1-Wo），搜索边界字段如实：
    full_pool / search_complete=True / unrun=[]。
    """
    fx = _fixture('s066_arcRL_v5.json')
    f = np.asarray(fx['f'], float)
    zre = np.asarray(fx['zre'], float)
    zim = np.asarray(fx['zim'], float)
    z = zre + 1j * zim
    sel, why, flags, ft = fr.route_models(f, z)
    assert sel == ['V-K1-ZARC', 'V-K2-ZARC', 'V-K3-ZARC'], sel
    pool, b1, b2 = fr.escalation_batches(sel, ft=ft)
    assert len(pool) == 31 and len(b1) == 20 and len(b2) == 11
    assert set(fr.X_POOL_MODELS) <= set(b2)
    assert set(fr.Q6_B2_MODELS) <= set(b2)
    assert 'N-nested1-Wo' in b1
    assert set(fr.SENTINEL_MODELS) <= set(b1), '哨兵必须在批一'
    res = fe.fit_spectrum(f, zre, zim, models=['AUTO'])
    dec = res['dec']
    rt = dec['route']
    # 首轮 V-K2-ZARC A 1.5637 → Rwp 超 1.40×0.876=1.226 → 扩池
    assert rt['first_state'] == 'A' and rt['first_rwp'] == 1.5637
    assert rt['escalated'] is True
    assert rt['early_stop'] is False, 'S066 必须走到批二（1.50 不能误停）'
    assert any('1.45' in x or '1.433' in x for x in rt['early_stop_reasons']), \
        rt['early_stop_reasons']
    assert rt['batch1_ran'] == 17 and rt['batch2_ran'] == 11, rt  # Q6 批二 11 模型
    # Stage B：N-nested2-R 已进批一（哨兵），故最终选中来源是 batch1
    assert rt['selected_from'] == 'batch1', rt['selected_from']
    assert res['chosen'] == 'N-nested2-R' and dec.get('state') == 'A'
    assert abs(float(res['fits']['N-nested2-R']['rwp_w']) - 1.4508) < 0.002
    # Stage B 搜索边界：整池跑完 = 搜索完整
    assert rt['search_scope'] == 'full_pool'
    assert rt['search_complete'] is True
    assert rt['unrun_models'] == []
    # 批一早停明细：其实测到批二哨兵已跑、批内最优 P-3branch 1.4326
    det = rt['early_stop_detail']
    assert det['stopped_by'] == 'conditions'
    assert det['competition_ok'] is True and det['unrun_sentinels'] == []
    comp = det['competition']
    # 2026-12-25 R/Rs 贴有效上界硬门落地后：批一原最优 P-3branch（R2=1e7 贴
    # 上界，退化为开路/纯电抗支路）已被硬剔，不再作为早停竞争候选；早停仍
    # 由 chosen N-nested2-R 1.4508 > 1.314 判"不停"（reasons 中 1.45）。
    g3 = (dec.get('gates') or {}).get('P-3branch') or {}
    assert any('R2 贴上界' in h for h in (g3.get('hard') or [])), g3
    assert comp['best_model'] == 'N-nested2-R', comp
    assert abs(comp['best'] - 1.4508) < 0.002
    assert all(c[0] != 'P-3branch' for c in comp['competitors']), comp
    assert any(c[0] == 'P-2arc-Win' for c in comp['competitors']), comp
    # chosen 本身（N-nested2-R）不进竞争者列表；批二哨兵 P-2arc-Win 在批一已跑
    assert all(c[0] != 'N-nested2-R' for c in comp['competitors']), comp
    assert 'N-nested2-R' in res['fits'] and 'P-2arc-Win' in res['fits']


def test_s097_batch1_sentinel_keeps_competitive_topology():
    """S097_p03_v6（Stage B 哨兵依据样本）：N-nested2-R / P-2arc-Win 进批一后，
    批一即选出 A 态 0.4296 并可早停；旧批次（两模型在批二）会早停在
    P-arcRL B 0.4378 而错过更优拓扑（旧重放证据见 p9_early_stop_verify.json）。

    这里守住两件事：
      - 哨兵在批一，批一 chosen 即最终 chosen（不再靠批二兜底）；
      - 早停时如实写 search_scope='batch1_only'、search_complete=False、
        unrun_models=b2（批二低优先级未跑，不得宣称搜索完成；Track 2 后
        b2=3 个：P-4branch / T15_bmdrt_adr / P-RW，N-nested1-Wo 已在批一）。
    """
    fx = _fixture('s097_p03_v6.json')
    f = np.asarray(fx['f'], float)
    zre = np.asarray(fx['zre'], float)
    zim = np.asarray(fx['zim'], float)
    res = fe.fit_spectrum(f, zre, zim, models=['AUTO'])
    dec = res['dec']
    rt = dec['route']
    assert res['chosen'] == 'N-nested2-R' and dec.get('state') == 'A'
    assert abs(float(res['fits']['N-nested2-R']['rwp_w']) - 0.4296) < 0.002
    assert rt['early_stop'] is True
    assert rt['batch1_n'] == 20 and rt['batch2_n'] == 11
    assert rt['batch2_ran'] == 0, '早停后不得再跑批二'
    assert rt['selected_from'] == 'batch1'
    assert rt['search_scope'] == 'batch1_only'
    assert rt['search_complete'] is False
    _b2s = set(fr.escalation_batches(rt['first_pool'])[2])
    assert set(rt['unrun_models']) == _b2s - set(res['fits'].keys()), rt['unrun_models']
    assert set(fr.Q6_B2_MODELS) <= set(rt['unrun_models'])
    det = rt['early_stop_detail']
    assert det['competition_ok'] is True and det['unrun_sentinels'] == []
    # 批内最优与 chosen 0.4296 并列（差 <1e-6，gain=0.0）；最优者必在可采纳集
    assert abs(det['competition']['best'] - 0.4296) < 0.002
    assert det['competition']['gain'] == 0.0
    assert det['competition']['best_model'] in (dec.get('admissible') or []), det
    assert any(c[0] == 'P-2arc-Win' for c in det['competition']['competitors'])


def test_artificial_batch1_gap_under_10pct_stops_and_declares_scope():
    """人工构造 1/3：批一差距 <10% 且条件满足 → 早停，但**不**宣称搜索完成。

    用单阶段伪造的拟合结果（不跑真拟合，快）：批一 chosen m 0.500，
    批内最接近的竞争者 0.475（差 5.0% < 10%），哨兵都已跑且不比 chosen 优；
    批二仍有 5 个低优先级模型未跑 → early_stop=True，search_scope=batch1_only，
    search_complete=False，unrun_models=批二清单。
    """
    import fit_pipeline as fp
    f = np.logspace(-1, 5, 51)
    w = 2 * np.pi * f
    md = fm.MODELS['V-K1-ZARC']
    pn = list(md['param_names'])
    d = dict(zip(pn, md['init'](w, 5 + 100 / (1 + 1j * w * 1e-2))))
    d.update(Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9)
    z = md['z'](w, np.array([d[k] for k in pn], float))
    rng = np.random.default_rng(7)
    zn = z * (1 + 0.0015 * (rng.standard_normal(f.size)
                            + 1j * rng.standard_normal(f.size)))
    sel, why, flags, ft = fr.route_models(f, zn)
    pool, b1, b2 = fr.escalation_batches(sel, ft=ft)

    def _stage(models, chosen, state, adm, spec):
        fits = {}
        for m, (rwp, bic, clean) in spec.items():
            zm = zn if clean else zn * (
                1 + 0.08 * np.sin(np.pi * np.linspace(0, 1, f.size)))
            fits[m] = dict(rwp_w=rwp, bic=bic, zmodel=zm, skipped=False)
        gates = {m: {'hard': []} for m in spec}
        return dict(chosen=chosen, fits=fits, f=f, z=zn, fit_counts=dict(
            actual=0, cache=0), dec=dict(state=state, admissible=adm,
                                         equivalent=[], gates=gates,
                                         reason='fake'))

    base = {m: (0.9, -800.0, True) for m in sel}
    first = _stage(sel, sel[0], 'C', [sel[1]], base)
    # 批一：chosen P-3branch 0.500（A），P-arcRL 0.475（差 5%，同可采纳），
    #       两哨兵已跑且更差（0.55 / 0.56），其他参与模型 0.9
    b1_spec = {**{m: (0.9, -800.0, True) for m in b1}}
    b1_spec.update({'P-3branch': (0.500, -1000.0, True),
                    'P-arcRL': (0.475, -1002.0, True),
                    'N-nested2-R': (0.550, -990.0, True),
                    'P-2arc-Win': (0.560, -988.0, True),
                    'P-par2-W': (0.570, -986.0, True)})
    b1_res = _stage(b1, 'P-3branch', 'A',
                    ['P-arcRL', 'P-3branch', 'N-nested2-R', 'P-2arc-Win'],
                    b1_spec)
    # 批二若被跑：不应改变（这里不应跑到；给出同值兜底以防分支写错）
    full_spec = dict(b1_spec)
    full = _stage(pool, 'P-3branch', 'A', ['P-arcRL', 'P-3branch'], full_spec)

    calls = []

    def fake(f_, zre_, zim_, models=None, **kw):
        ms = set(models or [])
        calls.append(len(ms))
        if ms == set(sel):
            return first
        if ms == set(b1):
            return b1_res
        if ms == set(pool):
            return full
        raise AssertionError('unexpected models n=%d' % len(ms))

    orig = fp.fit_spectrum
    fp.fit_spectrum = fake
    try:
        res = fe.fit_spectrum(f, zn.real, zn.imag, models=['AUTO'])
        rt = res['dec']['route']
        assert rt['early_stop'] is True, rt['early_stop_reasons']
        assert calls == [len(sel), len(b1)], calls   # 没跑批二
        assert rt['batch2_ran'] == 0
        assert rt['search_scope'] == 'batch1_only'
        assert rt['search_complete'] is False
        assert rt['unrun_models'] == list(b2), rt['unrun_models']
        det = rt['early_stop_detail']
        assert det['competition_ok'] is True
        assert det['competition']['best'] == 0.475
        assert det['competition']['best_model'] == 'P-arcRL'
        # chosen 0.500 相对批内最优 0.475 差 5.26% < 10% → 第 4 条通过
        assert abs(det['competition']['gain'] - (0.5 / 0.475 - 1)) < 1e-3
        assert any(c[0] == 'P-arcRL' for c in det['competition']['competitors'])
        assert det['stopped_by'] == 'none'
    finally:
        fp.fit_spectrum = orig


def test_artificial_batch2_improves_10_20pct_blocks_stop():
    """人工构造 2/3：批一差距在 10–20% 之间（略超 EARLY_STOP_GAP）→ 必须跑批二。

    批一 chosen m 0.500、批内最优 P-arcRL 0.441（chosen 劣 13.4%，在 10–20%
    区间内）；若早停会丢 10–20% 的 rwp 改善。判据第 4 条必须拒绝早停，
    route 写 batch2_ran>0、search_scope='full_pool'、search_complete=True。
    批二（伪造）中哨兵/低优先级无更优 → 最终 chosen 仍批一模型。
    """
    import fit_pipeline as fp
    f = np.logspace(-1, 5, 51)
    w = 2 * np.pi * f
    md = fm.MODELS['V-K1-ZARC']
    pn = list(md['param_names'])
    d = dict(zip(pn, md['init'](w, 5 + 100 / (1 + 1j * w * 1e-2))))
    d.update(Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9)
    z = md['z'](w, np.array([d[k] for k in pn], float))
    rng = np.random.default_rng(7)
    zn = z * (1 + 0.0015 * (rng.standard_normal(f.size)
                            + 1j * rng.standard_normal(f.size)))
    sel, why, flags, ft = fr.route_models(f, zn)
    pool, b1, b2 = fr.escalation_batches(sel, ft=ft)

    def _stage(chosen, state, adm, spec):
        fits = {m: dict(rwp_w=rwp, bic=bic, zmodel=zn, skipped=False)
                for m, (rwp, bic) in spec.items()}
        gates = {m: {'hard': []} for m in spec}
        return dict(chosen=chosen, fits=fits, f=f, z=zn,
                    fit_counts=dict(actual=0, cache=0),
                    dec=dict(state=state, admissible=adm, equivalent=[],
                             gates=gates, reason='fake'))

    base = {m: (0.9, -800.0) for m in sel}
    first = _stage(sel[0], 'C', [sel[1]], base)
    b1_spec = {**{m: (0.9, -800.0) for m in b1}}
    b1_spec.update({'P-3branch': (0.500, -1000.0),   # chosen
                    'P-arcRL': (0.441, -1005.0),     # 批内最优，chosen 劣 13.4%
                    'N-nested2-R': (0.550, -990.0),
                    'P-2arc-Win': (0.560, -988.0),
                    'P-par2-W': (0.570, -986.0)})
    b1_res = _stage('P-3branch', 'A',
                    ['P-arcRL', 'P-3branch', 'N-nested2-R', 'P-2arc-Win'],
                    b1_spec)
    full_spec = {**b1_spec, **{m: (0.93, -790.0) for m in b2}}
    full = _stage('P-3branch', 'A', ['P-arcRL', 'P-3branch'], full_spec)

    calls = []

    def fake(f_, zre_, zim_, models=None, **kw):
        ms = set(models or [])
        calls.append(len(ms))
        if ms == set(sel):
            return first
        if ms == set(b1):
            return b1_res
        if ms == set(pool):
            return full
        raise AssertionError('unexpected models n=%d' % len(ms))

    orig = fp.fit_spectrum
    fp.fit_spectrum = fake
    try:
        res = fe.fit_spectrum(f, zn.real, zn.imag, models=['AUTO'])
        rt = res['dec']['route']
        assert rt['early_stop'] is False
        assert any('批内最优' in x for x in rt['early_stop_reasons']), \
            rt['early_stop_reasons']
        assert any('劣于批内最优' in x for x in rt['early_stop_reasons'])
        assert calls == [len(sel), len(b1), len(pool)], calls  # 确实跑了批二
        assert rt['batch2_ran'] > 0 or rt['batch2_cache'] >= 0
        assert rt['search_scope'] == 'full_pool'
        assert rt['search_complete'] is True
        assert rt['unrun_models'] == []
        # 批一最优 0.441 仍在池内；最终 chosen 仍为批一 chosen（无更优替换）
        assert res['chosen'] == 'P-3branch'
    finally:
        fp.fit_spectrum = orig


def test_artificial_batch2_changes_topology_and_state():
    """人工构造 3/3：批二模型改变最终拓扑与可采纳状态（B→A）。

    批一 chosen V-K1-ZARC B 0.520（B 态 = 多候选等价/非唯一），批二新增
    N-nested2-R（哨兵，批一未跑不可能——这里用**非哨兵** T15 模拟批二低
    优先级模型补跑改变结论）→ 实际用批二 P-par2-W 0.400 干净拟合取代，
    状态从 B → A。
    以真拟合小池验证（P-par2-W 谱：批一全是硬门/坏模型，批二 P-par2-W A）：
    这里走端到端少池路径：把 escalation_batches 改为小池（b1 含坏候选，
    b2 只 P-par2-W），确认 chosen=P-par2-W、state=A、selected_from=batch2、
    且 search_complete=True。
    """
    f = np.logspace(-2, 5, 61)
    w = 2 * np.pi * f
    md = fm.MODELS['P-par2-W']
    pn = list(md['param_names'])
    d = dict(zip(pn, md['init'](w, 5 + 100 / (1 + 1j * w * 1e-2))))
    d.update(Rs=6.0, C1=2e-5, R1=60.0, C2=5e-5, R2=120.0, C3=1e-4, R3=200.0,
             sigma1=500.0)
    z = md['z'](w, np.array([d[k] for k in pn], float))
    rng = np.random.default_rng(3)
    zn = z * (1 + 0.004 * (rng.standard_normal(f.size)
                           + 1j * rng.standard_normal(f.size)))
    b1 = ['V-K1-ZARC', 'V-K2-ZARC', 'P-arcRL', 'P-3branch', 'P-arcRL-mix',
          'P-2arc-Win', 'N-nested2-R']
    b2 = ['P-par2-W']
    orig = fr.escalation_batches
    fr.escalation_batches = lambda extra=None, ft=None: (b1 + b2, list(b1),
                                                          list(b2))
    try:
        res = fe.fit_spectrum(f, zn.real, zn.imag, models=['AUTO'])
        dec = res['dec']
        rt = dec['route']
        # 批一：所有候选被硬门剔除或状态 C（chosen 只是占位 V-K1-ZARC）
        assert rt['early_stop'] is False
        assert rt['early_stop_detail']['state'] == 'C'
        # 批二：P-par2-W 干净拟合 A 0.6044 → 改拓扑、改状态
        assert res['chosen'] == 'P-par2-W'
        assert dec.get('state') == 'A'
        assert rt['selected_from'] == 'batch2'
        assert abs(float(res['fits']['P-par2-W']['rwp_w']) - 0.6044) < 0.002
        assert rt['search_scope'] == 'full_pool'
        assert rt['search_complete'] is True
        assert rt['unrun_models'] == []
        assert rt['batch2_ran'] == 1
    finally:
        fr.escalation_batches = orig


def test_g04_par2w_sentinel_keeps_known_competitive_topology():
    """G04_p44a（P-par2-W 真实电路，Stage B 复审新增哨兵依据样本）。

    旧批次（P-par2-W 在批二）：批一后不早停，批二选中 P-par2-W A 0.4319。
    Stage B 初版（哨兵 = N-nested2-R/P-2arc-Win）批一在 P-2arc-Win 0.4516
    上早停（差 4.5%）→ 漏掉已知可竞争拓扑。2026-12-22 复审把 P-par2-W 也
    升为哨兵后：批一即选中 P-par2-W A 0.4319 并早停，搜索边界如实声明。

    守住：哨兵集合包含 P-par2-W；chosen=P-par2-W、state=A、rwp≈0.4319；
    early_stop=True；competition.best_model='P-par2-W'、gain=0；
    unrun_models 只剩 P-4branch / T15_bmdrt_adr（Track 2 后 N-nested1-Wo
    已在批一跑过）。
    """
    fx = _fixture('g04_p44a.json')
    f = np.asarray(fx['f'], float)
    zre = np.asarray(fx['zre'], float)
    zim = np.asarray(fx['zim'], float)
    assert 'P-par2-W' in fr.SENTINEL_MODELS
    res = fe.fit_spectrum(f, zre, zim, models=['AUTO'])
    dec = res['dec']
    rt = dec['route']
    assert res['chosen'] == 'P-par2-W' and dec.get('state') == 'A', (res['chosen'], dec.get('state'))
    assert abs(float(res['fits']['P-par2-W']['rwp_w']) - 0.4319) < 0.002
    assert rt['early_stop'] is True, rt['early_stop_reasons']
    assert rt['selected_from'] == 'batch1'
    assert rt['search_scope'] == 'batch1_only'
    assert rt['search_complete'] is False
    _b2s = set(fr.escalation_batches(rt['first_pool'])[2])
    assert set(rt['unrun_models']) == _b2s - set(res['fits'].keys()), rt['unrun_models']
    det = rt['early_stop_detail']
    assert det['competition_ok'] is True and det['unrun_sentinels'] == []
    assert det['competition']['best_model'] == 'P-par2-W'
    assert det['competition']['gain'] == 0.0
    assert any(c[0] == 'P-2arc-Win' for c in det['competition']['competitors'])


def test_p3_series_l_soft_evidence_grading():
    """P3：串联 L 软证据分档（strong/mid/weak/none）与候选池零行为变更。

    8° 仍是唯一候选触发阈值（fit_route.HF_PHASE_TRIGGER，冻结）；软证据只
    进 flags['soft'] 与 confidence.dims，不改 route_models 的候选池：
      - strong：相位 >8° 且最高 3 点 Im>0 ≥2（合成 K1L / 2EMC 系列）；
      - mid   ：仅符号判据（小 L1：hf<8° 但 top3=3）或仅相位判据；
      - weak  ：相位 4–8° 灰区且无符号 → 仅提示文案，不补 -L；
      - none  ：无感抗证据。
    """
    f = np.logspace(-2, 5, 61)
    zl = _curve('V-K1-ZARC-L', f, L1=1e-5)
    ft = fr.extract_features(f, zl)
    se = fr.series_l_evidence(ft)
    assert se['level'] == 'strong' and se['phase_rule'] and se['sign_rule'], se
    sel, why, flags, _ = fr.route_models(f, zl)
    assert any(m.endswith('-L') for m in sel)
    assert flags['soft']['series_L']['level'] == 'strong'
    assert flags['confidence']['level'] == 'high'
    assert flags['confidence']['dims']['series_L'] == 'high'
    # 触发阈值唯一来源
    assert fr.HF_PHASE_TRIGGER == 8.0

    # 小 L1：相位 <8° 但符号判据命中 → mid；route 自己不补 -L（auto_L 兜底）
    zs = _curve('V-K1-ZARC-L', f, L1=3e-6)
    fts = fr.extract_features(f, zs)
    ses = fr.series_l_evidence(fts)
    assert ses['level'] == 'mid' and ses['sign_rule'] and not ses['phase_rule'], ses
    sel_s, why_s, fl_s, _ = fr.route_models(f, zs)
    assert not any(m.endswith('-L') for m in sel_s), sel_s
    assert any('最高3点 Im>0 过半' in w for w in why_s), why_s
    assert fl_s['confidence']['dims'].get('series_L') == 'mid'

    # 纯容抗谱：none，无 soft 档降级
    z0 = _curve('V-K1-ZARC', f)
    se0 = fr.series_l_evidence(fr.extract_features(f, z0))
    assert se0['level'] == 'none', se0
    sel0, _, fl0, _ = fr.route_models(f, z0)
    assert all('-L' not in m for m in sel0)
    assert 'series_L' not in (fl0.get('confidence', {}).get('dims') or {})

    # 灰区弱提示：相位 4–8°、无符号 → weak，仅 why 提示、不补 -L
    z = 5 + 100 / (1 + 1j * 2 * np.pi * f * 1e-2)
    n = f.size
    khf = max(4, int(0.2 * n))
    th = np.zeros(n)
    th[-khf:] = np.radians(6.0)
    th[-3:] = np.radians([-2.0, -1.0, -0.5])
    z2 = z.copy()
    z2[-khf:] = z[-khf:] * np.exp(1j * th[-khf:])
    ftw = fr.extract_features(f, z2)
    sew = fr.series_l_evidence(ftw)
    assert sew['level'] == 'weak' and not sew['phase_rule'] and not sew['sign_rule'], sew
    selw, whyw, flw, _ = fr.route_models(f, z2)
    assert all('-L' not in m for m in selw)
    assert any('灰区' in w for w in whyw), whyw
    assert flw['confidence'].get('soft', {}).get('hf_phase') == 4.2


def test_p3_rollback_no_soft_flag_and_detect_l_single_source():
    """P3 回滚兼容：BMDRT_ROUTE_P9=0 不写 flags['soft']；_detect_L 阈值同源。"""
    import os
    import fit_pipeline as fp
    old = os.environ.get('BMDRT_ROUTE_P9')
    f = np.logspace(-2, 5, 61)
    zl = _curve('V-K1-ZARC-L', f, Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9, L1=1e-4)
    try:
        assert fp._hf_trigger() == fr.HF_PHASE_TRIGGER == 8.0
        assert fp._detect_L(f, zl) is True
        os.environ['BMDRT_ROUTE_P9'] = '0'
        assert fp._hf_trigger() == 8.0
        sel, why, flags, _ = fr.route_models(f, zl)
        assert 'soft' not in flags, flags
        assert 'soft' not in (flags.get('confidence') or {})
        assert any(m.endswith('-L') for m in sel)
        # 回滚文案为旧口径（不含「软证据」）
        assert all('软证据' not in w for w in why), why
    finally:
        if old is None:
            os.environ.pop('BMDRT_ROUTE_P9', None)
        else:
            os.environ['BMDRT_ROUTE_P9'] = old

# -*- coding: utf-8 -*-
"""Q5 早停判据重写（q5_v1）与 Q7 彻底/影子令牌（AUTO_FULL_SEARCH / AUTO_SHADOW）。"""
import json
import os
import sys
from pathlib import Path

import numpy as np

os.environ.setdefault('BMDRT_FIT_CACHE_DIR', '')

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / 'app' / 'panel', ROOT / 'app', ROOT / 'research' / 'tools'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import fit_models as fm           # noqa: E402
import fit_route as fr            # noqa: E402
import fit_sched as fs            # noqa: E402
import fit_engine as fe           # noqa: E402


def _fixture(name):
    p = ROOT / 'tests' / 'fixtures' / name
    return json.loads(p.read_text(encoding='utf-8'))


def _curve(model, f, **ov):
    w = 2 * np.pi * f
    md = fm.MODELS[model]
    pn = list(md['param_names'])
    zref = 5 + 100 / (1 + 1j * w * 1e-2)
    p = np.array(md['init'](w, zref), float)
    d = dict(zip(pn, p))
    d.update(ov)
    return md['z'](w, np.array([d[k] for k in pn]))


# ---------------------------------------------------------------------------
# Q5：结构覆盖 / 低噪声状态 / 多起点稳定 / 0.5 不再单独拍板
# ---------------------------------------------------------------------------

def test_q5_floor_not_sole_veto_and_low_noise_state():
    """0.5 绝对底线只是 rwp 阈值的一部分：低噪声区 B 态不能单独靠它停。"""
    res = dict(chosen='m', fits={'m': {'rwp_w': 0.48, 'frac_best': 1.0}},
               dec={'state': 'A'})
    ft = {'noise_est': 0.26}                # thr=max(1.4*0.26,0.5)=0.5
    esc, why, meta = fr.need_escalate(res, ft)
    assert not esc and meta['thr'] == 0.5, (esc, why, meta)
    assert meta['policy'] == fr.STOP_POLICY and meta['low_noise'] is True
    # 同一数值但状态 B（候选不可区分）→ 低噪声区不单独放行 → 扩池
    res_b = dict(res, dec={'state': 'B'})
    esc2, why2, meta2 = fr.need_escalate(res_b, ft)
    assert esc2 and meta2['why'] == 'uncertain', (esc2, why2, meta2)
    assert any('低噪声区' in x for x in why2)
    # ne >= 0.5 时 B 态仍可停（rwp<=thr）
    esc3, why3, _ = fr.need_escalate(
        dict(chosen='m', fits={'m': {'rwp_w': 0.3}}, dec={'state': 'B'}),
        {'noise_est': 0.6})
    assert not esc3, (esc3, why3)


def test_q5_structure_coverage_blocks_stop():
    """指纹有强结构证据（串联 L / 回环 / W）但结果集没评过该类 → 不停。"""
    f = np.logspace(-1, 5, 51)
    z = _curve('V-K1-ZARC', f, Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9)
    rng = np.random.default_rng(23)
    zm = z * (1 + 0.0015 * (rng.standard_normal(f.size)
                            + 1j * rng.standard_normal(f.size)))
    res = dict(f=f, z=z, chosen='m', dec={'state': 'A'},
               fits={'m': {'rwp_w': 0.30, 'frac_best': 1.0, 'zmodel': zm}})
    ft = {'noise_est': 0.6}
    # 无结构证据 → 停
    esc, why, meta = fr.need_escalate(res, ft, flags={})
    assert not esc and meta['structures_implied'] == [], (esc, why, meta)
    # series_L 强证据但结果里没有 -ZARC-L → 扩（coverage）
    esc, why, meta = fr.need_escalate(res, ft, flags={'series_L': True})
    assert esc and meta['why'] == 'coverage', (esc, why, meta)
    assert 'series_L' in meta['structures_missing']
    # 补上 V-K1-ZARC-L 后覆盖 → 停
    res2 = dict(res, fits=dict(res['fits'],
                               **{'V-K1-ZARC-L': {'rwp_w': 0.9}}))
    esc2, why2, meta2 = fr.need_escalate(res2, ft, flags={'series_L': True})
    assert not esc2, (esc2, why2, meta2)
    # loop 证据：没有 P-arcRL 族（只有 V）→ coverage
    esc3, why3, meta3 = fr.need_escalate(res, ft, flags={'loop': True})
    assert esc3 and meta3['why'] == 'coverage' and 'loop' in meta3[
        'structures_missing']
    res3 = dict(res, fits=dict(res['fits'], **{'P-arcRL': {'rwp_w': 0.9}}))
    esc4, _, _ = fr.need_escalate(res3, ft, flags={'loop': True})
    assert not esc4


def test_q5_chosen_frac_best_stability():
    """chosen frac_best < 0.50（多起点不稳）→ 不停。"""
    ft = {'noise_est': 0.6}
    res_bad = dict(chosen='m', dec={'state': 'A'},
                   fits={'m': {'rwp_w': 0.3, 'frac_best': 0.25}})
    esc, why, meta = fr.need_escalate(res_bad, ft)
    assert esc and meta['why'] == 'unstable', (esc, why, meta)
    assert any('多起点不稳' in x for x in why)
    res_ok = dict(chosen='m', dec={'state': 'A'},
                  fits={'m': {'rwp_w': 0.3, 'frac_best': 0.75}})
    esc2, _, _ = fr.need_escalate(res_ok, ft)
    assert not esc2


def test_q5_early_stop_new_evidence_checks():
    """early_stop_check 的新增三项：缺结构 / 低噪声 B / frac_best。"""
    f = np.logspace(-1, 5, 51)
    z = _curve('V-K1-ZARC', f, Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9)
    rng = np.random.default_rng(17)
    zm = z * (1 + 0.002 * (rng.standard_normal(f.size)
                           + 1j * rng.standard_normal(f.size)))
    sent = ('N-nested2-R', 'P-2arc-Win', 'P-par2-W')
    base_fits = {'m': {'rwp_w': 0.35, 'zmodel': zm, 'frac_best': 1.0},
                 'N-nested2-R': {'rwp_w': 0.45, 'zmodel': zm},
                 'P-2arc-Win': {'rwp_w': 0.46, 'zmodel': zm},
                 'P-par2-W': {'rwp_w': 0.47, 'zmodel': zm}}
    res = dict(f=f, z=z, chosen='m', dec={'state': 'A', 'admissible': ['m']},
               fits=dict(base_fits))
    ft = {'noise_est': 0.4}
    ok, fail, meta = fr.early_stop_check(res, ft, sentinels=sent)
    assert ok and fail == [], (fail, meta)
    assert meta['policy'] == fr.STOP_POLICY
    # 结构未覆盖（无可达的类代表）
    ok, fail, meta = fr.early_stop_check(res, ft, sentinels=sent,
                                         flags={'loop': True})
    assert not ok and any('未覆盖结构' in x for x in fail), fail
    # 低噪声区（ne<0.5）B 态 → 不停
    res_b = dict(res, dec={'state': 'B', 'admissible': ['m']})
    ok, fail, meta = fr.early_stop_check(res_b, ft, sentinels=sent)
    assert not ok and any('低噪声区' in x for x in fail), fail
    # ne >= 0.5 的 B 态可停
    ok, fail, meta = fr.early_stop_check(res_b, {'noise_est': 0.6},
                                         sentinels=sent)
    assert ok, fail
    # chosen frac_best 不稳
    fits_b = dict(base_fits)
    fits_b['m'] = dict(base_fits['m'], frac_best=0.25)
    res_u = dict(res, fits=fits_b)
    ok, fail, meta = fr.early_stop_check(res_u, ft, sentinels=sent)
    assert not ok and any('多起点不稳' in x for x in fail), fail


def test_q5_rollback_toggle_restores_p9():
    """BMDRT_STOP_Q5=0 → 回到 P9 原判据（低噪声 B 可停、不查结构覆盖）。"""
    old = os.environ.get('BMDRT_STOP_Q5')
    try:
        os.environ['BMDRT_STOP_Q5'] = '0'
        res = dict(chosen='m', fits={'m': {'rwp_w': 0.3, 'frac_best': 0.2}},
                   dec={'state': 'B'})
        esc, _, meta = fr.need_escalate(res, {'noise_est': 0.4},
                                        flags={'series_L': True})
        assert not esc, (esc, meta)
        assert meta['policy'] == fr.STOP_POLICY
    finally:
        if old is None:
            os.environ.pop('BMDRT_STOP_Q5', None)
        else:
            os.environ['BMDRT_STOP_Q5'] = old


def test_q5_s132_pads_first_round_escalates():
    """永久反例 S132_pads_v1：旧判据 0.4825% < 0.5% 直接停；q5_v1 必须扩池。"""
    fx = _fixture('s132_pads_v1.json')
    f = np.asarray(fx['f'], float)
    zre = np.asarray(fx['zre'], float)
    zim = np.asarray(fx['zim'], float)
    sel, why, flags, ft = fr.route_models(f, zre + 1j * zim)
    sb0 = fr.escalation_batches(sel, ft=ft)[0]
    res = fe.fit_spectrum(f, zre, zim, models=sel, seed_basis=sb0)
    assert ft['noise_est'] < 0.5, ft['noise_est']
    old = os.environ.get('BMDRT_STOP_Q5')
    try:
        os.environ['BMDRT_STOP_Q5'] = '0'
        e0, w0, m0 = fr.need_escalate(res, ft, flags=flags)
        os.environ['BMDRT_STOP_Q5'] = '1'
        e1, w1, m1 = fr.need_escalate(res, ft, flags=flags)
    finally:
        if old is None:
            os.environ.pop('BMDRT_STOP_Q5', None)
        else:
            os.environ['BMDRT_STOP_Q5'] = old
    assert e0 is False, (w0, m0)          # 旧口径停在 0.5 底线
    assert e1 is True and m1['why'] in ('uncertain', 'coverage'), (w1, m1)


# ---------------------------------------------------------------------------
# Q7：AUTO_FULL_SEARCH 阶段报告 / 令牌 / AUTO_SHADOW
# ---------------------------------------------------------------------------

def test_q7_full_search_stages_pure():
    U = 76
    sched_ok = dict(l0={'m%d' % i: dict(status='converged') for i in range(U)},
                    truncated=False, l1_pool=['A', 'B'],
                    l0_elapsed_s=1.0, l1_elapsed_s=2.0)
    fits_ok = {'A': dict(bic=-1.0), 'B': dict(bic=-2.0)}
    st = fs._full_search_stages({'stage': 'l0+l1',
                                 'search_complete': False}, sched_ok,
                                fits_ok, U)
    assert st['status'] == 'complete' and st['complete'] is True
    assert st['l0']['evaluated_n'] == U and st['l0']['complete'] is True
    assert st['l1']['pool_n'] == 2 and st['l1']['missing'] == []
    assert st['heuristics'] == dict(c4_prune=False, bic_lookahead=False)
    # L0 截断 → incomplete_l0
    s2 = dict(sched_ok, truncated=True)
    st2 = fs._full_search_stages({}, s2, fits_ok, U)
    assert st2['status'] == 'incomplete_l0' and st2['l0']['truncated'] is True
    # L0 有 timeout → incomplete_l0
    s3 = dict(sched_ok)
    s3['l0'] = dict(sched_ok['l0'])
    s3['l0']['m0'] = dict(status='timeout')
    st3 = fs._full_search_stages({}, s3, fits_ok, U)
    assert st3['status'] == 'incomplete_l0' and st3['l0']['timeout_n'] == 1
    # L1 缺模型 → incomplete_l1
    st4 = fs._full_search_stages({}, sched_ok, {'A': dict(bic=-1.0)}, U)
    assert st4['status'] == 'incomplete_l1' and st4['l1']['missing'] == ['B']
    # L1 模型 error → incomplete_l1
    st5 = fs._full_search_stages(
        {}, sched_ok,
        {'A': dict(bic=-1.0), 'B': dict(error='boom')}, U)
    assert st5['status'] == 'incomplete_l1' and st5['l1']['failed'] == ['B']


def _tiny_curve():
    f = np.logspace(-1, 4, 21)
    z = _curve('V-K1-ZARC', f, Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9)
    rng = np.random.default_rng(5)
    z = z * (1 + 0.002 * (rng.standard_normal(f.size)
                          + 1j * rng.standard_normal(f.size)))
    return f, z.real.copy(), z.imag.copy()


_SMALL_U = ('V-K1-ZARC', 'V-K2-ZARC', 'V-K1-ZARC-W', 'P-RW',
            'P-arcRL', 'N-nested1-W')


def _with_small_universe(fn):
    """临时把 universe 缩到 6 个模型（只测令牌/阶段/路由接线，省时）。"""
    import model_registry as mr
    orig = mr.universe
    mr.universe = lambda *a, **k: list(_SMALL_U)
    try:
        return fn()
    finally:
        mr.universe = orig


def test_q7_full_search_token_smoke():
    """AUTO_FULL_SEARCH：L0 遍历声明全集、不设 cap、关 C4/前瞻，带 search_stages。"""
    f, zre, zim = _tiny_curve()

    def _run():
        r = fe.fit_spectrum(f, zre, zim, models=['AUTO_FULL_SEARCH'],
                            auto=True)
        dec = r.get('dec') or {}
        rt = dec.get('route') or {}
        st = r.get('search_stages') or {}
        U = len(_SMALL_U)
        assert rt.get('token') == fs.FULL_SEARCH_TOKEN, rt.get('token')
        assert rt.get('policy') == fs.FULL_SEARCH_POLICY
        assert rt.get('search_scope') == 'full_search'
        assert rt.get('search_complete') is True
        assert st.get('status') == 'complete', st
        assert st['l0']['declared_n'] == U and st['l0']['evaluated_n'] == U
        assert st['l0']['complete'] is True and st['l1']['complete'] is True
        assert st['l1']['pool_n'] >= 1 and st['l1']['missing'] == []
        cov = r.get('coverage') or {}
        assert cov.get('stage') == 'l0+l1'
        assert set(cov.get('declared_models') or []) == set(_SMALL_U)
        assert r.get('chosen')
    _with_small_universe(_run)


def test_q7_shadow_token_smoke():
    """AUTO_SHADOW：env off 时也跑影子，记 route.shadow_sched，不改 chosen。"""
    f, zre, zim = _tiny_curve()
    old = os.environ.pop('BMDRT_SCHED', None)

    def _run():
        r = fe.fit_spectrum(f, zre, zim, models=['AUTO_SHADOW'], auto=True)
        ra = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
        rt = (r.get('dec') or {}).get('route') or {}
        sh = rt.get('shadow_sched') or {}
        assert sh.get('mode') == 'shadow' and sh.get('token_forced') is True, sh
        assert sh.get('chosen')
        assert r.get('chosen') == ra.get('chosen')
    try:
        _with_small_universe(_run)
    finally:
        if old is not None:
            os.environ['BMDRT_SCHED'] = old

# -*- coding: utf-8 -*-
"""Stage D6：AUTO_REAL 入口 / 证据层（frac_best+acf） / 搜索边界 / QSER-W shadow 测试。

覆盖：
1. 令牌识别与 frac_best / acf 分级阈值（对齐设计 §4.1）
2. 证据层结构与冲突提示（chosen 标记 / 近优 rival 证据冲突）
3. 搜索边界三集合互斥准确 + search_complete 语义
4. 分派：models=['AUTO_REAL'] 走 fit_auto_real；models=['AUTO'] 仍走 fit_route
5. 小合成谱快速集成：route 字段 / data_quality / evidence / shadow（不改 chosen）
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import numpy as np

import fit_auto_real as far
import fit_models as fm
import fit_pipeline as fp
import fit_route as fr


# ---------------------------------------------------------------------------
# 1. 令牌与分级
# ---------------------------------------------------------------------------
def test_token_and_classes():
    assert far.has_auto_real_token(['AUTO_REAL'])
    assert far.has_auto_real_token('auto_real')
    assert not far.has_auto_real_token(['AUTO'])
    assert not far.has_auto_real_token(None)
    assert far.classify_frac_best(1.0) == 'stable'
    assert far.classify_frac_best(0.8) == 'stable'
    assert far.classify_frac_best(0.79) == 'weak'
    assert far.classify_frac_best(0.5) == 'weak'
    assert far.classify_frac_best(0.49) == 'unstable'
    assert far.classify_frac_best(None) is None
    assert far.classify_acf(0.2) == 'clean'
    assert far.classify_acf(0.65) == 'clean'
    assert far.classify_acf(0.66) == 'borderline'
    assert far.classify_acf(0.85) == 'borderline'
    assert far.classify_acf(0.86) == 'structured'
    assert far.classify_acf(None) is None
    assert far.THRESHOLDS['frac_best_stable'] == 0.8
    assert far.THRESHOLDS['acf_clean'] == 0.65
    assert far.THRESHOLDS['acf_structured'] == 0.85
    assert far.THRESHOLDS['bmr_floor'] == 1.0


# ---------------------------------------------------------------------------
# 2. 证据层
# ---------------------------------------------------------------------------
def _row(m, bic):
    return dict(model=m, value=bic, metric='BIC', verdict='候选')


def test_candidate_evidence_flags_no_bmr():
    """无 f/z（bmr=None）时 acf>0.85 视为 structured（设计 §4.3 缺省规则）。"""
    ft = dict(frac_best=0.25, acf=0.91, rel_se={'R1': 0.4}, bic=-100.0)
    ev = far.candidate_evidence('P-arcLpar', ft, {}, f=None, z=None)
    assert ev['frac_best'] == 0.25
    assert ev['frac_best_class'] == 'unstable'
    assert ev['multi_start_stable'] is False
    assert ev['acf'] == 0.91
    assert ev['acf_class'] == 'structured'
    assert ev['bmr_loc'] is None
    assert ev['residual_structured'] is True
    assert ev['rel_se_max'] == 0.4
    assert 'multi_start_unstable' in ev['evidence_flags']
    assert 'residual_structured' in ev['evidence_flags']

    ft2 = dict(frac_best=0.8, acf=0.3, rel_se={'R1': 0.05}, bic=-100.0)
    ev2 = far.candidate_evidence('P-arcLpar', ft2, {})
    assert ev2['frac_best_class'] == 'stable'
    assert ev2['acf_class'] == 'clean'
    assert ev2['residual_structured'] is False
    assert ev2['evidence_flags'] == []

    ev3 = far.candidate_evidence(
        'P-arcLpar', dict(frac_best=0.5, acf=0.9, rel_se={'R1': 0.02}),
        {'warn': ['参数强相关（C2↔C1 ρ=1.0000）']})
    assert ev3['frac_best_class'] == 'weak'
    assert ev3['multi_start_stable'] is False
    assert 'identifiability_severe' in ev3['evidence_flags']


def test_build_evidence_conflict_and_rivals():
    fits = {
        'P-arcLpar': dict(bic=-1000.0, frac_best=0.25, acf=0.47,
                          rel_se={'R1': 0.2}, rwp_w=1.2),
        'T17_bmdrt_nested1': dict(bic=-999.0, frac_best=0.75, acf=0.45,
                                  rel_se={'R1': 0.1}, rwp_w=1.25),
        'V-K1-ZARC-W': dict(bic=-980.0, frac_best=1.0, acf=0.2,
                            rel_se={'R1': 0.05}, rwp_w=2.0),
    }
    dec = dict(chosen='P-arcLpar',
               admissible=['P-arcLpar', 'T17_bmdrt_nested1', 'V-K1-ZARC-W'],
               gates={}, ranking=[_row('P-arcLpar', -1000.0)])
    ev = far.build_evidence(dec, fits)
    assert ev['policy'] == far.EVIDENCE_POLICY
    assert ev['thresholds'] == far.THRESHOLDS
    assert ev['chosen_model'] == 'P-arcLpar'
    assert ev['chosen']['model'] == 'P-arcLpar'
    assert set(ev['candidates']) == set(dec['admissible'])
    assert ev['near_tie_rivals'] == ['T17_bmdrt_nested1']
    assert ev['evidence_conflict'] is True
    assert 'chosen_multi_start_unstable' in ev['conflict_reasons']
    # 更简/近优 rival 更稳（0.75<0.8 不满足 ≥0.8）→ 不触发额外冲突
    assert ev['extra_structure_evidence_conflict'] is False
    # complexity_admission 存在（chosen P-arcLpar 与 rival 同级：indistinguishable）
    assert ev['complexity_admission'] is not None
    assert ev['complexity_admission']['model'] == 'P-arcLpar'

    # rival frac_best≥0.8 且 acf 低 ≥0.05，而 chosen 无 BIC 强支持（ΔBIC=2）→ 冲突
    fits['T17_bmdrt_nested1'].update(frac_best=1.0, acf=0.40)
    ev2 = far.build_evidence(dec, fits)
    assert ev2['extra_structure_evidence_conflict'] is True
    assert 'extra_structure_evidence_conflict' in ev2['conflict_reasons']

    # chosen 相对 rival 有 BIC 强支持（−10）→ 不触发
    fits['P-arcLpar']['bic'] = -1010.0
    ev3 = far.build_evidence(dec, fits)
    assert ev3['extra_structure_evidence_conflict'] is False


def test_build_evidence_c_state_no_chosen():
    fits = {'P-arcLpar': dict(bic=-100.0, frac_best=0.25, acf=0.5,
                              rel_se={'R1': 0.5})}
    dec = dict(chosen=None, admissible=[], gates={}, ranking=[])
    ev = far.build_evidence(dec, fits)
    assert ev['chosen_model'] is None
    assert ev['chosen'] is None
    assert ev['candidates'] == {}
    assert ev['evidence_conflict'] is False
    assert ev['conflict_reasons'] == []


# ---------------------------------------------------------------------------
# 3. 搜索边界
# ---------------------------------------------------------------------------
def test_search_boundary_sets():
    fits = {
        'A': dict(skipped=False),
        'B': dict(skipped=False),
        'C': dict(skipped=True),
        'E': dict(skipped=False),      # 不在 pool 声明里（如 auto_L 补入）
    }
    dec = dict(equivalent=['B'])
    pool = ['A', 'B', 'C', 'D']
    b = far.build_search_boundary(dec, fits, pool)
    assert b['pool_models'] == ['A', 'B', 'C', 'D', 'E']
    assert b['executed_models'] == ['A', 'B', 'E']
    assert b['skipped_models'] == ['C']
    assert b['unrun_models'] == ['D']
    assert b['search_scope'] == 'full_pool'
    assert b['search_complete'] is False
    assert b['equivalent_models'] == ['B']
    assert b['equivalent_scope'] == 'batch'
    ex, sk, un = (set(b['executed_models']), set(b['skipped_models']),
                  set(b['unrun_models']))
    assert not (ex & sk) and not (ex & un) and not (sk & un)
    assert ex | sk | un == set(b['pool_models'])

    b2 = far.build_search_boundary(dec, dict(fits, D=dict(skipped=False)),
                                   pool)
    assert b2['unrun_models'] == []
    assert b2['search_complete'] is True


# ---------------------------------------------------------------------------
# 4. 分派（不触碰 AUTO 路径）
# ---------------------------------------------------------------------------
def test_dispatch_tokens():
    called = {}

    def _stub_real(*a, **k):
        called['real'] = a[3]
        return dict(via='AUTO_REAL')

    def _stub_auto(*a, **k):
        called['auto'] = a[3]
        return dict(via='AUTO')

    orig_real = far.fit_spectrum_auto_real
    orig_auto = fr.fit_spectrum_auto
    try:
        far.fit_spectrum_auto_real = _stub_real
        fr.fit_spectrum_auto = _stub_auto
        r = fp.fit_spectrum([1.0, 2.0], [1.0, 1.0], [0.0, 0.0],
                            models=['AUTO_REAL'])
        assert r == dict(via='AUTO_REAL'), r
        assert called.get('real') == ['AUTO_REAL']
        assert 'auto' not in called
        r2 = fp.fit_spectrum([1.0, 2.0], [1.0, 1.0], [0.0, 0.0],
                             models=['AUTO'])
        assert r2 == dict(via='AUTO'), r2
        assert called.get('auto') == ['AUTO']
    finally:
        far.fit_spectrum_auto_real = orig_real
        fr.fit_spectrum_auto = orig_auto


# ---------------------------------------------------------------------------
# 5. 快速集成（小合成谱 + 缩小池；只验证结构与边界，不改生产阈值）
# ---------------------------------------------------------------------------
def _synth_arc_w(n=41):
    f = np.logspace(-2, 4.5, n)
    w = 2 * np.pi * f
    z = 10.0 + 120.0 / (1.0 + (1j * w * 1e-2) ** 0.9) + 18.0 / np.sqrt(1j * w)
    return f, z.real, z.imag


def test_auto_real_integration_small_pool():
    f, zre, zim = _synth_arc_w()
    pool = ['V-K1-ZARC-W', 'P-RW']
    b1 = ['V-K1-ZARC-W']
    b2 = ['P-RW']
    ft = dict(noise_est=0.8, noise_d2=0.8, blocked=False,
              confidence={'level': 'low'})

    orig_route = fr.route_models
    orig_batches = fr.escalation_batches
    orig_need = fr.need_escalate
    orig_shadow = far.SHADOW_MODELS
    try:
        fr.route_models = lambda ff, zz, universe=None: (
            ['V-K1-ZARC-W'], ['test'], {'arc': True}, ft)
        fr.escalation_batches = lambda extra=None, ft=None: (pool, b1, b2)
        fr.need_escalate = lambda res, ftt=None: (
            False, ['test: 首轮证据已够'], dict(
                state='A', rwp=0.5, thr=1.12, k=1.4, why='test',
                veto=[], resid={}))
        far.SHADOW_MODELS = ('X-QSER-K1-ZARC-W',)
        res = fp.fit_spectrum(f, zre, zim, models=['AUTO_REAL'], auto=True)
    finally:
        fr.route_models = orig_route
        fr.escalation_batches = orig_batches
        fr.need_escalate = orig_need
        far.SHADOW_MODELS = orig_shadow

    dec = res['dec']
    rt = dec['route']
    assert rt['mode'] == 'AUTO_REAL'
    assert rt['token'] == 'AUTO_REAL'
    assert rt['policy'] == far.POLICY
    assert rt['early_stop'] is False
    assert rt['esc_policy'] == 'screened_full'
    # 搜索边界：全池跑完、无未跑、无跳过
    assert set(rt['pool_models']) == set(pool)
    assert set(rt['executed_models']) >= set(pool) - {
        m for m in rt['executed_models'] if False}
    assert rt['unrun_models'] == []
    assert rt['search_complete'] is True
    assert rt['search_scope'] == 'full_pool'
    assert rt['search_boundary']['search_complete'] is True
    # 数据质量
    dq = rt['data_quality']
    assert set(('kk', 'window', 'drt')) <= set(dq)
    assert dq['window']['n_points'] == len(f)
    assert dq['window']['window_open'] in (True, False)
    # 证据层
    ev = rt['evidence']
    assert ev['policy'] == far.EVIDENCE_POLICY
    assert ev['thresholds'] == far.THRESHOLDS
    assert ev['chosen_model'] == res.get('chosen')
    if res.get('chosen'):
        assert res['chosen'] in ev['candidates']
        assert 'frac_best' in ev['candidates'][res['chosen']]
        assert 'acf' in ev['candidates'][res['chosen']]
    # shadow 不影响主判决
    sh = rt['shadow']
    assert sh['policy'] == far.SHADOW_POLICY
    assert sh['models'] == ['X-QSER-K1-ZARC-W']
    assert sh['main_chosen'] == res.get('chosen')
    assert sh['main_state'] == dec.get('state')
    assert 'would_change_chosen' in sh
    if sh.get('fitted'):
        assert sh['fitted'][0]['model'] == 'X-QSER-K1-ZARC-W'
    # 主判决仍是主池内的模型
    assert res.get('chosen') in (None, 'V-K1-ZARC-W', 'P-RW')

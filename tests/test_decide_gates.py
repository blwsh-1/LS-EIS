# -*- coding: utf-8 -*-
"""decide 逐门纯函数测试（task 2b）。

覆盖：
- candidate_gate 纯函数：不修改输入、可重复调用结果一致、输出结构完整；
- 单门行为：rel_se 阈值（>50% 硬剔 / >20% 告警）、τ 间距门、峰位出窗记录、
  CPE 指数门、Rs 高频感抗端参考判定；
- 选择函数 _select_admissible：ΔBIC<6 简约优先、不修改输入；
- decide 全硬剔时 chosen=None 且 reason 说明「无候选通过可用门」。
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import numpy as np

import fit_decide as fd
import fit_models as fm


def _data():
    f = np.logspace(-1, 4, 21)
    w = 2 * np.pi * f
    z = 10.0 + 60.0 / (1 + 1j * w * 0.02)
    return f, z


def _ctx(f, z, **kw):
    d = dict(rs_hf=10.0, rs_ref_bad=False, usurp={}, f_lo=float(f.min()),
             f_hi=float(f.max()), f=f, z=z, arc_closed=True,
             allow_extrapolate=False, win_shadow=False)
    d.update(kw)
    return d


def _dg(**kw):
    base = dict(model='V-K1-ZARC',
                params={'Rs': 10.0, 'R1': 60.0, 'Q1': 1e-3, 'n1': 0.9},
                bic=-100.0, rmse=0.01, rwp=1.0, rwp_w=1.0, acf=0.1,
                frac_best=1.0, rel_se={'R1': 0.05, 'Rs': 0.01},
                max_corr=0.5, cond_number=10.0, band={})
    base.update(kw)
    return base


# ---------------------------------------------------------------------------
# 纯函数性质
# ---------------------------------------------------------------------------
def test_candidate_gate_pure_and_stable():
    f, z = _data()
    dg = _dg()
    snap = copy.deepcopy(dg)
    ctx = _ctx(f, z)
    ctx_snap = copy.deepcopy({k: v for k, v in ctx.items()
                              if k not in ('f', 'z')})
    a = fd.candidate_gate('V-K1-ZARC', dg, ctx)
    b = fd.candidate_gate('V-K1-ZARC', dg, ctx)
    # tau_sep 单弧时为 NaN（NaN != NaN），按 repr 比较结构与数值
    assert repr(a) == repr(b), 'candidate_gate 重复调用结果必须一致'
    assert dg == snap, 'candidate_gate 不得修改候选结果'
    assert {k: v for k, v in ctx.items() if k not in ('f', 'z')} == ctx_snap, \
        'candidate_gate 不得修改 ctx'
    for k in ('hard', 'warn', 'peak_out', 'tau_sep', 'rs_dev', 'signature',
              'x_features', 'frac_best'):
        assert k in a, (k, sorted(a.keys()))
    assert isinstance(a['hard'], list) and isinstance(a['warn'], list)
    assert 'candidate_window' not in a, '非 shadow 模式不写 candidate_window'


# ---------------------------------------------------------------------------
# 单门行为
# ---------------------------------------------------------------------------
def test_gate_rel_se_and_cpe_thresholds():
    h, w = fd._gate_rel_se(_dg(rel_se={'R1': 0.63, 'R2': 0.31,
                                       'Q1': 9.0, 'n1': 5.0}))
    assert any('R1' in x and '不可辨识' in x for x in h), h
    assert any('R2' in x and '31%' in x for x in w), w
    assert not any('Q1' in x or 'n1' in x for x in h + w), 'Q/n 不设门'
    h, w = fd._gate_cpe_index({'Rs': 10, 'R1': 60, 'Q1': 1e-3, 'n1': 0.10})
    assert h == ['CPE 指数贴界'], h
    h, w = fd._gate_cpe_index({'Rs': 10, 'R1': 60, 'Q1': 1e-3, 'n1': 0.985})
    assert not h and any('理想电容' in x for x in w), (h, w)
    h, w = fd._gate_cpe_index({'Rs': 10, 'R1': 60, 'Q1': 1e-3, 'n1': 0.85})
    assert not h and not w


def test_gate_tau_separation_and_peak_out():
    # 两个几乎重合的 τ（V-K2-ZARC：params 里有两个弧 Q/R/n 或由 _tau_list 解析）
    dg = _dg(model='V-K2-ZARC')
    # 构造 τ=1/(2πf_c)：f_c 分别 10 Hz 与 12 Hz → 间距 <0.5 dec
    w1 = 2 * np.pi * 10.0
    w2 = 2 * np.pi * 12.0
    dg['params'] = dict(Rs=10.0, R1=30.0, Q1=1.0/(w1**1.0*30.0) * 1.0, n1=1.0,
                        R2=30.0, Q2=1.0/(w2**1.0*30.0) * 1.0, n2=1.0)
    h, tau_sep, ids, taus = fd._gate_tau_separation(dg['params'], 'V-K2-ZARC')
    assert len(taus) == 2, (ids, taus)
    assert np.isfinite(tau_sep) and tau_sep < 0.5
    assert any('重合退化' in x for x in h), h
    # 峰位出窗只记录：τ 对应的 f0 低于 f_min
    taus = [1.0 / (2 * np.pi * 0.05)]       # 0.05 Hz < f_min=0.1
    po = fd._gate_peak_out([1], taus, 0.1, 1e4)
    assert po and '< f_min' in po[0], po
    po_hi = fd._gate_peak_out([1], [1.0 / (2 * np.pi * 1e6)], 0.1, 1e4)
    assert po_hi and '> f_max' in po_hi[0], po_hi
    assert fd._gate_peak_out([1], taus, None, None) == []


def test_rs_ref_bad_hf_inductive():
    f, z = _data()
    assert fd._rs_ref_bad(z, f) is False, '容抗谱不应判为高频感抗端'
    z2 = z.copy()
    z2[-3:] = 2.0 + 1j * 5.0                # 最高 3 点 Im>0
    assert fd._rs_ref_bad(z2, f) is True
    assert fd._rs_ref_bad(z) is False, 'f=None 时按传入顺序取最后 3 点'


def test_gate_multistart_custom_vs_template():
    h, w = fd._gate_multistart({'custom': True}, _dg(frac_best=0.25))
    assert not h and any('多起点不一致' in x for x in w), (h, w)
    h, w = fd._gate_multistart({'custom': False}, _dg(frac_best=0.25))
    assert any('多起点不稳' in x for x in h) and not w, (h, w)
    h, w = fd._gate_multistart({'custom': False}, _dg(frac_best=0.8))
    assert not h and not w


# ---------------------------------------------------------------------------
# 选择函数
# ---------------------------------------------------------------------------
def _fits_row(model, bic, rwp_w=1.0, mid=1.0, k=None):
    return dict(model=model, params={'Rs': 10.0, 'R1': 60.0, 'Q1': 1e-3,
                                     'n1': 0.9},
                bic=bic, rmse=0.01, rwp=1.0, rwp_w=rwp_w, acf=0.1,
                frac_best=1.0, band={'mid': mid}, max_corr=0.5)


def _diag_ok():
    return dict(hard=[], warn=[], peak_out=[])


def test_select_admissible_parsimonious_and_pure():
    fits = {'V-K1-ZARC': _fits_row('V-K1-ZARC', -100.0),
            'V-K2-ZARC': _fits_row('V-K2-ZARC', -103.0)}
    diag = {m: _diag_ok() for m in fits}
    order = ['V-K2-ZARC', 'V-K1-ZARC']
    fits_snap = copy.deepcopy(fits)
    diag_snap = copy.deepcopy(diag)
    chosen, reason = fd._select_admissible(order, fits, list(fits), diag,
                                           winner='V-K2-ZARC')
    # ΔBIC=3<6：K=1 与 K=2 近优，简约优先取 K 小的 V-K1-ZARC
    assert chosen == 'V-K1-ZARC', (chosen, reason)
    assert '简约优先' in reason, reason
    assert fits == fits_snap and diag == diag_snap, '选择函数不得修改输入'
    # 差 >6 时取 BIC 最优
    fits2 = {'V-K1-ZARC': _fits_row('V-K1-ZARC', -90.0),
             'V-K2-ZARC': _fits_row('V-K2-ZARC', -103.0)}
    diag2 = {m: _diag_ok() for m in fits2}
    chosen2, reason2 = fd._select_admissible(
        ['V-K2-ZARC', 'V-K1-ZARC'], fits2, list(fits2), diag2,
        winner='V-K2-ZARC')
    assert chosen2 == 'V-K2-ZARC' and 'BIC 最优且通过可用门' in reason2, \
        (chosen2, reason2)


def test_decide_all_hard_gated_returns_none_with_reason():
    f, z = _data()
    dg = _dg(skipped=True, skip_reason='C4 剪枝：测试')
    fits = {'V-K1-ZARC': dg}
    dec = fd.decide(fits, z, rs_hf=10.0, f_peak=10.0, f=f)
    assert dec['chosen'] is None, dec['chosen']
    assert '无候选通过可用门' in dec['reason'], dec['reason']
    assert 'C4 剪枝：测试' in dec['reason']
    assert dec['gates']['V-K1-ZARC']['hard'] == ['C4 剪枝：测试']
    assert dec['winner'] == 'V-K1-ZARC'
    # 结构契约：返回键保持
    for k in ('chosen', 'reason', 'winner', 'dbic', 'ranking', 'keep',
              'pruned', 'adopt', 'gates', 'style', 'low_f_reliability',
              'stab_ok', 'arc_closed', 'tau_sep', 'rs_dev_pct', 'dbic_chosen'):
        assert k in dec, k


def test_adopt_ref_pool_stable_vs_legacy():
    """P6/S2：adopt 参考池剔除「多起点不稳/未收敛」，保留贴界等；空则兜底。"""
    import os
    fits = {'good': {'params': {}}, 'unstable': {'params': {}},
            'bound': {'params': {}}, 'unc': {'params': {'unconverged': True}}}
    diag = {'good': {'hard': []},
            'unstable': {'hard': ['多起点不稳（最优起点占比 0.25）']},
            'bound': {'hard': ['R1 贴上界（电阻支路退化为开路/纯电抗）',
                               'Rs 贴下界（某弧退化成纯电阻抢走 Rs）']},
            'unc': {'hard': ['优化未收敛（status=0）']}}
    order = ['good', 'unstable', 'bound', 'unc']
    os.environ.pop('BMDRT_ADOPT_REF', None)
    assert fd.adopt_ref_policy() == 'stable'
    assert fd.adopt_ref_pool(order, fits, diag) == ['good', 'bound']
    assert fd.adopt_ref_ok('bound', diag) is True
    assert fd.adopt_ref_ok('unstable', diag) is False
    assert fd.adopt_ref_ok('unc', diag) is False
    os.environ['BMDRT_ADOPT_REF'] = 'legacy'
    try:
        assert fd.adopt_ref_policy() == 'legacy'
        assert fd.adopt_ref_pool(order, fits, diag) == [
            'good', 'unstable', 'bound']
    finally:
        os.environ.pop('BMDRT_ADOPT_REF', None)
    # 剔除后为空 → 兜底回旧池（不让门槛失效）
    fits2 = {'u1': {'params': {}}, 'u2': {'params': {}}}
    diag2 = {'u1': {'hard': ['多起点不稳（最优起点占比 0.25）']},
             'u2': {'hard': ['优化未收敛（status=0）']}}
    assert fd.adopt_ref_pool(['u1', 'u2'], fits2, diag2) == ['u1', 'u2']


def test_decide_adopt_ref_skips_unstable_reference():
    """P6/S2：不稳参考（frac_best 0.25）不再把可采纳 chosen 压成不可采纳。"""
    import os
    f, z = _data()
    fits = {
        'V-K1-ZARC': _dg(model='V-K1-ZARC', bic=-100.0, rwp_w=1.6,
                         frac_best=1.0),
        # 非自定义拓扑（NA）才会把 frac_best<0.5 记成硬门「多起点不稳」
        'N-nested1-W': _dg(model='N-nested1-W', bic=-101.0, rwp_w=0.7,
                           frac_best=0.25, params={'Rs': 10.0, 'R1': 60.0,
                                                   'Q1': 1e-3, 'n1': 0.9,
                                                   'Aw': 5.0}),
    }
    os.environ.pop('BMDRT_ADOPT_REF', None)
    dec = fd.decide(fits, z, rs_hf=10.0, f_peak=10.0, f=f)
    assert dec['chosen'] == 'V-K1-ZARC', dec['chosen']
    assert '多起点不稳' in '/'.join(dec['gates']['N-nested1-W']['hard'])
    assert dec['adopt'] is None, dec['adopt']          # stable：参考只剩 chosen
    os.environ['BMDRT_ADOPT_REF'] = 'legacy'
    try:
        dec0 = fd.decide(fits, z, rs_hf=10.0, f_peak=10.0, f=f)
    finally:
        os.environ.pop('BMDRT_ADOPT_REF', None)
    assert dec0['chosen'] == 'V-K1-ZARC'
    assert isinstance(dec0['adopt'], dict) and dec0['adopt'].get('ok') is False

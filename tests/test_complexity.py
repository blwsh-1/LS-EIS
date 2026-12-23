# -*- coding: utf-8 -*-
"""Stage D5：模型复杂度元数据 / 结构归约关系 / Shadow 复杂度受控选择 测试。

只读模块测试：不触发拟合、不改生产判决；验证元数据完整性、关系表目标
存在性、Shadow 选择规则（近优集合内最简）与新增结构准入证据分级。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import fit_complexity as fcx
import fit_models as fm


def test_complexity_metadata_complete():
    """108 个模型全部有描述；关键结构字段抽查。"""
    tb = fcx.tables()
    ms = tb['models']
    assert len(ms) == len(fm.MODELS), (len(ms), len(fm.MODELS))
    for name in fm.MODELS:
        d = ms[name]
        assert d['nparam'] == fm.MODELS[name].get('nparam'), name
        assert isinstance(d['n_arcs'], int), name
        assert isinstance(d['n_L'], int), name

    d = ms['V-K2-ZARC-Ws']
    assert (d['n_arcs'], d['diffusion'], d['n_L'], d['ideal_c']) == (2, 'Ws', 0, False)
    d = ms['V-K1-ZARC-W-L']
    assert (d['n_arcs'], d['diffusion'], d['n_L']) == (1, 'W', 1)
    d = ms['X-PALL-K2-ZARC-Ws']
    assert (d['n_arcs'], d['diffusion'], d['topology']) == (2, 'Ws', 'X-PALL')
    d = ms['N-nested2-Qb']
    assert (d['nested_layers'], d['nested'], d['special']) == (2, True, 'inner_CPE')
    d = ms['P-par2-W']
    assert (d['n_arcs'], d['diffusion'], d['ideal_c']) == (3, 'W', True)
    d = ms['P-3arcRL']
    assert (d['n_arcs'], d['n_L']) == (3, 1)
    # T15–T18 的 R_ad/tau_ad 是 RL 支路；P-ads 内含 (R+L) 支路。
    # T17 与 P-arcLpar 是同一网络的不同参数化：参数/负载/弧/L/嵌套全同。
    assert ms['T17_bmdrt_nested1']['n_L'] == 1
    assert ms['T15_bmdrt_adr']['n_L'] == 1
    assert ms['P-ads']['n_L'] == 1
    assert fcx._complexity6('T17_bmdrt_nested1') == fcx._complexity6('P-arcLpar')


def test_reduction_table_valid_and_meaningful():
    """归约目标全部存在、无自环、不重复；关键关系语义正确。"""
    tb = fcx.tables()
    red = tb['reductions']
    models = tb['models']
    for a, lst in red.items():
        assert a in models
        seen = set()
        for r in lst:
            assert r['model'] in models, (a, r)
            assert r['model'] != a, (a, r)
            assert r['kind'] in ('strict', 'limit', 'boundary', 'topological')
            key = (r['model'], r['relation'])
            assert key not in seen, (a, key)
            seen.add(key)

    def has(a, b, rel):
        return any(r['model'] == b and r['relation'] == rel
                   for r in red[a])

    assert has('V-K2-ZARC-W', 'V-K1-ZARC-W', 'drop_arc')
    assert has('V-K1-ZARC-Ws', 'V-K1-ZARC', 'drop_diffusion')
    assert has('V-K1-ZARC-Ws', 'V-K1-ZARC-W', 'tail_limit')
    assert has('V-K1-ZARC-W-L', 'V-K1-ZARC-W', 'drop_L')
    assert has('V-K1-ZARC', 'V-K1-RC', 'ideal_c_boundary')
    assert has('X-PALL-K2-ZARC-Ws', 'X-PALL-K1-ZARC-Ws', 'drop_arc')
    assert has('X-QSER-K3-ZARC-W', 'X-QSER-K2-ZARC-W', 'drop_arc')
    assert has('P-3arcRL', 'P-arcRL', 'drop_arc')
    assert has('T05_RQ_Wo', 'T04_RQ_W', 'tail_limit')
    assert has('T06_RQ_L', 'T03_RQ', 'drop_L')
    # 不可把不同族/不同拓扑硬凑成归约
    assert not any(r['model'].startswith('N-') for r in red['P-par2-W'])
    assert not any(r['model'].startswith('X-') for r in red['V-K1-ZARC-W'])


def test_parsimony_key_ordering():
    """简约键：少参数 < 多参数；同参数少弧/无扩散更简。"""
    assert fcx.parsimony_key('V-K1-ZARC') < fcx.parsimony_key('V-K2-ZARC')
    assert fcx.parsimony_key('V-K1-ZARC') < fcx.parsimony_key('V-K1-ZARC-W')
    # 同 nparam=5、同结构负载 2：无扩散（V-K1-ZARC-L，仅有 L）排在带扩散之前，
    # 与生产 _simp 的「K → 扩散 → L」同序
    k_w = fcx.parsimony_key('V-K1-ZARC-W')
    k_l = fcx.parsimony_key('V-K1-ZARC-L')
    assert k_w[:3] == k_l[:3]
    assert k_l < k_w
    assert fcx.parsimony_key('P-par2-W') > fcx.parsimony_key('V-K1-ZARC-W')


def _fit(bic, rwp=1.0, nparam=None, **kw):
    d = dict(bic=bic, rwp_w=rwp, rel_se={}, ci_outside=[],
             q_bound=False, max_corr=0.5, cond_number=100.0)
    d.update(kw)
    return d


def _dec(chosen, gates, adm):
    return dict(chosen=chosen, winner=chosen, state='B', gates=gates,
                admissible=adm)


def test_shadow_picks_simplest_in_tie():
    """近优集合内（ΔBIC<6）取最简；BIC 明显更优（≥6）时保持最优不强行降维。"""
    fits = {
        'V-K1-ZARC': _fit(-100.0, 1.05),          # nparam 4
        'V-K1-ZARC-Ws': _fit(-103.0, 0.98),       # nparam 6（BIC 最优）
        'V-K2-ZARC-W': _fit(-101.5, 0.99),        # nparam 8
        'V-K3-ZARC-Ws': _fit(-90.0, 1.2),         # 被硬门剔除
    }
    gates = {m: dict(hard=[], warn=[]) for m in fits}
    gates['V-K3-ZARC-Ws'] = dict(hard=['R1 标准误 ±60%'], warn=[])
    dec = _dec('V-K1-ZARC-Ws', gates, ['V-K1-ZARC-Ws', 'V-K2-ZARC-W', 'V-K1-ZARC'])
    sd = fcx.shadow_decision(dec, fits)
    assert sd['prod_chosen'] == 'V-K1-ZARC-Ws'
    assert sd['best_model'] == 'V-K1-ZARC-Ws'
    assert sd['tie_n'] == 3
    assert sd['shadow_chosen'] == 'V-K1-ZARC'
    assert sd['shadow_changed'] is True
    assert sd['shadow_change_kind'] == 'strict_simpler'
    ad = sd['admission']
    assert ad['model'] == 'V-K1-ZARC-Ws'
    assert ad['best_simpler'] == 'V-K1-ZARC'
    assert abs(ad['delta_bic_vs_simpler'] - (-3.0)) < 1e-6
    assert ad['evidence'] == 'indistinguishable'
    # 直接归约里应包含 V-K1-ZARC（drop_diffusion）
    rels = {(r['model'], r['relation']) for r in ad['direct_reductions']}
    assert ('V-K1-ZARC', 'drop_diffusion') in rels
    # 被硬门剔除的模型不得进入 tie / shadow
    assert 'V-K3-ZARC-Ws' not in sd['admissible']

    # BIC 差距 ≥6：最优复杂模型有实质证据，shadow 不降维
    fits2 = {'V-K1-ZARC': _fit(-100.0, 1.3),
             'V-K1-ZARC-Ws': _fit(-110.0, 0.95)}
    gates2 = {m: dict(hard=[], warn=[]) for m in fits2}
    dec2 = _dec('V-K1-ZARC-Ws', gates2, ['V-K1-ZARC-Ws', 'V-K1-ZARC'])
    sd2 = fcx.shadow_decision(dec2, fits2)
    assert sd2['shadow_chosen'] == 'V-K1-ZARC-Ws'
    assert sd2['shadow_changed'] is False
    assert sd2['admission']['evidence'] == 'supported'
    assert sd2['admission']['delta_bic_vs_simpler'] <= -6.0


def test_shadow_same_nparam_alternative_marked_alt():
    """同复杂度不同族互换属于 complexity_equivalent_alt，不算严格降维。"""
    fits = {'V-K1-ZARC-W': _fit(-100.0, 0.9),      # nparam 5
            'T04_RQ_W': _fit(-101.0, 0.85)}        # nparam 5，BIC 最优
    gates = {m: dict(hard=[], warn=[]) for m in fits}
    dec = _dec('T04_RQ_W', gates, ['T04_RQ_W', 'V-K1-ZARC-W'])
    sd = fcx.shadow_decision(dec, fits)
    # 同为 nparam=5：V-K1-ZARC-W 的 load=2（1 弧+W），T04 同 load；名字序决定
    assert sd['shadow_chosen'] in ('V-K1-ZARC-W', 'T04_RQ_W')
    if sd['shadow_changed']:
        assert sd['shadow_change_kind'] == 'complexity_equivalent_alt'


def test_admission_identifiability_flags():
    """可辨识性标记：rel_se 超 100%、参数强相关、近优多解。"""
    fits = {'P-par2-W': _fit(
        -825.0, 4.10, rel_se={'C1': 0.02, 'C2': 1.5, 'R1': 0.1})}
    gates = {'P-par2-W': dict(
        hard=[],
        warn=['参数强相关（C2↔C1 ρ=1.0000）', '近优多解（2 簇参数不同的解）'])}
    adm = ['P-par2-W']
    ad = fcx.admission(fits, gates, 'P-par2-W', adm)
    assert ad['evidence'] == 'only_admissible'
    idt = ad['identifiability']
    fl = idt['flags']
    assert fl['se_gt_100pct'] is True and fl['se_gt_50pct'] is True
    assert fl['strong_corr'] is True and fl['near_opt_multi'] is True
    assert idt['severe'] is True
    assert idt['rel_se_max'] == 1.5

    # 干净拟合：无严重标记
    fits2 = {'V-K1-ZARC': _fit(-966.0, 0.35, rel_se={'Rs': 0.01, 'R1': 0.1})}
    gates2 = {'V-K1-ZARC': dict(hard=[], warn=[])}
    ad2 = fcx.admission(fits2, gates2, 'V-K1-ZARC', ['V-K1-ZARC'])
    assert ad2['identifiability']['severe'] is False
    assert ad2['identifiability']['rel_se_max'] == 0.1


def test_shadow_no_admissible_returns_none():
    fits = {'V-K1-ZARC': _fit(-900.0, 5.0)}
    gates = {'V-K1-ZARC': dict(hard=['弧尾外推'], warn=[])}
    dec = dict(chosen=None, winner='V-K1-ZARC', state='C', gates=gates,
               admissible=[])
    sd = fcx.shadow_decision(dec, fits)
    assert sd['n_admissible'] == 0
    assert sd['shadow_chosen'] is None
    assert sd['admission'] is None

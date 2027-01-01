# -*- coding: utf-8 -*-
"""X 族 A 态封顶 + 简约排序修正测试（P0 shadow 后，2026-12-27）。

覆盖：
1. simple_rank_key：等价带内 X-QSER-K2-W（k 被视作 None）不再压过 P-arcRL；
   V-K1 仍压过 X-QSER-K1；X 内部仍按 BIC 比。
2. x_state_cap_reasons：
   - adoption 裕量：chosen Rwp / 全池最优 >1.4 → 封顶（环氧化-1V 3.295/2.208=1.49）；
   - 特殊弧告警：CPE 接近理想电容(n≥0.98) / 95% CI 越界 / 贴界 / 条件数 → 封顶；
   - 干净告警/裕量足够 → 不封顶；非 X chosen → 不适用。
3. result_state：X chosen + cap → B（note 写「证据不足以给 A」+ x_state_cap）；
   不触发时仍 A；P 族 chosen 不受影响。
"""
from __future__ import annotations
import os

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import fit_decide as fd


def _fits(bics):
    return {m: dict(bic=b, rwp_w=0.5) for m, b in bics.items()}


def test_simple_rank_key_x_does_not_beat_p_or_v_in_tie():
    fits = _fits({'P-arcRL': -1227.67, 'X-QSER-K2-ZARC-W': -1223.54})
    assert fd.simple_rank_key('P-arcRL', fits) < \
        fd.simple_rank_key('X-QSER-K2-ZARC-W', fits)
    fits2 = _fits({'V-K1-ZARC': -823.75, 'X-QSER-K1-ZARC-W': -826.26})
    assert fd.simple_rank_key('V-K1-ZARC', fits2) < \
        fd.simple_rank_key('X-QSER-K1-ZARC-W', fits2)
    # X 内部仍可比 BIC：无扩散/同 with_L 时低 BIC 优先
    fits3 = _fits({'X-QSER-K1-ZARC-W': -999.0, 'X-QSER-K2-ZARC-W': -996.0})
    assert fd.simple_rank_key('X-QSER-K1-ZARC-W', fits3) < \
        fd.simple_rank_key('X-QSER-K2-ZARC-W', fits3)


def _x_dec(chosen='X-QSER-K1-ZARC-W', rwp_ch=3.295, best_rwp=2.208,
           warn=None):
    return dict(
        chosen=chosen, winner=chosen,
        ranking=[
            dict(model=chosen, value=-893.22, rwp_w=rwp_ch, verdict='采纳'),
            dict(model='P-3arcRL', value=-912.0, rwp_w=best_rwp,
                 verdict='剔除：R1 贴上界'),
        ],
        gates={chosen: dict(hard=[], frac_best=1.0,
                            warn=(warn if warn is not None else [
                                'CPE 指数接近理想电容（n=1.0000≥0.98），'
                                '降维待 ΔBIC/RWP 证据判定',
                                '95% CI 越界：n1（区间不可靠）']))})


def test_x_state_cap_reasons_ratio_and_warnings():
    dec = _x_dec()
    rs = fd.x_state_cap_reasons(dec, 'X-QSER-K1-ZARC-W')
    assert any('1.49' in x and '采纳裕量不足' in x for x in rs), rs
    assert any('特殊弧参数告警' in x and 'CPE 指数接近理想电容' in x
               and 'CI 越界' in x for x in rs), rs
    # 裕量足够（<=1.4）且无敏感告警 → 不封顶
    dec2 = _x_dec(rwp_ch=2.9, best_rwp=2.208, warn=['某普通告警'])
    assert fd.x_state_cap_reasons(dec2, 'X-QSER-K1-ZARC-W') == []
    # 非 X chosen → 不适用
    dec3 = _x_dec(chosen='P-arcRL')
    assert fd.x_state_cap_reasons(dec3, 'P-arcRL') == []


def test_result_state_caps_x_a_to_b_on_marginal_case():
    dec = _x_dec()
    r = fd.result_state(dec)
    assert r['state'] == 'B', r
    assert r['x_state_cap'] and any('采纳裕量不足' in x for x in r['x_state_cap'])
    assert '证据不足以给 A' in r['state_note'], r['state_note']
    assert '不得当作唯一可采纳结论' in r['state_note']
    assert r['admissible']  # 不改 chosen/admissible
    # 两个条件都不触发 → 仍 A
    dec_ok = _x_dec(rwp_ch=2.6, best_rwp=2.208, warn=['普通告警'])
    r2 = fd.result_state(dec_ok)
    assert r2['state'] == 'A', r2
    assert r2['x_state_cap'] is None
    # P 族 chosen 不受 X cap 影响
    dec_p = dict(
        chosen='P-arcLpar', winner='P-arcLpar',
        ranking=[dict(model='P-arcLpar', value=-884.6, rwp_w=3.35),
                 dict(model='P-3arcRL', value=-900.0, rwp_w=2.21)],
        gates={'P-arcLpar': dict(hard=[], frac_best=1.0,
                                 warn=['CPE 指数接近理想电容'])},
    )
    rp = fd.result_state(dec_p)
    assert rp['state'] == 'A', rp
    assert rp['x_state_cap'] is None


def test_x_models_in_auto_batch2_pool():
    """X-QSER-K1/K2-W 正式接入默认 AUTO 池：只进 batch2（不占批一早停）。"""
    import fit_route as fr
    pool, b1, b2 = fr.escalation_batches()
    for m in fr.X_POOL_MODELS:
        assert m in pool and m in b2 and m not in b1, (m, pool, b1, b2)
    assert ('X-QSER-K1-ZARC-W', 'X-QSER-K2-ZARC-W') == tuple(fr.X_POOL_MODELS)
    # X 均只进批二，不进批一；Q6 默认再加入 2 条有真实证据的 X（Ws 与 RSER-K3-W），共 4 条
    assert all(not m.startswith('X-') for m in b1)
    _q = os.environ.get('BMDRT_Q6_POOL')
    os.environ['BMDRT_Q6_POOL'] = '0'
    try:
        _p0, _, _ = fr.escalation_batches()
        assert sum(1 for m in _p0 if m.startswith('X-')) == 2
    finally:
        if _q is None:
            os.environ.pop('BMDRT_Q6_POOL', None)
        else:
            os.environ['BMDRT_Q6_POOL'] = _q
    assert sum(1 for m in pool if m.startswith('X-')) == 4


def test_x_pool_does_not_shift_existing_model_seeds():
    """接入 X 后既有模型 seed 不变：同谱同 seed_basis 有无 X，rwp 逐位一致。"""
    import numpy as np
    import fit_pipeline as fp
    f = np.logspace(-1, 5, 25)
    w = 2 * np.pi * f
    z = 5 + 100 / (1 + (1j * w * 100 * 1e-4) ** 0.9)
    rng = np.random.default_rng(7)
    z = z * (1 + 0.006 * (rng.standard_normal(f.size)
                          + 1j * rng.standard_normal(f.size)))
    base_models = ['V-K1-ZARC', 'P-arcRL']
    xm = ['X-QSER-K1-ZARC-W', 'X-QSER-K2-ZARC-W']
    a = fp.fit_spectrum(f, z.real, z.imag, models=base_models, auto=False,
                        n_starts=2, seed_basis=base_models)
    b = fp.fit_spectrum(f, z.real, z.imag, models=base_models + xm,
                        auto=False, n_starts=2, seed_basis=base_models + xm)
    for m in base_models:
        assert a['fits'][m]['rwp_w'] == b['fits'][m]['rwp_w'], m

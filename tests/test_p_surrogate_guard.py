# -*- coding: utf-8 -*-
"""P 族替代拟合保护（Track 2，2026-12-27）测试。

规则：chosen 属 P 族且 frac_best<0.5（多起点不稳只告警的 custom 模型），
若存在 hard 为空的非 P 可用候选且与 chosen 的 ΔBIC<50（chosen 更好），
则把 state A 降为 B，并在 state_note / surrogate 里说明「P 族替代拟合」；
不改变 chosen/admissible/BIC。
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


def _row(m, bic, verdict='可用', metric='BIC'):
    return dict(model=m, value=bic, metric=metric, verdict=verdict)


def _dec(chosen='P-arcRL1', fb=0.25, alt='N-nested1-Wo',
         bic_ch=-1237.0, bic_alt=-1208.6):
    return dict(chosen=chosen, winner=chosen,
                ranking=[_row(chosen, bic_ch, '采纳'),
                         _row(alt, bic_alt, '候选')],
                gates={chosen: dict(hard=[], frac_best=fb),
                       alt: dict(hard=[], frac_best=1.0)})


def test_p_surrogate_demotes_a_to_b():
    r = fd.result_state(_dec())
    assert r['state'] == 'B', r
    assert r['equivalent'] == [], r
    s = r['surrogate']
    assert s and s['model'] == 'P-arcRL1' and s['alt'] == 'N-nested1-Wo', s
    assert abs(s['dbic'] - 28.4) < 1e-6, s
    assert 'P 族替代拟合' in r['state_note'], r['state_note']
    # 不改 chosen / admissible
    assert set(r['admissible']) == {'P-arcRL1', 'N-nested1-Wo'}
    assert r['state_label'] == fd.STATE_LABELS['B']


def test_p_surrogate_not_triggered_when_gap_large():
    r = fd.result_state(_dec(bic_alt=-1180.0))  # ΔBIC=57 >= 50
    assert r['state'] == 'A', r
    assert r['surrogate'] is None, r
    assert '唯一可采纳' in r['state_note']


def test_p_surrogate_not_triggered_when_multistart_stable():
    r = fd.result_state(_dec(fb=0.9))
    assert r['state'] == 'A', r
    assert r['surrogate'] is None


def test_p_surrogate_requires_non_p_alternative():
    # 唯一可用候选是同族 P：不触发（没有非 P 近亲）
    dec = _dec()
    dec['ranking'] = [_row('P-arcRL1', -1237.0, '采纳'),
                      _row('P-3arcRL', -1230.0, '候选')]
    dec['gates'] = {'P-arcRL1': dict(hard=[], frac_best=0.25),
                    'P-3arcRL': dict(hard=[], frac_best=1.0)}
    r = fd.result_state(dec)
    assert r['state'] == 'A', r
    assert r['surrogate'] is None


def test_p_surrogate_only_for_p_chosen():
    # V 族 chosen 即使 frac_best<0.5 也不触发（K≥2 多起点天然崎岖）
    dec = _dec(chosen='V-K3-ZARC', fb=0.25, alt='V-K2-ZARC',
               bic_ch=-938.0, bic_alt=-920.0)
    r = fd.result_state(dec)
    assert r['state'] == 'A', r
    assert r['surrogate'] is None


def test_p_surrogate_env_off():
    old = os.environ.get('BMDRT_P_SURROGATE_GUARD')
    try:
        os.environ['BMDRT_P_SURROGATE_GUARD'] = '0'
        r = fd.result_state(_dec())
        assert r['state'] == 'A', r
        assert r['surrogate'] is None
    finally:
        if old is None:
            os.environ.pop('BMDRT_P_SURROGATE_GUARD', None)
        else:
            os.environ['BMDRT_P_SURROGATE_GUARD'] = old

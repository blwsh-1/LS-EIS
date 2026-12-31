# -*- coding: utf-8 -*-
"""多谱联合分析第一阶段（joint_fit：共享拓扑、参数独立）单元测试。"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import joint_fit as jf  # noqa: E402
import fit_models as fm   # noqa: E402


def _synth(model, params, f):
    w = 2 * np.pi * f
    md = fm.MODELS[model]
    pn = list(md['param_names'])
    p = np.array([params[k] for k in pn], float)
    return md['z'](w, p)


def test_shared_topology_independent_params():
    f = np.logspace(-1, 4, 41)
    z1 = _synth('V-K1-ZARC', dict(Rs=10.0, R1=50.0, Q1=1e-3, n1=0.9), f)
    z2 = _synth('V-K1-ZARC', dict(Rs=12.0, R1=120.0, Q1=2e-3, n1=0.85), f)
    series = [dict(id='s1', f=f, z=z1), dict(id='s2', f=f, z=z2)]
    res = jf.search_shared_topologies(
        series, ['V-K2-ZARC', 'V-K1-ZARC'], n_starts=2)
    assert len(res) == 2 and res[0]['model'] == 'V-K1-ZARC', res
    best = res[0]
    assert best['n'] == 2 and best['n_pass'] == 2, best
    assert best['rank'] == 1 and res[1]['rank'] == 2
    assert best['bic_sum'] < res[1]['bic_sum']
    # 参数独立：两条谱的 R1 应分别接近各自的 50 / 120，而不是被共享成同一个数
    r1 = {r['sid']: r['params'].get('R1') for r in best['rows']}
    assert abs(r1['s1'] - 50.0) < 5.0 and abs(r1['s2'] - 120.0) < 12.0, r1
    assert abs(r1['s1'] - r1['s2']) > 30.0, r1
    # 每条谱的诊断都可单独追溯
    for r in best['rows']:
        assert r['ok'] and r['passed'] and r['hard'] == [], r
        assert r['rwp_w'] is not None and r['bic'] is not None
        assert r['k'] == 4, r['k']
    cov = jf.best_shared_topology(res)
    assert cov['covers_all'] and cov['model'] == 'V-K1-ZARC', cov


def test_shared_topology_failure_reporting():
    f = np.logspace(-1, 4, 41)
    z = _synth('V-K1-ZARC', dict(Rs=10.0, R1=80.0, Q1=1e-3, n1=0.9), f)
    series = [dict(id='only', f=f, z=z)]
    # 未知模型名：给出明确错误行而不是抛异常，汇总里计入 fail_reasons
    s = jf.fit_shared_topology(series, 'NO-SUCH-MODEL', n_starts=1)
    assert s['n'] == 1 and s['n_pass'] == 0, s
    assert s['n_error'] == 1 and s['fail_reasons'], s
    assert s['bic_sum'] is None, s
    cov = jf.best_shared_topology([s])
    assert cov and cov['covers_all'] is False, cov

    row = jf.fit_topology_one(f, z, 'NO-SUCH-MODEL', sid='x', n_starts=1)
    assert row['ok'] is False and row['passed'] is False
    assert row['error'] and 'NO-SUCH-MODEL' == row['model'], row


def test_series_normalization_validation():
    f = np.linspace(1, 5, 5)
    z = np.ones(5, complex)
    s = jf._norm_series([('a', f, z)])
    assert s[0]['id'] == 'a' and s[0]['mask'] is None
    try:
        jf._norm_series([])
        raise AssertionError('空序列应报错')
    except ValueError:
        pass
    try:
        jf._norm_series([dict(id='bad', f=f[:2], z=z)])
        raise AssertionError('长度不匹配应报错')
    except ValueError:
        pass

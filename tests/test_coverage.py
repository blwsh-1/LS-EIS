# -*- coding: utf-8 -*-
"""覆盖合同（fit_coverage）与 P0 修项测试。

覆盖：
- build_legacy_coverage 的 schema / 自洽性 / claim 文本（纯函数）；
- AUTO 结果带 coverage，且 fit_counts 已改为各批累计（不再只含最后一批）；
- unsampled_families(['AUTO']) 不再硬编码 ['X']。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import fit_coverage as fcov   # noqa: E402
import fit_engine as fe       # noqa: E402
import fit_models as fm       # noqa: E402
import fit_route as fr        # noqa: E402


def _zof(model, f, **kw):
    md = fm.MODELS[model]
    p = np.array([kw[k] for k in md['param_names']], float)
    return md['z'](2 * np.pi * f, p)


def test_legacy_coverage_schema_and_claim():
    fits = {
        'V-K1-ZARC': dict(bic=-120.0, rwp_w=1.2),
        'V-K2-ZARC': dict(bic=-118.0, rwp_w=1.3, skipped=True),
        'P-arcRL': dict(bic=-100.0, rwp_w=2.0),
    }
    gates = {'V-K1-ZARC': {'hard': []},
             'P-arcRL': {'hard': ['R 贴上界']}}
    cov = fcov.build_legacy_coverage(
        declared=['V-K1-ZARC', 'V-K2-ZARC', 'P-arcRL', 'X-QSER-K1-ZARC-W'],
        fits=fits, gates=gates, unrun=['X-QSER-K1-ZARC-W'],
        unrun_note='early_stop', search_scope='batch1_only',
        search_complete=False)
    assert cov['stage'] == 'legacy_auto'
    assert cov['search_scope'] == 'batch1_only' and cov['search_complete'] is False
    assert cov['truncated'] is False and cov['truncation'] is None
    ev = {e['model']: e for e in cov['evaluated_models']}
    assert set(ev) == set(fits)
    assert ev['V-K1-ZARC']['stage_reached'] == 'l1'
    assert ev['V-K1-ZARC']['l1']['ran'] is True
    assert ev['V-K1-ZARC']['l1']['passed'] is True
    assert ev['V-K2-ZARC']['l1']['skipped'] is True
    assert ev['V-K2-ZARC']['stage_reached'] == 'skipped'
    assert ev['V-K2-ZARC']['l1']['passed'] is None
    assert ev['P-arcRL']['l1']['passed'] is False
    assert ev['P-arcRL']['l1']['hard'] == ['R 贴上界']
    ne = cov['not_evaluated_models']
    assert len(ne) == 1 and ne[0]['model'] == 'X-QSER-K1-ZARC-W'
    assert ne[0]['reason'] == 'policy_stop' and ne[0]['note'] == 'early_stop'
    # 三部分互斥且覆盖声明集合
    assert (len(cov['evaluated_models']) + len(ne)
            == len(cov['declared_models']) == 4)
    assert cov['families']['V']['declared'] == 2
    assert cov['families']['V']['l1'] == 1 and cov['families']['V']['skipped'] == 1
    assert cov['families']['X']['not_evaluated'] == 1
    cl = cov['claim']
    assert '过渡口径' in cl and '4 个模型' in cl, cl
    assert '完成拟合 2 个' in cl and '剪枝跳过 1 个' in cl, cl
    assert '未评估 1 个（策略早停×1）' in cl, cl
    assert '未声明全集覆盖' in cl, cl
    # 声明内重复项去重、保序
    cov2 = fcov.build_legacy_coverage(
        declared=['V-K1-ZARC', 'V-K1-ZARC', 'V-K2-ZARC'], fits=fits)
    assert cov2['declared_models'] == ['V-K1-ZARC', 'V-K2-ZARC']


def test_auto_coverage_and_cumulative_counts():
    f = np.logspace(-1, 5, 51)
    z = _zof('V-K1-ZARC', f, Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9)
    rng = np.random.default_rng(3)
    z = z * (1 + 0.001 * (rng.standard_normal(f.size)
                          + 1j * rng.standard_normal(f.size)))
    res = fe.fit_spectrum(f, z.real, z.imag, models=['AUTO'], auto=True,
                          n_starts=2)
    rt = res['dec'].get('route') or {}
    cov = res.get('coverage')
    assert isinstance(cov, dict) and cov['stage'] == 'legacy_auto', cov
    assert rt.get('coverage') == cov
    decl = cov['declared_models']
    assert 'V-K1-ZARC' in decl
    ev_models = {e['model'] for e in cov['evaluated_models']}
    assert ev_models == (set(res['fits'].keys()) & set(decl))
    assert (len(cov['evaluated_models']) + len(cov['not_evaluated_models'])
            == len(decl))
    assert cov['claim'] and cov['claim'].endswith('。')
    # P0-1：fit_counts 累计写回（不再只是最后一批子流水线）
    assert res['fit_counts']['actual'] == rt['actual_fits'], (
        res['fit_counts'], rt['actual_fits'])
    assert res['fit_counts']['cache'] == rt['cache_hits']
    if 'reuse_hits' in rt:
        assert res['fit_counts']['reuse'] == rt['reuse_hits']


def test_auto_escalated_cumulative_counts():
    f = np.logspace(-1, 5, 41)
    z = _zof('V-K1-ZARC', f, Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9)
    orig_need, orig_batches = fr.need_escalate, fr.escalation_batches
    orig_pool = fr.escalation_pool
    try:
        fr.need_escalate = lambda res, ft: (
            True, ['forced'], {'state': 'C', 'rwp': 2.0, 'thr': 0.55})
        fr.escalation_pool = lambda extra=None, ft=None: [
            'V-K1-ZARC', 'V-K1-ZARC-W', 'P-RW']
        fr.escalation_batches = lambda extra=None, ft=None: (
            ['V-K1-ZARC', 'V-K1-ZARC-W', 'P-RW'],
            ['V-K1-ZARC', 'V-K1-ZARC-W'], ['P-RW'])
        res = fe.fit_spectrum(f, z.real, z.imag, models=['AUTO'], auto=True,
                              n_starts=2)
        rt = res['dec'].get('route') or {}
        assert rt.get('escalated') is True, rt
        assert res['fit_counts']['actual'] == rt['actual_fits'] > 0, (
            res['fit_counts'], rt.get('actual_fits'))
        cov = res.get('coverage') or {}
        assert cov.get('stage') == 'legacy_auto', cov
        assert set(cov['declared_models']) == {
            'V-K1-ZARC', 'V-K1-ZARC-W', 'P-RW'}
        assert (len(cov['evaluated_models'])
                + len(cov['not_evaluated_models'])
                == len(cov['declared_models']))
    finally:
        fr.need_escalate, fr.escalation_batches = orig_need, orig_batches
        fr.escalation_pool = orig_pool


def test_unsampled_families_auto_not_hardcoded():
    assert fm.unsampled_families(['AUTO']) == []
    assert fm.unsampled_families(['V']) == ['NA', 'P', 'X']
    assert fm.unsampled_families(['ALL']) == []

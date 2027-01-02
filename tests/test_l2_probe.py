# -*- coding: utf-8 -*-
"""P44 L2 定向补起点（晋级前探针）测试：配置/选择/偏好/帽与端到端契约。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import numpy as np

import fit_sched as fs


_ENV_KEYS = ('BMDRT_SCHED_L2', 'SCHED_L2', 'SCHED_L2_PROBE_FAMILIES',
             'SCHED_L2_EXTRA_STARTS_CAP', 'SCHED_L2_TIME_S',
             'SCHED_L2_PROBE_MAX_NFEV', 'SCHED_TOP_N', 'SCHED_FAMILY_MIN',
             'SCHED_CELL_MIN', 'SCHED_RESCUE_N')


def _clean_env():
    saved = {k: os.environ.get(k) for k in _ENV_KEYS}
    for k in saved:
        os.environ.pop(k, None)
    return saved


def _restore_env(saved):
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def _rec(m, bic, clean=True, status='converged'):
    return dict(model=m, status=status, starts=4, start_src=['init'],
                cost=1.0, rwp_w=1.0, bic=bic, k=9, at_bound=[],
                pre_hard=([] if clean else ['Rs 标准误 ±60%（该电阻不可辨识）']),
                frac_best=0.25, max_R_se=0.1, cond=10.0, elapsed_s=0.1,
                err=None)


def test_l2_env_cfg_and_seed():
    saved = _clean_env()
    try:
        assert fs.l2_enabled() is True
        cfg = fs.l2_cfg()
        assert cfg['extra_starts_cap'] == 16
        assert cfg['time_s'] == 15.0
        assert cfg['families'] == ('P',)
        assert cfg['probe_max_nfev'] == 300
        assert fs.params()['l2_policy'] == fs.SCHED_L2_POLICY
        s1 = fs.l2_probe_seed('P-ads')
        assert s1 == fs.l2_probe_seed('P-ads')
        assert s1 != fs.l0_seed('P-ads')
        assert s1 != fs.l2_probe_seed('P-3branch')
        # env 覆盖族 / 帽 / 时间 / 关闭开关
        os.environ['SCHED_L2_PROBE_FAMILIES'] = 'P,NA'
        os.environ['SCHED_L2_EXTRA_STARTS_CAP'] = '4'
        os.environ['SCHED_L2_TIME_S'] = '7.5'
        os.environ['SCHED_L2_PROBE_MAX_NFEV'] = '120'
        c2 = fs.l2_cfg()
        assert c2['families'] == ('P', 'NA') and c2['extra_starts_cap'] == 4
        assert c2['time_s'] == 7.5 and c2['probe_max_nfev'] == 120
        os.environ['BMDRT_SCHED_L2'] = '0'
        assert fs.l2_enabled() is False
        assert fs.params()['l2_policy'] == 'off'
        os.environ.pop('BMDRT_SCHED_L2')
        os.environ['SCHED_L2'] = 'off'
        assert fs.l2_enabled() is False
    finally:
        _restore_env(saved)


def test_l2_rec_better_clean_priority_and_boundaries():
    clean_hi = dict(bic=-100.0, pre_hard=[])
    dirty_lo = dict(bic=-200.0, pre_hard=['R1 标准误 ±60%'])
    # clean 优先于更低 BIC 的 dirty
    assert fs._l2_rec_better(clean_hi, dirty_lo) is True
    assert fs._l2_rec_better(dirty_lo, clean_hi) is False
    # 同级取低 BIC；相同不替换
    assert fs._l2_rec_better(dict(bic=-150.0, pre_hard=[]), clean_hi) is True
    assert fs._l2_rec_better(dict(bic=-100.0, pre_hard=[]), clean_hi) is False
    # 非有限/缺失 BIC 不替换
    assert fs._l2_rec_better(dict(bic=None, pre_hard=[]), clean_hi) is False
    assert fs._l2_rec_better(dict(bic=np.nan, pre_hard=[]), clean_hi) is False
    assert fs._l2_rec_better(dict(bic=-999.0, pre_hard=[]), dict(bic=None)) is True


def test_l2_rescue_selection_preference_and_caps():
    saved = _clean_env()
    orig = fs.l2_probe_one
    try:
        recs = {
            'V-K1-ZARC': _rec('V-K1-ZARC', -900.0),
            'P-3branch': _rec('P-3branch', -420.0, clean=True),
            'P-ads': _rec('P-ads', -400.0, clean=False),
            'P-RW': _rec('P-RW', -300.0, clean=True),
            'P-arcRL1': _rec('P-arcRL1', None, clean=True,
                             status='timeout'),
        }
        calls = []

        def stub_probe(f, z, m, ctx=None, max_nfev=None):
            calls.append((m, max_nfev))
            if m == 'P-3branch':
                # dirty 且 BIC 更低：不得替换 clean 的 L0 记录
                return dict(model=m, status='converged', starts=1,
                            start_src=['init'], cost=1.0, rwp_w=0.5,
                            bic=-900.0, k=9, at_bound=[], frac_best=1.0,
                            pre_hard=['R1 标准误 ±60%'], max_R_se=0.5,
                            cond=10.0, elapsed_s=0.1, err=None)
            if m == 'P-ads':
                # clean 且更低：替换
                return dict(model=m, status='converged', starts=1,
                            start_src=['init'], cost=1.0, rwp_w=0.2,
                            bic=-450.0, k=9, at_bound=[], frac_best=1.0,
                            pre_hard=[], max_R_se=0.01, cond=2.0,
                            elapsed_s=0.1, err=None)
            # P-RW：clean 更低（-350 < -300）→ 替换
            return dict(model=m, status='converged', starts=1,
                        start_src=['init'], cost=1.0, rwp_w=0.3,
                        bic=-350.0, k=2, at_bound=[], frac_best=1.0,
                        pre_hard=[], max_R_se=0.01, cond=2.0,
                        elapsed_s=0.1, err=None)

        fs.l2_probe_one = stub_probe
        out = fs.l2_rescue(None, None, recs,
                           pool=['V-K1-ZARC'], p=fs.params())
        info = out['info']
        # 只探未进池的 P 候选（V 不在族内；timeout 跳过），按 L0 BIC 升序
        assert [m for m, _ in calls] == ['P-3branch', 'P-ads', 'P-RW'], calls
        assert info['probed'] == 3 and info['starts_used'] == 3
        assert info['truncated'] is False
        assert out['records']['P-3branch']['bic'] == -420.0
        assert out['records']['P-3branch']['l2_probe'] is False
        assert out['records']['P-ads']['bic'] == -450.0
        assert out['records']['P-ads']['l2_probe'] is True
        assert out['records']['P-ads']['l2_probe_bic'] == -450.0
        assert out['records']['P-RW']['bic'] == -350.0
        assert 'P-ads' in info['improved'] and 'P-RW' in info['improved']
        assert 'P-3branch' not in info['improved']
        # 原记录不被原地改动（深一层的拷贝）
        assert recs['P-ads']['bic'] == -400.0

        # 帽=2：只探前两个，余下写 truncated + remaining
        os.environ['SCHED_L2_EXTRA_STARTS_CAP'] = '2'
        calls.clear()
        out2 = fs.l2_rescue(None, None, recs, pool=['V-K1-ZARC'],
                            p=fs.params())
        assert [m for m, _ in calls] == ['P-3branch', 'P-ads']
        assert out2['info']['probed'] == 2
        assert out2['info']['truncated'] is True
        assert out2['info']['remaining'] == ['P-RW']

        # 关闭族：不探任何候选
        os.environ['SCHED_L2_PROBE_FAMILIES'] = ''
        calls.clear()
        out3 = fs.l2_rescue(None, None, recs, pool=['V-K1-ZARC'],
                            p=fs.params())
        assert calls == [] and out3['info']['probed'] == 0
    finally:
        fs.l2_probe_one = orig
        _restore_env(saved)


def test_sched_l2_end_to_end_and_disable():
    saved = _clean_env()
    for k, v in (('SCHED_TOP_N', '1'), ('SCHED_FAMILY_MIN', '0'),
                 ('SCHED_CELL_MIN', '0'), ('SCHED_RESCUE_N', '0')):
        os.environ[k] = v
    import fit_pipeline as fp
    orig_l0, orig_fit, orig_probe = fs.l0_screen, fp.fit_spectrum, fs.l2_probe_one
    try:
        f = np.logspace(-1, 3, 12)
        z = np.ones(12, complex)
        captured = {}

        def stub_l0(f_, z_, models=None, p=None, budget_s=None, progress=None):
            recs = {'V-K1-ZARC': _rec('V-K1-ZARC', -100.0),
                    'P-3branch': _rec('P-3branch', -60.0),
                    'P-ads': _rec('P-ads', -50.0)}
            return dict(records=recs, order=list(recs), sel=[],
                        truncated=False, n_retried=0, truncation=None,
                        elapsed_s=0.1, budget_s=25.0)

        def stub_probe(f_, z_, m, ctx=None, max_nfev=None):
            if m == 'P-ads':
                return dict(model=m, status='converged', starts=1,
                            start_src=['init'], cost=0.1, rwp_w=0.2,
                            bic=-500.0, k=9, at_bound=[], frac_best=1.0,
                            pre_hard=[], max_R_se=0.01, cond=2.0,
                            elapsed_s=0.05, err=None)
            return dict(model=m, status='converged', starts=1,
                        start_src=['init'], cost=0.1, rwp_w=2.0,
                        bic=-20.0, k=9, at_bound=[], frac_best=0.25,
                        pre_hard=[], max_R_se=0.5, cond=50.0,
                        elapsed_s=0.05, err=None)

        def stub_fit(f_, zr, zi, models=None, **kw):
            captured['models'] = list(models or [])
            fits = {m: dict(bic=100.0, rwp_w=1.0) for m in models}
            return dict(chosen=models[0], fits=fits,
                        dec=dict(state='A',
                                 gates={m: {'hard': []} for m in models}),
                        coverage={})

        fs.l0_screen = stub_l0
        fp.fit_spectrum = stub_fit
        fs.l2_probe_one = stub_probe
        r = fs.fit_spectrum_sched(f, z.real, z.imag)
        s = r['sched']
        cov = r['coverage']
        assert 'P-ads' in s['l1_pool'], s['l1_pool']
        # 只增不减：原晋级池成员必须保留（不因 L2 重排被挤出）
        assert 'V-K1-ZARC' in s['l1_pool'], s['l1_pool']
        assert 'l2_probe' in (s['reasons'].get('P-ads') or [])
        assert s['l2']['probed'] == 2
        assert s['l2']['promoted_new'] == ['P-ads']
        assert s['l2']['pool_n_before'] == 1 and s['l2']['pool_n_after'] == 2
        assert cov.get('stage') == 'l0+l1+l2'
        assert cov.get('l2_truncated') is False
        assert cov.get('l2_promoted') == ['P-ads']
        assert 'P-ads' in captured['models'] and 'V-K1-ZARC' in captured['models']
        assert s['params']['l2_policy'] == fs.SCHED_L2_POLICY

        # 回滚开关：关 L2 后不探针、池维持初始结果、stage 回 l0+l1
        os.environ['BMDRT_SCHED_L2'] = '0'
        r2 = fs.fit_spectrum_sched(f, z.real, z.imag)
        s2 = r2['sched']
        assert s2['l2']['policy'] == 'off' and s2['l2']['probed'] == 0
        assert 'P-ads' not in s2['l1_pool']
        assert r2['coverage'].get('stage') == 'l0+l1'
        assert s2['params']['l2_policy'] == 'off'
    finally:
        fs.l0_screen, fp.fit_spectrum = orig_l0, orig_fit
        fs.l2_probe_one = orig_probe
        _restore_env(saved)

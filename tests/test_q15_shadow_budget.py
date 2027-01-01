# -*- coding: utf-8 -*-
"""Q15：线上 shadow/on 的 L0 预算与离线主表（l0_budget_s=300.0）对齐测试。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import fit_route as fr
import fit_sched as fs


def test_sched_l0_budget_s_env_and_default():
    saved = {k: os.environ.get(k) for k in ('BMDRT_SCHED_L0_BUDGET_S', 'BMDRT_SCHED')}
    try:
        for k in saved:
            os.environ.pop(k, None)
        assert fs.sched_mode() == 'off'  # 默认 off 不因本修复改变
        assert fr.sched_l0_budget_s() == 300.0
        os.environ['BMDRT_SCHED_L0_BUDGET_S'] = '45'
        assert fr.sched_l0_budget_s() == 45.0
        os.environ['BMDRT_SCHED_L0_BUDGET_S'] = '0'
        assert fr.sched_l0_budget_s() is None
        os.environ['BMDRT_SCHED_L0_BUDGET_S'] = 'bad'
        assert fr.sched_l0_budget_s() == 300.0
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_fit_spectrum_auto_passes_aligned_l0_budget_in_shadow_and_on():
    old_fs = fs.fit_spectrum_sched
    old_impl = fr._fit_spectrum_auto_impl
    old_onres = fr._sched_on_result
    captured = []

    def stub_sched(f, zre, zim, **kw):
        captured.append(kw)
        return dict(chosen='V-K1-ZARC', fits={'V-K1-ZARC': {'bic': -100.0, 'rwp_w': 1.0}},
                    dec=dict(state='A'),
                    sched=dict(l1_pool=['V-K1-ZARC'], promoted=['V-K1-ZARC'],
                               l0_elapsed_s=1.0, l1_elapsed_s=2.0, total_s=3.0,
                               l0_budget_s=kw.get('l0_budget_s')),
                    coverage={'stage': 'l0+l1', 'claim': 'ok', 'search_complete': False})

    def stub_prod(*a, **kw):
        return dict(chosen='V-K1-ZARC', fits={'V-K1-ZARC': {'bic': -100.0, 'rwp_w': 1.0}},
                    dec=dict(state='A', route={'token': 'AUTO'}, reason='ok'))

    fs.fit_spectrum_sched = stub_sched
    fr._fit_spectrum_auto_impl = stub_prod
    fr._sched_on_result = lambda r: r
    saved = {k: os.environ.get(k) for k in ('BMDRT_SCHED', 'BMDRT_SCHED_L0_BUDGET_S')}
    try:
        os.environ.pop('BMDRT_SCHED_L0_BUDGET_S', None)
        os.environ['BMDRT_SCHED'] = 'shadow'
        r1 = fr.fit_spectrum_auto([1.0, 2.0], [1.0, 1.0], [0.1, 0.1], ['AUTO'])
        sh = r1['dec']['route']['shadow_sched']
        assert captured[-1].get('l0_budget_s') == 300.0
        assert sh.get('l0_budget_s') == 300.0
        assert 'progress' not in captured[-1]  # 影子不污染生产进度

        os.environ['BMDRT_SCHED_L0_BUDGET_S'] = '80'
        fr.fit_spectrum_auto([1.0, 2.0], [1.0, 1.0], [0.1, 0.1], ['AUTO'])
        assert captured[-1].get('l0_budget_s') == 80.0

        # AUTO_SHADOW 令牌（env=off）也走同一预算口径
        os.environ.pop('BMDRT_SCHED', None)
        os.environ.pop('BMDRT_SCHED_L0_BUDGET_S', None)
        r2 = fr.fit_spectrum_auto([1.0, 2.0], [1.0, 1.0], [0.1, 0.1], ['AUTO_SHADOW'])
        assert captured[-1].get('l0_budget_s') == 300.0
        assert r2['dec']['route']['shadow_sched'].get('token_forced') is True

        # on 模式同样带对齐预算与进度透传
        os.environ['BMDRT_SCHED'] = 'on'
        fr.fit_spectrum_auto([1.0, 2.0], [1.0, 1.0], [0.1, 0.1], ['AUTO'],
                             progress=lambda *a: None)
        assert captured[-1].get('l0_budget_s') == 300.0
        assert 'progress' in captured[-1]
    finally:
        fs.fit_spectrum_sched = old_fs
        fr._fit_spectrum_auto_impl = old_impl
        fr._sched_on_result = old_onres
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

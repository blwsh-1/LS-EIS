# -*- coding: utf-8 -*-
"""Q4：调度器指纹纯排序先验（SCHED_FP_PRIOR=order_only）测试。"""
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


def _clean_env():
    saved = {k: os.environ.get(k)
             for k in ('SCHED_FP_PRIOR', 'SCHED_FP_BONUS')}
    for k in saved:
        os.environ.pop(k, None)
    return saved


def _restore_env(saved):
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def test_fp_prior_env_and_params():
    saved = _clean_env()
    try:
        assert fs.fp_prior_mode() == 'bonus_union'
        p0 = fs.params()
        assert p0['fp_prior'] == 'bonus_union' and p0['fp_bonus'] == 5.0
        os.environ['SCHED_FP_PRIOR'] = 'order_only'
        os.environ['SCHED_FP_BONUS'] = '9'
        p1 = fs.params()
        assert p1['fp_prior'] == 'order_only' and p1['fp_bonus'] == 0.0
        os.environ['SCHED_FP_PRIOR'] = 'weird'
        assert fs.fp_prior_mode() == 'bonus_union'
    finally:
        _restore_env(saved)


def _rec(m, bic, clean=True):
    return dict(model=m, status='converged', bic=bic, cost=1.0, rwp_w=1.0,
                k=int((fs.MODELS.get(m) or {}).get('K') or 0),
                pre_hard=([] if clean else ['R1 标准误 ±60%']))


def test_promote_order_only_vs_bonus_union():
    saved = _clean_env()
    old_pg = fs.SCHED_PARENT_GUARD
    fs.SCHED_PARENT_GUARD = False
    try:
        # FP_BEST 在 sel 内，L0 BIC=100；EV_BEST 不在 sel，L0 BIC=97。
        # FP_LATE 在 sel 内，L0 BIC=300（纯靠指纹保送才进 L1）。
        recs = {
            'V-K1-ZARC': _rec('V-K1-ZARC', 97.0),       # EV_BEST
            'V-K2-ZARC': _rec('V-K2-ZARC', 100.0),      # FP_BEST
            'V-K3-ZARC': _rec('V-K3-ZARC', 300.0),      # FP_LATE
        }
        sel = ['V-K2-ZARC', 'V-K3-ZARC']
        p0 = fs.params()
        p0.update(top_n=1, cap=1, family_min=0, cell_min=0,
                  slack_bic=0.1, rescue_n=0)
        pr0 = fs.promote(recs, sel=sel, p=p0)
        # bonus_union：V-K2-ZARC 靠 5 分加分以 score 95 < 97 挤掉 97 的 V-K1-ZARC；
        # 且落选 V-K3-ZARC 仍因指纹并集进 pool。
        assert pr0['promoted'][0] == 'V-K2-ZARC'
        assert 'V-K3-ZARC' in pr0['pool']
        assert 'fingerprint' in pr0['reasons']['V-K3-ZARC']

        os.environ['SCHED_FP_PRIOR'] = 'order_only'
        p1 = fs.params()
        p1.update(top_n=1, cap=1, family_min=0, cell_min=0,
                  slack_bic=0.1, rescue_n=0)
        pr1 = fs.promote(recs, sel=sel, p=p1)
        # order_only：纯按 L0 BIC 排序，V-K1-ZARC 胜；落选 V-K3-ZARC 不进 pool。
        assert pr1['promoted'] == ['V-K1-ZARC'], pr1
        assert pr1['pool'] == ['V-K1-ZARC'], pr1
        assert 'fingerprint' not in (pr1['reasons'].get('V-K1-ZARC') or [])
        # 全失败空榜兜底：order_only 不拿指纹池兜底，交外层中性 V-K1-ZARC 兜底
        bad = {'V-K3-ZARC': dict(_rec('V-K3-ZARC', np.nan), bic=np.nan)}
        assert fs.promote(bad, sel=sel, p=p1)['pool'] == []
    finally:
        fs.SCHED_PARENT_GUARD = old_pg
        _restore_env(saved)


def test_sched_end_to_end_records_fp_prior_and_l1_pool(monkeypatch=None):
    saved = _clean_env()
    for k in ('SCHED_TOP_N', 'SCHED_FAMILY_MIN', 'SCHED_CELL_MIN'):
        saved[k] = os.environ.get(k)
        os.environ[k] = '1' if k == 'SCHED_TOP_N' else '0'
    import fit_pipeline as fp
    orig_l0, orig_fit = fs.l0_screen, fp.fit_spectrum
    try:
        f = np.logspace(-1, 3, 12)
        z = np.ones(12, complex)
        captured = {}

        def stub_l0(f_, z_, models=None, p=None, budget_s=None, progress=None):
            recs = {'V-K1-ZARC': _rec('V-K1-ZARC', 50.0),
                    'V-K3-ZARC': _rec('V-K3-ZARC', 500.0)}
            return dict(records=recs, order=list(recs), sel=['V-K3-ZARC'],
                        truncated=False, n_retried=0, truncation=None,
                        elapsed_s=0.1, budget_s=25.0)

        def stub_fit(f_, zr, zi, models=None, **kw):
            captured['models'] = list(models or [])
            fits = {m: dict(bic=100.0, rwp_w=1.0) for m in models}
            return dict(chosen=models[0], fits=fits,
                        dec=dict(state='A', gates={m: {'hard': []} for m in models}),
                        coverage={})

        fs.l0_screen = stub_l0
        fp.fit_spectrum = stub_fit
        # 对照：默认 bonus_union 下 V-K3-ZARC 落选也经指纹并集进 L1
        r0 = fs.fit_spectrum_sched(f, z.real, z.imag, promote_cap=1)
        assert r0['sched']['l1_pool'] == ['V-K1-ZARC', 'V-K3-ZARC'], r0['sched']['l1_pool']

        os.environ['SCHED_FP_PRIOR'] = 'order_only'
        r = fs.fit_spectrum_sched(f, z.real, z.imag, promote_cap=1)
        assert r['sched']['params']['fp_prior'] == 'order_only'
        assert r['sched']['params']['fp_bonus'] == 0.0
        # sel 中的 V-K3-ZARC L0 太差且未晋级 → order_only 下不得保送 L1
        assert r['sched']['l1_pool'] == ['V-K1-ZARC']
        assert captured['models'] == ['V-K1-ZARC']
    finally:
        fs.l0_screen, fp.fit_spectrum = orig_l0, orig_fit
        _restore_env(saved)

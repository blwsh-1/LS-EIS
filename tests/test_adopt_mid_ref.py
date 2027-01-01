# -*- coding: utf-8 -*-
"""Q16 / P40 后续评审：adopt_gate 中段侧翼（mid）参考子池口径测试。

规则（默认 q16_bic，env BMDRT_ADOPT_MID_REF=legacy 回旧）：
  全谱 rwp 参考池保持 adopt_ref_pool（stable）不变；只给 band_by_model
  派生子池：chosen + 无硬门候选 + 相对 chosen ΔBIC <= STATE_EQUIV_DBIC(6)
  的硬门候选。阈值 MID_FLANK_* 与 ADOPT_* 一律不动。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import numpy as np

import fit_decide as fd


def _env_pop(*names):
    saved = {n: os.environ.get(n) for n in names}
    for n in names:
        os.environ.pop(n, None)
    return saved


def _env_restore(saved):
    for n, v in saved.items():
        if v is None:
            os.environ.pop(n, None)
        else:
            os.environ[n] = v


def test_adopt_mid_ref_pool_filter_and_boundaries():
    saved = _env_pop('BMDRT_ADOPT_MID_REF', 'BMDRT_ADOPT_REF')
    try:
        ch = 'K1'
        fits = {
            'K1': {'params': {}, 'bic': -600.0},
            'adm_ok': {'params': {}, 'bic': -550.0},
            'hard_eq6': {'params': {}, 'bic': -594.0},     # ΔBIC = +6.0 恰好入带
            'hard_gt6': {'params': {}, 'bic': -593.99},    # ΔBIC > +6 出带
            'hard_better': {'params': {}, 'bic': -660.0},  # BIC 更优但硬门未过
            'unstable_goodbic': {'params': {}, 'bic': -700.0},
        }
        diag = {
            'K1': {'hard': []},
            'adm_ok': {'hard': []},
            'hard_eq6': {'hard': ['R2 标准误 ±300%（该电阻不可辨识）']},
            'hard_gt6': {'hard': ['R2 标准误 ±300%（该电阻不可辨识）']},
            'hard_better': {'hard': ['R2 标准误 ±300%（该电阻不可辨识）']},
            'unstable_goodbic': {'hard': ['多起点不稳（最优起点占比 0.25）']},
        }
        order = list(fits)
        base = fd.adopt_ref_pool(order, fits, diag)
        # 上游 stable 池仍保留贴界/SE 等硬门、剔除多起点不稳（Q16 不扩大）
        assert 'unstable_goodbic' not in base
        assert 'hard_better' in base
        mid_pool = fd.adopt_mid_ref_pool(ch, fits, diag, base)
        assert mid_pool == ['K1', 'adm_ok', 'hard_eq6', 'hard_better'], mid_pool

        # legacy 回滚：mid 池完全等于全谱参考池
        os.environ['BMDRT_ADOPT_MID_REF'] = 'legacy'
        assert fd.adopt_mid_ref_policy() == 'legacy'
        assert fd.adopt_mid_ref_pool(ch, fits, diag, base) == base
        os.environ.pop('BMDRT_ADOPT_MID_REF', None)
        assert fd.adopt_mid_ref_policy() == 'q16_bic'

        # chosen 缺失 / BIC 非有限 → 保守退回 base_pool
        assert fd.adopt_mid_ref_pool(None, fits, diag, base) == base
        fits_bad = dict(fits, K1={'params': {}, 'bic': np.nan})
        assert fd.adopt_mid_ref_pool(ch, fits_bad, diag, base) == base
    finally:
        _env_restore(saved)


def _fits_for_decide(flank_bic):
    ch = 'V-K1-ZARC'
    fl = 'V-K2-ZARC'
    fits = {
        ch: dict(model=ch, params={'Rs': 10.0, 'R1': 60.0, 'Q1': 1e-3, 'n1': 0.9},
                 bic=-600.0, rmse=0.02, rwp=2.0, rwp_w=2.0, acf=0.1,
                 frac_best=1.0, rel_se={'R1': 0.05, 'Rs': 0.01},
                 max_corr=0.5, cond_number=10.0,
                 band={'low': 2.0, 'mid': 1.5, 'high': 2.2}),
        # 硬门：R2 标准误 300%（非多起点不稳，故留在 stable 参考池）；
        # rwp_w=1.6 → 全谱比 2.0/1.6=1.25 < 1.5（不触发全谱门），
        # mid 1.5 vs 0.4 = 3.75×、差 1.1pp ≥0.5，全谱差 0.4pp ≥0.3 → 只看 mid 参考池。
        fl: dict(model=fl, bic=flank_bic, rmse=0.016, rwp=1.6, rwp_w=1.6,
                 acf=0.1, frac_best=1.0, max_corr=0.6, cond_number=20.0,
                 params={'Rs': 10.0, 'R1': 50.0, 'Q1': 1e-3, 'n1': 0.9,
                         'R2': 10.0, 'Q2': 1e-4, 'n2': 0.85},
                 rel_se={'R1': 0.05, 'R2': 3.0},
                 band={'low': 1.8, 'mid': 0.4, 'high': 2.0}),
    }
    return fits


def test_decide_mid_ref_pool_end_to_end_and_legacy():
    saved = _env_pop('BMDRT_ADOPT_MID_REF', 'BMDRT_ADOPT_REF')
    try:
        f = np.logspace(-1, 4, 21)
        w = 2 * np.pi * f
        z = 10.0 + 60.0 / (1 + 1j * w * 0.02)

        # 1) 硬门侧翼 BIC 比 chosen 差 +30（>6）：默认不再压 chosen
        dec = fd.decide(_fits_for_decide(-570.0), z, rs_hf=10.0, f_peak=10.0, f=f)
        assert dec['chosen'] == 'V-K1-ZARC'
        assert dec['adopt'] is None, dec['adopt']
        assert dec['gates']['V-K2-ZARC']['hard'], '测试夹具侧翼应被硬门剔除'

        # legacy 回滚下，同一侧翼仍触发 mid 门
        os.environ['BMDRT_ADOPT_MID_REF'] = 'legacy'
        try:
            dec_leg = fd.decide(_fits_for_decide(-570.0), z, rs_hf=10.0,
                                f_peak=10.0, f=f)
        finally:
            os.environ.pop('BMDRT_ADOPT_MID_REF', None)
        assert dec_leg['chosen'] == 'V-K1-ZARC'
        assert dec_leg['adopt'] is not None
        assert dec_leg['adopt'].get('gate') == 'mid', dec_leg['adopt']

        # 2) 硬门侧翼 BIC 比 chosen 好 −30：结构证据强，默认仍触发 mid 门
        dec2 = fd.decide(_fits_for_decide(-630.0), z, rs_hf=10.0, f_peak=10.0, f=f)
        assert dec2['chosen'] == 'V-K1-ZARC'
        assert dec2['adopt'] is not None
        assert dec2['adopt'].get('gate') == 'mid', dec2['adopt']
    finally:
        _env_restore(saved)


def test_adopt_mid_ref_rule_fingerprint_tracks_toggle():
    old_env = os.environ.get('BMDRT_ADOPT_MID_REF')
    old_fp = fd._RULE_FP
    try:
        os.environ.pop('BMDRT_ADOPT_MID_REF', None)
        fd._RULE_FP = None
        h_on = fd.rule_fingerprint()['thresholds_sha1']
        os.environ['BMDRT_ADOPT_MID_REF'] = 'legacy'
        fd._RULE_FP = None
        h_off = fd.rule_fingerprint()['thresholds_sha1']
        assert h_on != h_off
    finally:
        fd._RULE_FP = old_fp
        if old_env is None:
            os.environ.pop('BMDRT_ADOPT_MID_REF', None)
        else:
            os.environ['BMDRT_ADOPT_MID_REF'] = old_env

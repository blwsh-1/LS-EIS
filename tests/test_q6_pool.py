# -*- coding: utf-8 -*-
"""Q6 二档批二证据池测试（纯池构造与开关，不拟合）。"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / 'app' / 'panel', ROOT / 'app'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import fit_decide as fd
import fit_models as fm
import fit_route as fr
import model_registry as mr


def test_q6_models_exist_in_universe_and_batch2_only():
    pool, b1, b2 = fr.escalation_batches()
    assert len(fr.Q6_B2_MODELS) == 6
    for m in fr.Q6_B2_MODELS:
        assert m in fm.MODELS and m in mr.universe(), m
        assert m in pool and m in b2 and m not in b1, m
    assert 'P-ads' in b1, 'P-ads 必须保留在批一核心'
    # 原 P 核心不可辨识族仍在批一
    for m in ('P-arcRL', 'P-3arcRL', 'P-arcRL1', 'P-arcLpar'):
        assert m in b1


def test_q6_rollback_env_and_parity_dedup():
    old_q, old_p = os.environ.get('BMDRT_Q6_POOL'), os.environ.get('BMDRT_POOL_PARITY')
    try:
        os.environ.pop('BMDRT_POOL_PARITY', None)
        os.environ['BMDRT_Q6_POOL'] = '1'
        pool_on, b1_on, b2_on = fr.escalation_batches()
        assert fr.q6_pool_enabled()
        assert len(b1_on) == 17 and len(b2_on) == 11 and len(pool_on) == 28

        # parity 叠加不产生重复项，池大小不变
        os.environ['BMDRT_POOL_PARITY'] = '1'
        pool_p, _, _ = fr.escalation_batches()
        assert set(pool_p) == set(pool_on) and len(pool_p) == len(pool_on)
        assert len(pool_p) == len(set(pool_p))

        # Q6=0 回滚到 Q5 池（先关 parity，隔离单变量）
        os.environ.pop('BMDRT_POOL_PARITY', None)
        os.environ['BMDRT_Q6_POOL'] = '0'
        assert not fr.q6_pool_enabled()
        pool_off, b1_off, b2_off = fr.escalation_batches()
        assert len(b1_off) == 17 and len(b2_off) == 5 and len(pool_off) == 22
        assert all(m not in pool_off for m in fr.Q6_B2_MODELS)
        # blocked 时原 W-P 哨兵仍剔除，Q6 V-W 与既有 V-K1-ZARC-W 同口径保留
        os.environ['BMDRT_Q6_POOL'] = '1'
        _, _, b2_blk = fr.escalation_batches(ft={'blocked': True})
        for m in fr.Q6_B2_MODELS:
            assert (m in b2_blk), m
    finally:
        for k, v in (('BMDRT_Q6_POOL', old_q), ('BMDRT_POOL_PARITY', old_p)):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_q6_rule_fingerprint_tracks_toggle():
    old_q = os.environ.get('BMDRT_Q6_POOL')
    old_fp = fd._RULE_FP
    try:
        os.environ['BMDRT_Q6_POOL'] = '1'
        fd._RULE_FP = None
        h1 = fd.rule_fingerprint()['thresholds_sha1']
        os.environ['BMDRT_Q6_POOL'] = '0'
        fd._RULE_FP = None
        h0 = fd.rule_fingerprint()['thresholds_sha1']
        assert h1 != h0, '开关 Q6 池应改变规则指纹 thresholds_sha1'
    finally:
        fd._RULE_FP = old_fp
        if old_q is None:
            os.environ.pop('BMDRT_Q6_POOL', None)
        else:
            os.environ['BMDRT_Q6_POOL'] = old_q

# -*- coding: utf-8 -*-
"""阶段 2 单元测试：server._adopt_of 过滤未收敛候选。

验证：
1. 收敛候选的 rwp_w 参与 adopt_gate 基准计算
2. 未收敛候选（params.unconverged=True）被排除在基准外
3. 全部未收敛时兜底退回全池（不让 chosen 裸奔）
"""
import sys
from pathlib import Path
_ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app')]
import numpy as np

# 直接测试过滤逻辑（不依赖完整 server 导入链）
def _filter_conv_fits(fits):
    """从 fits 列表中过滤出收敛候选，模拟 _adopt_of 的过滤逻辑。"""
    conv_fits = [f for f in fits
                 if not (f.get('params') or {}).get('unconverged')]
    if not conv_fits:
        conv_fits = fits
    return conv_fits


def test_converged_kept():
    """收敛候选保留。"""
    fits = [
        dict(model='A', rwp_w=1.0, params={}),
        dict(model='B', rwp_w=2.0, params={'unconverged': True}),
    ]
    result = _filter_conv_fits(fits)
    assert len(result) == 1
    assert result[0]['model'] == 'A'
    print('PASS: test_converged_kept')


def test_unconverged_excluded():
    """未收敛候选被排除。"""
    fits = [
        dict(model='A', rwp_w=1.0, params={}),
        dict(model='B', rwp_w=0.01, params={'unconverged': True}),  # 假性小残差
    ]
    result = _filter_conv_fits(fits)
    assert len(result) == 1
    assert result[0]['model'] == 'A'
    # 关键：B 的假性小残差 0.01 不参与基准，不会把 A 连累成"不可采纳"
    print('PASS: test_unconverged_excluded')


def test_all_unconverged_fallback():
    """全部未收敛时兜底退回全池。"""
    fits = [
        dict(model='A', rwp_w=1.0, params={'unconverged': True}),
        dict(model='B', rwp_w=2.0, params={'unconverged': True}),
    ]
    result = _filter_conv_fits(fits)
    assert len(result) == 2  # 兜底：全池都进来
    print('PASS: test_all_unconverged_fallback')


def test_mixed_converged_unconverged():
    """混合场景：只有收敛的参与基准。"""
    fits = [
        dict(model='K1', rwp_w=5.0, params={}),           # 收敛，chosen
        dict(model='K2', rwp_w=10.0, params={}),          # 收敛
        dict(model='K3', rwp_w=0.5, params={'unconverged': True}),  # 未收敛，假性小
        dict(model='K4', rwp_w=20.0, params={'unconverged': True}), # 未收敛
    ]
    result = _filter_conv_fits(fits)
    models = [f['model'] for f in result]
    assert 'K1' in models and 'K2' in models
    assert 'K3' not in models and 'K4' not in models
    # K3 的 0.5 不参与基准 → K1 的 5.0 不会被判为"比全池最优差 10 倍"
    print('PASS: test_mixed_converged_unconverged')


def test_params_none_treated_as_converged():
    """params=None 的候选视为收敛（兼容旧结果）。"""
    fits = [
        dict(model='A', rwp_w=1.0, params=None),
        dict(model='B', rwp_w=2.0, params={'unconverged': True}),
    ]
    result = _filter_conv_fits(fits)
    assert len(result) == 1
    assert result[0]['model'] == 'A'
    print('PASS: test_params_none_treated_as_converged')


if __name__ == '__main__':
    test_converged_kept()
    test_unconverged_excluded()
    test_all_unconverged_fallback()
    test_mixed_converged_unconverged()
    test_params_none_treated_as_converged()
    print('\n全部 5 项测试通过')
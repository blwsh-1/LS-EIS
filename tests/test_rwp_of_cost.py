# -*- coding: utf-8 -*-
"""阶段 1 单元测试：_rwp_of_cost 分母与 rwp_w 同源。

验证：
1. _rwp_of_cost 的新分母 = Σ|Z·wt|²（与 rwp_w 同源），不再是 Σ|Z|²
2. 对真实 EIS 谱形状，新公式在残差大时正确拒绝早停
3. 对简单谱（残差小），新公式正确允许早停
4. 数值关系：新公式 ≥ 旧公式（保守方向）
"""
import sys
from pathlib import Path
_ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app')]
import numpy as np
import fit_engine as FE

def test_denominator_is_wsum2():
    """_rwp_of_cost 的第二个参数是 wsum2=Σ|Z·wt|²，不是 z 本身。"""
    z = np.array([1+2j, 3+4j, 5+6j])
    wt = FE._weights_for_z(z)
    wsum2 = float(np.sum(np.abs(z * wt) ** 2))
    cost = 10.0
    rwp = FE._rwp_of_cost(cost, wsum2)
    expected = np.sqrt(2 * cost / wsum2)
    assert abs(rwp - expected) < 1e-10, f'{rwp} != {expected}'
    print('PASS: test_denominator_is_wsum2')

def test_old_vs_new_direction():
    """对真实 EIS 谱，新公式 ≥ 旧公式（保守方向）。"""
    w = 2 * np.pi * np.logspace(-2, 5, 61)
    # 多弧三支路（典型真实 EIS 形状）
    z = (5.0 + 1/(7.6e-6*(1j*w)**0.90 + 1/50.0)
         + 1/(5.5e-4*(1j*w)**0.85 + 1/150.0)
         + 1/(120.0 + 1j*w*0.03))
    cost = 100.0
    # 旧公式
    den_old = float(np.sum(np.abs(z) ** 2))
    rwp_old = np.sqrt(2 * cost / den_old)
    # 新公式
    wt = FE._weights_for_z(z)
    wsum2 = float(np.sum(np.abs(z * wt) ** 2))
    rwp_new = FE._rwp_of_cost(cost, wsum2)
    assert rwp_new >= rwp_old, f'新({rwp_new}) < 旧({rwp_old})'
    print(f'PASS: test_old_vs_new_direction (new={rwp_new:.4f} >= old={rwp_old:.6f})')

def test_gate_blocks_bad_fit():
    """残差大的谱，新公式正确阻止早停。"""
    w = 2 * np.pi * np.logspace(-2, 5, 61)
    z = (5.0 + 1/(7.6e-6*(1j*w)**0.90 + 1/50.0)
         + 1/(5.5e-4*(1j*w)**0.85 + 1/150.0)
         + 1/(120.0 + 1j*w*0.03))
    wt = FE._weights_for_z(z)
    wsum2 = float(np.sum(np.abs(z * wt) ** 2))
    # 模拟一个残差较大的解（cost 对应 rwp_w ~20%）
    cost_bad = 0.5 * 2 * (0.20 * np.sqrt(wsum2 / 2))**2  # 反推 cost
    rwp = FE._rwp_of_cost(cost_bad, wsum2)
    assert rwp > FE.EARLY_STOP_RWP, f'门应阻止（rwp={rwp:.4f} > {FE.EARLY_STOP_RWP}）'
    print(f'PASS: test_gate_blocks_bad_fit (rwp={rwp:.4f} > {FE.EARLY_STOP_RWP})')

def test_gate_allows_good_fit():
    """残差小的谱，新公式正确允许早停。"""
    w = 2 * np.pi * np.logspace(-2, 5, 61)
    z = 5.0 + 1/(2e-4*(1j*w)**0.85 + 1/40.0)  # 简单单弧
    wt = FE._weights_for_z(z)
    wsum2 = float(np.sum(np.abs(z * wt) ** 2))
    # 模拟一个残差极小的解（rwp_w < 1%）
    cost_good = 0.5 * 2 * (0.005 * np.sqrt(wsum2 / 2))**2
    rwp = FE._rwp_of_cost(cost_good, wsum2)
    assert rwp < FE.EARLY_STOP_RWP, f'门应通过（rwp={rwp:.6f} < {FE.EARLY_STOP_RWP}）'
    print(f'PASS: test_gate_allows_good_fit (rwp={rwp:.6f} < {FE.EARLY_STOP_RWP})')

def test_real_spectrum_fit_one():
    """用 fit_one 拟合多弧谱，验证 _rwp_of_cost 与 rwp_w 量级一致。"""
    w = 2 * np.pi * np.logspace(-2, 5, 61)
    z = (5.0 + 1/(7.6e-6*(1j*w)**0.90 + 1/50.0)
         + 1/(5.5e-4*(1j*w)**0.85 + 1/150.0)
         + 1/(120.0 + 1j*w*0.03))
    r = FE.fit_one(w, z, 'V-K1-ZARC', n_starts=2, seed=42)
    rss_w = r['rss_w']
    wt = FE._weights_for_z(z)
    wsum2 = float(np.sum(np.abs(z * wt) ** 2))
    rwp_cost = FE._rwp_of_cost(rss_w / 2.0, wsum2)
    # 真 rwp_w
    p = r['p']
    zm = FE.MODELS['V-K1-ZARC']['z'](w, p)
    e = zm - z
    rwp_w_true = float(np.sqrt(np.mean(np.abs(e*wt)**2)) / np.sqrt(np.mean(np.abs(z*wt)**2)))
    # _rwp_of_cost 应该与 rwp_w 同量级（差一个常数因子，因为分母定义略不同）
    # 关键：两者都应该在同一个数量级，不再是 100 倍差距
    ratio = rwp_cost / (rwp_w_true + 1e-15)
    assert 0.5 < ratio < 2.0, f'ratio={ratio:.2f} 不在 (0.5, 2.0) 内'
    print(f'PASS: test_real_spectrum_fit_one (rwp_cost={rwp_cost:.4f}, rwp_w={rwp_w_true:.4f}, ratio={ratio:.2f})')

if __name__ == '__main__':
    test_denominator_is_wsum2()
    test_old_vs_new_direction()
    test_gate_blocks_bad_fit()
    test_gate_allows_good_fit()
    test_real_spectrum_fit_one()
    print('\n全部 5 项测试通过')
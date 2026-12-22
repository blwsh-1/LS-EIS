# -*- coding: utf-8 -*-
"""阶段 3 单元测试：fit_one best 选择优先收敛解。

验证：
1. 有收敛解时，best 总是收敛解（即使未收敛解 cost 更低）
2. 全未收敛时，best 退回未收敛解（兜底）
3. 收敛解之间的选择仍按最低 cost
"""
import sys
from pathlib import Path
_ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app')]
import numpy as np
import fit_engine as FE


class MockSol:
    """模拟 scipy least_squares 的解对象。"""
    def __init__(self, cost, success=True, status=1, x=None):
        self.cost = cost
        self.success = success
        self.status = status
        self.x = x if x is not None else np.array([1.0])
        self.nfev = 100
        self.message = 'test'


def test_converged_preferred():
    """有收敛解时，best 总是收敛解。"""
    # 模拟：未收敛解 cost=1.0，收敛解 cost=5.0
    # 旧代码会选未收敛解（cost 更低），新代码应选收敛解
    sols = [
        MockSol(cost=1.0, success=False, status=0),  # 未收敛，cost 低
        MockSol(cost=5.0, success=True, status=1),   # 收敛，cost 高
    ]

    # 模拟 fit_one 的选择逻辑
    best = None
    best_conv = None
    for sol in sols:
        _is_conv = bool(getattr(sol, 'success', True)) \
                   and int(getattr(sol, 'status', 1)) != 0
        if _is_conv and (best_conv is None or sol.cost < best_conv.cost):
            best_conv = sol
        if best is None or sol.cost < best.cost:
            best = sol

    # 阶段 3 修复：有收敛解时替换 best
    if best_conv is not None and best is not best_conv:
        best = best_conv

    assert best is sols[1], f'应选收敛解 (cost=5.0)，实际选了 cost={best.cost}'
    print('PASS: test_converged_preferred')


def test_all_unconverged_fallback():
    """全未收敛时，best 退回未收敛解（兜底）。"""
    sols = [
        MockSol(cost=1.0, success=False, status=0),
        MockSol(cost=2.0, success=False, status=0),
    ]

    best = None
    best_conv = None
    for sol in sols:
        _is_conv = bool(getattr(sol, 'success', True)) \
                   and int(getattr(sol, 'status', 1)) != 0
        if _is_conv and (best_conv is None or sol.cost < best_conv.cost):
            best_conv = sol
        if best is None or sol.cost < best.cost:
            best = sol

    if best_conv is not None and best is not best_conv:
        best = best_conv

    # 全未收敛，best_conv=None，best 应保持为最低 cost 的未收敛解
    assert best is sols[0], f'应选最低 cost 的未收敛解 (cost=1.0)，实际 cost={best.cost}'
    print('PASS: test_all_unconverged_fallback')


def test_converged_among_converged():
    """收敛解之间仍按最低 cost 选择。"""
    sols = [
        MockSol(cost=5.0, success=True, status=1),
        MockSol(cost=3.0, success=True, status=1),   # 收敛且更低
        MockSol(cost=4.0, success=True, status=1),
    ]

    best = None
    best_conv = None
    for sol in sols:
        _is_conv = bool(getattr(sol, 'success', True)) \
                   and int(getattr(sol, 'status', 1)) != 0
        if _is_conv and (best_conv is None or sol.cost < best_conv.cost):
            best_conv = sol
        if best is None or sol.cost < best.cost:
            best = sol

    if best_conv is not None and best is not best_conv:
        best = best_conv

    assert best is sols[1], f'应选最低 cost 的收敛解 (cost=3.0)，实际 cost={best.cost}'
    print('PASS: test_converged_among_converged')


def test_mixed_unconverged_lower_cost():
    """未收敛解 cost 更低时，仍选收敛解。"""
    # 这是阶段 3 修复的核心场景：
    # 未收敛解因 max_nfev 用尽而停在"途中"，cost 看起来低但不是真极小值
    sols = [
        MockSol(cost=0.5, success=False, status=0),  # 未收敛，假性低 cost
        MockSol(cost=2.0, success=True, status=1),   # 收敛，真极小值
        MockSol(cost=3.0, success=False, status=0),  # 未收敛
    ]

    best = None
    best_conv = None
    for sol in sols:
        _is_conv = bool(getattr(sol, 'success', True)) \
                   and int(getattr(sol, 'status', 1)) != 0
        if _is_conv and (best_conv is None or sol.cost < best_conv.cost):
            best_conv = sol
        if best is None or sol.cost < best.cost:
            best = sol

    if best_conv is not None and best is not best_conv:
        best = best_conv

    assert best is sols[1], f'应选收敛解 (cost=2.0)，实际选了 cost={best.cost}'
    print('PASS: test_mixed_unconverged_lower_cost')


def test_real_fit_one_convergence():
    """用真实 fit_one 验证：多起点拟合后 best 应收敛。"""
    w = 2 * np.pi * np.logspace(-2, 5, 61)
    z = 5.0 + 1/(2e-4*(1j*w)**0.85 + 1/40.0)  # 简单单弧，容易收敛

    r = FE.fit_one(w, z, 'V-K1-ZARC', n_starts=4, seed=42)

    # 验证 best 是收敛的
    assert r['opt']['converged'] is True, f'best 应收敛，实际 status={r["opt"]["status"]}'
    print(f'PASS: test_real_fit_one_convergence (converged={r["opt"]["converged"]})')


if __name__ == '__main__':
    test_converged_preferred()
    test_all_unconverged_fallback()
    test_converged_among_converged()
    test_mixed_unconverged_lower_cost()
    test_real_fit_one_convergence()
    print('\n全部 5 项测试通过')
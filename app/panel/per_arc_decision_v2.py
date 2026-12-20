# -*- coding: utf-8 -*-
"""
Stage 10 Task B-3.1.2: 逐弧判决生产集成修复 (V2 架构)

新架构：逐弧生成候选拓扑 + 统一真实拟合 + 统一判决 + 最终拓扑复核

核心原则：不要通过依次修改模型来实现逐弧降维，而是通过生成候选拓扑来实现。
这样天然避免 Arc 0 → Arc 1 和 Arc 1 → Arc 0 的处理顺序问题。
"""

import sys
import numpy as np
from typing import Dict, List, Tuple, Optional, Any, Callable
from dataclasses import dataclass, field
from itertools import combinations

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))


# ============================================================
# 1. 数据结构定义
# ============================================================

@dataclass(frozen=True)
class ArcInfo:
    """弧身份信息 - 永远使用原始弧索引"""
    original_index: int  # 原始弧索引 (0-based)
    n_original: float    # 原始 ZARC 拟合得到的 n
    eligible: bool       # 是否通过资格检查


@dataclass
class FitResult:
    """真实拟合结果"""
    topology: Tuple[str, ...]  # 如 ("RC", "ZARC")
    params: Optional[Dict[str, Any]] = None
    rss: float = float("inf")
    bic: float = float("inf")
    converged: bool = False
    success: bool = False
    error_message: Optional[str] = None


@dataclass
class DecisionResult:
    """最终判决结果"""
    topology: Tuple[str, ...]
    accepted: bool
    delta_bic: float
    reason: str
    fit_result: Optional[FitResult] = None


# ============================================================
# 2. 逐弧资格检查
# ============================================================

def check_arc_eligibility(
    original_n_values: List[float],
    target_arc_indices: List[int],
    threshold: float = 0.99,
) -> Dict[int, bool]:
    """
    每条弧独立判断，不进行集合级拒绝。
    
    Args:
        original_n_values: 原始 ZARC 拟合的 n 值列表
        target_arc_indices: 目标弧索引列表 (0-based)
        threshold: n 阈值 (默认 0.99)
    
    Returns:
        每条弧的资格结果字典
    """
    results = {}
    
    for arc_idx in target_arc_indices:
        # 检查索引有效性
        if arc_idx < 0 or arc_idx >= len(original_n_values):
            results[arc_idx] = False
            continue
        
        n = original_n_values[arc_idx]
        
        # 严格检查：必须有限且大于阈值
        eligible = (
            n is not None
            and np.isfinite(n)
            and n > threshold
        )
        
        results[arc_idx] = eligible
    
    return results


# ============================================================
# 3. 候选拓扑生成 (消除顺序依赖)
# ============================================================

def generate_candidate_topologies(
    num_arcs: int,
    eligible_arcs: List[int],
) -> List[Tuple[str, ...]]:
    """
    生成所有允许的降维组合。
    
    例如 K=2，eligible_arcs=[0, 1]：
    - ZARC + ZARC  (都不降维)
    - RC   + ZARC  (只降 Arc 0)
    - ZARC + RC    (只降 Arc 1)
    - RC   + RC    (都降维)
    
    关键优势：无论传入 [0, 1] 还是 [1, 0]，生成的候选拓扑都一致。
    这就从架构上消除了顺序依赖。
    
    Args:
        num_arcs: 总弧数
        eligible_arcs: 通过资格检查的弧索引列表
    
    Returns:
        候选拓扑列表
    """
    candidates = []
    eligible_arcs = tuple(sorted(eligible_arcs))  # 排序消除顺序依赖
    
    # 生成所有可能的组合 (从 0 个降维到全部降维)
    for count in range(len(eligible_arcs) + 1):
        for reduced in combinations(eligible_arcs, count):
            topology = tuple(
                "RC" if i in reduced else "ZARC"
                for i in range(num_arcs)
            )
            candidates.append(topology)
    
    return candidates


# ============================================================
# 4. 拟合适配层
# ============================================================

def production_fit_adapter(
    topology: Tuple[str, ...],
    freq: np.ndarray,
    impedance: np.ndarray,
    p0_extra: Optional[List[Dict[str, Any]]] = None,
) -> FitResult:
    """
    根据拓扑构建实际电路表达式并拟合。
    
    Args:
        topology: 电路拓扑，如 ("RC", "ZARC")
        freq: 角频率数组 (rad/s)
        impedance: 阻抗数组
        p0_extra: 可选的初始参数列表（用于引导拟合）
    
    Returns:
        FitResult，converged 字段始终为显式 bool（字段缺失时按 False 处理）
    """
    try:
        import fit_engine as fe
        
        # 1. 构建电路表达式
        arc_types = '-'.join(topology)
        K = len(topology)
        # 全 RC 的既有模型名是 V-Kn-RC（不是 V-Kn-RC-RC…）；全 ZARC 同理
        if all(a == 'RC' for a in topology):
            circuit = f"V-K{K}-RC"
        elif all(a == 'ZARC' for a in topology):
            circuit = f"V-K{K}-ZARC"
        else:
            circuit = f"V-K{K}-{arc_types}"
        
        # 2. 检查模型是否存在
        if circuit not in fe.MODELS:
            # 尝试注册混合模型
            try:
                from register_mixed_models import _register_mixed_vk
                _register_mixed_vk(fe.MODELS, K=K)
            except Exception as e:
                return FitResult(
                    topology=topology,
                    success=False,
                    error_message=f"模型注册失败：{e}",
                )
        
        if circuit not in fe.MODELS:
            return FitResult(
                topology=topology,
                success=False,
                error_message=f"模型 {circuit} 不存在",
            )
        
        # 3. 调用真实拟合
        # fit_one(w, z, model, ...) 中 w 是角频率 (rad/s)
        fit_kwargs = dict(n_starts=8, seed=42)
        if p0_extra:
            fit_kwargs['p0_extra'] = p0_extra
        
        result = fe.fit_one(freq, impedance, circuit, **fit_kwargs)
        
        if result is None:
            return FitResult(
                topology=topology,
                success=False,
                error_message="拟合返回 None",
            )
        
        # 4. 检查收敛状态 — 字段缺失按不合格处理（P0-2 修复）
        converged = False  # 默认不收敛
        if 'opt' in result and isinstance(result['opt'], dict):
            if 'converged' in result['opt']:
                converged = bool(result['opt']['converged'])
        if not converged and 'params' in result and isinstance(result['params'], dict):
            if 'unconverged' in result['params']:
                converged = not bool(result['params']['unconverged'])
        
        rss = result.get('rss_w', float("inf"))
        bic = result.get('bic', float("inf"))
        
        return FitResult(
            topology=topology,
            params=result.get('params'),
            rss=float(rss) if rss is not None else float("inf"),
            bic=float(bic) if bic is not None else float("inf"),
            converged=converged,
            success=True,
        )
        
    except Exception as e:
        return FitResult(
            topology=topology,
            success=False,
            error_message=f"拟合异常：{str(e)}",
        )


# ============================================================
# 5. 完整 BIC 判决 (保留原有逻辑)
# ============================================================

def evaluate_reduction(
    zarc_fit: FitResult,
    candidate_fit: FitResult,
    target_arc_n: float,
    rss_tolerance: float = 0.01,
    bic_threshold: float = 6.0,
) -> Tuple[bool, str]:
    """
    完整保留原有 BIC 两层判决及全部安全条件。
    
    判决逻辑：
    - ΔBIC < -6: 统计证据支持简化，但仍需通过资格和安全检查
    - -6 ≤ ΔBIC ≤ 6: 进入简约性判决
    - ΔBIC > 6: 拒绝简化
    
    Args:
        zarc_fit: 原始 ZARC 拟合结果
        candidate_fit: 候选模型拟合结果
        target_arc_n: 目标弧的 n 值
        rss_tolerance: RSS 容差
        bic_threshold: BIC 阈值
    
    Returns:
        (是否接受，原因)
    """
    # 基础检查
    if not candidate_fit.success:
        return False, f"fit_failed: {candidate_fit.error_message}"
    
    # P0-2 修复：收敛硬门 — 非收敛候选不得进入接受路径
    if not getattr(candidate_fit, 'converged', False):
        return False, "fit_not_converged: candidate fit did not converge"
    
    if not np.isfinite(target_arc_n):
        return False, "invalid_n: n is NaN or Inf"
    
    if target_arc_n <= 0.99:
        return False, f"n_not_eligible: n={target_arc_n:.4f} ≤ 0.99"
    
    # P0-2 修复：RSS/BIC 有效性检查（非有限值不得接受）
    if not np.isfinite(candidate_fit.rss) or candidate_fit.rss <= 0:
        return False, f"invalid_candidate_rss: rss={candidate_fit.rss}"
    
    if not np.isfinite(candidate_fit.bic):
        return False, f"invalid_candidate_bic: bic={candidate_fit.bic}"
    
    if not np.isfinite(zarc_fit.rss) or zarc_fit.rss <= 0:
        return False, "invalid_baseline_rss"
    
    if not np.isfinite(zarc_fit.bic):
        return False, "invalid_baseline_bic"
    
    # 计算 ΔBIC 和 RSS 损失
    delta_bic = candidate_fit.bic - zarc_fit.bic
    rss_loss = (candidate_fit.rss - zarc_fit.rss) / zarc_fit.rss

    # RSS 容差检查
    if rss_loss > rss_tolerance:
        return False, f"rss_tolerance_exceeded: {rss_loss*100:.2f}% > {rss_tolerance*100:.0f}%"

    # 两层判决（按文档定义的三层逻辑）
    if delta_bic < -bic_threshold:
        # 统计证据强烈支持简化
        return True, "strong_bic_support"
    elif delta_bic > bic_threshold:
        # BIC 明确支持保留 ZARC
        return False, "bic_supports_zarc"
    else:
        # -6 ≤ ΔBIC ≤ 6：BIC 无显著差异，进入简约性判决
        # 候选模型参数更少或更简单时接受
        return True, "parsimony_accepted"


# ============================================================
# 6. 统一评估所有候选拓扑
# ============================================================

def evaluate_all_topologies(
    candidates: List[Tuple[str, ...]],
    zarc_fit: FitResult,
    original_n_values: List[float],
    freq: np.ndarray,
    impedance: np.ndarray,
    fit_adapter: Callable,
    rss_tolerance: float = 0.01,
    bic_threshold: float = 6.0,
) -> List[DecisionResult]:
    """
    统一评估所有候选拓扑。
    
    Args:
        candidates: 候选拓扑列表
        zarc_fit: 原始 ZARC 拟合结果
        original_n_values: 原始 n 值列表
        freq: 频率数组
        impedance: 阻抗数组
        fit_adapter: 拟合适配函数
        rss_tolerance: RSS 容差
        bic_threshold: BIC 阈值
    
    Returns:
        判决结果列表
    """
    results = []
    
    for topology in candidates:
        # 找出需要降维的弧
        reduced_arcs = [
            i for i, model in enumerate(topology)
            if model == "RC"
        ]
        
        # 原始 ZARC 拓扑不需要重复降维资格检查
        if not reduced_arcs:
            # 这是原始拓扑，直接接受
            results.append(DecisionResult(
                topology=topology,
                accepted=True,
                delta_bic=0.0,
                reason="original_zarc_topology",
                fit_result=zarc_fit,
            ))
            continue
        
        # 对每条降维弧独立检查资格
        eligibility_check = all(
            original_n_values[i] > 0.99
            and np.isfinite(original_n_values[i])
            for i in reduced_arcs
        )
        
        if not eligibility_check:
            continue  # 跳过不合格拓扑
        
        # 每个候选拓扑都进行真实拟合
        fit_result = fit_adapter(topology, freq, impedance)
        
        if not fit_result.success:
            continue
        
        # 使用完整判决逻辑
        # 注意：这里使用第一个降维弧的 n 值作为代表
        target_n = original_n_values[reduced_arcs[0]] if reduced_arcs else 1.0
        
        accepted, reason = evaluate_reduction(
            zarc_fit, 
            fit_result, 
            target_arc_n=target_n,
            rss_tolerance=rss_tolerance,
            bic_threshold=bic_threshold,
        )
        
        delta_bic = fit_result.bic - zarc_fit.bic
        
        results.append(DecisionResult(
            topology=topology,
            accepted=accepted,
            delta_bic=delta_bic,
            reason=reason,
            fit_result=fit_result,
        ))
    
    return results


# ============================================================
# 7. 主函数：逐弧判决流程
# ============================================================

def per_arc_decision_v2(
    zarc_fit_result: Dict[str, Any],
    target_arc_indices: List[int],
    freq: np.ndarray,
    impedance: np.ndarray,
    rss_tolerance: float = 0.01,
    bic_threshold: float = 6.0,
    verbose: bool = True,
) -> Dict[str, Any]:
    """
    逐弧独立判决 V2 版本。
    
    流程：
    1. 提取原始 ZARC 拟合结果
    2. 逐弧资格检查
    3. 生成候选拓扑
    4. 统一评估所有候选拓扑
    5. 选择最终拓扑
    
    Args:
        zarc_fit_result: 原始 ZARC 拟合结果
        target_arc_indices: 目标弧索引列表
        freq: 频率数组
        impedance: 阻抗数组
        rss_tolerance: RSS 容差
        bic_threshold: BIC 阈值
        verbose: 是否打印详细信息
    
    Returns:
        判决结果
    """
    if verbose:
        print("\n" + "="*80)
        print("逐弧独立判决 V2")
        print("="*80)
    
    # 步骤 1: 提取原始 ZARC 拟合结果
    original_n_values = zarc_fit_result['n_values']
    K = len(original_n_values)
    
    zarc_fit = FitResult(
        topology=tuple(["ZARC"] * K),
        params=zarc_fit_result.get('params'),
        rss=float(zarc_fit_result['rss']),
        bic=float(zarc_fit_result['bic']),
        converged=bool(zarc_fit_result.get('converged', True)),
        success=True,
    )
    
    if verbose:
        print(f"\n【步骤 1】原始 ZARC 拟合结果:")
        print(f"  K = {K}")
        print(f"  n_values = {original_n_values}")
        print(f"  RSS = {zarc_fit.rss:.6e}")
        print(f"  BIC = {zarc_fit.bic:.2f}")
    
    # 步骤 2: 逐弧资格检查
    eligibility_results = check_arc_eligibility(
        original_n_values,
        target_arc_indices,
        threshold=0.99,
    )
    
    eligible_arcs = [idx for idx, eligible in eligibility_results.items() if eligible]
    
    if verbose:
        print(f"\n【步骤 2】逐弧资格检查:")
        for idx, eligible in eligibility_results.items():
            status = "✅ 合格" if eligible else "❌ 不合格"
            print(f"  Arc {idx}: {status}")
        print(f"  合格弧：{eligible_arcs}")
    
    if not eligible_arcs:
        if verbose:
            print(f"\n❌ 没有合格弧，返回原始 ZARC 模型")
        
        return {
            'accepted': False,
            'target_model': 'ZARC-ZARC',
            'decision': {
                'reason': 'no_eligible_arcs',
                'delta_bic': 0.0,
            },
            'arcs_to_reduce': [],
        }
    
    # 步骤 3: 生成候选拓扑
    candidates = generate_candidate_topologies(K, eligible_arcs)
    
    if verbose:
        print(f"\n【步骤 3】生成候选拓扑:")
        for i, topology in enumerate(candidates, 1):
            print(f"  {i}. {' + '.join(topology)}")
    
    # 步骤 4: 统一评估所有候选拓扑
    eval_results = evaluate_all_topologies(
        candidates,
        zarc_fit,
        original_n_values,
        freq,
        impedance,
        production_fit_adapter,
        rss_tolerance,
        bic_threshold,
    )
    
    if verbose:
        print(f"\n【步骤 4】统一评估结果:")
        for result in eval_results:
            status = "✅ 接受" if result.accepted else "❌ 拒绝"
            print(f"  {status} {' + '.join(result.topology)} - {result.reason}")
    
    # 步骤 5: 选择最终拓扑
    accepted_results = [r for r in eval_results if r.accepted]
    
    if not accepted_results:
        if verbose:
            print(f"\n❌ 没有拓扑通过判决，返回原始 ZARC 模型")
        
        return {
            'accepted': False,
            'target_model': 'ZARC-ZARC',
            'decision': {
                'reason': 'no_topology_accepted',
                'delta_bic': 0.0,
            },
            'arcs_to_reduce': [],
        }
    
    # 选择 BIC 最低的拓扑
    best_result = min(accepted_results, key=lambda r: r.fit_result.bic)
    
    if verbose:
        print(f"\n【步骤 5】选择最终拓扑:")
        print(f"  最终拓扑：{' + '.join(best_result.topology)}")
        print(f"  ΔBIC: {best_result.delta_bic:.2f}")
        print(f"  原因：{best_result.reason}")
    
    # 构建最终模型表达式
    final_model = f"V-K{K}-{'-'.join(best_result.topology)}"
    arcs_to_reduce = [
        i for i, model in enumerate(best_result.topology)
        if model == "RC"
    ]
    
    if verbose:
        print(f"\n{'='*80}")
        print(f"最终结果:")
        print(f"  接受：True")
        print(f"  最终模型：{final_model}")
        print(f"  降维弧：{arcs_to_reduce}")
        print(f"{'='*80}\n")
    
    return {
        'accepted': True,
        'target_model': final_model,
        'decision': {
            'reason': best_result.reason,
            'delta_bic': best_result.delta_bic,
        },
        'arcs_to_reduce': arcs_to_reduce,
        'all_results': eval_results,  # 返回所有评估结果供调试
    }


# ============================================================
# 8. 单元测试
# ============================================================

def test_v2_architecture():
    """测试 V2 架构"""
    
    print("="*80)
    print("逐弧独立判决 V2 - 单元测试")
    print("="*80)
    
    # 测试 1: 候选拓扑生成 (消除顺序依赖)
    print("\n测试 1: 候选拓扑生成")
    
    candidates1 = generate_candidate_topologies(2, [0, 1])
    candidates2 = generate_candidate_topologies(2, [1, 0])  # 不同顺序
    
    assert len(candidates1) == 4, f"Expected 4 candidates, got {len(candidates1)}"
    assert candidates1 == candidates2, "不同顺序应该生成相同的候选拓扑"
    
    print(f"✅ 测试 1 通过：生成 {len(candidates1)} 个候选拓扑")
    for i, topo in enumerate(candidates1, 1):
        print(f"  {i}. {' + '.join(topo)}")
    
    # 测试 2: 逐弧资格检查
    print("\n测试 2: 逐弧资格检查")
    
    n_values = [1.0, 0.93, 0.995]
    target_arcs = [0, 1, 2]
    
    results = check_arc_eligibility(n_values, target_arcs, threshold=0.99)
    
    assert results[0] == True, "Arc 0 (n=1.0) 应该合格"
    assert results[1] == False, "Arc 1 (n=0.93) 应该不合格"
    assert results[2] == True, "Arc 2 (n=0.995) 应该合格"
    
    print(f"✅ 测试 2 通过：资格检查结果 = {results}")
    
    # 测试 3: BIC 判决逻辑
    print("\n测试 3: BIC 判决逻辑")
    
    zarc_fit = FitResult(
        topology=("ZARC", "ZARC"),
        rss=1.0e-3,
        bic=-458.0,
        converged=True,
        success=True,
    )
    
    # 测试 3.1: ΔBIC < -6 (强支持)
    candidate_fit = FitResult(
        topology=("RC", "ZARC"),
        rss=1.005e-3,
        bic=-465.0,  # ΔBIC = -7
        converged=True,
        success=True,
    )
    
    accepted, reason = evaluate_reduction(zarc_fit, candidate_fit, target_arc_n=1.0)
    assert accepted == True, "ΔBIC < -6 应该接受"
    assert reason == "strong_bic_support", f"Expected 'strong_bic_support', got '{reason}'"
    
    print(f"✅ 测试 3.1 通过：ΔBIC < -6 → {reason}")
    
    # 测试 3.2: ΔBIC > 6 (拒绝)
    candidate_fit = FitResult(
        topology=("RC", "ZARC"),
        rss=1.005e-3,
        bic=-450.0,  # ΔBIC = +8
        converged=True,
        success=True,
    )
    
    accepted, reason = evaluate_reduction(zarc_fit, candidate_fit, target_arc_n=1.0)
    assert accepted == False, "ΔBIC > 6 应该拒绝"
    assert reason == "bic_supports_zarc", f"Expected 'bic_supports_zarc', got '{reason}'"
    
    print(f"✅ 测试 3.2 通过：ΔBIC > 6 → {reason}")
    
    # 测试 3.3: -6 ≤ ΔBIC ≤ 6 (简约性判决)
    candidate_fit = FitResult(
        topology=("RC", "ZARC"),
        rss=1.005e-3,
        bic=-455.0,  # ΔBIC = +3
        converged=True,
        success=True,
    )
    
    accepted, reason = evaluate_reduction(zarc_fit, candidate_fit, target_arc_n=1.0)
    assert accepted == True, "-6 ≤ ΔBIC ≤ 6 应该接受 (简约性)"
    assert reason == "parsimony_accepted", f"Expected 'parsimony_accepted', got '{reason}'"
    
    print(f"✅ 测试 3.3 通过：-6 ≤ ΔBIC ≤ 6 → {reason}")
    
    print("\n" + "="*80)
    print("所有单元测试通过！")
    print("="*80)


if __name__ == '__main__':
    test_v2_architecture()
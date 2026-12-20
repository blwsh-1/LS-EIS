# -*- coding: utf-8 -*-
"""
ZARC→RC 逐弧降维机制 - decide() 集成模块

功能：
1. 从已选 ZARC 候选构造逐弧降维候选
2. 生成对应的 RC/ZARC 混合模型
3. 通过参数映射生成合理初值
4. 调用 fit_one() 重新优化
5. 使用真实优化结果重新计算 RSS、BIC
6. 通过统计证据与简约性两层判决
7. 只有通过判决的降维候选才能参与最终采纳

判决规则（第九阶段修复版）：
- BIC 强证据阈值：±6
- RSS 相对损失容差：1%
- **关键修复**：所有降维路径必须通过统一的资格检查（n>0.99）
- **关键修复**：ΔBIC 统计证据不能取消降维资格条件
- 简约性判决仅在 BIC 证据不明确区间启用
- 混合模型必须通过 fit_one() 真正重新拟合
"""
import sys
import numpy as np
from typing import Dict, List, Tuple, Optional, Any

sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
import fit_engine as fe


# ============================================================
# 1. 弧匹配和身份映射
# ============================================================

def match_arcs_by_characteristics(params: Dict[str, Any], K: int) -> List[Dict[str, Any]]:
    """
    通过特征参数匹配弧，保持原始弧顺序。

    **第十阶段任务 B-2.1 修复**：
    不再按时间常数排序，而是保持原始弧顺序。
    这样可以确保 n_values 的顺序与原始弧索引一致，
    避免排序后位置被误当成原始弧索引的问题。

    使用时间常数 τ = (R·Q)^(1/n) 作为稳定特征。

    Args:
        params: 模型参数
        K: 弧数

    Returns:
        弧信息列表，按原始弧索引顺序（1-based）
    """
    arcs = []

    for i in range(1, K + 1):
        r_key = f'R{i}'
        q_key = f'Q{i}'
        n_key = f'n{i}'

        if r_key in params and q_key in params and n_key in params:
            R = params[r_key]
            Q = params[q_key]
            n = params[n_key]

            # 计算时间常数
            if n > 0 and Q > 0 and R > 0:
                tau = (R * Q)**(1.0 / n)
            else:
                tau = np.inf

            arcs.append({
                'original_arc_index': i,  # 原始弧索引（1-based）
                'index': i,  # 保持向后兼容
                'R': R,
                'Q': Q,
                'n': n,
                'tau': tau,
            })

    # **修复**：不按时间常数排序，保持原始弧顺序
    # 这样可以确保 n_values 的顺序与原始弧索引一致
    # arcs.sort(key=lambda x: x['tau'])  # 已注释掉

    return arcs


# ============================================================
# 2. 参数转换
# ============================================================

def convert_params_for_reduction(
    zarc_params: Dict[str, Any],
    arcs_to_reduce: List[int],
    K: int,
) -> Tuple[Dict[str, Any], str, Dict[str, Any]]:
    """
    将 ZARC 参数转换为降维后的初始参数。

    Args:
        zarc_params: 原始 ZARC 参数
        arcs_to_reduce: 需要降维的弧索引列表（1-based）
        K: 总弧数

    Returns:
        (初始参数, 目标模型名, 转换诊断)
    """
    diagnostics = {
        'arcs_to_reduce': arcs_to_reduce,
        'K': K,
    }

    # 确定目标模型名
    arc_types = []
    for i in range(1, K + 1):
        if i in arcs_to_reduce:
            arc_types.append('RC')
        else:
            arc_types.append('ZARC')
    
    # 特殊情况：全降维或全保留
    if len(arcs_to_reduce) == K:
        # 全降维：使用标准 RC 模型名
        target_model = f'V-K{K}-RC'
    elif len(arcs_to_reduce) == 0:
        # 全保留：不应该发生（调用前已检查）
        target_model = f'V-K{K}-ZARC'
    else:
        # 部分降维：使用混合模型名
        target_model = f'V-K{K}-' + '-'.join(arc_types)
    
    diagnostics['target_model'] = target_model

    # 转换参数
    new_params = {}

    # Rs
    if 'Rs' in zarc_params:
        new_params['Rs'] = zarc_params['Rs']

    # 各弧参数
    for i in range(1, K + 1):
        r_key = f'R{i}'
        q_key = f'Q{i}'
        n_key = f'n{i}'
        c_key = f'C{i}'

        # R 保持不变
        if r_key in zarc_params:
            new_params[r_key] = zarc_params[r_key]

        # Q → C 或保持 Q
        if q_key in zarc_params:
            if i in arcs_to_reduce:
                # 降维弧：Q → C
                new_params[c_key] = zarc_params[q_key]
                # n 固定为 1（不作为自由参数）
            else:
                # 保留弧：Q 保持不变
                new_params[q_key] = zarc_params[q_key]
                if n_key in zarc_params:
                    new_params[n_key] = zarc_params[n_key]

    diagnostics['param_conversion'] = {
        'arcs_reduced': arcs_to_reduce,
        'Q_to_C': [f'C{i}' for i in arcs_to_reduce],
    }

    return new_params, target_model, diagnostics


# ============================================================
# 3. 降维资格检查（统一入口）
# ============================================================

def check_reduction_eligibility(
    n_values: List[float],
    target_arc_indices: Optional[List[int]] = None,
    n_threshold: float = 0.99,
    verbose: bool = False,
) -> Dict[str, Any]:
    """
    统一的降维资格检查函数。
    
    **关键修复（第九阶段）**：
    所有降维路径都必须经过此函数检查，
    防止 BIC 强证据路径绕过 n 资格检查。
    
    **第十阶段修复**：
    支持逐弧降维：只检查目标弧的 n 值，而不是所有弧。
    
    Args:
        n_values: ZARC 的 n 值列表（所有弧）
        target_arc_indices: 要降维的目标弧索引列表（0-based）。
                          如果为 None，则检查所有弧（向后兼容）。
        n_threshold: n 值阈值（默认 0.99）
        verbose: 是否输出详细信息

    Returns:
        资格检查结果字典：
        {
            'passed': bool,
            'valid_n_count': int,
            'invalid_n_count': int,
            'min_n': float,
            'max_n': float,
            'all_above_threshold': bool,
            'reason': str,
            'details': [...],
            'target_arc_indices': [...]  # 实际检查的弧索引
        }
    """
    result = {
        'passed': False,
        'valid_n_count': 0,
        'invalid_n_count': 0,
        'min_n': None,
        'max_n': None,
        'all_above_threshold': False,
        'reason': '',
        'details': [],
        'target_arc_indices': None,
    }
    
    # 第十阶段修复：确定要检查的弧索引
    if target_arc_indices is None:
        # 向后兼容：检查所有弧
        indices_to_check = list(range(len(n_values)))
        result['target_arc_indices'] = indices_to_check
    else:
        # 逐弧降维：只检查目标弧
        indices_to_check = target_arc_indices
        result['target_arc_indices'] = target_arc_indices
        
        # 验证索引有效性
        for idx in indices_to_check:
            if idx < 0 or idx >= len(n_values):
                result['reason'] = f'目标弧索引越界：{idx} (总弧数={len(n_values)})'
                return result
    
    # 过滤有效 n 值（只检查目标弧）
    valid_n_values = []
    for idx in indices_to_check:
        n = n_values[idx]
        if n is None:
            result['invalid_n_count'] += 1
            result['details'].append({
                'arc_index': idx,
                'n': n,
                'valid': False,
                'reason': 'n is None'
            })
        elif not np.isfinite(n):
            result['invalid_n_count'] += 1
            result['details'].append({
                'arc_index': idx,
                'n': n,
                'valid': False,
                'reason': 'n is not finite'
            })
        else:
            valid_n_values.append(n)
            result['valid_n_count'] += 1
            result['details'].append({
                'arc_index': idx,
                'n': n,
                'valid': True,
                'reason': 'valid'
            })
    
    # 检查是否有有效 n 值
    if not valid_n_values:
        result['reason'] = '没有有效的 n 值可供检查'
        return result
    
    # 检查是否有无效值（第九阶段修复：包含 None 或 NaN 时应该拒绝）
    if result['invalid_n_count'] > 0:
        result['reason'] = (
            f'降维资格检查失败：存在 {result["invalid_n_count"]} 个无效 n 值 '
            f'(None 或 NaN/Inf)'
        )
        return result
    
    # 统计信息
    result['min_n'] = min(valid_n_values)
    result['max_n'] = max(valid_n_values)
    
    # 检查所有目标弧的 n 是否都超过阈值
    all_above = all(n > n_threshold for n in valid_n_values)
    result['all_above_threshold'] = all_above
    
    if all_above:
        result['passed'] = True
        if target_arc_indices is None:
            result['reason'] = f'降维资格检查通过：所有 n 值 > {n_threshold} (min={result["min_n"]:.6f})'
        else:
            result['reason'] = (
                f'降维资格检查通过：目标弧 {target_arc_indices} 的 n 值 > {n_threshold} '
                f'(min={result["min_n"]:.6f})'
            )
    else:
        below_threshold = [n for n in valid_n_values if n <= n_threshold]
        if target_arc_indices is None:
            result['reason'] = (
                f'降维资格检查失败：{len(below_threshold)} 个 n 值 ≤ {n_threshold} '
                f'(min={result["min_n"]:.6f}, max={result["max_n"]:.6f})'
            )
        else:
            result['reason'] = (
                f'降维资格检查失败：目标弧 {target_arc_indices} 中有 '
                f'{len(below_threshold)} 个 n 值 ≤ {n_threshold} '
                f'(min={result["min_n"]:.6f}, max={result["max_n"]:.6f})'
            )
    
    if verbose:
        print(f'[降维资格检查] {result["reason"]}')
        for detail in result['details']:
            status = '✓' if detail['valid'] and detail.get('above', True) else '✗'
            arc_info = f'弧{detail["arc_index"]}' if 'arc_index' in detail else '弧'
            print(f'  {status} {arc_info} n={detail["n"]}: {detail["reason"]}')
    
    return result


# ============================================================
# 4. 三段式判决（修复后）
# ============================================================

def two_layer_decision(
    zarc_bic: float,
    rc_bic: float,
    zarc_rss: float,
    rc_rss: float,
    zarc_params: Dict[str, Any],
    rc_params: Dict[str, Any],
    n_values: List[float],
    target_arc_indices: Optional[List[int]] = None,
    bic_threshold: float = 6.0,
    rss_tolerance: float = 0.01,
) -> Dict[str, Any]:
    """
    三段式判决（第九阶段修复版 + 第十阶段逐弧降维支持）：
    1. BIC 统计判决（是否有必要简化）
    2. 统一降维资格检查（是否允许降维）- 所有路径必须通过
    3. 最终判决（结合两者）
    
    **关键修复**：
    无论 BIC 结果如何，都必须通过降维资格检查！
    ΔBIC 统计证据不能取消降维资格条件。
    
    **第十阶段修复**：
    支持逐弧降维：只检查目标弧的 n 值。
    
    Args:
        zarc_bic: ZARC 的 BIC
        rc_bic: RC 的 BIC
        zarc_rss: ZARC 的 RSS
        rc_rss: RC 的 RSS
        zarc_params: ZARC 参数
        rc_params: RC 参数
        n_values: ZARC 的 n 值（所有弧）
        target_arc_indices: 要降维的目标弧索引列表（0-based）。
                          如果为 None，则检查所有弧（向后兼容）。
        bic_threshold: BIC 阈值（默认 6）
        rss_tolerance: RSS 容差（默认 1%）

    Returns:
        判决结果字典
    """
    delta_bic = rc_bic - zarc_bic

    result = {
        'delta_bic': delta_bic,
        'bic_layer': None,
        'eligibility_check': None,
        'parsimony_layer': None,
        'final_decision': None,
        'reason': '',
    }

    # === 第一阶段：BIC 统计判决 ===
    if delta_bic < -bic_threshold:
        result['bic_layer'] = 'accept'
        bic_reason = f'统计证据支持 RC (ΔBIC={delta_bic:.2f} < -{bic_threshold})'
    elif delta_bic > bic_threshold:
        result['bic_layer'] = 'reject'
        bic_reason = f'统计证据支持 ZARC (ΔBIC={delta_bic:.2f} > {bic_threshold})'
    else:
        result['bic_layer'] = 'unclear'
        bic_reason = f'BIC 证据不明确 (ΔBIC={delta_bic:.2f})'

    # === 第二阶段：统一降维资格检查（所有路径必须通过）===
    # 这是第九阶段的关键修复：防止 BIC 强证据路径绕过 n 检查
    # 第十阶段修复：支持逐弧降维
    eligibility = check_reduction_eligibility(
        n_values,
        target_arc_indices=target_arc_indices,
        n_threshold=0.99
    )
    result['eligibility_check'] = eligibility
    
    if not eligibility['passed']:
        # 资格检查失败，直接拒绝
        result['final_decision'] = 'reject'
        result['reason'] = f'{bic_reason}；但降维资格检查失败：{eligibility["reason"]}'
        return result

    # === 第三阶段：最终判决 ===
    # 资格检查通过，根据 BIC 和 RSS 做最终决定
    
    if result['bic_layer'] == 'accept':
        # BIC 强烈支持 + 资格检查通过 → 接受
        result['final_decision'] = 'accept'
        result['reason'] = f'{bic_reason}；降维资格检查通过'
        return result
    
    elif result['bic_layer'] == 'reject':
        # BIC 强烈反对 → 拒绝（即使资格检查通过）
        result['final_decision'] = 'reject'
        result['reason'] = bic_reason
        return result
    
    else:  # bic_layer == 'unclear'
        # BIC 不明确 → 检查 RSS 和其他条件
        result['bic_layer'] = 'unclear'

        # 条件 1: RC 拟合成功
        rc_converged = 'unconverged' not in rc_params
        if not rc_converged:
            result['parsimony_layer'] = {'accepted': False, 'reason': 'RC 拟合未收敛'}
            result['final_decision'] = 'reject'
            result['reason'] = f'{bic_reason}；简约性判决未通过：RC 拟合未收敛'
            return result

        # 条件 2: RSS 差异在容差内
        if zarc_rss > 0:
            rss_relative_diff = abs(rc_rss - zarc_rss) / zarc_rss
        else:
            rss_relative_diff = 0.0

        rss_ok = rss_relative_diff <= rss_tolerance
        if not rss_ok:
            result['parsimony_layer'] = {
                'accepted': False,
                'reason': f'RSS 损失 {rss_relative_diff*100:.2f}% 超过容差 {rss_tolerance*100:.0f}%',
            }
            result['final_decision'] = 'reject'
            result['reason'] = f'{bic_reason}；简约性判决未通过：{result["parsimony_layer"]["reason"]}'
            return result

        # 条件 3: BIC 不高于 ZARC
        bic_ok = rc_bic <= zarc_bic
        if not bic_ok:
            result['parsimony_layer'] = {'accepted': False, 'reason': 'RC 的 BIC 高于 ZARC'}
            result['final_decision'] = 'reject'
            result['reason'] = f'{bic_reason}；简约性判决未通过：RC 的 BIC 高于 ZARC'
            return result

        # 所有条件通过
        result['parsimony_layer'] = {
            'accepted': True,
            'reason': f'简约性判决通过：RSS损失{rss_relative_diff*100:.2f}%<{rss_tolerance*100:.0f}%, BIC不劣于ZARC',
        }
        result['final_decision'] = 'accept'
        result['reason'] = f'{bic_reason}；简约性判决通过（降维资格检查已通过）'

        return result


# ============================================================
# 4. 主集成函数
# ============================================================

def _validate_and_complete_rwp(result: Dict[str, Any], z: np.ndarray) -> Tuple[bool, Optional[str], List[str]]:
    """
    验证或补充拟合结果的 Rwp 字段，并检查参数/RSS/BIC 有效性。
    
    Returns:
        (rwp_valid, rwp_error, validity_errors)
    """
    rwp_valid = False
    rwp_error = None
    
    # 情况 1：已有 Rwp 字段，检查其完整性和有效性
    if 'rwp_w' in result:
        try:
            rwp_val = result.get('rwp')
            rwp_w_val = result.get('rwp_w')
            acf_val = result.get('acf')
            if (rwp_val is not None and np.isfinite(rwp_val) and
                rwp_w_val is not None and np.isfinite(rwp_w_val) and
                acf_val is not None and np.isfinite(acf_val)):
                rwp_valid = True
            else:
                rwp_error = 'Rwp 字段存在但包含非有限值（NaN/Inf）'
        except Exception as e:
            rwp_error = f'Rwp 字段验证失败：{type(e).__name__}: {str(e)}'
    
    # 情况 2：没有 Rwp，需要重新计算
    elif 'zmodel' in result:
        try:
            rwp, rwp_w, acf = fe._resid_quality(result['zmodel'], z)
            if np.isfinite(rwp) and np.isfinite(rwp_w) and np.isfinite(acf):
                result['rwp'] = rwp
                result['rwp_w'] = rwp_w
                result['acf'] = acf
                rwp_valid = True
            else:
                rwp_error = f'Rwp 计算返回非有限值：rwp={rwp}, rwp_w={rwp_w}, acf={acf}'
        except Exception as e:
            rwp_error = f'{type(e).__name__}: {str(e)}'
    
    # 情况 3：既没有 Rwp 也没有 zmodel
    else:
        rwp_error = 'result 缺少 zmodel 和 rwp_w，无法验证'
    
    # 有效性检查
    validity_errors = []
    params = result.get('params', {})
    for k, v in params.items():
        if isinstance(v, (int, float, np.floating)):
            if not np.isfinite(v):
                validity_errors.append(f'参数 {k}={v} 非有限值')
    
    rss = result.get('rss_w')
    if rss is None or not np.isfinite(rss) or rss < 0:
        validity_errors.append(f'RSS={rss} 无效')
    
    bic = result.get('bic')
    if bic is None or not np.isfinite(bic):
        validity_errors.append(f'BIC={bic} 无效')
    
    if validity_errors:
        result['validity_errors'] = validity_errors
    
    return rwp_valid, rwp_error, validity_errors


def try_zarc_to_rc_reduction(
    chosen_model: str,
    fits: Dict[str, Any],
    f: np.ndarray,
    z: np.ndarray,
) -> Optional[Dict[str, Any]]:
    """
    尝试 ZARC→RC 降维（P0 修复版）。
    
    三阶段架构：
      Phase 1 — baseline_fit：从已有 fits 中提取原始 ZARC 基线（不重新拟合）
      Phase 2 — candidate evaluation：V2 全候选拓扑评估 + 统一判决
      Phase 3 — final refit：对选定拓扑做最终真实重新拟合，失败则回退 baseline
    
    关键保证：
      - 判决结果、最终输出、fits 写入全部来自同一个 final_fit
      - 非收敛候选不参与排名
      - 最终拟合不收敛时完整回退原始 ZARC
      - 拒绝时不修改 baseline 参数
    
    Args:
        chosen_model: 当前选择的模型名
        fits: 所有拟合结果
        f: 频率数组 (Hz)
        z: 阻抗数组
    
    Returns:
        降维结果字典，如果不适用于降维则返回 None
    """
    from per_arc_decision_v2 import (
        check_arc_eligibility,
        generate_candidate_topologies,
        evaluate_all_topologies,
        production_fit_adapter,
        FitResult,
    )
    
    omega = 2 * np.pi * f

    # ================================================================
    # Phase 0: 前置检查
    # ================================================================
    if chosen_model is None:
        return None
    
    if not (chosen_model.startswith('V-K') and 'ZARC' in chosen_model):
        return None

    md = fe.MODELS.get(chosen_model, {})
    if md.get('diffusion') or md.get('with_L'):
        return None

    baseline_raw = fits.get(chosen_model)
    if not baseline_raw:
        return None

    params = baseline_raw.get('params', {})
    K = fe._k_of(chosen_model)

    if K is None or K < 1:
        return None

    arcs = match_arcs_by_characteristics(params, K)
    if not arcs:
        return None

    # 初筛：哪些弧 n > 0.99
    n_threshold = 0.99
    arcs_to_reduce_preliminary = []
    for arc in arcs:
        if arc['n'] > n_threshold:
            arcs_to_reduce_preliminary.append(arc['index'])

    if not arcs_to_reduce_preliminary:
        return None  # 没有弧可以降维

    n_values = [arc['n'] for arc in arcs]
    target_arc_indices = [idx - 1 for idx in arcs_to_reduce_preliminary]  # 1-based → 0-based

    # 构建 baseline_fit（原始 ZARC 基线，用于对照和回退）
    baseline_fit = FitResult(
        topology=tuple(["ZARC"] * K),
        params=params,
        rss=float(baseline_raw.get('rss_w', float("inf"))),
        bic=float(baseline_raw.get('bic', float("inf"))),
        converged=True,   # 原始 ZARC 已由主流程确认收敛
        success=True,
    )

    # ================================================================
    # Phase 1: 资格检查 + 候选拓扑生成
    # ================================================================
    eligibility_results = check_arc_eligibility(n_values, target_arc_indices, threshold=0.99)
    eligible_arcs = [idx for idx, eligible in eligibility_results.items() if eligible]

    if not eligible_arcs:
        return {
            'accepted': False,
            'original_model': chosen_model,
            'target_model': None,
            'arcs_to_reduce': [],
            'original_params': params,
            'target_params': {},
            'original_bic': baseline_raw.get('bic'),
            'target_bic': None,
            'original_rss': baseline_raw.get('rss_w'),
            'target_rss': None,
            'decision': {
                'final_decision': 'reject',
                'reason': '没有合格弧可以降维',
                'eligibility_check': eligibility_results,
                'decision_version': 'v2_p0fix',
            },
            'decision_version': 'v2_p0fix',
        }

    candidates = generate_candidate_topologies(K, eligible_arcs)
    # 只保留混合拓扑（至少一条 RC、至少一条 ZARC）：
    #   · 全 ZARC 是原始基线，evaluate_all_topologies 会直接把 baseline 标成
    #     accepted；若混在 accepted_results 里，会被 min(BIC) 选中并拿
    #     "V-Kn-ZARC-…-ZARC" 这种不存在的名字去重拟合，真降维反而被回退掉。
    #   · 全 RC 有独立模型名 V-Kn-RC（不是 V-Kn-RC-RC），且主流程前面已有
    #     全 RC 替代分支，这里不重复处理（K=1 时全 RC 名 V-K1-RC 合法，保留）。
    if K > 1:
        candidates = [t for t in candidates
                      if any(m == 'RC' for m in t)
                      and any(m == 'ZARC' for m in t)]

    # ================================================================
    # Phase 2: V2 全候选拓扑评估 + 统一判决
    # ================================================================
    eval_results = evaluate_all_topologies(
        candidates,
        baseline_fit,
        n_values,
        omega,  # rad/s
        z,
        production_fit_adapter,
        rss_tolerance=0.01,
        bic_threshold=6.0,
    )

    accepted_results = [r for r in eval_results
                        if r.accepted and any(m == 'RC' for m in r.topology)]

    if not accepted_results:
        return {
            'accepted': False,
            'original_model': chosen_model,
            'target_model': None,
            'arcs_to_reduce': [],
            'original_params': params,
            'target_params': {},
            'original_bic': baseline_raw.get('bic'),
            'target_bic': None,
            'original_rss': baseline_raw.get('rss_w'),
            'target_rss': None,
            'decision': {
                'final_decision': 'reject',
                'reason': '没有拓扑通过判决',
                'all_results': eval_results,
                'decision_version': 'v2_p0fix',
            },
            'decision_version': 'v2_p0fix',
            'all_eval_results': eval_results,
        }

    # 选择 BIC 最低的拓扑
    best_result = min(accepted_results, key=lambda r: r.fit_result.bic)
    final_topology = best_result.topology
    arcs_to_reduce_final = [i for i, model in enumerate(final_topology) if model == "RC"]
    arc_types = '-'.join(final_topology)
    if all(a == 'RC' for a in final_topology):
        target_model_final = f"V-K{K}-RC"
    elif all(a == 'ZARC' for a in final_topology):
        target_model_final = f"V-K{K}-ZARC"
    else:
        target_model_final = f"V-K{K}-{arc_types}"

    # ================================================================
    # Phase 3: 最终拓扑真实重新拟合
    # ================================================================
    # 构建初始参数（从原始 ZARC 参数转换）
    initial_params, _, conversion_diag = convert_params_for_reduction(
        params,
        [i + 1 for i in arcs_to_reduce_final],  # 转回 1-based
        K,
    )

    # 确保目标模型已注册
    if target_model_final not in fe.MODELS:
        try:
            from register_mixed_models import _register_mixed_vk
            _register_mixed_vk(fe.MODELS, K=K)
        except Exception:
            pass  # 注册失败将在下方 fit_one 中体现

    # 最终真实重新拟合
    final_raw = None
    final_fit_ok = False
    try:
        final_raw = fe.fit_one(
            omega, z, target_model_final,
            n_starts=8, seed=0,
            p0_extra=[initial_params],
        )
        if final_raw is not None:
            # 检查收敛状态
            fc = False
            if 'opt' in final_raw and isinstance(final_raw['opt'], dict):
                fc = bool(final_raw['opt'].get('converged', False))
            if not fc and 'params' in final_raw and isinstance(final_raw['params'], dict):
                fc = not bool(final_raw['params'].get('unconverged', True))
            
            if fc:
                # 验证 Rwp 和有效性
                rwp_valid, rwp_error, validity_errors = _validate_and_complete_rwp(final_raw, z)
                
                if rwp_valid and not validity_errors:
                    # 与 fit_spectrum 落盘口径一致：补 band，否则新采纳行的
                    # 中段残差/侧翼对照为空（_cand_rows 与 adopt_gate 都要用）。
                    try:
                        _zm = final_raw.get('zmodel')
                        if _zm is not None:
                            final_raw['band'] = fe._band_resid(f, _zm, z)
                    except Exception:
                        pass
                    # 检查模型名冲突
                    if target_model_final not in fits:
                        fits[target_model_final] = final_raw
                        final_fit_ok = True
                    else:
                        # 模型名冲突，拒绝覆盖
                        final_fit_ok = False
                # else: rwp/validity 失败，保持 final_fit_ok=False
    except Exception:
        final_raw = None

    if not final_fit_ok:
        # 最终拟合失败/不收敛/验证失败 → 完整回退原始 ZARC
        return {
            'accepted': False,
            'original_model': chosen_model,
            'target_model': None,
            'arcs_to_reduce': [],
            'original_params': params,
            'target_params': {},
            'original_bic': baseline_raw.get('bic'),
            'target_bic': None,
            'original_rss': baseline_raw.get('rss_w'),
            'target_rss': None,
            'decision': {
                'final_decision': 'reject',
                'reason': '最终拓扑重新拟合失败或不收敛，回退原始 ZARC',
                'target_topology': final_topology,
                'decision_version': 'v2_p0fix',
            },
            'decision_version': 'v2_p0fix',
            'all_eval_results': eval_results,
        }

    # ================================================================
    # 成功：所有数据来自同一个 final_raw
    # ================================================================
    decision = {
        'final_decision': 'accept',
        'reason': best_result.reason,
        'delta_bic': best_result.delta_bic,
        'target_topology': final_topology,
        'arcs_to_reduce': arcs_to_reduce_final,
        'target_model': target_model_final,
        'decision_version': 'v2_p0fix',
    }

    return {
        'accepted': True,
        'original_model': chosen_model,
        'target_model': target_model_final,
        'arcs_to_reduce': arcs_to_reduce_final,
        'original_params': params,                          # baseline（未修改）
        'target_params': final_raw.get('params', {}),       # ← final_fit
        'original_bic': baseline_raw.get('bic'),            # ← baseline
        'target_bic': final_raw.get('bic'),                 # ← final_fit
        'original_rss': baseline_raw.get('rss_w'),          # ← baseline
        'target_rss': final_raw.get('rss_w'),               # ← final_fit
        'decision': decision,
        'conversion_diagnostics': conversion_diag,
        'decision_version': 'v2_p0fix',
        'all_eval_results': eval_results,
    }


# ============================================================
# 5. 集成到 decide() 的包装函数
# ============================================================

def integrate_reduction_to_decide(
    chosen: str,
    fits: Dict[str, Any],
    f: np.ndarray,
    z: np.ndarray,
    reason: str,
) -> Tuple[str, str, Optional[Dict[str, Any]]]:
    """
    集成降维机制到 decide() 的包装函数。

    Args:
        chosen: 当前选择的模型
        fits: 拟合结果
        f: 频率
        z: 阻抗
        reason: 原始 reason

    Returns:
        (新的 chosen, 新的 reason, 降维结果)
    """
    # 尝试降维
    reduction_result = try_zarc_to_rc_reduction(chosen, fits, f, z)

    if reduction_result is None:
        # 不适用降维
        return chosen, reason, None

    if not reduction_result['accepted']:
        # 降维被拒绝
        return chosen, reason, reduction_result

    # 降维被接受
    new_chosen = reduction_result['target_model']
    new_reason = (
        f'ZARC→RC 降维（{reduction_result["decision"]["reason"]}）；' + reason
    )

    return new_chosen, new_reason, reduction_result
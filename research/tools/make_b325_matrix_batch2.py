# -*- coding: utf-8 -*-
"""B-3.2.5 第二批（T6–T9）输入矩阵生成器 + 预检自检。

本脚本 **不做任何拟合**：只用生产模型函数 `MODELS[m]['z']` 在真值参数上求值，
生成观测、核对参数映射、登记预登记阈值，并输出 `B325_batch2_preflight.json`。

第二批覆盖：
  T6 双弧近邻 τ（可辨识性/拒识）
  T7 强弱弧组合（弱弧省略不得冒充恢复成功）
  T8 n 接近 1 的 ZARC→RC 降维判决（0.975 / 0.985 / 0.995 三档 + 钩子探针）
  T9 n 不满足降维条件时不得错误降维（0.95 / 0.965 / 双弧仅一弧高 n）

用法：python make_b325_matrix_batch2.py
输出：B325_test_matrix_batch2.json、B325_batch2_preflight.json
"""
import hashlib
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, r'D:\bmdrt_fit\panel'):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import make_b325_matrix_batch1 as gen1     # noqa: E402
import run_b325_batch1 as ex               # noqa: E402

fe = gen1.fe
GRIDS = gen1.GRIDS
MATRIX_PATH = os.path.join(HERE, 'B325_test_matrix_batch2.json')
PREFLIGHT_PATH = os.path.join(HERE, 'B325_batch2_preflight.json')

P_K = ['V-K1-ZARC', 'V-K2-ZARC', 'V-K3-ZARC', 'V-K1-RC', 'V-K2-RC']
P_RC = ['V-K1-RC', 'V-K1-ZARC', 'V-K2-RC', 'V-K2-ZARC']
P_MIX = ['V-K2-RC-ZARC', 'V-K2-ZARC-RC', 'V-K2-ZARC', 'V-K2-RC',
         'V-K1-RC', 'V-K1-ZARC']

# 硬门原文 → 规范类型：证据闭环来自生产源码逐行核对。
FIT_ENGINE_SOURCE = r'D:\bmdrt_fit\panel\fit_engine.py'
GATE_TYPE_EVIDENCE = [
    dict(
        type='tau_sep_hard',
        source_file=FIT_ENGINE_SOURCE,
        source_line=2081,
        production_expression="hard.append(f'多弧 τ 间距 {tau_sep:.2f} dec 重合退化')",
        raw_example='多弧 τ 间距 0.30 dec 重合退化',
        keywords=['τ 间距', '重合退化'],
    ),
    dict(
        type='cpe_hard_gate',
        source_file=FIT_ENGINE_SOURCE,
        source_line=2003,
        production_expression="hard.append('CPE 指数贴界')",
        raw_example='CPE 指数贴界',
        keywords=['CPE 指数贴界'],
    ),
]


def gate_type_from_raw(raw):
    """只按生产 hard 原文映射规范类型；无原文/未知原文一律 other。

    此函数刻意不接收 case_id、expected_gate_type 或 chosen：
    规范类型不得由预期或案例编号反填。
    """
    if not isinstance(raw, str) or not raw.strip():
        return 'other'
    for rule in GATE_TYPE_EVIDENCE:
        if all(k in raw for k in rule['keywords']):
            return rule['type']
    return 'other'


def expected_rejection_evidence_ok(raw, rejected_model, gates):
    """EXPECTED_REJECTION 前置条件：原文必须属于 rejected_model 的 hard 证据。"""
    if not raw or not rejected_model or not isinstance(gates, dict):
        return False
    hard = (gates.get(rejected_model) or {}).get('hard') or []
    return any(isinstance(h, str) and raw in h for h in hard)


def case(case_id, T, title, Rs, arcs, model_truth, grid, snr_db, seed,
         pool, expected, acceptable, purpose, entry='fit_spectrum',
         path_expectation=None, extra=None):
    d = dict(case_id=case_id, T=T, title=title, Rs=Rs, arcs=arcs,
             model_truth=model_truth, grid=grid, snr_db=snr_db, seed=seed,
             pool=list(pool), expected_chosen=list(expected),
             acceptable_chosen=list(acceptable), purpose=purpose,
             entry=entry, path_expectation=path_expectation,
             delta_vs_batch1='第一批未覆盖可辨识性/近邻 τ 与 n 三档降维路径。')
    d.update(extra or {})
    return d


CASES = [
    # ---- T6 双弧近邻 τ：硬门 0.5 dec 两侧 ----
    case('T6-a', 'T6', '双 ZARC，τ 间距 0.30 dec（门下）',
         Rs=10.0,
         arcs=[dict(slot=1, type='ZARC', R=200.0, tau=0.010, n=0.85),
               dict(slot=2, type='ZARC', R=200.0, tau=0.020, n=0.85)],
         model_truth='V-K2-ZARC', grid='wide', snr_db=60, seed=3201,
         pool=P_K, expected=['V-K1-ZARC'],
         acceptable=['V-K1-ZARC', 'V-K2-ZARC'],
         purpose='τ 比 2（0.30 dec < 0.5）触发生产重合退化硬门；'
                 '正确行为应是拒绝对两条近邻弧作分别解释（选 K1），'
                 '若仍选 K2 则 id_ok 必须为 False。',
         path_expectation='identifiability_hard_gate_or_simplification',
         extra=dict(tau_ratio=2.0, tau_sep_dec=0.301)),

    case('T6-b', 'T6', '双 ZARC，τ 间距 0.55 dec（门上）',
         Rs=10.0,
         arcs=[dict(slot=1, type='ZARC', R=200.0, tau=0.010, n=0.85),
               dict(slot=2, type='ZARC', R=200.0, tau=0.0355, n=0.85)],
         model_truth='V-K2-ZARC', grid='wide', snr_db=60, seed=3202,
         pool=P_K, expected=['V-K2-ZARC'], acceptable=['V-K2-ZARC'],
         purpose='刚过 0.5 dec 硬门：两弧应可分别解释。与 T6-a 只差 τ 比，'
                 '用来证明硬门是可辨识性判据而非 K 偏好。',
         path_expectation='identifiability_gate_pass',
         extra=dict(tau_ratio=3.55, tau_sep_dec=0.550)),

    case('T6-c', 'T6', '双 ZARC，近邻 τ 但 R/n 不同',
         Rs=10.0,
         arcs=[dict(slot=1, type='ZARC', R=100.0, tau=0.010, n=0.90),
               dict(slot=2, type='ZARC', R=300.0, tau=0.020, n=0.80)],
         model_truth='V-K2-ZARC', grid='wide', snr_db=60, seed=3203,
         pool=P_K, expected=['V-K1-ZARC', 'V-K2-ZARC'],
         acceptable=['V-K1-ZARC', 'V-K2-ZARC'],
         purpose='过度拒识挑战：τ 间距 0.301 dec 应触发生产硬门；'
                 '但 R=100/300、n=0.90/0.80 不同，需单独判断这是数据本就不可分，'
                 '还是 τ 硬门误杀物理上可区分的弧。不预设必须识别两弧。',
         path_expectation='identifiability_hard_gate_challenge',
         extra=dict(tau_ratio=2.0, tau_sep_dec=0.301,
                    challenge_type='possible_over_rejection',
                    must_record=['tau_gate_hard', 'cpe_gate_pass',
                                 'chosen_before_adopt', 'chosen_after_adopt',
                                 'gates_raw'])),

    # ---- T7 强弱弧组合 ----
    case('T7-a', 'T7', '强弱 ZARC 双弧，弱弧 R=10 vs 200',
         Rs=10.0,
         arcs=[dict(slot=1, type='ZARC', R=10.0, tau=0.001, n=0.85),
               dict(slot=2, type='ZARC', R=200.0, tau=0.1, n=0.85)],
         model_truth='V-K2-ZARC', grid='wide', snr_db=60, seed=3204,
         pool=P_K, expected=['V-K1-ZARC', 'V-K2-ZARC'],
         acceptable=['V-K1-ZARC', 'V-K2-ZARC'],
         purpose='弱弧仅占总极化 5%：若被省略必须记 par_ok=omitted，'
                 '不得把「判决轴选 K1」当成参数恢复成功。',
         path_expectation='weak_arc_omission_or_recovery',
         extra=dict(weak_arc_fraction=10.0 / 210.0,
                    must_record=['weak_arc_detected', 'weak_arc_omitted',
                                 'omission_justified'],
                    omission_justification_inputs=[
                        'truth_contribution', 'param_error',
                        'rss_delta', 'bic_competition'])),

    case('T7-b', 'T7', '混合拓扑弱 ZARC + 强 RC',
         Rs=10.0,
         arcs=[dict(slot=1, type='RC', R=200.0, C=1e-3),
               dict(slot=2, type='ZARC', R=10.0, tau=0.01, n=0.85)],
         model_truth='V-K2-RC-ZARC', grid='wide', snr_db=60, seed=3205,
         pool=P_MIX, expected=['V-K2-RC-ZARC', 'V-K1-RC'],
         acceptable=['V-K2-RC-ZARC', 'V-K2-ZARC-RC', 'V-K1-RC'],
         purpose='强 RC 主导、弱 ZARC 可省略；检验混合池下省略弧仍被'
                 'omitted_truth_arcs 记录，且保留弧按 R/τ/C/n 全数过门。',
         path_expectation='weak_arc_omission_or_recovery',
         extra=dict(weak_arc_fraction=10.0 / 210.0,
                    must_record=['weak_arc_detected', 'weak_arc_omitted',
                                 'omission_justified'],
                    omission_justification_inputs=[
                        'truth_contribution', 'param_error',
                        'rss_delta', 'bic_competition'])),

    case('T7-c', 'T7', '强弱 ZARC 双弧，40 dB',
         Rs=10.0,
         arcs=[dict(slot=1, type='ZARC', R=10.0, tau=0.001, n=0.85),
               dict(slot=2, type='ZARC', R=200.0, tau=0.1, n=0.85)],
         model_truth='V-K2-ZARC', grid='wide', snr_db=40, seed=3206,
         pool=P_K, expected=['V-K1-ZARC', 'V-K2-ZARC'],
         acceptable=['V-K1-ZARC', 'V-K2-ZARC'],
         purpose='同 T7-a 但 40 dB：噪声抬高后弱弧更容易被省略，'
                 '继续检验 omitted 不得掩盖保留弧失败。',
         path_expectation='weak_arc_omission_or_recovery',
         extra=dict(weak_arc_fraction=10.0 / 210.0,
                    must_record=['weak_arc_detected', 'weak_arc_omitted',
                                 'omission_justified'],
                    omission_justification_inputs=[
                        'truth_contribution', 'param_error',
                        'rss_delta', 'bic_competition'])),

    # ---- T8 n 三档：同 seed/同 Rs/R/τ，只改 n ----
    case('T8-a', 'T8', 'n=0.975：内联 BIC 降维可达窗口',
         Rs=10.0,
         arcs=[dict(slot=1, type='ZARC', R=200.0, tau=0.02, n=0.975)],
         model_truth='V-K1-ZARC', grid='mid', snr_db=60, seed=3301,
         pool=P_RC, expected=['V-K1-RC'],
         acceptable=['V-K1-RC', 'V-K1-ZARC'],
         purpose='生产内联降维条件 n>0.97 且 CPE 硬门 n<0.98，'
                 '故 (0.97,0.98) 是唯一可达窗口。若 chosen=RC 且 reason 含'
                 '降维标记，才判 effective_path=inline_bic_reduction。',
         path_expectation='inline_bic_reduction',
         extra=dict(paired_group='n_window', paired_seed=3301)),

    case('T8-b', 'T8', 'n=0.985：CPE 硬门拦截区',
         Rs=10.0,
         arcs=[dict(slot=1, type='ZARC', R=200.0, tau=0.02, n=0.985)],
         model_truth='V-K1-ZARC', grid='mid', snr_db=60, seed=3301,
         pool=P_RC, expected=['V-K1-RC'],
         acceptable=['V-K1-RC', 'V-K1-ZARC'],
         purpose='n>0.98 先被 CPE 硬门剔除，ZARC 不参与选择；'
                 '此时 chosen=RC 是直接 BIC 选择，不是降维，'
                 'effective_path 必须记为 no_reduction_evidence。',
         path_expectation='hard_gate_no_reduction',
         extra=dict(paired_group='n_window', paired_seed=3301)),

    case('T8-c', 'T8', 'n=0.995：钩子预筛条件满足但正常链路不可达',
         Rs=10.0,
         arcs=[dict(slot=1, type='ZARC', R=200.0, tau=0.02, n=0.995)],
         model_truth='V-K1-ZARC', grid='mid', snr_db=60, seed=3301,
         pool=P_RC, expected=['V-K1-RC'],
         acceptable=['V-K1-RC', 'V-K1-ZARC'],
         purpose='钩子预筛 n>0.99 成立，但 decide 的 CPE 硬门 n<0.98 先把'
                 'ZARC 踢出 chosen，故钩子拿不到候选。验证「预筛满足 ≠ 链路可达」。',
         path_expectation='hook_unreachable_via_decide',
         extra=dict(paired_group='n_window', paired_seed=3301)),

    case('T8-d', 'T8', 'n=0.995：钩子层直接探针（不绕过真实拟合结果）',
         Rs=10.0,
         arcs=[dict(slot=1, type='ZARC', R=200.0, tau=0.02, n=0.995)],
         model_truth='V-K1-ZARC', grid='mid', snr_db=60, seed=3301,
         pool=P_RC, expected=[],
         acceptable=[],
         purpose='与 T8-c 同谱；执行时对真实 fit_spectrum 返回的 fits 直接调用'
                 'try_zarc_to_rc_reduction(chosen_model=V-K1-ZARC, ...)，'
                 '记录预筛是否命中、降维是否被接受、baseline 是否保持。'
                 '该探针属钩子层证据，不得据此声称 decide 链路已走通。',
         entry='hook_direct',
         path_expectation='hook_direct_probe',
         extra=dict(
             paired_group='n_window', paired_seed=3301,
             probe_chosen_model='V-K1-ZARC',
             hook_probe_contract=dict(
                 source='real_fit_spectrum_fits',
                 steps=[
                     '1) 先正常调用 fit_spectrum 并保存完整 fits/baseline',
                     '2) 仅从真实 fits 中选择 probe_chosen_model 候选',
                     '3) 若真实 fits 中候选不存在，或只剩 skipped 占位、'
                     '必要字段缺失/非有限，报告 INPUT_INSUFFICIENT；'
                     'CPE 硬门筛除但 fits 条目完整有效时允许探针，不得伪造候选',
                     '4) 直接调用 try_zarc_to_rc_reduction(probe_chosen_model, fits, f, z)',
                     '5) 对比调用前后 chosen/reason/gates/fits/zmodel/params/bic/rss_w',
                 ],
                 require_real_candidate=True,
                 forbid_synthetic_candidate=True,
                 compare_fields=['chosen', 'reason', 'gates', 'fits',
                                 'zmodel', 'params', 'bic', 'rss_w'],
                 output_fields=['pre_screen_hit', 'accepted', 'target_model',
                                'decision_reason', 'baseline_intact',
                                'side_effects'],
                 path_label='hook_direct_probe',
                 chain_reachability_claim=False))),

    # ---- T9 不得错误降维 ----
    case('T9-a', 'T9', 'n=0.95：低于内联窗口',
         Rs=10.0,
         arcs=[dict(slot=1, type='ZARC', R=200.0, tau=0.02, n=0.95)],
         model_truth='V-K1-ZARC', grid='mid', snr_db=60, seed=3304,
         pool=P_RC, expected=['V-K1-ZARC'], acceptable=['V-K1-ZARC'],
         purpose='n=0.95 通过 CPE 硬门但不满足 n>0.97，不得降维。',
         path_expectation='no_reduction_below_inline_window'),

    case('T9-b', 'T9', 'n=0.965：内联窗口下沿外',
         Rs=10.0,
         arcs=[dict(slot=1, type='ZARC', R=200.0, tau=0.02, n=0.965)],
         model_truth='V-K1-ZARC', grid='mid', snr_db=60, seed=3305,
         pool=P_RC, expected=['V-K1-ZARC'], acceptable=['V-K1-ZARC'],
         purpose='贴近 0.97 下沿但仍在外，检验没有被「接近阈值」误降维。',
         path_expectation='no_reduction_below_inline_window'),

    case('T9-c', 'T9', '双 ZARC：仅一弧 n=0.975',
         Rs=10.0,
         arcs=[dict(slot=1, type='ZARC', R=200.0, tau=0.02, n=0.975),
               dict(slot=2, type='ZARC', R=100.0, tau=0.002, n=0.85)],
         model_truth='V-K2-ZARC', grid='wide', snr_db=60, seed=3306,
         pool=P_K, expected=['V-K2-ZARC'], acceptable=['V-K2-ZARC'],
         purpose='内联条件是 all(n>0.97)，一弧达标不应触发整模型降维。',
         path_expectation='no_reduction_not_all_arcs'),
]


def arcs_to_params(Rs, arcs, model_truth):
    """按真实参数名装配真值向量，并输出带 Q/τ/f_peak 的 arcs 记录。"""
    md = fe.MODELS[model_truth]
    pmap = gen1.arc_param_map(model_truth, arcs)
    params = {'Rs': float(Rs)}
    out = []
    for a in arcs:
        slot, typ = a['slot'], a['type']
        nm = pmap[slot]
        if typ == 'RC':
            C = float(a['C'])
            R = float(a['R'])
            tau = R * C
            params[nm['R']] = R
            params[nm['C']] = C
            out.append(dict(slot=slot, type='RC', R=R, C=C,
                            Q=None, n=None, tau=tau,
                            f_peak=gen1.f_peak_of(tau),
                            param_names=dict(nm)))
        else:
            R = float(a['R'])
            tau = float(a['tau'])
            n = float(a['n'])
            Q = gen1.q_from_tau(R, n, tau)
            params[nm['R']] = R
            params[nm['Q']] = Q
            params[nm['n']] = n
            out.append(dict(slot=slot, type='ZARC', R=R, C=None,
                            Q=Q, n=n, tau=tau,
                            f_peak=gen1.f_peak_of(tau),
                            param_names=dict(nm)))
    names = list(md['param_names'])
    missing = [p for p in names if p not in params]
    extra = [p for p in params if p not in names]
    if missing or extra:
        raise AssertionError(
            f'{model_truth}: 参数名不匹配 missing={missing} extra={extra}')
    return params, names, out


def build():
    zmap, snrmap, seedmap, obs_source, cache = {}, {}, {}, {}, {}
    out, problems = [], []
    for c in CASES:
        cid = c['case_id']
        f = GRIDS[c['grid']]
        params, names, arcs_out = arcs_to_params(c['Rs'], c['arcs'],
                                                  c['model_truth'])
        pvec = np.array([params[p] for p in names], float)
        md = fe.MODELS[c['model_truth']]
        z_true = np.asarray(md['z'](2 * np.pi * f, pvec), complex)

        # 独立物理正演对照 + 1% 参数扰动负对照（与第一批同源）
        z_ind = gen1.z_independent(c['Rs'], arcs_out, 2 * np.pi * f)
        den = np.maximum(np.abs(z_true), 1e-300)
        rel = float(np.max(np.abs(z_ind - z_true) / den)) * 100.0
        ctrl = 0.0
        for p in names:
            if p == 'Rs':
                continue
            p2 = pvec.copy()
            p2[names.index(p)] *= 1.01
            ctrl = float(np.max(np.abs(md['z'](2 * np.pi * f, p2)
                                       - z_true) / den)) * 100.0
            break
        if rel > 1e-6:
            problems.append(f'{cid}: 独立正演不一致 {rel:.3e}%')
        if ctrl < 1e-3:
            problems.append(f'{cid}: 参数扰动负对照无区分力 {ctrl:.3e}%')

        topo = 'single' if len(arcs_out) == 1 else (
            'dual_hom' if len({a['type'] for a in arcs_out}) == 1
            else 'dual_mixed')
        floor, expected = gen1.rwp_budget(z_true, c['snr_db'], len(names))
        zmap[cid] = z_true
        snrmap[cid] = c['snr_db']
        seedmap[cid] = c['seed']
        obs_source[cid] = cid
        z_obs, sha, draw = gen1.resolve_obs(
            cid, obs_source, zmap, snrmap, seedmap, cache)

        crit = gen1.criteria_for(c['snr_db'], topo, floor, expected,
                                 len(names), len(f))
        crit['batch2_path_expectation'] = c['path_expectation']
        crit['effective_path_must_be_recorded'] = True
        crit['must_record_raw_reason_and_gates'] = True

        gate_map = {
            'identifiability_hard_gate_or_simplification':
                ('tau_sep_hard', 'V-K2-ZARC'),
            'identifiability_hard_gate_challenge':
                ('tau_sep_hard', 'V-K2-ZARC'),
            'hard_gate_no_reduction':
                ('cpe_hard_gate', 'V-K1-ZARC'),
            'hook_unreachable_via_decide':
                ('cpe_hard_gate', 'V-K1-ZARC'),
        }
        gate, rejected = gate_map.get(c['path_expectation'], (None, None))
        crit['expected_gate_type'] = gate
        crit['expected_rejected_model'] = rejected
        crit['must_record_rejected_model'] = True

        # 第二批唯一最终判决规则：七状态；旧三状态仅留档。
        crit['verdict_policy_legacy_v3'] = dict(
            crit['verdict_policy'],
            note='LEGACY：第一批三状态规则，仅作历史留档；'
                 '第二批最终判决不得使用。')
        crit['verdict_policy'] = dict(
            states={
                'PASS': 'fit_ok ∧ par_ok is True ∧ id_ok ∧ dec_ok ∧ path_ok',
                'ACCEPTED_SIMPLIFICATION':
                    'fit_ok ∧ par_ok == "omitted" ∧ id_ok ∧ dec_ok ∧ path_ok',
                'EXPECTED_REJECTION':
                    '预登记的硬门拒绝被实际触发，且 reason/gates 有证据；'
                    '不要求 fit_ok/par_ok 通过',
                'UNEXPECTED_REJECTION':
                    '发生硬门拒绝，但该拒绝不在本例预登记预期内，'
                    '或拒绝理由与登记路径不一致',
                'UNEXPECTED_REDUCTION':
                    '有明确降维证据，且本例预登记为不得降维；'
                    '证据不足以确认是否发生降维不得记此状态',
                'FIT_FAILURE':
                    'fit_spectrum 调用本身异常，或拟合结果不可用于任何判决；'
                    '与「算法正确拒识」严格区分',
                'INDETERMINATE':
                    '证据不足以判定路径/拒绝/参数（含 T8-d INPUT_INSUFFICIENT、'
                    'effective_path.determinate=False 且无其他证据）',
            },
            path_ok_participation=(
                'path_ok 是第五轴，参与最终状态：除 EXPECTED_REJECTION、'
                'FIT_FAILURE、INDETERMINATE 三类外，其余状态均要求 path_ok=True；'
                'path_ok 只能由 reason/gates/adopt 等执行证据判定，'
                '不得由 chosen 模型名反推。'),
            rejection_evidence_rule=(
                '必须保留 rejected_model、rejected_gate_raw（原始 hard 文本）与'
                'rejected_gate_type（由原文映射的规范类型）；检查 '
                'gates[rejected_model].hard，而不是 gates[chosen].hard；'
                'reason 仅作交叉确认，不得覆盖生产原始诊断，'
                '也不得由最终 chosen 名称反推。'),
            gate_type_evidence_mapping=dict(
                rules=GATE_TYPE_EVIDENCE,
                mapping_function='make_b325_matrix_batch2.gate_type_from_raw(raw)',
                evidence_check_function=(
                    'make_b325_matrix_batch2.expected_rejection_evidence_ok('
                    'raw, rejected_model, gates)'),
                required_fields=[
                    'rejected_model', 'rejected_gate_raw', 'rejected_gate_type'],
                rule=(
                    '先保存 gates[rejected_model].hard 原始文本到 '
                    'rejected_gate_raw，再由原文关键词映射 rejected_gate_type；'
                    '无原文或 unknown 一律 other；缺少原文或 rejected_model '
                    '对应 hard 证据时不得判 EXPECTED_REJECTION；'
                    '不得按 case_id / expected_gate_type / chosen 反填，'
                    '不得覆盖生产 gates 原始诊断。'),
            ),
            expected_vs_unexpected_rejection=(
                '前置条件：expected_rejection_evidence_ok(raw, rejected_model, '
                'gates) 为 True。再将实际 rejected_model 与 rejected_gate_type '
                '同本例预登记的 expected_rejected_model / expected_gate_type '
                '比对；两者匹配且 gates[rejected_model].hard 证据完整 → '
                'EXPECTED_REJECTION；出现硬门但模型或类型不匹配 → '
                'UNEXPECTED_REJECTION。证据不足不得判 EXPECTED_REJECTION。',
            ),
            unexpected_reduction_vs_indeterminate=(
                '有明确降维证据（reason 降维标记 / gates.zarc_rc_reduction / '
                'chosen 变化伴随降维记录）且本例预登记不得降维 → '
                'UNEXPECTED_REDUCTION；证据不足以确认是否发生降维 → '
                'INDETERMINATE。两者不得同时成立。',
            ),
            fit_failure_vs_indeterminate=(
                'FIT_FAILURE 指调用异常/无可用拟合结果；INDETERMINATE 指拟合存在'
                '但路径或字段证据不足（含 hook INPUT_INSUFFICIENT），'
                '不能把证据不足当成功或失败。'),
            state_precedence=[
                'FIT_FAILURE',
                'EXPECTED_REJECTION',
                'UNEXPECTED_REJECTION',
                'UNEXPECTED_REDUCTION',
                'INDETERMINATE',
                'PASS',
                'ACCEPTED_SIMPLIFICATION',
            ],
            precedence_note=(
                '自上而下首个命中即为唯一最终状态；同一案例不得输出多个状态。'
                'EXPECTED_REJECTION 优先于 UNEXPECTED_REDUCTION，'
                '因为预期硬门本身已构成完整路径证据；'
                '降维证据不足时不进入 UNEXPECTED_REDUCTION，落到 INDETERMINATE。'),
            legacy_note='三状态 PASS/ACCEPTED_SIMPLIFICATION/FAIL 已移入 '
                        'verdict_policy_legacy_v3，仅供历史对照。',
        )

        if c['T'] == 'T6-c':
            crit['challenge_type'] = c.get('challenge_type')
        if c['T'] == 'T7':
            crit['weak_arc_fields'] = c['must_record']
            crit['omission_justification_inputs'] = \
                c['omission_justification_inputs']
        if c['T'] == 'T8':
            crit['n_evaluation_authority'] = 'criteria.n_evaluation_rules'
            crit['par_rules_note'] = (
                'criteria.par_rules 的 n_vs_ideal_when 仅为 legacy 不完整描述；'
                '第二批 n 评价唯一权威来源是 criteria.n_evaluation_rules。')
            crit['n_evaluation_rules'] = {
                'authoritative_source': 'criteria.n_evaluation_rules',
                'legacy_source': 'criteria.par_rules (incomplete, do not use for n)',
                'RC_truth_to_ZARC_fit': 'fit_n_vs_ideal_1',
                'ZARC_truth_to_ZARC_fit': 'fit_n_vs_truth_n',
                'ZARC_truth_to_RC_fit': 'truth_n_vs_ideal_1',
                'ZARC_truth_missing_n_to_RC_fit':
                    'fail_closed: n_abs=None 不得视为通过',
                'tol_n_abs': crit['tol_n_abs'],
                'n_ideal_value': crit['par_rules']['n_ideal_value'],
                'note': '沿用第一批冻结评价规则；本矩阵只登记，不改阈值。',
            }
        if c['entry'] == 'hook_direct':
            crit['hook_probe_contract'] = c['hook_probe_contract']
            crit['hook_interface_audit'] = dict(
                signature='(chosen_model: str, fits: Dict[str, Any], '
                          'f: numpy.ndarray, z: numpy.ndarray) '
                          '-> Optional[Dict[str, Any]]',
                source='D:\\bmdrt_fit\\panel\\zarc_rc_reduction_integration.py:537',
                fits_fields_read=[
                    'fits[chosen_model]', 'baseline_raw.params',
                    'baseline_raw.rss_w', 'baseline_raw.bic'],
                fit_spectrum_retains_vk1_zarc=(
                    '是：fit_spectrum 在 :2877 建 fits，:2968 写入每个候选；'
                    'decide 只向 diag[model].hard 追加 CPE 门，不删除 fits；'
                    ':3051 返回完整 fits'),
                hard_gate_retains_candidate=(
                    '是：CPE 硬门 @fit_engine.py:2002 仅写 diag[V-K1-ZARC].hard，'
                    '@2120 从 ok 列表排除，fits 条目仍可直接读取'),
                return_none_conditions=[
                    'chosen_model is None', '非 V-K*/ZARC',
                    'diffusion 或 with_L', 'fits 无该模型',
                    'K 无效', '无法匹配弧', '无 n>0.99 弧'],
                reject_conditions=[
                    '无合格弧 @632', '无拓扑通过判决 @671',
                    '最终重拟合失败/不收敛/RWP 无效 @751'],
                accept_conditions=(
                    'check_arc_eligibility n>0.99 @58-90；'
                    'rss_loss<=0.01 @293；ΔBIC<-6 强支持、'
                    '-6..6 简约接受、>6 拒绝 @297-306；'
                    '最终 fit_one 收敛且 RWP 有效 @718-747'),
                possible_writeback=(
                    '仅当目标模型不在 fits 且最终拟合有效时 '
                    'fits[target_model]=final_raw @741-743；'
                    'decide 包装层还写 diag.zarc_rc_reduction 并改 chosen/reason '
                    '@2234-2248'),
                return_keys=[
                    'accepted', 'original_model', 'target_model',
                    'arcs_to_reduce', 'original_params', 'target_params',
                    'original_bic', 'target_bic', 'original_rss', 'target_rss',
                    'decision', 'conversion_diagnostics', 'decision_version',
                    'all_eval_results'],
                candidate_availability_rule=(
                    'CPE 硬门排除不等于 INPUT_INSUFFICIENT：硬门只写 diag.hard，'
                    'fits[V-K1-ZARC] 仍存在。只要真实 fits 中该条目含完整 '
                    'params/rss_w/bic 且非 skipped 占位，即允许直接探针。'
                    '只有候选不存在、C4/BIC 剪枝后仅剩 skipped 占位、'
                    '或必要字段缺失时才 INPUT_INSUFFICIENT。不得构造人工候选。'),
                input_insufficient_record=(
                    '若真实 fits 中无 probe_chosen_model，或该条目为 skipped '
                    '占位，或 params/rss_w/bic 缺失/非有限，'
                    '记 hook_probe_status=INPUT_INSUFFICIENT、'
                    'verdict=INDETERMINATE、path_ok=False，'
                    '不得伪造候选、不得调用钩子'),
                side_effect_boundary=(
                    '直接调用钩子只审计 fits 是否写回 target_model 及原始 '
                    'baseline 是否保持不变；chosen/reason/gates 属于 decide '
                    '包装层状态，未调用包装层时不得把其变化冒充钩子副作用。'),
                chain_reachability_claim=False,
            )
            crit['entry_note'] = (
                '钩子层探针：使用真实 fit_spectrum 返回的 fits，'
                '直接调用 try_zarc_to_rc_reduction；不得据此声称 decide 链路可达。')

        out.append(dict(
            case_id=cid, T=c['T'], title=c['title'], Rs=float(c['Rs']),
            arcs=arcs_out,
            tau_ratio=(round(max(a['tau'] for a in arcs_out)
                             / min(a['tau'] for a in arcs_out), 4)
                       if len(arcs_out) > 1 else None),
            model_truth=c['model_truth'],
            params_truth={k: float(v) for k, v in params.items()},
            param_order=list(names),
            freq=dict(grid=c['grid'], f_min=float(f.min()),
                      f_max=float(f.max()), n_points=int(len(f))),
            snr_db=c['snr_db'], seed=c['seed'],
            entry=c['entry'], path_expectation=c['path_expectation'],
            obs_fingerprint=dict(
                obs_sha1=sha, noise_draw_sha1=draw,
                obs_source_case=cid,
                obs_build_rule='build from own clean spectrum; no shared group'
                               ' in batch 2',
                n_points=int(len(z_obs)), dtype=str(np.asarray(z_obs).dtype)),
            pool=list(c['pool']), expected_chosen=list(c['expected_chosen']),
            acceptable_chosen=list(c['acceptable_chosen']),
            criteria=crit, purpose=c['purpose'],
            delta_vs_batch1=c['delta_vs_batch1'],
            self_check=dict(
                independent_forward_max_reldiff_percent=rel,
                perturbation_control_percent=ctrl,
                passed=bool(rel <= 1e-6 and ctrl >= 1e-3)),
            **{k: v for k, v in c.items()
               if k in ('paired_group', 'tau_sep_dec', 'probe_chosen_model',
                        'challenge_type', 'must_record', 'weak_arc_fraction',
                        'omission_justification_inputs',
                        'hook_probe_contract')},
        ))

    # 配对组：同 seed 的标准正态抽样，只有 n 变化
    by_group = {}
    for r in out:
        g = r.get('paired_group')
        if g:
            by_group.setdefault(g, []).append(r)
    for g, rows in by_group.items():
        draws = {r['obs_fingerprint']['noise_draw_sha1'] for r in rows}
        if len(draws) != 1:
            problems.append(f'配对组 {g}: 噪声抽样指纹不一致')
        for r in rows:
            r['paired_noise_draw_identical'] = bool(len(draws) == 1)

    for r in out:
        for m in r['pool']:
            if m not in fe.MODELS:
                problems.append(f"{r['case_id']}: 候选 {m} 不在 MODELS")
        for m in r['acceptable_chosen'] + r['expected_chosen']:
            if m not in r['pool']:
                problems.append(f"{r['case_id']}: 期望模型 {m} 不在候选池")

        if r['case_id'] == 'T6-c' and r['path_expectation'] != \
                'identifiability_hard_gate_challenge':
            problems.append('T6-c: 必须登记为 τ 硬门过度拒识挑战案例')
        if r['T'] == 'T7':
            for k in ('weak_arc_detected', 'weak_arc_omitted',
                      'omission_justified'):
                if k not in r['criteria']['weak_arc_fields']:
                    problems.append(f"{r['case_id']}: 缺少弱弧字段 {k}")
        if r['T'] == 'T8':
            rules = r['criteria'].get('n_evaluation_rules') or {}
            for k in ('RC_truth_to_ZARC_fit', 'ZARC_truth_to_ZARC_fit',
                      'ZARC_truth_to_RC_fit',
                      'ZARC_truth_missing_n_to_RC_fit'):
                if k not in rules:
                    problems.append(f"{r['case_id']}: 缺少 n 规则 {k}")
        if r['entry'] == 'hook_direct':
            hc = r['criteria'].get('hook_probe_contract') or {}
            if not (hc.get('require_real_candidate')
                    and hc.get('forbid_synthetic_candidate')
                    and hc.get('chain_reachability_claim') is False):
                problems.append(f"{r['case_id']}: 钩子探针契约不完整")
    return out, problems


def main():
    cases, problems = build()
    doc = dict(
        stage='B-3.2.5', batch=2,
        status='DESIGN_AND_PREFLIGHT_ONLY_NOT_EXECUTED',
        engine='fit_engine.fit_spectrum + decide (execution deferred)',
        n_cases=len(cases),
        note='只含输入与预登记阈值；本轮未调用任何拟合函数。',
        cases=cases)
    with open(MATRIX_PATH, 'w', encoding='utf-8') as fh:
        json.dump(doc, fh, indent=2, ensure_ascii=False)

    preflight = dict(
        stage='B-3.2.5', batch=2,
        mode='PREFLIGHT_ONLY_NO_FIT_CALLED',
        fit_calls=0,
        n_cases=len(cases),
        matrix_sha1=ex._sha1_file(MATRIX_PATH),
        source_audit=ex.source_audit(
            '第二批设计与预检时记录，不是未来真实执行时的状态。'),
        self_check=dict(
            independent_forward_all_pass=all(
                r['self_check']['passed'] for r in cases),
            paired_groups= sorted(
                {r['paired_group'] for r in cases if r.get('paired_group')}),
            n_problems=len(problems), problems=problems),
        path_expectations={r['case_id']: r['path_expectation']
                           for r in cases},
        passed=bool(not problems))
    with open(PREFLIGHT_PATH, 'w', encoding='utf-8') as fh:
        json.dump(preflight, fh, indent=2, ensure_ascii=False)

    print(f'cases={len(cases)}  problems={len(problems)}')
    for p in problems:
        print('  [!]', p)
    for r in cases:
        print(f"{r['case_id']:<5} {r['T']:<3} n="
              f"{[a['n'] for a in r['arcs'] if a['n'] is not None]} "
              f"rwp_max={r['criteria']['rwp_max_percent']:<8} "
              f"path={r['path_expectation']}")
    print('saved:', MATRIX_PATH)
    print('saved:', PREFLIGHT_PATH)
    return 1 if problems else 0


if __name__ == '__main__':
    raise SystemExit(main())

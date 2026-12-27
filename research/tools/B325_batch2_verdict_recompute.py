# -*- coding: utf-8 -*-
"""B-3.2.5 第二批结果复核：只读已落盘证据，重算分类，不调用任何拟合。

定位：审计/复核工具，**不是**官方判决器。
  * 不修改 B325_batch2_results.json / 矩阵 / 生产代码；
  * 不调用 fit_spectrum / fit_one / 降维钩子；
  * 输出 B325_batch2_verdict_recompute.json，逐例给出
    - 官方 verdict（执行器实际写入）
    - 复核 verdict（本脚本口径，见 RULES）
    - 复核依据与缺口说明

复核口径相对七状态的三处收紧（均属"证据归类"，不改阈值、不改拟合）：
  1) 路径规则覆盖全部 path_expectation；缺规则不得默认 path_ok=False。
  2) 只有**本案预登记对象**被硬门拒绝才算本案拒识；池内竞争候选被拒不算。
  3) fit_ok=False（RWP 超预算）与 fit_spectrum 调用失败分开；
     par_ok=False 且其余轴通过时单列为参数恢复失败，不再兜底成 FIT_FAILURE。

提出的新增状态名（需批准后才进矩阵 verdict_policy）：
  FIT_QUALITY_FAILURE / PARAMETER_RECOVERY_FAILURE /
  EXPECTED_PATH_NOT_OBSERVED / HOOK_REJECTED_REDUCTION

用法：python B325_batch2_verdict_recompute.py
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(HERE, 'B325_batch2_results.json')
MATRIX = os.path.join(HERE, 'B325_test_matrix_batch2.json')
OUT = os.path.join(HERE, 'B325_batch2_verdict_recompute.json')

# path_expectation -> 该例允许的"无降维"结论
NO_REDUCTION_OK = {
    'no_reduction_below_inline_window',
    'no_reduction_not_all_arcs',
    'hard_gate_no_reduction',
    'hook_unreachable_via_decide',
    'identifiability_gate_pass',
    'weak_arc_omission_or_recovery',
    'identifiability_hard_gate_or_simplification',
}
REJECTION_EXPECTATIONS = {
    'identifiability_hard_gate_or_simplification',
    'identifiability_hard_gate_challenge',
    'hard_gate_no_reduction',
    'hook_unreachable_via_decide',
}


def load():
    with open(RESULTS, encoding='utf-8') as fh:
        res = json.load(fh)
    with open(MATRIX, encoding='utf-8') as fh:
        mat = json.load(fh)
    return res, {c['case_id']: c for c in mat['cases']}


def matching_rejection(rej, case_crit):
    """只有预登记对象+类型同时命中，才算本案拒识。"""
    exp_model = case_crit.get('expected_rejected_model')
    exp_type = case_crit.get('expected_gate_type')
    if not exp_model or not exp_type:
        return None
    for cand in (rej or {}).get('rejected_candidates') or []:
        if cand['rejected_model'] == exp_model \
                and cand['rejected_gate_type'] == exp_type:
            return cand
    return None


def recompute(case, mcase):
    pe = case['path_expectation']
    crit = mcase['criteria']
    ax = case['axes']
    fit = case['fit']
    pa = case['path_audit']
    audit = case['fit_call_audit']
    red = pa['reduction_evidence']
    hook = pa.get('hook_probe') or {}
    chosen = fit['chosen']
    rules, notes = [], []

    call_broken = (not audit['started']) or (not audit['completed']) \
        or audit['raised'] or audit['evaluation_error'] or 'error' in case
    if call_broken:
        return dict(verdict='CALL_FAILURE', rules=['call_audit'],
                    notes=['fit_spectrum 调用未完成或评估异常'])

    match = matching_rejection(pa['rejection_evidence'], crit)
    # 路径：由证据判定，不反推 chosen
    if pe == 'inline_bic_reduction':
        path_ok = bool(red['present'] and red['path'] == 'inline_bic_reduction')
        rules.append('path:inline_bic_reduction')
    elif pe == 'hook_direct_probe':
        path_ok = bool(hook.get('status') == 'EXECUTED')
        rules.append('path:hook_direct')
    elif pe in NO_REDUCTION_OK:
        path_ok = not red['present']
        rules.append('path:no_reduction_evidence')
    else:
        path_ok = False
        rules.append('path:unknown_expectation')

    # 1) 预登记硬门被实际触发
    if pe in REJECTION_EXPECTATIONS and match:
        return dict(verdict='EXPECTED_REJECTION',
                    rules=rules + ['rejection:expected_object_matched'],
                    notes=[f"{match['rejected_model']}:{match['rejected_gate_type']}",
                           f"fallback_par_ok={ax['par_ok']}"])
    # 2) 预登记了拒识但对象/类型不符
    if pe in REJECTION_EXPECTATIONS and not match:
        return dict(verdict='UNEXPECTED_REJECTION',
                    rules=rules + ['rejection:expected_not_matched'],
                    notes=[f"expected={crit.get('expected_rejected_model')}"
                           f"/{crit.get('expected_gate_type')}",
                           f"actual={(pa['rejection_evidence'] or {}).get('rejected_candidates')}"])
    # 3) 不允许降维却出现降维
    if red['present'] and pe != 'inline_bic_reduction':
        return dict(verdict='UNEXPECTED_REDUCTION', rules=rules + ['reduction'],
                    notes=[red['path']])
    # 4) 预期降维但未发生
    if pe == 'inline_bic_reduction' and not red['present']:
        return dict(verdict='EXPECTED_PATH_NOT_OBSERVED',
                    rules=rules + ['reduction:missing'],
                    notes=['预登记内联降维未发生',
                           'dec_ok 易被 acceptable_chosen 放宽'])
    # 5) 钩子层拒绝降维（T8-d 无 chosen 预期）
    if pe == 'hook_direct_probe':
        st = hook.get('status')
        if st == 'INPUT_INSUFFICIENT':
            return dict(verdict='INDETERMINATE',
                        rules=rules + ['hook:input_insufficient'], notes=[])
        return dict(verdict='HOOK_REJECTED_REDUCTION' if not hook.get('accepted')
                    else 'HOOK_ACCEPTED_REDUCTION',
                    rules=rules + ['hook:executed'],
                    notes=[f"accepted={hook.get('accepted')}",
                           f"baseline_intact={hook.get('baseline_intact')}",
                           f"writeback={hook.get('fits_writeback')}"])
    # 6) 拟合质量不达标（真实调用成功，仅 RWP 超预算）
    if not ax['fit_ok']:
        return dict(verdict='FIT_QUALITY_FAILURE',
                    rules=rules + ['fit_ok:false'],
                    notes=[f"rwp={case['metrics']['rwp_percent']:.4f}%"
                           f"> {case['metrics']['rwp_max_percent']:.4f}%",
                           '调用成功，非调用异常'])
    # 7) 仅参数恢复失败
    if ax['par_ok'] is False:
        return dict(verdict='PARAMETER_RECOVERY_FAILURE',
                    rules=rules + ['par_ok:false'], notes=['其余轴未见硬门'])
    if path_ok and ax['par_ok'] == 'omitted':
        return dict(verdict='ACCEPTED_SIMPLIFICATION', rules=rules, notes=[])
    if path_ok and ax['par_ok'] is True and ax['dec_ok'] is True:
        return dict(verdict='PASS', rules=rules,
                    notes=['dec_ok 基于 acceptable_chosen'])
    return dict(verdict='INDETERMINATE', rules=rules,
                notes=[f"path_ok={path_ok}", f"dec_ok={ax['dec_ok']}"])


def main():
    res, mat = load()
    rows, tally = [], {}
    for case in res['cases']:
        mc = mat[case['case_id']]
        reco = recompute(case, mc)
        tally[reco['verdict']] = tally.get(reco['verdict'], 0) + 1
        rows.append(dict(
            case_id=case['case_id'],
            path_expectation=case['path_expectation'],
            chosen=case['fit']['chosen'],
            official_verdict=case['verdict'],
            recomputed_verdict=reco['verdict'],
            axes=case['axes'],
            rules=reco['rules'],
            notes=reco['notes'],
        ))
    axes_tally = {k: sum(1 for c in res['cases'] if c['axes'][k] is True)
                  for k in ('fit_ok', 'par_ok', 'id_ok', 'dec_ok', 'path_ok')}
    changed = [r for r in rows if r['official_verdict'] != r['recomputed_verdict']]
    out = dict(stage='B-3.2.5', batch=2, kind='POSTHOC_VERDICT_RECOMPUTE',
               no_fit_calls=True,
               note='审计复核口径，不替换 B325_batch2_results.json 的官方 verdict。',
               tally_recomputed=tally,
               tally_official={},
               axes_true_counts=axes_tally,
               n_changed=len(changed), rows=rows)
    for c in res['cases']:
        out['tally_official'][c['verdict']] = \
            out['tally_official'].get(c['verdict'], 0) + 1
    with open(OUT, 'w', encoding='utf-8') as fh:
        json.dump(out, fh, indent=2, ensure_ascii=False)
    print('official :', json.dumps(out['tally_official'], ensure_ascii=False))
    print('recompute:', json.dumps(tally, ensure_ascii=False))
    print('axes True:', axes_tally, '| changed =', len(changed))
    for r in rows:
        flag = 'DIFF' if r['official_verdict'] != r['recomputed_verdict'] else 'same'
        print(f"  {r['case_id']:5s} {flag:4s} {r['official_verdict']:22s}"
              f" -> {r['recomputed_verdict']:28s} {r['notes'][:1]}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

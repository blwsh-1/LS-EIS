# -*- coding: utf-8 -*-
"""B-3.2.5 第二批（T6–T9）执行器：判决路径验证。

默认只做预检（fit_calls=0）；显式 --execute 才调用真实 fit_spectrum。
本执行器实现冻结设计 STAGE_B325_DESIGN_BATCH2.md 的：
  * 五轴：fit_ok / par_ok / id_ok / dec_ok / path_ok；
  * 七状态与优先级；
  * rejected_model / rejected_gate_raw / rejected_gate_type 证据链；
  * T8-d 真实 fits 上的钩子探针（禁止伪造候选，chain_reachability_claim=False）。

不修改生产代码、矩阵、冻结阈值或第一批结果。
"""
import argparse
import copy
import json
import os
import sys
import time
import traceback

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, r'D:\bmdrt_fit\panel'):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import make_b325_matrix_batch1 as gen1        # noqa: E402
import make_b325_matrix_batch2 as m2          # noqa: E402
import run_b325_batch1 as ex                  # noqa: E402
import zarc_rc_reduction_integration as hook  # noqa: E402

fe = m2.fe
resolve_obs = gen1.resolve_obs
GRIDS = m2.GRIDS
MATRIX_PATH = os.path.join(HERE, 'B325_test_matrix_batch2.json')
PREFLIGHT_PATH = os.path.join(HERE, 'B325_batch2_exec_preflight.json')
RESULTS_PATH = os.path.join(HERE, 'B325_batch2_results.json')

EXPECTED_IDS = [
    'T6-a', 'T6-b', 'T6-c',
    'T7-a', 'T7-b', 'T7-c',
    'T8-a', 'T8-b', 'T8-c', 'T8-d',
    'T9-a', 'T9-b', 'T9-c',
]
REJECTION_PATHS = {
    'identifiability_hard_gate_or_simplification',
    'identifiability_hard_gate_challenge',
    'hard_gate_no_reduction',
    'hook_unreachable_via_decide',
}
NO_REDUCTION_PATHS = {
    'no_reduction_below_inline_window',
    'no_reduction_not_all_arcs',
    'hard_gate_no_reduction',
    'hook_unreachable_via_decide',
}


def _dump(path, obj):
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=False, default=str)


def load_matrix():
    with open(MATRIX_PATH, encoding='utf-8') as fh:
        doc = json.load(fh)
    assert doc['stage'] == 'B-3.2.5' and doc['batch'] == 2
    assert doc['n_cases'] == 13
    ids = [c['case_id'] for c in doc['cases']]
    assert ids == EXPECTED_IDS, f'第二批用例集合/顺序被改动：{ids}'
    return doc


def rebuild_truth(c, f):
    md = fe.MODELS[c['model_truth']]
    assert list(md['param_names']) == list(c['param_order'])
    pvec = np.array([c['params_truth'][p] for p in c['param_order']], float)
    return np.asarray(md['z'](2 * np.pi * f, pvec), complex)


def preflight(doc):
    zmap, snrmap, seedmap, obs_source, cache = {}, {}, {}, {}, {}
    rows, problems = [], []
    for c in doc['cases']:
        cid = c['case_id']
        f = GRIDS[c['freq']['grid']]
        assert len(f) == c['freq']['n_points']
        zmap[cid] = rebuild_truth(c, f)
        snrmap[cid] = c['snr_db']
        seedmap[cid] = c['seed']
        obs_source[cid] = cid
        z_obs, sha, draw = resolve_obs(
            cid, obs_source, zmap, snrmap, seedmap, cache)
        rows.append(dict(case_id=cid, obs_sha1=ex.sha1_complex(z_obs),
                         sha_match=bool(sha == c['obs_fingerprint']['obs_sha1']),
                         draw_match=bool(
                             draw == c['obs_fingerprint']['noise_draw_sha1']),
                         entry=c['entry'],
                         path_expectation=c['path_expectation']))
        if not rows[-1]['sha_match'] or not rows[-1]['draw_match']:
            problems.append(f'{cid}: 观测指纹与矩阵不符')
        if c['criteria'].get('must_record_rejected_model') is not True:
            problems.append(f'{cid}: 缺少 rejected_model 记录要求')
        if c['entry'] == 'hook_direct':
            hc = c['criteria'].get('hook_interface_audit') or {}
            if hc.get('chain_reachability_claim') is not False:
                problems.append('T8-d: chain_reachability_claim 必须为 False')

    report = dict(stage='B-3.2.5', batch=2, mode='PREFLIGHT_ONLY_NO_FIT_CALLED',
                  fit_calls=0, n_cases=13, cases=rows, problems=problems,
                  matrix_sha1=ex._sha1_file(MATRIX_PATH),
                  source_audit=ex.source_audit('第二批执行器预检时记录。'),
                  passed=bool(not problems))
    return report, zmap, snrmap, seedmap, obs_source, cache


# ---------------------------------------------------------------------------
# 路径与判决证据
# ---------------------------------------------------------------------------
def rejection_evidence(dec, crit, chosen):
    """从生产 gates 原文提取 rejected_model/raw/type，不按预期反填。"""
    gates = dec.get('gates') or {}
    candidates = []
    for model, g in gates.items():
        for raw in (g.get('hard') or []):
            typ = m2.gate_type_from_raw(raw)
            if typ != 'other':
                candidates.append(dict(rejected_model=model,
                                       rejected_gate_raw=raw,
                                       rejected_gate_type=typ))
    expected_model = crit.get('expected_rejected_model')
    expected_type = crit.get('expected_gate_type')
    selected = None
    if expected_type:
        for cand in candidates:
            if cand['rejected_gate_type'] == expected_type:
                selected = cand
                break
    if selected is None and candidates:
        selected = candidates[0]
    evidence_ok = bool(
        selected and expected_model and expected_type
        and selected['rejected_model'] == expected_model
        and selected['rejected_gate_type'] == expected_type
        and m2.expected_rejection_evidence_ok(
            selected['rejected_gate_raw'], selected['rejected_model'], gates))
    return dict(rejected_model=(selected or {}).get('rejected_model'),
                rejected_gate_raw=(selected or {}).get('rejected_gate_raw'),
                rejected_gate_type=(selected or {}).get('rejected_gate_type'),
                rejected_candidates=candidates,
                expected_rejected_model=expected_model,
                expected_gate_type=expected_type,
                evidence_ok=evidence_ok,
                hard_present=bool(candidates))


def reduction_evidence(dec):
    path = ex.effective_path_of(dec)
    red = (dec.get('gates') or {}).get('zarc_rc_reduction')
    reason = str(dec.get('reason') or '')
    return dict(
        present=bool(red or 'ZARC→RC 降维' in reason),
        hook_record=red,
        path=path['path'],
    )


def path_ok_of(c, dec, rej, red, hook):
    pe = c['path_expectation']
    chosen = dec.get('chosen')
    if pe == 'inline_bic_reduction':
        return bool(red['path'] == 'inline_bic_reduction' and chosen)
    if pe in ('hard_gate_no_reduction', 'hook_unreachable_via_decide'):
        return bool(rej['rejected_gate_type'] == 'cpe_hard_gate'
                    and not red['present'])
    if pe == 'identifiability_hard_gate_challenge':
        return bool(rej['rejected_gate_type'] == 'tau_sep_hard')
    if pe == 'identifiability_hard_gate_or_simplification':
        return bool(rej['rejected_gate_type'] == 'tau_sep_hard'
                    or chosen in c['expected_chosen'])
    if pe in NO_REDUCTION_PATHS:
        return bool(not red['present'])
    if pe == 'hook_direct_probe':
        return bool(hook and hook.get('status') == 'EXECUTED')
    return False


def final_verdict(c, axes, rej, red, fit_call_ok):
    crit = c['criteria']
    pe = c['path_expectation']
    fit_ok, par_ok, id_ok, dec_ok, path_ok = (
        axes['fit_ok'], axes['par_ok'], axes['id_ok'],
        axes['dec_ok'], axes['path_ok'])

    if not fit_call_ok or not fit_ok:
        return 'FIT_FAILURE'
    if pe in REJECTION_PATHS and rej['evidence_ok'] and path_ok:
        return 'EXPECTED_REJECTION'
    if rej['hard_present'] and not rej['evidence_ok']:
        return 'UNEXPECTED_REJECTION'
    if red['present'] and pe not in ('inline_bic_reduction',):
        return 'UNEXPECTED_REDUCTION'
    if path_ok is not True or id_ok is not True:
        return 'INDETERMINATE'
    if par_ok is True and dec_ok is True and id_ok is True and path_ok is True:
        return 'PASS'
    if par_ok == 'omitted' and dec_ok is True and id_ok is True \
            and path_ok is True:
        return 'ACCEPTED_SIMPLIFICATION'
    return 'FIT_FAILURE'       # 七状态内唯一可用的非拒识失败兜底


# ---------------------------------------------------------------------------
# 评价
# ---------------------------------------------------------------------------
def evaluate_axes(c, out, z_true, z_obs, f):
    crit = c['criteria']
    dec, fits = out['dec'], out['fits']
    chosen = dec.get('chosen')
    w = 2 * np.pi * np.asarray(f, float)

    md = fe.MODELS.get(chosen)
    params = dict((fits.get(chosen) or {}).get('params') or {})
    z_fit = None
    if md is not None and params:
        try:
            pvec = np.array([params[p] for p in md['param_names']], float)
            z_fit = np.asarray(md['z'](w, pvec), complex)
        except Exception:
            z_fit = None
    if z_fit is None:
        rwp_pct = np.inf
        rss_fit = np.inf
    else:
        den = np.maximum(np.abs(z_true), 1e-300)
        rwp_pct = 100.0 * float(np.sqrt(
            np.mean(np.abs(z_fit - z_true) ** 2 / den ** 2)))
        wt = getattr(fe, '_weights_for_z', None)
        ww = (np.asarray(wt(z_obs), float) if wt is not None
              else 1.0 / np.maximum(np.abs(z_obs), 1e-30))
        rss_fit = float(np.sum(np.abs(z_fit - z_obs) ** 2 * ww ** 2))
    ww0 = 1.0 / np.maximum(np.abs(z_obs), 1e-30)
    rss_at_truth = float(np.sum(np.abs(z_true - z_obs) ** 2 * ww0 ** 2))
    fit_ok = bool(np.isfinite(rss_fit) and rwp_pct <= crit['rwp_max_percent'])

    # 参数：沿用第一批四向 n 规则与 fail-closed
    truth_arcs = list(c['arcs'])
    fit_arcs = ex.model_arcs_from_params(chosen, params) if chosen else []
    used, param_error, omitted = set(), {}, []
    for ta in truth_arcs:
        best = None
        for j, fa in enumerate(fit_arcs):
            if j in used:
                continue
            eR = ex.relative(fa['R'], ta['R'])
            eT = ex.relative(fa['tau'], ta['tau'])
            score = eR / (crit['tol_R_percent'] / 100.0) + \
                eT / (crit['tol_tau_percent'] / 100.0)
            if best is None or score < best[0]:
                best = (score, j, fa, eR, eT)
        if best is None:
            omitted.append(dict(R=ta['R'], tau=ta['tau'], type=ta['type'],
                                C=ta.get('C'), n=ta.get('n')))
            continue
        _, j, fa, eR, eT = best
        used.add(j)
        eC, c_app, c_reason = ex.c_error_of(ta, fa)
        ideal = float(crit['par_rules']['n_ideal_value'])
        en, n_rule, n_fail = None, 'not_applicable', False
        if ta['type'] == 'RC' and fa['type'] == 'ZARC':
            en, n_rule = abs(fa['n'] - ideal), 'fit_n_vs_ideal'
        elif ta['type'] == 'ZARC' and fa['type'] == 'RC':
            if ta.get('n') is not None:
                en, n_rule = abs(float(ta['n']) - ideal), 'truth_n_vs_ideal'
            else:
                n_rule, n_fail = 'ZARC 真值缺 n→RC: fail_closed', True
        elif ta.get('n') is not None and fa.get('n') is not None:
            en, n_rule = abs(fa['n'] - ta['n']), 'fit_n_vs_truth_n'
        param_error[f"arc{ta['slot']}"] = dict(
            R_rel=eR, tau_rel=eT, C_rel=eC, C_applicable=c_app,
            C_reason=c_reason, n_abs=en, n_rule=n_rule,
            n_fail_closed=n_fail,
            fit_type=fa['type'], truth_type=ta['type'])

        # T7 弱弧字段
        if c['T'] == 'T7':
            weak = min(truth_arcs, key=lambda a: a['R'])
            matched_weak = (float(ta['R']) == float(weak['R'])
                            and float(ta['tau']) == float(weak['tau']))
            param_error[f"arc{ta['slot']}"].update(
                weak_arc=(matched_weak and bool(ta is weak)),
                weak_arc_omitted=False)

    def _arc_passes(v):
        return bool(
            v['R_rel'] <= crit['tol_R_percent'] / 100.0 and
            v['tau_rel'] <= crit['tol_tau_percent'] / 100.0 and
            (not v['C_applicable'] or
             v['C_rel'] <= crit['tol_C_percent'] / 100.0) and
            (v['n_abs'] is None or v['n_abs'] <= crit['tol_n_abs']) and
            not v.get('n_fail_closed', False))

    matched_ok = all(_arc_passes(v) for v in param_error.values())
    if not matched_ok:
        par_ok = False
    elif omitted and param_error:
        par_ok = 'omitted'
    else:
        par_ok = True

    # 可辨识性
    gates = (dec.get('gates') or {}).get(chosen) or {}
    hard = list(gates.get('hard') or [])
    tau_info, tau_extra = ex.tau_sep_check(dec, params, crit)
    hard.extend(tau_extra)
    rel_se = dict((fits.get(chosen) or {}).get('rel_se') or {})
    rel_se_max = max([abs(v) for k, v in rel_se.items()
                      if str(k).startswith('R') and np.isfinite(v)] or [0.0])
    frac_best = float((fits.get(chosen) or {}).get('frac_best', 1.0))
    if rel_se_max > crit['rel_se_max']:
        hard.append(f'执行器：rel_se_max={rel_se_max:.3f} 超限')
    if frac_best < crit['frac_best_min']:
        hard.append(f'执行器：frac_best={frac_best:.3f} 低于门限')
    id_ok = bool(not hard)

    dec_ok = bool(chosen in c['acceptable_chosen']) if c['acceptable_chosen'] \
        else None
    return dict(
        rwp_percent=rwp_pct, rss_fit=rss_fit, rss_at_truth=rss_at_truth,
        rwp_max_percent=crit['rwp_max_percent'],
        param_error=param_error, omitted_truth_arcs=omitted,
        rel_se_max=rel_se_max, frac_best=frac_best,
        hard_gates=hard, tau_sep=tau_info,
        axes=dict(fit_ok=fit_ok, par_ok=par_ok, id_ok=id_ok, dec_ok=dec_ok))


def hook_probe(c, out, f):
    """T8-d：只在真实 fits 上探针；不构造候选。"""
    model = c.get('probe_chosen_model')
    fits = out['fits']
    raw = fits.get(model)
    if (not raw or raw.get('skipped')
            or not raw.get('params')
            or not np.isfinite(float(raw.get('rss_w', np.nan)))
            or not np.isfinite(float(raw.get('bic', np.nan)))):
        return dict(status='INPUT_INSUFFICIENT', accepted=None,
                    reason='真实 fits 中无完整有效候选（或仅 skipped 占位）',
                    fits_keys_before=list(fits.keys()))

    before_keys = list(fits.keys())
    baseline = dict(params=copy.deepcopy(raw.get('params')),
                    rss_w=raw.get('rss_w'), bic=raw.get('bic'))
    try:
        result = hook.try_zarc_to_rc_reduction(model, fits, f, out['z'])
    except Exception as exc:
        return dict(status='EXECUTED', accepted=False,
                    reason=f'钩子异常：{exc!r}',
                    fits_keys_before=before_keys,
                    fits_keys_after=list(fits.keys()))
    after = fits.get(model) or {}
    baseline_intact = bool(
        after.get('params') == baseline['params']
        and after.get('rss_w') == baseline['rss_w']
        and after.get('bic') == baseline['bic'])
    return dict(
        status='EXECUTED',
        accepted=bool((result or {}).get('accepted', False)),
        result=result,
        fits_keys_before=before_keys,
        fits_keys_after=list(fits.keys()),
        fits_writeback=[k for k in fits.keys() if k not in before_keys],
        baseline_intact=baseline_intact,
        chain_reachability_claim=False)


# ---------------------------------------------------------------------------
# 执行
# ---------------------------------------------------------------------------
def run_execute(doc, pf):
    _, zmap, snrmap, seedmap, obs_source, cache = pf
    results = dict(stage='B-3.2.5', batch=2, mode='EXECUTED',
                   matrix_sha1=ex._sha1_file(MATRIX_PATH),
                   source_audit=ex.source_audit('第二批执行开始时记录。'),
                   n_cases=13, cases=[])
    for idx, c in enumerate(doc['cases'], 1):
        cid = c['case_id']
        audit = dict(started=False, completed=False, raised=False,
                     evaluation_error=False)
        pre, sha_before, reason_raw = None, None, None
        print(f'[{idx:02d}/13] {cid} ...', flush=True)
        try:
            f = GRIDS[c['freq']['grid']]
            z_obs, sha, draw = resolve_obs(
                cid, obs_source, zmap, snrmap, seedmap, cache)
            assert sha == c['obs_fingerprint']['obs_sha1']
            assert draw == c['obs_fingerprint']['noise_draw_sha1']
            snap = np.array(z_obs, copy=True)
            sha_before = ex.sha1_complex(snap)
            pre = dict(case_id=cid, sha1_before_fit=sha_before,
                       obs_sha1=sha, noise_draw_sha1=draw)

            t0 = time.time()
            audit['started'] = True
            try:
                out = ex.call_fit_spectrum(
                    f, snap.real, snap.imag, models=list(c['pool']),
                    n_starts=10, auto=True, auto_L=False, zim_sign=1)
                audit['completed'] = True
            except Exception:
                audit['raised'] = True
                raise
            elapsed = time.time() - t0
            reason_raw = (out.get('dec') or {}).get('reason')
            try:
                assert ex.sha1_complex(snap) == sha_before
                m = evaluate_axes(c, out, zmap[cid], snap, f)
                rej = rejection_evidence(out['dec'], c['criteria'],
                                         out['dec'].get('chosen'))
                red = reduction_evidence(out['dec'])
                hook_res = hook_probe(c, out, f) if c['entry'] == 'hook_direct' \
                    else None
                path_ok = path_ok_of(c, out['dec'], rej, red, hook_res)
                m['axes']['path_ok'] = path_ok
                axes = m['axes']
                verdict = final_verdict(
                    c, axes, rej, red, fit_call_ok=True)
                chosen_before = out['dec'].get('winner') or out['dec'].get('chosen')
                record = dict(
                    case_id=cid,
                    input=dict(freq=c['freq'], snr_db=c['snr_db'],
                               seed=c['seed'], pool=list(c['pool']),
                               auto_L=False, n_starts=10),
                    truth=dict(model=c['model_truth'],
                               params=c['params_truth'], arcs=c['arcs']),
                    spectrum=dict(obs_sha1=sha_before, n_points=len(snap)),
                    path_expectation=c['path_expectation'],
                    fit=dict(chosen=out['dec'].get('chosen'),
                             reason_raw=reason_raw,
                             adopt=out['dec'].get('adopt'),
                             gates_raw=out['dec'].get('gates'),
                             ranking=ex.ranking_rows(out)),
                    path_audit=dict(
                        chosen_before_adopt=chosen_before,
                        chosen_after_adopt=out['dec'].get('chosen'),
                        effective_path=ex.effective_path_of(out['dec']),
                        rejection_evidence=rej,
                        reduction_evidence=red,
                        hook_probe=hook_res),
                    metrics=m, axes=axes, verdict=verdict,
                    prefit=pre, timing=dict(elapsed_s=elapsed),
                    fit_call_audit=dict(audit))
                results['cases'].append(record)
            except Exception:
                audit['evaluation_error'] = True
                raise
        except Exception as exc:
            results['cases'].append(dict(
                case_id=cid, error=repr(exc),
                traceback=traceback.format_exc()[-2000:],
                prefit=pre, sha1_before_fit=sha_before,
                reason_raw=reason_raw, fit_call_audit=dict(audit)))
            print(f'  [!] {cid}: {exc}', flush=True)
        _dump(RESULTS_PATH, results)

    counts = ex._call_audit_counts(results['cases'])
    results.update(counts)
    results['n_fit_calls'] = counts['n_fit_calls_started']
    _dump(RESULTS_PATH, results)
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--preflight', action='store_true')
    ap.add_argument('--execute', action='store_true')
    args = ap.parse_args()
    if args.execute and args.preflight:
        raise SystemExit('--execute 与 --preflight 不能同时给')

    doc = load_matrix()
    pf = preflight(doc)
    report = pf[0]
    _dump(PREFLIGHT_PATH, report)
    print('preflight:', 'PASS' if report['passed'] else 'FAIL',
          f"cases={report['n_cases']} fit_calls={report['fit_calls']}")
    for p in report['problems']:
        print('  [!]', p)
    if not args.execute:
        print('未进入拟合路径。需要执行时请显式加 --execute。')
        return 0 if report['passed'] else 1
    if not report['passed']:
        print('预检未通过，拒绝执行拟合。')
        return 1
    res = run_execute(doc, pf)
    print('fit calls: started=%d completed=%d raised=%d evaluation_error=%d'
          % (res['n_fit_calls_started'], res['n_fit_calls_completed'],
             res['n_fit_calls_raised'], res['n_cases_with_evaluation_error']))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

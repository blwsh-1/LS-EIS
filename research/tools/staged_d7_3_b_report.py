# -*- coding: utf-8 -*-
"""汇总 D7.3 阶段 B（staged_d7_3_b.json）并演示 preferred_simpler_model 映射（只读）。

不重新拟合谱：直接读取阶段 B JSON、阶段 A 回放 JSON（取 cons_pref / hard_gates / Q11 诊断），
用 fit_d7_v2.preferred_simpler_decision 计算接入 D7.3 verdict 前后 preferred_simpler_model 的变化。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]


def _round(x, nd=5):
    return round(float(x), nd) if isinstance(x, (int, float)) else None


def main():
    import fit_d7_v2 as d7
    bdoc = json.loads((BANK / 'staged_d7_3_b.json').read_text(encoding='utf-8'))
    res = bdoc['results']

    # 阶段 A 回放索引（取 cons_pref、structure_unverified_L、competition_set hard gates）
    stageA_rows = {}
    for tag in ('real45', 'synth140'):
        sA = json.loads((BANK / f'staged_d7_v2_{tag}_stageA.json').read_text(encoding='utf-8'))['results']
        for k, v in sA.items():
            stageA_rows[k] = v

    out = dict(meta=bdoc.get('meta'), spectra={}, preferred_mapping={})
    for tag, r in res.items():
        rowA = stageA_rows.get(tag) or {}
        dA = rowA.get('d7_v2') or {}
        gates_map = {c['model']: c.get('hard_gates') for c in (dA.get('competition_set') or [])}
        best_excl_gate = next((c.get('hard_gates') for c in (dA.get('competition_set') or [])
                               if c.get('model') in r['c_models']), None)
        cfg_summary = {}
        for cname, cdata in r['configs'].items():
            cfg_summary[cname] = {}
            for m, md in cdata['models'].items():
                gaps = [(a.get('max_train_gap_dec')) for a in md['fold_audits']
                        if a and a.get('max_train_gap_dec') is not None]
                bc = [a.get('basin_count') for a in md['fold_audits'] if a and a.get('basin_count') is not None]
                nst = [a.get('n_starts_total') for a in md['fold_audits'] if a and a.get('n_starts_total') is not None]
                cfg_summary[cname][m] = dict(
                    wrms_pct=md['wrms_pct'], unstable_folds=md['unstable_folds'],
                    failed_folds=md['failed_folds'],
                    max_train_gap_dec_per_fold=gaps, basin_counts=bc, n_starts_total=nst,
                    fold_wrms=[a.get('test_score', {}).get('wrms_pct') if a.get('test_score') else None
                               for a in md['fold_audits']],
                )
        pairs_summary = []
        for v in r['pair_comparisons']:
            b = v.get('bootstrap') or {}
            bsens = {}
            for k, x in (v.get('block_sensitivity') or {}).items():
                bsens[k] = dict(ci=[[_round(t, 6) for t in x['ci']] if x.get('ci') else None][0],
                                mci=[[_round(t, 6) for t in x['median_ci']] if x.get('median_ci') else None][0],
                                boot_dir=x.get('boot_dir'), prob_L_better=_round(x.get('prob_L_better'), 3),
                                heavy_tail=x.get('heavy_tail'),
                                n_boot_fail_total=x.get('n_boot_fail_total'))
            pairs_summary.append(dict(
                group=v['opponent_group'], nonL_model=v['nonL_model'],
                result=v['result'], preferred_category=v.get('preferred_category'),
                cv_dir=v['cv_dir'], cv_valid_folds=v['cv_valid_folds'],
                boot_dir=v.get('boot_dir'),
                cv_folds=[dict(fold_id=f['fold_id'], L_wrms=f['L_wrms'], N_wrms=f['N_wrms'],
                               winner=f['fold_winner'], nd=f['fold_non_discriminative'],
                               uL=f['L_unstable'], uN=f['N_unstable'],
                               max_train_gap_dec=f.get('max_train_gap_dec'))
                          for f in v['cv_folds']],
                boot_b4=dict(
                    ci=b.get('reliable_pooled_ci'), mci=b.get('median_ci'),
                    mean_diff=_round(b.get('pooled_mean_diff'), 6),
                    median_diff=_round(b.get('median_diff'), 6),
                    q01=_round(b.get('q01'), 5), q99=_round(b.get('q99'), 5),
                    heavy_tail=b.get('heavy_tail'), prob_L_better=_round(b.get('prob_L_better'), 3),
                    n_reliable_folds=b.get('n_reliable_folds'),
                    per_fold_ref=[(pf.get('reference_model'), pf.get('reference_train_wrms_pct'),
                                   pf.get('n_boot_ok'), pf.get('n_boot_fail_L'), pf.get('n_boot_fail_N'),
                                   _round(pf.get('ci_lo'), 5), _round(pf.get('ci_hi'), 5))
                                  for pf in (b.get('per_fold') or [])],
                ),
                block_sensitivity=bsens,
                oof_bootstrap={k: dict(ci_lo=_round(x['ci_lo'], 6), ci_hi=_round(x['ci_hi'], 6),
                                       prob_L_better=_round(x['prob_L_better'], 3)) if x else None
                               for k, x in (v.get('oof_bootstrap') or {}).items()},
                emb8_cv=dict(dir=v.get('sens_emb8_cv_dir'), winners=v.get('sens_emb8_cv_winners'),
                             n_bad=v.get('sens_emb8_cv_n_bad_folds'),
                             rows=[(f['fold_id'], f['L_wrms'], f['N_wrms'], f['fold_winner'], f['max_train_gap_dec'])
                                   for f in v.get('sens_emb8_cv_rows', [])]),
                emb0_cv=dict(dir=v.get('sens_emb0_cv_dir'), winners=v.get('sens_emb0_cv_winners'),
                             n_bad=v.get('sens_emb0_cv_n_bad_folds'),
                             rows=[(f['fold_id'], f['L_wrms'], f['N_wrms'], f['fold_winner'], f['max_train_gap_dec'])
                                   for f in v.get('sens_emb0_cv_rows', [])]),
            ))
        c_diag = []
        for c in r['c_group_diagnostic']:
            c_diag.append(dict(model=c['model'], L_main_wrms=c['L_main_wrms'],
                               C_main_wrms=c['C_main_wrms'], cv_dir=c['cv_dir'],
                               n_bad=c['cv_n_bad_folds'],
                               full_spectrum_rwp_pct=(c.get('full_spectrum_rwp_pct')
                                                      or (r.get('full_spectrum_rwp_pct') or {}).get(c['model'])),
                               hard_gates=(c.get('hard_gates') or gates_map.get(c['model']) or best_excl_gate)))
        # preferred_simpler_model 接入映射演示
        best_nonL = dA.get('best_nonL_admissible_model') or (r['b_models'][0] if r['b_models'] else None)
        mapping = {}
        for label, verdict in (('before_stageB_inconclusive', 'inconclusive'),
                               ('stageB_main_verdict', (r['pair_comparisons'][0]['preferred_category']
                                                       if r['pair_comparisons'] else 'inconclusive'))):
            pm, info = d7.preferred_simpler_decision(
                bool(dA.get('structure_unverified_L')), best_nonL, verdict,
                cons_pref=bool(dA.get('conservative_simplicity_preference')))
            mapping[label] = dict(verdict=verdict, preferred_simpler_model=pm, info=info,
                                  chosen_unchanged=rowA.get('chosen'))
        out['spectra'][tag] = dict(
            L_model=r['L_model'], orig_chosen=r['orig_chosen'], orig_state=r['orig_state'],
            a_models=r['a_models'], b_models=r['b_models'], c_models=r['c_models'],
            a_group_note=r['a_group_note'],
            full_spectrum_rwp_pct=r.get('full_spectrum_rwp_pct'),
            full_spectrum_bic=r.get('full_spectrum_bic'),
            top5_nonL_fullspectrum=r.get('top5_nonL_fullspectrum'),
            stageA_cons_pref=dA.get('conservative_simplicity_preference'),
            stageA_ratio_raw=(dA.get('l_advantage') or {}).get('best_L_vs_best_nonL_ratio_raw'),
            stageA_reported_state=dA.get('reported_state'),
            configs=cfg_summary, pairs=pairs_summary, c_group=c_diag,
        )
        out['preferred_mapping'][tag] = mapping

    dst = BANK / 'staged_d7_3_b_summary.json'
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(out['preferred_mapping'], ensure_ascii=False, indent=1))
    print('wrote', dst)


if __name__ == '__main__':
    main()

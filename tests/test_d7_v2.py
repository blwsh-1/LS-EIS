# -*- coding: utf-8 -*-
"""Stage D7 v2 Shadow：L 识别 / 优势比较有效性 / 两轴规则 / 双层状态测试。

覆盖：
1. model_has_inductor 不依赖 with_L（9 个 P-L + T06/T13 的 with_L=None）
2. Bode 摘要与相位残差字段
3. rel_se 分组（L / R / Q,n）
4. 优势比较：完整搜索才 valid；early_stop / unrun 时 invalid 且不回退
5. 两轴规则：弱优势回退非 L；强优势保留但封顶 B；有感抗证据正常保留
6. 双层状态：fit_state 不被覆盖，evidence_ceiling/reported_state 独立
7. selection_by_exclusion 标记
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import numpy as np

import fit_d7_v2 as d7


def _fit(model, rwp, bic, **kw):
    d = dict(model=model, rwp_w=rwp, rwp=rwp, bic=bic, params={}, p=[0.0],
             frac_best=1.0, rel_se={},
             opt=dict(n_starts=8, n_starts_planned=8, converged=True),
             band={'mid': rwp})
    d.update(kw)
    return d


def test_inductor_metadata_unified():
    # P 族 with_L=None，但 param_names 含 L1
    assert d7.model_has_inductor('P-arcRL-mix')
    assert d7.model_has_inductor('P-arcLpar')
    assert d7.model_has_inductor('P-3branch')
    assert d7.model_has_inductor('P-2arc-LR')
    assert d7.model_has_inductor('V-K1-ZARC-L')
    assert d7.model_has_inductor('T06_RQ_L')
    assert not d7.model_has_inductor('N-nested2-R')
    assert not d7.model_has_inductor('V-K1-ZARC')
    assert d7.inductor_param_names('P-arcRL-mix') == ['L1']
    assert d7.inductor_location('V-K1-ZARC-L') == 'series'
    assert d7.inductor_location('P-arcRL-mix') == 'branch'
    info = d7.model_info('P-arcRL-mix')
    assert info['inductor_count'] == 1
    assert info['inductor_location'] == 'branch'


def test_bode_and_phase_resid():
    f = np.logspace(-1, 4, 41)
    z = 1 / (1j * 2 * np.pi * f * 1e-4)
    z = z - 1j * 10
    b = d7.bode_summary(f, z)
    assert b['n'] == 41
    assert b['n_pos_im'] == 0
    assert b['max_phase_deg'] <= 0
    pr = d7.phase_resid(f, z, z * 1.01)
    assert pr['all'] is not None
    assert set(pr) == {'all', 'low', 'mid', 'high', 'gt_1k'}


def test_rel_se_groups():
    ft = dict(rel_se={'Rs': 0.01, 'R1': 0.2, 'Q1': 0.65, 'n1': 0.3,
                      'L1': 0.4})
    g = d7.rel_se_groups(ft)
    assert g['rel_se_R_max'] == 0.2
    assert g['rel_se_Qn_max'] == 0.65
    assert g['rel_se_L_max'] == 0.4
    assert g['rel_se_all_max'] == 0.65


def _dec_and_fits(chosen='P-arcRL-mix', state='A', nonL='N-nested2-R',
                  rL=1.0, rN=1.61, extra=None, winner=None):
    fits = {
        chosen: _fit(chosen, rL, -100.0),
        nonL: _fit(nonL, rN, -90.0),
    }
    if extra:
        fits.update(extra)
    dec = dict(chosen=chosen, state=state, winner=winner or chosen,
               admissible=[chosen, nonL],
               equivalent=[], gates={chosen: dict(hard=[], warn=[]),
                                     nonL: dict(hard=[], warn=[])},
               ranking=[], adopt=None)
    return dec, fits


def test_keep_original_chosen_no_rollback():
    dec, fits = _dec_and_fits(rL=1.0, rN=1.4)
    dec_orig = dict(dec)
    f = np.logspace(-1, 4, 41)
    z = np.ones(41, complex)
    route = dict(pool_models=list(fits), unrun_models=[], skipped_models=[],
                 search_complete=True, early_stop=False)
    rep = d7.build_report(dec, fits, f, z, ft=dict(hf_phase=-4.0), route=route)
    # chosen 恒为原始，不替换
    assert rep['chosen_model'] == 'P-arcRL-mix' == rep['chosen']
    assert rep['fit_state'] == 'A' and dec['chosen'] == 'P-arcRL-mix'
    assert rep['l_rollback'] is False and rep['l_rollback_unverified'] is False
    assert 'v2_chosen' not in rep
    assert rep['structure_unverified_L'] is True
    assert rep['reported_state'] == 'B'     # 结构未验证 A→B
    assert rep['conservative_simplicity_preference'] is True
    assert rep['l_advantage']['best_L_vs_best_nonL_ratio'] == 1.4
    assert rep['l_advantage']['l_advantage_valid'] is True
    # D7.3 verdict 决定 preferred_simpler_model
    assert rep['preferred_simpler_model'] is None   # inconclusive 默认不推荐
    rep_lc = d7.build_report(dec, fits, f, z, ft=dict(hf_phase=-4.0),
                             route=route, d73_verdict='L_consistent')
    assert rep_lc['preferred_simpler_model'] is None
    assert rep_lc['reported_state'] == 'B'          # L_consistent 也不升 A
    # L_cv_only 只说明 CV 倾向 L 但扰动证据不足：不推荐非 L 替代，仅记录在 available_simpler_alternative
    r_lcvo = d7.build_report(dec, fits, f, z, ft=dict(hf_phase=-4.0),
                             route=route, d73_verdict='L_cv_only')
    assert r_lcvo['preferred_simpler_model'] is None
    assert r_lcvo['available_simpler_alternative'] == 'N-nested2-R'
    assert r_lcvo['preferred_simpler_info']['policy_fallback'] is False
    # 只有 nonL_consistent 才填最佳非 L 候选
    r2 = d7.build_report(dec, fits, f, z, ft=dict(hf_phase=-4.0),
                         route=route, d73_verdict='nonL_consistent')
    assert r2['preferred_simpler_model'] == 'N-nested2-R'
    assert r2['available_simpler_alternative'] == 'N-nested2-R'
    for v in ('inconclusive', 'optimization_unstable', 'fold_non_discriminative'):
        r3 = d7.build_report(dec, fits, f, z, ft=dict(hf_phase=-4.0),
                             route=route, d73_verdict=v)
        assert r3['preferred_simpler_model'] is None
        assert r3['available_simpler_alternative'] == 'N-nested2-R'
        assert r3['preferred_simpler_info']['policy_fallback'] == (v == 'inconclusive')
    # 非 L 模型被 selection_by_exclusion 压到 B 时也必须写进 state_reasons
    dec_sbe = dict(dec)
    dec_sbe.update(chosen='N-nested2-R', state='A', admissible=['N-nested2-R'])
    fits_sbe = dict(fits)
    fits_sbe['N-nested2-R'] = dict(fits['N-nested2-R'])
    # 构造一个被排除候选使 sbe 为真由 sbe 自身规则决定；此处直接验证封顶 reason 一致性：
    rep_c = d7.build_report(dict(dec, state='C'), fits, f, z, ft=dict(hf_phase=-4.0),
                            route=route)
    assert rep_c['reported_state'] == 'C'
    assert 'q11_ceiling_B' not in rep_c['state_reasons']
    assert dec == dec_orig                 # 输入 dec 未被修改


def test_early_stop_invalid_no_rollback():
    dec, fits = _dec_and_fits(rL=1.0, rN=1.2)
    f = np.logspace(-1, 4, 41)
    z = np.ones(41, complex)
    route = dict(pool_models=list(fits), unrun_models=['P-4branch'],
                 skipped_models=[], search_complete=False, early_stop=True)
    rep = d7.build_report(dec, fits, f, z, ft=dict(hf_phase=-4.0),
                          route=route)
    assert rep['l_advantage']['l_advantage_valid'] is False
    assert 'early_stop' in rep['l_advantage']['invalid_reasons']
    assert rep['chosen_model'] == 'P-arcRL-mix'
    assert rep['reported_state'] == 'B'


def test_strong_advantage_keeps_L_downgraded():
    dec, fits = _dec_and_fits(rL=0.383, rN=0.899)   # 2.35x
    f = np.logspace(-1, 4, 41)
    z = np.ones(41, complex)
    route = dict(pool_models=list(fits), unrun_models=[], skipped_models=[],
                 search_complete=True, early_stop=False)
    rep = d7.build_report(dec, fits, f, z, ft=dict(hf_phase=-0.5),
                          route=route)
    assert rep['chosen_model'] == 'P-arcRL-mix'
    assert rep['structure_unverified_L'] is True
    assert rep['l_rollback'] is False
    assert rep['reported_state'] == 'B'
    # 2.35x 强优势且无感抗证据：ratio 不触发 cons_pref，但结构仍未验证
    assert rep['conservative_simplicity_preference'] is False


def test_inductive_evidence_keeps_normal():
    dec, fits = _dec_and_fits(chosen='V-K1-ZARC-L', nonL='V-K1-ZARC',
                              rL=1.0, rN=1.1)
    f = np.logspace(-1, 4, 41)
    z = np.ones(41, complex)
    route = dict(pool_models=list(fits), unrun_models=[], skipped_models=[],
                 search_complete=True, early_stop=False)
    # hf_phase 30° → phase_rule True → inductive_evidence True
    rep = d7.build_report(dec, fits, f, z, ft=dict(hf_phase=30.0),
                          route=route)
    assert rep['inductive_evidence'] is True
    assert rep['chosen_model'] == 'V-K1-ZARC-L'
    assert rep['action'] == 'keep_original'
    assert rep['structure_unverified_L'] is False
    assert rep['reported_state'] == 'A'


def test_selection_by_exclusion_flag():
    # 非 L 的 P chosen：winner V-K3-ZARC 被硬门剔除，P 成为唯一过门者
    fits = {
        'V-K3-ZARC': _fit('V-K3-ZARC', 0.5, -200.0),
        'P-par2-W': _fit('P-par2-W', 1.2, -140.0),
    }
    dec = dict(chosen='P-par2-W', state='A', winner='V-K3-ZARC',
               admissible=['P-par2-W'],
               equivalent=[], gates={'V-K3-ZARC': dict(hard=['Q 贴界'], warn=[]),
                                     'P-par2-W': dict(hard=[], warn=[])},
               ranking=[], adopt=None)
    f = np.logspace(-1, 4, 41)
    z = np.ones(41, complex)
    route = dict(pool_models=list(fits), unrun_models=[], skipped_models=[],
                 search_complete=True, early_stop=False)
    rep = d7.build_report(dec, fits, f, z, ft=dict(hf_phase=-4.0),
                          route=route)
    assert rep['selection_by_exclusion']['winner_excluded'] is True
    assert rep['selection_by_exclusion']['selection_by_exclusion'] is True
    assert rep['selection_by_exclusion']['best_fit_model'] == 'V-K3-ZARC'
    assert rep['selection_by_exclusion']['best_admissible_model'] == 'P-par2-W'
    assert rep['selection_by_exclusion']['admissible_model_count'] == 1
    assert 'selection_by_exclusion' in rep['evidence_flags']
    assert rep['fit_state'] == 'A'
    assert rep['reported_state'] == 'B'


def test_flag_default_off():
    import os
    old = os.environ.pop('BMDRT_D7_V2', None)
    try:
        assert d7.d7_v2_enabled() is False
        os.environ['BMDRT_D7_V2'] = '1'
        assert d7.d7_v2_enabled() is True
    finally:
        if old is None:
            os.environ.pop('BMDRT_D7_V2', None)
        else:
            os.environ['BMDRT_D7_V2'] = old

def test_selection_by_exclusion_not_for_v_chosen():
    # winner 被硬门剔，但 chosen 是 V 族且可采纳不唯一 → 不算 selection_by_exclusion
    fits = {
        'V-K3-ZARC': _fit('V-K3-ZARC', 0.5, -200.0),
        'V-K1-ZARC-W': _fit('V-K1-ZARC-W', 1.2, -140.0),
        'N-nested1-W': _fit('N-nested1-W', 1.6, -130.0),
    }
    dec = dict(chosen='V-K1-ZARC-W', state='A', winner='V-K3-ZARC',
               admissible=['V-K1-ZARC-W', 'N-nested1-W'], equivalent=[],
               gates={'V-K3-ZARC': dict(hard=['Q 贴界'], warn=[]),
                      'V-K1-ZARC-W': dict(hard=[], warn=[]),
                      'N-nested1-W': dict(hard=[], warn=[])},
               ranking=[], adopt=None)
    f = np.logspace(-1, 4, 41)
    z = np.ones(41, complex)
    route = dict(pool_models=list(fits), unrun_models=[], skipped_models=[],
                 search_complete=True, early_stop=False)
    rep = d7.build_report(dec, fits, f, z, ft=dict(hf_phase=-4.0),
                          route=route)
    assert rep['selection_by_exclusion']['winner_excluded'] is True
    assert rep['selection_by_exclusion']['selection_by_exclusion'] is False
    assert 'selection_by_exclusion' not in rep['evidence_flags']
    assert rep['reported_state'] == 'A'


def test_ratio_raw_boundary():
    # 1.79996 显示成 1.8，但原始值 <1.8 → 必须回退；1.80004 不回退
    f = np.logspace(-1, 4, 41)
    z = np.ones(41, complex)
    route = lambda fits: dict(pool_models=list(fits), unrun_models=[],
                              skipped_models=[], search_complete=True,
                              early_stop=False)
    dec, fits = _dec_and_fits(rL=1.0, rN=1.79996)
    rep = d7.build_report(dec, fits, f, z, ft=dict(hf_phase=-4.0),
                          route=route(fits))
    assert rep['l_advantage']['best_L_vs_best_nonL_ratio'] == 1.8
    assert rep['l_advantage']['best_L_vs_best_nonL_ratio_raw'] < 1.8
    assert rep['conservative_simplicity_preference'] is True
    dec2, fits2 = _dec_and_fits(rL=1.0, rN=1.80004)
    rep2 = d7.build_report(dec2, fits2, f, z, ft=dict(hf_phase=-4.0),
                           route=route(fits2))
    assert rep2['l_advantage']['best_L_vs_best_nonL_ratio'] == 1.8
    assert rep2['l_advantage']['best_L_vs_best_nonL_ratio_raw'] > 1.8
    assert rep2['conservative_simplicity_preference'] is False


def test_search_complete_unknown_and_pool_unknown_invalid():
    f = np.logspace(-1, 4, 41)
    z = np.ones(41, complex)
    dec, fits = _dec_and_fits(rL=1.0, rN=1.2)
    route = dict(pool_models=list(fits), unrun_models=[], skipped_models=[],
                 early_stop=False)          # 没有 search_complete
    rep = d7.build_report(dec, fits, f, z, ft=dict(hf_phase=-4.0), route=route)
    assert rep['l_advantage']['l_advantage_valid'] is False
    assert 'search_complete_unknown' in rep['l_advantage']['invalid_reasons']
    assert rep['conservative_simplicity_preference'] is False
    route2 = dict(unrun_models=[], skipped_models=[], search_complete=True,
                  early_stop=False)          # 没有 pool_models
    rep2 = d7.build_report(dec, fits, f, z, ft=dict(hf_phase=-4.0),
                           route=route2)
    assert rep2['l_advantage']['l_advantage_valid'] is False
    assert 'pool_unknown' in rep2['l_advantage']['invalid_reasons']


def test_invalid_fit_entries_make_advantage_invalid():
    f = np.logspace(-1, 4, 41)
    z = np.ones(41, complex)
    for bad in (dict(error='boom'), dict(skipped=True), dict(p=None),
                dict(opt=dict(n_starts=8, n_starts_planned=8,
                              converged=False)),
                dict(rwp_w=float('inf'))):
        dec, fits = _dec_and_fits(rL=1.0, rN=1.2)
        fits['N-nested2-R'] = _fit('N-nested2-R', 1.2, -90.0, **bad)
        route = dict(pool_models=list(fits), unrun_models=[],
                     skipped_models=[], search_complete=True,
                     early_stop=False)
        rep = d7.build_report(dec, fits, f, z, ft=dict(hf_phase=-4.0),
                              route=route)
        assert rep['l_advantage']['l_advantage_valid'] is False, bad
        assert 'nonL_incomplete' in rep['l_advantage']['invalid_reasons']


def test_inductor_model_coverage():
    import re
    import fit_models as fm
    R = re.compile(r'^L\d*$')
    got = {m for m, md in fm.MODELS.items()
           if any(R.match(str(x)) for x in (md.get('param_names') or []))}
    exp_p = {'P-2arc-LR', 'P-3arcRL', 'P-3branch', 'P-4branch', 'P-ads',
             'P-arcLpar', 'P-arcRL', 'P-arcRL-mix', 'P-arcRL1'}
    exp_t = {'T06_RQ_L', 'T13_L_RQ'}
    exp_v = {f'V-K{k}-ZARC{s}-L' for k in range(1, 5)
             for s in ('', '-W', '-Wo', '-Ws')}
    assert got == exp_p | exp_t | exp_v
    assert all(d7.model_has_inductor(m) for m in got)
    none_models = {m for m in got if fm.MODELS[m].get('with_L') is None}
    assert exp_p | exp_t <= none_models


def test_l_sensitivity_detail():
    import fit_models as fm
    m = 'P-arcRL'
    md = fm.MODELS[m]
    f = np.logspace(-1, 4, 41)
    z = 1 / (1j * 2 * np.pi * f * 1e-4) + 10
    p = np.asarray(md['init'](2 * np.pi * f, z), float)
    d = d7.l_sensitivity_detail(m, dict(p=p), f)
    assert set(d) == {'all', 'high', 'weighted', 'fisher_high_frac'}
    assert d['all'] is not None and d['high'] is not None
    assert 0 <= d['fisher_high_frac'] <= 1


def test_adoption_diagnostics_excluded_competitor():
    # OER-0.9 式：chosen N-nested2-R 1.98，被 Rs 贴下界剔除的 P-3arcRL 1.008
    fits = {
        'N-nested2-R': _fit('N-nested2-R', 1.98, -1007.8),
        'P-3arcRL': _fit('P-3arcRL', 1.008, -1080.0),
        'V-K1-ZARC-W': _fit('V-K1-ZARC-W', 3.415, -884.5),
    }
    dec = dict(chosen='N-nested2-R', state='C', winner='P-3arcRL',
               admissible=['N-nested2-R', 'V-K1-ZARC-W'],
               equivalent=[],
               gates={'N-nested2-R': dict(hard=[], warn=[]),
                      'P-3arcRL': dict(hard=['Rs 贴下界'], warn=[]),
                      'V-K1-ZARC-W': dict(hard=[], warn=[])},
               ranking=[], adopt=None)
    f = np.logspace(-1, 4, 41)
    z = np.ones(41, complex)
    route = dict(pool_models=list(fits), unrun_models=[], skipped_models=[],
                 search_complete=True, early_stop=False)
    rep = d7.build_report(dec, fits, f, z, ft=dict(hf_phase=-4.0),
                          route=route)
    ad = rep['adoption_diagnostics']
    assert ad['best_admissible'] == 'N-nested2-R'
    assert ad['best_overall'] == 'P-3arcRL'
    assert ad['best_overall_excluded'] == 'P-3arcRL'
    assert 'Rs 贴下界' in ad['excluded_reason']
    assert ad['gap_to_best_excluded']['ratio'] > 1.5
    assert ad['c_subreason'] == 'C_excluded_competitor_better'
    assert ad['adopt_gate_result']['ok'] is False
    # 被剔除候选清单（selection_by_exclusion 里）应含原因
    exc = rep['selection_by_exclusion']['excluded_candidates']
    assert any(x['model'] == 'P-3arcRL' and x['hard'] == ['Rs 贴下界']
               for x in exc)


def test_c_subreason_fit_insufficient():
    fits = {
        'P-arcRL': _fit('P-arcRL', 1.2, -100.0),
        'N-nested2-R': _fit('N-nested2-R', 1.5, -95.0),
    }
    dec = dict(chosen='P-arcRL', state='C', winner='P-arcRL',
               admissible=['N-nested2-R'], equivalent=[],
               gates={'P-arcRL': dict(hard=['未收敛'], warn=[]),
                      'N-nested2-R': dict(hard=[], warn=[])},
               ranking=[], adopt=None)
    f = np.logspace(-1, 4, 41)
    z = np.ones(41, complex)
    route = dict(pool_models=list(fits), unrun_models=[], skipped_models=[],
                 search_complete=True, early_stop=False)
    rep = d7.build_report(dec, fits, f, z, ft=dict(hf_phase=-4.0),
                          route=route)
    assert rep['adoption_diagnostics']['c_subreason'] == 'C_fit_insufficient'


def test_adoption_among_admissible_and_reason_class():
    # 全池最优被 Rs 贴下界剔除：去掉它后，可采纳集合内部 adopt_gate 通过
    fits = {
        'N-nested2-R': _fit('N-nested2-R', 1.98, -1007.8),
        'P-3arcRL': _fit('P-3arcRL', 0.356, -1200.0),
    }
    dec = dict(chosen='N-nested2-R', state='C', winner='P-3arcRL',
               admissible=['N-nested2-R'], equivalent=[],
               gates={'N-nested2-R': dict(hard=[], warn=[]),
                      'P-3arcRL': dict(hard=['Rs 贴下界'], warn=[])},
               ranking=[], adopt=None)
    f = np.logspace(-1, 4, 41)
    z = np.ones(41, complex)
    route = dict(pool_models=list(fits), unrun_models=[], skipped_models=[],
                 search_complete=True, early_stop=False)
    rep = d7.build_report(dec, fits, f, z, ft=dict(hf_phase=-4.0),
                          route=route)
    ad = rep['adoption_diagnostics']
    assert ad['excluded_reason_class'] == 'boundary_degenerate'
    assert ad['adopt_gate_among_admissible']['ok'] is True
    assert ad['c_subreason'] == 'C_excluded_competitor_better'


def test_competition_set_and_paired_counterpart():
    fits = {
        'V-K1-ZARC-L': _fit('V-K1-ZARC-L', 1.0, -120.0),
        'V-K1-ZARC': _fit('V-K1-ZARC', 1.2, -115.0),
        'P-3arcRL': _fit('P-3arcRL', 0.5, -200.0),
    }
    dec = dict(chosen='V-K1-ZARC-L', state='A', winner='P-3arcRL',
               admissible=['V-K1-ZARC-L', 'V-K1-ZARC'], equivalent=[],
               gates={'V-K1-ZARC-L': dict(hard=[], warn=[]),
                      'V-K1-ZARC': dict(hard=[], warn=[]),
                      'P-3arcRL': dict(hard=['Rs 贴下界'], warn=[])},
               ranking=[], adopt=None)
    f = np.logspace(-1, 4, 41)
    z = np.ones(41, complex)
    route = dict(pool_models=list(fits), unrun_models=[], skipped_models=[],
                 search_complete=True, early_stop=False)
    rep = d7.build_report(dec, fits, f, z, ft=dict(hf_phase=30.0), route=route)
    assert rep['paired_nonL_model'] == 'V-K1-ZARC'
    assert rep['preferred_simpler_model'] is None   # 有感抗证据，不推荐非 L
    be = [r for r in rep['competition_set'] if 'best_excluded_model' in r['roles']]
    assert len(be) == 1 and be[0]['admissible'] is False and be[0]['is_excluded']
    assert be[0]['hard_gates'] == ['Rs 贴下界']
    # P 族无严格去 L 对应模型
    assert d7.paired_nonL_counterpart('P-arcRL-mix') is None


def test_production_dec_fields_untouched():
    dec, fits = _dec_and_fits(rL=1.0, rN=1.3)
    before = dict(dec)
    f = np.logspace(-1, 4, 41)
    z = np.ones(41, complex)
    route = dict(pool_models=list(fits), unrun_models=[], skipped_models=[],
                 search_complete=True, early_stop=False)
    d7.build_report(dec, fits, f, z, ft=dict(hf_phase=-4.0), route=route,
                    d73_verdict='nonL_consistent')
    assert dec == before

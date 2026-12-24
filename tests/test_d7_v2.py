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
    d = dict(model=model, rwp_w=rwp, rwp=rwp, bic=bic, params={}, p=None,
             frac_best=1.0, rel_se={}, opt=dict(n_starts=8, n_starts_planned=8),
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


def test_advantage_validity_and_rollback():
    dec, fits = _dec_and_fits(rL=1.0, rN=1.4)
    f = np.logspace(-1, 4, 41)
    z = np.ones(41, complex)
    route = dict(pool_models=list(fits), unrun_models=[], skipped_models=[],
                 search_complete=True, early_stop=False)
    rep = d7.build_report(dec, fits, f, z, ft=dict(hf_phase=-4.0),
                          route=route)
    assert rep['action'] == 'rollback_nonL'
    assert rep['v2_chosen'] == 'N-nested2-R'
    assert rep['fit_state'] == 'A'          # 原始 fit_state 不覆盖
    assert rep['l_rollback_unverified'] is True
    assert rep['structure_unverified_L'] is True
    assert rep['reported_state'] == 'B'     # A 封顶 B
    assert rep['l_advantage']['best_L_vs_best_nonL_ratio'] == 1.4
    assert rep['l_advantage']['l_advantage_valid'] is True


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
    assert rep['action'] == 'keep_L_downgraded'
    assert rep['v2_chosen'] == 'P-arcRL-mix'
    assert rep['reported_state'] == 'B'


def test_strong_advantage_keeps_L_downgraded():
    dec, fits = _dec_and_fits(rL=0.383, rN=0.899)   # 2.35x
    f = np.logspace(-1, 4, 41)
    z = np.ones(41, complex)
    route = dict(pool_models=list(fits), unrun_models=[], skipped_models=[],
                 search_complete=True, early_stop=False)
    rep = d7.build_report(dec, fits, f, z, ft=dict(hf_phase=-0.5),
                          route=route)
    assert rep['action'] == 'keep_L_downgraded'
    assert rep['v2_chosen'] == 'P-arcRL-mix'
    assert rep['structure_unverified_L'] is True
    assert rep['l_rollback'] is False
    assert rep['reported_state'] == 'B'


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
    assert rep['action'] == 'keep_L'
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

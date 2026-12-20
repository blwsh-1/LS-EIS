# -*- coding: utf-8 -*-
"""面板拟合引擎（兼容入口）。

实现已按 P1-3 拆分为：
  - fit_models.py    模型注册与元数据、族/候选辅助、公共常量与惰性数值函数
  - fit_core.py      数值稳健性配置、结果元数据、加权最小二乘与 fit_one
  - fit_decide.py    残差/诊断、采纳门与 decide
  - fit_pipeline.py  fit_spectrum / 贝叶斯 NUTS / bmdrt 全自动入口

本模块保留拆分前全部顶层名字的 re-export（含下划线私有名），下游 import 不变。
"""
from __future__ import annotations

# 保持旧模块顶层可见的第三方/基础模块导入（如 fit_engine.np / build_circuit）
import os
import re
import subprocess
import threading
import numpy as np
from circuit_builder import build_circuit, register_templates, CATALOG
from na_family import NA_ALL, NA_CORE
from lit_lib import P_CONFIGS, register_p
from x_family import (TOPOLOGIES as X_TOPOLOGIES, register_x as register_x_models,
                      x_feature_diag as _x_feature_diag,
                      normal_arc_numbers as _x_normal_arc_numbers,
                      diffusion_param_suffix as _x_diff_suffix)


from fit_models import (
    _LAZY_FN, _lazy, least_squares, differential_evolution, _StudentT, student_t,
    MODELS, TEMPLATES, K_SCAN_MAX, PRUNE_CORR, ARC_TYPE, FAMILY_OF_PREFIX, name_family,
    _samp_brief, _NO_COMPARE, _gate_attribution, _row_verdict, gate_candidate_rows,
    _na_failure_note, _IND_TOL_SPEC, _IND_LO_MIN, detect_spectrum_family, _vk_name,
    _vk_circuit, _vk_desc, _register_vk, _register_rc, VK_MODELS, X_MODELS, P_MODELS,
    P_POOL, NA_NESTED, _coth_over_s, FALLBACK, ADOPT_RATIO, ADOPT_DELTA,
    MID_FLANK_MIN_RATIO, MID_FLANK_MIN_GAP, FRONT_RWP_DELTA, MODEL_NAMES, MODEL_DESC,
    ALIAS, MODEL_CIRCUIT, _canon_circuit, V_LEGACY, _VK_CANON, V_LEGACY_DUP,
    V_LEGACY_UNIQUE, VK_SCAN, VK_NO_L, V_ALL, FAMILY_MODELS, FAMILY_VISIBLE,
    FAMILY_LABELS, NA_LABELS, _T18, _T18_NUTS_NOTE, _CAND_META, _CAND_PARAM_RE,
    n_free_params, _fallback_for, expand_models, _auto_starts, _k_of, _DIFF_LABEL,
    _diff_label, unsampled_families, KNOWN_FAMILIES, FAMILY_CN,
)

from fit_core import (
    WEIGHT_FLOOR_REL, JAC_REL_STEP, LOGSPACE_FIT, EXPLICIT_JAC, DE_GLOBAL_CHECK,
    _SOURCE_COMMIT, source_commit, _parameter_mapping, _result_meta,
    legacy_result_meta, _weights_for_z, _cpe_index_name, _param_transform,
    EARLY_STOP_TOL, EARLY_MIN_STARTS, EARLY_STOP_RWP, _rwp_of_cost, LOOKAHEAD_MIN_K,
    LOOKAHEAD_MIN_PEAKS, _bic_plateau, _lookahead_stop, _diag_from_p, fit_one,
)

from fit_decide import (
    _acf_max, _band_resid, _resid_quality, _arc_ids_for_model, _slow_tau, _acf_note,
    _tau_list, SIG_CLUSTER_RWP_TOL, SIG_CLUSTER_DIST, SIG_CLUSTER_MIN_SIZE,
    _x_signature_indices, _x_canon, _signature_diagnose, KAGGR_GAP, KAGGR_EPS,
    USURP_GAMMA, USURP_TAUDEC, _tau_clusters, _family_key, _tau_d_by_model, _base_K_of,
    _usurp_diagnose, _kaggr_decide, adopt_gate, adopt_note, mid_flank_note, decide,
    _decide_classic, _arc_layout, _warm_split, _drt_peaks, _drt_p0, _apply_mask,
    _de_check_top, result_state, STATE_LABELS, STATE_EQUIV_DBIC,
)

from fit_pipeline import (
    fit_spectrum, _ensure_bmd_root, _DIFF_TO_BMD, _DIFF_FROM_BMD, _to_bmd_diff,
    _from_bmd_diff, _detect_L, _resolve_include_L, _rmse, _median_z, _dense_freq,
    _parse_ks, _bayes_sample_keys, _diff_candidates, _bayes_na, _bayes_na_one,
    _nutz_diag, _bayes_voigt, _bayes_topo, _bayes_context_notes, fit_spectrum_bayes,
    _aligned_na_cfg, _route_family, _rank_diag, _merge_bmdrt_families,
    _BMDRT_AUTO_LOCK, _capture_loo_note, _cap_loo_note, fit_spectrum_bmdrt_auto,
)

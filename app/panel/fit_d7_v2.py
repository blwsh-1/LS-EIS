# -*- coding: utf-8 -*-
"""Stage D7 v2（Shadow）：含 L 模型的降级 + 证据化。

默认关闭（BMDRT_D7_V2=1 才启用），只在 AUTO_REAL 的 route 里追加只读
`route['d7_v2']` 报告；**不改生产 chosen / state / ranking / BIC / 硬门**，
因此开关关闭时 Stage C 182 条与 AUTO_REAL 45 条逐位不变。

设计依据：STAGE_D7_V2_SHADOW_TASKBOOK_2026-12-24.md
  · 两轴：拟合优势（best L vs best non-L 的 rwp_w 比）决定是否回退；
          可辨识性/证据只影响证据等级（不改写 fit_state）。
  · 两层状态：fit_state 沿用现有 A/B/C/D；另出 evidence_ceiling /
    reported_state（结构证据封顶），不覆盖历史 state。
  · 比较有效性：L/非 L 候选必须都完整运行；早停/未跑/剪枝导致不对称时
    l_advantage_valid=False，不触发回退。
  · 含 L 判定统一走 param_names（P 族 with_L=None 的坑）。
"""
from __future__ import annotations

import math
import os
import re

import numpy as np

POLICY = 'd7_v2_shadow_norollback_20261224'
CONSERVATIVE_SIMPLICITY_RATIO = 1.8   # 保守简约偏好提示比例（非统计检验、不替换模型）
THRESHOLD = CONSERVATIVE_SIMPLICITY_RATIO  # 兼容旧引用
NEAR_TIE_DBIC = 6.0           # = fit_decide.STATE_EQUIV_DBIC
INDUCTOR_RE = re.compile(r'^L\d*$')

STATE_RANK = {'A': 0, 'B': 1, 'C': 2, 'D': 3}
STATE_BY_RANK = {v: k for k, v in STATE_RANK.items()}


def d7_v2_enabled():
    """Shadow 开关（默认关）：BMDRT_D7_V2=1 开启。"""
    return os.environ.get('BMDRT_D7_V2', '0') not in ('', '0', 'false', 'False')


def _fin(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _r(x, nd=4):
    v = _fin(x)
    return round(v, nd) if v is not None else None


# ---------------------------------------------------------------------------
# 1. 统一的 L 识别（不依赖 with_L：9 个 P-L + T06/T13 的 with_L=None）
# ---------------------------------------------------------------------------
def inductor_param_names(model):
    md = _mod(model)
    return [str(n) for n in (md.get('param_names') or [])
            if INDUCTOR_RE.match(str(n))]


def model_has_inductor(model):
    return bool(inductor_param_names(model))


def inductor_location(model):
    """粗分类：series / branch / unknown（用于证据展示，不做判决）。"""
    md = _mod(model)
    names = inductor_param_names(model)
    if not names:
        return None
    circ = str(md.get('circuit') or md.get('spec') or '')
    if '|' not in circ:
        return 'series'
    # 有并联结构：L 在支路/嵌套里（P 族）
    return 'branch'


def model_info(model):
    return dict(
        model=model,
        has_inductor=model_has_inductor(model),
        inductor_parameter_names=inductor_param_names(model),
        inductor_count=len(inductor_param_names(model)),
        inductor_location=inductor_location(model),
    )


def _mod(model):
    try:
        import fit_models as fm
        return fm.MODELS.get(model) or {}
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# 2. Bode 特征与逐候选相位残差（只读证据，不进硬门）
# ---------------------------------------------------------------------------
def bode_summary(f, z, ft=None):
    f = np.asarray(f, float)
    z = np.asarray(z, complex)
    out = dict(n=int(f.size), n_pos_im=None, pos_im_frac=None,
               hf_phase_deg=None, lf_phase_deg=None,
               max_phase_deg=None, min_phase_deg=None)
    if f.size == 0 or f.size != z.size:
        return out
    o = np.argsort(f)
    fs, zs = f[o], z[o]
    ph = np.degrees(np.angle(zs))
    n = fs.size
    khf = max(4, int(0.2 * n))
    klf = max(4, int(0.25 * n))
    out.update(
        n_pos_im=int(np.sum(zs.imag > 0)),
        pos_im_frac=_r(float(np.mean(zs.imag > 0)), 4),
        hf_phase_deg=_r(float(np.median(ph[-khf:])), 2),
        lf_phase_deg=_r(float(np.median(ph[:klf])), 2),
        max_phase_deg=_r(float(np.max(ph)), 2),
        min_phase_deg=_r(float(np.min(ph)), 2),
    )
    if ft:
        out['ft_hf_phase'] = _r(ft.get('hf_phase'), 2)
        out['loop_amp'] = _r(ft.get('loop_amp'), 4)
        out['loop_pts'] = ft.get('loop_pts')
        out['top3_im_pos'] = ft.get('top3_im_pos')
        out['lf_im_frac'] = _r(ft.get('lf_im_frac'), 3)
    return out


def phase_resid(f, z, zm):
    """模型相对数据的相位残差（度），全谱 + log f 三分位 + >1kHz 高频段。"""
    nan = dict(all=None, low=None, mid=None, high=None, gt_1k=None)
    f = np.asarray(f, float)
    z = np.asarray(z, complex)
    if zm is None:
        return nan
    zm = np.asarray(zm, complex)
    if f.size != z.size or zm.size != z.size or f.size < 3:
        return nan
    o = np.argsort(f)
    fs, zs, zms = f[o], z[o], zm[o]
    d = np.degrees(np.angle(zms / zs))
    ok = np.isfinite(d)
    if not ok.any():
        return nan

    def _rms(mask):
        m = mask & ok
        return _r(float(np.sqrt(np.mean(d[m] ** 2))), 3) if m.any() else None

    lf = np.log10(np.maximum(fs, 1e-300))
    q1, q2 = (float(x) for x in np.quantile(lf, [1.0 / 3.0, 2.0 / 3.0]))
    return dict(
        all=_rms(np.ones_like(lf, bool)),
        low=_rms(lf <= q1),
        mid=_rms((lf > q1) & (lf <= q2)),
        high=_rms(lf > q2),
        gt_1k=_rms(fs >= 1e3),
    )


# ---------------------------------------------------------------------------
# 3. 可辨识性（R / Q,n / L 分组；只做证据，不做全局硬门）
# ---------------------------------------------------------------------------
def rel_se_groups(ft):
    ft = ft or {}
    rel = ft.get('rel_se') or {}
    if not isinstance(rel, dict):
        return dict(rel_se_L_max=None, rel_se_R_max=None,
                    rel_se_Qn_max=None, rel_se_all_max=None)
    L, R, Qn, allv = [], [], [], []
    for nm, v in rel.items():
        fv = _fin(v)
        if fv is None:
            continue
        allv.append(fv)
        s = str(nm)
        if INDUCTOR_RE.match(s):
            L.append(fv)
        elif s == 'Rs' or s.startswith('R'):
            R.append(fv)
        elif s.startswith('Q') or s.startswith('n') or s.startswith('N'):
            Qn.append(fv)
    return dict(
        rel_se_L_max=_r(max(L), 4) if L else None,
        rel_se_R_max=_r(max(R), 4) if R else None,
        rel_se_Qn_max=_r(max(Qn), 4) if Qn else None,
        rel_se_all_max=_r(max(allv), 4) if allv else None,
    )


def _l_at_bound(model, ft):
    md = _mod(model)
    p = (ft or {}).get('params') or {}
    bnd = md.get('bounds')
    names = md.get('param_names') or []
    if not (isinstance(bnd, (tuple, list)) and len(bnd) == 2):
        return None
    try:
        lo, hi = bnd
        if len(lo) != len(names) or len(hi) != len(names):
            return None
        hits = []
        for i, nm in enumerate(names):
            if not INDUCTOR_RE.match(str(nm)):
                continue
            v = _fin(p.get(nm))
            if v is None:
                continue
            h = _fin(hi[i])
            l = _fin(lo[i])
            if h is not None and h > 0 and v >= h * (1 - 1e-3):
                hits.append(f'{nm} 贴上界')
            elif l is not None and v <= l * (1 + 1e-3):
                hits.append(f'{nm} 贴下界')
        return bool(hits)
    except Exception:
        return None


def _l_corr_top(ft):
    ct = (ft or {}).get('corr_top')
    if not ct or len(ct) < 3:
        return None
    a, b, rho = ct[0], ct[1], ct[2]
    if INDUCTOR_RE.match(str(a)) or INDUCTOR_RE.match(str(b)):
        return dict(a=str(a), b=str(b), rho=_r(rho, 4))
    return None


def l_sensitivity_detail(model, ft, f):
    """相对灵敏度 |∂Z/∂L · L / Z| 的分频段摘要（只读诊断）。

    返回 dict：
      all              全频段中位数
      high             最高 20% 频点的中位数（L 的识别信息主要在高频端）
      weighted         以拟合权重 wt²（∝1/|Z|²）加权的均值
      fisher_high_frac 高频段 Σs² 占全频段 Σs² 的比例（Fisher 信息占比）
    多个 L 参数时取各参数中的最大值（保守）。
    """
    nan = dict(all=None, high=None, weighted=None, fisher_high_frac=None)
    md = _mod(model)
    ft = ft or {}
    p = ft.get('p')
    names = md.get('param_names') or []
    if p is None or not names or f is None:
        return nan
    try:
        p = np.asarray(p, float)
        idx = [i for i, nm in enumerate(names) if INDUCTOR_RE.match(str(nm))]
        if not idx or p.size != len(names):
            return nan
        f = np.asarray(f, float)
        if f.size == 0:
            return nan
        o = np.argsort(f)
        fs = f[o]
        w = 2 * np.pi * fs
        z0 = np.asarray(md['z'](w, p), complex)
        az = np.maximum(np.abs(z0), 1e-30)
        # 拟合权重口径（与 fit_core._weights_for_z 同源）
        zmax = float(np.max(np.abs(z0))) if z0.size else 0.0
        wt = 1.0 / np.maximum(np.abs(z0), max(zmax * 1e-12, np.finfo(float).tiny))
        lf = np.log10(np.maximum(fs, 1e-300))
        q80 = float(np.quantile(lf, 0.8))
        hi = lf >= q80
        best = dict(all=None, high=None, weighted=None,
                    fisher_high_frac=None)
        for i in idx:
            base = abs(float(p[i]))
            dL = max(base * 1e-4, 1e-12)
            p2 = p.copy()
            p2[i] = p2[i] + dL
            dz = (np.asarray(md['z'](w, p2), complex) - z0) / dL
            s = np.abs(dz) * max(base, dL) / az
            ok = np.isfinite(s)
            if not ok.any():
                continue
            s = s[ok]
            wt_o = (wt ** 2)[o][ok]
            s2 = s ** 2
            all_v = float(np.median(s))
            hi_v = float(np.median(s[hi[ok]])) if hi[ok].any() else None
            w_v = (float(np.sum(wt_o * s) / np.sum(wt_o))
                   if np.sum(wt_o) > 0 else None)
            tot = float(np.sum(s2))
            fh = (float(np.sum(s2[hi[ok]]) / tot) if tot > 0 else None)
            cand = dict(all=all_v, high=hi_v, weighted=w_v,
                        fisher_high_frac=fh)
            for k in ('all', 'high', 'weighted', 'fisher_high_frac'):
                if cand[k] is None:
                    continue
                if best[k] is None or cand[k] > best[k]:
                    best[k] = cand[k]
        return dict(all=_r(best['all'], 6),
                    high=_r(best['high'], 6),
                    weighted=_r(best['weighted'], 6),
                    fisher_high_frac=_r(best['fisher_high_frac'], 4))
    except Exception:
        return nan


def l_sensitivity(model, ft, f):
    """相对灵敏度 median_f |∂Z/∂L · L / Z|（无量纲；只读诊断）。"""
    d = l_sensitivity_detail(model, ft, f)
    return d.get('all')


def identifiability(model, ft, gate=None, f=None):
    ft = ft or {}
    gate = gate or {}
    groups = rel_se_groups(ft)
    fb = _fin(ft.get('frac_best'))
    opt = ft.get('opt') or {}
    n_run = opt.get('n_starts')
    n_plan = opt.get('n_starts_planned')
    early = (n_run is not None and n_plan is not None and n_run < n_plan)
    warn = [str(x) for x in (gate.get('warn') or [])]
    hard = [str(x) for x in (gate.get('hard') or [])]
    joined = ' | '.join(warn + hard)
    sens = l_sensitivity_detail(model, ft, f) if f is not None else {}
    return dict(
        model=model,
        **groups,
        frac_best_observed=_r(fb, 4),
        frac_best_class=('stable' if fb is not None and fb >= 0.8 else
                         'weak' if fb is not None and fb >= 0.5 else
                         'unstable' if fb is not None else None),
        n_starts_run=n_run,
        n_starts_planned=n_plan,
        early_stopped=bool(early),
        multi_start_unstable=('多起点不一致' in joined
                              or '多起点不稳' in joined
                              or (fb is not None and fb < 0.5)),
        near_opt_multi=('近优多解' in joined),
        strong_corr=('参数强相关' in joined),
        ill_conditioned=('条件数' in joined),
        q_bound=bool(ft.get('q_bound')),
        L_at_bound=_l_at_bound(model, ft),
        L_corr_top=_l_corr_top(ft),
        l_sensitivity=sens.get('all'),
        l_sensitivity_detail=sens,
        basin_repeatability=None,       # 需专项重跑（关早停/加起点）
        near_opt_cluster_count=None,    # 需专项重跑
        _gates_warn=warn[:6],
    )


# ---------------------------------------------------------------------------
# 4. 拟合优势比较（best L vs best non-L，含比较有效性）
# ---------------------------------------------------------------------------
def _pool_models(fits, route):
    if route and route.get('pool_models'):
        return list(route.get('pool_models') or [])
    return list((fits or {}).keys())


def _fit_problem(f):
    """返回该候选无法参与比较的原因；None 表示拟合结果有效。"""
    if not isinstance(f, dict):
        return 'missing'
    if f.get('skipped'):
        return 'skipped'
    if f.get('error'):
        return 'error'
    if f.get('p') is None:
        return 'no_solution'
    opt = f.get('opt') or {}
    if opt.get('converged') is False:
        return 'unconverged'
    if (f.get('params') or {}).get('unconverged'):
        return 'unconverged'
    rw = _fin(f.get('rwp_w'))
    if rw is None or rw <= 0:
        return 'no_rwp'
    return None


def _complete(models, fits, route, pool):
    unrun = set((route or {}).get('unrun_models') or [])
    skipped = set((route or {}).get('skipped_models') or [])
    bad = []
    for m in models:
        if m in unrun:
            bad.append(f'{m}: unrun')
            continue
        if m in skipped:
            bad.append(f'{m}: skipped')
            continue
        why = _fit_problem((fits or {}).get(m))
        if why:
            bad.append(f'{m}: {why}')
    return len(bad) == 0, bad


def advantage(dec, fits, route=None):
    dec = dec or {}
    fits = fits or {}
    adm = [m for m in (dec.get('admissible') or []) if m in fits]
    cands = [m for m in adm
             if _fin((fits.get(m) or {}).get('rwp_w')) is not None
             and _fin((fits.get(m) or {}).get('rwp_w')) > 0]
    L = [m for m in cands if model_has_inductor(m)]
    nonL = [m for m in cands if not model_has_inductor(m)]
    best_L = min(L, key=lambda m: float(fits[m]['rwp_w'])) if L else None
    best_nonL = (min(nonL, key=lambda m: float(fits[m]['rwp_w']))
                 if nonL else None)
    rL = _fin((fits.get(best_L) or {}).get('rwp_w')) if best_L else None
    rN = _fin((fits.get(best_nonL) or {}).get('rwp_w')) if best_nonL else None
    ratio = (rN / rL) if (rL and rN and rL > 0) else None
    pool_declared = bool(route and route.get('pool_models'))
    pool = _pool_models(fits, route)
    pool_L = [m for m in pool if model_has_inductor(m)]
    pool_nonL = [m for m in pool if not model_has_inductor(m)]
    l_ok, l_bad = _complete(pool_L, fits, route, pool)
    n_ok, n_bad = _complete(pool_nonL, fits, route, pool)
    sc = route.get('search_complete') if route else None
    early = bool((route or {}).get('early_stop'))
    invalid = []
    if not best_L:
        invalid.append('no_admissible_L')
    if not best_nonL:
        invalid.append('no_admissible_nonL')
    if not l_ok:
        invalid.append('L_incomplete')
    if not n_ok:
        invalid.append('nonL_incomplete')
    if not pool_declared:
        invalid.append('pool_unknown')
    if sc is None:
        invalid.append('search_complete_unknown')
    elif sc is not True:
        invalid.append('search_incomplete')
    if early:
        invalid.append('early_stop')
    # 完整性未知（None）不等于完整：必须显式 True 才允许 valid
    valid = bool(best_L and best_nonL and l_ok and n_ok
                 and pool_declared and sc is True and not early)
    # 配对消融：仅当有严格去 L 对应模型（如 V-K*-L → V-K*）时计算
    paired = None
    if best_L and best_L.endswith('-L'):
        base = best_L[:-2]
        if base in fits:
            r0 = _fin(fits[base].get('rwp_w'))
            if r0 and rL:
                paired = _r(r0 / rL, 4)
    return dict(
        best_L_model=best_L,
        best_L_rwp_w=_r(rL, 4),
        best_nonL_model=best_nonL,
        best_nonL_rwp_w=_r(rN, 4),
        best_L_vs_best_nonL_ratio=_r(ratio, 4),
        best_L_vs_best_nonL_ratio_raw=ratio,
        paired_L_ablation_ratio=paired,
        l_candidate_count=len(pool_L),
        nonl_candidate_count=len(pool_nonL),
        l_candidates_complete=bool(l_ok),
        nonl_candidates_complete=bool(n_ok),
        pool_declared=pool_declared,
        l_advantage_valid=valid,
        invalid_reasons=invalid,
        incomplete_detail=(l_bad + n_bad)[:8],
        search_complete=sc,
        early_stop=early,
    )


# ---------------------------------------------------------------------------
# 5. 回退目标选择与状态估计（不改写生产 state）
# ---------------------------------------------------------------------------
def _simp_key(m, fits):
    md = _mod(m)
    try:
        from fit_models import _k_of
        k = _k_of(m)
    except Exception:
        k = None
    k = k if k is not None else 99
    diff = 1 if md.get('diffusion') else 0
    hasL = 1 if model_has_inductor(m) else 0
    return (k, diff, hasL, float((fits.get(m) or {}).get('bic', np.inf)))


def select_nonL_chosen(dec, fits):
    """按 decide 的口径（ΔBIC<6 内简约优先）在非 L 可采纳候选中选回退目标。"""
    fits = fits or {}
    adm = [m for m in (dec.get('admissible') or [])
           if m in fits and not model_has_inductor(m)
           and _fin((fits.get(m) or {}).get('bic')) is not None]
    if not adm:
        return None
    bic_w = min(float(fits[m]['bic']) for m in adm)
    close = [m for m in adm if float(fits[m]['bic']) - bic_w < NEAR_TIE_DBIC]
    return min(close, key=lambda m: _simp_key(m, fits))


def rollback_state(dec, fits, fb, f, z):
    """估计回退到非 L 后的 fit_state（A/B/C），L 模型仍留在池里。"""
    fits = fits or {}
    if not fb or fb not in fits:
        return 'C'
    try:
        from fit_decide import adopt_gate
        rwp_map = {m: (ft or {}).get('rwp_w') for m, ft in fits.items()}
        band_map = {m: (ft or {}).get('band') for m, ft in fits.items()}
        ad = adopt_gate(fb, rwp_map, band_by_model=band_map)
        if ad is not None:
            return 'C'
    except Exception:
        pass
    b_fb = _fin(fits[fb].get('bic'))
    equiv = False
    if b_fb is not None:
        for m in (dec.get('admissible') or []):
            if m == fb or model_has_inductor(m) or m not in fits:
                continue
            b = _fin(fits[m].get('bic'))
            if b is not None and abs(b - b_fb) < NEAR_TIE_DBIC:
                equiv = True
                break
    return 'B' if equiv else 'A'


_IDENT_KEYS = ('标准误', '不可辨识', '贴界', '贴下界', '多起点不稳',
               '共线', '重合退化', '参数强相关', '近优多解', '条件数')


def _gates_of(dec):
    g = (dec or {}).get('gates')
    return g if isinstance(g, dict) else {}


def selection_by_exclusion(dec, fits):
    """winner 被硬门剔除且由 P（或唯一过门者）胜出 → 标 selection_by_exclusion。

    注意不能把所有「winner 被硬门剔除」都算进来：很多 V-L 谱的 winner 也被
    剔，但 chosen 是 V 族/有感抗证据，不是「P 因竞争被排除而唯一过门」。
    因此另记 winner_excluded；只有 chosen 为 P 族或 admissible 只剩 1 个时
    才把 selection_by_exclusion 置 True（并参与证据封顶）。
    """
    dec = dec or {}
    fits = fits or {}
    gates = _gates_of(dec)
    winner = dec.get('winner')
    chosen = dec.get('chosen')
    adm = [m for m in (dec.get('admissible') or []) if m in fits]
    best_adm = adm[0] if adm else None
    hard = []
    if winner and isinstance(gates.get(winner), dict):
        hard = list(gates[winner].get('hard') or [])
    winner_excluded = bool(winner and hard and best_adm and best_adm != winner)
    fam = (_mod(chosen).get('family') if chosen else None)
    flag = bool(winner_excluded and (fam == 'P' or len(adm) == 1))
    # 全部被硬门剔除的候选及原因（按 rwp_w 升序，最多 10 条）
    exc = []
    for m in fits:
        g = gates.get(m)
        hs = list(g.get('hard') or []) if isinstance(g, dict) else []
        if not hs:
            continue
        rw = _fin((fits.get(m) or {}).get('rwp_w'))
        exc.append(dict(model=m, rwp_w=_r(rw, 4),
                        bic=_r((fits.get(m) or {}).get('bic'), 2),
                        hard=[str(x) for x in hs[:6]],
                        is_winner=bool(m == winner)))
    exc.sort(key=lambda x: (x['rwp_w'] is None,
                            x['rwp_w'] if x['rwp_w'] is not None else 1e30,
                            x['model']))
    return dict(
        winner_excluded=winner_excluded,
        selection_by_exclusion=flag,
        best_fit_model=winner,
        best_admissible_model=best_adm,
        admissible_model_count=len(adm),
        excluded_best_model_reason=hard,
        excluded_candidate_count=len(exc),
        excluded_candidates=exc[:10],
    )


def adoption_diagnostics(dec, fits, chosen=None, state=None):
    """Q11：把「为什么当前合法候选没被采纳」拆开（只读诊断，不改判决）。

    对齐 adopt_gate 的口径：best_overall 取全池 rwp_w 最小者（含被硬门剔除的
    候选）；best_admissible 取可采纳集合里 rwp_w 最小者。
    C 子类（primary + all）：
      C_excluded_competitor_better  被排除候选明显优于 chosen（≥1.5× 且 ≥+0.8）
      C_identifiability_limited     chosen/winner 因参数不可辨识被硬门剔除
      C_fit_insufficient            合法候选整体拟合不足（其余情况）
    """
    dec = dec or {}
    fits = fits or {}
    gates = _gates_of(dec)

    def _rw(m):
        v = _fin((fits.get(m) or {}).get('rwp_w'))
        return v if (v is not None and v > 0) else None

    adm = [m for m in (dec.get('admissible') or []) if m in fits]
    adm_set = set(adm)
    adm_rw = [(_rw(m), m) for m in adm if _rw(m) is not None]
    best_adm = min(adm_rw)[1] if adm_rw else None
    all_rw = [(_rw(m), m) for m in fits if _rw(m) is not None]
    best_overall = min(all_rw)[1] if all_rw else None
    be = best_overall if (best_overall and best_overall not in adm_set) else None
    be_rw = _rw(be) if be else None
    be_hard = []
    if be and isinstance(gates.get(be), dict):
        be_hard = [str(x) for x in (gates[be].get('hard') or [])]
    rw_ch = _rw(chosen) if chosen else None
    gap = None
    if be and rw_ch is not None and be_rw is not None and be_rw > 0:
        gap = dict(ratio=_r(rw_ch / be_rw, 3),
                   delta=_r(rw_ch - be_rw, 4),
                   chosen_rwp_w=_r(rw_ch, 4),
                   excluded_rwp_w=_r(be_rw, 4))
    try:
        from fit_decide import adopt_gate
        from fit_models import ADOPT_RATIO, ADOPT_DELTA
        rwp_map = {m: (ft or {}).get('rwp_w') for m, ft in fits.items()}
        band_map = {m: (ft or {}).get('band') for m, ft in fits.items()}
        ad = adopt_gate(chosen, rwp_map, band_by_model=band_map) \
            if chosen else None
    except Exception:
        ADOPT_RATIO, ADOPT_DELTA = 1.5, 0.8
        ad = None
    adopt_res = dict(ok=True, gate=None) if ad is None else dict(ad)
    # 只在可采纳候选之间比较时（去掉被排除候选），chosen 是否仍过不了 adopt_gate
    ad_adm = None
    try:
        rwp_adm = {m: (ft or {}).get('rwp_w') for m, ft in fits.items() if m in adm_set}
        band_adm = {m: (ft or {}).get('band') for m, ft in fits.items() if m in adm_set}
        ad2 = adopt_gate(chosen, rwp_adm, band_by_model=band_adm) if chosen else None
        ad_adm = dict(ok=True, gate=None) if ad2 is None else dict(ad2)
    except Exception:
        ad_adm = None
    # 被排除候选的硬门原因分级：退化边界 / 不可辨识 / 窗口外推 / 拟合质量
    hs = ' '.join(be_hard)
    if be and any(k in hs for k in ('贴下界', '贴界', '贴上界', '退化')):
        ex_cls = 'boundary_degenerate'
    elif be and any(k in hs for k in ('标准误', '不可辨识', '多起点', '共线', '相关', '条件数')):
        ex_cls = 'identifiability'
    elif be and '外推' in hs:
        ex_cls = 'window_extrapolation'
    elif be and any(k in hs for k in ('Rs 偏差', '未收敛', '优化')):
        ex_cls = 'fit_quality'
    elif be:
        ex_cls = 'other'
    else:
        ex_cls = None

    # ---- C 子类 ----
    c_primary = None
    c_all = []
    if state == 'C' and chosen:
        if (be and gap and gap['ratio'] is not None
                and rw_ch > max(ADOPT_RATIO * be_rw, be_rw + ADOPT_DELTA)):
            c_all.append('C_excluded_competitor_better')
        ch_hard = [str(x) for x in ((gates.get(chosen) or {}).get('hard') or [])]
        winner = dec.get('winner')
        w_hard = [str(x) for x in ((gates.get(winner) or {}).get('hard') or [])] \
            if winner else []
        w_rw = _rw(winner) if winner else None
        ident_ch = any(k in s for k in _IDENT_KEYS for s in ch_hard)
        ident_w = any(k in s for k in _IDENT_KEYS for s in w_hard)
        if ident_ch or (winner and winner != chosen and ident_w
                        and w_rw is not None and rw_ch is not None
                        and w_rw < rw_ch):
            c_all.append('C_identifiability_limited')
        if not c_all:
            c_all.append('C_fit_insufficient')
        c_primary = c_all[0]

    return dict(
        basis='v2_chosen' if chosen else None,
        model=chosen,
        best_admissible=best_adm,
        best_admissible_rwp_w=_r(_rw(best_adm), 4) if best_adm else None,
        best_admissible_by_bic=(dec.get('admissible') or [None])[0],
        best_overall=best_overall,
        best_overall_rwp_w=_r(_rw(best_overall), 4) if best_overall else None,
        best_overall_excluded=be,
        excluded_reason=be_hard,
        gap_to_best_excluded=gap,
        adopt_gate_result=adopt_res,
        adopt_gate_among_admissible=ad_adm,
        excluded_reason_class=ex_cls,
        c_subreason=c_primary,
        c_subreason_all=c_all,
    )


# ---------------------------------------------------------------------------
# 6. 主入口：生成只读 d7_v2 报告（chosen 恒为原始 AUTO chosen，不替换）
# ---------------------------------------------------------------------------
def paired_nonL_counterpart(model):
    """严格去 L 对应模型（仅 V-K*-L → 去掉尾部 -L）；无严格对应返回 None。"""
    if not model or not model.endswith('-L'):
        return None
    cand = model[:-2]
    return cand if cand in _all_models() else None


def _all_models():
    try:
        import fit_models as fm
        return fm.MODELS
    except Exception:
        return {}


def best_nonL_admissible(dec, fits):
    """可采纳集合里 rwp_w 最小的非 L 模型（Q19 B 组口径）。"""
    fits = fits or {}
    adm = [m for m in ((dec or {}).get('admissible') or [])
           if m in fits and not model_has_inductor(m)
           and (_fin((fits.get(m) or {}).get('rwp_w')) or 0) > 0]
    if not adm:
        return None
    return min(adm, key=lambda m: float(fits[m]['rwp_w']))


def preferred_simpler_decision(structure_unverified_L, best_nonL, d73_verdict,
                               cons_pref=False):
    """D7.3 只作用于 preferred_simpler_model（不碰 chosen，也不升 A）。

    冻结语义表（reviewer 2026-12-24 复审拍板）：
    L_consistent           → None（阻止简约推荐；非 L 仅可记录于 available_simpler_alternative）
    L_cv_only              → None（CV 倾向 L 但跨训练扰动证据不足，不推荐替代模型；
                               最佳非 L 仍记录在 available_simpler_alternative，不再标“支持简约偏好”）
    nonL_consistent        → best_nonL（available_simpler_alternative 为同一候选）
    inconclusive/optimization_unstable/fold_non_discriminative/None → None
    其中仅当 cons_pref=True（1.8 保守简约政策本身倾向非 L）且 verdict=inconclusive 时
    置 policy_fallback=True：仅提示纯政策本会偏好非 L，preferred_simpler_model 仍为 None，
    政策展示替代模型只放 available_simpler_alternative，不把“不确定”冒充成非 L 胜出。
    """
    v = d73_verdict or 'inconclusive'
    if not structure_unverified_L:
        return None, dict(reason='not_structure_unverified_L',
                          policy_fallback=False, d73_verdict=v)
    if v == 'L_consistent':
        return None, dict(reason='d73_L_consistent_blocks_simple',
                          policy_fallback=False, d73_verdict=v)
    if v == 'L_cv_only':
        return None, dict(reason='d73_L_cv_only_cv_supports_L_but_robustness_insufficient',
                          policy_fallback=False, d73_verdict=v)
    if v == 'nonL_consistent':
        return best_nonL, dict(reason='d73_nonL_consistent_allows_simple_alternative',
                               policy_fallback=False, d73_verdict=v)
    return None, dict(reason=f'd73_{v}_no_recommendation',
                      policy_fallback=(v == 'inconclusive' and bool(cons_pref)),
                      d73_verdict=v)


def competition_set(dec, fits, chosen, best_nonL, paired, best_excluded):
    """竞争模型集：被排除模型显式 admissible=False，不与候选胜者混栏。"""
    fits = fits or {}
    gates = _gates_of(dec)
    rows = []
    seen = set()
    items = [(chosen, 'chosen'), (best_nonL, 'best_nonL_admissible'),
             (paired, 'paired_nonL_model'),
             (best_excluded, 'best_excluded_model')]
    for m, role in items:
        if not m or m not in fits:
            continue
        adm_flag = m in set((dec or {}).get('admissible') or [])
        # 同一模型可能承担多个角色（如 chosen 同时是 best_nonL）
        found = next((r for r in rows if r['model'] == m), None)
        if found is not None:
            if role not in found['roles']:
                found['roles'].append(role)
            continue
        seen.add(m)
        g = gates.get(m) or {}
        rows.append(dict(
            model=m, roles=[role],
            rwp_w=_r((fits.get(m) or {}).get('rwp_w'), 4),
            bic=_r((fits.get(m) or {}).get('bic'), 2),
            admissible=bool(adm_flag),
            hard_gates=[str(x) for x in (g.get('hard') or [])][:6],
            is_excluded=bool(not adm_flag),
        ))
    return rows


def build_report(dec, fits, f, z, ft=None, route=None, d73_verdict=None):
    """只读 Shadow 报告：不改写 dec['chosen']/state；d73_verdict 为外部可选输入。

    d73_verdict：None（视为 inconclusive）或 dict(verdict=...) / str。
    """
    dec = dec or {}
    fits = fits or {}
    if isinstance(d73_verdict, dict):
        d73_label = d73_verdict.get('verdict')
    else:
        d73_label = d73_verdict
    if ft is None:
        try:
            import fit_route as fr
            ft = fr.extract_features(f, z)
        except Exception:
            ft = {}
    try:
        import fit_route as fr
        ind_ev = bool(fr.inductive_evidence(ft))
    except Exception:
        ind_ev = False

    chosen = dec.get('chosen')
    if chosen in ('NONE', ''):
        chosen = None
    chosen_model = chosen                       # 恒为原始 chosen
    hasL = model_has_inductor(chosen) if chosen else False
    adv = advantage(dec, fits, route)
    ident = (identifiability(chosen, fits.get(chosen) or {},
                             (dec.get('gates') or {}).get(chosen) or {},
                             f=f) if chosen else None)
    sbe = selection_by_exclusion(dec, fits)
    base_state = dec.get('state') or 'D'
    action = 'keep_original'
    flags = []
    state_reasons = []
    structure_unverified_L = False

    ratio_raw = adv.get('best_L_vs_best_nonL_ratio_raw')
    if ratio_raw is None:
        ratio_raw = adv.get('best_L_vs_best_nonL_ratio')
    # 1.8 只作保守简约偏好提示，不再触发模型替换
    cons_pref = bool(
        hasL and not ind_ev and adv.get('l_advantage_valid')
        and ratio_raw is not None and ratio_raw < CONSERVATIVE_SIMPLICITY_RATIO)

    best_nonL = best_nonL_admissible(dec, fits)
    paired = paired_nonL_counterpart(chosen_model)

    if hasL and not ind_ev:
        structure_unverified_L = True
        flags.append('structure_unverified_L')
        state_reasons.append('structure_unverified_L')
        action = 'keep_original_unverified_L'
    elif hasL and ind_ev:
        flags.append('inductive_evidence_present')
        state_reasons.append('inductive_evidence_present')
    if cons_pref:
        flags.append('conservative_simplicity_preference')

    if sbe.get('selection_by_exclusion'):
        flags.append('selection_by_exclusion')
        state_reasons.append('selection_by_exclusion')

    # 可辨识性（只进证据轴，不触发回退）
    weak_ident = False
    if ident:
        if (ident.get('multi_start_unstable') or ident.get('near_opt_multi')
                or ident.get('strong_corr')
                or (ident.get('rel_se_L_max') is not None
                    and ident['rel_se_L_max'] > 0.5)
                or (ident.get('rel_se_Qn_max') is not None
                    and ident['rel_se_Qn_max'] > 0.5)):
            weak_ident = True
    severe_L_unident = bool(
        hasL and ident and (
            ident.get('L_at_bound') is True
            or (ident.get('rel_se_L_max') is not None
                and ident['rel_se_L_max'] > 1.0)))
    if hasL and weak_ident:
        flags.append('l_identifiability_weak')
        state_reasons.append('L_identifiability_weak')
    if severe_L_unident:
        state_reasons.append('L_severely_unidentifiable')

    # ---- 分轴封顶，reported_state 取最严（不因 D7.3 升级）----
    q11_ceiling = ('B' if (structure_unverified_L or sbe.get('selection_by_exclusion'))
                   else base_state)
    ident_ceiling = 'C' if severe_L_unident else base_state
    d73_ceiling = base_state            # D7.3 永不提升 A
    # STATE_RANK 越小越好（A=0），最严封顶取 rank 最大者
    reported_state = max(
        [base_state, q11_ceiling, ident_ceiling, d73_ceiling],
        key=lambda s: STATE_RANK.get(s, 3))
    # 只记录真正把 reported_state 压到 fit_state 之下的封顶项（fit_state 已更低时不重复标）
    if STATE_RANK.get(q11_ceiling, 3) > STATE_RANK.get(base_state, 3):
        state_reasons.append('q11_ceiling_' + q11_ceiling)
    if STATE_RANK.get(ident_ceiling, 3) > STATE_RANK.get(base_state, 3):
        state_reasons.append(f'ident_ceiling_{ident_ceiling}')
    if d73_label:
        state_reasons.append(f'D7.3_{d73_label}')
    state_reasons = list(dict.fromkeys(state_reasons))

    pref_model, pref_info = preferred_simpler_decision(
        structure_unverified_L, best_nonL, d73_label, cons_pref=cons_pref)
    flags = list(dict.fromkeys(flags))

    adopt_diag = adoption_diagnostics(dec, fits, chosen_model, reported_state)
    # basis 记录 adopted 对象（这里按 reported 用的 chosen）
    adopt_diag['basis'] = 'chosen_model'

    best_excluded = (adopt_diag.get('best_overall_excluded') or
                     (sbe.get('excluded_candidates') or [{}])[0].get('model'))
    cset = competition_set(dec, fits, chosen_model, best_nonL, paired,
                           best_excluded)

    key_models = [m for m in (chosen_model, adv.get('best_L_model'),
                              adv.get('best_nonL_model'), best_nonL,
                              best_excluded) if m and m in fits]
    key_models = list(dict.fromkeys(key_models))
    phase = {}
    for m in key_models:
        zm = (fits.get(m) or {}).get('zmodel')
        phase[m] = phase_resid(f, z, zm) if zm is not None else None

    info = model_info(chosen_model) if chosen_model else dict(
        model=None, has_inductor=False, inductor_parameter_names=[],
        inductor_count=0, inductor_location=None)
    return dict(
        policy=POLICY,
        conservative_simplicity_preference=bool(cons_pref),
        conservative_simplicity_preference_threshold=CONSERVATIVE_SIMPLICITY_RATIO,
        action=action,
        inductive_evidence=ind_ev,
        # 原始与 Shadow 状态（绝不改生产 dec['state']）
        fit_state=base_state,
        q11_ceiling=q11_ceiling,
        identifiability_ceiling=ident_ceiling,
        d73_ceiling=d73_ceiling,
        evidence_ceiling=reported_state,
        reported_state=reported_state,
        state_reasons=state_reasons,
        state_subreason=state_reasons,
        evidence_flags=flags,
        chosen_model=chosen_model,
        chosen=chosen_model,
        # 不存在的字段（不再替换模型）；保留 False 兼容旧消费者
        l_rollback=False,
        l_rollback_unverified=False,
        # 简约替代模型（政策偏好）与“可用替代”分开
        preferred_simpler_model=pref_model,
        preferred_simpler_info=pref_info,
        available_simpler_alternative=best_nonL,
        # 竞争模型集
        competition_set=cset,
        best_nonL_admissible_model=best_nonL,
        paired_nonL_model=paired,
        best_excluded_model=best_excluded,
        structure_unverified_L=bool(structure_unverified_L),
        structure_verified=bool(not structure_unverified_L),
        cross_topology_verdict=d73_label,
        **info,
        l_advantage=adv,
        identifiability=ident,
        selection_by_exclusion=sbe,
        adoption_diagnostics=adopt_diag,
        bode=bode_summary(f, z, ft),
        phase_resid=phase,
        note=('只读 Shadow：chosen_model 恒为原始 AUTO chosen，不替换；'
              'reported_state 分轴封顶（D7.3 不升 A）；'
              'conservative_simplicity_preference 为政策提示非统计检验'),
    )


def attach_to_route(route, dec, fits, f, z, ft=None):
    """给 route 追加 d7_v2 报告（异常只写 error，不阻断拟合）。"""
    try:
        route['d7_v2'] = build_report(dec, fits, f, z, ft=ft, route=route)
    except Exception as e:
        route['d7_v2'] = dict(policy=POLICY,
                              error=f'{type(e).__name__}: {str(e)[:160]}')
    return route

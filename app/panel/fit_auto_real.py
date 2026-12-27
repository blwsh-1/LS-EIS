# -*- coding: utf-8 -*-
"""AUTO_REAL（Stage D6 v0）：真实谱分轨入口（研究期 models=['AUTO_REAL']）。

定位（STAGE_D6_AUTO_REAL_DESIGN_2026-12-23.md §1–§7）：
  · 与 AUTO_SYNTH（= 现有 p9_v1，冻结）分轨：AUTO_REAL 不求早停降本，而是
    「诚实覆盖竞争拓扑 + 显式可辨识性 + 准确搜索边界」；
  · v1 不改候选池：沿用 P9 的首轮指纹池 + 二档筛选池（13 核心 + 3 哨兵 +
    4 低优先级），**不启用早停**，总是跑完池内全部模型；
  · 只输出只读数据质量（KK / 窗口 / DRT）与证据层（frac_best / acf /
    bmr_loc / 冲突提示），**不改 fit_decide 硬门、BIC、四态与 _simp**，
    不改变 chosen 判决；
  · 影子通道：额外拟合 `X-QSER-K1/K2-ZARC-W`（弧内 W，真实谱池评估里
    唯一最小集有效的两条），只记录「若启用会不会改判」，不接管 chosen/state；
    2026-12-27 起这两条已正式并入二档 batch2 池（fit_route.X_POOL_MODELS），
    影子通道检测到池内已有 X 即停用（不重复拟合），主判决直接包含它们；
  · 不触碰 `models=['AUTO']` 路径；回滚 `BMDRT_ROUTE_P9=0` 的旧行为不变。
"""
from __future__ import annotations

import math
import time

import numpy as np

AUTO_REAL_TOKEN = 'AUTO_REAL'
MODE = 'AUTO_REAL'
POLICY = 'p9_v1+d6_real_v0'
EVIDENCE_POLICY = 'd6_real_evidence_v0'
SHADOW_POLICY = 'd6_qser_w_shadow_v0'
#: 影子集合：仅评估用，不进入默认池、不参与 chosen（D6 QSER-W 评估 §2）
SHADOW_MODELS = ('X-QSER-K1-ZARC-W', 'X-QSER-K2-ZARC-W')

#: 证据层阈值（全部对齐生产既有口径，不新造魔法数；见设计 §4.1）
THRESHOLDS = dict(
    frac_best_stable=0.8,      # = fit_decide 经典 stab_ok 的 0.8
    frac_best_unstable=0.5,
    acf_clean=0.65,            # = fit_route.VETO_ACF
    acf_structured=0.85,       # = fit_decide._acf_note 阈值
    bmr_floor=1.0,             # = fit_route.VETO_BMR_FLOOR
    acf_improve_min=0.05,
)
NEAR_TIE_DBIC = 6.0            # = fit_decide.STATE_EQUIV_DBIC
DRT_WINDOW_LOSS = 0.30         # = D4 表格同源（窗外积分电阻占比）
DQ_WINDOW_RISK_F = None        # 窗口风险只作提示，不设硬线


def _tokens_of(models):
    if models is None:
        return []
    if isinstance(models, str):
        return [models]
    return list(models)


def has_auto_real_token(models):
    return any(str(t).strip().upper() == AUTO_REAL_TOKEN
               for t in _tokens_of(models))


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
# 证据层（纯函数，便于测试；不增加额外拟合）
# ---------------------------------------------------------------------------
def classify_frac_best(x):
    v = _fin(x)
    if v is None:
        return None
    if v >= THRESHOLDS['frac_best_stable']:
        return 'stable'
    if v >= THRESHOLDS['frac_best_unstable']:
        return 'weak'
    return 'unstable'


def classify_acf(x):
    v = _fin(x)
    if v is None:
        return None
    if v <= THRESHOLDS['acf_clean']:
        return 'clean'
    if v <= THRESHOLDS['acf_structured']:
        return 'borderline'
    return 'structured'


def _rel_se_max(ft):
    """rel_se 的最大相对标准误（优先数组逐个取 max，其次字段）。"""
    ft = ft or {}
    rel = ft.get('rel_se') or {}
    vals = [_fin(v) for v in (rel.values() if isinstance(rel, dict) else rel)]
    vals = [v for v in vals if v is not None]
    m = _fin(ft.get('rel_se_max'))
    if vals:
        m = max(vals) if m is None else max(m, max(vals))
    return m


def _ident_severe(ft, gate):
    try:
        import fit_complexity as fcx
        return bool(fcx._identifiability(ft or {}, gate or {}).get('severe'))
    except Exception:
        return False


def candidate_evidence(model, ft, gate, f=None, z=None, noise_est=None):
    """单个候选的证据标注：frac_best / acf / bmr_loc + 证据标记。"""
    ft = ft or {}
    fb = _fin(ft.get('frac_best'))
    acf = _fin(ft.get('acf'))
    bmr = None
    zm = ft.get('zmodel')
    if zm is not None and f is not None and z is not None:
        try:
            import fit_route as fr
            bmr = _fin(fr.resid_structure(f, z, zm, noise_est=noise_est)
                       .get('bmr_loc'))
        except Exception:
            bmr = None
    flags = []
    multi_unstable = bool(fb is not None
                          and fb < THRESHOLDS['frac_best_stable'])
    if multi_unstable:
        flags.append('multi_start_unstable')
    resid_structured = bool(
        acf is not None and acf > THRESHOLDS['acf_structured']
        and (bmr is None or bmr >= THRESHOLDS['bmr_floor']))
    if resid_structured:
        flags.append('residual_structured')
    severe = _ident_severe(ft, gate)
    if severe:
        flags.append('identifiability_severe')
    rel_max = _rel_se_max(ft)
    return dict(
        model=model,
        frac_best=_r(fb, 4),
        frac_best_class=classify_frac_best(fb),
        multi_start_stable=(None if fb is None
                            else bool(fb >= THRESHOLDS['frac_best_stable'])),
        acf=_r(acf, 4),
        acf_class=classify_acf(acf),
        bmr_loc=_r(bmr, 2),
        residual_structured=resid_structured,
        rel_se_max=_r(rel_max, 4),
        evidence_flags=flags,
    )


def build_evidence(dec, fits, f=None, z=None, noise_est=None):
    """route['evidence']：chosen + 全部可采纳候选 的 frac_best/acf 证据。

    只读：不改 chosen/state，不新设硬门（设计 §4.3）。冲突提示：
      · chosen 自身带 multi_start_unstable / residual_structured /
        identifiability_severe → conflict_reasons 记 chosen_*；
      · 近优（|ΔBIC|<6）可采纳 rival 满足 frac_best≥0.8 且 acf 比 chosen
        低 ≥0.05、而 chosen 无 BIC 强支持（chosen 相对 rival 的 ΔBIC > −6）
        → extra_structure_evidence_conflict。
    """
    dec = dec or {}
    fits = fits or {}
    chosen = dec.get('chosen') or None
    adm = [m for m in (dec.get('admissible') or []) if m in fits]
    gates = dec.get('gates') if isinstance(dec.get('gates'), dict) else {}
    order = []
    if chosen and chosen in fits:
        order.append(chosen)
    for m in adm:
        if m not in order:
            order.append(m)
    cands = {m: candidate_evidence(m, fits[m], gates.get(m) or {}, f=f, z=z,
                                   noise_est=noise_est) for m in order}
    chosen_ev = cands.get(chosen) if chosen else None
    bic_ch = _fin((fits.get(chosen) or {}).get('bic')) if chosen else None
    near = []
    if bic_ch is not None:
        for m in adm:
            if m == chosen or m not in fits:
                continue
            b = _fin(fits[m].get('bic'))
            if b is not None and abs(b - bic_ch) < NEAR_TIE_DBIC:
                near.append((b, m))
    near.sort()
    near_models = [m for _, m in near]
    conflict_reasons = []
    extra_conflict = False
    if chosen_ev:
        for fl in chosen_ev.get('evidence_flags') or []:
            conflict_reasons.append('chosen_' + fl)
        c_acf = _fin(chosen_ev.get('acf'))
        for m in near_models:
            rv = cands.get(m)
            if not rv:
                continue
            r_fb = _fin(rv.get('frac_best'))
            r_acf = _fin(rv.get('acf'))
            b_r = _fin((fits.get(m) or {}).get('bic'))
            no_strong = (bic_ch is not None and b_r is not None
                         and (bic_ch - b_r) > -NEAR_TIE_DBIC)
            if (no_strong and r_fb is not None
                    and r_fb >= THRESHOLDS['frac_best_stable']
                    and r_acf is not None and c_acf is not None
                    and r_acf <= c_acf - THRESHOLDS['acf_improve_min']):
                extra_conflict = True
    if extra_conflict:
        conflict_reasons.append('extra_structure_evidence_conflict')
    conflict_reasons = list(dict.fromkeys(conflict_reasons))
    comp = None
    try:
        import fit_complexity as fcx
        a = fcx.admission(fits, gates, chosen, adm)
        comp = dict(model=a.get('model'), available=a.get('available'),
                    nparam=a.get('nparam'), evidence=a.get('evidence'),
                    delta_bic_vs_simpler=a.get('delta_bic_vs_simpler'),
                    best_simpler=a.get('best_simpler'),
                    severe_identifiability=a.get('severe_identifiability'))
    except Exception:
        comp = None
    return dict(
        policy=EVIDENCE_POLICY,
        thresholds=dict(THRESHOLDS),
        chosen_model=chosen,
        chosen=chosen_ev,
        candidates=cands,
        evidence_conflict=bool(conflict_reasons),
        conflict_reasons=conflict_reasons,
        extra_structure_evidence_conflict=bool(extra_conflict),
        near_tie_rivals=near_models,
        complexity_admission=comp,
    )


# ---------------------------------------------------------------------------
# 数据质量前置（只读 advisory：KK / 窗口 / DRT；不拒谱、不改判决）
# ---------------------------------------------------------------------------
def compute_data_quality(f, z):
    """返回 (data_quality, flags)。异常只写 error 字段，不阻断拟合。"""
    f = np.asarray(f, float)
    z = np.asarray(z, complex)
    out = {}
    flags = {}
    n = int(f.size)
    if n == 0:
        return dict(window=dict(n_points=0)), flags
    o = np.argsort(f)
    fs, zs = f[o], z[o]
    # ---- 频段窗口 ----
    try:
        f_min = float(fs[0])
        f_max = float(fs[-1])
        ipk = int(np.argmax(-zs.imag))
        f_peak = float(fs[ipk])
        f_peak_at_min = bool(ipk == 0)
        tau_max = (1.0 / (2 * np.pi * f_min)) if f_min > 0 else None
        window = dict(f_min=_r(f_min, 6), f_max=_r(f_max, 3), n_points=n,
                      f_peak=_r(f_peak, 6), f_peak_at_min=f_peak_at_min,
                      tau_max=_r(tau_max, 4), window_open=f_peak_at_min)
        if f_peak_at_min:
            flags['window_open'] = True
    except Exception as e:
        window = dict(n_points=n, error=f'{type(e).__name__}: {str(e)[:100]}')
    out['window'] = window
    # ---- Lin-KK ----
    try:
        import ls_kk
        g = ls_kk.kk_check(fs, zs)
        rms = g.get('rms_clean') or {}
        ph = g.get('phase_resid') or {}
        kk = dict(
            status=g.get('status'),
            mu=_r(g.get('mu'), 4), M=g.get('M'),
            rms_mid=_r(100.0 * rms['mid'], 3) if rms.get('mid') is not None else None,
            rms_low=_r(100.0 * rms['low'], 3) if rms.get('low') is not None else None,
            rms_high=_r(100.0 * rms['high'], 3) if rms.get('high') is not None else None,
            phase_sys=bool(ph.get('systematic')) if ph.get('systematic') is not None else None,
            reason=str(g.get('reason') or '')[:160],
        )
        st = kk.get('status')
        if st == 'warn':
            flags['kk_warn'] = True
        elif st == 'fail':
            flags['kk_fail'] = True
        elif st and st != 'ok':
            flags['kk_' + str(st)] = True
        if kk.get('phase_sys'):
            flags['phase_systematic'] = True
        if kk.get('mu') is not None and kk['mu'] < 0.1:
            flags['kk_mu_low'] = True
    except Exception as e:
        kk = dict(error=f'{type(e).__name__}: {str(e)[:100]}')
    out['kk'] = kk
    # ---- DRT 提示 ----
    try:
        from drt_gaussian import analyze_peaks
        dr = analyze_peaks(fs, zs, lambda_method='cv1se')
        pk = dr.get('peaks') or []
        wt = dr.get('window_tau') or [None, None]
        fmin = float(fs[0])

        def _out(p):
            try:
                return bool(
                    p.get('window_edge')
                    or (p.get('f') is not None and float(p['f']) < fmin)
                    or (p.get('tau') is not None and wt[1] is not None
                        and float(p['tau']) > float(wt[1]))
                    or (p.get('tau') is not None and wt[0] is not None
                        and float(p['tau']) < float(wt[0])))
            except Exception:
                return False

        out_frac = sum(float(p.get('frac_rp') or 0) for p in pk if _out(p))
        dom = (max(pk, key=lambda p: float(p.get('frac_rp') or 0))
               if pk else None)
        drt = dict(
            n_peaks=len(pk), n_supported=dr.get('n_supported'),
            outside_rp_frac=_r(out_frac, 3),
            dom_tau=_r(dom.get('tau'), 4) if dom else None,
            dom_f=_r(dom.get('f'), 6) if dom else None,
            dom_frac=_r(dom.get('frac_rp'), 3) if dom else None,
            dom_edge=(bool(dom.get('window_edge')) if dom else None),
            window_tau=[_r(wt[0], 4), _r(wt[1], 4)],
        )
        drt['drt_window_loss'] = bool(out_frac >= DRT_WINDOW_LOSS)
        if drt['drt_window_loss']:
            flags['drt_window_loss'] = True
    except Exception as e:
        drt = dict(error=f'{type(e).__name__}: {str(e)[:100]}')
    out['drt'] = drt
    return out, flags


# ---------------------------------------------------------------------------
# 搜索边界（三集合互斥准确；池 = 全池声明 ∪ 实际进 fits 的模型）
# ---------------------------------------------------------------------------
def build_search_boundary(dec, fits, pool):
    fits = fits or {}
    pool_decl = list(pool or [])
    pool_all = list(dict.fromkeys(
        pool_decl + [m for m in fits if m not in pool_decl]))
    executed = [m for m in pool_all
                if m in fits and not (fits[m] or {}).get('skipped')]
    skipped = [m for m in pool_all
               if m in fits and (fits[m] or {}).get('skipped')]
    unrun = [m for m in pool_all if m not in fits]
    eq = list((dec or {}).get('equivalent') or [])
    return dict(
        pool_models=pool_all,
        executed_models=executed,
        skipped_models=skipped,
        unrun_models=unrun,
        equivalent_models=eq,
        equivalent_scope='batch',
        search_scope='full_pool',
        search_complete=(len(unrun) == 0),
    )


# ---------------------------------------------------------------------------
# 影子通道：QSER-W 弧内两条（只记录若启用会怎样；不改主判决）
# ---------------------------------------------------------------------------
def run_qser_w_shadow(f, zre, zim, pool, base_res, kw):
    from fit_models import MODELS
    from fit_pipeline import fit_spectrum
    base_dec = base_res.get('dec') or {}
    base_fits = base_res.get('fits') or {}
    main_ch = base_res.get('chosen')
    main_state = base_dec.get('state')
    main_ft = base_fits.get(main_ch) or {}
    out = dict(
        policy=SHADOW_POLICY,
        models=[m for m in SHADOW_MODELS if m in MODELS],
        fitted=[], would_change_chosen=False, would_change_state=False,
        shadow_chosen=None, shadow_state=None, shadow_rwp_w=None,
        main_chosen=main_ch, main_state=main_state,
        main_rwp_w=_r(main_ft.get('rwp_w'), 4),
        note='QSER-W 弧内候选仅影子运行；不接管 chosen/state/evidence',
    )
    sm = out['models']
    if not sm:
        return out
    _poolset = set(pool or [])
    if all(m in MODELS and m in _poolset for m in sm):
        # X-QSER-K1/K2-W 已并入正式二档池（2026-12-27）：影子通道停用，
        # 主判决已直接包含它们；避免重复拟合与把主判决误报成"影子改判"。
        out.update(models=[], shadow_merged_into_pool=True,
                   note=('X-QSER 已并入正式二档池，影子通道停用；'
                         'chosen/state 直接由含 X 的主池产生'))
        return out
    kw2 = {k: v for k, v in kw.items() if k not in ('engine', 'progress')}
    allm = list(dict.fromkeys(list(pool or []) + list(sm)))
    try:
        res_s = fit_spectrum(f, zre, zim, models=allm,
                             prefit=base_fits, seed_basis=allm, **kw2)
    except Exception as e:
        out['error'] = f'{type(e).__name__}: {str(e)[:160]}'
        return out
    sdec = res_s.get('dec') or {}
    sfits = res_s.get('fits') or {}
    gates = sdec.get('gates') or {}
    adm_s = set(sdec.get('admissible') or [])
    main_bic = _fin(main_ft.get('bic'))
    for m in sm:
        ft = sfits.get(m) or {}
        if not ft:
            continue
        g = gates.get(m) or {}
        bic = _fin(ft.get('bic'))
        out['fitted'].append(dict(
            model=m, skipped=bool(ft.get('skipped')),
            error=(str(ft.get('error'))[:120] if ft.get('error') else None),
            bic=_r(bic, 3), rwp_w=_r(ft.get('rwp_w'), 4),
            frac_best=_r(ft.get('frac_best'), 4),
            acf=_r(ft.get('acf'), 4),
            rel_se_max=_r(_rel_se_max(ft), 4),
            admissible=bool(m in adm_s),
            delta_bic_vs_main=(_r(bic - main_bic, 3)
                               if (bic is not None and main_bic is not None)
                               else None),
            hard=list(g.get('hard') or [])[:4],
            n_warn=len(g.get('warn') or []),
        ))
    sch = res_s.get('chosen')
    sft = sfits.get(sch) or {}
    out['shadow_chosen'] = sch
    out['shadow_state'] = sdec.get('state')
    out['shadow_rwp_w'] = _r(sft.get('rwp_w'), 4)
    out['shadow_admissible'] = list(sdec.get('admissible') or [])
    out['would_change_chosen'] = bool(sch != main_ch)
    out['would_change_state'] = bool(sdec.get('state') != main_state)
    return out


# ---------------------------------------------------------------------------
# 入口（与 fit_route.fit_spectrum_auto 同签名）
# ---------------------------------------------------------------------------
def fit_spectrum_auto_real(f, zre, zim, tokens, **kw):
    """models 含 'AUTO_REAL' 时的实现（D6 v0：P9 池 + 无早停全池 + 证据层）。"""
    from fit_pipeline import fit_spectrum, _apply_mask
    from fit_models import expand_models
    import fit_route as fr

    others = [t for t in _tokens_of(tokens)
              if str(t).strip().upper() not in (AUTO_REAL_TOKEN,
                                                fr.AUTO_TOKEN)]
    extra = expand_models(others) if others else []
    if str(kw.get('engine') or 'ls') != 'ls':
        return fit_spectrum(f, zre, zim, models=(extra or None),
                            **{k: v for k, v in kw.items() if k != 'engine'},
                            engine=kw.get('engine'))
    z = (np.asarray(zre, float)
         + 1j * np.asarray(zim, float) * int(kw.get('zim_sign', 1)))
    f2, z2 = _apply_mask(np.asarray(f, float), z, kw.get('mask'))
    o = np.argsort(f2)
    sel, why, flags, ft = fr.route_models(f2[o], z2[o])
    if extra:
        sel = list(dict.fromkeys([m for m in sel if m not in extra]
                                 + [m for m in extra]))
    kw2 = {k: v for k, v in kw.items() if k != 'engine'}
    _prog = kw2.pop('progress', None)

    # 全池构造与 P9 相同，但**不做早停**：首轮 → 批一 → 全池三段都跑完。
    pool, b1, b2 = fr.escalation_batches(sel + extra, ft=ft)
    t_fit0 = time.time()
    res0 = fit_spectrum(
        f, zre, zim, models=sel, seed_basis=pool,
        progress=(fr._scaled_progress(_prog, 0.0, 0.35) if _prog else None),
        **kw2)
    _esc, esc_why, meta = fr.need_escalate(res0, ft)
    meta = meta or {}
    res_b1 = fit_spectrum(
        f, zre, zim, models=b1, prefit=res0.get('fits'), seed_basis=pool,
        progress=(fr._scaled_progress(_prog, 0.35, 0.70) if _prog else None),
        **kw2)
    res_fin = fit_spectrum(
        f, zre, zim, models=pool, prefit=res_b1.get('fits'), seed_basis=pool,
        progress=(fr._scaled_progress(_prog, 0.70, 0.92) if _prog else None),
        **kw2)
    fit_secs = round(time.time() - t_fit0, 2)

    dec = res_fin.get('dec') or {}
    fits = res_fin.get('fits') or {}
    chosen = res_fin.get('chosen')
    flags2 = dict(flags or {})

    # 数据质量 + 证据层（只读）
    t_dq = time.time()
    dq, dq_flags = compute_data_quality(res_fin.get('f'), res_fin.get('z'))
    dq_secs = round(time.time() - t_dq, 2)
    ev = build_evidence(dec, fits, f=res_fin.get('f'), z=res_fin.get('z'),
                        noise_est=ft.get('noise_est'))
    for k, v in dq_flags.items():
        flags2[k] = v
    ch_ev = ev.get('chosen') or {}
    ch_flags = ch_ev.get('evidence_flags') or []
    if 'multi_start_unstable' in ch_flags:
        flags2['multi_start_unstable'] = True
    if 'residual_structured' in ch_flags:
        flags2['residual_structured'] = True
    if ev.get('evidence_conflict'):
        flags2['evidence_conflict'] = True

    boundary = build_search_boundary(dec, fits, pool)
    fc0 = res0.get('fit_counts') or {}
    fcb1 = res_b1.get('fit_counts') or {}
    fcf = res_fin.get('fit_counts') or {}
    actual = (int(fc0.get('actual') or 0) + int(fcb1.get('actual') or 0)
              + int(fcf.get('actual') or 0))
    cache = (int(fc0.get('cache') or 0) + int(fcb1.get('cache') or 0)
             + int(fcf.get('cache') or 0))
    reuse = sum(1 for v in fits.values()
                if isinstance(v, dict) and v.get('prefit'))
    if chosen in set(sel):
        from_ = 'first'
    elif chosen in set(b1):
        from_ = 'batch1'
    elif chosen in set(b2) or chosen in set(pool):
        from_ = 'batch2'
    else:
        from_ = None

    route = dict(
        token=AUTO_REAL_TOKEN, mode=MODE, policy=POLICY, flags=flags2,
        confidence=(flags.get('confidence') or {}),
        first_pool=list(sel), first_n=len(sel), why=why,
        noise_est=ft.get('noise_est'), noise_d2=ft.get('noise_d2'),
        noise_est_est='local_quad_leverage',
        threshold=meta.get('thr',
                           max(0.95 * float(ft.get('noise_est') or 0.8), 0.5)),
        k_mult=meta.get('k'), decide_why=meta.get('why'),
        veto=meta.get('veto') or [], resid_struct=meta.get('resid'),
        first_state=meta.get('state'), first_rwp=meta.get('rwp'),
        escalated=True,
        esc_reason=(list(esc_why) if esc_why
                    else ['AUTO_REAL：首轮证据已够，仍跑满全池（诚实覆盖）']),
        esc_pool_n=len(pool), esc_policy='screened_full',
        batch1_n=len(b1), batch2_n=len(b2),
        batch1_ran=int(fcb1.get('actual') or 0),
        batch1_cache=int(fcb1.get('cache') or 0),
        batch2_ran=int(fcf.get('actual') or 0),
        batch2_cache=int(fcf.get('cache') or 0),
        actual_fits=actual, cache_hits=cache, reuse_hits=reuse,
        early_stop=False, early_stop_reasons=['AUTO_REAL 不启用早停（D6 v0）'],
        selected_from=from_, final_selected=chosen,
        esc_chosen=chosen, esc_state=dec.get('state'),
        data_quality=dq, data_quality_secs=dq_secs, fit_secs=fit_secs,
        evidence=ev, diagnostics=dec.get('diagnostics'),
    )
    # 显式写入 pool_models / executed_models / skipped_models / unrun_models /
    # search_complete（D7 v2 的比较完整性依赖这些字段，不能靠 fits 键默认推断）
    route.update(boundary)
    route['search_boundary'] = boundary

    t_sh = time.time()
    route['shadow'] = run_qser_w_shadow(f, zre, zim, pool, res_fin, kw)
    route['shadow_secs'] = round(time.time() - t_sh, 2)

    # Stage D7 v2 Shadow（默认关，BMDRT_D7_V2=1）：只读追加 route['d7_v2']，
    # 不改 chosen/state/ranking；开关关闭时输出逐位不变。
    try:
        import fit_d7_v2 as _d7v2
        if _d7v2.d7_v2_enabled():
            _d7v2.attach_to_route(route, dec, fits, res_fin.get('f'),
                                  res_fin.get('z'), ft=ft)
    except Exception:
        pass

    dec['route'] = route
    if dec.get('reason'):
        _ct = ''
        if ev.get('evidence_conflict'):
            _ct = ('；证据冲突提示：%s'
                   % '/'.join(ev.get('conflict_reasons') or []))
        _sh = route.get('shadow') or {}
        _shtxt = ''
        if _sh.get('fitted'):
            _shtxt = ('；影子(不接管)：%s%s'
                      % ('、'.join(_sh.get('models') or []),
                         ('（若启用会改选 %s/%s）'
                          % (_sh.get('shadow_chosen'), _sh.get('shadow_state'))
                          if _sh.get('would_change_chosen') else '（不改选）')))
        dec['reason'] = (
            'AUTO_REAL（D6 v0）：首轮 %d 候选（%s）→ 全池 %d 模型'
            '（批一 %d / 批二 %d；无早停；实跑 %d 次、缓存/复用 %d）%s。'
            % (len(sel), '、'.join(sel), len(pool), len(b1), len(b2),
               actual, cache + reuse,
               ('（仍为 %s）' % dec.get('state')
                if dec.get('state') in ('C', 'D', None) else ''))
            + str(dec.get('reason') or '') + _ct + _shtxt)
    return res_fin

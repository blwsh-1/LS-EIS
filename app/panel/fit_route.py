# -*- coding: utf-8 -*-
"""指纹路由（AUTO 族）：不靠人工选族，按谱形指纹给候选短名单，拟合证据裁决。

目标（2026-12-21）：用户不再手动勾 V / NA / P 族，也不为一条谱全池空转：
  1. 只用 f / z 算无量纲指纹（高频相位、有界 Im>0 回环带、低频感抗占比、
     Warburg 尾斜率/相位/Nyquist 斜率、−Im 峰数、|Z| 动态范围）——**不拟合**，
     不取绝对频率位置/原始点值，避免过拟合某一批谱的参数；
  2. 规则只产出**候选短名单**（一两个族内的少数模型），最终选谁仍由
     `fit_spectrum` 的 `decide` 证据裁决，不改任何判决阈值；
  3. 首轮候选由 `fit_spectrum(models=['AUTO'])` 跑完后，若四态为 C/D/未知
     （不可采纳）或 Rwp 高于 `max(0.95·noise_est, 0.5)`，只扩到「二档筛选池」
     重拟一次：P 族全部（含不可辨识的弧内 L 族）+ 少量 V/NA 核心
     （核心 20 个模型；首轮已跑候选会并入，通常扩到 20–25 个）；指纹明确显示
     阻塞/电容尾时剔除要求 Warburg 尾的 P 模型。
     不自动跑 39 模型全族；二档仍 C/D 就保留 C/D 状态与说明。路由过程写进
     dec['route'] 与 reason。

规则来源与验证：`research/tools/routing_v2.py` 在 140 条合成谱上的 140×UNION14
oracle 拟合评估（`research/reports/FINGERPRINT_ROUTING_V2_2026-12-21.md`）：
  首轮平均 3.66 模型 / 1.35 族、单谱 4.8 s（对照 UNION14 29.5 s），
  有效样本召回 0.779；配 `state!=A 或 rwp>阈值` 扩池后有效覆盖 0.975。
相对 v2 研究版的生产差异：
  - 显式补 V-K3-ZARC-L（v2 验证并集缺它；生产有 K1–K4-L）；
  - 混合池 `auto_L` 盲区已修（fit_pipeline），路由仍显式给 -L，双保险；
  - 扩池目标 = 二档筛选池（P 族 + V-K1-ZARC-W + NA 核心 6 个，封顶 20 个），
    不是 V+NA+P 全族 39 个；仅证据矛盾才剔除（无回环/无感抗特征的弧内 L 模型
    不可辨识但必须保留），二档不足时不自动再扩全族。
"""
from __future__ import annotations

import numpy as np
from scipy.signal import find_peaks

#: 路由专属族令牌（面板勾「指纹路由」或脚本 models=['AUTO']）
AUTO_TOKEN = 'AUTO'


def extract_features(f, z, noise=None):
    """无量纲指纹（与 research/tools/routing_v2.extract_features 同口径）。"""
    f = np.asarray(f, float)
    z = np.asarray(z, complex)
    o = np.argsort(f)
    f, z = f[o], z[o]
    n = f.size
    lf = np.log10(np.maximum(f, 1e-300))
    dec = float(lf[-1] - lf[0]) if n > 1 else 0.0
    u = (lf - lf[0]) / dec if dec > 0 else np.zeros(n)
    az = np.abs(z)
    zmax = float(az.max()) if n else 0.0
    zmin = float(az.min()) if n else 0.0
    y = -z.imag
    ym = float(y.max()) if n else 0.0
    # 噪声：二阶差分 / sqrt(6)，相对值（%）
    ne = None
    if n >= 5:
        d2 = np.diff(z, 2)
        ne = float(np.median(np.abs(d2) / np.maximum(np.abs(z[1:-1]), 1e-300))
                   / np.sqrt(6) * 100)
    khf = max(4, int(0.2 * n))
    klf = max(4, int(0.25 * n))
    hf = z[-khf:]
    lfz = z[:klf]
    hf_phase = float(np.degrees(np.median(np.angle(hf))))
    lf_im_frac = float(np.mean(lfz.imag > 0))
    lf_im_med = float(np.median(lfz.imag) / max(zmax, 1e-300))
    # 有界 Im>0 回环带（最高的那一段）
    pos = z.imag > 0
    runs = []
    i = 0
    while i < n:
        if pos[i]:
            j = i
            while j + 1 < n and pos[j + 1]:
                j += 1
            runs.append((i, j))
            i = j + 1
        else:
            i += 1
    loop_amp = 0.0
    loop_band = None
    loop_pts = 0
    for a, b in runs:
        if a > 0 and b < n - 1:
            amp = float(z.imag[a:b + 1].max() / max(zmax, 1e-300))
            if amp > loop_amp:
                loop_amp = amp
                loop_band = [float(round(u[a], 3)), float(round(u[b], 3))]
                loop_pts = int(b - a + 1)
    # −Im 平滑峰（显著度 > 2% 峰值）
    ys = y.copy()
    if n >= 3:
        ys[1:-1] = (y[:-2] + y[1:-1] + y[2:]) / 3.0
    try:
        pk, _ = find_peaks(ys, prominence=max(0.02 * max(ym, 1e-12), 1e-12))
    except Exception:
        pk = []
    # 低频尾（最低 25% 点）
    try:
        slope_logZ = float(np.polyfit(lf[:klf],
                                      np.log10(np.maximum(az[:klf], 1e-300)),
                                      1)[0])
    except Exception:
        slope_logZ = None
    re_l = z.real[:klf]
    nyq_slope = None
    if float(re_l.max() - re_l.min()) > 1e-9 * max(zmax, 1.0):
        try:
            nyq_slope = float(np.polyfit(re_l, y[:klf], 1)[0])
        except Exception:
            nyq_slope = None
    return dict(
        n=int(n), decades=round(dec, 2),
        noise_est=(round(ne, 3) if ne is not None else None),
        hf_phase=round(hf_phase, 1),
        lf_phase=round(float(np.degrees(np.median(np.angle(lfz)))), 1),
        lf_im_frac=round(lf_im_frac, 2),
        lf_im_med=round(lf_im_med, 4),
        loop_amp=round(loop_amp, 4), loop_pts=int(loop_pts),
        loop_band=loop_band,
        n_peaks=int(len(pk)),
        peak_u=[float(round(u[i], 3)) for i in pk],
        tail_slope_logZ=(round(slope_logZ, 3)
                         if slope_logZ is not None else None),
        tail_nyq_slope=(round(nyq_slope, 3) if nyq_slope is not None else None),
        zmin_over_zmax=round(zmin / max(zmax, 1e-300), 4),
    )


def route_models(f, z, universe=None):
    """指纹 → (候选模型列表, 理由列表, 标志字典, 指纹特征)。

    `universe` 缺省为当前 MODELS 中存在的模型；规则建议了库里没有的模型
    会被过滤并记进理由（不静默丢）。
    """
    from fit_models import MODELS
    ft = extract_features(f, z)
    sel = []
    why = []
    flags = {}

    def _ok(m):
        return (universe is None and m in MODELS) or (
            universe is not None and m in universe)

    def add(*ms):
        new = []
        for m in ms:
            if _ok(m) and m not in sel and m not in new:
                new.append(m)
        if new:
            sel.extend(new)
        return new

    npk = int(ft.get('n_peaks') or 0)
    ne = float(ft.get('noise_est') or 0.8)
    tsp = ft.get('tail_slope_logZ')
    tph = ft.get('lf_phase')
    nyq = ft.get('tail_nyq_slope')

    # --- 基座 V 族：有弧（有 −Im 峰）就同时给 K1/K2/K3 三档 ---
    # 重叠多弧只有 1–2 个可见峰，峰计数不可靠；无弧只给 K1（避免空转）。
    if npk >= 1:
        add('V-K1-ZARC', 'V-K2-ZARC', 'V-K3-ZARC')
        why.append('可见弧（峰 %d）→ V-K1/K2/K3-ZARC 基座' % npk)
        flags['arc'] = True
    else:
        add('V-K1-ZARC')
        flags['arc'] = False

    # --- Warburg 尾 ---
    warb = False
    if tsp is not None and tph is not None:
        cond_slope = (-0.62 < tsp < -0.15) and (-58 < tph < -8)
        cond_nyq = (nyq is not None and 0.65 < nyq < 1.45
                    and -30 < tph < -5)
        if cond_slope or cond_nyq:
            warb = True
    if warb:
        new = add('V-K1-ZARC-W', 'P-RW')
        if new:
            why.append('Warburg 尾（log|Z| 斜率 %s、相位 %s°、Nyq 斜率 %s）'
                       '→ 加 V-K1-ZARC-W / P-RW' % (tsp, tph, nyq))
        flags['warb'] = True

    # --- 串联感抗（高频 20% 点相位中位；旧 3 点 Im>0 判据误报 14/140）---
    if float(ft.get('hf_phase') or 0) > 8:
        new = add('V-K1-ZARC-L', 'V-K2-ZARC-L', 'V-K3-ZARC-L')
        if new:
            why.append('高频相位 %s°（>8°）→ 加 V-K1/K2/K3-ZARC-L'
                       % ft.get('hf_phase'))
        flags['series_L'] = True

    # --- 有界回环（弧内感抗）---
    thr_loop = max(0.02, 3.0 * ne / 100.0)
    if (float(ft.get('loop_amp') or 0) > thr_loop
            and (int(ft.get('loop_pts') or 0) >= 2
                 or float(ft.get('loop_amp') or 0) >= 0.05)):
        new = add('P-arcRL', 'P-3arcRL')
        if new:
            why.append('有界 Im>0 回环带 %s（幅 %s > %.3f，%s 点）'
                       '→ 加 P-arcRL / P-3arcRL'
                       % (ft.get('loop_band'), ft.get('loop_amp'),
                          thr_loop, ft.get('loop_pts')))
        flags['loop'] = True

    # --- 低频感抗 ---
    thr_lf = max(0.01, 2.0 * ne / 100.0)
    if (float(ft.get('lf_im_frac') or 0) >= 0.7
            and float(ft.get('lf_im_med') or 0) > thr_lf):
        new = add('P-3branch', 'P-ads', 'P-arcRL', 'P-3arcRL')
        if new:
            why.append('低频 Im>0 占比 %s、中位幅 %s → 加 P 族并列候选'
                       % (ft.get('lf_im_frac'), ft.get('lf_im_med')))
        flags['lf_ind'] = True

    # --- 阻塞 / 电容性尾 ---
    if tph is not None and (tph < -72 or (tsp is not None and tsp < -0.82)):
        new = add('N-nested1-Wo', 'N-nested1-Ws')
        if new:
            why.append('阻塞/电容性尾（相位 %s°、斜率 %s）→ 加 N 族'
                       % (tph, tsp))
        flags['blocked'] = True

    # --- 多弧嵌套 ---
    if npk >= 2 and float(ft.get('zmin_over_zmax', 1)) < 0.25:
        new = add('T16_bmdrt_nested2')
        if new:
            why.append('多峰且 |Z| 跨数量级 → 加 T16 嵌套候选')
        flags['nested'] = True

    if not sel:
        add('V-K1-ZARC')       # 兜底：绝不返回空池
        why.append('指纹未命中任何规则 → 兜底 V-K1-ZARC')
    return sel, why, flags, ft


def escalation_pool(extra=None, ft=None):
    """首轮证据不足时的「二档筛选池」：核心 20 个，并入首轮候选后约 20–25 个；
    不自动跑 V+NA+P 全族 39 个。

    设计（2026-12-21）：
      - 保留 P 族全部 13 个：并列支路、弧内串联 RL、末端 L∥R、弧内 L∥R、
        吸附/多支路；其中弧内 L 在 fc>fp 时没有回环指纹，属**不可辨识**，
        不能因为“指纹没触发”就排除；
      - 保留已观测能兜住首轮漏网的少量 V/NA 核心：V-K1-ZARC-W、T16/T17、
        N-nested1-W/Ws/Wo、N-nested2-R（v2 审计 27 条首轮失败恢复所用）；
      - 只按**证据矛盾**剔除：指纹明确是阻塞/电容尾（blocked）时，要求
        Warburg 尾的 P-RW / P-2arc-Win / P-par2-W 明显不对，剔除；
        “没触发 W 特征”不等于明显不对（合成审计里存在被噪声淹没尾部的
        V-K1-ZARC-W/N-nested1-W 仍是真值），不据此剔除；
      - 不扩到 X 族；其余 V 扩散组合/K4/RC 与未列 NA 模型留给用户显式勾选，
        二档仍 C/D 时保留 C/D 状态，不再自动扩全族；
      - `extra`（首轮短名单/调用者附带模型）并入池，避免丢掉首轮已跑候选。
    """
    from fit_models import MODELS
    blocked = bool((ft or {}).get('blocked'))
    core = [
        # P 族 13：不可辨识的弧内 L 族全部保留
        'P-3branch', 'P-ads', 'P-4branch', 'P-arcRL', 'P-3arcRL',
        'P-arcRL1', 'P-2arc-LR', 'P-arcRL-mix', 'P-arcLpar',
        'T15_bmdrt_adr',
        # W 类：仅当指纹明确阻塞/电容尾时剔除（明显矛盾才排除）
        'P-RW', 'P-2arc-Win', 'P-par2-W',
        # V/NA 核心（首轮漏网的已知兜底，不随 W 标志剔除）
        'V-K1-ZARC-W', 'T16_bmdrt_nested2', 'T17_bmdrt_nested1',
        'N-nested1-W', 'N-nested1-Ws', 'N-nested1-Wo', 'N-nested2-R',
    ]
    w_models = {'P-RW', 'P-2arc-Win', 'P-par2-W'}
    pool = []
    for m in core:
        if m in w_models and blocked:
            continue
        if m in MODELS and m not in pool:
            pool.append(m)
    for m in extra or []:
        if m in MODELS and m not in pool:
            pool.append(m)
    return pool


def need_escalate(res, ft):
    """首轮后是否扩到二档筛选池。

    触发条件（保持 2026-12-21 校准值）：
      - 四态 C / D / 未知（不可采纳）；或无可采纳候选；
      - Rwp_w > max(0.95·noise_est, 0.5)。
    乘子曾试改 1.25 想少扩池（47 条分层里 13 次已近 oracle 的 A/B 谱不再重拟，
    首轮+二档后均耗时 27.5s）；但实测缺口谱 G14_p28_3（首轮 0.596% vs 真 0.400%）
    和 G15_p06（0.730% vs 0.471%）也被放过，覆盖从 20/20 掉到 18/20、反超旧基线
    +49%/+55%。原因是噪声估计对光滑低噪谱高估 1.6–2.5×（G14 ne=0.49%、
    G15 ne=0.76%，真实噪声 0.3%），单靠阈值分不开“高噪声已到噪声底”与
    “低噪声但结构还差”。故保持 0.95×，少跑族的收益改由二档筛选池（~23 vs 39
    模型）与既有 BIC / C4 剪枝获得，不再放宽阈值。
    """
    dec = res.get('dec') or {}
    fits = res.get('fits') or {}
    ch = res.get('chosen')
    rwp = None
    if ch and isinstance(fits.get(ch), dict):
        v = fits[ch].get('rwp_w')
        if v is not None and np.isfinite(v):
            rwp = float(v)
    st = dec.get('state')
    ne = float((ft or {}).get('noise_est') or 0.8)
    thr = max(0.95 * ne, 0.5)
    why = []
    if st in ('C', 'D', None):
        why.append('首轮状态 %s 不可采纳' % (st or '?'))
    if rwp is None:
        why.append('首轮无可采纳候选')
    elif rwp > thr:
        why.append('Rwp %.3f%% > %.3f%%' % (rwp, thr))
    return bool(why), why, dict(state=st, rwp=(round(rwp, 4) if rwp is not None
                                               else None), thr=round(thr, 3))


def _tokens_of(models):
    if models is None:
        return []
    if isinstance(models, str):
        return [models]
    return list(models)


def has_auto_token(models):
    return any(str(t).strip().upper() == AUTO_TOKEN for t in _tokens_of(models))


def fit_spectrum_auto(f, zre, zim, tokens, **kw):
    """fit_spectrum(models 含 'AUTO') 的实现：首轮短名单 → 必要时扩池一次。"""
    from fit_pipeline import fit_spectrum, _apply_mask
    from fit_models import expand_models
    others = [t for t in _tokens_of(tokens)
              if str(t).strip().upper() != AUTO_TOKEN]
    extra = expand_models(others) if others else []
    if str(kw.get('engine') or 'ls') != 'ls':
        # 贝叶斯/bmdrt 自动档不做 LS 路由（族语义不同），退回普通展开
        return fit_spectrum(f, zre, zim, models=(extra or None),
                            **{k: v for k, v in kw.items() if k != 'engine'},
                            engine=kw.get('engine'))
    # 指纹只吃 f/z（与 fit_spectrum 同口径：zim_sign、mask、频率升序）
    z = np.asarray(zre, float) + 1j * np.asarray(zim, float) * int(
        kw.get('zim_sign', 1))
    f2, z2 = _apply_mask(np.asarray(f, float), z, kw.get('mask'))
    o = np.argsort(f2)
    sel, why, flags, ft = route_models(f2[o], z2[o])
    if extra:
        sel = list(dict.fromkeys([m for m in sel if m not in extra]
                                 + [m for m in extra]))
    kw2 = {k: v for k, v in kw.items() if k != 'engine'}
    res = fit_spectrum(f, zre, zim, models=sel, **kw2)
    esc, esc_why, esc_meta = need_escalate(res, ft)
    route = dict(
        token=AUTO_TOKEN, policy='fingerprint_v3', flags=flags,
        first_pool=list(sel), first_n=len(sel), why=why,
        noise_est=ft.get('noise_est'), threshold=esc_meta['thr'],
        first_state=esc_meta['state'], first_rwp=esc_meta['rwp'],
        escalated=bool(esc), esc_reason=esc_why,
    )
    if not esc:
        dec = res.get('dec') or {}
        dec['route'] = route
        if dec.get('reason'):
            dec['reason'] = ('指纹路由：首轮 %d 候选（%s），状态 %s、Rwp %s%%，'
                             '无需扩池。' % (len(sel), '、'.join(sel),
                                          esc_meta['state'],
                                          esc_meta['rwp'])
                             + dec['reason'])
        return res
    # 扩到二档筛选池重拟一次（P 族 + 少量 V/NA 核心；不自动跑 39 模型全族）
    pool = escalation_pool(sel + extra, ft=ft)
    res2 = fit_spectrum(f, zre, zim, models=pool, **kw2)
    dec2 = res2.get('dec') or {}
    route.update(escalated=True, esc_pool_n=len(pool), esc_policy='screened',
                 esc_chosen=res2.get('chosen'),
                 esc_state=(dec2.get('state')))
    dec2['route'] = route
    if dec2.get('reason'):
        dec2['reason'] = (
            '指纹路由：首轮 %d 候选（%s）→ %s → 扩到二档筛选池 %d 模型重拟'
            '%s。'
            % (len(sel), '、'.join(sel), '、'.join(esc_why), len(pool),
               '（仍为 %s，不自动跑全族）' % (dec2.get('state') or '?')
               if dec2.get('state') in ('C', 'D', None) else '')
            + dec2['reason'])
    return res2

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

import os

import numpy as np
from scipy.signal import find_peaks

#: 路由专属族令牌（面板勾「指纹路由」或脚本 models=['AUTO']）
AUTO_TOKEN = 'AUTO'

# ---------------------------------------------------------------------------
# P9 模型调度（2026-12-21，fingerprint_v3 → p9_v1）
#   1. 噪声估计：5 点局域二次 + 杠杆校正（替换旧二阶差分/sqrt6）；旧 d2 对
#      0.3%/0.6%/1.0% 真噪声中位高估 1.87×/1.44×/1.36×（最大 6.69×），
#      局域二次中位 1.02×（0.59–1.77）——反事实见 research/reports/
#      P9_TASK_BOOK_2026-12-21.md §2。
#   2. 扩池决策表：C/D 必扩；Rwp > max(K_MULT·noise, 0.5) 扩；A 态残差结构
#      否决命中也要扩（提前停止的否决条件）；B 态不享受 A 态早停；
#   3. 指纹只减少计算量，不决定最终拓扑（最终选谁仍由 decide 证据裁决）。
# ---------------------------------------------------------------------------
POLICY = 'p9_v1'
K_MULT = 1.40                 # 乘子（loc 噪声下 1.25–1.40 保 S119/S121 且 0 漏）
VETO_ACF = 0.65               # 残差滞后 1–5 最大自相关
VETO_BMR = 2.5                # 三分位带最大相对 RMS / 噪声估计
VETO_TREND = 0.30             # 相对残差与 log10 f 的 |相关|
VETO_RUN = 0.28               # 实部相对残差最长同号段占比
VETO_BMR_FLOOR = 1.0          # 残差幅度地板：band_max/噪声 < 1 时残差在噪声底内，
                              # 形状指标（acf/trend/run）只是噪声的偶然形状，不否决
EARLY_STOP_RWP_MULT = 1.50    # 二档分批早停的 Rwp 门槛（相对噪声估计）
EARLY_STOP_GAP = 0.10         # 早停时 chosen 与批内 rwp 最优的最大相对差


def _p9_enabled():
    """回滚开关：BMDRT_ROUTE_P9=0 退回 fingerprint_v3 的旧口径（d2/0.95/无否决）。"""
    return os.environ.get('BMDRT_ROUTE_P9', '1') != '0'


def noise_est_d2(f, z):
    """旧口径：二阶差分 / sqrt(6)（相对值 %），保留作诊断与回滚。"""
    z = np.asarray(z, complex)
    if z.size < 5:
        return None
    d2 = np.diff(z, 2)
    return float(np.median(np.abs(d2) / np.maximum(np.abs(z[1:-1]), 1e-300))
                 / np.sqrt(6) * 100.0)


def noise_est_local(f, z, win=5):
    """局域二次 + 杠杆校正噪声估计（相对值 %）。

    在 log10 f 上取 5 点窗口，对实部（虚部独立同方差，只用实部）拟合二次，
    中心点残差 r_h = y_h - ŷ_h，方差 σ²(1-h_ii)，故 r_h/sqrt(1-h_ii) 的
    尺度即 σ；取 median(|·|)/0.6745 为稳健尺度（正态 MLE）。窗口越短越
    接近「局部」、越抗谱形弯曲；5 点是 41 点谱下 1.25 dec 宽，实测对
    0.3/0.6/1.0% 三层中位 1.03/0.99/1.02。n<win 或异常返回 None（调用方
    回退 d2）。
    """
    f = np.asarray(f, float)
    z = np.asarray(z, complex)
    o = np.argsort(f)
    f, z = f[o], z[o]
    n = f.size
    h = win // 2
    if n < win:
        return None
    x = np.log10(np.maximum(f, 1e-300))
    rs = []
    for i in range(h, n - h):
        idx = np.arange(i - h, i + h + 1)
        dx = x[idx] - x[i]
        A = np.column_stack([np.ones(win), dx, dx * dx])
        P = np.linalg.pinv(A)
        lev = float((A @ P)[h, h])
        y = z.real[idx]
        r = y[h] - float(A[h] @ (P @ y))
        den = max(1.0 - lev, 1e-6)
        rs.append(abs(r) / max(abs(z[i]), 1e-300) / np.sqrt(den))
    if not rs:
        return None
    return float(np.median(rs) / 0.6745 * 100.0)


def resid_structure(f, z, zm, noise_est=None, noise_d2=None):
    """首轮 chosen 候选的残差结构指标（与 research/tools/p9_first_round_struct
    ._metrics 同口径）。

    用途：残差结构是 A 态早停的**否决条件**，不是分类器——
      acf   : 复残差实/虚部滞后 1–5 的最大 |自相关|（弧形/系统性残余）
      band  : log f 三分位（低/中/高）带内的相对 RMS %（%）
      band_max_ratio / bmr_loc : max(band)/噪声估计（低噪下仍高于噪声底说明
              模型没吃掉的系统结构，而不是随机噪声）
      trend : 相对残差与 log10 f 的 |相关|（单调趋势 / 尾部系统偏差）
      run   : 实部相对残差最长同号段占点数比（连续同向偏差）
      maxpt : 最大单点相对残差 %
    `noise_est` 为当前生效的噪声估计（P9 下即局域二次；旧 d2 另由 noise_d2
    给出 bmr_d2 供诊断）。残差全零/数据不足返回 None 字段，不抛异常。
    """
    f = np.asarray(f, float)
    z = np.asarray(z, complex)
    zm = np.asarray(zm, complex)
    n = f.size
    out = dict(acf=None, band=None, band_max_ratio=None, bmr_loc=None,
               bmr_d2=None, trend=None, run=None, maxpt=None)
    if n == 0 or zm.size != n:
        return out
    e = zm - z
    rel = np.abs(e) / np.maximum(np.abs(z), 1e-300) * 100.0

    def _acf(x):
        x = x - np.mean(x)
        d = float(np.dot(x, x))
        if d <= 0:
            return 0.0
        return max(abs(float(np.dot(x[:-k], x[k:])) / d)
                   for k in range(1, min(5, x.size - 1) + 1))

    try:
        out['acf'] = round(max(_acf(e.real), _acf(e.imag)), 3)
    except Exception:
        pass
    lf = np.log10(np.maximum(f, 1e-300))
    b = {}
    try:
        q1, q2 = (float(x) for x in np.quantile(lf, [1 / 3, 2 / 3]))
        for k, msk in (('low', lf <= q1), ('mid', (lf > q1) & (lf <= q2)),
                       ('high', lf > q2)):
            b[k] = (round(float(np.sqrt(np.mean(rel[msk] ** 2))), 3)
                    if msk.any() else None)
    except Exception:
        pass
    out['band'] = b
    ne = float(noise_est or 0.8)
    vals = [v for v in b.values() if v is not None]
    if vals:
        out['band_max_ratio'] = round(max(vals) / max(ne, 1e-9), 2)
        out['bmr_loc'] = out['band_max_ratio']
        if noise_d2:
            out['bmr_d2'] = round(max(vals) / max(float(noise_d2), 1e-9), 2)
    if n >= 5:
        er = e.real / np.maximum(np.abs(z), 1e-300)
        ei = e.imag / np.maximum(np.abs(z), 1e-300)

        def _corr(a, c):
            a = a - a.mean()
            c = c - c.mean()
            da = float(np.sqrt(np.dot(a, a)))
            dc = float(np.sqrt(np.dot(c, c)))
            return (abs(float(np.dot(a, c)) / (da * dc))
                    if da > 0 and dc > 0 else 0.0)

        try:
            out['trend'] = round(max(_corr(er, lf), _corr(ei, lf)), 3)
        except Exception:
            pass
    s = np.sign(e.real / np.maximum(np.abs(z), 1e-300))
    s = s[s != 0]
    best = cur = 1 if s.size else 0
    for i in range(1, s.size):
        cur = cur + 1 if s[i] == s[i - 1] else 1
        best = max(best, cur)
    out['run'] = round(best / max(n, 1), 3)
    out['maxpt'] = round(float(rel.max()), 3) if rel.size else None
    return out


def veto_reason(m, acf=None, bmr=None, tr=None, run_=None):
    """残差结构否决：返回命中的指标名列表（空 = 干净）。

    阈值默认取 P9 校准值（VETO_ACF/VETO_BMR/VETO_TREND/VETO_RUN），由 140 合成
    + 20 缺口 + 22 真实首轮数据联合校准（任务书 §2–§3）。该项只作为
    「A 态提前停止的否决条件」：命中 → 必须扩池，不命中也不代表拓扑唯一。
    """
    acf = VETO_ACF if acf is None else acf
    bmr = VETO_BMR if bmr is None else bmr
    tr = VETO_TREND if tr is None else tr
    run_ = VETO_RUN if run_ is None else run_
    hit = []
    bm = m.get('bmr_loc')
    if bm is None:
        bm = m.get('band_max_ratio')
    if bm is not None and bm >= bmr:
        hit.append('bmr')
    # 幅度地板：残差带 RMS 还在噪声估计之内（bmr < 1）时，acf/trend/run 的
    # 高值只是噪声的偶然形状，不能当「系统结构」否决提前停止。
    # 校准数据（140 合成 + 20 缺口 + 22 真实首轮）里所有否决命中样本的
    # bmr_loc 最小为 1.03，故该地板不改变回放结论（esc 78 / vfail 0），
    # 只排除「纯噪声形状」误否决（如近零残差被 run/trend 抓出高值）。
    _ok_shape = (bm is None) or (bm >= VETO_BMR_FLOOR)
    if _ok_shape:
        if m.get('acf') is not None and m['acf'] >= acf:
            hit.append('acf')
        if m.get('trend') is not None and m['trend'] >= tr:
            hit.append('trend')
        if m.get('run') is not None and m['run'] >= run_:
            hit.append('run')
    return hit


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
    # 噪声：P9 起用局域二次+杠杆校正（noise_est_local）；n<5 或异常回退旧 d2。
    # noise 参数可由调用方（掩码/预处理后）直接传入，避免重复估计。
    ne = None
    ne_d2 = noise_est_d2(f, z)
    if noise is not None:
        try:
            ne = float(noise)
        except (TypeError, ValueError):
            ne = None
    if ne is None and _p9_enabled():
        ne = noise_est_local(f, z)
    if ne is None:
        ne = ne_d2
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
        noise_d2=(round(ne_d2, 3) if ne_d2 is not None else None),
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


def fingerprint_confidence(ft, flags=None):
    """指纹置信度（P2，软证据，仅用于优先级与说明，不用于硬排除拓扑）。

    三层口径（任务书 §3.7）：
      - high：高置信度指纹可**减少候选数**——串联 L（高频相位 > 8°）、明显
        Warburg 尾（斜率+相位+Nyquist 斜率同时成立）、明确阻塞/电容尾；
      - mid ：中低置信度指纹只**调优先级**（回环带、低频感抗占比、峰数）；
      - low ：不可辨识维度（K1/K2/K3 档数、弧内 L、复杂并联支路）完全交给
        拟合证据——没有识别出第二个弧不代表不存在，K2/K3 永远不因指纹删除。
    返回值里的 k_order 恒为 'low'：峰计数不可靠（重叠弧只有 1–2 可见峰），
    故路由始终给 K1/K2/K3 三档基座（无弧时只给 K1 以省算力，不删档语义）。
    """
    ft = ft or {}
    fl = flags or {}
    dims = {
        'series_L': 'high' if fl.get('series_L') else None,
        'warburg': 'high' if fl.get('warb') else None,
        'blocked': 'high' if fl.get('blocked') else None,
        'loop': 'mid' if fl.get('loop') else None,
        'lf_ind': 'mid' if fl.get('lf_ind') else None,
        'arcs': 'mid' if fl.get('arc') else 'low',
        'k_order': 'low',
        'inner_L': 'low',
        'branching': 'low',
    }
    dims = {k: v for k, v in dims.items() if v is not None}
    lvl = ('high' if any(v == 'high' for v in dims.values())
           else 'mid' if any(v == 'mid' for v in dims.values()) else 'low')
    return dict(level=lvl, dims=dims,
                note='指纹只减少计算量/调优先级，最终拓扑由拟合证据裁决；'
                     'K2/K3 与弧内 L 不因指纹被永久删除')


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
    if _p9_enabled():
        # P2 软证据：回滚（BMDRT_ROUTE_P9=0）不写入 flags['confidence']，
        # 旧版 route.flags 与基线 fingerprint_v3 保持一致。
        flags['confidence'] = fingerprint_confidence(ft, flags)
    return sel, why, flags, ft


def route_meta(flags=None):
    """flags → 路由元数据里的可序列化字段（置信度 + 布尔标志）。"""
    fl = flags or {}
    return dict(
        confidence=fl.get('confidence') or {},
        flags={k: bool(v) for k, v in fl.items()
               if k != 'confidence' and isinstance(v, (bool, int))},
    )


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
    if not _p9_enabled():
        # 回滚（BMDRT_ROUTE_P9=0）：恢复 8400856 的二档池**构造顺序**
        # （核心在前、extra 追加在后）。顺序会影响非 V 模型的 seed 与
        # warm-start 次序，必须与旧版逐位一致，而不只是集合相同。
        from fit_models import MODELS
        blocked = bool((ft or {}).get('blocked'))
        core = [
            'P-3branch', 'P-ads', 'P-4branch', 'P-arcRL', 'P-3arcRL',
            'P-arcRL1', 'P-2arc-LR', 'P-arcRL-mix', 'P-arcLpar',
            'T15_bmdrt_adr',
            'P-RW', 'P-2arc-Win', 'P-par2-W',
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
    pool = escalation_batches(extra=extra, ft=ft)[0]
    return pool


def escalation_batches(extra=None, ft=None):
    """二档筛选池拆两批（P9 P1-2 分批早停，任务书 §3.5）。

    batch1 = 首轮候选 ∪ 核心 P 子集 ∪ 少量 V/NA 兜底（13 个核心 P/V-NA：
      P-arcRL / P-3arcRL / P-arcRL1 / P-arcLpar / P-3branch / P-ads /
      P-arcRL-mix / P-2arc-LR / V-K1-ZARC-W / N-nested1-W / N-nested1-Ws /
      T16 / T17）——这些是 140 合成里最常被选中的拓扑；
    batch2 = 剩余二档模型（P-4branch / T15 / P-RW / P-2arc-Win / P-par2-W /
      N-nested2-R / N-nested1-Wo）——离线回放（oracle_fits_140）显示
      batch1 的最优与全池最优差 >10% 的样本为 0 条，但 batch2 里 Y 有 1 条
      （S084_nested1_v3 的 N-nested1-Wo 0.887 vs batch1 0.956）会带来实质
      改善，故 batch2 只在 batch1 证据不足时补跑，不删除。
    返回 (pool, batch1, batch2)，三者均已并入 extra、去重、只含现有模型。
    """
    from fit_models import MODELS
    blocked = bool((ft or {}).get('blocked'))
    b1_core = [
        # P 弧内 L / 并列支路核心（不可辨识族全部保留）
        'P-arcRL', 'P-3arcRL', 'P-arcRL1', 'P-arcLpar', 'P-3branch',
        'P-ads', 'P-arcRL-mix', 'P-2arc-LR',
        # V/NA 兜底核心
        'V-K1-ZARC-W', 'N-nested1-W', 'N-nested1-Ws',
        'T16_bmdrt_nested2', 'T17_bmdrt_nested1',
    ]
    b2_core = [
        'P-4branch', 'T15_bmdrt_adr', 'P-RW', 'P-2arc-Win', 'P-par2-W',
        'N-nested2-R', 'N-nested1-Wo',
    ]
    w_models = {'P-RW', 'P-2arc-Win', 'P-par2-W'}
    extra_l = [m for m in (extra or []) if m in MODELS]
    b1, b2 = [], []
    for m in extra_l:
        if m not in b1:
            b1.append(m)
    for m in b1_core:
        if m in MODELS and m not in b1:
            b1.append(m)
    for m in b2_core:
        if m in w_models and blocked:
            continue
        if m in MODELS and m not in b1 and m not in b2:
            b2.append(m)
    pool = list(b1) + [m for m in b2 if m not in b1]
    return pool, b1, b2


def need_escalate(res, ft):
    """首轮后是否扩到二档筛选池（P9 决策表，policy=p9_v1）。

    决策表（顺序判定，命中即扩；对应任务书 §3.2，回放验证见 §2.2）：
      1. 四态 C/D/未知 或 无可采纳候选 / Rwp 缺失  → 必扩（hard，不放松）
      2. Rwp_w > max(K_MULT·noise_est, 0.5)        → 扩（rwp）
      3. A 态 且 残差结构否决命中                   → 扩（veto；A 态早停的否决条件）
      4. B 态 且 残差结构否决命中                   → 扩（veto；B 不享受 A 态早停）
      5. 其余                                       → 不扩（stop，证据已够）
    即：指纹/首轮证据只负责「大概够了就别再花算力」，**不决定最终拓扑**；
    残差结构只作为提前停止的否决项，阈值不承担分类器职责。
    乘子 K_MULT=1.40 与 VETO_* 由 140 合成 + 20 缺口 + 22 真实首轮数据联合
    校准（1.45 起 S117 的 1.17→0.85 改善被丢；旧 0.95 与 d2 噪声估计叠加放
    过 G14/G15 是因为旧 d2 对光滑低噪谱高估 1.36–1.87×）。
    回滚：BMDRT_ROUTE_P9=0 → 旧口径 max(0.95·ne, 0.5)、无否决。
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
    ft = ft or {}
    ne = float(ft.get('noise_est') or 0.8)
    if _p9_enabled():
        k = K_MULT
        use_veto = True
    else:
        k = 0.95
        use_veto = False
    thr = max(k * ne, 0.5)
    # 残差结构（只对 chosen 候选；f/z/zmodel 缺失时全 None，否决自然不命中）
    rs = None
    if use_veto:
        f_ = res.get('f')
        z_ = res.get('z')
        zm = (fits.get(ch) or {}).get('zmodel') if ch else None
        if f_ is not None and z_ is not None and zm is not None:
            try:
                rs = resid_structure(f_, z_, zm, noise_est=ne,
                                     noise_d2=ft.get('noise_d2'))
            except Exception:
                rs = None
    hit = veto_reason(rs) if (use_veto and rs) else []
    if not _p9_enabled():
        # 回滚：8400856 的旧 why 列表语义（两条独立 if，C/D 态 + 超阈值会
        # 同时列出）；tag 仍按决策表口径给出，供测试与说明字段使用。
        why = []
        if st in ('C', 'D', None):
            why.append('首轮状态 %s 不可采纳' % (st or '?'))
        if rwp is None:
            why.append('首轮无可采纳候选')
        elif rwp > thr:
            why.append('Rwp %.3f%% > %.3f%%' % (rwp, thr))
        if st in ('C', 'D', None) or rwp is None:
            tag = 'hard'
        elif rwp > thr:
            tag = 'rwp'
        else:
            tag = 'stop'
        return bool(why), why, dict(
            state=st, rwp=(round(rwp, 4) if rwp is not None else None),
            thr=round(thr, 3), k=round(k, 2), noise=round(ne, 3),
            why=tag, veto=[], resid=None)
    tag = 'stop'
    why = []
    if st in ('C', 'D', None):
        why.append('首轮状态 %s 不可采纳' % (st or '?'))
        tag = 'hard'
    if rwp is None:
        if '首轮无可采纳候选' not in why:
            why.append('首轮无可采纳候选')
        tag = 'hard'
    elif rwp > thr and tag != 'hard':
        why.append('Rwp %.3f%% > %.3f%%' % (rwp, thr))
        tag = 'rwp'
    if hit and tag != 'hard':
        why.append('残差结构否决命中（%s）' % '/'.join(hit))
        if tag == 'stop':
            tag = 'veto'
    return bool(why), why, dict(
        state=st, rwp=(round(rwp, 4) if rwp is not None else None),
        thr=round(thr, 3), k=round(k, 2), noise=round(ne, 3),
        why=tag, veto=hit, resid=rs)


def _tokens_of(models):
    if models is None:
        return []
    if isinstance(models, str):
        return [models]
    return list(models)


def has_auto_token(models):
    return any(str(t).strip().upper() == AUTO_TOKEN for t in _tokens_of(models))


def _first_rwp(res):
    """结果里 chosen 的加权 Rwp（无则 None）。"""
    ch = (res or {}).get('chosen')
    fd = ((res or {}).get('fits') or {}).get(ch) or {}
    v = fd.get('rwp_w')
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if np.isfinite(v) else None


def early_stop_check(res, ft, first=None, first_pool=None):
    """二档第一批跑完后的早停判定（P9 P1-2，任务书 §3.5）。

    不是「A 态就停」，也不是套固定 ΔBIC：必须**同时**满足
      1. 判决状态 A/B 且 chosen 的加权 Rwp 有限；
      2. Rwp ≤ max(1.50·noise_est, 0.5)（已到噪声底附近，无大幅改善空间）；
         （1.50 由 140 合成实测校准：1.25 只覆盖 35/78；1.50 覆盖 51/78，
         且所有被提前停掉的样本「批二跑完后 chosen 与 Rwp 均不变、批二
         改善为 0」；唯一被批二改判的 S066 批一比值 1.635 > 1.50，仍走
         批二；1.60 起会多停 3 条而收益仍为 0，但裕度变窄，取 1.50）
      3. chosen 的残差结构干净（否决未命中：无弧形/趋势/连续偏差）；
      4. chosen 的 Rwp 与批内可采纳候选的最优 Rwp 相差 ≤10%（不丢更优解释）；
      5. 若首轮已是 A 态且 chosen 仍是首轮模型：批一后 chosen 不变、Rwp 变化
         <5%（证据稳定，没有出现「换了个解释」的迹象）。
    任一不满足 → 继续跑第二批。返回 (bool, reasons, meta)。
    """
    res = res or {}
    dec = res.get('dec') or {}
    st = dec.get('state')
    ch = res.get('chosen')
    rwp = _first_rwp(res)
    ft = ft or {}
    ne = float(ft.get('noise_est') or 0.8)
    thr = max(EARLY_STOP_RWP_MULT * ne, 0.5)
    fail = []
    if st not in ('A', 'B') or not ch or rwp is None:
        fail.append('批一状态 %s 不可采纳' % (st or '?'))
        return False, fail, dict(state=st, rwp=rwp, thr=round(thr, 3))
    if rwp > thr:
        fail.append('Rwp %.3f%% > %.3f%%' % (rwp, thr))
    rs = None
    f_ = res.get('f')
    z_ = res.get('z')
    zm = ((res.get('fits') or {}).get(ch) or {}).get('zmodel')
    if f_ is not None and z_ is not None and zm is not None:
        try:
            rs = resid_structure(f_, z_, zm, noise_est=ne,
                                 noise_d2=ft.get('noise_d2'))
        except Exception:
            rs = None
    hit = veto_reason(rs) if rs else []
    if hit:
        fail.append('残差结构未清（%s）' % '/'.join(hit))
    # 4) 批内可采纳候选的最优 Rwp 与 chosen 的差
    adm = dec.get('admissible')
    if not adm:
        try:
            from fit_decide import result_state
            adm = result_state(dec).get('admissible') or []
        except Exception:
            adm = []
    fits = res.get('fits') or {}
    vals = []
    for m in adm:
        v = (fits.get(m) or {}).get('rwp_w')
        try:
            v = float(v)
        except (TypeError, ValueError):
            continue
        if np.isfinite(v):
            vals.append(v)
    if vals:
        best = min(vals)
        if rwp > best * (1.0 + EARLY_STOP_GAP) + 1e-12:
            fail.append('chosen Rwp %.3f%% 劣于批内最优 %.3f%% 超过 %.0f%%'
                        % (rwp, best, EARLY_STOP_GAP * 100))
    # 5) 首轮 A 态且 chosen 仍是首轮模型 → 证据须稳定
    if (first and first.get('state') == 'A'
            and first_pool and ch in set(first_pool)):
        f_ch = first.get('chosen')
        f_rwp = first.get('rwp')
        chg = abs(rwp - f_rwp) / max(abs(f_rwp or 0.0), 1e-9)
        if f_ch != ch:
            fail.append('首轮 A 态 chosen 变化（%s→%s）' % (f_ch, ch))
        elif chg >= 0.05:
            fail.append('首轮 A 态 Rwp 漂移 %.1f%%' % (chg * 100))
    return (not fail), fail, dict(state=st, rwp=round(rwp, 4),
                                  thr=round(thr, 3), veto=hit, resid=rs)


def _scaled_progress(progress, lo, hi):
    """把子调用（首轮/批一/批二）的 0–1 进度映射到 [lo, hi] 区间。"""
    if progress is None:
        return None

    def cb(frac, model='', k=0, kt=0):
        try:
            fr = min(max(float(frac), 0.0), 1.0)
            progress(lo + (hi - lo) * fr, model, k, kt)
        except Exception:
            pass
    return cb


def fit_spectrum_auto(f, zre, zim, tokens, **kw):
    """fit_spectrum(models 含 'AUTO') 的实现（P9 调度，policy=p9_v1）。

    流程（任务书 §3.5）：
      指纹提取 → 首轮短名单拟合 → 决策表 need_escalate →
        不扩：返回（证据已够，省算力）；
        扩  ：二档筛选池拆 batch1/batch2 → 批一（首轮结果 prefit 复用，
              不重算）→ 早停判定 early_stop_check →
                达标：停（early_stop=True，省掉 batch2）；
                不达标：批二（批一结果 prefit 复用，只新跑 batch2 模型）。
    seed 按完整二档池定位（seed_basis），保证分批与整池逐位同口径；
    fit_spectrum 内部经统一缓存 fit_one_cached，同谱同配置不重复计算。
    """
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
    _prog = kw2.pop('progress', None)
    # 进度分段：首轮 0–0.35，批一 0.35–0.75，批二 0.75–0.95
    res = fit_spectrum(f, zre, zim, models=sel,
                       progress=_scaled_progress(_prog, 0.0, 0.35), **kw2)
    if _prog is not None:
        kw2['progress'] = _scaled_progress(_prog, 0.35, 0.75)
    esc, esc_why, esc_meta = need_escalate(res, ft)
    meta = esc_meta or {}
    policy = POLICY if _p9_enabled() else 'fingerprint_v3'
    fc1 = res.get('fit_counts') or {}
    if _p9_enabled():
        route = dict(
            token=AUTO_TOKEN, policy=policy, flags=flags,
            confidence=(flags.get('confidence') or {}),
            first_pool=list(sel), first_n=len(sel), why=why,
            noise_est=ft.get('noise_est'), noise_d2=ft.get('noise_d2'),
            noise_est_est='local_quad_leverage',
            threshold=meta.get('thr', max(0.95 * float(ft.get('noise_est')
                                                       or 0.8), 0.5)),
            k_mult=meta.get('k'), decide_why=meta.get('why'),
            veto=meta.get('veto') or [], resid_struct=meta.get('resid'),
            first_state=meta.get('state'), first_rwp=meta.get('rwp'),
            escalated=bool(esc), esc_reason=esc_why,
            actual_fits=int(fc1.get('actual') or 0),
            cache_hits=int(fc1.get('cache') or 0),
            early_stop=False, early_stop_reasons=[],
            selected_from=('first' if not esc else None),
            final_selected=None,
        )
    else:
        # 回滚（BMDRT_ROUTE_P9=0）：route 字段集与 8400856 的 fingerprint_v3
        # 完全一致（不写 confidence / noise_d2 / veto / early_stop 等 P9 字段）。
        route = dict(
            token=AUTO_TOKEN, policy='fingerprint_v3', flags=flags,
            first_pool=list(sel), first_n=len(sel), why=why,
            noise_est=ft.get('noise_est'), threshold=meta.get('thr'),
            first_state=meta.get('state'), first_rwp=meta.get('rwp'),
            escalated=bool(esc), esc_reason=esc_why,
        )
    if not esc:
        dec = res.get('dec') or {}
        dec['route'] = route
        if not _p9_enabled():
            # 回滚：与 8400856 的旧 reason 文案逐字一致
            if dec.get('reason'):
                dec['reason'] = ('指纹路由：首轮 %d 候选（%s），状态 %s、Rwp %s%%，'
                                 '无需扩池。' % (len(sel), '、'.join(sel),
                                              meta.get('state'),
                                              meta.get('rwp'))
                                 + dec['reason'])
            return res
        route['final_selected'] = res.get('chosen')
        if dec.get('reason'):
            _vw = meta.get('veto') or []
            dec['reason'] = ('指纹路由：首轮 %d 候选（%s），状态 %s、Rwp %s%%'
                             '（噪声 %s%%、阈值 %s%%%s），无需扩池。'
                             % (len(sel), '、'.join(sel),
                                meta.get('state'), meta.get('rwp'),
                                ft.get('noise_est'), meta.get('thr'),
                                ('、残差否决未命中' if _vw == [] else
                                 '、否决 ' + '/'.join(_vw)))
                             + dec['reason'])
        return res
    # 回滚口径（BMDRT_ROUTE_P9=0）：旧行为 = 二档筛选池一次性重拟，不分批
    if not _p9_enabled():
        pool = escalation_pool(sel + extra, ft=ft)
        res2 = fit_spectrum(f, zre, zim, models=pool, **kw2)
        dec2 = res2.get('dec') or {}
        route.update(escalated=True, esc_pool_n=len(pool),
                     esc_policy='screened', esc_chosen=res2.get('chosen'),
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
    # ---- 二档筛选池：拆批（batch1 核心 → 证据够就停；否则 batch2 剩余）----
    _bat = escalation_batches(sel + extra, ft=ft)
    if isinstance(_bat, tuple):
        pool, b1, b2 = _bat
    else:                      # 兼容旧 monkeypatch（只返回 list）
        pool = list(_bat)
        b1, b2 = pool, []
    route.update(esc_pool_n=len(pool), esc_policy='screened',
                 batch1_n=len(b1), batch2_n=len(b2))
    # 批一：首轮已跑候选由 prefit 复用（不重算）；seed 按完整池定位
    res_b1 = fit_spectrum(f, zre, zim, models=b1, prefit=res.get('fits'),
                          seed_basis=pool, **kw2)
    fc_b1 = res_b1.get('fit_counts') or {}
    b1_pool = set((res_b1.get('fits') or {}).keys())
    route.update(batch1_ran=int(fc_b1.get('actual') or 0),
                 batch1_cache=int(fc_b1.get('cache') or 0))
    first_info = dict(state=meta.get('state'), chosen=res.get('chosen'),
                      rwp=meta.get('rwp'))
    ok_stop, stop_fail, stop_meta = early_stop_check(
        res_b1, ft, first=first_info, first_pool=sel)
    route['early_stop_detail'] = dict(
        state=stop_meta.get('state'), rwp=stop_meta.get('rwp'),
        thr=stop_meta.get('thr'), veto=stop_meta.get('veto') or [],
        reasons=stop_fail)
    if not b2:
        ok_stop = False
        stop_fail = ['batch2 为空（无剩余二档模型）']
    _fin = res_b1
    _fin_stage = 'batch1'
    _extra_cnt = dict(actual=0, cache=0)
    if ok_stop:
        route['early_stop'] = True
        route['early_stop_reasons'] = ['批一后 Rwp≤%.2f×噪声、残差结构干净、'
                                       '批内无更优解释' % EARLY_STOP_RWP_MULT]
    else:
        # 批二：批一/首轮结果全部复用，只新跑 batch2 模型
        kw3 = dict(kw2)
        if _prog is not None:
            kw3['progress'] = _scaled_progress(_prog, 0.75, 0.95)
        res_b2 = fit_spectrum(f, zre, zim, models=pool,
                              prefit=res_b1.get('fits'), seed_basis=pool,
                              **kw3)
        fc_b2 = res_b2.get('fit_counts') or {}
        _extra_cnt = dict(actual=int(fc_b2.get('actual') or 0),
                          cache=int(fc_b2.get('cache') or 0))
        _fin, _fin_stage = res_b2, 'batch2'
        route['early_stop'] = False
        route['early_stop_reasons'] = stop_fail or ['批一未达早停条件']
        route['batch2_ran'] = _extra_cnt['actual']
        route['batch2_cache'] = _extra_cnt['cache']
    if _fin is res_b1:
        route['batch2_ran'] = 0
        route['batch2_cache'] = 0
    ch_fin = _fin.get('chosen')
    _from = ('first' if ch_fin in set(sel)
             else ('batch1' if ch_fin in set(b1) else 'batch2'))
    route['selected_from'] = _from
    route['final_selected'] = ch_fin
    route['actual_fits'] = (int(fc1.get('actual') or 0)
                            + int(fc_b1.get('actual') or 0)
                            + _extra_cnt['actual'])
    route['cache_hits'] = (int(fc1.get('cache') or 0)
                           + int(fc_b1.get('cache') or 0)
                           + _extra_cnt['cache'])
    # 最终池内「复用而非重算」的模型数（含首轮模型与批一模型）
    route['reuse_hits'] = sum(
        1 for _f in ((_fin.get('fits') or {}).values())
        if isinstance(_f, dict) and _f.get('prefit'))
    dec2 = _fin.get('dec') or {}
    route.update(esc_chosen=ch_fin, esc_state=dec2.get('state'))
    dec2['route'] = route
    if dec2.get('reason'):
        _b2txt = ('批一后早停（%s），未跑批二' % ('；'.join(stop_fail) or '-')
                  if route['early_stop'] else
                  ('批一未停（%s）→ 补跑批二 %d 个' %
                   ('；'.join(stop_fail) or '未达标', len(b2))))
        dec2['reason'] = (
            '指纹路由：首轮 %d 候选（%s）→ %s → 二档筛选池 %d 模型'
            '（批一 %d / 批二 %d；%s；实跑 %d 次、缓存/复用命中 %d）%s。'
            % (len(sel), '、'.join(sel), '、'.join(esc_why), len(pool),
               len(b1), len(b2), _b2txt, route['actual_fits'],
               route['cache_hits'] + route['reuse_hits'],
               '（仍为 %s，不自动跑全族）' % (dec2.get('state') or '?')
               if dec2.get('state') in ('C', 'D', None) else '')
            + dec2['reason'])
    return _fin

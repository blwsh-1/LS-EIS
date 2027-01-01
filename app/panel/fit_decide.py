# -*- coding: utf-8 -*-
"""拟合决策层：残差/诊断量、模型采纳门、BIC/AICc 排名与 decide。

从 fit_engine.py 拆出（P1-3）。依赖 fit_models 与 fit_core（数值核心）；
不反向 import fit_pipeline / fit_engine。
"""
from __future__ import annotations

import hashlib
import os
import re

import numpy as np

from fit_models import (
    ADOPT_DELTA, ADOPT_RATIO, FALLBACK, FRONT_RWP_DELTA,
    MID_FLANK_MIN_GAP, MID_FLANK_MIN_RATIO, MODELS,
    _diff_label, _k_of, _vk_name,
    differential_evolution, least_squares,
)
from fit_core import (
    DE_GLOBAL_CHECK, LOGSPACE_FIT, _cpe_index_name, _diag_from_p,
    _param_transform, _weights_for_z,
)
from x_family import (
    diffusion_param_suffix as _x_diff_suffix,
    normal_arc_numbers as _x_normal_arc_numbers,
    x_feature_diag as _x_feature_diag,
)

#: Rs 高频参考偏差门（%）：模型 Rs 与 rs_hf=median(Re z[-3:]) 的偏差。
#: >RS_DEV_HARD 硬剔、>RS_DEV_WARN 告警。抽成模块常量是为了研究脚本
#: (research/tools/rs_gate_impact.py) 能在不改默认行为的前提下把硬门临时
#: 降级为告警做同池对比；默认值即历史阈值，行为不变。
RS_DEV_HARD = 25.0
RS_DEV_WARN = 10.0

#: 决策规则版本（task 2a）：判据/门/四态的语义发生变化时手动升号，与阈值
#: 指纹一起写进 result_meta 与结果 provenance（追溯「为什么这次判型变了」）。
DECISION_VERSION = 'p9_decide_v1'

_RULE_FP = None


def rule_fingerprint():
    """决策规则指纹：{decide_version, thresholds_sha1, route_policy}。

    把判据/路由用到的**具名**阈值常量按「模块.名=repr(值)」排序后取 sha1
    前 12 位；阈值一改指纹就变。只覆盖具名常量，不覆盖函数体里的内联字面量
    ——内联阈值改动必须同时手动升 DECISION_VERSION 或路由 POLICY。
    这是给追溯/对比用的轻量指纹，不是密码学承诺。
    """
    global _RULE_FP
    if _RULE_FP is not None:
        return dict(_RULE_FP)
    parts = []
    try:
        import fit_models as _fm
        for nm in ('ADOPT_RATIO', 'ADOPT_DELTA', 'MID_FLANK_MIN_RATIO',
                   'MID_FLANK_MIN_GAP', 'FRONT_RWP_DELTA', 'PRUNE_CORR'):
            parts.append('fit_models.%s=%r' % (nm, getattr(_fm, nm, None)))
    except Exception:
        pass
    for nm in ('RS_DEV_HARD', 'RS_DEV_WARN', 'SIG_CLUSTER_RWP_TOL',
               'SIG_CLUSTER_DIST', 'SIG_CLUSTER_MIN_SIZE', 'KAGGR_GAP',
               'KAGGR_EPS', 'USURP_GAMMA', 'USURP_TAUDEC', 'STATE_EQUIV_DBIC',
               'P_SURROGATE_FRAC', 'P_SURROGATE_DBIC', 'X_STATE_ADOPT_RATIO',
               'GATE_REVIEW_DBIC_MIN', 'GATE_REVIEW_RWP_GAIN_MIN',
               'GATE_REVIEW_MAX_MODELS', 'GATE_REVIEW_MAX_PER_SPECTRUM',
               'GATE_REVIEW_MIN_STARTS',
               'GATE_REVIEW_MAX_STARTS'):
        parts.append('fit_decide.%s=%r' % (nm, globals().get(nm)))
    policy = None
    try:
        import fit_route as _fr
        policy = str(getattr(_fr, 'POLICY', 'unknown'))
        for nm in ('K_MULT', 'VETO_ACF', 'VETO_BMR', 'VETO_TREND', 'VETO_RUN',
                   'VETO_BMR_FLOOR', 'EARLY_STOP_RWP_MULT', 'EARLY_STOP_GAP',
                   'HF_PHASE_TRIGGER', 'HF_PHASE_STRONG', 'HF_PHASE_GREY'):
            parts.append('fit_route.%s=%r' % (nm, getattr(_fr, nm, None)))
        # Q6 二档池修订与生效状态（env 开关状态也入指纹，回滚运行可追溯）
        parts.append('fit_route.Q6_POOL_REVISION=%r:%s' % (
            getattr(_fr, 'Q6_POOL_REVISION', None),
            bool(_fr.q6_pool_enabled()) if hasattr(_fr, 'q6_pool_enabled') else None))
        parts.append('fit_decide.ADOPT_MID_REF_REVISION=%r:%s' % (
            ADOPT_MID_REF_REVISION, adopt_mid_ref_policy()))
    except Exception:
        policy = None
    parts.sort()
    sha = hashlib.sha1('\n'.join(parts).encode('utf-8')).hexdigest()[:12]
    _RULE_FP = dict(decide_version=DECISION_VERSION,
                    thresholds_sha1=sha, route_policy=policy)
    return dict(_RULE_FP)


def _acf_max(x, lags=(1, 2, 3, 4, 5)):
    """残差自相关的最大绝对值（滞后 1–5），与 bmdrt `bm_experiments.acf_max` 同式。

    去均值后按零滞后能量归一，白噪声时 |ρ|≲1.96/√n。这是**缺项探针**：
    rms 贴到噪声底只说明"总误差小"，模型表达不了的东西留在残差里表现为
    相邻点同号，acf 抓的就是这个。
    """
    x = np.asarray(x, float)
    x = x - x.mean()
    dd = float(np.dot(x, x))
    if dd <= 0:
        return 0.0
    return max(abs(float(np.dot(x[:-L], x[L:])) / dd) for L in lags if L < x.size)


def _band_resid(f, zm, z):
    """把拟合残差按 log f 三分位切成低/中/高段，各段报相对 RMS（%）。

    与 `bm_kk._band_rms` 及上游 dmdrt 同口径：按**十倍频程**切段而不是按
    索引，频点疏密不均时也成立。为什么必须分三段看：
      · 低频端的系统偏差常来自「窗口外扩散尾 / 没闭合的弧」——模型在窗内
        可以很准，窗边必然拖尾；
      · 高频端常来自感抗 L 没吸收干净；
      · 中段才是「这个结构到底对不对」的证据，全谱 RMS 会被两端拉偏。
    实测 MoO3-OER-0.9V：K1-W 的 rmse 1.82% 明显好于 K1-Ws 的 3.51%，但
    前者误差集中在 0.1 Hz 端（Ws 有有限长扩散项，端部天生更贴）——不分段
    就永远解释不清「残差更好却不如它」。
    """
    nan3 = {'low': None, 'mid': None, 'high': None, 'n': {}}
    f = np.asarray(f, float)
    zm = np.asarray(zm)
    z = np.asarray(z, complex)
    if f.size < 9 or f.size != z.size or zm.size != z.size:
        return nan3
    rel = np.abs(zm - z) / np.maximum(np.abs(z), 1e-30)
    lf = np.log10(f)
    q1, q2 = (float(x) for x in np.quantile(lf, [1.0 / 3.0, 2.0 / 3.0]))
    masks = {'low': lf <= q1, 'mid': (lf > q1) & (lf <= q2), 'high': lf > q2}
    if not all(bool(m.any()) for m in masks.values()):
        return nan3
    out = {k: (round(float(np.sqrt(np.mean(rel[m] ** 2)) * 100), 3)
               if np.isfinite(rel[m]).all() else None)
           for k, m in masks.items()}
    out['n'] = {k: int(m.sum()) for k, m in masks.items()}
    out['f_low_max'] = round(float(10 ** q1), 6)
    out['f_mid_max'] = round(float(10 ** q2), 6)
    return out


def _resid_quality(zm, z):
    """残差质量：**两个** Rwp + acf。

    为什么要两个 Rwp：拟合最小化的是模量加权残差 `(Zm−Z)/|Z|`（EIS 跨数量级，
    这是标准做法），而结果表一直展示的是不加权 `Rwp=‖Zm−Z‖/‖Z‖`。两者不是
    同一个量，极端时会给出相反结论——实测 3E-2 全电池谱上 V-K2-ZARC 不加权
    1.28%、加权 0.72%，而 V-K2-ZARC-L 不加权 5.25%、加权却只有 0.51%
    （它靠改善高频小阻抗点挣分，低频大弧变差但被 |Z| 归一后看不出来）。
    用不加权 Rwp 当**决策门槛**、却用加权残差拟合和算 BIC，三者口径不一致，
    会同时出现"BIC 更偏好但 Rwp 更差"的矛盾。

    · `rwp`   不加权，Σ|e|/Σ|Z|。传统写法、能看出低频大弧差多少，只作展示。
    · `rwp_w` 模量加权，Σ|e/|Z||/Σ|Z/|Z||。**与拟合目标和 BIC 同源**，
              决策门槛一律用它。
    · `acf`   实部、虚部各自滞后 1–5 的最大自相关再取大（同 bmdrt），
              >0.85 说明形状没拟合上，与 Rwp 大小无关。

    两者不是替代关系：Rwp 回答"够不够准"，acf 回答"形状对不对"。
    """
    e = np.asarray(zm) - np.asarray(z)
    ab = np.abs(z)
    den = float(np.sqrt(np.mean(ab**2)))
    rwp = float(np.sqrt(np.mean(np.abs(e)**2))/den*100) if den > 0 else float('nan')
    # 2026-12-12：权重必须与拟合同源。此前这里仍是 1/max(|Z|, 1e-3) 的
    # **绝对**地板，而 fit_one 的目标函数早已换成 _weights_for_z 的**相对**
    # 地板（max|Z|·1e-12）。在 |Z| 会落到 1e-3 Ω 以下的谱上两者差到 2.2 倍
    # （合成谱实测 rwp_w 1.13% vs 目标口径 2.47%），而 adopt_gate / 中段侧翼 /
    # 结果表全看 rwp_w——等于用另一个目标函数在验收。直接复用同一个权重。
    wt = _weights_for_z(z)
    den_w = float(np.sqrt(np.mean(np.abs(z*wt)**2)))
    rwp_w = (float(np.sqrt(np.mean(np.abs(e*wt)**2))/den_w*100)
             if den_w > 0 else float('nan'))
    acf = float('nan')
    if e.size > 5:
        acf = max(_acf_max(e.real), _acf_max(e.imag))
    return rwp, rwp_w, acf


def _arc_ids_for_model(p, model=None):
    """标准 ZARC 弧编号；X 族剔除特殊弧（编号 K，含扩散，τ 形式量非物理）。"""
    ids = sorted({int(k[1:]) for k in (p or {}) if re.fullmatch(r'R\d+', k)
                  and f'Q{k[1:]}' in p and f'n{k[1:]}' in p})
    md = MODELS.get(model) if model else None
    if md is not None and md.get('family') == 'X':
        ids = [i for i in ids if i != int(md.get('special_arc') or 1)]
    return ids


_RC_PAIR_CACHE = {}


def _rc_pairs(model):
    """理想 C 弧的 (C→R) 配对：同一括号组里恰好一个 C 与一个 R 直接并联。

    2026-12-23 补：`_slow_tau` 此前只认 `Q{i}/R{i}/n{i}` 的 ZARC 弧与
    `taus/taud`，P 族的理想 C 弧（P-par2-W 的 `(C{i}|R{i})`、RC 类等）不产
    生 τ → 弧尾外推硬门对它们失明。这里按电路字符串解析 `(C|R)` / `(R|C)`
    组，参数命名按元件在字符串里首次出现的顺序编号（首个 R 为 Rs，与
    build_circuit 一致）。裸露 C（P-4branch 外层 C1）与纯串联 C（T12_RQ_C）
    不构成 Debye 弧，不配对。解析结果仅在参数名都在 param_names 里时采信。
    """
    if not model:
        return {}
    if model in _RC_PAIR_CACHE:
        return _RC_PAIR_CACHE[model]
    md = MODELS.get(model) or {}
    spec = str(md.get('spec') or md.get('circuit') or '')
    pairs = {}
    if spec:
        toks = re.findall(r'[A-Za-z]+\d*|[()+|]', spec)
        cnt = {'R': 0, 'C': 0}
        stack = [[]]
        for t in toks:
            if t == '(':
                stack.append([])
            elif t in ('|', '+'):
                stack[-1].append(t)
            elif t == ')':
                frame = stack.pop()
                elems = [x for x in frame if x and x not in ('|', '+')]
                ops = [x for x in frame if x in ('|', '+')]
                if stack:
                    stack[-1].append(None)   # 组整体是上层的一个元件
                if len(elems) == 2 and ops == ['|']:
                    a, b = elems
                    if a.startswith('C') and b.startswith('R') and b != 'Rs':
                        pairs[a] = b
                    elif b.startswith('C') and a.startswith('R') and a != 'Rs':
                        pairs[b] = a
            else:
                base = re.sub(r'\d+$', '', t)
                if base == 'ARC':        # ARC 展开为 R/Q/n，占一个 R 编号
                    cnt['R'] += 1
                    name = t
                elif base == 'R':
                    cnt['R'] += 1
                    name = 'Rs' if cnt['R'] == 1 else f'R{cnt["R"] - 1}'
                elif base == 'C':
                    cnt['C'] += 1
                    name = f'C{cnt["C"]}'
                else:
                    name = t
                stack[-1].append(name)
    pn = set(md.get('param_names') or [])
    pairs = {c: r for c, r in pairs.items() if c in pn and r in pn}
    _RC_PAIR_CACHE[model] = pairs
    return pairs


def window_gate_shadow_enabled():
    """Stage B shadow 开关（BMDRT_WINDOW_GATE_SHADOW=1，默认关闭）。

    打开后 X 特殊弧不再免检弧尾外推/τ 间距门，统一走拓扑无关的窗口证据接口。
    """
    s = str(os.environ.get('BMDRT_WINDOW_GATE_SHADOW', '')).strip().lower()
    return s in ('1', 'true', 'yes', 'on')


def candidate_relaxation_scales(model, params):
    """拓扑无关的候选弛豫尺度表（Stage B 窗口证据接口，只读）。

    输入候选的模型元数据 + 参数，输出各弛豫元的 (name, tau, source)：
      - 普通/特殊 RQ 弧：tau=(R·Q)^(1/n)；X 特殊弧 source='x_formal'
        （形式 τ，仅作窗口/尺度证据，不宣称为物理 ZARC 时间常数）；
      - 理想 C 弧（(C|R) 并联）：tau=R·C，source='rc'；
      - 有限扩散 tau（taus/taud）：source='diff_tau'。
    半无限 W 无 τ（尾不闭合），不产生尺度。不同拓扑用参数映射提供尺度，
    之后与 V 使用同一套窗口判决标准。
    """
    md = MODELS.get(model) or {}
    p = params or {}
    fam = str(md.get('family') or '')
    sp = (int(md.get('special_arc') or md.get('K') or 1)
          if fam == 'X' else None)
    pairs_c = None
    out = []
    for k, v in p.items():
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if not np.isfinite(fv) or fv <= 0:
            continue
        mq = re.fullmatch(r'Q(\d+)', str(k))
        if mq:
            i = int(mq.group(1))
            try:
                R = float(p.get(f'R{i}'))
                nn = float(p.get(f'n{i}'))
            except (TypeError, ValueError):
                continue
            if R > 0 and nn > 0:
                try:
                    tau = (R * fv) ** (1.0 / nn)
                except (OverflowError, ZeroDivisionError):
                    continue
                if np.isfinite(tau) and tau > 0:
                    out.append(dict(name=f'arc{i}', tau=float(tau),
                                    source=('x_formal' if sp is not None and i == sp
                                            else 'zarc')))
        elif re.fullmatch(r'C\d+', str(k)):
            if pairs_c is None:
                pairs_c = _rc_pairs(model)
            rn = pairs_c.get(str(k))
            try:
                R = float(p.get(rn)) if rn else None
            except (TypeError, ValueError):
                R = None
            if R is not None and R > 0:
                out.append(dict(name=str(k), tau=float(R) * fv, source='rc'))
        elif re.fullmatch(r'taus\d+|taud\d+', str(k)):
            out.append(dict(name=str(k), tau=fv, source='diff_tau'))
    return out


def candidate_window_evidence(model, params, f):
    """候选级窗口证据（只读；与整谱窗口证据严格分开）。

    返回：scales（含各尺度峰位）、slowest_peak_hz、f_min/f_max、
    extrapolation_ratio=f_min/peak、in_window_support=
    inside(peak≥f_min) / near_edge(f_min/2≤peak<f_min) / outside(peak<f_min/2)、
    tail_risk（slowest peak < f_min/2，即当前 V 弧尾外推硬门的判据）。
    只描述候选自身的弛豫尺度是否落在实测窗口内，不修改、不升级为整谱
    `window_evidence.insufficient`（后者仍只由数据峰位/DRT 等独立证据给出）。
    """
    scales = candidate_relaxation_scales(model, params)
    f = np.asarray(f, float) if f is not None else None
    f_min = float(np.min(f)) if f is not None and f.size else None
    f_max = float(np.max(f)) if f is not None and f.size else None
    peaks = []
    for s in scales:
        tau = s.get('tau')
        if tau and np.isfinite(tau) and tau > 0:
            pk = 1.0 / (2.0 * np.pi * tau)
            peaks.append(dict(s, peak_hz=float(pk)))
    if not peaks or not f_min:
        return dict(f_min=f_min, f_max=f_max, scales=peaks,
                    slowest_peak_hz=None, slowest_name=None,
                    slowest_source=None, extrapolation_ratio=None,
                    in_window_support='unknown', tail_risk=False)
    slow = min(peaks, key=lambda x: x['peak_hz'])
    pk = float(slow['peak_hz'])
    if pk >= f_min:
        support = 'inside'
    elif pk >= f_min / 2.0:
        support = 'near_edge'
    else:
        support = 'outside'
    return dict(
        f_min=f_min, f_max=f_max, scales=peaks,
        slowest_peak_hz=pk, slowest_name=slow.get('name'),
        slowest_source=slow.get('source'),
        extrapolation_ratio=(float(f_min / pk) if pk > 0 else None),
        in_window_support=support,
        tail_risk=bool(pk < f_min / 2.0),
    )


def _slow_tau(params, model=None):
    """最慢过程的时间常数：RQ 弧的 (R·Q)^(1/n)、理想 C 弧的 R·C 与 Ws/Wo 的 τ 一起看。

    半无限 W 没有 τ（它的尾巴不是弧），所以不参与。弧尾是否闭合要看的就是
    这个值——峰位 1/(2πτ) 落在频率窗口外多少，决定 R/τ 是「轻度外推」还是
    「压根没测到」。理想 C 弧（P-par2-W / RC 类）τ=R·C，配对见 `_rc_pairs`。
    Stage B shadow（BMDRT_WINDOW_GATE_SHADOW=1）：改用拓扑无关的
    candidate_relaxation_scales，X 特殊弧的形式 τ 一并纳入（不再免检）。
    """
    if window_gate_shadow_enabled():
        _sc = candidate_relaxation_scales(model, params)
        return max((s['tau'] for s in _sc), default=None)
    taus = []
    _pairs = None
    for k, v in (params or {}).items():
        if not isinstance(v, (int, float, np.floating)):
            continue
        m = re.fullmatch(r'Q(\d+)', k)
        if m:
            i = m.group(1)
            md = MODELS.get(model) if model else None
            if (md is not None and md.get('family') == 'X'
                    and int(i) == int(md.get('special_arc') or 1)):
                continue          # X 特殊弧的 τ_form 不作物理时间常数
            R, nn = params.get(f'R{i}'), params.get(f'n{i}')
            try:
                if float(v) > 0 and float(R) > 0 and float(nn) > 0:
                    taus.append((float(R)*float(v))**(1.0/float(nn)))
            except (TypeError, ValueError):
                continue
        elif re.fullmatch(r'C\d+', k) and float(v) > 0:
            if _pairs is None:
                _pairs = _rc_pairs(model)
            rn = _pairs.get(k)
            try:
                R = float(params.get(rn)) if rn else None
            except (TypeError, ValueError):
                R = None
            if R is not None and R > 0:
                taus.append(R * float(v))
        elif re.fullmatch(r'taus\d+|taud\d+', k) and float(v) > 0:
            # build_circuit 对扩散元件独立编号（通常 1），不跟弧号走。
            taus.append(float(v))
    return max(taus) if taus else None


def _acf_note(acf, thr=0.85):
    """acf 超阈值给一句人话，用于候选表**标注**（不参与剔除）。

    旧代码把 acf>0.85 当剔除条件，但旧口径是「残差幅值」的滞后 1 相关——
    幅值本身随频率单调变化，相邻点必然高度相关，实测每条谱都 0.90–0.997，
    等于把所有候选都筛掉了，候选排序常年只剩采纳模型 + 回退。
    现在改用实部/虚部分量（与 bmdrt 同式），acf 只作为「形状是否差」的提示。
    """
    try:
        a = abs(float(acf))
    except (TypeError, ValueError):
        return None
    if not np.isfinite(a) or a <= thr:
        return None
    return f'残差有结构 acf={a:.2f}>{thr}（可能缺项，Rwp 小也不代表形状对）'




def _tau_list(p, model=None):
    """各普通 ZARC 弧的 τ_i = (R_i·Q_i)^(1/n_i)。

    X 族特殊弧（编号 K）含扩散，RK/QK/nK 不再构成标准 ZARC——这里显式剔除，
    避免把形式 τ 当物理时间常数去排序/做间距硬门（见 x_family 注释）。
    """
    ids = _arc_ids_for_model(p, model)
    taus = [(p[f'R{i}']*p[f'Q{i}'])**(1.0/p[f'n{i}']) for i in ids]
    if window_gate_shadow_enabled():
        md = MODELS.get(model) if model else None
        if md is not None and md.get('family') == 'X':
            sp = int(md.get('special_arc') or md.get('K') or 1)
            if sp not in ids:
                try:
                    R = float(p.get(f'R{sp}'))
                    Q = float(p.get(f'Q{sp}'))
                    nn = float(p.get(f'n{sp}'))
                    if R > 0 and Q > 0 and nn > 0:
                        tau = (R * Q) ** (1.0 / nn)
                        if np.isfinite(tau) and tau > 0:
                            ids = list(ids) + [sp]
                            taus = list(taus) + [float(tau)]
                except (TypeError, ValueError, ZeroDivisionError, OverflowError):
                    pass
    return ids, taus


# ---------------------------------------------------------------------------
# 多起点解簇诊断（2026-12-09）：纯记账，不改判型
#
# frac_best 只统计「落在最优 1% 的起点比例」，分不清两种完全不同的情况：
#   ① 所有起点收敛到同一个解（唯一解，健康）；
#   ② 多个起点收敛到参数差很远的近优解（多解，参数不可信）。
# 本函数按参数特征聚类，只在 ② 时报「近优多解」。关键：必须先 canonical
# 化（按 τ 排序），否则 K 弧的 R1↔R2 排列对称性会让每条 K2 都假判多解
# ——已在 14 条 MoO3 谱上验证（`ls_diagnostics/reports/辨识度诊断验证报告.md`）。
# 只输出告警文本，不进 hard 门，不参与 BIC。
# ---------------------------------------------------------------------------
SIG_CLUSTER_RWP_TOL = 1.5   # 近优：Rwp <= 1.5 × 最优
SIG_CLUSTER_DIST = 0.45     # 参数对数空间距离阈值
SIG_CLUSTER_MIN_SIZE = 2    # 少于此起点的簇视为数值噪声


def _x_signature_indices(model):
    """X 族多起点规范化的参数索引：特殊弧用 K，扩散元件用独立编号。

    `build_circuit` 对扩散元件独立编号（当前恒为 1），不跟随弧号；不能把
    `special_arc` 当成 diffusion suffix。返回 (special_idx, normal_groups)，
    两者合起来必须恰好覆盖 param_names 一次，否则直接报错，避免 canon 漏参。
    """
    md = MODELS.get(model) or {}
    pn = [str(x) for x in (md.get('param_names') or [])]
    sp = int(md.get('special_arc') or md.get('K') or 1)
    ds = _x_diff_suffix(pn)
    special_names = {'Rs', f'R{sp}', f'Q{sp}', f'n{sp}'}
    for base in ('sigma', 'Rws', 'Rwo', 'taus', 'taud', 'Rw', 'Aw'):
        nm = f'{base}{ds}'
        if nm in pn:
            special_names.add(nm)
    special = [i for i, nm in enumerate(pn) if nm in special_names]
    normal = []
    for arc in (md.get('normal_arcs') or _x_normal_arc_numbers(md)):
        try:
            normal.append([pn.index(f'R{arc}'), pn.index(f'Q{arc}'),
                           pn.index(f'n{arc}')])
        except ValueError:
            continue
    covered = special + [i for group in normal for i in group]
    if (len(covered) != len(pn) or len(set(covered)) != len(pn)
            or sorted(covered) != list(range(len(pn)))):
        raise ValueError(f'X 规范化索引不完整/重复：{model} '
                         f'pn={pn} special={special} normal={normal}')
    return special, normal


def _x_canon(p, model):
    """X 族参数向量规范化：特殊弧原样保留，普通弧按 τ 降序重排。"""
    special, normal = _x_signature_indices(model)
    out = [p[i] for i in special]
    groups = []
    for idx in normal:
        R, Q, n_ = p[idx[0]], p[idx[1]], p[idx[2]]
        tau = (max(R, 1e-9) * max(Q, 1e-15)) ** (1.0 / max(n_, 0.3))
        groups.append((tau, [p[i] for i in idx]))
    groups.sort(key=lambda x: -x[0])
    for _, vals in groups:
        out.extend(vals)
    return np.asarray(out, float)


def _signature_diagnose(g, model=None):
    """Return a warning string if >=2 substantive near-optimal solution clusters.

    X 族的参数顺序不是 Rs,R,Q,n 三元组（RSER 把扩散插在 R/Q 之间），
    而且特殊弧没有物理 τ，所以这里按 param_names 分组：特殊弧（编号 K）与
    它的扩散参数固定在末尾，只对普通 ZARC 弧按形式 τ 做排列规范化。
    """
    P = g.get('all_starts_p')
    C = g.get('all_starts_cost')
    if P is None or C is None or len(P) < 4:
        return None
    P = np.asarray(P, float)
    C = np.asarray(C, float)
    model = model or g.get('model')
    md = MODELS.get(model) if model else None
    is_x = bool(md and md.get('family') == 'X')
    if is_x:
        def canon(p):
            return _x_canon(p, model)

        def feats(p):
            return np.log(np.maximum(np.abs(p), 1e-30))
    else:
        k = P.shape[1]
        n_arc = max(0, (k - 1) // 3)

        def canon(p):
            if n_arc == 0:
                return np.asarray(p, float)
            taus = [(max(p[1 + 3 * i], 1e-9) * max(p[2 + 3 * i], 1e-15))
                    ** (1.0 / max(p[3 + 3 * i], 0.3)) for i in range(n_arc)]
            order = sorted(range(n_arc), key=lambda i: -taus[i])
            out = [p[0]]
            for i in order:
                out += [p[1 + 3 * i], p[2 + 3 * i], p[3 + 3 * i]]
            return np.asarray(out)

        def feats(p):
            if n_arc == 0:
                return np.log(np.maximum(np.abs(p), 1e-30))
            out = [np.log(max(p[0], 1e-9))]
            for i in range(n_arc):
                R, Q, n_ = p[1 + 3 * i], p[2 + 3 * i], p[3 + 3 * i]
                tau = (max(R, 1e-9) * max(Q, 1e-15)) ** (1.0 / max(n_, 0.3))
                out += [np.log(max(R, 1e-9)), np.log(max(tau, 1e-12)), np.log(n_)]
            return np.asarray(out)

    best_c = float(np.min(C))
    # cost is 0.5*sum(res^2); rwp ratio ~ sqrt(cost ratio), hence square the tol
    cand = [canon(P[i]) for i in range(len(P))
            if C[i] <= best_c * SIG_CLUSTER_RWP_TOL ** 2]
    if len(cand) < SIG_CLUSTER_MIN_SIZE * 2:
        return None
    F = [feats(q) for q in cand]

    def dist(a, b):
        return float(np.sqrt(np.mean((F[a] - F[b]) ** 2)))

    clusters = [0]  # cluster id per candidate
    members = [[0]]  # member indices per cluster
    for i in range(1, len(F)):
        # single-linkage: distance to nearest member of each cluster
        nearest_ci, nearest_d = 0, np.inf
        for ci, mem in enumerate(members):
            d = min(dist(i, j) for j in mem)
            if d < nearest_d:
                nearest_ci, nearest_d = ci, d
        if nearest_d <= SIG_CLUSTER_DIST:
            clusters.append(nearest_ci)
            members[nearest_ci].append(i)
        else:
            clusters.append(len(members))
            members.append([i])
    sizes = {c: len(mem) for c, mem in enumerate(members)}
    n_sub = sum(1 for v in sizes.values() if v >= SIG_CLUSTER_MIN_SIZE)
    if n_sub >= 2:
        return (f'近优多解（{n_sub} 簇参数不同的解，'
                '参数不可信；仅供诊断，不影响采纳）')
    return None


# ---------------------------------------------------------------------------
# 同族跨 K 聚合判据（KAGGR_GAP）
#
# 为什么需要：τ 靠得很近的弧，优化器可以「换一种拆法」把残差压到几乎一样
# （实测 case 23：真 τ 间距 0.92 dec、噪声 1%，K2 收敛到 sep=0.31 dec 的假解，
# K3 再捡到同一点）。此时 BIC/AICc/PRESS 全都在 K1<K2<K3 上单调，任何罚项都
# 救不了——42 条合成谱上 6 种罚项都卡在 57%-67%。
#
# 关键观察：**增 K 的真实收益与增 K 无关**。K→K+1 在真值分离的谱上，只需把
# 新弧放到旧弧形成的「间隙」里，残差跳一次；而在不该增 K 的谱上，每增一档
# 只能挤进旧弧旁边（sep≈0.3 dec），压出的残差改善只有前者的一半左右。
# 所以「每弧相对残差改善 r_i = 1 − rms_i/rms_{i-1}」应当大致恒定；
# 第二段明显小于第一段 = 在拟合噪声。
#
# 判决用「RMS 之比」而不是 BIC 的 n·log(SSE)：n=122 时 BIC 的 1 个参数罚分
# 折成相对残差只有 1.4e-5，噪声级改善（1e-4 量级）都能过——这就是现行口径
# 「ΔBIC<6 简约优先」在这批谱上形同虚设的原因。改成每弧改善低于
# 1/√k（k 为该档参数量）就停，量纲是「改善了百分之几」，与频点数无关。
KAGGR_GAP = 0.5          # dec：相邻档 τ 最大间隙 < 此值 → 判为同族可聚合
KAGGR_EPS = 1.0          # 每弧改善门槛的放大系数：r_i < EPS/√k → 判为噪声

# 扩散顶替弧的门槛（见 decide 里的 _usurp_* 说明）：
# γ = rms(该候选) / rms(同 K 无扩散)。真扩散需要 γ≈0.1（残差降一个数量级）；
# 顶替一个弧只要 γ≈0.2–0.25。阈值取 0.5 —— 实测真扩散 0.10、冗余扩散
# 0.96–1.00，冒名顶替 0.22–0.25，0.5 落在两团之间且离两边都远。
# **方向别写反**：残差改善 = rms 变小，所以 γ 越小越「有用」。
USURP_GAMMA = 0.5
USURP_TAUDEC = 2.0       # dec：τ_D 比该候选最慢的**弧**（RQ 弛豫）还慢几个数量级


def _tau_clusters(p, gap=KAGGR_GAP, model=None):
    """按 τ 的 log10 间隙把谐波聚成簇（同一簇 = 同一个物理过程）。"""
    ids, taus = _tau_list(p, model)
    if not taus:
        return 0
    ts = sorted(float(t) for t in taus if np.isfinite(t) and t > 0)
    if not ts:
        return 0
    n = 1
    for a, b in zip(ts[:-1], ts[1:]):
        if np.log10(b / a) >= gap:
            n += 1
    return n


def _family_key(m):
    """聚合键：同扩散档、同 include_L、同 branch 才算同族。

    X 族必须再按 topology 分开：PALL 的 K2 与 QSER 的 K2 是不同电路，
    K 聚合/C4 剪枝跨拓扑会误剪。
    """
    md = MODELS.get(m) or {}
    return (str(md.get('diffusion')), bool(md.get('with_L')),
            md.get('branch'), md.get('kind'), md.get('topology'))


def _tau_d_by_model(fits):
    """{模型名: 该候选 τ_D}（只有 Wo/Wshort 支才带 tauD）。"""
    out = {}
    for m, dg in (fits or {}).items():
        pm = dg.get('params') or {}
        md = MODELS.get(m) or {}
        ds = _x_diff_suffix(list(pm.keys()) or list((md.get('param_names') or [])))
        for key in (f'taus{ds}', f'taud{ds}'):
            v = pm.get(key)
            if isinstance(v, (int, float, np.floating)) and np.isfinite(v) and v > 0:
                out[m] = float(v)
                break
    return out


def _base_K_of(m):
    """去掉扩散档、L、和家族后缀后的「同 K 无扩散」对照名。

    V-K2-ZARC-Ws  → V-K2-ZARC
    V-K2-ZARC-L   → V-K2-ZARC
    T16_bmdrt_nested2 → None（n/a 族没有这条对照，按不同族处理）

    注意 V-K* 系列在 MODELS 里标着 `custom=True`（它们是程序生成的电路串），
    不能拿 custom 当排除条件，只能排除 n/a 族（`family='NA'`/`kind='adr'`）。
    """
    md = MODELS.get(m)
    if md is None:
        return None
    if md.get('kind') == 'adr' or md.get('family') == 'NA':
        return None
    k = _k_of(m)
    if k is None:
        return None
    # 弧类型必须一致：V-K2-RC 的对照不是 V-K2-ZARC（RC 是纯电容、ZARC 是 CPE，
    # 参数口径与自由度都不同），跨弧类型比较会把「该不该增 K」判歪。
    if not re.match(r'V-K%d-ZARC' % k, str(m)):
        return None
    b = 'V-K%d-ZARC' % k
    return b if (b in MODELS and b != m) else None


def _usurp_diagnose(fits):
    """扩散项「顶替一个弧」的判据，返回 {模型名: 说明}。

    为什么需要：n=1% 的合成谱里 9/12 条真值是 K=2/K=3，却被 V-K1-ZARC-Ws 抢走。
    实测那一组 K1-Ws 的 `Rws1=4.39 Ω, τ_D=10.6 s`，而真值第二条弧是
    `R=5.09 Ω, τ=4.43 s`——**数值上就是同一个低频过程**，只是 Ws 用 2 个参数
    表达了本该 3 个参数的弧。它的 rel_se 只有 6%/14%（统计上完全可辨识），
    所以任何基于「不可辨识」的门都拦不住：这是**拓扑偏好错**，不是数值病。

    两条判据同时成立才判顶替：
      ① 弧已闭合：数据自身的 -Z'' 峰（f_peak）不在频窗下边缘。闭合弧的最低频
         侧是「回到实轴」，透射 Warburg 是「继续向下」，两者形状不兼容。
      ② γ = rms(该候选) / rms(同 K 无扩散) < 0.5：真扩散要么把残差降一个数量级
         （γ≈0.1），要么完全没用（γ≈1.0）；只有「顶替」这个中间段才会 0.2–0.25。
      ③ τ_D 比该候选最慢的**弧**还慢 10² 倍以上：扩散尾的时间尺度与弧不在一个
         量级，说明它描述的是被省掉的那个慢过程，而不是电极的扩散尾巴。
    """
    out = {}
    for m, dg in (fits or {}).items():
        pm = dg.get('params') or {}
        md = MODELS.get(m) or {}
        ds = _x_diff_suffix(list(pm.keys()) or list((md.get('param_names') or [])))
        # 扩散档看**模型定义**，不看 params：LS 的 unpack 只回电路参数，
        # 不会把 `diffusion` 写进 params（后验分支才写）。用 params 判会在
        # 最小二乘侧把全部候选都当「无扩散」直接跳过——这是本判据第一版
        # 在 42 条谱上一次都没触发的原因。
        if (md.get('diffusion') is None
                and f'taus{ds}' not in pm and f'taud{ds}' not in pm):
            continue
        # 用**不加权** rmse：USURP_GAMMA=0.5 是在这个尺度上实测标定的
        # （真扩散 0.10 / 冗余 0.96–1.00 / 冒名 0.22–0.25）。2026-12-12 一度
        # 换成 rmse_w，同一批谱的 γ 从 0.358 变 0.544，判据整条失效，
        # 42 谱基准上 3 条本该 K2 的被判成 K1-Ws —— 换尺子必须重标阈值，
        # 不能顺手换。
        dg_rms = dg.get('rmse')
        if dg_rms is None or not np.isfinite(dg_rms):
            continue
        base = _base_K_of(m)
        if base is None or base not in fits:
            continue
        rb = fits[base].get('rmse')
        if not (isinstance(rb, (int, float)) and np.isfinite(rb) and rb > 0):
            continue
        gamma = float(dg_rms) / rb
        if not (np.isfinite(gamma) and gamma < USURP_GAMMA):
            continue
        td = None
        for key in (f'taus{ds}', f'taud{ds}'):
            v = pm.get(key)
            if isinstance(v, (int, float, np.floating)) and np.isfinite(v) and v > 0:
                td = float(v)
                break
        if td is None:
            continue
        _ids, taus = _tau_list(pm, m)
        tmax = max(taus) if taus else None
        if not (tmax and tmax > 0):
            continue
        dec = np.log10(td / tmax)
        if dec < USURP_TAUDEC:
            continue
        out[m] = ('扩散项顶替一个弧：K=%d 的 %s 比同 K 无扩散（rms %.4f）'
                  '把残差压到 %.2f 倍，但 τ_D=%.3g s 比最慢的弧'
                  '（τ=%.3g s）慢 %.1f 个数量级——它描述的是被省掉的那个慢过程，'
                  '不是扩散尾；弧已经闭合时应改用 K=%d 加一条弧'
                  % (_k_of(m), _diff_label(md.get('diffusion')),
                     float(rb), gamma, td, tmax, dec, (_k_of(m) or 1) + 1))
    return out


def _kaggr_decide(ok, fits, bic_w):
    """把 ok 里同一族、τ 可聚合的相邻 K 摆在一根轴上挑。

    返回 (chosen, note)。note 为空字符串表示没触发聚合（与旧逻辑等价）。
    """
    fams = {}
    for m in ok:
        k = _k_of(m)
        if k is None or fits[m].get('p') is None:
            continue
        fams.setdefault(_family_key(m), []).append(m)
    lead = None
    for key, ms in fams.items():
        ms = sorted(ms, key=lambda x: _k_of(x))
        if len(ms) < 2:
            continue
        ks = [_k_of(x) for x in ms]
        # K 必须连续，否则不是「同一档位序列」
        if ks != list(range(ks[0], ks[0] + len(ks))):
            continue
        # 必须 τ 可聚合：相邻档之间，多出来的那条弧落进了旧谐波的间隙里
        prev = None
        cl = []
        for m in ms:
            c = _tau_clusters(fits[m]['params'], model=m)
            if prev is not None and c > prev:
                # 多出的弧贴着旧弧（没有形成新簇）
                pass
            cl.append(c)
            prev = c
        # 邻档簇数不增 = 新弧被塞进旧簇，才是可聚合的「冗余 K」
        merged = all(b <= a for a, b in zip(cl[:-1], cl[1:]))
        if not merged:
            continue
        seq = ms
        rms = [float(fits[m]['rmse']) for m in seq]
        gain = [(rms[i - 1] - rms[i]) / rms[i - 1]
                for i in range(1, len(rms))]
        per_arc = []
        best = seq[0]
        for i, g in enumerate(gain, start=1):
            kk = len(MODELS[seq[i]].get('param_names') or [])
            thr = KAGGR_EPS / max(np.sqrt(max(kk, 1)), 1e-9)
            per_arc.append(g)
            if g < thr:
                break                       # 这一档没挣到「一个弧」的改善
            best = seq[i]
        if best is not seq[-1]:
            # 确实提前停了：说明后面的 K 是靠挤进旧弧挣残差
            lead = (lead, best, seq, rms, gain, cl)
    if lead is None:
        return None, ''
    _, best, seq, rms, gain, cl = lead
    # 与 BIC 近优集合的兼容：聚合结论只在「未与 BIC 最优冲突太远」时采用，
    # 若 BIC 最优比聚合结果低 10 以上，交给 BIC（说明确有结构性改善）。
    if fits[best]['bic'] - bic_w > 10.0:
        return None, ''
    note = ('；同族跨 K 聚合：' + ' → '.join(seq[:seq.index(best) + 1])
            + f'（τ 簇数 ' + '/'.join(str(c) for c in cl[:seq.index(best) + 1])
            + '，每弧改善 '
            + '/'.join('%.1e' % g for g in gain[:seq.index(best)]) +
            '，后一档 <1/√k 判为拟合噪声，停在 %s）' % best)
    return best, note



# P6（S2，2026-12-31）：adopt「全池最优」参考池的可靠性过滤。
# 参考候选若硬门含「多起点不稳 / 未收敛」，其低 Rwp 是优化不可信的结果、
# 不能当作「缺结构」证据（P29 实测：40 条里只改 MoO3-OER-0.8V 一条，其余 39
# 条不动；若把「贴界」等退化解也剔除会把 12/40 条 adopt 放成恒过、放行明显
# 欠拟合结果）。env BMDRT_ADOPT_REF=legacy 可退回旧口径。
ADOPT_REF_SKIP_FLAGS = ('多起点不稳', '未收敛')


def adopt_ref_policy():
    """adopt 参考口径：'stable'（默认，P6/S2）或 'legacy'（旧：含不稳解）。"""
    v = (os.environ.get('BMDRT_ADOPT_REF') or '').strip().lower()
    return 'legacy' if v in ('legacy', 'old', '0', 'off') else 'stable'


def adopt_ref_ok(m, diag):
    """候选能否进 adopt 参考池：排除硬门含「多起点不稳 / 未收敛」的不稳解。"""
    for h in ((diag.get(m) or {}).get('hard') or []):
        sh = str(h)
        if any(k in sh for k in ADOPT_REF_SKIP_FLAGS):
            return False
    return True


def adopt_ref_pool(order, fits, diag):
    """decide 的 adopt 参考池：未收敛剔除后，按口径再剔不稳解；空则兜底回旧池。"""
    base = [m for m in order
            if not (fits[m].get('params') or {}).get('unconverged')]
    if adopt_ref_policy() == 'legacy':
        return base
    pool = [m for m in base if adopt_ref_ok(m, diag)]
    return pool or base


# Q16 / P40 后续评审（2027-01-01）：mid 中段侧翼参考子池口径。
# 全谱 rwp 门参考池仍用上面的 adopt_ref_pool（stable，Q16 不扩大）；
# 只给「中段结构证据」加一个 BIC 竞争带约束：被硬门剔除的侧翼，若其整体
# BIC 比 chosen 还差超过 STATE_EQUIV_DBIC（6），则不配推翻一个已过门的 chosen。
# 反例（P40 Q6 扩池 A→C）：2EMC1-1_100mA 上 K4-L 中段好 1.86×，但 BIC 比
# chosen 差 +22.9 且 4 个 R 的 SE 全在 138–707%；正例保留：MoO3-OER-0.7V 的
# P-2arc-LR 中段好 2.11×、BIC 好 111.4（R SE max 仅 10%），继续允许举证。
ADOPT_MID_REF_REVISION = 'q16_mid_bic_v1'


def adopt_mid_ref_policy():
    """mid 侧翼参考口径：'q16_bic'（默认）或 'legacy'（与全谱参考池相同）。

    env `BMDRT_ADOPT_MID_REF=legacy`（或 0/off/old）一键回滚旧口径。
    """
    v = (os.environ.get('BMDRT_ADOPT_MID_REF') or '').strip().lower()
    return 'legacy' if v in ('legacy', 'old', '0', 'off') else 'q16_bic'


def adopt_mid_ref_pool(chosen, fits, diag, base_pool):
    """从全谱 adopt 参考池 `base_pool` 派生中段侧翼（band_by_model）参考子池。

    q16_bic 规则：chosen 恒保留；无硬门候选保留；有硬门候选仅当
    `bic_ref - bic_chosen <= STATE_EQUIV_DBIC`（即 BIC 上没有输给 chosen 超过
    等价带宽）时保留。chosen 或参考 BIC 非有限值时保守退回 `base_pool`。
    """
    pool = list(base_pool or [])
    if (adopt_mid_ref_policy() == 'legacy' or not chosen
            or chosen not in (fits or {})):
        return pool
    try:
        b_ch = float((fits.get(chosen) or {}).get('bic'))
    except (TypeError, ValueError):
        return pool
    if not np.isfinite(b_ch):
        return pool
    out = []
    for m in pool:
        if m == chosen or not ((diag.get(m) or {}).get('hard')):
            out.append(m)
            continue
        try:
            bm = float((fits.get(m) or {}).get('bic'))
        except (TypeError, ValueError):
            continue
        if np.isfinite(bm) and (bm - b_ch) <= STATE_EQUIV_DBIC:
            out.append(m)
    if chosen not in out and chosen in fits:
        out.insert(0, chosen)
    return out


def adopt_gate(chosen, rwp_by_model, band_by_model=None,
               min_mid_ratio=MID_FLANK_MIN_RATIO, min_gap=MID_FLANK_MIN_GAP):
    """采纳门槛：chosen 的加权 Rwp 是否比「全池最优」差到不能当结论用。

    `rwp_by_model`：{模型名: rwp_w}，**包含被硬门剔除的候选**——正是因为它们
    里有人明显更贴合、却又在数值上不可辨识，才说明这条谱缺的是结构、不是参数。
    返回 None（可采纳）或 dict(ok=False, model, rwp_w, best, ratio, ...)。

    ---- 第二道：**中段**残差被侧翼碾压（2026-12-07 补）----
    只看全谱 Rwp_w 会漏掉一种情形：两端（低频扩散尾 / 高频感抗）的残差把
    chosen 和侧翼同时压住，全谱比值看着温和，但真正判「结构对不对」的中段
    差了好几倍。实测 MoO3-OER-1.0V：采纳 V-K1-ZARC-W 的全谱 Rwp_w 3.205%
    vs 池最优 1.698%（1.89×，刚过 1.5× 线被拦）；MoO3-环氧化-1V 的
    V-K1-ZARC 4.354% vs 2.113%（2.06×，被拦）。而 2EMC1-1_0200mA 的
    V-K1-ZARC-L 全谱 8.543 vs 8.111 只差 5%，中段却是 2.441 vs 1.205
    = **2.03×** —— 同样「中段像 K1、两端靠扩散/感抗吸收」的结构。
    现行代码判据（阈值均未改）：侧翼相对 chosen 的中段相对 RMS 差 ≥
    min_mid_ratio（1.8）倍且绝对差 ≥ min_gap（0.5）个百分点，同时侧翼全谱
    rwp_w 至少比 chosen 低 FRONT_RWP_DELTA（0.3）个百分点（侧翼全谱本身更优，
    但全谱优势不到 0.3pp 以上 1.5× 全谱门）。
    侧翼可含被硬门剔除的候选；默认经 `adopt_mid_ref_pool` 过滤（要求其在
    BIC 上不输给 chosen 超过 STATE_EQUIV_DBIC），`BMDRT_ADOPT_MID_REF=legacy`
    可回到与第一道完全相同的参考池。

    为什么用中段、不用高/低频：两端本来就有「窗口外扩散尾 / 感抗没吸收干净」
    这类正常失配（bm_kk 的 attribution 也这么归因），拿它们当结构证据会误伤。
    """
    if not chosen:
        return None
    band_by_model = band_by_model or {}
    vals, mid_of = [], {}
    for m, v in (rwp_by_model or {}).items():
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if np.isfinite(fv):
            vals.append(fv)
        bm_ = (band_by_model.get(m) or {}).get('mid')
        if bm_ is not None:
            try:
                mv = float(bm_)
            except (TypeError, ValueError):
                mv = None
            if mv is not None and np.isfinite(mv):
                mid_of[m] = mv
    if not vals:
        return None
    best = min(vals)
    try:
        cur = float((rwp_by_model or {}).get(chosen, np.inf))
    except (TypeError, ValueError):
        return None
    if not np.isfinite(cur) or best <= 0:
        return None
    ratio = cur/best
    # ---- 中段侧翼：找全谱不算太差、但中段明显更好的候选 ----
    mid_flank = None
    if len(mid_of) >= 2 and chosen in mid_of:
        cand = []
        for m, mv in mid_of.items():
            if m == chosen:
                continue
            rw = (rwp_by_model or {}).get(m)
            try:
                rw = float(rw)
            except (TypeError, ValueError):
                continue
            if not np.isfinite(rw):
                continue
            cond = (mv > 0 and mid_of[chosen]/mv >= min_mid_ratio
                    and mid_of[chosen] - mv >= min_gap
                    and rw <= cur*1.0
                    and cur - rw >= FRONT_RWP_DELTA)
            if cond:
                cand.append((mv, m, rw))
        if cand:
            mv, m, rw = min(cand)
            mid_flank = dict(model=m, mid=round(mv, 3),
                             mid_own=round(mid_of[chosen], 3),
                             mid_ratio=round(mid_of[chosen]/mv, 2),
                             rwp_w=round(rw, 3),
                             gap=round(cur - rw, 3))
    if cur <= max(ADOPT_RATIO*best, best + ADOPT_DELTA):
        if mid_flank is None:
            return None
        # 中段差了 min_mid_ratio 倍，但全谱几乎打平：说明 chosen 的强项在两端
        # （扩散尾 / 感抗），弱项正是中段。这种情况仍要拦——「两端好」不能
        # 顶替「结构对不对」。但 reason 要写清是哪一条触发的。
        return dict(ok=False, model=chosen, rwp_w=round(cur, 3),
                    best=round(best, 3), ratio=round(ratio, 2),
                    mid_flank=mid_flank, gate='mid')
    return dict(ok=False, model=chosen, rwp_w=round(cur, 3),
                best=round(best, 3), ratio=round(ratio, 2),
                mid_flank=mid_flank, gate='rwp')


def adopt_note(ad):
    """采纳门槛的人话说明（结果表「理由」列的前缀，与服务端补算共用一套措辞）。

    两道门分开写，别把「中段倍率」套进全谱 Rwp 的句式里——实测
    2EMC1-1_0200mA 的全谱比只有 1.05×，写成 1.1 倍会让读者以为门槛是
    1.05 而不是 1.8，反而看不出是哪条判据拦的。
    """
    if ad.get('gate') == 'mid':
        mf = ad.get('mid_flank') or {}
        return (f'⚠ 不可采纳：{ad["model"]} 的全谱加权 Rwp {ad["rwp_w"]:.2f}% '
                f'与池最优 {ad["best"]:.2f}% 几乎持平（{ad["ratio"]:.2f}×，未过'
                f' {ADOPT_RATIO:g}× 全谱门），但**中段**（结构证据）'
                f'{mf.get("mid_own")}% vs {mf.get("model")} {mf.get("mid")}% '
                f'差 {mf.get("mid_ratio")}× → 两端差异被扩散尾/感抗吸收，'
                f'中段结构仍缺，Rct/τ 不要引用。')
    return (f'⚠ 不可采纳：{ad["model"]} 的加权 Rwp {ad["rwp_w"]:.2f}% 是全池'
            f'最优 {ad["best"]:.2f}% 的 {ad["ratio"]:.1f} 倍'
            f'（门槛 {ADOPT_RATIO:g}× 且 ≥+{ADOPT_DELTA:g} 个百分点）；'
            f'它只是唯一过了数值门的候选，欠拟合来自结构缺失，Rct/τ 不要引用。')


def mid_flank_note(mf):
    """中段侧翼碾压的人话说明（独立成句，供 reason / 结论卡复用）。"""
    if not mf:
        return ''
    return (f'中段（结构证据）{mf["mid_own"]:.2f}% vs {mf["model"]} '
            f'{mf["mid"]:.2f}%，差 {mf["mid_ratio"]:.1f}×，而全谱加权 Rwp 仅'
            f'差 {mf["gap"]:+.2f} 个百分点 → 两端由扩散尾/感抗吸收，中段结构'
            f'仍缺；{mf["model"]} 是更能描述结构的拓扑（数值上是否可辨识另判）')


# --------------------------------------------------------------------------
# 结果四态（2026-12-20）：把一次判决的「可采纳性」写成显式枚举，供结果表、
# 导出与前端直接展示。**纯展示层**：只读 dec，不改 chosen/winner/排名。
#
#   A 唯一可采纳      chosen 通过全部门禁，且没有 ΔBIC<6 的其它可用候选
#   B 多个候选等价    chosen 可采纳，但与至少一个可用候选 ΔBIC<6（简约优先取它）
#   C 拟合最优但不可采纳  chosen 被采纳门槛拦（Rwp 超 1.5×/中段侧翼）或被硬门
#                     全部剔除（弧尾超窗/参数不可辨识）——winner/BIC 最优照常
#                      返回，但参数不能引用
#   D 模型库无法解释  没有任何可用候选（连 BIC 最优都没有）
#
# 与 adopt_gate 的关系：adopt 只比较「chosen 与全池 rwp 最优」；四态在此之上
# 再纳入「软硬门之后的可用候选集合」与「近优等价集合」。与专家建议的 Q19
# 四状态一一对应，但沿用我们已有的门禁口径，不新增阈值。
# --------------------------------------------------------------------------
STATE_LABELS = {
    'A': '唯一可采纳',
    'B': '多个候选等价',
    'C': '拟合最优但不可采纳',
    'D': '模型库无法解释',
}
STATE_EQUIV_DBIC = 6.0


def window_evidence_from_data(f, z):
    """仅用测量数据（不依赖任何候选模型）判「低频弛豫是否落在测量窗内」。

    判据：按频率升序后，-Im Z 的全局极大值出现在最低测量频点 f_min——即
    测量窗口内弧尾没有回落/未闭合，最低频过程没有被分辨。这是一个只读的
    频段证据，不是物理证明（窗口外可能根本没有独立过程，也可能受低频噪声/
    漂移影响）；它只用于决定 `window_insufficient` 是否允许为 True。

    返回 None（数据不可用）或 dict(insufficient, source='band', f_min, f_max,
    n, f_peak_hz, tail_open_ratio, criterion)。不参与拟合、判决或缓存键。
    """
    try:
        f = np.asarray(f, float)
        z = np.asarray(z, complex)
        if f.size == 0 or f.size != z.size:
            return None
        o = np.argsort(f)
        f = f[o]
        z = z[o]
        y = -z.imag
        if not (np.isfinite(f).all() and np.isfinite(y).all()):
            return None
        ymax = float(np.max(y))
        f_min = float(f[0])
        f_max = float(f[-1])
        n = int(f.size)
        if not (ymax > 0):
            return dict(insufficient=False, source='band', f_min=f_min,
                        f_max=f_max, n=n, f_peak_hz=None,
                        tail_open_ratio=None, criterion='no_capacitive_peak')
        i = int(np.argmax(y))
        at_edge = (i == 0)
        return dict(
            insufficient=bool(at_edge), source='band',
            f_min=round(f_min, 6), f_max=round(f_max, 6), n=n,
            f_peak_hz=round(float(f[i]), 6),
            tail_open_ratio=round(float(y[0] / ymax), 4),
            criterion=('peak_at_f_min' if at_edge else 'peak_inside_window'))
    except Exception:
        return None


def _diagnostics(dec, state, f=None, z=None):
    """Stage D1（语义收紧版）：C 态归因的结构化标记（非互斥；只读，不改判决）。

    数据窗相关证据分三层，互不等价：

      window_risk_candidate_seen  至少一个候选因「弧尾外推」被硬门剔除
                                  （候选级风险，不代表整条谱数据窗不足）
      tail_extrapolation_rejected 其中存在排序值优于 chosen 的被剔除候选
      window_insufficient         仅在有**独立**频段/DRT 证据时为 True：
                                  · dec['window_evidence']['insufficient']（外部
                                    DRT/频段分析注入，如 D4 报告）；或
                                  · 传参 f/z 时由 window_evidence_from_data 计算
                                    （-Im Z 全局峰就在 f_min → 低频弧尾未闭合）
      window_evidence_source      独立证据来源（'band' / 'drt' / 'band+drt' …）；
                                  无独立证据时为 None
      window_note                 仅 window_insufficient 为真时给出限制与补测
                                  建议；0.01 Hz 不是保证充分的固定下限

    其余标记（沿用 D1）：
      parameter_nonidentifiable   参数标准误/贴界/强相关/多起点不稳
      fit_quality_insufficient    优化未收敛或 Rs 偏差等拟合质量问题
      model_mismatch_suspected    上述原因均无法解释的 C 态（疑似候选库失配）

    没有独立证据时，不允许把候选级外推风险写成已确认的数据窗不足。
    """
    gates = dec.get('gates') if isinstance(dec.get('gates'), dict) else {}
    hard_all = []
    for g in gates.values():
        if isinstance(g, dict):
            hard_all.extend(str(x) for x in (g.get('hard') or []))
    g_ch = gates.get(dec.get('chosen'))
    hard_ch = [str(x) for x in ((g_ch or {}).get('hard') or [])] \
        if isinstance(g_ch, dict) else []
    warn_ch = [str(x) for x in ((g_ch or {}).get('warn') or [])] \
        if isinstance(g_ch, dict) else []
    joined_h = ' | '.join(hard_all)
    joined_ch = ' | '.join(hard_ch + warn_ch)
    _param_keys = ('标准误', '不可辨识', '贴界', '贴下界', '多起点不稳',
                   '共线', '重合退化', '参数强相关', '近优多解', '条件数')
    _fitq_keys = ('未收敛', 'Rs 偏差', '优化')
    param = (any(k in joined_ch for k in _param_keys)
             or (state == 'C' and any(k in joined_h for k in _param_keys)))
    fitq = (any(k in joined_ch for k in _fitq_keys)
            or (state == 'C' and any(k in joined_h for k in _fitq_keys)))
    # 候选级外推风险（不是数据窗结论）
    risk_seen = ('弧尾外推' in joined_h) or (
        not gates and '弧尾外推' in str(dec.get('reason') or ''))

    # 独立频段/DRT 证据
    ev = dec.get('window_evidence')
    if not isinstance(ev, dict) and f is not None and z is not None:
        ev = window_evidence_from_data(f, z)
    win = bool(isinstance(ev, dict) and ev.get('insufficient'))
    src = (str(ev.get('source') or 'external')) if win else None

    # 是否存在「被弧尾外推剔掉、但排序指标优于 chosen」的候选
    # 不向 window_note 写入具体 f_c：退化候选会给出 1e-5 Hz 之类的极端外推峰位，
    # 与 DRT 的真实慢过程（~0.027 Hz）不符，容易误导补测决策。
    tail_better = False
    rows = [r for r in (dec.get('ranking') or [])
            if isinstance(r, dict) and r.get('model')]
    chosen = dec.get('chosen')
    ch_val = None
    for r in rows:
        if r.get('model') == chosen:
            for k in ('value', 'bic'):
                try:
                    ch_val = float(r[k])
                except (TypeError, ValueError, KeyError):
                    continue
                if np.isfinite(ch_val):
                    break
            break
    for r in rows:
        g = gates.get(r.get('model'))
        hs = ' | '.join(str(x) for x in ((g or {}).get('hard') or []))
        if '弧尾外推' not in hs:
            continue
        if ch_val is not None:
            for k in ('value', 'bic'):
                try:
                    rv = float(r[k])
                except (TypeError, ValueError, KeyError):
                    continue
                if np.isfinite(rv) and rv < ch_val:
                    tail_better = True
                break

    adopt = dec.get('adopt')
    adopt_failed = isinstance(adopt, dict) and adopt.get('ok') is False
    mismatch = (state == 'C' and (adopt_failed or not
                any(isinstance(g, dict) and not g.get('hard')
                    for g in gates.values()))
                and not (win or risk_seen or tail_better or param or fitq))

    note = None
    if win:
        _extra = ''
        if tail_better:
            _extra = '；且存在因弧尾外推被剔除、排序优于 chosen 的候选'
        note = ('独立频段证据（%s）提示可能存在窗外弛豫过程%s；'
                '建议扩展低频测量范围（常需测至约 0.003 Hz 或更低），'
                '具体下限须结合特征频率与低频稳定性验证，'
                '不能把 0.01 Hz 当作充分条件' % (src or 'external', _extra))
    return dict(
        window_insufficient=bool(win),
        window_risk_candidate_seen=bool(risk_seen),
        window_evidence_source=src,
        tail_extrapolation_rejected=bool(tail_better),
        parameter_nonidentifiable=bool(param),
        fit_quality_insufficient=bool(fitq),
        model_mismatch_suspected=bool(mismatch),
        window_note=note,
    )


# --------------------------------------------------------------------------
# P / X 族替代拟合保护（Track 2 + Stage A，2026-12-27）
#
# P 族（Track 2）：synth140 中 S030_K3_v9 / S084_nested1_v3 被 P 族模型
# （P-2arc-LR / P-arcRL1）当选：两者多起点最优仅占 25%（frac_best=0.25，
# custom 模型只告警不硬剔），BIC 却分别优于最佳非 P 可用候选 19.9 / 40.6。
# 它们不是「P 族真拓扑」，而是数据较弱时的替代拟合；继续给 A 态会让用户
# 误以为拓扑已唯一确定。
# 依据（census_custom_bound_fits / q_bound_ab_new）：真 P 电路且
# frac_best<0.5 的样本，与最佳非 P 可用候选的 BIC 差均 ≥60；阈值 50 有
# 实测间隔，只命中 S030/S084，不误伤真 P。
# X 族（Stage A）：X 模型同样 custom=True，原先这道检查只看 P-*；X chosen
# 若 frac_best<0.5 且与非 X 可用候选 ΔBIC<50，同样不能给 A 态（只读降 B，
# 不改 chosen/BIC/admissible）。另：chosen 为 X 且独立频段证据提示低频
# 窗口不足（window_insufficient）时也降 B（X 的优势常出现在低频窗外/弧尾
# 未闭合的谱上，不能宣称唯一可采纳或反应机理）。
# 设 BMDRT_P_SURROGATE_GUARD=0 可回滚（P 与 X 的两项多起点/替代检查一起关）。
# --------------------------------------------------------------------------
P_SURROGATE_FRAC = 0.5
P_SURROGATE_DBIC = 50.0


def p_surrogate_guard_enabled():
    return os.environ.get('BMDRT_P_SURROGATE_GUARD', '1') not in (
        '', '0', 'false', 'False')


def _p_surrogate_info(dec, chosen, admissible):
    """P/X 族替代拟合诊断：满足则返回 dict，否则 None（纯只读）。"""
    if not p_surrogate_guard_enabled():
        return None
    sc = str(chosen or '')
    if sc.startswith('P-'):
        fam = 'P'
    elif sc.startswith('X-'):
        fam = 'X'
    else:
        return None
    gates = dec.get('gates') if isinstance(dec.get('gates'), dict) else {}
    g = gates.get(chosen)
    if not isinstance(g, dict):
        return None
    try:
        fb = float(g.get('frac_best'))
    except (TypeError, ValueError):
        return None
    if not np.isfinite(fb) or fb >= P_SURROGATE_FRAC:
        return None
    rows = [r for r in (dec.get('ranking') or [])
            if isinstance(r, dict) and r.get('model')]

    def _val(m):
        for r in rows:
            if r.get('model') != m:
                continue
            for k in ('value', 'bic'):
                try:
                    v = float(r.get(k))
                except (TypeError, ValueError):
                    continue
                if np.isfinite(v):
                    return v
            return None
        return None

    b_ch = _val(chosen)
    if b_ch is None:
        return None
    best_alt = None
    for m in (admissible or []):
        if m == chosen or str(m).startswith(fam + '-'):
            continue
        v = _val(m)
        if v is None:
            continue
        if best_alt is None or v < best_alt[1]:
            best_alt = (m, v)
    if best_alt is None:
        return None
    dbic = best_alt[1] - b_ch          # >0：chosen 的 BIC 更好（更低）
    if not np.isfinite(dbic) or dbic >= P_SURROGATE_DBIC:
        return None
    return dict(model=chosen, frac_best=round(fb, 4), alt=best_alt[0],
                alt_bic=round(best_alt[1], 2), chosen_bic=round(b_ch, 2),
                dbic=round(dbic, 1), dbic_limit=P_SURROGATE_DBIC,
                family=fam)


def _window_insufficient_evidence(dec, f=None, z=None):
    """是否已有独立频段/DRT 证据提示低频窗口不足（只读）。"""
    ev = (dec or {}).get('window_evidence')
    if not isinstance(ev, dict) and f is not None and z is not None:
        ev = window_evidence_from_data(f, z)
    return bool(isinstance(ev, dict) and ev.get('insufficient'))


# --------------------------------------------------------------------------
# X 族 chosen 的 A 态附加门槛（P0 shadow 后，2026-12-27）
#
# 背景：shadow 确认 MoO3-环氧化-1V 上 X-QSER-K1-W 以 adoption 3.295 vs
# 门槛 3.312（仅 0.5% 裕量）从 C 擦线变 A，且特殊弧 CPE 指数顶在 1.0000
# 上界、95% CI 越界。X 是宽参数族，若沿用统一 A 态条件，会把「靠少参数
# 或擦线过门槛」的解标成唯一可采纳。这里只对 X-* chosen 加两条只读封顶：
#   (1) 采纳裕量：chosen 的加权 Rwp / 全池最优（ranking 的 rwp_w 最小）
#       > X_STATE_ADOPT_RATIO(=1.4) → 不给 A（adoption 门是 1.5×）；
#   (2) 特殊弧参数告警：warn 含 CPE 接近理想电容(n≥0.98)、95% CI 越界、
#       贴界/贴下界、参数强相关、条件数 → 不给 A（特殊弧参数不可信时
#       连接形式不可采信）。
# 命中只把 A 降 B 并在 state_note / x_state_cap 说明；不改 chosen/BIC/admissible。
# --------------------------------------------------------------------------
X_STATE_ADOPT_RATIO = 1.4
X_CAP_WARN_KEYS = ('CPE 指数接近理想电容', 'CI 越界', '贴界', '贴下界',
                   '参数强相关', '条件数')


def x_state_cap_reasons(dec, chosen):
    """X 族 chosen 的 A 态封顶原因列表（空 = 不封顶）；纯只读。"""
    if not chosen or not str(chosen).startswith('X-'):
        return []
    out = []
    rows = [r for r in ((dec or {}).get('ranking') or [])
            if isinstance(r, dict) and r.get('model')]
    vals = {}
    for r in rows:
        try:
            v = float(r.get('rwp_w'))
        except (TypeError, ValueError):
            continue
        if np.isfinite(v):
            vals[str(r['model'])] = v
    if vals and str(chosen) in vals:
        best = min(vals.values())
        if best > 0:
            ratio = vals[str(chosen)] / best
            if ratio > X_STATE_ADOPT_RATIO:
                out.append(f'加权 Rwp 为全池最优的 {ratio:.2f}×'
                           f'（>{X_STATE_ADOPT_RATIO:g}×，采纳裕量不足）')
    gates = (dec or {}).get('gates')
    g = gates.get(chosen) if isinstance(gates, dict) else None
    ws = [str(x) for x in ((g or {}).get('warn') or [])] if isinstance(g, dict) else []
    hit = []
    for x in ws:
        for k in X_CAP_WARN_KEYS:
            if k in x and k not in hit:
                hit.append(k)
    if hit:
        out.append('特殊弧参数告警：' + '、'.join(hit))
    return out


def simple_rank_key(m, fits):
    """ΔBIC<6 等价带内的简约优先排序键。

    X 族模型名里的 K 不参与跨族比较：`_k_of('X-QSER-K2-ZARC-W')=2`，而
    `P-*`/`N-*`/`T*` 的 `_k_of` 为 None(→99)，原实现会让 X 在等价带内无
    条件压过 P/N/T（S116_p40_v5：X-QSER-K2-W BIC 差 +4.1 却把 P-arcRL 换掉）。
    把 X 的 K 视为 None（与 P/N/T 同档），X 仍按扩散档/with_L/BIC 与 X 内部
    比较；对未含 X 的 205 条基线零变化（实测 0/59 等价集合改变）。
    """
    md = MODELS.get(m, {})
    k = None if str(m).startswith('X-') else _k_of(m)
    return (k if k is not None else 99,
            0 if not md.get('diffusion') else 1,
            1 if md.get('with_L') else 0,
            fits[m]['bic'])


def result_state(dec, f=None, z=None):
    """dec（或 /api/results 的一行旧结果）→ 四态 + 候选集合。只读，不改判决。

    返回 dict(state, state_label, state_note, admissible, equivalent, diagnostics)：
      · admissible：通过数值硬门（无 gates.hard；旧结果看 ranking.verdict）
        且有 BIC/排序值的候选，按 BIC 升序（贝叶斯路径按 RMSE）
      · equivalent：state=B 的依据——除 chosen 外，与 chosen 的 |ΔBIC|<6 的
        可用候选（仅 BIC 口径路径计算；贝叶斯 RMSE 口径不做 ΔBIC 等价）
      · diagnostics：只读归因标记（见 _diagnostics）。传 f/z 时可用纯数据
        频段证据判定 window_insufficient；不传则仅当 dec 已带 window_evidence
        时才算独立证据，否则该标记为 False。
    """
    dec = dec or {}
    # task 7：窗口证据（仅用测量数据的频段诊断）随结果一起返回/落盘。
    # 优先用外部注入的 dec['window_evidence']（如 DRT 报告），否则由 f/z 现算
    # （-Im Z 全局峰落在 f_min → 低频弧尾未闭合、窗口不足）。只读，不改判决。
    _ev = dec.get('window_evidence')
    if not isinstance(_ev, dict) and f is not None and z is not None:
        try:
            _ev = window_evidence_from_data(f, z)
        except Exception:
            _ev = None
    chosen = dec.get('chosen')
    if chosen in ('NONE', '', None):
        chosen = None
    winner = dec.get('winner')
    if winner in ('NONE', ''):
        winner = None
    adopt = dec.get('adopt')
    adopt_failed = isinstance(adopt, dict) and adopt.get('ok') is False
    # 贝叶斯路径：selection_status 非 converged 表示采样门禁未过
    sel = dec.get('selection_status')
    samp_failed = bool(sel) and str(sel) != 'converged'
    gates = dec.get('gates') if isinstance(dec.get('gates'), dict) else {}
    rows = [r for r in (dec.get('ranking') or [])
            if isinstance(r, dict) and r.get('model')]

    def _num(r):
        for k in ('value', 'bic'):
            v = r.get(k)
            try:
                fv = float(v)
            except (TypeError, ValueError):
                continue
            if np.isfinite(fv):
                return fv
        return None

    def _hard(m, r):
        g = gates.get(m)
        if isinstance(g, dict):
            return bool(g.get('hard'))
        return str(r.get('verdict') or '').startswith(('剔除', '回退', '未收敛'))

    metric = str((rows[0].get('metric') if rows else '') or 'BIC')
    adm = []
    for r in rows:
        m = r.get('model')
        v = _num(r)
        if _hard(m, r) or v is None:
            continue
        adm.append((v, m))
    adm.sort(key=lambda t: (t[0], str(t[1])))
    admissible = [m for _, m in adm]

    ch_ok = bool(chosen) and not adopt_failed and not samp_failed
    if chosen:
        g = gates.get(chosen)
        if isinstance(g, dict) and g.get('hard'):
            ch_ok = False
    row_ch = None
    if chosen:
        row_ch = next((r for r in rows if r.get('model') == chosen), None)
        if row_ch is not None and str(row_ch.get('verdict') or '').startswith(
                ('剔除', '回退')):
            ch_ok = False
        if rows and chosen not in admissible:
            ch_ok = False

    equivalent = []
    if ch_ok and chosen and row_ch is not None and metric.upper() == 'BIC':
        b_ch = _num(row_ch)
        if b_ch is not None:
            for v, m in adm:
                if m != chosen and abs(v - b_ch) < STATE_EQUIV_DBIC:
                    equivalent.append(m)

    surrogate = None
    if ch_ok and chosen:
        try:
            surrogate = _p_surrogate_info(dec, chosen, admissible)
        except Exception:
            surrogate = None
    x_win = False
    x_cap = []
    if ch_ok and chosen and str(chosen).startswith('X-'):
        try:
            x_win = _window_insufficient_evidence(dec, f, z)
        except Exception:
            x_win = False
        try:
            x_cap = x_state_cap_reasons(dec, chosen)
        except Exception:
            x_cap = []
    if ch_ok:
        state = 'B' if (equivalent or surrogate or x_win or x_cap) else 'A'
    elif rows or winner or chosen:
        state = 'C'
    else:
        state = 'D'

    # ---- 人话说明（只用于展示，不写回 reason）----
    if state == 'A':
        nxt = next((m for _, m in adm if m != chosen), None)
        gap = ''
        b_ch = _num(row_ch) if row_ch is not None else None
        b2 = next((v for v, m in adm if m == nxt), None) \
            if nxt is not None else None
        if b_ch is not None and b2 is not None:
            gap = f'（与次优可用候选 {nxt} 的 ΔBIC={b2 - b_ch:.1f}）'
        note = f'唯一可采纳：{chosen} 通过全部门禁{gap}'
    elif state == 'B':
        _sfam = (surrogate or {}).get('family', 'P')
        _is_x = (_sfam == 'X')
        _fam_name = 'X 族特殊连接拟合' if _is_x else 'P 族替代拟合'
        _alt_txt = '最佳非 X 可用候选' if _is_x else '最佳非 P 可用候选'
        _tail = ('特殊连接形式不等于反应机理，过程归属不可采信，'
                 '仅作等效经验拟合，建议增加起点/换初值复核') if _is_x else (
                 '拓扑不可采信，仅作等效经验拟合，建议增加起点/换初值复核')
        if surrogate and not equivalent:
            note = (f'{_fam_name}（{chosen} 多起点不稳，frac_best='
                    f'{surrogate["frac_best"]:.2f}；{_alt_txt} '
                    f'{surrogate["alt"]} 的 ΔBIC={surrogate["dbic"]:+.1f}，'
                    f'<{P_SURROGATE_DBIC:g} 未排除）；{_tail}'
                    + ('；且低频窗口不足，慢过程可能依赖窗外外推'
                       if x_win else '')
                    + ('；' + '；'.join(x_cap) if x_cap else ''))
        elif surrogate and equivalent:
            eq = '、'.join(equivalent[:4]) + ('…' if len(equivalent) > 4 else '')
            note = (f'多个候选等价 + {_fam_name}：{chosen}（frac_best='
                    f'{surrogate["frac_best"]:.2f}）与 {eq} 的 ΔBIC<'
                    f'{STATE_EQUIV_DBIC:g}，且{_alt_txt} '
                    f'{surrogate["alt"]} 的 ΔBIC={surrogate["dbic"]:+.1f}'
                    f'<{P_SURROGATE_DBIC:g}；当前取 {chosen} 仅作等效经验拟合，'
                    + ('特殊连接形式不等于反应机理，过程归属不可采信'
                       if _is_x else '拓扑不可采信')
                    + ('；且低频窗口不足' if x_win else '')
                    + ('；' + '；'.join(x_cap) if x_cap else ''))
        elif x_win or x_cap:
            parts = []
            if x_win:
                parts.append('低频窗口不足：慢过程峰未在测量窗口内闭合，'
                             '参数/连接形式可能依赖窗外外推')
            if x_cap:
                parts.append('；'.join(x_cap))
            note = (f'X 族特殊连接拟合但证据不足以给 A（{chosen}）：'
                    + '；'.join(parts)
                    + '；当前仅作等效经验拟合，不得当作唯一可采纳结论或'
                      '反应机理证据')
        else:
            eq = '、'.join(equivalent[:4]) + ('…' if len(equivalent) > 4 else '')
            note = (f'多个候选等价：{chosen} 与 {eq} 的 ΔBIC<'
                    f'{STATE_EQUIV_DBIC:g}，当前数据无法区分（当前按简约优先取 {chosen}）')
    elif state == 'C':
        if adopt_failed:
            note = (f'拟合最优但不可采纳：{adopt.get("model") or chosen} 未过采纳门槛'
                    f'（加权 Rwp {adopt.get("rwp_w")}% vs 池最优 '
                    f'{adopt.get("best")}%，{adopt.get("ratio")}×）；'
                    '参数不要引用，建议扩池或检查数据质量')
        elif samp_failed:
            note = (f'拟合最优但不可采纳：{chosen} 采样门禁未过'
                    f'（selection_status={sel}）；参数不要引用，'
                    '建议加预算重跑或扩池')
        elif chosen:
            _hs = ((gates.get(chosen) or {}).get('hard')
                   if isinstance(gates.get(chosen), dict) else None) or []
            note = (f'拟合最优但不可采纳：{chosen} 被门禁剔除'
                    f'（{"/".join(map(str, _hs)) or "见理由"}）；'
                    '建议扩池或检查数据质量')
        else:
            _r = str(dec.get('reason') or '').strip()
            note = ('拟合最优但不可采纳：'
                    + (_r[:80] if _r else '无候选通过门禁')
                    + '；建议扩池或检查数据质量')
    else:
        note = '当前模型库无法解释：没有可用的候选结果'

    return dict(state=state, state_label=STATE_LABELS[state],
                state_note=note, admissible=admissible, equivalent=equivalent,
                surrogate=surrogate, x_window_risk=bool(x_win),
                x_state_cap=(list(x_cap) if x_cap else None),
                diagnostics=_diagnostics(dec, state, f=f, z=z),
                window_evidence=(dict(_ev) if isinstance(_ev, dict) else None))


def _effective_bounds(md, f, z):
    """模型参数的有效上下界 (lo, hi)：callable bounds 按该谱 w,z 求值。

    取不到（f 缺失 / bounds 形态不符 / 求值异常）时返回 (None, None)。
    """
    bnd = (md or {}).get('bounds')
    if bnd is None:
        return None, None
    if callable(bnd):
        if f is None:
            return None, None
        try:
            w = 2 * np.pi * np.asarray(f, float)
            b = bnd(w, np.asarray(z))
        except Exception:
            return None, None
    else:
        b = bnd
    if not (isinstance(b, (tuple, list)) and len(b) == 2):
        return None, None
    return b[0], b[1]


# ---------------------------------------------------------------------------
# 逐门纯函数（task 2b：decide 拆分为纯函数）
#
# 每个 gate_* 只读候选的拟合结果与上下文，返回 hard / warn 列表，不修改输入、
# 不写全局。decide() 只做编排：按原顺序组合各门、按原阈值选模、组装 ranking。
# 判据、文案、阈值与原 decide() 逐条一致；行为不变，便于单测与后续联合分析层
# 在多谱证据上复用同一套门。
# ---------------------------------------------------------------------------
def _rs_ref_bad(z, f=None):
    """高频感抗端判定：最高 3 点 Im Z>0 过半 → rs_hf 参考被 ωL 抬高。

    此时 Rs 偏差门降级为告警，不硬剔（见 decide docstring 第 3 条）。
    """
    _zf = np.asarray(z)
    if f is not None:
        _zf = _zf[np.argsort(np.asarray(f, float))]
    return bool(_zf.size >= 3 and int(np.sum(_zf[-3:].imag > 0)) >= 2)


def _gate_skipped(dg):
    """剪枝跳过（C4 / BIC 前瞻）的候选直接硬剔，理由沿用 skip_reason。"""
    if dg.get('skipped', False):
        return [dg.get('skip_reason') or 'C4 剪枝跳过']
    return []


def _gate_convergence(dg):
    """优化器未收敛 → 硬剔；文案带 status/nfev/message 与未收敛起点数。"""
    _op = dg.get('opt') or {}
    if _op and _op.get('converged') is False:
        return [f"优化未收敛（status={_op.get('status')} "
                f"nfev={_op.get('nfev')}：{_op.get('message') or ''}"
                f"）｜起点未收敛 {_op.get('n_unconv')}/{_op.get('n_starts')}"]
    return []


def _gate_rs_deviation(dg, p, md_, rs_hf, rs_ref_bad):
    """Rs 偏差门：>RS_DEV_HARD 硬剔（高频感抗端降级告警），>RS_DEV_WARN 告警。

    返回 (hard, warn, rs_dev)。自定义拓扑没有 Rs 参数名约定，用模型在最高频
    处的实部作 Rs；其余取 params['Rs']。
    """
    if md_.get('custom'):
        zm_ = dg.get('zmodel')
        rs = (float(np.real(np.asarray(zm_)[-1]))
              if zm_ is not None and len(zm_) else np.nan)
    else:
        rs = p.get('Rs', np.nan)
    rs_dev = 100*(rs-rs_hf)/rs_hf if rs_hf else np.nan
    hard, warn = [], []
    if np.isfinite(rs_dev) and abs(rs_dev) > RS_DEV_HARD:
        if rs_ref_bad:
            warn.append(f'高频感抗端：Rs 偏差 {rs_dev:+.1f}%（rs_hf 参考可能'
                        '被 ωL 抬高，降级为告警，不硬剔）')
        else:
            hard.append(f'Rs 偏差 {rs_dev:+.1f}% >{RS_DEV_HARD:g}%')
    elif np.isfinite(rs_dev) and abs(rs_dev) > RS_DEV_WARN:
        warn.append(f'Rs 偏差 {rs_dev:+.1f}%')
    return hard, warn, rs_dev


def _gate_r_upper(md_, p, f, z):
    """电阻支路贴上界（R 退化为开路/纯电抗）→ 硬剔，参数不可辨识。"""
    _pnb = md_.get('param_names') or []
    _, _hib = _effective_bounds(md_, f, z)
    hard = []
    if _pnb and _hib is not None and len(_pnb) <= len(_hib):
        for _nm, _h in zip(_pnb, _hib):
            _v = p.get(_nm)
            if _v is None:
                continue
            if not (re.fullmatch(r'R\d+', str(_nm)) or _nm == 'Rs'):
                continue
            if (_h is not None and float(_h) > 0
                    and float(_v) >= float(_h)*(1 - 1e-3)):
                hard.append(f'{_nm} 贴上界（电阻支路退化为开路/纯电抗，'
                            f'参数不可辨识）')
    return hard


def _gate_custom_bounds(md_, dg):
    """自定义拓扑：非电阻参数贴上界 / 任意参数贴下界 → 告警（最多 3 条）。"""
    warn = []
    if md_.get('custom') and dg.get('p') is not None:
        pn2 = md_.get('param_names') or []
        bnd = md_.get('bounds')
        if (isinstance(bnd, (tuple, list)) and len(bnd) == 2
                and len(bnd[0]) == len(pn2) == len(dg['p'])):
            hits = []
            for nm2, v2, h2, l2 in zip(pn2, dg['p'], bnd[1], bnd[0]):
                _is_r = bool(re.fullmatch(r'R\d+', str(nm2))) or nm2 == 'Rs'
                if h2 > 0 and v2 >= h2*(1 - 1e-3):
                    if not _is_r:
                        hits.append(f'{nm2} 贴上界 {h2:.3g}（该支路近乎开路/失效）')
                elif l2 and (v2 <= l2*(1 + 1e-3) if l2 > 0
                             else v2 <= l2*(1 - 1e-3)):
                    hits.append(f'{nm2} 贴下界 {l2:.3g}（该元件退化成短路）')
            if hits:
                warn.extend(hits[:3])
    return warn


def _gate_cpe_index(p):
    """CPE 指数门：≤0.32 或 >1.0 硬剔；≥0.98 告警（降维交给 ΔBIC/RWP）。"""
    # 用 _cpe_index_name，别再用 len(kk)==2 的土判据：n_b 会被漏掉
    ns = [v for kk, v in p.items() if _cpe_index_name(kk)]
    hard, warn = [], []
    if any(v <= 0.32 or v > 1.0 for v in ns):
        hard.append('CPE 指数贴界')
    elif any(v >= 0.98 for v in ns):
        warn.append(f'CPE 指数接近理想电容（n={max(ns):.4f}≥0.98），'
                    f'降维待 ΔBIC/RWP 证据判定')
    return hard, warn


def _gate_param_bounds(dg):
    """Q 贴界 / Rs 贴下界 / 弧 R 贴下界 → 硬剔（弧退化成短路/纯电阻）。"""
    hard = []
    if dg.get('q_bound', False):
        hard.append('Q 贴界（对数空间）')
    if dg.get('rs_at_lo', False):
        hard.append('Rs 贴下界（某弧退化成纯电阻抢走 Rs）')
    # 弧退化：某弧的 R 贴上界（开路）或下界（短路）——判据是参数自己的
    # bounds，不是相关系数（见原注释）。
    _alo = dg.get('arc_at_lo') or []
    if _alo:
        hard.append(('/'.join(_alo) + ' 贴下界（该弧退化成短路，'
                     '参数不被数据需要）'))
    return hard


def _gate_multistart(md_, dg):
    """多起点稳定性：frac_best<0.5 对 NA 族硬剔；custom 拓扑只告警。"""
    hard, warn = [], []
    if dg.get('frac_best', 1.0) < 0.5:
        if md_.get('custom'):
            warn.append(f'多起点不一致（最优解占 {dg.get("frac_best", 0):.0%}，'
                        '自定义拓扑初值不适用，建议换起点复核）')
        else:
            hard.append(f'多起点不稳（最优起点占比 {dg.get("frac_best", 0):.2f}）')
    return hard, warn


def _gate_rel_se(dg):
    """电阻相对标准误门：>50% 硬剔（不可辨识），>20% 告警；Q/n/σ 不设门。"""
    hard, warn = [], []
    for nm3, v3 in (dg.get('rel_se') or {}).items():
        if not nm3.startswith('R') or not np.isfinite(v3):
            continue          # Rs / R1../ Rct / Rw1 / Rws1；Q、n、σ 不设门
        if v3 > 0.5:
            hard.append(f'{nm3} 标准误 ±{100*v3:.0f}%（该电阻不可辨识）')
        elif v3 > 0.2:
            warn.append(f'{nm3} 标准误 ±{100*v3:.0f}%')
    return hard, warn


def _gate_condition_ci_corr(dg, md_):
    """条件数 / 95% CI 越界 / 跨元件强相关 → 只告警，不改判型。"""
    warn = []
    cnd = dg.get('cond_number')
    if cnd is not None and np.isfinite(cnd) and cnd > 1e6:
        warn.append(f'条件数 {cnd:.1e}（参数尺度病态，CI 可能偏窄）')
    _cio = dg.get('ci_outside') or []
    _pn3 = md_.get('param_names') or []
    _bad_ci = [_pn3[i] for i, v in enumerate(_cio)
               if v and i < len(_pn3)]
    if _bad_ci:
        warn.append('95% CI 越界：' + '/'.join(_bad_ci[:4]) + '（区间不可靠）')
    if dg.get('max_corr', 0.0) >= 0.99:
        ct = dg.get('corr_top')
        # 同一弧的 Q↔n 天生共线，不弹告警；跨元件共线才提示。
        _a, _b = (ct[0], ct[1]) if ct else ('', '')
        _same_arc_qn = (len(_a) == 2 and len(_b) == 2
                        and {_a[0], _b[0]} == {'Q', 'n'}
                        and _a[1:] == _b[1:])
        if not _same_arc_qn:
            warn.append('参数强相关' + (f'（{_a}↔{_b} ρ={ct[2]:.4f}）'
                                       if ct else ''))
    return warn


def _gate_tau_separation(p, m):
    """多弧 τ 间距门（<0.5 dec 判重合退化 → 硬剔）。返回 (hard, tau_sep, ids, taus)。"""
    ids, taus = _tau_list(p, m)
    tau_sep = (max(np.log10(max(taus)/min(taus)), 0.0) if len(taus) >= 2
               and min(taus) > 0 else np.nan)
    hard = []
    if len(taus) >= 2 and np.isfinite(tau_sep) and tau_sep < 0.5:
        hard.append(f'多弧 τ 间距 {tau_sep:.2f} dec 重合退化')
    return hard, tau_sep, ids, taus


def _gate_peak_out(ids, taus, f_lo, f_hi):
    """峰位出窗只记录（不淘汰）：逐个 τ 的特征频率是否在测量窗外。"""
    peak_out = []
    if f_lo is not None and len(taus):
        for i, t in zip(ids, taus):
            f0 = 1.0/(2*np.pi*t)
            if f0 < f_lo:
                peak_out.append(f'R{i}/Q{i} 峰位 {f0:.3g} Hz < f_min')
            elif f0 > f_hi:
                peak_out.append(f'R{i}/Q{i} 峰位 {f0:.3g} Hz > f_max')
    return peak_out


def _gate_tail_extrapolation(p, m, arc_closed, allow_extrapolate, f_lo):
    """弧未闭合时「最慢过程峰位 < f_min/2」→ 硬剔（纯外推）。"""
    if not arc_closed and not allow_extrapolate:
        _ts = _slow_tau(p, m)
        if _ts and f_lo:
            _fa = 1.0/(2*np.pi*_ts)
            if _fa < f_lo/2.0:
                return [f'弧尾外推（最慢过程峰位 {_fa:.3g} Hz < '
                        f'f_min/2={f_lo/2:.3g} Hz）']
    return []


def _gate_x_features(m, p, md_, f, win_shadow):
    """X 族特殊弧诊断：返回 (warn, x_features)，不适用 V 的 τ 间距门并写明。"""
    warn = []
    _xd = None
    if md_.get('family') == 'X':
        _xd = _x_feature_diag(m, p, 2*np.pi*np.asarray(f, float)
                              if f is not None else None, md_)
        if _xd.get('overlap_dec') is not None and _xd['overlap_dec'] < 1.0:
            warn.append(_xd['note'])
            if win_shadow:
                warn.append('X 特殊弧形式 τ 已纳入统一窗口/间距门（shadow）')
        else:
            if win_shadow:
                warn.append('X 特殊弧形式 τ 已纳入统一窗口/间距门（shadow）：'
                            '弧尾外推与 τ 间距门按 V 同口径执行')
            else:
                warn.append('X 特殊弧 τ_form 仅形式对照，不作物理 ZARC 时间常数；'
                            'V 的弧间 τ 间距门对本拓扑不适用（已跳过）')
    return warn, _xd


def candidate_gate(m, dg, ctx):
    """逐候选体检（纯函数，task 2b）。

    输入：候选名 m、拟合结果 dg（只读）、上下文 ctx（rs_hf / rs_ref_bad /
    usurp / f_lo / f_hi / f / z / arc_closed / allow_extrapolate / win_shadow /
    f_peak 相关）。输出与旧 decide() 内联构建的 diag[m] 完全同构：
    hard / warn / peak_out / tau_sep / rs_dev / signature / x_features /
    frac_best（+ win_shadow 时的 candidate_window）。不修改 dg / ctx。
    """
    p = dg.get('params') or {}
    md_ = MODELS.get(m) or {}
    hard, warn = [], []
    hard += _gate_skipped(dg)
    hard += _gate_convergence(dg)
    _h, _w, rs_dev = _gate_rs_deviation(
        dg, p, md_, ctx['rs_hf'], ctx['rs_ref_bad'])
    hard += _h
    warn += _w
    hard += _gate_r_upper(md_, p, ctx['f'], ctx['z'])
    warn += _gate_custom_bounds(md_, dg)
    _h, _w = _gate_cpe_index(p)
    hard += _h
    warn += _w
    hard += _gate_param_bounds(dg)
    if m in ctx['usurp']:
        hard.append(ctx['usurp'][m])
    _h, _w = _gate_multistart(md_, dg)
    hard += _h
    warn += _w
    _h, _w = _gate_rel_se(dg)
    hard += _h
    warn += _w
    warn += _gate_condition_ci_corr(dg, md_)
    _h, tau_sep, ids, taus = _gate_tau_separation(p, m)
    hard += _h
    peak_out = _gate_peak_out(ids, taus, ctx['f_lo'], ctx['f_hi'])
    hard += _gate_tail_extrapolation(
        p, m, ctx['arc_closed'], ctx['allow_extrapolate'], ctx['f_lo'])
    _w, _xd = _gate_x_features(m, p, md_, ctx['f'], ctx['win_shadow'])
    warn += _w
    # 多解诊断：纯告警，不剔除。见 _signature_diagnose 注释。
    _sig = _signature_diagnose(dg, m)
    if _sig:
        warn.append(_sig)
    try:
        _fb = (float(dg['frac_best'])
               if dg.get('frac_best') is not None
               and np.isfinite(float(dg['frac_best'])) else None)
    except (TypeError, ValueError):
        _fb = None
    _de = dict(hard=hard, warn=warn, peak_out=peak_out,
               tau_sep=tau_sep, rs_dev=rs_dev,
               signature=_sig, x_features=_xd, frac_best=_fb)
    if ctx['win_shadow']:
        _de['candidate_window'] = (
            candidate_window_evidence(m, p, ctx['f'])
            if ctx['f'] is not None else None)
    return _de


# ---------------------------------------------------------------------------
# Q8：review_required 硬门定向复核（纯判据部分；拟合执行在 fit_pipeline）
# ---------------------------------------------------------------------------
#: 复核策略版本；阈值改动需同步更新 rule_fingerprint（已纳入具名常量）
GATE_REVIEW_POLICY = 'gate_review_v1'
#: 触发“明显优于当前可采纳”的 BIC 改善下限（与 ΔBIC<6 竞争带同刻度）
GATE_REVIEW_DBIC_MIN = 6.0
#: 触发“明显优于当前可采纳”的加权 Rwp 相对改善下限（3%）
GATE_REVIEW_RWP_GAIN_MIN = 0.03
#: 单谱单次调用最多复核的候选数（按 BIC 升序取前 N）
GATE_REVIEW_MAX_MODELS = 2
#: 单条谱跨所有批次累计最多复核的候选数（防分批累计超限）
GATE_REVIEW_MAX_PER_SPECTRUM = 3
#: 复核起点数下限与上限（取 max(MIN, 2*原起点数)，封顶 MAX）
GATE_REVIEW_MIN_STARTS = 16
GATE_REVIEW_MAX_STARTS = 32

#: 可复核硬门：与优化盆地/起点预算/局部参数辨识相关，加起点或局部精修
#: 有可能给出不同结论。贴界（Q/CPE/R/Rs）、Rs 偏差、τ 间距退化、弧尾外推、
#: 扩散顶替（usurp）、C4/前瞻跳过等结构性/物理性硬门**不进入复核**。
_RE_REVIEWABLE_SE = re.compile(r'^R\w*\s+标准误\s+±')


def gate_review_enabled():
    """Q8 总开关：默认开；BMDRT_GATE_REVIEW=0/false/no/off 回滚（不复核、不写 gate_review）。"""
    import os as _os
    return str(_os.environ.get('BMDRT_GATE_REVIEW', '1')).strip().lower() not in (
        '0', 'false', 'no', 'off')


def reviewable_hard_split(hard):
    """把 hard 列表拆成 (reviewable, blocking)。

    blocking 非空表示该候选含有不能靠加起点洗掉的结构性硬门——不进入复核
    （避免用更多起点去碰贴界/外推门，也避免复核后仍被其余硬门拦下而白跑）。
    """
    rev, blk = [], []
    for h in (hard or []):
        hs = str(h)
        if (hs.startswith('多起点不稳') or hs.startswith('优化未收敛')
                or _RE_REVIEWABLE_SE.search(hs)):
            rev.append(hs)
        else:
            blk.append(hs)
    return rev, blk


def _brief_model(m, fits, gates):
    r = fits.get(m) or {}
    g = (gates or {}).get(m) or {}
    bic = r.get('bic')
    rwp = r.get('rwp_w')
    return dict(
        model=m,
        bic=(round(float(bic), 3) if bic is not None and np.isfinite(bic) else None),
        rwp_w=(round(float(rwp), 4) if rwp is not None and np.isfinite(rwp) else None),
        hard=[str(x) for x in (g.get('hard') or [])],
    )


def gate_review_select(fits, dec, max_models=GATE_REVIEW_MAX_MODELS):
    """纯函数：从当前 fits / dec 挑出需要 review_required 的候选并给三态快照。

    触发条件（针对“有硬门、且全部硬门属于可复核类”的候选）：
      - 有可采纳参考 best_adm（BIC 最小的过硬门候选）时：
        候选 BIC 比 best_adm 好 ≥ GATE_REVIEW_DBIC_MIN（6），**或**
        候选 rwp_w 比 best_adm 相对低 ≥ GATE_REVIEW_RWP_GAIN_MIN（3%）；
      - 无可采纳候选时（ok 为空）：按 BIC 升序取满足可复核硬门的候选，
        触发标签 'no_admissible'。
    已在 fits[m]['gate_review'] 留有记录的模型不重复复核（跨批次 prefit 复用）。
    返回 dict(best_fit=..., best_admissible=..., candidates=[...],
              skipped_nonreviewable=[...])。
    """
    fits = fits or {}
    gates = (dec or {}).get('gates') or {}
    cand_fitted = [m for m, r in fits.items()
                   if isinstance(r, dict) and not r.get('skipped')
                   and not r.get('error') and r.get('p') is not None
                   and r.get('bic') is not None and np.isfinite(r['bic'])]
    cand_fitted.sort(key=lambda m: (float(fits[m]['bic']), m))
    best_fit = _brief_model(cand_fitted[0], fits, gates) if cand_fitted else None

    adm = [m for m in cand_fitted if not ((gates.get(m) or {}).get('hard'))]
    if adm:
        # best_adm 按 BIC 取最低（不用 chosen：chosen 带 ΔBIC<6 简约优先，
        # 若拿 chosen 当参考，会把仅与 chosen 同带但输给 best_adm 的模型也拉来复核）
        best_adm_m = min(adm, key=lambda m: (float(fits[m]['bic']), m))
        best_adm = _brief_model(best_adm_m, fits, gates)
        ref_bic = float(fits[best_adm_m]['bic'])
        ref_rwp = fits[best_adm_m].get('rwp_w')
        ref_rwp = (float(ref_rwp) if ref_rwp is not None
                   and np.isfinite(ref_rwp) and ref_rwp > 0 else None)
    else:
        best_adm, best_adm_m, ref_bic, ref_rwp = None, None, None, None

    picked, skipped_blk = [], []
    for m in cand_fitted:
        if m in adm:
            continue
        if isinstance(fits[m].get('gate_review'), dict):
            continue                      # 已复核过（可能来自前一批次）
        hard = (gates.get(m) or {}).get('hard') or []
        if not hard:
            continue
        _rev, blk = reviewable_hard_split(hard)
        if blk:
            skipped_blk.append(m)
            continue
        r = fits[m]
        dbic_gain = (float(ref_bic - r['bic']) if ref_bic is not None else None)
        rwp = r.get('rwp_w')
        rwp_gain_pct = (100.0 * (ref_rwp - float(rwp)) / ref_rwp
                        if (ref_rwp is not None and rwp is not None
                            and np.isfinite(rwp)) else None)
        tags = []
        if ref_bic is None:
            tags.append('no_admissible')
        else:
            if dbic_gain is not None and dbic_gain >= GATE_REVIEW_DBIC_MIN:
                tags.append('bic_gain')
            if (rwp_gain_pct is not None
                    and rwp_gain_pct >= 100.0 * GATE_REVIEW_RWP_GAIN_MIN):
                tags.append('rwp_gain')
        if not tags:
            continue
        picked.append(dict(
            model=m, triggers=tags,
            dbic_gain=(round(dbic_gain, 3) if dbic_gain is not None else None),
            rwp_gain_pct=(round(rwp_gain_pct, 2)
                          if rwp_gain_pct is not None else None),
            before=_brief_model(m, fits, gates),
            frac_best_before=r.get('frac_best'),
        ))
    picked.sort(key=lambda c: (float(fits[c['model']]['bic']), c['model']))
    already = sum(1 for r in fits.values()
                  if isinstance(r, dict)
                  and isinstance(r.get('gate_review'), dict))
    budget = max(0, min(int(max_models),
                        GATE_REVIEW_MAX_PER_SPECTRUM - already))
    return dict(
        policy=GATE_REVIEW_POLICY,
        best_fit=best_fit,
        best_admissible=best_adm,
        reference_model=best_adm_m,
        candidates=picked[:budget],
        n_triggered_total=len(picked),
        already_reviewed=already,
        skipped_nonreviewable=skipped_blk[:8],
    )


def build_gate_review_summary(fits, dec, wall_s=0.0, new_models=None):
    """汇总三态诊断：best_fit / best_admissible / review_candidate（含跨批次累计记录）。"""
    fits = fits or {}
    gates = (dec or {}).get('gates') or {}
    sel = gate_review_select(fits, dec, max_models=0)   # 只取三态快照
    records = []
    for m, r in fits.items():
        if isinstance(r, dict) and isinstance(r.get('gate_review'), dict):
            records.append(r['gate_review'])
    def _rec_key(x):
        b = (x.get('before') or {}).get('bic')
        return (b if b is not None else float('inf'), x.get('model') or '')
    records.sort(key=_rec_key)
    reviewed_models = [x['model'] for x in records]
    rescued = [x['model'] for x in records if x.get('outcome') == 'rescued']
    out = dict(
        policy=GATE_REVIEW_POLICY,
        best_fit=sel['best_fit'],
        best_admissible=sel['best_admissible'],
        chosen=dec.get('chosen'),
        review_candidate=(reviewed_models[0] if reviewed_models else None),
        review_candidates=reviewed_models,
        rescued_models=rescued,
        n_reviewed=len(records),
        n_rescued=len(rescued),
        new_reviewed=list(new_models or []),
        wall_s=round(float(wall_s), 3),
        candidates=records,
    )
    # 同步到逐候选 gates，便于候选卡片/导出直接读
    for x in records:
        m = x.get('model')
        if isinstance(gates.get(m), dict):
            gates[m]['review'] = dict(
                outcome=x.get('outcome'), triggers=x.get('triggers'),
                after_hard=(x.get('after') or {}).get('hard'))
    dec['gates'] = gates
    return out


def _no_admissible_reason(order, fits, winner, diag):
    """全部候选被硬门拦下时的 reason（不给假答案，winner 照常返回）。"""
    _others = [m for m in order if m != winner][:2]
    return (f'无候选通过可用门（共 {len(order)} 条）：BIC 最优 {winner} 被剔除：'
            + '/'.join(diag[winner]['hard'])
            + ('；' + '；'.join(f'{m}: {"/".join(diag[m]["hard"])}'
                                for m in _others) if _others else '')
            + '；建议换起点或放宽约束后复核')


def _select_admissible(order, fits, ok, diag, winner):
    """从通过硬门的候选里选模（纯函数）：BIC 近优带内简约优先 + 跨 K 聚合。

    返回 (chosen, reason)。逻辑与阈值与旧 decide() 逐条一致：
      - close = 可用候选中 BIC 在 bic_w + 6 以内的集合；
      - 简约优先 simple_rank_key（K 小、无扩散、无 L）；
      - 同族跨 K 聚合 _kaggr_decide 仅在「增 K 无实质收益」且 K 更小时采用；
      - reason 汇总：简约优先说明、告警、BIC 最优/更优被硬门剔除点名、peak_out。
    """
    bic_w = min(fits[m]['bic'] for m in ok)
    best_ok = min(ok, key=lambda m: fits[m]['bic'])
    close = [m for m in ok if fits[m]['bic'] - bic_w < 6]
    chosen = min(close, key=lambda m: simple_rank_key(m, fits))
    w = diag[chosen]['warn']
    reason = ('BIC 近优集合内简约优先'
              if chosen != best_ok else 'BIC 最优且通过可用门')
    if chosen != best_ok:
        reason += (f'（{chosen} 与可用最优 {best_ok} ΔBIC='
                   f'{fits[chosen]["bic"]-bic_w:.1f}<6）')
    # ---- 同族跨 K 聚合（见 _kaggr_decide）----
    _ka, _kn = _kaggr_decide(ok, fits, bic_w)
    if _ka is not None and _k_of(_ka) is not None \
            and _k_of(_ka) < (_k_of(chosen) or 99):
        chosen = _ka
        reason = 'BIC 近优集合内判「增 K 无实质收益」' + _kn
        w = diag[chosen]['warn']
    if w:
        reason += '；告警：' + '；'.join(w)
    if winner != chosen and diag.get(winner, {}).get('hard'):
        reason += (f'；BIC 最优的 {winner} 被剔除：'
                   + '/'.join(diag[winner]['hard']))
    _rej = [m for m in order
            if m != chosen and m != winner and diag[m]['hard']
            and np.isfinite(fits[m]['bic'])
            and fits[m]['bic'] < fits[chosen]['bic'] - 6]
    if _rej:
        _rej = sorted(_rej, key=lambda m: fits[m]['bic'])[:3]
        reason += '；更优但被剔除：' + '；'.join(
            f'{m}（' + '/'.join(diag[m]['hard']) + '）' for m in _rej)
    if diag[chosen]['peak_out']:
        reason += '；' + '；'.join(diag[chosen]['peak_out'])
    return chosen, reason


def _zarc_rc_name_downgrade(chosen, reason, diag, fits):
    """ZARC→RC 名称降维：n 全 >0.97 且对应 RC 存在、ΔBIC<6 时改选 RC。"""
    if chosen is not None and chosen.startswith('V-K') and 'ZARC' in chosen:
        md_chosen = MODELS.get(chosen, {})
        if not md_chosen.get('diffusion') and not md_chosen.get('with_L'):
            p_chosen = fits[chosen].get('params', {})
            ns = [v for kk, v in p_chosen.items() if _cpe_index_name(kk)]
            if ns and all(n > 0.97 for n in ns):
                K = _k_of(chosen)
                rc_name = _vk_name(K, 'RC') if K else None
                if rc_name and rc_name in fits:
                    bic_rc = fits[rc_name].get('bic')
                    bic_zarc = fits[chosen].get('bic')
                    if (bic_rc is not None and bic_zarc is not None
                            and np.isfinite(bic_rc) and np.isfinite(bic_zarc)
                            and bic_rc - bic_zarc < 6):
                        old_chosen = chosen
                        chosen = rc_name
                        reason = (f'ZARC→RC 降维（n={min(ns):.4f}>{0.97}，'
                                  f'ΔBIC={bic_rc-bic_zarc:.1f}<6）；' + reason)
                        if 'warn' not in diag[rc_name]:
                            diag[rc_name]['warn'] = []
                        diag[rc_name]['warn'].append(
                            f'从 {old_chosen} 降维（n={min(ns):.4f}）')
    return chosen, reason


def _integrated_rc_reduction(chosen, reason, diag, fits, f, z):
    """调用 zarc_rc_reduction_integration 做真重拟合降维（ZARC→RC）。

    保持原 decide() 内联块的副作用与打印语义：接受时更新 chosen/reason 并把
    降维记录写入 diag['zarc_rc_reduction']；异常只打印不中断主流程。
    """
    try:
        from zarc_rc_reduction_integration import try_zarc_to_rc_reduction
        reduction_result = try_zarc_to_rc_reduction(chosen, fits, f, z)
        if reduction_result and reduction_result['accepted']:
            old_chosen = chosen
            chosen = reduction_result['target_model']
            reason = (f'ZARC→RC 降维（{reduction_result["decision"]["reason"]}）；'
                      + reason)
            if 'zarc_rc_reduction' not in diag:
                diag['zarc_rc_reduction'] = []
            diag['zarc_rc_reduction'].append({
                'original_model': old_chosen,
                'target_model': chosen,
                'arcs_to_reduce': reduction_result['arcs_to_reduce'],
                'decision': reduction_result['decision'],
            })
            print(f'[ZARC→RC 简化] 接受：{old_chosen} → {chosen}')
        elif reduction_result:
            print(f'[ZARC→RC 简化] 拒绝：'
                  f'{reduction_result["decision"]["reason"]}')
    except Exception as e:
        print(f'[ZARC→RC 简化] 跳过（异常: {e}）')
        import traceback
        traceback.print_exc()
    return chosen, reason


def _remerge_after_reduction(chosen, order, fits, winner, dbic, diag, rs_hf):
    """降维若给 fits 新增了 chosen（混合 RC/ZARC），把池子/winner/diag 并回。"""
    if chosen is not None and chosen in fits and chosen not in order:
        order = sorted(fits, key=lambda m: fits[m]['bic'])
        winner = order[0]
        dbic = (fits[order[1]]['bic'] - fits[winner]['bic']
                if len(order) > 1 else np.nan)
        diag.setdefault(chosen, dict(hard=[], warn=[], peak_out=[],
                                     tau_sep=np.nan, rs_dev=np.nan,
                                     signature=None, x_features=None))
        _dg = diag[chosen]
        try:
            _rs = float((fits[chosen].get('params') or {}).get('Rs', np.nan))
            if np.isfinite(_rs) and rs_hf:
                _dg['rs_dev'] = 100*(_rs - rs_hf)/rs_hf
        except (TypeError, ValueError):
            pass
    return order, winner, dbic


def _tail_recheck(chosen, reason, fits, arc_closed, allow_extrapolate, f_lo):
    """弧尾复核：按 chosen 自己的最慢过程区分轻度超窗 / 真外推（NONE）。"""
    if chosen is not None and not arc_closed:
        _t = _slow_tau(fits[chosen].get('params') or {}, chosen)
        _fa = (1.0/(2*np.pi*_t)) if _t else None
        if allow_extrapolate:
            reason = '弧尾超窗（已勾选允许外推，τ/Rct 谨慎引用）；' + reason
        elif _fa is None or (f_lo and _fa >= f_lo):
            reason = ('低频端未见弧闭合（-Z" 峰贴 f_min，尾部由扩散承担，'
                      '不按弧尾判）；' + reason)
        elif f_lo and _fa >= f_lo/2.0:
            reason = (f'弧尾轻度超窗（最慢过程峰位 {_fa:.3g} Hz ≈ '
                      f'f_min {f_lo:.3g} Hz 的 1/{f_lo/_fa:.1f}，'
                      'R/τ 含外推）；' + reason)
        else:
            chosen = None
            reason = ('弧尾超窗，τ/Rct 不可辨（最慢过程峰位 '
                      + (f'{_fa:.3g} Hz' if _fa else '未知')
                      + f'，f_min={f_lo:.3g} Hz）')
    return chosen, reason


def _build_ranking(order, fits, keep, chosen, winner, fallback, diag, adopt):
    """候选排序表（纯函数）：含中段/告警/verdict 与表头口径说明。"""
    _mids = sorted(((float((fits[m].get('band') or {}).get('mid') or np.inf), m)
                    for m in order if fits[m].get('band')), key=lambda x: x[0])
    _mid_set = {m for _, m in _mids[:3]}
    _mid_ch = ((fits[chosen].get('band') or {}).get('mid')
               if chosen in fits else None)
    _mid_best = _mids[0][0] if _mids else np.inf

    def _mid_tag(m):
        mv = (fits[m].get('band') or {}).get('mid')
        if mv is None:
            return ''
        if m == chosen:
            return '' if (not _mid_ch or _mid_ch <= _mid_best*1.15) \
                else (f'｜中段 {mv:.2f}% 为池内最优 {_mid_best:.2f}% 的 '
                      f'{_mid_ch/_mid_best:.1f}×')
        if m in _mid_set and _mid_ch:
            if mv > 0 and _mid_ch/mv >= MID_FLANK_MIN_RATIO \
                    and _mid_ch - mv >= MID_FLANK_MIN_GAP:
                return (f'｜中段 {mv:.2f}%（采纳者 {_mid_ch:.2f}%，'
                        f'差 {_mid_ch/mv:.1f}×）')
        return ''

    def _verdict(m):
        if m == chosen:
            _unc = bool((fits[m].get('params') or {}).get('unconverged'))
            _base = '采纳（残差超门槛）' if adopt else '采纳'
            return _base + ('（未收敛）' if _unc else '') + _mid_tag(m)
        if m == fallback:
            return '回退'
        if diag[m]['hard']:
            return '剔除：' + '/'.join(diag[m]['hard'])
        d = fits[m]['bic'] - fits[winner]['bic']
        if d < 2:
            return '与最优难以区分' + _mid_tag(m)
        if d < 6:
            return '稍弱' + _mid_tag(m)
        if d < 10:
            return '明显更差' + _mid_tag(m)
        return '基本无支持' + _mid_tag(m)

    _metric_note = ('按加权 BIC 升序（采纳者置顶）：BIC 由模量加权残差 '
                    'Σ|Zm−Z|²/|Z|² 计算，与 rwp_w 同源；rmse 列不加权，'
                    '两者可能给出相反次序')
    ranking = [dict(model=m, metric='BIC',
                    value=(round(float(fits[m]['bic']), 2)
                           if np.isfinite(fits[m]['bic']) else None),
                    delta=(round(float(fits[m]['bic']-fits[winner]['bic']), 2)
                           if np.isfinite(fits[m]['bic']) else None),
                    rmse=round(float(fits[m]['rmse']), 5),
                    rwp=(round(float(fits[m]['rwp']), 3)
                         if np.isfinite(fits[m].get('rwp', np.nan)) else None),
                    rwp_w=(round(float(fits[m]['rwp_w']), 3)
                           if np.isfinite(fits[m].get('rwp_w', np.nan))
                           else None),
                    acf=(round(float(fits[m]['acf']), 3)
                         if np.isfinite(fits[m].get('acf', np.nan)) else None),
                    alarm=_acf_note(fits[m].get('acf')),
                    K=_k_of(m),
                    mid=((fits[m].get('band') or {}).get('mid')),
                    verdict=_verdict(m)) for m in keep]
    if ranking:
        ranking[0]['metric_note'] = _metric_note
        _bw = min((r['value'] for r in ranking if r['value'] is not None),
                  default=None)
        if _bw is not None:
            ranking[0]['metric_best'] = _bw
    return ranking


def _low_f_reliability(chosen, fits, f_lo):
    """低频可靠性只读指标：chosen 最慢过程峰位相对 f_min 的距离。"""
    _lfr = 'unknown'
    if f_lo is not None and chosen in fits:
        _chosen_params = fits[chosen].get('params') or {}
        _ts = _slow_tau(_chosen_params, chosen)
        if _ts:
            _fa = 1.0 / (2 * np.pi * _ts)
            _ratio = _fa / f_lo
            _lfr = ('reliable' if _ratio >= 1.0 else
                    ('near_edge' if _ratio >= 0.5 else 'extrapolated'))
    return _lfr


def decide(fits, z, rs_hf=None, f_peak=None, fallback=None,
           allow_extrapolate=False, style='bmdrt', f=None):
    """模型决策（编排器；逐门判据见本文件上方 gate_* 纯函数）。

    style='bmdrt'（默认，与 bmdrt 选 K 口径对齐）：
      1) 硬剔除：多起点不稳（frac_best<0.5）、**电阻的相对标准误 >50%**、
         Q 贴界、CPE 指数贴界、**弧尾外推（慢过程峰位 < f_min/2）**——这些是
         「该候选能否可靠参与比较」的问题。
         注意：相关系数 |ρ|≥0.99 **不是**硬门（RQ 元件 R↔Q 天生高相关，
         单弧 K1 也有 0.96，但 R1 只有 ±1%），只作告警并点出相关的那一对；
         真正判不可辨识的是 rel_se（K2-W 的 ρ=0.9959 对应 R2 ±81%）。
      2) 峰位出窗**只记录不淘汰**（bmdrt 2026-11-06 审查意见）：
         一个分量峰位在窗口外，仍可能对窗口内阻抗有显著贡献；它改由
         ranking 里的 peak_out 字段单独标注，不由它否决 K。
      3) Rs 门：基准 rs_hf=median(Re z[-3:])。高频有电感尾巴时截距偏高，
         bmdrt 的 R∞ 本身就允许低于 Rs_hf；偏差 >25% 才视为不可用。
         **2026-12-20 修正**：若最高 3 个频点里 Im Z>0 过半（高频感抗端），
         rs_hf 本身已被 ωL 抬高、不能当 Rs 参考——此时 Rs 偏差降级为告警，
         不再整池硬剔（9 条复杂谱 #8 的 V-K1-ZARC-L 曾因此被全池剔光，改成
         告警后选中真值模型 rwp_w 0.38%）。其它 Rs 门（贴下界/标准误）不变。
      4) τ 间距门：只在两弧**几乎重合**（<0.5 dec）时判退化；间距大是
         正常的（例：530 Hz 电荷转移弧 + 0.03 Hz 的 Warburg 近似弧，
         间距 4.2 dec，bmdrt 合法选 K=2）。
      5) 简约优先：通过门的候选里，ΔBIC < 6 的视为「与最优难以区分」，
         取其中 K 最小者（对应 bmdrt 的 deficit < max(2,dse) 取小 K）。
      6) 同 K 内扩散档：W/Ws/Wo 与 none 的 ΔBIC < 6 时不加扩散（简约）。
    style='classic'：旧四门（BIC→可用性→参数→稳定性），向后兼容。
    """
    if style == 'classic':
        return _decide_classic(fits, z, rs_hf, f_peak, fallback,
                               allow_extrapolate)
    _win_shadow = window_gate_shadow_enabled()
    fallback = fallback if fallback in fits else FALLBACK
    order = sorted(fits, key=lambda m: fits[m]['bic'])
    winner = order[0]
    dbic = fits[order[1]]['bic']-fits[winner]['bic'] if len(order) > 1 else np.nan
    if rs_hf is None:
        rs_hf = float(np.median(z.real[-3:]))
    f_lo = float(np.min(f)) if f is not None else None
    f_hi = float(np.max(f)) if f is not None else None
    rs_ref_bad = _rs_ref_bad(z, f)
    # 弧尾是否闭合（数据自身的 -Z'' 峰位）。贴着最低频 = 弧没闭合，
    # 此时「最慢那个过程的峰位离窗口多远」决定 R/τ 是不是纯外推。
    arc_closed = (f_peak is None) or (f_peak > 0.15)
    # 扩散顶替弧：先整池算一遍（需要「同 K 无扩散」对照的 rms，属跨候选信息，
    # 不适合放进逐候选循环）。判据说明见 _usurp_diagnose 的 docstring。
    _usurp = _usurp_diagnose(fits) if arc_closed else {}

    ctx = dict(rs_hf=rs_hf, rs_ref_bad=rs_ref_bad, usurp=_usurp,
               f_lo=f_lo, f_hi=f_hi, f=f, z=z, arc_closed=arc_closed,
               allow_extrapolate=allow_extrapolate, win_shadow=_win_shadow)
    # ---- 逐候选体检：hard（剔除）/ warn（告警）/ peak_out（记录）----
    diag = {m: candidate_gate(m, fits[m], ctx) for m in order}

    # ---- 选模：通过硬门的候选里按 BIC 近优带 + 简约优先 ----
    ok = [m for m in order if not diag[m]['hard']
          and np.isfinite(fits[m].get('bic', np.nan))]
    if not ok:
        chosen = None
        reason = _no_admissible_reason(order, fits, winner, diag)
    else:
        chosen, reason = _select_admissible(order, fits, ok, diag, winner)

    reason = reason or ''
    # ---- ZARC→RC 名称降维（n 接近上界且 RC 候选不差于 ZARC）----
    chosen, reason = _zarc_rc_name_downgrade(chosen, reason, diag, fits)
    # ---- ZARC→RC 真重拟合降维（zarc_rc_reduction_integration，py 规则）----
    chosen, reason = _integrated_rc_reduction(chosen, reason, diag, fits, f, z)
    # 降维可能给 fits 插入新 chosen（混合 RC/ZARC），把池子/winner/diag 并回
    order, winner, dbic = _remerge_after_reduction(
        chosen, order, fits, winner, dbic, diag, rs_hf)

    # ---- 弧尾复核：按 chosen 自己的最慢过程再判一次 ----
    chosen, reason = _tail_recheck(
        chosen, reason, fits, arc_closed, allow_extrapolate, f_lo)

    # ---- 采纳门槛：唯一幸存者 ≠ 能描述这条谱 ----
    # P6/S2：参考池剔除「多起点不稳 / 未收敛」的不稳解（BMDRT_ADOPT_REF=legacy 回旧）
    adopt_pool = adopt_ref_pool(order, fits, diag)
    adopt_mid_pool = adopt_mid_ref_pool(chosen, fits, diag, adopt_pool)
    adopt = adopt_gate(chosen,
                       {m: fits[m].get('rwp_w') for m in adopt_pool},
                       band_by_model={m: fits[m].get('band')
                                      for m in adopt_mid_pool})
    if adopt is not None:
        reason = adopt_note(adopt) + reason
        if adopt.get('mid_flank'):
            reason = reason + '；中段对照：' + mid_flank_note(adopt['mid_flank'])

    # ---- 候选排序（多输出）----
    # 候选排序：把**所有真跑过的**候选都列出来（含被硬门剔除的），采纳者置顶。
    keep = ([chosen] if chosen else []) + [m for m in order
                                          if m != chosen
                                          and not fits[m].get('skipped', False)]
    keep = list(dict.fromkeys(keep))
    ranking = _build_ranking(order, fits, keep, chosen, winner, fallback,
                             diag, adopt)
    cd = diag.get(chosen) or diag.get(fallback) or dict(tau_sep=np.nan,
                                                        rs_dev=np.nan)
    pruned = [m for m in order if fits[m].get('skipped', False)]
    _lfr = _low_f_reliability(chosen, fits, f_lo)
    dbic_chosen = (float(fits[chosen]['bic']-fits[winner]['bic'])
                   if chosen in fits else None)
    return dict(chosen=chosen, reason=reason, winner=winner, dbic=dbic,
                dbic_chosen=dbic_chosen,
                tau_sep=cd['tau_sep'], tau_ok=True,
                stab_ok=not diag[winner]['hard'], arc_closed=arc_closed,
                rs_dev_pct=cd['rs_dev'], ranking=ranking, keep=keep,
                pruned=pruned, adopt=adopt, gates=diag, style='bmdrt',
                low_f_reliability=_lfr)


def _decide_classic(fits, z, rs_hf, f_peak, fallback, allow_extrapolate):
    """旧四门决策（与 moo3_analysis/fit_models.py 同构），向后兼容。"""
    fallback = fallback if fallback in fits else FALLBACK
    order = sorted(fits, key=lambda m: fits[m]['bic'])
    winner = order[0]
    dbic = fits[order[1]]['bic']-fits[winner]['bic'] if len(order)>1 else np.nan
    if rs_hf is None:
        rs_hf = float(np.median(z.real[-3:]))
    p = fits[winner]['params']; dg = fits[winner]
    rs = p.get('Rs', np.nan)
    rs_dev = 100*(rs-rs_hf)/rs_hf if rs_hf else np.nan
    rs_ok = abs(rs_dev) < 10
    ns = [v for kk, v in p.items() if _cpe_index_name(kk)]   # 含 n_b
    n_ok = all(0.32 < v < 0.98 for v in ns) if ns else True
    q_ok = not dg.get('q_bound', False)
    stab_ok = (dg.get('frac_best', 1.0) >= 0.8) and (dg.get('max_corr', 0.0) < 0.99)
    arc_ids = sorted({int(k[1:]) for k in p if re.fullmatch(r'R\d+', k)
                      and f'Q{k[1:]}' in p and f'n{k[1:]}' in p})
    tau_sep = np.nan; tau_ok = True
    if len(arc_ids) >= 2:
        taus = [(p[f'R{i}']*p[f'Q{i}'])**(1.0/p[f'n{i}']) for i in arc_ids]
        tau_sep = max(np.log10(max(taus)/min(taus)) if min(taus)>0 else np.inf, 0)
        tau_ok = 1.0 < tau_sep < 3.0
    arc_closed = (f_peak is None) or (f_peak > 0.15)
    if not arc_closed and not allow_extrapolate:
        chosen, reason = None, '弧尾超窗，τ/Rct 不可辨'
    elif not arc_closed and allow_extrapolate:
        if rs_ok and n_ok and q_ok and tau_ok and stab_ok:
            chosen = winner
            reason = '弧尾超窗，按 BIC 强制采纳（τ/Rct 为外推，谨慎引用）'
        else:
            chosen = fallback
            reason = '弧尾超窗，强制采纳回退模型（τ/Rct 为外推，谨慎引用）'
    elif not rs_ok:
        chosen, reason = fallback, f'Rs 偏差 {rs_dev:+.1f}% >10%'
    elif not n_ok:
        chosen, reason = fallback, 'CPE 指数贴界'
    elif not q_ok:
        chosen, reason = fallback, 'Q 贴界（对数空间）'
    elif not tau_ok:
        chosen, reason = fallback, f'多弧 τ 间距 {tau_sep:.1f} dec 退化'
    elif not stab_ok:
        chosen, reason = fallback, '多起点不稳/参数强相关'
    else:
        chosen, reason = winner, 'BIC 最优且通过全部门'
    def _verdict(m):
        if m == chosen:
            return '采纳'
        if m == fallback:
            return '回退'
        d = fits[m]['bic'] - fits[winner]['bic']
        if d < 2:
            return '与最优难以区分'
        if d < 6:
            return '稍弱'
        if d < 10:
            return '明显更差'
        return '基本无支持'
    # 门槛与拟合目标同源：一律用加权 Rwp（见 _resid_quality 的说明）。
    # 不加权 Rwp 只作展示——用它当门槛会与 BIC 打架（加权更优、不加权更差
    # 的模型会被误剔除）。
    rwps = [fits[m].get('rwp_w', np.inf) for m in order]
    min_rwp = min([v for v in rwps if np.isfinite(v)], default=np.inf)
    keep = []
    for m in order:
        d = fits[m]
        rwp = d.get('rwp_w', np.inf)
        acf = d.get('acf', np.nan)
        if m in (chosen, fallback):
            keep.append(m)
        elif (np.isfinite(rwp) and rwp <= max(min_rwp*1.5, min_rwp+0.3)):
            keep.append(m)
        if len(keep) >= 3:
            break
    for m in (chosen, fallback):
        if m and m not in keep:
            keep.append(m)
    if winner not in keep:
        keep.insert(min(1, len(keep)), winner)
    keep = list(dict.fromkeys(keep))[:4]
    ranking = [dict(model=m, metric='BIC',
                    value=(round(float(fits[m]['bic']), 2)
                           if np.isfinite(fits[m]['bic']) else None),
                    delta=(round(float(fits[m]['bic']-fits[winner]['bic']), 2)
                           if np.isfinite(fits[m]['bic']) else None),
                    rmse=round(float(fits[m]['rmse']), 5),
                    rwp=(round(float(fits[m]['rwp']), 3)
                         if np.isfinite(fits[m].get('rwp', np.nan)) else None),
                    rwp_w=(round(float(fits[m]['rwp_w']), 3)
                           if np.isfinite(fits[m].get('rwp_w', np.nan)) else None),
                    acf=(round(float(fits[m]['acf']), 3)
                         if np.isfinite(fits[m].get('acf', np.nan)) else None),
                    alarm=_acf_note(fits[m].get('acf')),
                    verdict=_verdict(m)) for m in keep]
    return dict(chosen=chosen, reason=reason, winner=winner, dbic=dbic,
                tau_sep=tau_sep, tau_ok=tau_ok, stab_ok=stab_ok,
                arc_closed=arc_closed, rs_dev_pct=rs_dev, ranking=ranking,
                keep=keep, style='classic')



def _arc_layout(names):
    """param_names 是不是 V 族的「[Rs] + K×(R,Q,n) + [sigma][L]」布局。

    热启动池是按 diffusion 档（key = md['diffusion']）共享的，V / N / P 三族
    在「无扩散」这一档会落进同一个 key。而 `_warm_split` 原来只校验「目标比
    源多 3 个参数」，于是 P-3branch（9 参）会去接 V-K1-ZARC-W（6 参）的解，
    把最后一个弧的 R 对半分硬凑成 9 个初值——对并列骨架毫无意义。实测 L4 三支路
    在全池里 P-3branch 只到 11.0%，单独拟合却是 0.315%。除了初值坏，`p0x`
    非空还会让起点数从 9 砍到 5，双重打击。这里按布局把跨族的拆解挡掉。
    """
    if not names:
        return False
    body = list(names[1:])
    if body and re.fullmatch(r'L\d+', body[-1]):
        body = body[:-1]
    if body and body[-1] == 'sigma1':
        body = body[:-1]
    if not body or len(body) % 3:
        return False
    for i in range(0, len(body), 3):
        if not (body[i].startswith('R') and body[i + 1].startswith('Q')
                and body[i + 2].startswith('n')):
            return False
    return True


def _warm_split(model_from, model_to, p):
    """把一个 K 弧解拆成 K+1 弧的起点（warm start）。

    参数布局（V-K* 族）：[Rs] + K×(R,Q,n) + [sigma]。
    拆法：最后一个弧的 R 对半分，τ 上下各偏 0.6 dec，n 沿用。新 K 的起点
    已落在数据附近，不必靠随机初值重新摸索——K≥2 的收敛次数明显下降。
    """
    mf, mt = MODELS.get(model_from), MODELS.get(model_to)
    if not mf or not mt or p is None:
        return None
    pf, pt = mf.get('param_names') or [], mt.get('param_names') or []
    if len(pt) != len(pf) + 3:
        return None
    # 跨族不许拆：N / P 族的参数不是 (R,Q,n) 三元组，拆出来的初值是垃圾。
    if not (_arc_layout(pf) and _arc_layout(pt)):
        return None
    wf = bool(pf) and pf[-1] == 'sigma1'
    wt_ = bool(pt) and pt[-1] == 'sigma1'
    if wf != wt_:
        return None
    k = (len(pf) - 1 - (1 if wf else 0)) // 3
    if k < 1:
        return None
    arcs = [tuple(p[1 + 3*i: 4 + 3*i]) for i in range(k)]
    tail = list(p[1 + 3*k:])
    R, Q, nn = arcs[-1]
    nn = float(min(max(nn, 0.2), 1.0))
    tau = (max(R*Q, 1e-300)) ** (1.0/nn)
    splits = []
    for fac, share in ((10**-0.6, 0.5), (10**0.6, 0.5)):
        Ri = max(R*share, 1e-12)
        ti = max(tau*fac, 1e-12)
        splits.append((Ri, ti**nn/Ri, nn))
    q = [p[0]]
    for a in arcs[:-1] + splits:
        q.extend(a)
    q.extend(tail)
    return np.array(q, float)


def _drt_peaks(f, z):
    """面板 Gaussian-RBF DRT 的峰表 → [(tau, R_ohm), ...]，按阻力降序。

    **只用来给 LS 生成初值，不用来定 K**：DRT 的峰数对 λ 很敏感（λ 偏小会
    碎化出 5–6 个峰，λ 偏大会并峰），拿它定 K 就是 EISBatteryIntelligence 那
    种过拟合。峰位/峰幅却比随机初值准得多——实测用峰位起步，单条谱从 28.7s
    降到 2.3s，Rwp 持平或更好。

    失败（未装 scipy.signal / DRT 奇异）返回 None，调用方退回盲扫。
    """
    try:
        from drt_gaussian import analyze_peaks
    except Exception:
        return None
    try:
        r = analyze_peaks(f, z, lam=1e-3, mode='pyDRTtools',
                          lambda_method='manual', derivative_order=1,
                          shape_coeff=0.5)
    except Exception:
        return None
    pk = []
    for p in (r.get('peaks') or []):
        try:
            tau = float(p['tau']); R = float(p['resistance'])
        except Exception:
            continue
        if tau > 0 and R > 0:
            pk.append((tau, R))
    if not pk:
        return None
    pk.sort(key=lambda p: -p[1])
    return pk


def _drt_p0(model, f, z, peaks):
    """按 DRT 峰表构造 V-K* 模型初值（参数布局 [Rs] + K×(R,Q,n) + [sigma]）。

    取阻力最大的 K 个峰（一个峰的积分电阻就是它那条弧的 R），按 τ 升序排
    （高频弧在前，与 `_vk_circuit` 的书写顺序一致），Q 由 τ^n/R 反解。
    """
    m = MODELS.get(model)
    pn = (m or {}).get('param_names') or []
    if not pn or not pn[0].startswith('R') or not peaks:
        return None
    has_sig = 'sigma1' in pn
    # 只认 V-K* 的布局 [Rs] + K×(R,Q,n) + [sigma] + [L]。n/a 与 P 族的参数
    # 顺序不是这个（如 Rs,R1,Q1,n1,R_ad,tau_ad,Aw 或 Rs,Q1,n1,R1,Q2,n2,R2,
    # R3,L1），按位置硬填会把 R_ad 塞进 R2、Aw 塞进 n，起点全错——实测 29 条
    # 全池里光这一条就让 N 族的弧内扩散候选全部落到坏局部极小（L5/L6/L7 从
    # 0.29% 掉到 1.2%–7.8%）。所以先剥掉尾部的 sigma/L，再逐组校验 (R,Q,n)。
    body = list(pn[1:])
    if body and re.fullmatch(r'L\d+', body[-1]):
        body = body[:-1]
    if body and body[-1] == 'sigma1':
        body = body[:-1]
    if len(body) % 3:
        return None
    for _i in range(0, len(body), 3):
        if not (body[_i].startswith('R') and body[_i+1].startswith('Q')
                and body[_i+2].startswith('n')):
            return None
    n_arc = len(body) // 3
    if n_arc < 1:
        return None
    sel = sorted(peaks, key=lambda p: -p[1])[:n_arc]
    sel.sort(key=lambda p: p[0])
    if len(sel) < n_arc:                      # 峰不足：用中频占位
        mid_tau = float(np.exp(np.mean(np.log(np.maximum(f, 1e-12)))))
        mid_r = 0.1*float(np.ptp(np.real(z)))
        sel += [(mid_tau/(2*np.pi), max(mid_r, 1e-6))]*(n_arc - len(sel))
    rs = float(np.median(np.real(z[-3:])))
    q = [max(rs, 1e-9)]
    tot = 0.0
    for tau, R in sel:
        nn = 0.85
        R = max(float(R), 1e-9); tau = max(float(tau), 1e-12)
        q.extend([R, tau**nn/R, nn])
        tot += R
    if has_sig:
        q.append(max(0.1*tot, 1.0))
    return np.array(q, float)


def _drt_p_layout(model):
    """P 族「串行弧 + 末弧内 R+L」参数布局的弧编号表；不匹配返回 None。

    匹配布局：`[Rs, Q1, n1, R1, …, QK, nK, RK, L1]`——P-arcRL
    `R+(Q|R)+(Q|(R+L))`、P-3arcRL `R+(Q|R)+(Q|R)+(Q|(R+L))`、P-arcRL1
    `R+(Q|(R+L))`。注意 P 族参数顺序是 Q/n/R（tree 里 (Q|R) 先 Q 后 R），
    与 V-K* 的 [Rs, R,Q,n…] 不同，所以不能复用 `_drt_p0`。
    """
    pn = (MODELS.get(model) or {}).get('param_names') or []
    if len(pn) < 5 or pn[0] != 'Rs' or pn[-1] != 'L1':
        return None
    body = list(pn[1:-1])
    if len(body) % 3:
        return None
    ks = []
    for i in range(0, len(body), 3):
        a, b, c = body[i:i + 3]
        if not (a.startswith('Q') and b.startswith('n')
                and c.startswith('R')):
            return None
        if not (a[1:] == b[1:] == c[1:] and a[1:].isdigit()):
            return None
        ks.append(int(a[1:]))
    return ks or None


def _drt_p0_p(model, f, z, peaks):
    """给 P 弧内 RL 模型生成 DRT 结构化起点列表（2026-12-21）。

    为什么需要：P-3arcRL 等模型的 L 初值取 `_l_init`（高频 Im/ω）→ 弧内
    L 被同节点 Q 短路，初值落到 ~1e-9；base 的 R/Q/n 也离真值远，拟合只剩
    随机扰动起点按 seed 撞盆地（140 条里 P-3arcRL 在生产 38 池 seed 下
    0.9–2.1%，oracle 的另一个 seed 0.43%；arc3RL 0/9 达标）。

    两个关键点（实测 20 条 arcRL/arc3RL 全部到噪声底或优于 oracle）：
      1. 谐波峰按 τ **降序** 赋给弧 1..K：最后一条弧挂 L，实测/合成谱里
         弧内 L 的最优解对应最高频弧；按 τ 升序会把 L 挂到慢弧上，12 个
         起点全落坏盆地（S079 0.91% vs 0.39%）；
      2. 沿 L 给 4 个对数尺度起点（1e-3…0.2 H），n 固定 0.85 由优化器修；
         峰不足时用中频占位弧（与 `_drt_p0` 同口径）。
    """
    ks = _drt_p_layout(model)
    pn = (MODELS.get(model) or {}).get('param_names') or []
    if not ks or not peaks:
        return None
    n_arc = len(ks)
    sel = sorted(peaks, key=lambda p: -p[1])[:n_arc]
    if len(sel) < n_arc:
        mid_tau = float(np.exp(np.mean(np.log(np.maximum(f, 1e-12))))) / (2 * np.pi)
        mid_r = max(0.1 * float(np.ptp(np.real(z))), 1e-6)
        sel += [(mid_tau, mid_r)] * (n_arc - len(sel))
    sel.sort(key=lambda p: -p[0])          # 慢弧在前，L 所在高频弧放最后
    rs = max(float(np.median(np.real(z[-3:]))), 1e-9)
    out = []
    for nn, Lg in ((0.85, 1e-3), (0.85, 1e-2), (0.85, 5e-2), (0.85, 0.2)):
        d = {'Rs': rs, 'L1': float(Lg)}
        for k, (tau, R) in zip(ks, sel):
            R = max(float(R), 1e-9)
            tau = max(float(tau), 1e-12)
            d[f'Q{k}'] = tau ** nn / R
            d[f'n{k}'] = nn
            d[f'R{k}'] = R
        out.append(np.array([d.get(n, 1.0) for n in pn], float))
    return out


def _apply_mask(f, z, mask):
    """坏点屏蔽：mask 是**导入序**的 0 基下标列表，与 rec['f'] 对齐。

    屏蔽在排序之前做——谱表里输入的下标和图上看到的点一一对应，不受
    内部按频率排序的影响。返回过滤后的 f/z。
    """
    f = np.asarray(f, float)
    z = np.asarray(z, complex)
    if mask:
        idx = np.asarray(sorted({int(i) for i in mask}), int)
        if idx.size and (idx.min() < 0 or idx.max() >= f.size):
            raise ValueError(f'坏点下标越界：{idx.min()}–{idx.max()}，'
                             f'谱只有 {f.size} 个点')
        keep = np.ones(f.size, bool)
        keep[idx] = False
        f, z = f[keep], z[keep]
        if f.size < 4:
            raise ValueError(f'屏蔽后只剩 {f.size} 个点，至少要留 4 个')
    # T13 兜底：正常入口（导入 / 快照 / 启动恢复）都已把重复频率点合并并写进
    # notes。这里若还能看到重复，说明数据绕过了那些入口——直接报错，不能让
    # 同一个频点按两次权重静默进残差（bm_real / fit_store 都是取平均的）。
    if np.unique(f).size != f.size:
        raise ValueError(f'该谱含 {f.size - np.unique(f).size} 个重复频率点，'
                         f'请重新导入（导入时会按 bm_real 同口径取平均）')
    return f, z


def _de_check_top(f, fits, w, z, max_models=2):
    """对 BIC 前 N 的候选做争议复核：DE 全局找更优解，仅更优才替换。

    触发口径（2026-12-11）：BIC 最优与次优差距 <6 时，说明候选池内部竞争
    接近；2–6 之间只在 max_corr>0.99 或 rel_se>0.5 时复核，避免把普通近优
    谱也拖慢。
    DE 预算：popsize=5、maxiter=45、tol=1e-6、polish=False、围绕 best 收窄，
    与 EIS Battery Intelligence 深度档一致。DE 结果只用于替换 p/params/zmodel
    与相关诊断，不改 BIC 排名来源（替换后 BIC 会重算）。
    """
    cand = [m for m in fits
            if fits[m].get('p') is not None and np.isfinite(fits[m]['bic'])]
    # 只有 1 个候选时不存在「争议」——DE 是给两个近优模型分胜负用的，
    # 单候选还跑一遍纯属白花 1–2 s（只填了一条自定义电路时就会踩到）。
    if len(cand) < 2 or not DE_GLOBAL_CHECK:
        return
    cand.sort(key=lambda m: fits[m]['bic'])
    if len(cand) > 1:
        gap = float(fits[cand[1]]['bic'] - fits[cand[0]]['bic'])
        if gap >= 6.0:
            return
        if gap >= 2.0:
            # 2–6 之间只在诊断真的冲突时才复核，避免把普通近优谱也拖慢
            r0 = fits[cand[0]]
            mc = r0.get('max_corr', np.nan)
            rel = r0.get('rel_se') or {}
            conflict = (np.isfinite(mc) and mc > 0.99) or any(
                np.isfinite(v) and v > 0.5 for v in rel.values())
            if not conflict:
                return
    for m in cand[:max_models]:
        r = fits[m]
        md = MODELS[m]
        b = md['bounds'](w, z) if callable(md['bounds']) else md['bounds']
        lo = np.array(b[0]); hi = np.array(b[1])
        tf = _param_transform(md, lo, hi, enabled=LOGSPACE_FIT)
        lo_e, hi_e = tf['lo_e'], tf['hi_e']
        wt = _weights_for_z(z)
        def objective(y):
            try:
                p = tf['decode'](y)
                with np.errstate(all='ignore'):
                    zm = md['z'](w, p)
                    rr = (zm-z)*wt
                    rr = np.concatenate([rr.real, rr.imag])
                if not np.all(np.isfinite(rr)):
                    return 1e100
                return float(np.dot(rr, rr))
            except Exception:
                return 1e100
        center = tf['encode'](np.asarray(r['p'], float))
        # 围绕 best 收窄：每维 ±min(0.5×全局跨度, max(0.2, |center|×0.5))
        de_lo, de_hi = [], []
        for i in range(len(center)):
            span = max(0.0, hi_e[i] - lo_e[i])
            half = min(0.5*span, max(0.2, abs(center[i])*0.5))
            de_lo.append(max(lo_e[i], center[i]-half))
            de_hi.append(min(hi_e[i], center[i]+half))
        try:
            de = differential_evolution(objective, list(zip(de_lo, de_hi)),
                                        seed=431, popsize=5, maxiter=45,
                                        tol=1e-6, polish=False, workers=1,
                                        x0=center, init='sobol')
            y_new = np.clip(de.x, lo_e, hi_e)
            # 局部抛光（与软件一致：DE 后再跑一次 bounded LS）
            def resid_loc(y):
                with np.errstate(all='ignore'):
                    rr = (md['z'](w, tf['decode'](y))-z)*wt
                rr = np.concatenate([rr.real, rr.imag])
                if not np.all(np.isfinite(rr)):
                    raise FloatingPointError
                return rr
            nfev_cap = int(min(3000, max(800, 160*md['nparam'])))
            loc = least_squares(resid_loc, y_new, bounds=(lo_e, hi_e),
                                max_nfev=nfev_cap, xtol=1e-9, ftol=1e-9,
                                gtol=1e-9, x_scale='jac')
            # 与当前 best 同口径比较：只有 cost 更小才替换
            old_rss = float(r.get('rss_w', np.inf))
            if loc.cost >= 0.5*old_rss:
                continue
            # 替换结果（与 fit_one 同口径：存解码后的物理参数）
            _spec = (r.get('params') or {}).get('spec')
            r['p'] = tf['decode'](loc.x).copy()
            r['params'] = md['unpack'](r['p'])
            if _spec:
                r['params']['spec'] = _spec
            r['zmodel'] = md['z'](w, r['p'])
            r['rmse'] = float(np.sqrt(np.mean(np.abs(r['zmodel']-z)**2)/np.mean(np.abs(z)**2)))
            n = 2*len(z); k = md['nparam']
            r['rss_w'] = 2.0*float(loc.cost)
            r['bic'] = float(n*np.log(max(r['rss_w']/n, 1e-30))+k*np.log(n))
            r['rwp'], r['rwp_w'], r['acf'] = _resid_quality(r['zmodel'], z)
            r['band'] = _band_resid(f, r['zmodel'], z)
            # 2026-12-12：诊断必须跟着新解重算。此前只重算 BIC/Rwp/band，
            # rel_se/max_corr/q_bound/arc_at_lo/ci95 还是旧解的——硬门（R 标准误
            # ±50%、CPE 贴界、弧贴界）等于拿旧标尺判新解，可能把更优解误杀、
            # 也可能放过一个其实已贴界的解。
            r.update(_diag_from_p(md, r['p'], w, z, lo, hi,
                                  float(loc.cost), n, k))
            r['rmse_w'] = float(np.sqrt(max(2.0*r['rss_w'], 0.0)/n))
            r['de_checked'] = True
            _o = r.get('opt') or {}
            _o['de_checked'] = True
            _o['de_nfev'] = int(getattr(de, 'nfev', 0))
            _o['nfev'] = int(_o.get('nfev', 0)) + int(getattr(de, 'nfev', 0)) \
                + int(getattr(loc, 'nfev', 0))
            r['opt'] = _o
        except Exception:
            continue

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


def _canon_pool(seq):
    """把同构别名归一到规范名并去重（Stage A）。

    当前唯一登记的同构是 X-RSER-K1-ZARC-{W,Ws,Wo} ≡ N-nested1-{W,Ws,Wo}
    （model 元数据 equivalent_of）。候选池只能保留规范名，避免同一电路
    在池内被当成两个独立候选重复计数/重复绕过门禁。
    """
    from fit_models import MODELS, canonical_model_name
    out = []
    for m in (seq or []):
        if m not in MODELS:
            continue
        c = canonical_model_name(m)
        if c in MODELS and c not in out:
            out.append(c)
    return out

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
EARLY_STOP_GAP = 0.10         # 早停时 chosen 与批内 rwp 最优的最大相对差（辅助条件）

# Q5（2027-01-01）早停判据重写：取消 `max(K·ne, 0.5)` 里 0.5 绝对底线的
# 单独否决权——阈值一律按 K·ne；再用「结构覆盖 + 低噪声状态 + 多起点稳定」
# 三维证据共同决定，不再由单一 Rwp/绝对数拍板：
#   · 结构覆盖：指纹/特征暗示的结构类（串联 L、弧内回环、W 尾、阻塞尾、
#     低频感抗、嵌套）在当前已评结果里必须有该类代表模型被实跑（未被剪枝）；
#     缺任一类 → 不停（首轮 → 扩池；批一 → 跑批二）。
#   · 低噪声区（ne < 0.5，旧绝对底线覆盖的区间）：候选不可区分的 B 态不足
#     以停，必须 A 态；ne ≥ 0.5 仍允许 A/B 停。
#   · 多起点稳定：chosen 的 frac_best < 0.50（与 candidate_gate 同阈值）→ 不停。
# 三者分别对应评审 Q5 的「候选覆盖是否充分 / 首轮未覆盖结构家族 /
# 当前模型稳定性 + 数据不确定性」；S132（pads）与 G14/G15 为永久反例测试。
STOP_POLICY = 'q5_v1'
LOW_NOISE_SPLIT = 0.5         # 旧绝对底线值；低于它按低噪声区更严口径
STOP_FRAC_BEST_MIN = 0.50     # chosen 多起点稳定下限（= candidate_gate 口径）


def _stop_q5_enabled():
    """Q5 回滚开关：BMDRT_STOP_Q5=0 → 回到 P9 原判据（0.5 底线单独可停、
    不查结构覆盖/低噪声状态/frac_best）。"""
    return str(os.environ.get('BMDRT_STOP_Q5', '1')).strip().lower() not in (
        '0', 'false', 'no', 'off')
_STRUCT_LABEL = {
    'series_L': '串联L(V-K*-ZARC-L)',
    'loop': '弧内回环(P-arcRL族)',
    'warb': 'Warburg/W(-W 或 P-RW)',
    'blocked': '阻塞/电容尾(N 族)',
    'lf_ind': '低频感抗(P 族)',
    'nested': '多弧嵌套(T16/N-*)',
}
# ---------------------------------------------------------------------------
# P3 串联 L 软证据（2026-12-23）：8° 仍是唯一的**候选触发阈值**（冻结，与
# P9 一致）；6/8/10/12° 扫描证明 6–12° 间有效首轮池逐条不变（判据 1 符号
# 判据 ∪ 判据 2 相位的并集在全部 140 合成 + 22 真实 + 80 扩充真实谱上一致，
# 判据 2 从未单独命中）——见 research/reports/P3_SOFT_EVIDENCE_2026-12-23.md。
# 其余档位只进 flags['soft'] 与置信度分级，**不改变任何候选池/拟合行为**。
# 分级口径（series_l_evidence）：
#   strong = 相位判据与符号判据一致（hf > 8° 且最高 3 点 Im>0 ≥ 2）；
#   mid    = 仅其一（3E/部分 2E：符号命中、相位 <8°；或纯相位灰区）；
#   weak   = 相位灰区 4° < hf ≤ 8° 且无符号（仅提示，不补 L）；
#   none   = 无感抗证据。
# ---------------------------------------------------------------------------
HF_PHASE_TRIGGER = 8.0        # 候选触发阈值（route_models / _detect_L 判据2）
HF_PHASE_STRONG = 12.0        # 明显感抗参考线（分级用，非触发条件）
HF_PHASE_GREY = 4.0           # 相位灰区下界（仅提示）
#: 二档池三档分类（Stage B 早停保护，2026-12-22）：
#:   核心（batch1 13 个）：最常被选中的 P/NA/V 拓扑；
#:   必要竞争哨兵（batch1，必须跑 —— 未运行不得宣称已排除）：
#:     · N-nested2-R：两层梯形（NA），S097 批二 0.4296 vs 批一 P-arcRL 0.4378
#:       且 BIC 更低（批二把 chosen 改判、B→A）；是 140 里唯一由批二干净胜出
#:       的样本；
#:     · P-2arc-Win：两弧各自弧内 Warburg，S097 0.4327 同干净；真实 22 中
#:       13 条 rwp 优于最终 chosen（全部被硬门剔除，属可验证排除依据）。
#:     · P-par2-W：理想 C 弧 + W；缺口 G04_p44a 的真实电路就是它——旧批次
#:       在批二选中它（A 0.4319），Stage B 初版批一早停在 P-2arc-Win
#:       （0.4516，差 4.5%）会漏掉这个已知可竞争拓扑，故 2026-12-22 复审
#:       升为哨兵（升后 G04 早停仍选中 P-par2-W A 0.4319）。
#:   低优先级特殊（batch2 3 个）：P-4branch（9 参四支路）/ T15_bmdrt_adr
#:     （单节点 adr）/ P-RW（无弧纯扩散）——140 早停样本里从未以干净拟合
#:     实质胜过批一（T15 的 4 例 rwp 与 chosen 相同，是等价解），留批二；
#:     早停时它们未运行，route 如实写 unrun_models 且 search_complete=False。
#:     注：P-RW 虽在 batch2，但首轮池（W 类指纹）始终带它，故早停时通常
#:     已跑（早停样本 unrun 里不含 P-RW）；blocked 时 W 类（P-2arc-Win /
#:     P-par2-W / P-RW）从 b1/b2 一并剔除（证据矛盾，属已验证排除）。
#:   2026-12-27（Track 2）：N-nested1-Wo 从 batch2 升入 batch1。原判断只看
#:     「是否实质胜过 batch1」，S084_nested1_v3 因批一 P-arcRL1 0.805 更优
#:     被留在批二；但它是嵌套类真值（N-nested2-R）之外唯一 low-freq 等价
#:     N 候选，被早停跳过会让 route 的 search_complete=False 与「真值近亲
#:     已排除」混在一起。升批一后 205 条早停样本每条多跑 1 个模型，代价
#:     约 +1 次拟合/谱；pool 集合与 seed 不变（只移批次，不改数值）。
SENTINEL_MODELS = ('N-nested2-R', 'P-2arc-Win', 'P-par2-W')
LOW_PRIORITY_MODELS = ('P-4branch', 'T15_bmdrt_adr', 'P-RW')
#: X 特殊连接候选（2026-12-27 P0 shadow 后正式接入默认 AUTO 池）。
#: 只放 P0 shadow 验证过的两条 QSER-W：`X-QSER-K1-ZARC-W` = R+(R|(Q+W))、
#: `X-QSER-K2-ZARC-W` = R+(R|Q)+(R|(Q+W))；σ→0 分别退化为 V-K1/V-K2-ZARC
#: （嵌套超模型，+1 参数）。进 **batch2**（不占批一早停窗口，不参与首轮指纹），
#: 只有批次未早停的谱才拟合 → 205 shadow 实测变化只落在 4 条 MoO3 + S116 等价。
#: seed 稳定性：fit_pipeline 的 seed_basis 排序排除 X，既有模型 seed 不变；
#: X 的 seed 仍按完整池位置取（与 shadow 口径一致）。
X_POOL_MODELS = ('X-QSER-K1-ZARC-W', 'X-QSER-K2-ZARC-W')
#: 候选池对等 shadow（Stage A，2026-12-27 复核意见）：`BMDRT_POOL_PARITY=1` 时
#: 把 X-K2 的 V 同构对照 `V-K2-ZARC-W` 加入同一 batch2——X-K2 进池时 V-K2-W
#: 必须同时在池、共享同一拟合预算与门控，否则「X 胜出」可能只是 V 候选没被采样
#: （OER-0.7 / 环氧化-0.8 反事实：补入后 chosen 翻回 V-K2-ZARC-W）。默认关闭，
#: 不改生产默认池；seed 稳定性由 fit_pipeline 排除本模型后编号保证。
V_PARITY_POOL = ('V-K2-ZARC-W',)

#: Q6 二档批二证据扩池（2027-01-01，Q2 真实 63 条全池审计 + Q7 彻底模式 +
#: Q13 C4 专题多源证据；不进批一、不占批一早停窗口，不参与首轮指纹）：
#:   · X-QSER-K2-ZARC-Ws：Q2 干净胜出 4 次（原池只有 X-QSER-K2-ZARC-W，缺短尾 Ws）；
#:   · V-K2-ZARC-W：Q2 干净胜出 2 次，同时是批二已有 X-QSER-K2-ZARC-W 的 V 对等对照
#:     （原需 BMDRT_POOL_PARITY=1 才入池；与 parity 开关叠加时按模型去重）；
#:   · V-K1-ZARC-Ws：Q2 干净胜出 + Q7 在环氧化-0.8V 独立复核印证（−27.3 BIC）；
#:   · N-nested2-Qb：Q2 干净胜出 1 次（嵌套 Qb 支路代表）；
#:   · X-RSER-K3-ZARC-W：Q2 干净胜出 + Q13 C4 state_IV + Q7 彻底模式三源印证；
#:   · V-K4-ZARC-L：Q2 干净胜出（I_25C08 ΔBIC +610）；注意该谱 hf_phase 为容抗、
#:     按 L 证据门控反而会漏掉它，因此与既有 V-W 一致不做 L/扩散门控，放批二靠
#:     C4/前瞻与批二早停约束成本。
#: 原则（评审 Q6）：不由短期胜出频率替换核心，只增补证据模型；原 20 模型核心保留。
Q6_POOL_REVISION = 'q6_evidence_v1'
Q6_B2_MODELS = (
    'V-K2-ZARC-W', 'V-K1-ZARC-Ws',
    'X-QSER-K2-ZARC-Ws', 'N-nested2-Qb',
    'X-RSER-K3-ZARC-W', 'V-K4-ZARC-L',
)


def q6_pool_enabled():
    """Q6 批二证据池开关：默认开；BMDRT_Q6_POOL=0/false/no/off 回滚到 Q5 批二池。"""
    s = str(os.environ.get('BMDRT_Q6_POOL', '1')).strip().lower()
    return s not in ('0', 'false', 'no', 'off')


def pool_parity_enabled():
    """Stage A 候选池对等 shadow 开关（默认关闭，不改生产默认行为）。"""
    s = str(os.environ.get('BMDRT_POOL_PARITY', '')).strip().lower()
    return s in ('1', 'true', 'yes', 'on')


def _p9_enabled():
    """回滚开关：BMDRT_ROUTE_P9=0 退回 fingerprint_v3 的旧口径（d2/0.95/无否决）。"""
    return os.environ.get('BMDRT_ROUTE_P9', '1') != '0'


# ---------------------------------------------------------------------------
# 感抗特征门（Stage D7 实验；默认关，BMDRT_FEATURE_GATE=1 开启）
#
# 动机（2026-12-23 MoO3 14 条核查）：14 条 MoO3 全谱 0 个正 Im(Z) 点、高频相位
# ≈ −4°，但二档池此前「P 族全部保留」——5 条含 L 的 P 拓扑被选中（L1=0.05–0.18H，
# 回代后模型自身 0/61 正 Im，L 不是电感而是形状自由度），其中 OER-0.8 还拿到 A。
# 数据里根本没有可观测的感抗/回环特征时，含 L 的拓扑就不该无条件留在二档池。
#
# 判定与 route_models 的 L 触发条件同口径（同阈值、同函数），不引入新阈值：
#   有界 Im>0 回环带（loop_amp/loop_pts）∪ 低频 Im>0 占比（lf_im_frac/med）
#   ∪ 串联 L 软证据（series_l_evidence 的 phase_rule / sign_rule，即 Bode
#   高频相位 >8° 或最高 3 点 Im>0 过半）。
# 无证据时从二档池剔除 P 的 L 拓扑（P-arcRL/3arcRL/arcRL1/arcLpar/3branch/
# ads/arcRL-mix/2arc-LR/4branch）；不带 L 的 P（P-RW/2arc-Win/par2-W）与
# V/NA 核心不动。开关关闭时行为与原 P9 逐位一致（零改动）。
# ---------------------------------------------------------------------------
L_TOPOLOGY_P = ('P-2arc-LR', 'P-3arcRL', 'P-3branch', 'P-4branch', 'P-ads',
                'P-arcLpar', 'P-arcRL', 'P-arcRL-mix', 'P-arcRL1')


def _feature_gate_enabled():
    """特征门开关（默认关）：BMDRT_FEATURE_GATE=1 开启。"""
    return os.environ.get('BMDRT_FEATURE_GATE', '0') not in (
        '', '0', 'false', 'False')


def inductive_evidence(ft):
    """数据里是否出现可观测感抗特征（回环 / 低频 Im>0 / 高频相位或符号判据）。

    与 route_models 的触发条件共用阈值：loop 用 max(0.02, 3·noise%)，
    lf_ind 用 max(0.01, 2·noise%)，串联 L 用 series_l_evidence。
    返回 (bool, detail_dict) 由 `_inductive_detail` 给；本函数只要布尔。
    """
    ft = ft or {}
    ne = float(ft.get('noise_est') or 0.8)
    thr_loop = max(0.02, 3.0 * ne / 100.0)
    loop_ok = (float(ft.get('loop_amp') or 0) > thr_loop
               and (int(ft.get('loop_pts') or 0) >= 2
                    or float(ft.get('loop_amp') or 0) >= 0.05))
    thr_lf = max(0.01, 2.0 * ne / 100.0)
    lf_ok = (float(ft.get('lf_im_frac') or 0) >= 0.7
             and float(ft.get('lf_im_med') or 0) > thr_lf)
    se = series_l_evidence(ft)
    ser_ok = bool(se.get('phase_rule') or se.get('sign_rule'))
    return bool(loop_ok or lf_ok or ser_ok)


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
    top3_im_pos = int(np.sum(z[-3:].imag > 0)) if n >= 3 else int(
        np.sum(z.imag > 0))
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
        top3_im_pos=int(top3_im_pos),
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


def series_l_evidence(ft):
    """串联 L 的软证据分级（P3；只分级/说明，不改候选池）。

    返回 dict(level, hf_phase, top3, phase_rule, sign_rule, thr)：
      phase_rule = hf_phase > HF_PHASE_TRIGGER（route_models 的候选触发阈值）
      sign_rule  = top3_im_pos >= 2（_detect_L 判据1：最高 3 点 Im>0 过半）
      level:
        strong = phase_rule 且 sign_rule（两判据一致，如 2EMC 系列 hf≥28°）
        mid    = 仅其一（3E：符号命中、相位 0–8°；或高频相位单独超阈值）
        weak   = 无符号、相位灰区 HF_PHASE_GREY < hf <= 8°（只提示）
        none   = 其余
    说明：`level` 不进入任何判决/扩池/早停条件；`phase_rule` 才是 route_models
    加 V-K*-L 的依据（与 P9 完全一致），`sign_rule` 由 fit_pipeline._detect_L
    在池中无带 L 模型时兜底（auto_L）。
    """
    ft = ft or {}
    try:
        hp = float(ft.get('hf_phase') or 0.0)
    except (TypeError, ValueError):
        hp = 0.0
    t3 = int(ft.get('top3_im_pos') or 0)
    pr = bool(hp > HF_PHASE_TRIGGER)
    sr = bool(t3 >= 2)
    if pr and sr:
        lvl = 'strong'
    elif pr or sr:
        lvl = 'mid'
    elif hp > HF_PHASE_GREY:
        lvl = 'weak'
    else:
        lvl = 'none'
    return dict(level=lvl, hf_phase=round(hp, 1), top3=t3,
                phase_rule=pr, sign_rule=sr, thr=HF_PHASE_TRIGGER)


def fingerprint_confidence(ft, flags=None):
    """指纹置信度（P2 软证据 + P3 分档，仅用于优先级与说明，不用于硬排除）。

    三层口径（任务书 §3.7）：
      - high：高置信度指纹可**减少候选数**——串联 L（P3：两判据一致的
        `series_l_evidence.level=='strong'`；仅符号/仅相位命中记为 mid，
        仍加 V-K*-L 候选但置信度降一档）、明显 Warburg 尾（斜率+相位+
        Nyquist 斜率同时成立）、明确阻塞/电容尾；
      - mid ：中低置信度指纹只**调优先级**（回环带、低频感抗占比、峰数、
        仅单一判据命中的串联 L 证据）；
      - low ：不可辨识维度（K1/K2/K3 档数、弧内 L、复杂并联支路）完全交给
        拟合证据——没有识别出第二个弧不代表不存在，K2/K3 永远不因指纹删除。
    返回值里的 k_order 恒为 'low'：峰计数不可靠（重叠弧只有 1–2 可见峰），
    故路由始终给 K1/K2/K3 三档基座（无弧时只给 K1 以省算力，不删档语义）。
    P3：dims 增加 `series_L` 的 strong/mid 分档与 `series_L_soft`（weak 提示，
    仅说明用）；`level` 的 high 判定只看 dims 的 'high' 项，与 P9 口径兼容。
    """
    ft = ft or {}
    fl = flags or {}
    se = (fl.get('soft') or {}).get('series_L') or series_l_evidence(ft)
    se_lvl = se.get('level')
    dims = {
        'series_L': ('high' if se_lvl == 'strong'
                     else 'mid' if se_lvl == 'mid' else None),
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
    soft = None
    if se_lvl == 'weak':
        soft = dict(hf_phase=se.get('hf_phase'), top3=se.get('top3'),
                    note='相位灰区 4–8°：仅提示，不补 -L 候选')
    out = dict(level=lvl, dims=dims,
               note='指纹只减少计算量/调优先级，最终拓扑由拟合证据裁决；'
                    'K2/K3 与弧内 L 不因指纹被永久删除')
    if soft:
        out['soft'] = soft
    return out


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
    # P3：8° 仍是唯一的候选触发阈值（冻结）；软证据分级只进 flags['soft']
    # 与说明文案，不改变候选池。符号判据（top3 Im>0 ≥2）由 fit_pipeline 的
    # auto_L 在池中无带 L 模型时兜底 —— 两处在逻辑上是「并集」（见
    # _detect_L），P3 把这条并集关系在 route 里写明。
    _se = series_l_evidence(ft)
    _hp = ft.get('hf_phase')
    if _se['phase_rule']:
        new = add('V-K1-ZARC-L', 'V-K2-ZARC-L', 'V-K3-ZARC-L')
        if new:
            if _p9_enabled():
                why.append('高频相位 %s°（>%s°，软证据 %s）→ 加 '
                           'V-K1/K2/K3-ZARC-L（候选触发条件，非物理判据）'
                           % (_hp, int(HF_PHASE_TRIGGER), _se['level']))
            else:
                # 回滚（BMDRT_ROUTE_P9=0）：旧文案逐字不变
                why.append('高频相位 %s°（>8°）→ 加 V-K1/K2/K3-ZARC-L' % _hp)
        flags['series_L'] = True
    elif _p9_enabled() and _se['sign_rule']:
        why.append('最高3点 Im>0 过半（%s/3）→ 含感抗证据（软证据 %s，相位 %s°；'
                   '由 auto_L 补 V-K*-L / 拟合裁决）'
                   % (_se['top3'], _se['level'], _hp))
    elif _p9_enabled() and _se['level'] == 'weak':
        why.append('高频相位 %s° 处于灰区（%s–%s°）→ 仅提示，不补 -L'
                   % (_hp, int(HF_PHASE_GREY), int(HF_PHASE_TRIGGER)))
    if _p9_enabled():
        # 软证据只进 P9 路径的 flags（回滚路径保持旧 flags 字段集不变）
        flags['soft'] = dict(series_L=_se)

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
        for m in _canon_pool(extra):
            if m not in pool:
                pool.append(m)
        if _feature_gate_enabled() and not inductive_evidence(ft):
            pool = [m for m in pool if m not in L_TOPOLOGY_P]
        return pool
    pool = escalation_batches(extra=extra, ft=ft)[0]
    return pool


def escalation_batches(extra=None, ft=None):
    """二档筛选池拆两批（P9 P1-2 分批早停，任务书 §3.5）。

    batch1 = 首轮候选 ∪ 核心 P 子集 ∪ 少量 V/NA 兜底（13 个核心 P/V-NA：
      P-arcRL / P-3arcRL / P-arcRL1 / P-arcLpar / P-3branch / P-ads /
      P-arcRL-mix / P-2arc-LR / V-K1-ZARC-W / N-nested1-W / N-nested1-Ws /
      N-nested1-Wo / T16 / T17）——这些是 140 合成里最常被选中的拓扑；
      ∪ **必要竞争哨兵**（Stage B，SENTINEL_MODELS：N-nested2-R、P-2arc-Win、
      P-par2-W）——「未运行的竞争拓扑不能被宣称已排除」：早停前必须跑过
      它们，否则批一早停判据第 6 条失败（见 early_stop_check）。blocked 时
      P-2arc-Win / P-par2-W 按证据矛盾从池里剔除，属「经过验证的排除依据」，
      不算未跑哨兵；
    batch2 = 剩余低优先级特殊模型（P-4branch / T15 / P-RW）+ X 特殊连接候选
      （X_POOL_MODELS：X-QSER-K1/K2-ZARC-W，2026-12-27 P0 shadow 后接入）——
      低优先级在 140 早停样本里从未以干净拟合实质胜过批一（T15 的 4 例 rwp
      与 chosen 相同，是等价解），留批二；早停时它们未运行，route 如实写
      unrun_models + search_complete=False。P-RW 通常已在首轮池（W 类指纹）→
      早停样本的 unrun_models 一般含 P-4branch / T15 / P-RW 中的若干或全部；
      blocked 时 W 类一并从 b1/b2 剔除。N-nested1-Wo 于 2026-12-27 升入
      batch1（见 LOW_PRIORITY_MODELS 上方注释）。X 只放 batch2：P0 shadow
      显示真实改善集中在未早停的 MoO3 4 条，早停样本无改判。
    返回 (pool, batch1, batch2)，三者均已并入 extra、去重、只含现有模型。
    注：pool 集合与 P9 相同、仅模型在 b1/b2 间移动；seed 按 seed_basis=pool
    的排序集定位（X 不占既有模型 seed 编号，见 fit_pipeline），移动批次
    不改变任何模型的 seed（不改变拟合数值）。
    """
    from fit_models import MODELS
    blocked = bool((ft or {}).get('blocked'))
    b1_core = [
        # P 弧内 L / 并列支路核心（不可辨识族全部保留）
        'P-arcRL', 'P-3arcRL', 'P-arcRL1', 'P-arcLpar', 'P-3branch',
        'P-ads', 'P-arcRL-mix', 'P-2arc-LR',
        # V/NA 兜底核心
        'V-K1-ZARC-W', 'N-nested1-W', 'N-nested1-Ws', 'N-nested1-Wo',
        'T16_bmdrt_nested2', 'T17_bmdrt_nested1',
        # 必要竞争哨兵（Stage B）：未跑不得宣称已排除
        *SENTINEL_MODELS,
    ]
    b2_core = (list(X_POOL_MODELS)
               + (list(Q6_B2_MODELS) if q6_pool_enabled() else [])
               + (list(V_PARITY_POOL) if pool_parity_enabled() else [])
               + list(LOW_PRIORITY_MODELS))
    w_models = {'P-RW', 'P-2arc-Win', 'P-par2-W'}
    extra_l = _canon_pool(extra)
    b1, b2 = [], []
    for m in extra_l:
        if m not in b1:
            b1.append(m)
    for m in b1_core:
        if m in w_models and blocked:
            continue
        if m in MODELS and m not in b1:
            b1.append(m)
    for m in b2_core:
        if m in w_models and blocked:
            continue
        if m in MODELS and m not in b1 and m not in b2:
            b2.append(m)
    if _feature_gate_enabled() and not inductive_evidence(ft):
        # 特征门（Stage D7）：数据无可观测感抗 → 池里不放含 L 的 P 拓扑
        b1 = [m for m in b1 if m not in L_TOPOLOGY_P]
        b2 = [m for m in b2 if m not in L_TOPOLOGY_P]
    pool = list(b1) + [m for m in b2 if m not in b1]
    return pool, b1, b2


def _implied_structures(ft, flags=None):
    """Q5：由指纹/特征推出的「当前应被覆盖的结构类」（有序、去重）。

    只用已有软证据（不新造特征/阈值）：series_L 软证据 strong/mid 或
    flags['series_L']；flags 的 loop / warb / blocked / lf_ind / nested。
    K 档、弧内 L、并联支路等不可辨识维度不入此表（指纹恒 low）。
    """
    fl = flags or {}
    ft = ft or {}
    se = (fl.get('soft') or {}).get('series_L')
    if not isinstance(se, dict):
        try:
            se = series_l_evidence(ft)
        except Exception:
            se = {}
    out = []
    if fl.get('series_L') or str((se or {}).get('level') or '') in ('strong',
                                                                    'mid'):
        out.append('series_L')
    for k in ('loop', 'warb', 'blocked', 'lf_ind', 'nested'):
        if fl.get(k):
            out.append(k)
    return out


def _structure_covered(cls, evaluated):
    """该类结构是否已有代表模型被实跑（evaluated 为非 skipped 的模型名）。"""
    ev = [str(m) for m in (evaluated or ())]
    if not ev:
        return False
    if cls == 'series_L':
        return any(m.endswith('-ZARC-L') or m == 'P-2arc-LR' for m in ev)
    if cls == 'loop':
        return any(m in ('P-arcRL', 'P-3arcRL', 'P-arcRL1',
                         'T16_bmdrt_nested2') for m in ev)
    if cls == 'warb':
        return any(m.endswith(('-W', '-Ws', '-Wo'))
                   or m in ('P-RW', 'P-2arc-Win', 'P-par2-W') for m in ev)
    if cls == 'blocked':
        try:
            from fit_models import name_family
            return any(name_family(m) == 'NA' for m in ev)
        except Exception:
            return any(m.startswith('N-') for m in ev)
    if cls == 'lf_ind':
        try:
            from fit_models import name_family
            return any(name_family(m) == 'P' for m in ev)
        except Exception:
            return any(m.startswith('P-') for m in ev)
    if cls == 'nested':
        return any(m.startswith('N-') or m == 'T16_bmdrt_nested2' for m in ev)
    return True


def missing_structures(ft, flags, fits):
    """Q5：返回未覆盖的结构类清单（有证据但当前结果集里没有该类代表被实跑）。"""
    ev = [m for m, d in (fits or {}).items()
          if isinstance(d, dict) and not d.get('skipped')]
    return [c for c in _implied_structures(ft, flags)
            if not _structure_covered(c, ev)]


def _chosen_frac_best(fits, ch):
    """chosen 的 frac_best（多起点稳定性）；缺失/非法 → None（不参与判断）。"""
    try:
        v = ((fits or {}).get(ch) or {}).get('frac_best')
    except Exception:
        return None
    if v is None:
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if np.isfinite(v) else None


def _struct_missing_msg(miss):
    return '未覆盖结构：%s' % '、'.join(_STRUCT_LABEL.get(c, c) for c in miss)


def need_escalate(res, ft, flags=None):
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

    Q5（2027-01-01，STOP_POLICY=q5_v1）：
      · 0.5 绝对底线不再单独拍板：阈值 max(K_MULT·ne, 0.5) 只回答「rwp 够不够低」，
        还必须同时满足下面三项证据才允许停（任一不满足即扩，标签
        coverage/uncertain/unstable）；S132 pads 首轮 Rwp 0.4825≤0.5 但低噪声 B 态
        + 候选不可区分 → 扩池；
        - 结构覆盖：missing_structures(ft, flags, fits) 非空 → coverage；
        - 低噪声区（ne<0.5）状态 B（候选不可区分）→ uncertain；
        - chosen frac_best<0.50（多起点不稳，有该字段时才判）→ unstable。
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
    # Q5：0.5 绝对底线只作为 rwp 阈值的一部分保留（低噪声区仍在用），
    # 不再能「单独拍板停」：还要过结构覆盖 / 低噪声状态 / 稳定三项证据。
    thr = max(float(k) * ne, 0.5)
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
    # ---- Q5：结构覆盖 / 低噪声区状态 / 多起点稳定（任一命中即扩） ----
    miss = []
    fb = _chosen_frac_best(fits, ch)
    if _stop_q5_enabled():
        miss = missing_structures(ft, flags, fits)
        if miss and tag != 'hard':
            why.append(_struct_missing_msg(miss))
            if tag == 'stop':
                tag = 'coverage'
        if ne < LOW_NOISE_SPLIT and st == 'B' and tag != 'hard':
            why.append('低噪声区（噪声 %.3f<%.2f）状态 B（候选不可区分），不足以停'
                       % (ne, LOW_NOISE_SPLIT))
            if tag == 'stop':
                tag = 'uncertain'
        if fb is not None and fb < STOP_FRAC_BEST_MIN and tag != 'hard':
            why.append('chosen 多起点不稳（frac_best=%.2f<%.2f）'
                       % (fb, STOP_FRAC_BEST_MIN))
            if tag == 'stop':
                tag = 'unstable'
    return bool(why), why, dict(
        state=st, rwp=(round(rwp, 4) if rwp is not None else None),
        thr=round(thr, 3), k=round(k, 2), noise=round(ne, 3),
        why=tag, veto=hit, resid=rs, policy=STOP_POLICY,
        low_noise=bool(ne < LOW_NOISE_SPLIT),
        structures_implied=_implied_structures(ft, flags),
        structures_missing=miss, frac_best=fb)


def _tokens_of(models):
    if models is None:
        return []
    if isinstance(models, str):
        return [models]
    return list(models)


#: Q7 影子模式令牌（models=['AUTO_SHADOW']）：AUTO + 调度影子记录，
#: 不看 BMDRT_SCHED；不改 chosen/state（与 BMDRT_SCHED=shadow 同一产物）。
SHADOW_TOKEN = 'AUTO_SHADOW'


def has_auto_token(models):
    return any(str(t).strip().upper() in (AUTO_TOKEN, SHADOW_TOKEN)
               for t in _tokens_of(models))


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


def _competition_report(res, ch, rwp, ft, sentinels=None, ran=None):
    """竞争集合检查（Stage B）：在**已运行**的候选里找与 chosen 竞争的拓扑。

    返回 dict(best, best_model, gain, competitors, unrun_sentinels)：
      · best / best_model：已跑「可采纳（无硬门）」候选里 rwp 最优者；
      · gain：chosen 相对 best 的劣化比例（0 表示 chosen 就是已跑内最优）；
      · competitors：rwp 优于 chosen（允许 EARLY_STOP_GAP 容差内）的可采纳
        候选列表 [model, rwp, bic]；
      · unrun_sentinels：必要竞争哨兵里**没跑**（缺或 skipped）的模型——这些
        不能被宣称已排除。
    只比对已跑候选的面板数值（rwp_w / bic / gates.hard），不改任何判决。
    """
    res = res or {}
    dec = res.get('dec') or {}
    fits = res.get('fits') or {}
    gates = dec.get('gates') if isinstance(dec.get('gates'), dict) else {}
    ran = set(ran or [])

    def _hard(m):
        g = gates.get(m)
        if not isinstance(g, dict):
            return False
        return bool(g.get('hard'))

    best = None
    best_m = None
    comp = []
    for m, d in fits.items():
        if not isinstance(d, dict) or d.get('skipped'):
            continue
        if _hard(m):
            continue
        v = d.get('rwp_w')
        try:
            v = float(v)
        except (TypeError, ValueError):
            continue
        if not np.isfinite(v):
            continue
        if best is None or v < best:
            best, best_m = v, m
        if m != ch and rwp is not None and v < rwp * (1.0 + EARLY_STOP_GAP):
            b = d.get('bic')
            comp.append([m, round(v, 4),
                         (round(float(b), 2) if b is not None else None)])
    comp.sort(key=lambda t: t[1])
    # 必要竞争哨兵是否都已跑（跑过且未 skipped）
    un = []
    for m in (sentinels or ()):
        d = fits.get(m)
        if (m not in fits or (isinstance(d, dict) and d.get('skipped'))
                or m not in ran):
            un.append(m)
    return dict(
        best=(round(float(best), 4) if best is not None else None),
        best_model=best_m,
        gain=(round((rwp / best - 1.0), 4)
              if (best and rwp is not None and best > 0) else None),
        competitors=comp, unrun_sentinels=un)


def early_stop_check(res, ft, first=None, first_pool=None, sentinels=None,
                     flags=None):
    """二档第一批跑完后的早停判定（P9 P1-2 + Stage B 竞争集合保护 + Q5）。

    把「计算早停（compute stop）」与「搜索完成（search complete）」分开：
      compute stop = 条件 1–9 满足，**可以停止继续花算力**；
      competition covered = 必要竞争哨兵都跑过（未跑的竞争拓扑不得被宣称
      已排除）。两者由返回值 meta 的 `competition_ok` / `unrun_sentinels`
      如实报告；route 层再把「整池是否全跑完（search_complete）」与
      「未跑模型清单（unrun_models）」写清楚（见 fit_spectrum_auto）。

    必须**同时**满足（任一不满足 → 跑第二批）：
      1. 判决状态 A/B 且 chosen 的加权 Rwp 有限；
      2. Rwp ≤ max(1.50·noise_est, 0.5)（已到噪声底附近，无大幅改善空间）；
         （1.50 由 140 合成实测校准：1.25 只覆盖 35/78；1.50 覆盖 51/78；
         1.60 起会多停 3 条而收益仍为 0，但裕度变窄，取 1.50；
         Q5：0.5 绝对底线不再单独拍板，须同时过 7–9 三项证据）
      3. chosen 的残差结构干净（否决未命中：无弧形/趋势/连续偏差）；
      4. chosen 的 Rwp 与批内可采纳候选的最优 Rwp 相差 ≤10%（不丢更优解释）；
      5. 若首轮已是 A 态且 chosen 仍是首轮模型：批一后 chosen 不变、Rwp 变化
         <5%（证据稳定，没有出现「换了个解释」的迹象）。
      6. Stage B：必要竞争哨兵（sentinels，默认 SENTINEL_MODELS）都已运行
         且未 skipped；未跑者在 meta['unrun_sentinels'] 列出。
      7. Q5 结构覆盖：指纹/特征暗示的结构类（串联 L / 回环 / W / 阻塞 /
         低频感抗 / 嵌套）都已有代表被实跑（missing_structures 为空）；
      8. Q5 低噪声区（ne<0.5）：状态须为 A（B 候选不可区分不足以停）；
      9. Q5 多起点稳定：chosen.frac_best ≥ 0.50（有该字段时）。
    返回 (bool, reasons, meta)。meta 含 state/rwp/thr/veto/resid/competition/
    competition_ok/unrun_sentinels/stopped_by/policy。
    """
    res = res or {}
    dec = res.get('dec') or {}
    st = dec.get('state')
    ch = res.get('chosen')
    rwp = _first_rwp(res)
    ft = ft or {}
    ne = float(ft.get('noise_est') or 0.8)
    # Q5：阈值仍是 max(K·ne, 0.5)，但 0.5 不再单独决定停（见下方 7–9 证据项）
    thr = max(float(EARLY_STOP_RWP_MULT) * ne, 0.5)
    fail = []
    if sentinels is None:
        sentinels = tuple(SENTINEL_MODELS)
    fits0 = res.get('fits') or {}
    ran0 = [m for m, d in fits0.items()
            if isinstance(d, dict) and not d.get('skipped')]
    if st not in ('A', 'B') or not ch or rwp is None:
        # 状态不可采纳 → 必然不停（stopped_by='state'）。竞争哨兵是否已跑
        # 按 fits 如实统计（不得把已跑哨兵写成未跑，否则与 search_scope /
        # search_complete 自相矛盾）。
        fail.append('批一状态 %s 不可采纳' % (st or '?'))
        comp0 = _competition_report(res, ch, rwp, ft, sentinels=sentinels,
                                    ran=ran0)
        un0 = list(comp0.get('unrun_sentinels') or [])
        return False, fail, dict(state=st, rwp=rwp, thr=round(thr, 3),
                                 competition=comp0,
                                 competition_ok=(not un0),
                                 unrun_sentinels=un0,
                                 stopped_by='state')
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
    # ---- Q5（7–9）：结构覆盖 / 低噪声区状态 / 多起点稳定 ----
    miss, fb_ = [], _chosen_frac_best(fits, ch)
    if _stop_q5_enabled():
        miss = missing_structures(ft, flags, fits)
        if miss:
            fail.append(_struct_missing_msg(miss))
        if ne < LOW_NOISE_SPLIT and st == 'B':
            fail.append('低噪声区（噪声 %.3f<%.2f）状态 B 不足以停'
                        % (ne, LOW_NOISE_SPLIT))
        if fb_ is not None and fb_ < STOP_FRAC_BEST_MIN:
            fail.append('chosen 多起点不稳（frac_best=%.2f<%.2f）'
                        % (fb_, STOP_FRAC_BEST_MIN))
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
    # 6) Stage B：竞争集合检查（哨兵未跑 → 不能宣称已排除竞争拓扑）
    ran = [m for m, d in fits.items()
           if isinstance(d, dict) and not d.get('skipped')]
    comp = _competition_report(res, ch, rwp, ft, sentinels=sentinels, ran=ran)
    un = list(comp.get('unrun_sentinels') or [])
    if un:
        fail.append('必要竞争哨兵未运行（%s）→ 不能宣称已排除竞争拓扑'
                    % '、'.join(un))
    _nb = len(fail)
    return (not fail), fail, dict(
        state=st, rwp=round(rwp, 4), thr=round(thr, 3), veto=hit, resid=rs,
        competition=comp,
        competition_ok=(not un),
        unrun_sentinels=un,
        stopped_by=('none' if _nb == 0 else
                    ('competition' if un and _nb == 1 and not hit and
                     rwp <= thr else 'conditions')),
        policy=STOP_POLICY, low_noise=bool(ne < LOW_NOISE_SPLIT),
        structures_implied=_implied_structures(ft, flags),
        structures_missing=miss, frac_best=fb_)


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


# ---------------------------------------------------------------------------
# P3：调度器接入（规格 §9）——BMDRT_SCHED = off / shadow / on
# ---------------------------------------------------------------------------
def _pure_auto_request(tokens):
    """恰好是 ['AUTO']（不含额外族令牌）→ on 模式才改走调度器。"""
    return [str(t).strip().upper() for t in _tokens_of(tokens)] == [AUTO_TOKEN]


SCHED_L0_BUDGET_S_DEFAULT = 300.0


def sched_l0_budget_s():
    """线上 shadow/on 的 L0 墙钟预算秒数（Q15 修复：与离线主表 sched_eval 对齐）。

    此前 fit_route 调 fit_spectrum_sched 未传 l0_budget_s，走了 fit_sched 的
    25–80 s 默认预算闸（107 条真实谱回放实测 6.5% 触发 L0 超时截断，最多一条
    48/76 模型 L0 未评估），而离线主表 sched_eval 传的是 l0_budget_s=300.0。
    env `BMDRT_SCHED_L0_BUDGET_S` 可覆盖（<=0 表示回退 fit_sched 原生默认预算）。
    """
    try:
        v = float(os.environ.get('BMDRT_SCHED_L0_BUDGET_S')
                  or SCHED_L0_BUDGET_S_DEFAULT)
    except (TypeError, ValueError):
        v = SCHED_L0_BUDGET_S_DEFAULT
    return (v if v > 0 else None)


def _sched_call_kwargs(kw, with_progress=False):
    """fit_spectrum_auto 的 kw → fit_spectrum_sched 的形参子集（不含 engine）。

    with_progress=False（shadow）：不把进度回调转给影子运行（影子是生产跑完后的
    附加计算，不能改前端已完成的进度）；with_progress=True（on）：进度透传，
    由 fit_spectrum_sched 按 L0 0–45% / L1 45–100% 分两段上报。
    """
    keys = ['n_starts', 'auto', 'zim_sign', 'f_phase_deg',
            'allow_extrapolate', 'auto_L', 'custom', 'mask']
    if with_progress:
        keys.append('progress')
    return {k: kw[k] for k in keys if k in kw}


def _num_or_none(x, nd=4):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v or v in (float('inf'), float('-inf')):
        return None
    return round(v, nd)


def sched_summary(res, prod=None):
    """调度器结果的紧凑摘要（写 route['shadow_sched'] / on 模式 route['sched']）。

    只放标量、名单与 claim，不放 fits/曲线；供真实流量对照 prod 与后续审计。
    """
    dec = res.get('dec') or {}
    s = res.get('sched') or {}
    cov = res.get('coverage') or {}
    ch = res.get('chosen')
    ft = (res.get('fits') or {}).get(ch) or {}
    out = dict(
        chosen=ch, state=dec.get('state'),
        bic=_num_or_none(ft.get('bic'), 2), rwp_w=_num_or_none(ft.get('rwp_w')),
        l1_pool=list(s.get('l1_pool') or []),
        promoted=list(s.get('promoted') or []),
        n_l0=s.get('n_l0'), n_l0_failed=s.get('n_l0_failed'),
        n_l0_cache_hits=s.get('n_l0_cache_hits'),
        truncated=bool(s.get('truncated')),
        l0_elapsed_s=s.get('l0_elapsed_s'),
        l2_elapsed_s=s.get('l2_elapsed_s'),
        l0_budget_s=_num_or_none(s.get('l0_budget_s'), 2),
        l1_elapsed_s=s.get('l1_elapsed_s'),
        total_s=s.get('total_s'),
        params=s.get('params'),
        l2=({k: (s.get('l2') or {}).get(k) for k in
             ('policy', 'probed', 'probed_models', 'improved',
              'promoted_new', 'starts_used', 'extra_starts_cap',
              'time_budget_s', 'probe_max_nfev', 'elapsed_s', 'truncated',
              'remaining', 'pool_n_before', 'pool_n_after', 'error')}
            if isinstance(s.get('l2'), dict) else None),
        coverage=dict(stage=cov.get('stage'), claim=cov.get('claim'),
                      search_complete=cov.get('search_complete'),
                      families=cov.get('families')),
    )
    if prod is not None:
        pdec = prod.get('dec') or {}
        pch = prod.get('chosen')
        pft = (prod.get('fits') or {}).get(pch) or {}
        pb = _num_or_none(pft.get('bic'), 2)
        out['prod'] = dict(chosen=pch, state=pdec.get('state'), bic=pb,
                           rwp_w=_num_or_none(pft.get('rwp_w')))
        out['same_chosen'] = bool(ch == pch)
        out['bic_delta'] = (round(out['bic'] - pb, 2)
                            if out['bic'] is not None and pb is not None
                            else None)
    return out


def _attach_shadow(res, summary=None, error=None):
    """只写 dec['route']['shadow_sched']；不碰 chosen/state/fits/ranking。"""
    dec = res.get('dec')
    if not isinstance(dec, dict):
        return
    rt = dec.get('route')
    if not isinstance(rt, dict):
        rt = {}
        dec['route'] = rt
    if summary is not None:
        rt['shadow_sched'] = summary
    else:
        rt['shadow_sched'] = dict(mode='shadow', error=str(error or 'failed')[:400])


def _sched_on_result(r):
    """on 模式：给调度结果补最小 route 记录（panel_fitjob/前端按 route 读）。"""
    import fit_sched as _fs
    dec = r.get('dec')
    if not isinstance(dec, dict):
        dec = {}
        r['dec'] = dec
    cov = r.get('coverage') or {}
    sm = sched_summary(r)
    rt = dict(token=AUTO_TOKEN, policy='sched', sched_mode=_fs.sched_mode(),
              sched=sm, coverage=cov, search_scope='sched',
              search_complete=bool(cov.get('search_complete')),
              selected_from='l1', final_selected=r.get('chosen'),
              escalated=False, early_stop=False,
              unrun_models=[e.get('model') for e in
                            (cov.get('not_evaluated_models') or [])])
    dec['route'] = rt
    r['coverage'] = cov
    if dec.get('reason'):
        dec['reason'] = (
            '调度路由：L0 全覆盖 %s 模型 → 晋级/指纹入 L1 %d 个 → 状态 %s'
            '（L0 %.1f s + L1 %.1f s）。%s'
            % (sm.get('n_l0'), len(sm.get('l1_pool') or []), sm.get('state'),
               float(sm.get('l0_elapsed_s') or 0.0),
               float(sm.get('l1_elapsed_s') or 0.0), dec['reason']))
    return r


def fit_spectrum_auto(f, zre, zim, tokens, **kw):
    """fit_spectrum(models 含 'AUTO') 入口；P3 起按 BMDRT_SCHED 分派（规格 §9）。

    - off（默认）：直接走原实现，与现状逐位一致（不跑调度器、不写新字段）。
    - shadow：AUTO 照常跑完，再追加跑一次调度影子（同谱同参，覆盖 U0）；
      只写 dec['route']['shadow_sched']，不改 chosen/state/fits/ranking。
    - on：恰好 ['AUTO'] 的请求直接走调度器（fit_spectrum_sched），route 记
      policy='sched'；带额外族令牌时仍走原指纹路由（避免丢调用方指定的族）。
    - 调度调用的 L0 预算由 sched_l0_budget_s() 提供（默认 300 s，与离线主表对齐）。
    影子/调度异常一律被吞掉（影子写 error 标记），绝不影响生产结果。
    """
    import fit_sched as _fs
    mode = _fs.sched_mode()
    engine = str(kw.get('engine') or 'ls').strip().lower()
    toks = list(_tokens_of(tokens))
    force_shadow = any(str(t).strip().upper() == SHADOW_TOKEN for t in toks)
    toks_clean = [t for t in toks
                  if str(t).strip().upper() != SHADOW_TOKEN]
    if mode in ('on', 'shadow') and engine == 'ls':
        if mode == 'on' and _pure_auto_request(toks_clean):
            try:
                _skw = _sched_call_kwargs(kw, with_progress=True)
                _skw.setdefault('l0_budget_s', sched_l0_budget_s())
                r = _fs.fit_spectrum_sched(f, zre, zim, **_skw)
                return _sched_on_result(r)
            except Exception:
                # 调度失败退回原指纹路由（不让 on 模式把请求打挂）
                pass
        elif mode == 'shadow':
            res = _fit_spectrum_auto_impl(f, zre, zim, toks_clean, **kw)
            try:
                _skw = _sched_call_kwargs(kw, with_progress=False)
                _skw.setdefault('l0_budget_s', sched_l0_budget_s())
                r2 = _fs.fit_spectrum_sched(f, zre, zim, **_skw)
                sh = sched_summary(r2, prod=res)
                sh['mode'] = 'shadow'
                _attach_shadow(res, sh)
            except Exception as e:                   # pragma: no cover
                _attach_shadow(res, None, error='%s: %s' % (type(e).__name__, e))
            return res
    if force_shadow and engine == 'ls':
        # Q7：AUTO_SHADOW 令牌（env=off 时也跑影子；只记 shadow_sched，不改判决）
        res = _fit_spectrum_auto_impl(f, zre, zim, toks_clean, **kw)
        try:
            _skw = _sched_call_kwargs(kw, with_progress=False)
            _skw.setdefault('l0_budget_s', sched_l0_budget_s())
            r2 = _fs.fit_spectrum_sched(f, zre, zim, **_skw)
            sh = sched_summary(r2, prod=res)
            sh['mode'] = 'shadow'
            sh['token_forced'] = True
            _attach_shadow(res, sh)
        except Exception as e:                       # pragma: no cover
            _attach_shadow(res, None, error='%s: %s' % (type(e).__name__, e))
        return res
    return _fit_spectrum_auto_impl(f, zre, zim, toks_clean, **kw)


def _fit_spectrum_auto_impl(f, zre, zim, tokens, **kw):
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
    # Stage B：首轮 seed 与批一/整池统一口径（seed_basis=二档整池）。
    # 旧口径首轮无 seed_basis → 非 V 模型（P-* / T16 / NA）seed=池内下标，
    # 与批一按整池下标给的 seed 不同（Stage A 发现：真实 22 条 18 个槽位、
    # 140 条 76 个槽位）；批一 prefit 复用首轮结果时，实际用的是首轮 seed
    # 的拟合值。统一后首轮拟合 == 同池单跑，prefit 语义与 seed_basis 一致。
    # 回滚（BMDRT_ROUTE_P9=0）保持旧口径（首轮不传 seed_basis）。
    _sb0 = None
    if _p9_enabled():
        try:
            _b0 = escalation_batches(sel + extra, ft=ft)
            _sb0 = (_b0[0] if isinstance(_b0, tuple) else list(_b0)) or None
        except Exception:
            _sb0 = None
    # 进度分段：首轮 0–0.35，批一 0.35–0.75，批二 0.75–0.95
    res = fit_spectrum(f, zre, zim, models=sel,
                       progress=_scaled_progress(_prog, 0.0, 0.35),
                       seed_basis=_sb0, **kw2)
    if _prog is not None:
        kw2['progress'] = _scaled_progress(_prog, 0.35, 0.75)
    # Q5：传 flags（结构覆盖证据）；兼容旧 monkeypatch（只接 2 个参数）
    try:
        esc, esc_why, esc_meta = need_escalate(res, ft, flags=flags)
    except TypeError:
        esc, esc_why, esc_meta = need_escalate(res, ft)
    meta = esc_meta or {}
    policy = POLICY if _p9_enabled() else 'fingerprint_v3'
    fc1 = res.get('fit_counts') or {}
    if _p9_enabled():
        route = dict(
            token=AUTO_TOKEN, policy=policy,
            pool_revision=(Q6_POOL_REVISION if q6_pool_enabled() else 'pre_q6'),
            flags=flags,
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
            stop_policy=STOP_POLICY,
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
        # Stage B：不扩池 = 只跑了首轮池；搜索边界如实声明（未跑二档池）
        try:
            _pl = escalation_batches(sel + extra, ft=ft)[0]
        except Exception:
            _pl = []
        _ran0 = set((res.get('fits') or {}).keys())
        route['search_scope'] = 'first_only'
        route['search_complete'] = False
        route['unrun_models'] = [m for m in _pl if m not in _ran0]
        # 覆盖记账（P0 过渡口径，规格 §5）：未扩池 = 声明首轮 ∪ 二档池，未跑二档池
        try:
            from fit_coverage import build_legacy_coverage
            route['coverage'] = build_legacy_coverage(
                declared=list(sel) + list(_pl),
                fits=(res.get('fits') or {}),
                gates=(dec.get('gates') or {}),
                unrun=route['unrun_models'], unrun_note='first_only',
                search_scope='first_only', search_complete=False)
            res['coverage'] = route['coverage']
        except Exception:
            pass
        # Stage D1：C 态归因结构化标记（只读元数据，不改判决与数值）
        route['diagnostics'] = dec.get('diagnostics')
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
    # Stage B：哨兵只对「确实在池里」的模型要求（blocked 时 P-2arc-Win /
    # P-par2-W 被证据矛盾剔除，属已验证排除，不列未跑）；池里没有的哨兵不要求。
    _sent_here = tuple(m for m in SENTINEL_MODELS if m in set(pool))
    try:
        ok_stop, stop_fail, stop_meta = early_stop_check(
            res_b1, ft, first=first_info, first_pool=sel,
            sentinels=_sent_here, flags=flags)
    except TypeError:                      # 兼容旧 monkeypatch
        ok_stop, stop_fail, stop_meta = early_stop_check(
            res_b1, ft, first=first_info, first_pool=sel,
            sentinels=_sent_here)
    _comp = stop_meta.get('competition') or {}
    route['early_stop_detail'] = dict(
        state=stop_meta.get('state'), rwp=stop_meta.get('rwp'),
        thr=stop_meta.get('thr'), veto=stop_meta.get('veto') or [],
        reasons=stop_fail,
        competition=_comp,
        competition_ok=bool(stop_meta.get('competition_ok', True)),
        unrun_sentinels=list(stop_meta.get('unrun_sentinels') or []),
        stopped_by=stop_meta.get('stopped_by'),
        policy=stop_meta.get('policy'),
        low_noise=stop_meta.get('low_noise'),
        structures_missing=stop_meta.get('structures_missing') or [],
        frac_best=stop_meta.get('frac_best'))
    if not b2:
        ok_stop = False
        stop_fail = ['batch2 为空（无剩余二档模型）']
    _fin = res_b1
    _fin_stage = 'batch1'
    _extra_cnt = dict(actual=0, cache=0)
    _fc_b2 = {}
    if ok_stop:
        route['early_stop'] = True
        route['early_stop_reasons'] = [
            '批一后 Rwp≤%.2f×噪声、残差结构干净、批内无更优解释、必要竞争'
            '哨兵 %s 已跑' % (EARLY_STOP_RWP_MULT, '/'.join(_sent_here))]
        # Stage B：计算早停 ≠ 搜索完成——批二模型尚未运行，如实声明边界
        route['search_scope'] = 'batch1_only'
        route['search_complete'] = False
        route['unrun_models'] = list(b2)
    else:
        # 批二：批一/首轮结果全部复用，只新跑 batch2 模型
        kw3 = dict(kw2)
        if _prog is not None:
            kw3['progress'] = _scaled_progress(_prog, 0.75, 0.95)
        res_b2 = fit_spectrum(f, zre, zim, models=pool,
                              prefit=res_b1.get('fits'), seed_basis=pool,
                              **kw3)
        fc_b2 = res_b2.get('fit_counts') or {}
        _fc_b2 = fc_b2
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
    if not route.get('search_scope'):
        _fits_fin = set((_fin.get('fits') or {}).keys())
        route['unrun_models'] = [m for m in pool if m not in _fits_fin]
        route['search_scope'] = 'full_pool'
        route['search_complete'] = (not route['unrun_models'])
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
    # P0：把各批累计计数写回返回值 —— 此前 fit_counts 只含最后一批子流水线
    # （MoO3 14 谱合计报 66 次实际拟合、真实 344 次），provenance.cache 因此低估。
    try:
        _fin['fit_counts'] = dict(
            actual=route['actual_fits'], cache=route['cache_hits'],
            reuse=route['reuse_hits'],
            skipped=sum(int((x or {}).get('skipped') or 0)
                        for x in (fc1, fc_b1, _fc_b2)),
            secs=round(sum(float((x or {}).get('secs') or 0.0)
                           for x in (fc1, fc_b1, _fc_b2)), 2),
            pool_n=len(pool))
    except Exception:
        pass
    dec2 = _fin.get('dec') or {}
    route.update(esc_chosen=ch_fin, esc_state=dec2.get('state'))
    # Stage D1：C 态归因结构化标记（只读元数据，不改判决与数值）
    route['diagnostics'] = dec2.get('diagnostics')
    # 覆盖记账（P0 过渡口径，规格 §5）：声明 = 二档池，未跑 = 早停/首轮未扩池
    try:
        from fit_coverage import build_legacy_coverage
        _cov = build_legacy_coverage(
            declared=list(pool), fits=(_fin.get('fits') or {}),
            gates=(dec2.get('gates') or {}),
            unrun=(route.get('unrun_models') or []),
            unrun_note=('early_stop' if route.get('early_stop')
                        else 'first_only'),
            search_scope=route.get('search_scope'),
            search_complete=route.get('search_complete'))
        route['coverage'] = _cov
        _fin['coverage'] = _cov
    except Exception:
        pass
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

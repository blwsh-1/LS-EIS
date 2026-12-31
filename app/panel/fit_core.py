# -*- coding: utf-8 -*-
"""拟合核心：数值稳健性配置、结果元数据、参数变换、加权最小二乘与多起点 fit_one。

从 fit_engine.py 拆出（P1-3）。只依赖 fit_models（模型注册与常量），不反向 import。
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess

import numpy as np

from fit_models import (
    K_SCAN_MAX, MODELS, _auto_starts, _k_of, least_squares, name_family,
    student_t,
)


# ---------------------------------------------------------------------------
# 数值稳健性升级（2026-12-11，与 EIS Battery Intelligence 口径对齐）
#   * 权重地板改成相对 |Z|：不再把 1e-3 Ω 硬编码进目标函数（换单位不改目标）
#   * 正参数在对数空间拟合：Q/R 跨数量级时，默认 2-point 的绝对步长会远大于
#     Q 本身，导数几乎估不出来；log10 后 y~O(1–20)，步长与量纲无关。
#   * 显式中心差分 jac + 缓存：比 scipy 默认前向差分稳，且 fun/jac 同点复用。
#   * 协方差走 SVD/pinv：病态时不再静默变成 NaN，弱可辨识方向单独标记。
#   * 争议谱 DE 复核：仅在 top2 打平且诊断冲突时做，默认不增加常规耗时。
#
# 三个环境开关供 A/B 与回退（默认全开）：
#   BMDRT_FIT_LOGSPACE=0  关 log 参数化
#   BMDRT_FIT_EXPLICIT_JAC=0  关显式 jac（退回 scipy 2-point）
#   BMDRT_FIT_DE_CHECK=0  关争议谱 DE 复核
# ---------------------------------------------------------------------------
WEIGHT_FLOOR_REL = 1e-12
JAC_REL_STEP = 1e-5
LOGSPACE_FIT = os.environ.get('BMDRT_FIT_LOGSPACE', '1') != '0'
EXPLICIT_JAC = os.environ.get('BMDRT_FIT_EXPLICIT_JAC', '1') != '0'
DE_GLOBAL_CHECK = os.environ.get('BMDRT_FIT_DE_CHECK', '1') != '0'

# ---------- 统一结果元数据（P2）----------
_SOURCE_COMMIT = None


def build_id():
    """本构建标识（task 2a）：无 .git 的安装/绿色包用它替代 commit。

    优先级：环境变量 BMDRT_FIT_BUILD → build_info.BUILD_ID → 'unknown'。
    与 source_commit() 分开保留：带 .git 的源码树里 commit 才是代码版本，
    构建号只用于说明这是哪一次打包；两者都会写进 result_meta / provenance。
    """
    env = (os.environ.get('BMDRT_FIT_BUILD') or '').strip()
    if env:
        return env
    try:
        from build_info import BUILD_ID
        return str(BUILD_ID or 'unknown')
    except Exception:
        return 'unknown'


def model_seed(model):
    """按模型身份定址的起点 seed（Q5，BMDRT_SEED_MODE=model 时使用）。

    与池内位置无关：同一个模型在 prod 小池 / oracle 全集 / sched 晋级池里拿到
    同一个 seed，拟合只由「数据 + 模型 + 起点预算」决定。命名空间 5000–13999
    与旧的位置 seed（100+下标 / 900+parity）不重叠，避免同 seed 误撞旧缓存。
    """
    h = hashlib.sha1(str(model).encode('utf-8')).hexdigest()[:8]
    return 5000 + int(h, 16) % 9000


def seed_mode():
    """起点 seed 口径：'position'（历史默认，按池内位置）或 'model'（按模型身份）。"""
    v = (os.environ.get('BMDRT_SEED_MODE') or '').strip().lower()
    return v if v in ('position', 'model') else 'model'


def source_commit():
    """当前代码版本；可用 BMDRT_FIT_COMMIT 覆盖。

    带 .git 的源码树用 `git rev-parse HEAD`；安装版/绿色包没有 .git，
    退回 build_id()（构建号），不再落 'unknown'（除非连构建号也读不到）。
    """
    global _SOURCE_COMMIT
    if _SOURCE_COMMIT is None:
        _SOURCE_COMMIT = (os.environ.get('BMDRT_FIT_COMMIT') or '').strip() \
            or 'unknown'
        if _SOURCE_COMMIT == 'unknown':
            try:
                # 向上逐级找 .git，只在确实是源码仓库时才起 git 子进程。
                # 安装版 app 目录（以及拷贝出的绿色版）没有 .git；原先无条件
                # 执行 git.exe 会在 pythonw 下弹出控制台窗口——首次拟合时闪一下。
                root = None
                p = os.path.dirname(os.path.abspath(__file__))
                for _ in range(8):
                    if os.path.exists(os.path.join(p, '.git')):
                        root = p
                        break
                    q = os.path.dirname(p)
                    if q == p:
                        break
                    p = q
                if root is not None:
                    kw = dict(cwd=root, capture_output=True, text=True,
                              timeout=2, stdin=subprocess.DEVNULL)
                    if os.name == 'nt':
                        kw['creationflags'] = getattr(
                            subprocess, 'CREATE_NO_WINDOW', 0)
                    _SOURCE_COMMIT = subprocess.run(
                        ['git', 'rev-parse', 'HEAD'], **kw
                    ).stdout.strip() or 'unknown'
            except Exception:                      # pragma: no cover
                _SOURCE_COMMIT = 'unknown'
        if _SOURCE_COMMIT == 'unknown':
            # 无 .git（或 git 不可用）：退回构建号，保证溯源字段非空
            _SOURCE_COMMIT = build_id()
    return _SOURCE_COMMIT


def _parameter_mapping(m):
    """权威参数映射：参数名→索引、普通/特殊弧、扩散参数。"""
    pn = [str(x) for x in (m.get('param_names') or [])]
    index = {nm: i for i, nm in enumerate(pn)}
    if len(index) != len(pn):
        raise ValueError(f'参数名重复：{pn}')
    arcs = sorted({int(k[1:]) for k in pn
                   if re.fullmatch(r'R\d+', k)
                   and f'Q{k[1:]}' in index and f'n{k[1:]}' in index})
    is_x = m.get('family') == 'X'
    special = int(m['special_arc']) if is_x and m.get('special_arc') else None
    normal = ([int(i) for i in (m.get('normal_arcs') or [])] if is_x
              else [i for i in arcs if i != special])
    diff = [nm for nm in pn
            if re.fullmatch(r'(?:sigma|Rws|Rwo|taus|taud|Rw|Aw)\d*', nm)]
    return dict(param_names=pn, index=index, normal_arcs=normal,
                special_arc=special, diffusion_params=diff)


_RULE_META = None


def _rule_meta():
    """决策/路由规则版本 + 阈值指纹（task 2a）：惰性从 fit_decide 取并缓存。

    放进 result_meta / 结果 provenance 后，一条结果 = 数据哈希 + 算法开关 +
    代码版本 + 规则版本 + 阈值指纹，能回答「同一份谱为什么这次判型变了」。
    fit_decide 依赖 fit_core，故此处函数内延迟导入，避免模块级循环。
    """
    global _RULE_META
    if _RULE_META is None:
        try:
            from fit_decide import rule_fingerprint
            _RULE_META = dict(rule_fingerprint())
        except Exception:
            _RULE_META = {'decide_version': 'unknown',
                          'thresholds_sha1': None, 'route_policy': None}
    return dict(_RULE_META)


def _result_meta(model_name, m, n_starts=None, decision=None):
    """所有拟合结果共用的权威元数据；旧字段保留，增量添加本字段。"""
    mapping = _parameter_mapping(m)
    cfg = dict(engine='ls', n_starts=int(n_starts or 0),
               logspace=bool(LOGSPACE_FIT),
               explicit_jac=bool(EXPLICIT_JAC),
               de_check=bool(DE_GLOBAL_CHECK),
               weight_floor_rel=float(WEIGHT_FLOOR_REL),
               jac_rel_step=float(JAC_REL_STEP),
               early_stop_tol=float(EARLY_STOP_TOL),
               early_min_starts=int(EARLY_MIN_STARTS),
               k_scan_max=int(K_SCAN_MAX))
    try:
        from model_registry import universe_id as _universe_id
        _univ = _universe_id()
    except Exception:                      # pragma: no cover
        _univ = None
    return dict(canonical_model=str(model_name or m.get('name') or ''),
                circuit_spec=str(m.get('circuit') or m.get('spec') or ''),
                topology=m.get('topology'),
                diffusion_type=m.get('diffusion'),
                K=int(m['K']) if m.get('K') is not None else None,
                parameter_mapping=mapping,
                convergence=None, decision=decision,
                source_commit=source_commit(),
                build_id=build_id(),
                rule=_rule_meta(),
                universe_id=_univ,
                fitting_config=cfg)


def legacy_result_meta(model, params):
    """旧 X 结果兼容：按显式 legacy 映射转成规范参数名与元数据。

    绝不按新编号直接解释旧结果；扩散参数不参与弧号重映射。
    非 X 或没有 legacy 元数据时返回 (原样 params, None)。
    """
    md = MODELS.get(model) or {}
    leg = md.get('legacy') or {}
    if md.get('family') != 'X' or not leg:
        return params, None
    mapping = dict(leg.get('param_map') or {})
    # 'spec' 是电路串元数据，不属于元件参数，不参与参数名映射；
    # 'source_commit' 是历史来源证据（上面已单独读取），同样不进参数表。
    mapped = {}
    for k, v in (params or {}).items():
        if k in ('spec', 'source_commit'):
            continue
        mapped[mapping.get(k, k)] = v
    meta = _result_meta(model, md, decision=None)
    meta['circuit_spec'] = str(leg.get('circuit') or '')
    meta['legacy'] = True
    meta['legacy_param_map'] = mapping
    # 来源语义（2026-12-14 审查）：旧结果不是当前代码拟合出来的，
    # 不得把当前运行代码的 source_commit 冒充成旧拟合的代码版本。
    # 原始记录里带历史 commit 证据时原样保留；没有证据就写 unknown。
    # 当前转换程序版本另记在 meta_generated_by 字段，不与拟合来源混淆。
    _hist = (params or {}).get('source_commit') if isinstance(params, dict) else None
    meta['source_commit'] = str(_hist) if _hist else 'unknown'
    # 同理：旧结果的判决出自历史规则，不能把当前运行的规则版本写给它。
    meta['build_id'] = None
    meta['rule'] = None
    meta['meta_generated_by'] = source_commit()
    return mapped, meta


def _weights_for_z(z):
    """按 |Z| 归一化的权重，下限是 max|Z| 的相对量，不含绝对单位。"""
    zmax = float(np.max(np.abs(z))) if np.size(z) else 0.0
    floor = max(zmax * WEIGHT_FLOOR_REL, np.finfo(float).tiny)
    return 1.0/np.maximum(np.abs(z), floor)


def _cpe_index_name(name):
    """CPE 指数保持线性：n / n1 / n2 / n_b …，不取 log10。

    2026-12-12：原正则 `n\d*` 漏掉 N-nested2-Qb 的 `n_b`（下标带下划线），
    于是那条支路的 CPE 指数既不进 log 参数化、也不进 decide 的贴界门
    （`Q_b` 却因为 startswith("Q") 被 q_bound 覆盖，Q 有门 n 没有）。
    """
    return bool(re.fullmatch(r'n_?[A-Za-z0-9]*', str(name)))


def _param_transform(m, lo, hi, enabled=True):
    """构造 (mask, encode, decode, lo_e, hi_e)。

    只有下界 >0 且不是 CPE 指数的参数取 log10；Rs（lo=0）、σ（lo=0）与
    n 都在原空间，避免 log(0) 与指数语义被改写。
    """
    lo = np.asarray(lo, float); hi = np.asarray(hi, float)
    pn = list(m.get('param_names') or [])
    mask = np.array([
        bool(enabled and lo[i] > 0 and hi[i] > lo[i]
             and (i >= len(pn) or not _cpe_index_name(pn[i])))
        for i in range(len(lo))
    ], bool)

    def encode(x):
        y = np.asarray(x, float).copy()
        if mask.any():
            y[mask] = np.log10(np.maximum(y[mask], 1e-300))
        return y

    def decode(y):
        x = np.asarray(y, float).copy()
        if mask.any():
            x[mask] = 10.0 ** x[mask]
        return x

    return dict(mask=mask, encode=encode, decode=decode,
                lo_e=encode(lo), hi_e=encode(hi))


# ---------------------------------------------------------------------------
# 多起点提前停止（LS 提速的主要来源）
#
# 为什么：cProfile 一条 K4 候选（13 参）21.9s 里 16.9s（77%）在 scipy 的
# 数值 Jacobian（每次约 nparam+1 次正演，共 122k 次 resid）；单次正演只要
# 0.125 ms。也就是说「优化本身不贵，估 Jacobian 贵」，减起点是最直接的杠杆。
#
# 判据：跑够 EARLY_MIN_STARTS 个起点之后，若
#       best_cost ≤ (1+EARLY_STOP_TOL) × 次优起点 cost
# 就停——剩下的起点只是在重复同一个盆地。
# 实测（42 条合成谱 × K2/K3/K4 共 126 个候选）：**全部**在 4–6 个起点内满足，
# 起点使用率中位 50%，估算总耗时 336s→167s（省 50%）。
# 注意 `frac_best` 的口径随之变化：它变成「已跑起点里落在最优 1% 内的比例」，
# 分母不再是全部起点数，注释见 out.update 处。
EARLY_STOP_TOL = 0.02     # best 领先次优 2% 即视为已找到
EARLY_MIN_STARTS = 4      # 至少跑这么多个起点才允许停
# 早停的第二个前提：best 的残差本身得够好。只看「几个起点收敛到同一个解」
# 会把「一起掉进同一个坏盆地」误判成「已找到最优」——P/N 族多支路，坏盆地的
# 吸引域比好盆地大得多。实测 P-3branch 拟合 L4 三支路：8 个起点里 6 个落到
# 11.0%，只有 2 个到 0.315%，早停在第 4 个就锁死了坏解，结果完全取决于种子
# （seed 102/103/104 全错，其余全对）。加这条后残差 >3% 的候选必须跑满起点。
EARLY_STOP_RWP = 0.03


def _rwp_of_cost(cost, wsum2):
    """least_squares 的 cost（0.5·Σ|r|²）→ 加权相对残差，与 rwp_w 同源。

    resid 就是 (Zm−Z)·wt，所以 Σ|e·wt|² = 2·cost。而
        rwp_w = sqrt(mean|e·wt|²) / sqrt(mean|Z·wt|²)
              = sqrt(Σ|e·wt|² / Σ|Z·wt|²)        （同乘 N，分子分母抵消）
    故 rwp_w = sqrt(2·cost / wsum2)，wsum2 = Σ|Z·wt|² = Σ max(1, |Z|/floor)²。

    ---- 为什么不再用 Σ|Z|² 当分母（2026-12-12 修）----
    旧式 `sqrt(2·cost / Σ|Z|²)` 的分母与优化目标不同源：cost 里除了 wt²
    （=1/max(|Z|,floor)²，量级 1e-2~1e-6），分母又是 Σ|Z|²（1e2~1e6），
    双重压低。实测 5 类真实 EIS 形状里 4 类恒 < 0.03：
        普通单弧 0.0245%（真值 7.06%）、高阻 0.0002%（真值 588%）、
        多弧三支路 0.0063%（真值 11.29%）、扩散 W 0.0245%（真值 7.06%）
    ⇒ EARLY_STOP_RWP=0.03 这道门从未生效，早停实际只看「best 领先次优 2%」。

    新式与 rwp_w 只差分母：wsum2 ≥ Σ wt²（因 wt ≤ 1/floor），所以本函数
    ≥ rwp_w，是**保守**方向——宁可多跑起点，不会在残差还大时误停。
    """
    return float(np.sqrt(max(2.0 * float(cost), 0.0) / max(float(wsum2), 1e-30)))


# ---------------------------------------------------------------------------
# BIC 前瞻剪枝（lookahead）：在拟合之前就砍掉「数学上追不上」的更高 K
#
# 为什么：42 条合成谱上 K4 档 0/24 条能打平 BIC，却吃掉 56% 的耗时
# （181s / 322s，K4-ZARC-Wo 单条就要 50s）。换句话说是「花一半时间证明它没用」。
#
# 判据是纯数学的，不是经验阈值：n 个残差点、多 dk 个参数时，
#     BIC_new <= BIC_old  ⟺  rms_new/rms_old <= exp(-dk·ln(n)/n)
# n=122（61 点 ×2）、一档 ZARC 多 3 参 → 0.8886，即 rms 至少要降 11.1%。
# 若某档实测改善已经低于这条线，那么参数更多的下一档不可能靠 rms 赢回惩罚
# （实测：K2→K3 中位改善仅 1.5%、K3→K4 仅 0.2%），直接跳过。
#
# 两条安全边界（缺一条就会有误伤）：
#   1. **K>=3 才判**。K1→K2 是「有没有第二个弧」的定性问题，改善常在 8–10%
#      这条线附近波动（case 19：9.8% 但 ΔBIC=+9.3 真的更优），不能剪。
#   2. **DRT 峰数 >= 3 不剪**。多峰是「存在多弧真结构」的独立证据；K_true=3
#      的 3 条误伤案例 n_pk 全是 3–4，其余被安全剪掉的 n_pk 多在 1–2。
# 满足这两条后：42 条谱剪 13 条、**误伤 0**，省约 17% 耗时。
#
# 为什么不做更激进的版本：把边界 2 去掉能省 56%，但会误伤 3 条真 K=3 的谱
# ——那正是「判断力」本身，不能拿它换速度。
LOOKAHEAD_MIN_K = 3        # 只对 K>=3 判（K1→K2 是定性问题，不剪）
LOOKAHEAD_MIN_PEAKS = 3    # DRT 峰数达到这个数就不剪（多弧真结构证据）


def _bic_plateau(dk, n):
    """多 dk 个参数时，rms 要降到原来的多少倍才能不输 BIC。

    推导：BIC = n·ln(RSS/n) + k·ln(n)，RSS ∝ rms²，故
          ΔBIC = 2n·ln(rms_new/rms_old) + dk·ln(n) <= 0
          ⟹ rms_new/rms_old <= exp(-dk·ln(n)/(2n))
    注意这里的 rms 是**相对残差**（已除以 |Z|），RSS 口径下要乘 2 回来，
    即分母是 2n —— 与 decide() 里 `bic = n*log(cost*2/n)+k*log(n)` 同一口径。
    """
    return float(np.exp(-dk*np.log(max(n, 2))/(2.0*max(n, 2))))


def _lookahead_stop(fits, n_pts, peaks):
    """返回（要跳过的最大 K, 说明）——没有该剪的档时返回 (None, '')。

    只在某个 K 档**全部变体都跑完**之后调用一次：拿该档最好 rms 与上一档
    最好 rms 比。低于 plateau 说明这一档已经在白捡参数，更大的 K 更追不上。
    """
    if not fits:
        return None, ''
    best = {}                                   # K → 该档最好 rms
    for nm, ft in fits.items():
        k = _k_of(nm)
        if k is None or ft.get('p') is None or ft.get('skipped'):
            continue
        # 用不加权 rmse：plateau 阈值 0.7 是按这个尺度标定的。2026-12-12 试过换成
        # rmse_w（理由是「BIC 用加权」，但 plateau 是**相对改善**、与绝对权重无关），
        # 结果剪枝明显变钝——case27 从跑 12 个模型涨到 16 个、单谱 7.0s→20.3s，
        # 42 谱总耗时 330s→579s，而命中率一点没变。改回 rmse。
        r = ft.get('rmse')
        if not (r is not None and np.isfinite(r) and r > 0):
            continue
        if k not in best or r < best[k]:
            best[k] = r
    if len(best) < 2:
        return None, ''
    n_pk = len(peaks) if peaks else 0
    if n_pk >= LOOKAHEAD_MIN_PEAKS:
        return None, ''
    ks = sorted(best)
    # 从最高档往回找第一个「改善已低于 plateau」的档
    for k in ks:
        if k < LOOKAHEAD_MIN_K:
            continue
        prev = [q for q in ks if q < k]
        if not prev:
            continue
        kp = max(prev)
        dk = 3*(k - kp)                          # 每档 ZARC = R/Q/n 三参
        plateau = _bic_plateau(dk, n_pts)
        if best[k]/best[kp] > plateau:
            return k, ('BIC 前瞻：K%d 档最好 rms 只比 K%d 好 %.1f%%'
                       '（打平线需 %.1f%%），更高的 K 不可能追回 BIC 惩罚'
                       % (k, kp, 100*(1 - best[k]/best[kp]),
                          100*(1 - plateau)))
    return None, ''


def _diag_from_p(md, p, w, z, lo, hi, cost, n, k):
    """给定一个解 p，算全部「参数可信度」诊断（Jacobian / 协方差 / 贴界）。

    2026-12-12 从 fit_one 里抽出来，供 `_de_check_top` 复用：DE 复核替换解后
    原先只重算 BIC/Rwp/band，`rel_se / max_corr / q_bound / arc_at_lo / ci95`
    还是**旧解**的——硬门（R 标准误 ±50%、CPE 贴界、弧贴界）于是拿错标尺判
    新解，可能出现「更优解被旧诊断判死」或「病态新解被旧诊断放行」。
    这里只依赖 (模型定义, p, 数据, 上下界)，与优化过程无关，两条路径共用。
    """
    p = np.asarray(p, float)
    lo = np.asarray(lo, float); hi = np.asarray(hi, float)
    pn = list(md.get('param_names') or [])
    wt = _weights_for_z(z)
    d = dict(rel_se={}, corr_top=None, corr_pairs=[], max_corr=np.nan,
             cond_number=np.inf, q_bound=False, rs_at_lo=False, arc_at_lo=[],
             identifiable=[True]*len(p), ci95=[None]*len(p),
             ci_outside=[False]*len(p))
    if len(p) == 0:
        return d

    def resid(vec):
        with np.errstate(all='ignore'):
            r = (md['z'](w, vec)-z)*wt
        r = np.concatenate([r.real, r.imag])
        return r if np.all(np.isfinite(r)) else None

    # 诊断用的 Jacobian 直接在**物理参数**上做中心差分（不从 best.jac 换算：
    # log 参数化的链式因子容易把量级弄反）。步长相对 + **绝对下限**：参数恰好
    # 落在 0（Rs 贴 0、L=0）时 max(|p|, 1e-30) 会把 h 压到 1e-35，差分恒为 0，
    # 该方向梯度与标准误全变 0——2026-12-12 实测 Rs=0 时 Δ|Z| 精确为 0。
    jac = np.empty((2*len(z), len(p)), float)
    for j in range(len(p)):
        # 步长必须跟着参数自己的量级走：物理空间里 Q~1e-5 F、L~1e-4 H，用
        # max(|p|, 1.0) 会给出 h=1e-5 —— 对 Q 就是 100% 的步长，中心差分直接
        # 跨出线性区，rel_se/max_corr 全失真（2026-12-12 实测它把 42 谱基准里
        # 3 条本该 K2 的判成 K1-Ws）。只有参数恰为 0（Rs=0/L=0/σ=0）时给一个
        # 绝对小步长，那才是老代码真正会塌成 1e-35 的情形。
        h = JAC_REL_STEP*abs(p[j]) if abs(p[j]) > 0 else 1e-6
        pp = p.copy(); pm = p.copy()
        pp[j] = min(max(p[j]+h, lo[j]), hi[j])
        pm[j] = min(max(p[j]-h, lo[j]), hi[j])
        den = float(pp[j]-pm[j])
        if den == 0.0:
            jac[:, j] = 0.0
            continue
        rp, rm = resid(pp), resid(pm)
        if rp is None or rm is None:
            jac[:, j] = 0.0
            continue
        jac[:, j] = (rp-rm)/den

    # Q 贴界：按该参数**实际** lo/hi（V-K* 的 Q 边界是数据相关的），对数空间
    # 离两端 <2% 即判贴界
    def log_bound(i, v):
        l, h = lo[i], hi[i]
        if not (l > 0 and h > l):
            return False
        lq, hq = np.log10(l), np.log10(h)
        lv = np.log10(max(v, 1e-300))
        return (lv-lq)/(hq-lq) < 0.02 or (hq-lv)/(hq-lq) < 0.02

    d['q_bound'] = any(log_bound(i, p[i]) for i, nm_ in enumerate(pn)
                       if nm_.startswith('Q') or nm_.startswith('Qw'))
    d['rs_at_lo'] = (bool(p[0] <= lo[0]*1.02)
                     if (pn and pn[0] in ('R1', 'Rs')) else False)
    arc_lo = []
    for i, nm_ in enumerate(pn):
        if not re.fullmatch(r'R[0-9]+', str(nm_)):
            continue
        if not (lo[i] > 0 and hi[i] > lo[i]):
            continue
        if float(p[i]) <= lo[i]*1.02:
            arc_lo.append(nm_)
    d['arc_at_lo'] = arc_lo

    if len(pn) != len(p):
        return d                     # 参数名对不上时只给贴界结论，不算协方差
    try:
        # 协方差前先按参数幅值缩放（等价于在相对误差尺度上做 SVD），否则
        # Q~1e-12 的列会让 pinv 把整个 Q 方向当数值噪声截掉。
        pscale = np.maximum(np.abs(p), 1e-30)
        Js = jac*pscale[None, :]
        _, sv, _ = np.linalg.svd(Js, full_matrices=False)
        d['cond_number'] = (float(sv[0]/max(sv[-1], 1e-300))
                            if len(sv) and sv[0] > 0 else np.inf)
        C_s = np.linalg.pinv(Js.T@Js, rcond=1e-12)
        C = C_s*np.outer(pscale, pscale)      # (Js^T Js)^-1 = D^-1 (J^T J)^-1 D^-1
        sd = np.sqrt(np.maximum(np.diag(C), 0.0))
        R = np.nan_to_num(C/np.maximum(np.outer(sd, sd), 1e-300), nan=0.0)
        d['max_corr'] = float(np.max(np.abs(R-np.eye(len(R)))))
        # 线性化协方差乘残差方差 sigma^2=2*cost/(n-k) 才是参数方差
        s2 = 2.0*float(cost)/max(n-k, 1)
        d['rel_se'] = {nm_: float(np.sqrt(max(C[ii, ii], 0.0)*s2)
                                  / max(abs(p[ii]), 1e-30))
                       for ii, nm_ in enumerate(pn)}
        dof = max(n-k, 1)
        tq = float(student_t.ppf(0.975, dof))
        for ii in range(len(p)):
            lo_b = float(lo[ii]) if ii < len(lo) else 0.0
            hi_b = float(hi[ii]) if ii < len(hi) else np.inf
            half = tq*float(np.sqrt(max(C[ii, ii], 0.0)*s2))
            d['ci95'][ii] = (p[ii]-half, p[ii]+half)
            if lo_b > 0 and (d['ci95'][ii][0] < lo_b or d['ci95'][ii][1] > hi_b):
                d['ci_outside'][ii] = True
        d['identifiable'] = [
            not (d['rel_se'].get(nm_, np.nan) > 0.5
                 or any(abs(R[ii, jj]) > 0.995
                        for jj in range(len(pn)) if jj != ii))
            for ii, nm_ in enumerate(pn)]
        Rz = np.abs(R - np.eye(len(R)))
        ia, ib = np.unravel_index(int(np.argmax(Rz)), Rz.shape)
        d['corr_top'] = (pn[ia], pn[ib], float(Rz[ia, ib]))
        # Top-3 相关对（task 1）：落盘后「哪两个参数高度相关」不再只剩
        # 一个最大值，Q1↔n1 之外的 τ2↔τ3 类共线也能在结果里直接看到。
        # 只存上三角（不重复），按 |ρ| 降序；不足 2 个参数时为空。
        if len(pn) >= 2:
            iu = np.triu_indices(len(pn), k=1)
            vals = Rz[iu]
            ordk = np.argsort(vals)[::-1][:3]
            d['corr_pairs'] = [[pn[int(iu[0][k])], pn[int(iu[1][k])],
                                float(vals[k])]
                               for k in ordk
                               if np.isfinite(vals[k]) and vals[k] > 0]
    except Exception:
        d['max_corr'] = np.nan
    return d


def fit_one(w, z, model, n_starts=None, seed=0, diag=True, p0_extra=None,
            progress=None, tol=None, max_nfev=None):
    """单模型多起点拟合。

    `progress(k, kt)`：每跑完一个起点调一次（k 已完成数，kt 计划起点数）。
    面板用它把「这条谱跑到哪了」实时报给前端——此前前端只能拿到"完成几条"，
    单条谱要跑十几秒，进度条只能靠固定节拍的假爬升顶着，看着像卡死。

    `tol` / `max_nfev`：仅 L0 低成本初筛（fit_sched）使用；缺省 None = 原口径
    （1e-9 / 自适应 nfev_cap），默认调用逐位不变。
    """
    m = MODELS[model]
    # bounds 可以是静态列表，也可以是 callable(w, z)——V-K* 用它把每个弧的
    # 时间常数窗口收窄到频率窗口附近（bmdrt 的 tau 先验范围），否则 ZARC 会在
    # n→1、τ→0 处退化成纯电阻，把 Rs 抢到 0，参数不可解读。
    b = m['bounds'](w, z) if callable(m['bounds']) else m['bounds']
    lo = np.array(b[0]); hi = np.array(b[1])
    wt = _weights_for_z(z)
    # wsum2=Σ|Z·wt|²，供 _rwp_of_cost 用，保证早停门槛与 rwp_w / BIC 同源。
    _wsum2 = float(np.sum(np.abs(z * wt) ** 2))
    # 2026-12-11：正参数默认进 log10 空间优化（见 _param_transform 注释）。
    # 对外口径不变：p、all_starts_p、warm 解都存解码后的物理参数，
    # 只有优化器内部看到编码向量。
    tf = _param_transform(m, lo, hi, enabled=LOGSPACE_FIT)
    mask = tf['mask']
    lo_e, hi_e = tf['lo_e'], tf['hi_e']
    def resid_phys(p):
        with np.errstate(all='ignore'):
            r = (m['z'](w, p)-z)*wt
        r = np.concatenate([r.real, r.imag])
        if not np.all(np.isfinite(r)):
            raise FloatingPointError('电路预测包含非有限值')
        return r
    cache = {}
    def _cache_get(y):
        y = np.asarray(y, float)
        if cache.get('y') is not None and y.shape == cache['y'].shape \
                and np.array_equal(y, cache['y']):
            return cache['r'], cache['J']
        r = resid_phys(tf['decode'](y))
        cache.update(y=y.copy(), r=r)
        if EXPLICIT_JAC:
            J = np.empty((r.size, len(y)), float)
            for i in range(len(y)):
                # 相对步长 + 小下限：编码空间 y 恰为 0（log 参数取值恰为 1）时
                # max(|y|,1e-30) 会把 h 压到 1e-35，差分两侧回落成同一浮点数，
                # 该列恒 0 → 梯度消失。下限取 0.1 而不是 1.0：|y|>0.1 的参数步长
                # 与改动前逐位相同，只有贴近 0 的才抬到 1e-6（log10 空间），
                # 不至于把 |y|=0.01 的步长放大 100 倍（2026-12-12 实测那会改动
                # 42 谱基准里的 3 条 K 判定）。
                # 下限 1e-6：|y|>1e-6 时与改动前逐位相同（HEAD 是 1e-30，等价），
                # 只有 y 恰为 0（log 参数取值恰好为 1）时才起作用——那里老代码的
                # 1e-30 会把 h 压到 1e-35，差分两侧回落成同一浮点数、该列恒 0。
                h = JAC_REL_STEP*max(abs(y[i]), 1e-6)
                yp = y.copy(); yp[i] += h
                ym = y.copy(); ym[i] -= h
                # 贴界时改单侧差分，分母用实际步长；否则会在边界外
                # 评估出非物理参数（例如 n<0 或 R<0）导致整条候选失败。
                yp[i] = min(max(yp[i], lo_e[i]), hi_e[i])
                ym[i] = min(max(ym[i], lo_e[i]), hi_e[i])
                den = float(yp[i]-ym[i])
                if den == 0.0:
                    J[:, i] = 0.0
                    continue
                rp = resid_phys(tf['decode'](yp))
                rm = resid_phys(tf['decode'](ym))
                J[:, i] = (rp-rm)/den
            cache['J'] = J
        else:
            cache['J'] = None
        return r, cache['J']
    def resid(y):
        return _cache_get(y)[0]
    def jac(y):
        return _cache_get(y)[1]
    rng = np.random.default_rng(seed)
    base = np.array(m['init'](w, z), float)
    # 起点池：warm start（上游 K 的解）优先，再是初值 + 对数正态扰动
    starts = [np.asarray(q, float) for q in (p0_extra or [])
              if np.size(q) == len(base)]
    starts.append(base.copy())
    n_tot = n_starts if n_starts is not None else _auto_starts(m['nparam'])
    # 随机扰动的尺度。V 族的 base 有 DRT / warm start 加持，已经落在数据附近，
    # ±60%（σ=0.6）就是局部精修的量级；N/P 族拿不到这两种初值，而且多支路的
    # 坏盆地吸引域大得多——实测 P-3branch 拟合 L4 三支路：σ=0.6 时 8 个起点
    # 里 6 个落在同一个 11% 的盆地（真解 0.315%），σ 一律给 1.4 又会跑到无意义
    # 区域（失败 4/8）。所以要**多尺度混着来**：局部精修 + 跨数量级探索。
    # 只给 P 族：N 族的 base 初值本来就够（实测 L7 的 N-nested2-Qb 在 σ=0.6
    # 下 8 个起点全部收敛到 0.29%，加了 1.1/1.8 的扰动反而跑出盆地，4 个起点
    # 只剩 1 个到最优）。
    _scales = ((0.6, 0.6, 1.1, 1.1, 1.8, 1.8, 2.6)
               if name_family(model) == 'P' else (0.6,))
    # 收敛判据：1e-9 与 1e-11 的 Rwp 差 <1e-5 个百分点（实测），
    # 但 nfev 少一半以上。1e-11 已在双精度极限附近空转。
    nfev_cap = int(min(3000, max(800, 160*m['nparam'])))
    if max_nfev is not None:
        nfev_cap = int(max(10, int(max_nfev)))
    _tol = 1e-9 if tol is None else float(tol)
    # 每个起点用的扰动尺度（0 = 结构化初值，算作精修）。frac_best 只用「精修」
    # 那批统计：P 族混了 1.8/2.6 的大尺度探索起点，它们到不了最优是正常的。
    sig_used = []
    best = None; best_conv = None; costs = []; conv_flags = []; start_sols = []
    for k in range(n_tot):
        # 子进度：报「已完成 k 个起点 / 共 n_tot」。放在循环头而不是循环尾，
        # 是因为循环里有 4 处 continue（异常/非法起点），尾部上报会漏。
        if progress is not None:
            try:
                progress(k, n_tot)
            except Exception:
                pass
        if k < len(starts):
            p0 = starts[k]
            _s = 0.0
        else:
            _s = _scales[k % len(_scales)]
            p0 = base*np.exp(rng.normal(0, _s, len(base)))
        y0 = np.clip(tf['encode'](p0), lo_e, hi_e)
        if np.any(~np.isfinite(y0)) or np.any(hi_e <= lo_e):
            continue
        cache.clear()
        try:
            sol = least_squares(resid, y0, bounds=(lo_e, hi_e),
                                max_nfev=nfev_cap,
                                xtol=_tol, ftol=_tol, gtol=_tol,
                                x_scale='jac',
                                jac=(jac if EXPLICIT_JAC else '2-point'))
        except Exception:
            continue
        costs.append(sol.cost)
        sig_used.append(_s)
        start_sols.append(tf['decode'](sol.x).copy())
        # T02：逐起点记录收敛状态（scipy 语义：status=0 为 max_nfev 用尽
        # 且无改进，success=False）。此前只按 sol.cost 选 best，未收敛解
        # 与收敛解无区别地参与排名和采纳。
        conv_flags.append(bool(getattr(sol, 'success', True))
                          and int(getattr(sol, 'status', 1)) != 0)
        # best 选择：收敛解优先（阶段 3 修复）。
        # 旧代码只看 sol.cost，未收敛解（max_nfev 用尽、参数贴界）可能以
        # 假性小残差抢占 best，导致下游 adopt_gate / BIC 全被污染。
        # 新逻辑：有收敛解时只在收敛解里选最低 cost；全未收敛时才退回未收敛。
        _is_conv = bool(getattr(sol, 'success', True)) \
                   and int(getattr(sol, 'status', 1)) != 0
        if _is_conv and (best_conv is None or sol.cost < best_conv.cost):
            best_conv = sol
        if best is None or sol.cost < best.cost:
            best = sol
        # --- 提前停止：见 EARLY_STOP_TOL 注释 ---
        # 只在前 MIN_STARTS 个之后判；次优解取「除 best 外最小的 cost」，
        # 因为成本数组随迭代增长，直接排序的 n 很小（≤12），开销可忽略。
        if len(costs) >= max(EARLY_MIN_STARTS, 2):
            others = min(c for c in costs if c > best.cost) \
                if any(c > best.cost for c in costs) else None
            if (others is not None
                    and best.cost <= (1.0 + EARLY_STOP_TOL)*others
                    # 残差还大就别停：这只说明起点们一起掉进了坏盆地
                    and _rwp_of_cost(best.cost, _wsum2) < EARLY_STOP_RWP):
                break
    if best is None:                    # 全部起点异常：退回初值
        raise RuntimeError(f'{model} 所有起点优化失败')
    # 阶段 3：有收敛解时，用收敛解替换 best（即使未收敛解 cost 更低）。
    # 未收敛解的 cost 是 max_nfev 用尽时的"途中值"，不反映真实最优；
    # 收敛解的 cost 才是优化器真正找到的极小值。
    if best_conv is not None and best is not best_conv:
        best = best_conv
    costs = np.array(costs)
    # 多解诊断（2026-12-09）：记录每个收敛起点的参数，供 decide 判断
    # 「近优但参数不同」的解簇。纯记账——不改变 best 的选择与任何判据。
    # canonical 化（按 tau 排序）由诊断侧做，这里只存原始向量。
    all_starts_p = np.array(start_sols) if start_sols else None
    opt = dict(converged=bool(getattr(best, 'success', True))
               and int(getattr(best, 'status', 1)) != 0,
               success=bool(getattr(best, 'success', True)),
               status=int(getattr(best, 'status', 1)),
               nfev=int(getattr(best, 'nfev', len(costs))),
               message=str(getattr(best, 'message', '') or '')[:160],
               n_starts=len(conv_flags),
               n_starts_planned=int(n_tot),
               # 结构化初值（DRT 峰 / 热启动拆解）给了几个。decide 用它判断
               # 「多起点不稳」这道门该不该生效——见该处的注释。
               n_struct=len(p0_extra or []),
               n_unconv=sum(1 for c in conv_flags if not c))
    p = tf['decode'](best.x).copy()
    zm = m['z'](w, p)
    r = zm-z
    rmse = float(np.sqrt(np.mean(np.abs(r)**2)/np.mean(np.abs(z)**2)))
    n = 2*len(z); k = m['nparam']
    # ---- BIC 必须与**拟合目标**同源 ----
    # 残差定义是 (Zm−Z)·wt，wt=1/max(|Z|, max|Z|·1e-12)（2026-12-11 改相对地板），故
    #     cost = ½Σ|r|²  ⇒  RSS_w = 2·cost = Σ|Zm−Z|²/|Z|²
    # 旧式 `bic = n·ln(2·cost/n) + k·ln n` 只有在 |Z|≡1 时才等于上式的 RSS_w；
    # 真实谱 |Z| 跨 10¹–10³ Ω，两者差 n·ln(mean|Z|²)，**对所有候选是同一个
    # 平移**，因此不影响谁赢，却让「BIC 列」与「Rwp_w 列」（权重项 Σ|e/|Z||/
    # Σ|1|=N 恰好就是这个 RSS_w）不同源，逼得用户自己去对账。
    # 实测 MoO3-OER-0.9V：加权重排后 K1-W 的 Rwp_w=3.415% 仍不如 K1-Ws 的
    # 2.224%，两者 ΔBIC=99.8 → 结论不变，但数字现在能一眼对上。
    # RSS_w 由 2·cost 反推（不是重算残差），保证与优化器实际最小化的量一致。
    rss_w = 2.0*float(best.cost)
    bic = float(n*np.log(max(rss_w/n, 1e-30))+k*np.log(n))
    # rmse 不加权（全谱一个分母，展示用）；rmse_w 是加权 RMS，
    # 与 BIC（n·ln(RSS_w/n)）和 rwp_w 同源，判据一律用它。
    # BIC 的 RSS_w 是 2N 个分量（实/虚各一）的和，而 Rwp 定义在**每个复点**上，
    # 两者差一个 √2：rwp_w*100 == sqrt(2*rss_w/n)。这里按复点口径给 rmse_w，
    # 好让「加权 rms」和 rwp_w 能直接对帐（比值型判据不受这个系数影响）。
    rmse_w = float(np.sqrt(max(2.0*rss_w, 0.0)/n))
    out = dict(model=model, params=m['unpack'](p), p=p, rmse=rmse,
               rmse_w=rmse_w, bic=bic,
               rss_w=rss_w,
               zmodel=zm, opt=opt, all_starts_p=all_starts_p,
               all_starts_cost=costs)
    meta = _result_meta(model, m, n_starts=n_tot, decision=None)
    meta['convergence'] = dict(converged=bool(opt.get('converged')),
                               n_starts=int(len(costs)),
                               n_starts_planned=int(n_tot),
                               n_unconv=int(opt.get('n_unconv', 0)))
    out['result_meta'] = meta
    if m.get('family') == 'X':
        # 电路图按 spec 走通用画法：X 的串并联形状无法从模型名推断，
        # 不写 spec 会被 circuit_draw 当成普通串联弧画错。
        out['params']['spec'] = str(m.get('circuit') or m.get('spec') or '')
    if not opt['converged']:
        # 与 bmdrt 链同一键名（2103 行同款）：decide 的采纳池据此把未收敛
        # 候选排除在「全池最优」基准外，候选页 verdict 也据此写明剔除原因。
        out['params']['unconverged'] = True
    if diag:
        # 诊断统一走 _diag_from_p（与 DE 复核同一条路径）：
        #  - 贴界 / 标准误 / 条件数 / CI 都由 p 直接算，DE 替换解后不会再
        #    出现「新解配旧诊断」；
        #  - 雅可比步长带绝对下限（参数=0 时不再塌成 1e-35）。
        out.update(_diag_from_p(m, p, w, z, lo, hi, float(best.cost), n, k))
        # frac_best 分母是**实际跑过**的起点数（不是计划数）。提前停止时后者
        # 更大，用计划数会把「跑 4 个就停、其中 3 个落在最优盆地」算成
        # 3/12=0.25，于是多起点稳定性门（frac_best<0.5）会因为省时间而误杀。
        # 分子语义不变：有效起点中落在最优 1% 内的比例；只算「精修尺度」
        # （σ≤1.1 或结构化初值）那批，大尺度探索起点到不了最优是正常的。
        _cv = np.array(costs, float)
        _mk = np.array([s0 <= 1.1 for s0 in sig_used[:len(_cv)]], bool)
        _frac = (float(np.mean(_cv[_mk] <= best.cost*1.01)) if _mk.any()
                 else float(np.mean(_cv <= best.cost*1.01)))
        out['frac_best'] = _frac

    return out

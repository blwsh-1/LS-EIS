# -*- coding: utf-8 -*-
"""候选调度器：L0 全覆盖初筛 → 宽松晋级 → L1 生产拟合。

规格：docs/候选覆盖与调度规格_2026-12-30.md §6–§9。

原则（不变量）：
  * 指纹只做排序，永不否决（I1）；排除只能来自等价折叠 / 拟合后判据 / 预算。
  * L0 结果不进 fits、不进 ranking、不做 chosen（I6）；只有 L1 的完整拟合参与判决。
  * L0 seed 按模型名定址（独立命名空间 70000+）；L1 走 fit_pipeline 的
    seed 口径（Q5 起默认 BMDRT_SEED_MODE=model，同样按模型身份定址）。
  * L1 池默认 = 晋级池 ∪ 指纹首轮池 → 只增不减；Q4 `SCHED_FP_PRIOR=order_only`
    时指纹只决定 L0 顺序/预算先后，L1 池纯按 L0 拟合与结构保底晋级；
    L2（P44，默认开，`BMDRT_SCHED_L2=0` 回滚）对未晋级的 P 族候选做独立初值
    全质量单起点探针，只给晋级排序补证据，并按「只增不减」追加进 L1 池。
  * 单谱墙钟闸：超时截断显式记 truncated / timeout，绝不记为「没通过」（I5）。

本模块供 P2 影子评估直接调用；AUTO 默认路径不接线（BMDRT_SCHED 在 P3 再接）。
"""
from __future__ import annotations

import hashlib
import os
import time

import numpy as np

import model_registry as mr
from fit_models import MODELS, name_family

_FAMILIES = ('V', 'NA', 'P', 'X')

# ---- 默认参数（env 可覆盖）----
# Q7：3 起点（DRT/结构化 + init + perturb）；converged_bound 每族至多 +1 起点复核
SCHED_L0_STARTS = 3
# R1（2026-12-30）：NA/P 便宜（只占 L0 ~15–25%）且多盆地 → 按族超配起点；
# NA=4 修 state_VII 的 N-nested2-Qb，P=8 修 bio-ID0001 的 P-par2-W。
# env SCHED_L0_STARTS_FAM='' 可关闭（回到全 3 起点）。
SCHED_L0_STARTS_FAM_DEFAULT = {'NA': 4, 'P': 8}
SCHED_L0_TOL = 1e-3
SCHED_L0_MAX_NFEV = 80
SCHED_L0_SEED_BASE = 70000
SCHED_L0_RETRY_PER_FAM = 2
SCHED_L0_TIME_BUDGET_PER_PT = 0.50   # R1：按族起点后单核 ~11–20 s/谱（6 并发 ~20–24 s）
SCHED_L0_TIME_BUDGET_MIN = 25.0
SCHED_L0_TIME_BUDGET_MAX = 80.0
# P3 进度：L0 占整条谱进度的 0–SCHED_L0_PROGRESS_SPAN，L1 占其余（见 fit_spectrum_sched）
SCHED_L0_PROGRESS_SPAN = 0.45
SCHED_SLACK_BIC = 10.0
SCHED_TOP_N = 14                     # Q6：10 → 14（P2 3 条 silent 是 clean 排名 11–13 被截）
SCHED_FAMILY_MIN = 2
SCHED_PARENT_GUARD = True
SCHED_PROMOTE_CAP = 20               # Q6：16 → 20
SCHED_CELL_MIN = 1                   # Q8：每个 (族, K) 结构 cell 保底 1 个
SCHED_RESCUE_N = 6                   # P2.5：软门命中 ≤2 个的脏解救回名额
SCHED_RESCUE_MAX_FLAGS = 2
SCHED_FP_BONUS = 5.0
# 软门（依赖 L0 粗收敛解，误报率高）：R 标准误 / Rs 偏差 / 多起点不稳 / 弧尾外推 / τ 间距 / 未收敛
_SOFT_FLAGS = ('标准误', 'Rs 偏差', '多起点不稳', '弧尾外推', 'τ 间距', '未收敛')

# ---- L2 定向补算（2027-01-02，P44）----
# 规格 §8：先做「定向补起点/探测」，不先上完整 DE。
# Q15 实测靶标（ID0059/ID0350/ID0875/ID0991）：P 族 9 参多盆地模型在 L0
# （tol=1e-3 / nfev=80）第 4 个起点同盆地就早停，L0 BIC 被严重低估 →
# promote 漏掉，而它们在全质量 L1 拟合下几乎都能回到可采纳好盆地。
# P 族无 DRT 结构化初值、无注册表邻接边（规则 3 不适用），故 L2 用
# 「独立初值 + 全质量单起点」探针对未晋级 P 候选做一次定向复核；探针结果
# 只参与晋级排序（不直接进 fits/判决），仍由 L1 正式多起点拟合与硬门定夺。
SCHED_L2_ENABLED = True
SCHED_L2_EXTRA_STARTS_CAP = 16
SCHED_L2_TIME_S = 15.0
SCHED_L2_PROBE_MAX_NFEV = 300
SCHED_L2_PROBE_FAMILIES = ('P',)
SCHED_L2_SEED_OFFSET = 50037
SCHED_L2_POLICY = 'l2_probe_v1'


SCHED_TOKEN = 'AUTO_SCHED'
#: Q7 彻底模式令牌（2027-01-01）：L0 全覆盖（不设预算）→ L1 晋级池（不设 cap，
#: 关 C4 剪枝与 BIC 前瞻）；结果写 res['search_stages']（L0/L1 完成度与状态）。
FULL_SEARCH_TOKEN = 'AUTO_FULL_SEARCH'
FULL_SEARCH_POLICY = 'full_search_v1'


def sched_mode():
    """BMDRT_SCHED ∈ off（默认）/ shadow / on；非法值按 off。"""
    v = (os.environ.get('BMDRT_SCHED') or 'off').strip().lower() or 'off'
    return v if v in ('off', 'shadow', 'on') else 'off'


def _tokens_of(models):
    if models is None:
        return []
    if isinstance(models, str):
        return [models]
    try:
        return [str(x) for x in models]
    except TypeError:
        return [str(models)]


def has_auto_sched_token(models):
    """models 里带 'AUTO_SCHED' 令牌 → 研究入口直走调度（不看 BMDRT_SCHED）。"""
    return any(t.strip().upper() == SCHED_TOKEN for t in _tokens_of(models))


def has_auto_full_search_token(models):
    """models 里带 'AUTO_FULL_SEARCH' 令牌 → Q7 彻底模式（全池 L0 + 不设 cap L1）。"""
    return any(t.strip().upper() == FULL_SEARCH_TOKEN for t in _tokens_of(models))


def _env_num(name, default, cast=float):
    s = os.environ.get(name)
    if s is None or s == '':
        return default
    try:
        return cast(float(s))
    except (TypeError, ValueError):
        return default


def _env_fam(name):
    """按族的 L0 起点覆盖：'NA=4,P=8' → {'NA': 4, 'P': 8}（空/非法 → {}）。"""
    s = os.environ.get(name) or ''
    out = {}
    for part in s.replace(';', ',').replace(':', '=').split(','):
        if '=' not in part:
            continue
        k, v = part.split('=', 1)
        k = k.strip().upper()
        try:
            n = int(float(v.strip()))
        except ValueError:
            continue
        if k and n >= 1:
            out[k] = n
    return out


def _l0_starts_fam():
    """按族 L0 起点：env 未设 → 默认 {'NA':4,'P':8}；显式设空串 → {}（关闭）。"""
    if os.environ.get('SCHED_L0_STARTS_FAM') is None:
        return dict(SCHED_L0_STARTS_FAM_DEFAULT)
    return _env_fam('SCHED_L0_STARTS_FAM')


def fp_prior_mode():
    """指纹在调度器中的角色（Q4）：
      'bonus_union'（默认，旧行为）：晋级打分减 fp_bonus，落选首轮池也并入 L1；
      'order_only'：指纹只决定 L0 评估顺序/预算先后，晋级纯按 L0 拟合与结构保底。
    env `SCHED_FP_PRIOR=order_only` 开启纯排序先验。
    """
    v = (os.environ.get('SCHED_FP_PRIOR') or 'bonus_union').strip().lower()
    return v if v in ('bonus_union', 'order_only') else 'bonus_union'


def params():
    """当前调度参数（env 覆盖）。"""
    mode = fp_prior_mode()
    return dict(l0_starts=max(1, int(_env_num('SCHED_L0_STARTS', SCHED_L0_STARTS))),
                l0_starts_fam=_l0_starts_fam(),
                l0_tol=_env_num('SCHED_L0_TOL', SCHED_L0_TOL),
                l0_max_nfev=int(_env_num('SCHED_L0_MAX_NFEV', SCHED_L0_MAX_NFEV)),
                time_budget_s=_env_num('SCHED_L0_TIME_BUDGET_S', 0.0),
                slack_bic=_env_num('SCHED_SLACK_BIC', SCHED_SLACK_BIC),
                top_n=int(_env_num('SCHED_TOP_N', SCHED_TOP_N)),
                family_min=int(_env_num('SCHED_FAMILY_MIN', SCHED_FAMILY_MIN)),
                cap=int(_env_num('SCHED_PROMOTE_CAP', SCHED_PROMOTE_CAP)),
                cell_min=int(_env_num('SCHED_CELL_MIN', SCHED_CELL_MIN)),
                rescue_n=int(_env_num('SCHED_RESCUE_N', SCHED_RESCUE_N)),
                rescue_max_flags=int(_env_num('SCHED_RESCUE_MAX_FLAGS',
                                              SCHED_RESCUE_MAX_FLAGS)),
                retry_per_fam=int(_env_num('SCHED_L0_RETRY_PER_FAM',
                                           SCHED_L0_RETRY_PER_FAM)),
                fp_prior=mode,
                fp_bonus=(0.0 if mode == 'order_only'
                          else _env_num('SCHED_FP_BONUS', SCHED_FP_BONUS)),
                l2_policy=(SCHED_L2_POLICY if l2_enabled() else 'off'))


def l2_enabled():
    """L2 定向补算开关：默认开；`BMDRT_SCHED_L2=0`/`SCHED_L2=0` 或 policy=off 关闭。"""
    v = (os.environ.get('BMDRT_SCHED_L2')
         or os.environ.get('SCHED_L2') or '1').strip().lower()
    if v in ('0', 'off', 'false', 'no', 'none'):
        return False
    return True


def l2_cfg():
    """L2 配置（env 可调）：额外起点帽 / 时间帽 / 探针族。"""
    fams = os.environ.get('SCHED_L2_PROBE_FAMILIES')
    if fams is None:
        fam_list = tuple(SCHED_L2_PROBE_FAMILIES)
    else:
        fam_list = tuple(x.strip() for x in fams.split(',') if x.strip())
    return dict(extra_starts_cap=max(0, int(_env_num(
                    'SCHED_L2_EXTRA_STARTS_CAP',
                    SCHED_L2_EXTRA_STARTS_CAP))),
                time_s=max(0.0, float(_env_num('SCHED_L2_TIME_S',
                                               SCHED_L2_TIME_S))),
                probe_max_nfev=max(10, int(_env_num(
                    'SCHED_L2_PROBE_MAX_NFEV',
                    SCHED_L2_PROBE_MAX_NFEV))),
                families=fam_list,
                probe_starts=1)


def l2_probe_seed(model):
    """L2 探针独立 seed（与 L0 / L1 命名空间不重叠）。"""
    try:
        from fit_core import model_seed
        return int(model_seed(model) + SCHED_L2_SEED_OFFSET)
    except Exception:
        h = hashlib.sha1(str(model).encode('utf-8')).hexdigest()[:8]
        return int(60000 + int(h, 16) % 9000)


def l0_seed(model):
    """L0 独立 seed：按模型名定址，与池顺序/晋级顺序无关（I4）。"""
    h = hashlib.sha1(str(model).encode('utf-8')).hexdigest()[:8]
    return int(SCHED_L0_SEED_BASE + int(h, 16) % 1000)


def _time_budget(n_pts):
    """单谱 L0 墙钟闸：min(MAX, max(MIN, PER_PT*n)) 秒（env 可覆盖，评估实验用）。"""
    v = _env_num('SCHED_L0_TIME_BUDGET_S', 0.0)
    if v and v > 0:
        return float(v)
    per = _env_num('SCHED_L0_TIME_BUDGET_PER_PT', SCHED_L0_TIME_BUDGET_PER_PT)
    lo = _env_num('SCHED_L0_TIME_BUDGET_MIN', SCHED_L0_TIME_BUDGET_MIN)
    hi = _env_num('SCHED_L0_TIME_BUDGET_MAX', SCHED_L0_TIME_BUDGET_MAX)
    return float(min(hi, max(lo, per * float(n_pts or 0))))


# ---------------------------------------------------------------------------
# L0：每模型一次低成本评估
# ---------------------------------------------------------------------------
def _blank(model, status, note=None):
    return dict(model=model, status=status, starts=0, start_src=[],
                cost=None, rwp_w=None, bic=None, k=int(
                    (MODELS.get(model) or {}).get('nparam') or 0),
                at_bound=[], pre_hard=[], frac_best=None, max_R_se=None,
                cond=None, elapsed_s=0.0, err=note)


def gate_ctx(f, z, allow_extrapolate=False):
    """与 fit_decide.decide 同口径的候选门上下文（P2.5：L0 复用生产门）。

    字段与 decide() 里构造的 ctx 一一对应（rs_hf / rs_ref_bad / usurp /
    f_lo / f_hi / f / z / arc_closed / allow_extrapolate / win_shadow）；
    usurp 需要跨候选对照，L0 逐模型评估时为空表。
    """
    from fit_decide import _rs_ref_bad
    fa = np.asarray(f, float)
    za = np.asarray(z, complex)
    o = np.argsort(fa)
    fa, za = fa[o], za[o]
    f_peak = float(fa[np.argmax(-za.imag)]) if fa.size else None
    return dict(rs_hf=(float(np.median(za.real[-3:]))
                       if fa.size >= 3 else None),
                rs_ref_bad=bool(_rs_ref_bad(za, fa)),
                usurp={},
                f_lo=float(fa.min()) if fa.size else None,
                f_hi=float(fa.max()) if fa.size else None,
                f=fa, z=za,
                arc_closed=(f_peak is None) or (f_peak > 0.15),
                allow_extrapolate=bool(allow_extrapolate),
                win_shadow=False)


def pre_gate(model, dg, ctx):
    """L0 前置标记（P2.5）：直接用生产同一套候选门 `candidate_gate` 判 hard。

    与 L1 同阈值、同文案（fit_decide 的逐门纯函数，task 2b），不再另写一份
    阈值代理——旧版只查「参数边界 + Rs 偏差」，漏掉了 SE>50%、多起点不稳、
    τ 重合、弧尾外推这些真正决定可采纳性的门，导致「标记干净但 L1 被拒」
    的模型占满名额、而个别可采纳解被标脏（P2 实测召回 0.571）。L0 开
    diag=True 才拿得到 rel_se / frac_best / 条件数（实测成本 ≈2–3%：50 谱全池
    L0 配对消融 +0.52 s/谱、中位 +0.24 s，P35 / `l0_diag_ablation.py`；结果字段
    rwp/bic/status 逐位不变，所以不能把 diag 当作免费诊断任意关闭）。
    仍然只是排序先验：pre_hard 非空的模型照样可以晋级、可以在 L1 被采纳。
    返回 (hard_list, gate_dict)。
    """
    try:
        from fit_decide import candidate_gate
        g = candidate_gate(model, dg, ctx)
        return list(g.get('hard') or []), g
    except Exception:
        return [], None


def l0_one(f, z, model, p=None, peaks=None, ctx=None, allow_extrapolate=False):
    """单个模型的 L0 低成本评估（放宽容差 / max_nfev / 独立 seed）。

    `peaks`：全谱共用的 DRT 峰表（`_drt_peaks` 只算一次）；有峰表时 V/P 族
    走 `_drt_p0` 结构化初值（规格 §6.3 优先级 1），没有则退回模型自身 init。
    `ctx`：全谱共用的候选门上下文（`gate_ctx` 算一次）；缺省按 f/z 现算。
    """
    from fit_cache import fit_one_cached
    p = p or params()
    t0 = time.perf_counter()
    w = 2.0 * np.pi * np.asarray(f, float)
    fa = np.asarray(f, float)
    za = np.asarray(z, complex)
    p0x, src = None, 'init'
    if peaks:
        try:
            from fit_decide import _drt_p0
            dp = _drt_p0(model, fa, za, peaks)
            if dp is not None:
                p0x, src = [np.asarray(dp, float)], 'drt'
        except Exception:
            p0x, src = None, 'init'
    try:
        # P3（进度 1）：L0 也走统一拟合缓存（tol/max_nfev 进键 → 与 L1 结果不混用）
        out = fit_one_cached(w, za, model,
                             n_starts=int(p['l0_starts']), seed=l0_seed(model),
                             diag=True, tol=float(p['l0_tol']),
                             max_nfev=int(p['l0_max_nfev']), p0_extra=p0x)
    except Exception as e:
        r = _blank(model, 'error', f'{type(e).__name__}: {str(e)[:100]}')
        r['elapsed_s'] = round(time.perf_counter() - t0, 3)
        return r
    opt = out.get('opt') or {}
    conv = bool(opt.get('converged'))
    md = MODELS.get(model) or {}
    at, pre_hard = [], []
    try:
        b = md['bounds'](w, z) if callable(md.get('bounds')) else md.get('bounds')
        lo, hi = np.asarray(b[0], float), np.asarray(b[1], float)
        pp = np.asarray(out.get('p'), float)
        pn = list(md.get('param_names') or [])
        for i in range(min(pp.size, lo.size, hi.size)):
            span = max(abs(float(hi[i] - lo[i])), 1e-30)
            if (pp[i] - lo[i]) <= 1e-9 * span + 1e-15 or \
                    (hi[i] - pp[i]) <= 1e-9 * span + 1e-15:
                at.append(pn[i] if i < len(pn) else str(i))
    except Exception:
        at = []
    if ctx is None:
        try:
            ctx = gate_ctx(fa, za, allow_extrapolate=allow_extrapolate)
        except Exception:
            ctx = None
    if ctx is not None:
        pre_hard, _g = pre_gate(model, out, ctx)
    if conv:
        status = 'converged_bound' if at else 'converged'
    else:
        status = 'max_nfev' if int(opt.get('status') or 1) == 0 else 'error'
    bic = out.get('bic')
    try:
        bic = float(bic) if bic is not None and np.isfinite(float(bic)) else None
    except (TypeError, ValueError):
        bic = None
    rmse_w = out.get('rmse_w')
    rwp_w = None
    if rmse_w is not None:
        try:
            rwp_w = float(rmse_w) * 100.0      # 与 _resid_quality 的 rwp_w 同源同单位(%)
        except (TypeError, ValueError):
            rwp_w = None
    try:
        fb = out.get('frac_best')
        fb = (float(fb) if fb is not None and np.isfinite(float(fb)) else None)
    except (TypeError, ValueError):
        fb = None
    max_rse = None
    for _kn, _kv in (out.get('rel_se') or {}).items():
        if not str(_kn).startswith('R'):
            continue
        try:
            _v = float(_kv)
        except (TypeError, ValueError):
            continue
        if np.isfinite(_v):
            max_rse = max(max_rse or 0.0, _v)
    try:
        cnd = out.get('cond_number')
        cnd = (float(cnd) if cnd is not None and np.isfinite(float(cnd))
               else None)
    except (TypeError, ValueError):
        cnd = None
    return dict(model=model, status=status,
                starts=int(opt.get('n_starts') or p['l0_starts']),
                start_src=((([src, 'init'] if src == 'drt' else [src])
                            + ['perturb'] * int(p['l0_starts']))
                           [:int(p['l0_starts'])]),
                cost=(float(out['rss_w']) / 2.0
                      if out.get('rss_w') is not None else None),
                rwp_w=rwp_w, bic=bic, k=int(md.get('nparam') or 0),
                at_bound=at, pre_hard=pre_hard,
                frac_best=fb, max_R_se=max_rse, cond=cnd,
                cache_hit=bool(out.get('cache_hit')),
                cache_src=(out.get('cache_source') or 'fit'),
                elapsed_s=round(time.perf_counter() - t0, 3), err=None)


def l0_order(f, z, models=None):
    """L0 顺序：指纹命中的先跑，其余按族/K/名。只影响截断点，不影响单模型结果。"""
    sel = []
    try:
        from fit_route import route_models
        sel, _why, _flags, _ft = route_models(np.asarray(f, float),
                                              np.asarray(z, complex))
    except Exception:
        sel = []
    u = list(models or mr.universe())
    sel_set = set(sel)

    def _k(m):
        return int((MODELS.get(m) or {}).get('K') or 0)

    def _key(m):
        return (0 if m in sel_set else 1, name_family(m), _k(m), m)
    return sorted(u, key=_key), list(sel)


def l0_screen(f, z, models=None, p=None, budget_s=None, progress=None,
              allow_extrapolate=False):
    """L0 全覆盖：对每个声明模型跑 l0_one；墙钟闸超时者记 timeout + truncated。"""
    p = p or params()
    f = np.asarray(f, float)
    z = np.asarray(z, complex)
    order, sel = l0_order(f, z, models=models)
    try:
        from fit_decide import _drt_peaks
        peaks = _drt_peaks(f, z)
    except Exception:
        peaks = None
    try:
        ctx = gate_ctx(f, z, allow_extrapolate=allow_extrapolate)
    except Exception:
        ctx = None
    tot = max(len(order), 1)
    t0 = time.perf_counter()
    budget = float(budget_s) if budget_s is not None else _time_budget(f.size)
    recs = {}
    truncated = False
    retry_cap = max(0, int(p.get('retry_per_fam', 0)))
    retry_used = {}
    n_retried = 0
    for i, m in enumerate(order):
        if budget > 0 and (time.perf_counter() - t0) > budget:
            truncated = True
            for mm in order[i:]:
                recs[mm] = _blank(mm, 'timeout')
            break
        ns = int((p.get('l0_starts_fam') or {}).get(name_family(m),
                                                   p['l0_starts']))
        pm = p if ns == int(p['l0_starts']) else dict(p, l0_starts=ns)
        r = l0_one(f, z, m, p=pm, peaks=peaks, ctx=ctx)
        # Q7：贴边解（converged_bound）常是坏盆地的局部最优，多给 1 个起点
        # 复核（每族有界，防预算失控）；保留两者里 BIC 更小的一者。
        if (retry_cap and r.get('status') == 'converged_bound'
                and retry_used.get(name_family(m), 0) < retry_cap
                and not (budget > 0
                         and (time.perf_counter() - t0) > budget)):
            retry_used[name_family(m)] = retry_used.get(name_family(m), 0) + 1
            p2 = dict(p)
            p2['l0_starts'] = ns + 1
            r2 = l0_one(f, z, m, p=p2, peaks=peaks, ctx=ctx)
            r2['elapsed_s'] = round(float(r.get('elapsed_s') or 0)
                                    + float(r2.get('elapsed_s') or 0), 3)
            r2['retried'] = True
            n_retried += 1
            if (r2.get('bic') is not None
                    and (r.get('bic') is None or r2['bic'] < r['bic'])):
                r2['bic_before_retry'] = r.get('bic')
                r = r2
            else:
                r['retried'] = True
                r['bic_retry'] = r2.get('bic')
        recs[m] = r
        if progress is not None:
            try:
                progress((i + 1) / tot, m, i + 1, tot)
            except TypeError:                 # 旧式单参回调（frac）
                try:
                    progress((i + 1) / tot)
                except Exception:
                    pass
            except Exception:
                pass
    elapsed = time.perf_counter() - t0
    return dict(records=recs, order=order, sel=sel,
                truncated=truncated, n_retried=n_retried,
                truncation=({'reason': 'l0_time_budget',
                             'budget_s': round(budget, 2),
                             'spent_s': round(elapsed, 2)} if truncated
                            else None),
                elapsed_s=round(elapsed, 2), budget_s=round(budget, 2))


def _l2_rec_better(new, old):
    """L2 探针记录是否优于 L0 记录：clean 优先，同级取 BIC 更低。"""
    if not isinstance(new, dict) or new.get('bic') is None:
        return False
    try:
        nb = float(new['bic'])
    except (TypeError, ValueError):
        return False
    if not np.isfinite(nb):
        return False
    nc = len(new.get('pre_hard') or []) == 0
    oc = len((old or {}).get('pre_hard') or []) == 0
    if nc != oc:
        return nc
    ob = (old or {}).get('bic')
    if ob is None:
        return True
    try:
        ob = float(ob)
    except (TypeError, ValueError):
        return True
    return (not np.isfinite(ob)) or nb < ob - 1e-9


def l2_probe_one(f, z, model, ctx=None, max_nfev=None):
    """L2 定向补起点探针：独立初值 + 全质量（默认容差）单起点拟合。

    与 L0 的区别：不做 tol=1e-3 的松收敛，也不吃 L0 的早停锁盆地；只作
    晋级前证据，不写入 fits / ranking / chosen。max_nfev 默认 300（实测与
    无上限同解，但把 P-3branch/P-arcRL-mix 等重候选探针成本压到 ~1/4）。
    """
    from fit_cache import fit_one_cached
    t0 = time.perf_counter()
    w = 2.0 * np.pi * np.asarray(f, float)
    fa = np.asarray(f, float)
    za = np.asarray(z, complex)
    md = MODELS.get(model) or {}
    if max_nfev is None:
        max_nfev = int(l2_cfg().get('probe_max_nfev')
                       or SCHED_L2_PROBE_MAX_NFEV)
    try:
        out = fit_one_cached(w, za, model, n_starts=1,
                             seed=l2_probe_seed(model), diag=True,
                             max_nfev=max_nfev)
    except Exception as e:
        rec = _blank(model, 'error', f'{type(e).__name__}: {str(e)[:100]}')
        rec['elapsed_s'] = round(time.perf_counter() - t0, 3)
        rec['l2_probe'] = True
        return rec
    opt = out.get('opt') or {}
    conv = bool(opt.get('converged'))
    at, pre_hard = [], []
    try:
        b = md['bounds'](w, za) if callable(md.get('bounds')) else md.get('bounds')
        lo, hi = np.asarray(b[0], float), np.asarray(b[1], float)
        pp = np.asarray(out.get('p'), float)
        pn = list(md.get('param_names') or [])
        for i in range(min(pp.size, lo.size, hi.size)):
            span = max(abs(float(hi[i] - lo[i])), 1e-30)
            if (pp[i] - lo[i]) <= 1e-9 * span + 1e-15 or \
                    (hi[i] - pp[i]) <= 1e-9 * span + 1e-15:
                at.append(pn[i] if i < len(pn) else str(i))
    except Exception:
        at = []
    if ctx is None:
        try:
            ctx = gate_ctx(fa, za)
        except Exception:
            ctx = None
    if ctx is not None:
        pre_hard, _g = pre_gate(model, out, ctx)
    status = ('converged_bound' if at else 'converged') if conv else 'max_nfev'
    bic = out.get('bic')
    try:
        bic = float(bic) if bic is not None and np.isfinite(float(bic)) else None
    except (TypeError, ValueError):
        bic = None
    rwp_w = None
    if out.get('rmse_w') is not None:
        try:
            rwp_w = float(out['rmse_w']) * 100.0
        except (TypeError, ValueError):
            rwp_w = None
    try:
        fb = out.get('frac_best')
        fb = (float(fb) if fb is not None and np.isfinite(float(fb)) else None)
    except (TypeError, ValueError):
        fb = None
    max_rse = None
    for _kn, _kv in (out.get('rel_se') or {}).items():
        if not str(_kn).startswith('R'):
            continue
        try:
            _v = float(_kv)
        except (TypeError, ValueError):
            continue
        if np.isfinite(_v):
            max_rse = max(max_rse or 0.0, _v)
    try:
        cnd = out.get('cond_number')
        cnd = (float(cnd) if cnd is not None and np.isfinite(float(cnd))
               else None)
    except (TypeError, ValueError):
        cnd = None
    return dict(model=model, status=status, starts=1, start_src=['init'],
                cost=(float(out['rss_w']) / 2.0
                      if out.get('rss_w') is not None else None),
                rwp_w=rwp_w, bic=bic, k=int(md.get('nparam') or 0),
                at_bound=at, pre_hard=pre_hard, frac_best=fb,
                max_R_se=max_rse, cond=cnd,
                elapsed_s=round(time.perf_counter() - t0, 3), err=None,
                l2_probe=True)


def l2_rescue(f, z, l0_records, pool, p=None, ctx=None):
    """L2 晋级前定向补起点探针（P44，默认开）。

    针对未进初始 L1 池、且属于探针族（默认 P：无 DRT 初值/无注册表邻边/
    9 参多盆地，L0 松收敛会系统性低估）的候选，按 L0 BIC 升序各给一个
    独立初值的全质量单起点探针。探针只更新「晋级排序用记录」（clean 优先，
    同级取低 BIC），仍由 promote 规则与 L1 正式拟合/硬门定夺。
    受 extra_starts_cap 与 time_s 限制；超限写 truncated + remaining。
    """
    cfg = l2_cfg()
    recs0 = l0_records or {}
    pool_set = set(pool or ())
    cap = int(cfg['extra_starts_cap'])
    time_s = float(cfg['time_s'])
    fams = set(cfg['families'])
    info = dict(policy=SCHED_L2_POLICY, enabled=True,
                families=sorted(fams), extra_starts_cap=cap,
                time_budget_s=time_s,
                probe_max_nfev=int(cfg.get('probe_max_nfev') or 0),
                probed=0, probed_models=[],
                improved=[], promoted_new=[], starts_used=0,
                elapsed_s=0.0, truncated=False, remaining=[])
    recs = {m: dict(r) for m, r in recs0.items()}
    if not cap or time_s <= 0 or not fams:
        return dict(records=recs, probes={}, info=info)

    def _key(m):
        r = recs0.get(m) or {}
        b = r.get('bic')
        try:
            b = float(b) if b is not None else None
        except (TypeError, ValueError):
            b = None
        if b is None or not np.isfinite(b):
            b = 1e30
        return (b, m)

    cands = [m for m in recs0
             if m in MODELS and m not in pool_set
             and name_family(m) in fams
             and (recs0.get(m) or {}).get('status')
             not in ('timeout', 'error', 'not_run')]
    cands.sort(key=_key)
    probes = {}
    t0 = time.perf_counter()
    for i, m in enumerate(cands):
        elapsed = time.perf_counter() - t0
        if info['starts_used'] >= cap or elapsed >= time_s:
            info['truncated'] = True
            info['remaining'] = cands[i:]
            break
        pr = l2_probe_one(f, z, m, ctx=ctx,
                          max_nfev=cfg.get('probe_max_nfev'))
        probes[m] = pr
        info['probed'] += 1
        info['probed_models'].append(m)
        info['starts_used'] += 1
        old = recs.get(m) or {}
        note = dict(bic=pr.get('bic'), rwp_w=pr.get('rwp_w'),
                    pre_hard=list(pr.get('pre_hard') or []),
                    elapsed_s=pr.get('elapsed_s'))
        if _l2_rec_better(pr, old):
            rec = dict(old)
            for k in ('status', 'starts', 'start_src', 'cost', 'rwp_w',
                      'bic', 'k', 'at_bound', 'pre_hard', 'frac_best',
                      'max_R_se', 'cond', 'elapsed_s', 'err'):
                if k in pr:
                    rec[k] = pr[k]
            rec['l2_probe'] = True
            rec['l2_probe_bic'] = note['bic']
            rec['l2_probe_rwp_w'] = note['rwp_w']
            rec['l2_probe_pre_hard'] = note['pre_hard']
            rec['l2_probe_elapsed_s'] = note['elapsed_s']
            recs[m] = rec
            info['improved'].append(m)
        else:
            rec = dict(old)
            rec['l2_probe'] = False
            rec['l2_probe_bic'] = note['bic']
            rec['l2_probe_rwp_w'] = note['rwp_w']
            rec['l2_probe_pre_hard'] = note['pre_hard']
            rec['l2_probe_elapsed_s'] = note['elapsed_s']
            recs[m] = rec
    info['elapsed_s'] = round(time.perf_counter() - t0, 3)
    return dict(records=recs, probes=probes, info=info)


# ---------------------------------------------------------------------------
# 晋级（确定性）
# ---------------------------------------------------------------------------
def cell_of(m):
    """结构 cell（Q8）：V/X 按 (族, K)，NA 按 (NA, 嵌套层)，P 整族一个 cell。

    用途只是晋级时保底「每类结构至少一个」，避免某个 K 档被同族更复杂的
    低 BIC 解整档挤掉；不参与判决，也不改变 L0/L1 的拟合口径。
    """
    fam = name_family(m)
    md = MODELS.get(m) or {}
    if fam in ('V', 'X'):
        return (fam, int(md.get('K') or 0))
    if fam == 'NA':
        nm = str(m)
        lvl = 1 if 'nested1' in nm else (2 if 'nested2' in nm else 0)
        return ('NA', lvl)
    return (fam, 0)


def is_soft_flag(x):
    """门文案是否属于「软门」（依赖 L0 粗收敛解，误报率高）。"""
    return any(k in str(x) for k in _SOFT_FLAGS)


def soft_pending(m, rec, max_flags=2):
    """脏解是否属于「待定」：全部命中都是软门、且命中数 ≤ max_flags。

    理由（P2.5 实测）：结构门（CPE 指数 / Q 贴界 / R 贴界）在参数空间里，
    L0 粗解上就可靠；而 R 标准误 / 多起点 frac_best / Rs 偏差 这些软门在
    L0（tol 1e-3、nfev 80、3 起点）下误报率高——真正可采纳的模型也会被
    标 1–2 个软门（如 L0 落在贴界盆地、换 tol 后回到内点）。所以它们
    不应该像结构门那样被排到所有干净解之后，而是单独给少量名额救回。
    """
    ph = list(rec.get('pre_hard') or [])
    if not ph or len(ph) > int(max_flags):
        return False
    return all(is_soft_flag(x) for x in ph)


def promote(l0_records, sel=(), p=None):
    """宽松晋级：返回 dict(promoted=[...], reasons={m:[why]}, pool=[...])。

    规则（规格 §7 + P2/P2.5 修正，确定性）：
      0) 干净优先：pre_hard 为空的（未被便宜硬门代理标记）排在脏解之前；
         基准 BIC 只看干净解 —— 否则贴界过拟合解的极低 BIC 会把可采纳解挤出带外
      1) within_slack：score <= best + SLACK
      2) family_floor：每族至少 FAMILY_MIN（族内 clean 优先）
      3) cell_floor：每个结构 cell（V/X 的 K 档、NA 嵌套层、P 族）至少 1 个干净解
      4) top_bic：score 前 TOP_N（clean 在前，不足才用 dirty 补）
      5) soft_pending：脏解但全部命中都是「软门」（R 标准误 / Rs 偏差 /
         多起点不稳 / 弧尾外推 / τ 间距 / 未收敛）且命中数 ≤2 的，按 score
         取前 RESCUE_N 个救回——软门在 L0 粗解下误报率高（P2.5 实测）
      6) fill：合计不足 TOP_N 时按 score 补
      7) parent_guard：晋级池成员的父子邻居若 L0 失败或 score <= best+2*SLACK（每族≤2）
      截断到 CAP：优先级 within_slack > family_floor > cell_floor > top_bic
      > soft_pending > fill > parent_guard（within_slack 最先——真正有竞争力的
      是 ΔBIC≤SLACK 那批，配额只是补结构性覆盖，不能反过来挤掉它们）
      默认并上指纹首轮池 sel（promoted_by += fingerprint）；
      Q4 `fp_prior='order_only'` 时不给加分也不并落选首轮池，指纹只体现在 L0 顺序。
    """
    p = p or params()
    order_only = (p.get('fp_prior') == 'order_only')
    recs = l0_records or {}
    sel_set = set(sel or ())

    def _score(m):
        r = recs.get(m) or {}
        b = r.get('bic')
        if b is None:
            return None
        try:
            b = float(b)
        except (TypeError, ValueError):
            return None
        if not np.isfinite(b):
            return None
        return b - (float(p.get('fp_bonus', 0.0)) if (m in sel_set and not order_only)
                    else 0.0)

    scores = {m: _score(m) for m in recs}
    ok = [m for m in recs if scores.get(m) is not None]

    def _is_clean(m):
        r = recs.get(m) or {}
        ph = r.get('pre_hard')
        return True if ph is None else (len(ph) == 0)

    clean = sorted([m for m in ok if _is_clean(m)],
                   key=lambda m: (scores[m], m))
    dirty = sorted([m for m in ok if not _is_clean(m)],
                   key=lambda m: (scores[m], m))
    ranked = clean + dirty
    if not ranked:
        if order_only:
            return dict(promoted=[], reasons={}, pool=[])
        return dict(promoted=list(dict.fromkeys(sel_set)),
                    reasons={m: ['fingerprint'] for m in sel_set},
                    pool=list(dict.fromkeys(sel_set)))
    # 基准 BIC 取「干净」集合的最优：脏解（贴界/CPE 贴界/Rs 偏差）常有极低 BIC，
    # 拿它当基准会把所有可采纳解甩出 within_slack 带（P2 实测的主要失效模式）。
    best = scores[clean[0]] if clean else scores[dirty[0]]
    slack = float(p['slack_bic'])

    buckets = {}                       # m -> list of why（按优先级顺序累积）

    def _put(m, why):
        buckets.setdefault(m, []).append(why)

    # 3) family_floor（优先级最高；轮转：每族先保 1 个，再保第 2 个；族内 clean 优先）
    ff_order = []
    fm_n = max(0, int(p['family_min']))
    _per = {}
    for fam in _FAMILIES:
        cf = [m for m in ranked if name_family(m) == fam]
        _per[fam] = cf[:fm_n]
    for r in range(fm_n):
        for fam in _FAMILIES:
            if r < len(_per.get(fam, [])):
                ff_order.append(_per[fam][r])
    for m in ff_order:
        _put(m, 'family_floor')
    # 3b) cell_floor（Q8）：每个结构 cell 保底 1 个干净解（族内按 score 最优）
    cell_order = []
    if int(p.get('cell_min', SCHED_CELL_MIN)) > 0:
        _cells = {}
        for m in ranked:
            c = cell_of(m)
            if c not in _cells and _is_clean(m):
                _cells[c] = m
        cell_order = sorted(_cells.values(), key=lambda m: (scores[m], m))
        for m in cell_order:
            _put(m, 'cell_floor')
    # 1) within_slack：在 clean 集合内以 best 为基准；无 clean 才退回 dirty
    _base = clean if clean else dirty
    within = [m for m in _base if scores[m] <= best + slack]
    for m in within:
        _put(m, 'within_slack')
    # 2) top_bic：clean 在前，不足 TOP_N 才用 dirty 补
    top = ranked[:max(0, int(p['top_n']))]
    for m in top:
        _put(m, 'top_bic')
    # 5) soft_pending（P2.5 救回）：全软门且命中 ≤ max_flags 的脏解，按 score 取前 N
    rescue_order = []
    rn = max(0, int(p.get('rescue_n', SCHED_RESCUE_N)))
    if rn:
        _mf = int(p.get('rescue_max_flags', SCHED_RESCUE_MAX_FLAGS))
        cands = [m for m in dirty if soft_pending(m, recs.get(m) or {}, _mf)]
        rescue_order = sorted(cands, key=lambda m: (scores[m], m))[:rn]
        for m in rescue_order:
            _put(m, 'soft_pending')
    # 6) fill 到 TOP_N
    if len(buckets) < int(p['top_n']):
        for m in ranked:
            if len(buckets) >= int(p['top_n']):
                break
            _put(m, 'fill')
    # 4) parent_guard（每族 ≤2 新增；只保 clean 邻居或 L0 失败的邻居）
    if SCHED_PARENT_GUARD:
        base = list(buckets)
        used = {f: 0 for f in _FAMILIES}
        for m in base:
            try:
                nbs = mr.neighbors(m)
            except Exception:
                nbs = []
            for nb in nbs:
                if nb in buckets or nb not in recs:
                    continue
                fam = name_family(nb)
                if used.get(fam, 0) >= 2:
                    continue
                r = recs[nb]
                bad = r.get('status') in ('max_nfev', 'error', 'timeout',
                                          'nonfinite')
                sc = scores.get(nb)
                if _is_clean(nb) and (bad or (sc is not None
                                              and sc <= best + 2.0 * slack)):
                    _put(nb, 'parent_guard')
                    used[fam] = used.get(fam, 0) + 1
    # 截断：family_floor 用轮转序，其余桶按 score 排序（规格 §7）
    def _by_score(key):
        return sorted([m for m, whys in buckets.items() if key in whys],
                      key=lambda m: (scores.get(m, 1e30), m))

    prio, _seen = [], set()
    for seq in (_by_score('within_slack'), ff_order, cell_order,
                _by_score('top_bic'), rescue_order, _by_score('fill'),
                _by_score('parent_guard')):
        for m in seq:
            if m not in _seen:
                _seen.add(m)
                prio.append(m)
    cap = max(1, int(p['cap']))
    kept = prio[:cap]
    kept_set = set(kept)
    for m in buckets:
        if m not in kept_set:
            buckets[m] = []
    reasons = {m: list(dict.fromkeys(w)) for m, w in buckets.items()}
    # 默认：指纹首轮池无条件并入（L1 池只增不减）；
    # order_only（Q4 纯排序先验）：不按指纹标签保送 L1 名额。
    if not order_only:
        for m in sel_set:
            reasons.setdefault(m, [])
            if 'fingerprint' not in reasons[m]:
                reasons[m].append('fingerprint')
    extra_fp = [] if order_only else [m for m in sel or () if m in MODELS]
    pool = list(dict.fromkeys(kept + extra_fp))
    return dict(promoted=kept, reasons=reasons, pool=pool)


# ---------------------------------------------------------------------------
# coverage（l0+l1 口径）
# ---------------------------------------------------------------------------
def _d9(rec):
    if not isinstance(rec, dict):
        return None
    return {k: rec.get(k) for k in
            ('status', 'starts', 'start_src', 'cost', 'rwp_w', 'bic', 'k',
             'at_bound', 'pre_hard', 'frac_best', 'max_R_se', 'cond',
             'elapsed_s', 'retried')}


def _families(U, ev, ne):
    fam = {}
    for m in U:
        f = name_family(m)
        d = fam.setdefault(f, dict(declared=0, evaluated=0, l1=0,
                                   skipped=0, not_evaluated=0))
        d['declared'] += 1
    for e in ev:
        f = name_family(e['model'])
        d = fam[f]
        d['evaluated'] += 1
        l1 = e.get('l1') or {}
        if l1.get('ran'):
            d['l1'] += 1
        elif l1.get('skipped'):
            d['skipped'] += 1
    for x in ne:
        fam[name_family(x['model'])]['not_evaluated'] += 1
    return {k: fam[k] for k in sorted(fam)}


def build_coverage(l0_records, reasons, l1_pool, fits, gates,
                   universe=None, truncated=False, truncation=None,
                   stage='l0+l1', extra_note=None):
    """构造 coverage（stage='l0+l1'）。evaluated@l0 / l1 / not_evaluated 三态互斥。"""
    from fit_coverage import coverage_claim
    U = list(universe or mr.universe())
    l1_set = set(l1_pool or ())
    fits = fits or {}
    gates = gates or {}
    ev, ne = [], []
    for m in U:
        rec = (l0_records or {}).get(m)
        if m in l1_set:
            r = fits.get(m) or {}
            skipped = bool(r.get('skipped'))
            g = gates.get(m) or {}
            hard = list(g.get('hard') or [])
            bic = r.get('bic')
            try:
                bic = float(bic) if bic is not None else None
            except (TypeError, ValueError):
                bic = None
            ev.append(dict(
                model=m,
                stage_reached=('skipped' if skipped else 'l1'),
                l0=_d9(rec),
                l1=dict(ran=(not skipped), skipped=skipped, bic=bic,
                        passed=(None if skipped else len(hard) == 0),
                        hard=hard),
                promoted_by=list((reasons or {}).get(m) or [])))
        elif rec and rec.get('status') == 'timeout':
            ne.append(dict(model=m, reason='timeout', note='l0_time_budget'))
        elif rec and rec.get('status') == 'not_run':
            ne.append(dict(model=m, reason='budget', note='not_run'))
        elif rec:
            ev.append(dict(model=m, stage_reached='l0', l0=_d9(rec), l1=None,
                           promoted_by=list((reasons or {}).get(m) or [])))
        else:
            ne.append(dict(model=m, reason='budget', note='not_evaluated'))
    cov = dict(stage=str(stage),
               universe_id=mr.universe_id(),
               universe_n=len(U),
               declared_models=U,
               evaluated_models=ev,
               not_evaluated_models=ne,
               excluded_equivalent={m: mr.canonical(m) for m in MODELS
                                    if mr.canonical(m) != m},
               truncated=bool(truncated),
               truncation=truncation,
               search_scope='sched',
               search_complete=bool(all(e['stage_reached'] == 'l1'
                                        for e in ev) and not ne),
               families=_families(U, ev, ne))
    cov['claim'] = coverage_claim(cov)
    if extra_note:
        cov['claim'] = cov['claim'] + str(extra_note)
    return cov


# ---------------------------------------------------------------------------
# 完整调度：L0 → 晋级 → L1
# ---------------------------------------------------------------------------
def _progress_scaled(progress, lo, hi):
    """把子阶段 0–1 进度映射到整条谱的 [lo, hi]（P3 进度条）。"""
    if progress is None:
        return None

    def cb(frac, model='', k=0, kt=0):
        try:
            fr = min(max(float(frac), 0.0), 1.0)
            progress(lo + (hi - lo) * fr, model or '', int(k or 0), int(kt or 0))
        except Exception:
            pass
    return cb


def fit_spectrum_sched(f, zre, zim, n_starts=None, auto=True, zim_sign=1,
                       f_phase_deg=False, allow_extrapolate=False,
                       auto_L=True, custom=None, mask=None, progress=None,
                       l0_models=None, l0_budget_s=None, promote_cap=None):
    """调度入口（P2 影子/评估用）：返回 fit_spectrum 结果 + coverage + sched 记录。

    L1 调用与生产完全同参（fit_spectrum(..., models=L1_pool, seed_basis=L1_pool)），
    只决定「哪些模型进 L1」；L0 不进 fits / ranking / chosen。
    """
    from fit_pipeline import fit_spectrum, _apply_mask
    from fit_models import expand_models  # noqa: F401
    if str(auto) is False:
        pass
    f_a = np.asarray(f, float)
    z = np.asarray(zre, float) + 1j * np.asarray(zim, float) * int(zim_sign)
    try:
        f2, z2 = _apply_mask(f_a, z, mask)
    except Exception:
        f2, z2 = f_a, z
    o = np.argsort(f2)
    f2, z2 = np.asarray(f2, float)[o], np.asarray(z2, complex)[o]
    p = params()
    if promote_cap is not None:
        p = dict(p, cap=max(1, int(promote_cap)))      # Q7：彻底模式不截断晋级池
    # P3（进度 2）：L0 0–45% / L1 45–100%，沿用 fit_spectrum 的 progress(frac, model, k, kt)
    _l0_cb = _l1_cb = None
    if progress is not None:
        _l0_cb = _progress_scaled(progress, 0.0, SCHED_L0_PROGRESS_SPAN)
        _l1_cb = _progress_scaled(progress, SCHED_L0_PROGRESS_SPAN, 1.0)
    t0 = time.perf_counter()
    scr = l0_screen(f2, z2, models=l0_models, p=p, budget_s=l0_budget_s,
                    progress=_l0_cb)
    t_l0 = time.perf_counter() - t0
    prom0 = promote(scr['records'], sel=scr['sel'], p=p)
    prom = prom0
    l2_info = None
    t_l2 = 0.0
    if l2_enabled():
        try:
            _ctx_l2 = gate_ctx(f2, z2, allow_extrapolate=allow_extrapolate)
        except Exception:
            _ctx_l2 = None
        t_l2a = time.perf_counter()
        try:
            l2_res = l2_rescue(f2, z2, scr['records'], prom0['pool'],
                               p=p, ctx=_ctx_l2)
            l2_info = l2_res['info']
            if l2_info.get('probed', 0) > 0:
                # L2 只增不减：保留原晋级池全部成员，仅把探针改判后
                # 新晋级的候选追加进 L1 池（不因 re-promote 重排挤出原池成员，
                # A/B 反例：ID0117 若重排会挤掉 P-2arc-LR 造成 +65 BIC 回归）。
                prom2 = promote(l2_res['records'], sel=scr['sel'], p=p)
                old_pool = list(prom0['pool'])
                old_set = set(old_pool)
                improved = set(l2_info.get('improved') or [])
                new_pool = [m for m in prom2['pool']
                            if m not in old_set and m in improved]
                merged_pool = list(dict.fromkeys(old_pool + new_pool))
                merged_reasons = {m: list(v) for m, v
                                  in (prom0.get('reasons') or {}).items()}
                for m in new_pool:
                    rs = list((prom2.get('reasons') or {}).get(m) or [])
                    if 'l2_probe' not in rs:
                        rs.append('l2_probe')
                    merged_reasons[m] = rs
                merged_promoted = list(prom0.get('promoted') or [])
                for m in new_pool:
                    if m not in merged_promoted:
                        merged_promoted.append(m)
                prom = dict(promoted=merged_promoted,
                            reasons=merged_reasons, pool=merged_pool)
                l2_info['promoted_new'] = new_pool
                l2_info['pool_n_before'] = len(old_pool)
                l2_info['pool_n_after'] = len(merged_pool)
        except Exception as e:
            l2_info = dict(policy=SCHED_L2_POLICY, enabled=True, probed=0,
                           improved=[], promoted_new=[], starts_used=0,
                           elapsed_s=0.0, truncated=False,
                           error='%s: %s' % (type(e).__name__, str(e)[:120]))
        t_l2 = time.perf_counter() - t_l2a
    l1_pool = prom['pool'] or ['V-K1-ZARC']
    t1 = time.perf_counter()
    res = fit_spectrum(f_a, np.asarray(zre, float), np.asarray(zim, float),
                       models=l1_pool, n_starts=n_starts, auto=auto,
                       zim_sign=zim_sign, f_phase_deg=f_phase_deg,
                       allow_extrapolate=allow_extrapolate, auto_L=auto_L,
                       custom=custom, mask=mask, progress=_l1_cb,
                       seed_basis=l1_pool)
    t_l1 = time.perf_counter() - t1
    dec = res.get('dec') or {}
    _l2_ran = bool(l2_info and l2_info.get('probed', 0) > 0)
    cov = build_coverage(
        scr['records'], prom['reasons'], l1_pool,
        res.get('fits') or {}, dec.get('gates') or {},
        truncated=scr['truncated'], truncation=scr['truncation'],
        stage=('l0+l1+l2' if _l2_ran else 'l0+l1'))
    if l2_info is not None:
        cov['l2_policy'] = l2_info.get('policy')
        cov['l2_truncated'] = bool(l2_info.get('truncated'))
        cov['l2_truncated_models'] = list(l2_info.get('remaining') or [])
        cov['l2_probed_models'] = list(l2_info.get('probed_models') or [])
        cov['l2_promoted'] = list(l2_info.get('promoted_new') or [])
    res['coverage'] = cov
    res['sched'] = dict(
        mode='sched',         params={k: p[k] for k in
                ('l0_starts', 'l0_starts_fam', 'l0_tol', 'l0_max_nfev',
                 'slack_bic', 'top_n', 'family_min', 'cap',
                 'cell_min', 'retry_per_fam', 'fp_prior', 'fp_bonus',
                 'l2_policy')},
        l0_budget_s=scr.get('budget_s'),
        l0_elapsed_s=round(t_l0, 2), l2_elapsed_s=round(t_l2, 2),
        l1_elapsed_s=round(t_l1, 2),
        total_s=round(t_l0 + t_l2 + t_l1, 2),
        n_l0=len(scr['records']),
        n_l0_converged=sum(1 for r in scr['records'].values()
                           if r.get('status') in ('converged',
                                                  'converged_bound')),
        n_l0_failed=sum(1 for r in scr['records'].values()
                        if r.get('status') in ('max_nfev', 'error', 'timeout')),
        n_l0_retried=int(scr.get('n_retried') or 0),
        n_l0_cache_hits=sum(1 for r in scr['records'].values()
                            if r.get('cache_hit')),
        truncated=bool(scr['truncated']),
        fingerprint_first=list(scr['sel']),
        promoted=list(prom['promoted']),
        reasons=prom['reasons'],
        l1_pool=list(l1_pool),
        l0={m: _d9(r) for m, r in scr['records'].items()},
        l2=(l2_info if l2_info is not None
            else dict(policy='off', probed=0, improved=[],
                      promoted_new=[], starts_used=0, truncated=False)),
    )
    return res


# ---------------------------------------------------------------------------
# Q7：彻底模式（AUTO_FULL_SEARCH）
# ---------------------------------------------------------------------------
def _full_search_stages(cov, sched, fits, universe_n):
    """Q7 阶段完整性报告（纯函数，便于单测）。

    输出区分「L0 完成 / L1 完成 / 预算或异常未完」：
      · l0.complete：L0 覆盖了声明全集（evaluated_n ≥ universe_n）且未截断、
        无 timeout 记录；
      · l1.complete：L1 晋级池每个模型都在 fits 且无 error；
      · status：complete / incomplete_l0 / incomplete_l1。
    """
    sched = sched or {}
    cov = cov if isinstance(cov, dict) else {}
    l0 = sched.get('l0') or {}
    n_l0 = len(l0)
    truncated = bool(sched.get('truncated'))
    l0_timeout = sum(1 for v in l0.values()
                     if isinstance(v, dict) and v.get('status') == 'timeout')
    l0_complete = (not truncated) and l0_timeout == 0 and n_l0 >= int(universe_n)
    pool = list(sched.get('l1_pool') or [])
    fits = fits or {}
    missing = [m for m in pool if m not in fits]
    failed = [m for m in pool
              if isinstance(fits.get(m), dict) and fits[m].get('error')]
    skipped = [m for m in pool
               if isinstance(fits.get(m), dict) and fits[m].get('skipped')]
    ran = [m for m in pool
           if isinstance(fits.get(m), dict) and not fits[m].get('skipped')
           and not fits[m].get('error')]
    l1_complete = (not missing) and (not failed)
    status = ('complete' if (l0_complete and l1_complete)
              else 'incomplete_l0' if not l0_complete
              else 'incomplete_l1')
    return dict(
        mode='full_search', policy=FULL_SEARCH_POLICY,
        l0=dict(declared_n=int(universe_n), evaluated_n=n_l0,
                truncated=truncated, timeout_n=l0_timeout,
                complete=bool(l0_complete),
                elapsed_s=sched.get('l0_elapsed_s')),
        l1=dict(pool_n=len(pool), ran_n=len(ran), skipped_n=len(skipped),
                missing=missing, failed=failed, complete=bool(l1_complete),
                elapsed_s=sched.get('l1_elapsed_s')),
        heuristics=dict(c4_prune=False, bic_lookahead=False),
        complete=bool(l0_complete and l1_complete),
        status=status,
        coverage_stage=cov.get('stage'),
        coverage_search_complete=cov.get('search_complete'),
    )


def fit_spectrum_full_search(f, zre, zim, n_starts=None, auto=True, zim_sign=1,
                             f_phase_deg=False, allow_extrapolate=False,
                             auto_L=True, custom=None, mask=None, progress=None,
                             l0_models=None):
    """Q7 彻底模式：L0 全覆盖（不设预算截断）→ L1 晋级池（不设 cap，关 C4 与 BIC 前瞻）。

    与默认 AUTO 的差别：不依赖指纹短名单准入（L0 遍历声明全集 U0），
    晋级不设 cap，L1 不用 C4 共线剪枝与 BIC 前瞻跳过模型；仍遵守数学等价
    去重与生产硬门。结果附 `search_stages`（L0/L1 完成度）与 route 记录，
    供发表、关键谱审查、争议拓扑比较。
    """
    import fit_pipeline as _fp
    import fit_route as _fr
    U = list(mr.universe())
    o_prune, o_look = _fp._prune_corr, _fp._lookahead_stop
    _fp._prune_corr = lambda: 10.0                 # 关 C4（阈值远大于 1）
    _fp._lookahead_stop = lambda *a, **k: (None, '')   # 关 BIC 前瞻
    try:
        res = fit_spectrum_sched(
            f, zre, zim, n_starts=n_starts, auto=auto, zim_sign=zim_sign,
            f_phase_deg=f_phase_deg, allow_extrapolate=allow_extrapolate,
            auto_L=auto_L, custom=custom, mask=mask, progress=progress,
            l0_models=U, l0_budget_s=0.0, promote_cap=len(U))
    finally:
        _fp._prune_corr, _fp._lookahead_stop = o_prune, o_look
    cov = res.get('coverage') or {}
    sched = res.get('sched') or {}
    stages = _full_search_stages(cov, sched, res.get('fits') or {}, len(U))
    res['search_stages'] = stages
    dec = res.get('dec')
    if not isinstance(dec, dict):
        dec = {}
        res['dec'] = dec
    sm = _fr.sched_summary(res)
    dec['route'] = dict(
        token=FULL_SEARCH_TOKEN, policy=FULL_SEARCH_POLICY,
        sched_mode='full_search', sched=sm, coverage=cov,
        search_scope='full_search',
        search_complete=bool(stages['complete']),
        selected_from='l1', final_selected=res.get('chosen'),
        escalated=False, early_stop=False,
        unrun_models=[e.get('model')
                      for e in (cov.get('not_evaluated_models') or [])],
        search_stages=stages,
    )
    res['coverage'] = cov
    if dec.get('reason'):
        dec['reason'] = (
            '彻底模式（AUTO_FULL_SEARCH）：L0 全覆盖 %d 模型（%s）→ L1 晋级池 %d 个'
            '（%s）；已关 C4 剪枝与 BIC 前瞻；阶段 %s。%s'
            % (stages['l0']['evaluated_n'],
               '完成' if stages['l0']['complete'] else '未完',
               stages['l1']['pool_n'],
               '完成' if stages['l1']['complete'] else '未完',
               stages['status'], dec['reason']))
    return res

# -*- coding: utf-8 -*-
"""拟合流水线：fit_spectrum 最小二乘入口（LS-only 构建）。

从 fit_engine.py 拆出（P1-3）。依赖 fit_models / fit_core / fit_decide；
不反向 import fit_engine。

2026-12-30（task 4）：本仓库是 LS-only 绿色构建，贝叶斯 NUTS / bmdrt
全自动入口（fit_spectrum_bayes / fit_spectrum_bmdrt_auto 及其 20 余个
辅助函数）已整体移除——它们在无 bmdrt/jax 环境里不可达也无法验证。
fit_spectrum 仍接受 engine/bayes 形参以兼容旧调用签名，但非 'ls' 的
engine 会立即报错而不是静默按 LS 跑。
"""
from __future__ import annotations

import numpy as np

from fit_models import (
    FALLBACK, MODELS, PRUNE_CORR, VK_NO_L, VK_SCAN, V_LEGACY,
    _auto_starts, _fallback_for, _k_of, expand_models, unsampled_families,
)
from fit_core import (_lookahead_stop, _result_meta, fit_one, model_seed,
                      seed_mode)
from fit_cache import fit_one_cached
from fit_decide import (
    _apply_mask, _band_resid, _de_check_top, _drt_p0,
    _drt_p0_p, _drt_p_layout, _drt_peaks, _resid_quality, _warm_split,
    decide, result_state,
)


def _prune_corr():
    """C4 剪枝阈值（Q13）：默认 PRUNE_CORR=0.9995；env BMDRT_PRUNE_CORR 可回滚（0.995）。"""
    import os as _os
    v = _os.environ.get('BMDRT_PRUNE_CORR')
    if v not in (None, ''):
        try:
            x = float(v)
            if x > 0:
                return x
        except (TypeError, ValueError):
            pass
    return PRUNE_CORR


def _prune_strict():
    """C4 语义（Q13）：默认 True，只剪「严格更高 K」（kk > 触发 K）。

    Q13 落默认（2026-12-31）：旧口径 kk>=2 会误剪同 K 的 -L 变体与排后面的
    低 K 模型。env BMDRT_PRUNE_STRICT=0/false/no/off 可回滚到旧口径。
    """
    import os as _os
    v = (_os.environ.get('BMDRT_PRUNE_STRICT') or '').strip().lower()
    return v not in ('0', 'false', 'no', 'off')


def _c4_skip_hit(kk, pkey, skip_after, strict):
    """本轮候选是否被 C4 剪掉：同档命中后，旧口径 kk>=2、strict 口径 kk>触发K。"""
    if pkey not in skip_after:
        return False
    tK = skip_after[pkey][0]
    if strict:
        return tK is not None and kk > tK
    return kk >= 2


def _attach_state(dec, models_arg=None, unsampled=None, f=None, z=None):
    """给判决 dec 补四态（A/B/C/D）与未采样族声明。纯展示层，异常不阻断拟合。

    f/z 仅用于 Stage D1 的纯数据频段证据（window_evidence_from_data），
    只写只读诊断标记，不参与拟合或判决。
    """
    if not isinstance(dec, dict):
        return dec
    try:
        dec.update(result_state(dec, f=f, z=z))
    except Exception:
        pass
    if unsampled is not None:
        dec['unsampled_families'] = list(unsampled)
    elif models_arg is not None:
        try:
            dec['unsampled_families'] = unsampled_families(models_arg)
        except Exception:
            pass
    return dec


def fit_spectrum(f, zre, zim, models=None, n_starts=None, auto=True,
                 zim_sign=1, f_phase_deg=False, engine='ls', bayes=None,
                 allow_extrapolate=False, auto_L=True, custom=None, mask=None,
                 progress=None, prefit=None, seed_basis=None):
    """一条谱拟合。zim_sign=-1 表示原表虚部列是 −Z''（绘图量），需还原。

    engine 只支持 'ls'（本构建为 LS-only；'bayes'/'bmdrt_auto' 会抛
    ValueError）。`bayes` 形参仅为兼容旧调用签名保留，已被忽略。
    `custom`：自定义电路串，走 MODELS['CUSTOM']（由调用方注册）。
    `mask`：坏点下标（导入序，0 基），这些点不进目标函数、不进 Rwp。
    auto_L=True：候选池含无 L 的 V-K* 时，按高频相位/最高3点 Im>0 判感抗
    （P9：移除 Lin-KK 回退触发，见 `_detect_L`），命中才补 V-K*-L 候选。
    `progress(frac, model, k, kt)`：谱内进度回调。frac 是本条谱的完成比例
      （0–1），model/k/kt 是当前模型名与已跑/计划起点数。候选池会被 C4 剪枝
      和 BIC 前瞻动态缩短，所以 frac 的分母取「排好序的候选总数」；剪枝掉的
      候选不跑，frac 会跳一格，这是对的——它确实没花时间。
    `prefit`：已拟合过的 {模型: 拟合结果}（首轮/第一批的结果）。P9 二档分批
      早停用它把「已跑候选」原样并入，不重复拟合（结果逐位一致）；同时经
      `fit_cache.fit_one_cached` 走统一缓存，同谱同配置不重复计算。
    """
    # LS-only 构建：贝叶斯 / bmdrt 全自动档已移除（task 4）。非 'ls' 明确
    # 报错，不静默降级成最小二乘——静默降级会让调用方把 LS 结果当成后验。
    if str(engine or 'ls').strip().lower() != 'ls':
        raise ValueError(
            '本构建只含加权复数最小二乘引擎（LS-only，engine=%r 不支持）'
            % (engine,))
    # 真实谱分轨（Stage D6）：models 里带 'AUTO_REAL' 令牌走 fit_auto_real
    # （独立入口：P9 同池、无早停全池、数据质量 + frac_best/acf 证据层、QSER-W 影子）。
    if models is not None:
        try:
            from fit_auto_real import has_auto_real_token, fit_spectrum_auto_real
        except Exception:
            has_auto_real_token = None
        if has_auto_real_token is not None and has_auto_real_token(models):
            return fit_spectrum_auto_real(
                f, zre, zim, models, n_starts=n_starts, auto=auto,
                zim_sign=zim_sign, f_phase_deg=f_phase_deg,
                allow_extrapolate=allow_extrapolate,
                auto_L=auto_L, custom=custom, mask=mask, progress=progress)
    # 彻底模式（Q7）：models 里带 'AUTO_FULL_SEARCH' 令牌 → 全池 L0 + 不设 cap L1，
    # 关 C4/前瞻，附 search_stages（L0 完成 / L1 完成 / 未完原因）。
    if models is not None:
        try:
            from fit_sched import (has_auto_full_search_token,
                                   fit_spectrum_full_search)
        except Exception:
            has_auto_full_search_token = None
        if (has_auto_full_search_token is not None
                and has_auto_full_search_token(models)):
            return fit_spectrum_full_search(
                f, zre, zim, n_starts=n_starts, auto=auto,
                zim_sign=zim_sign, f_phase_deg=f_phase_deg,
                allow_extrapolate=allow_extrapolate,
                auto_L=auto_L, custom=custom, mask=mask, progress=progress)
    # 调度器研究入口（P3）：models 里带 'AUTO_SCHED' 令牌 → 直走 fit_sched
    # （任何 BMDRT_SCHED 下都走；生产 AUTO 的 shadow/on 由 fit_route 包装器处理）。
    if models is not None:
        try:
            from fit_sched import has_auto_sched_token, fit_spectrum_sched
        except Exception:
            has_auto_sched_token = None
        if has_auto_sched_token is not None and has_auto_sched_token(models):
            return fit_spectrum_sched(
                f, zre, zim, n_starts=n_starts, auto=auto,
                zim_sign=zim_sign, f_phase_deg=f_phase_deg,
                allow_extrapolate=allow_extrapolate,
                auto_L=auto_L, custom=custom, mask=mask, progress=progress)
    # 指纹路由（AUTO 族）：models 里带 'AUTO' 令牌时走 fit_route：
    # 先按 f/z 指纹给短名单，状态 C/D 或 Rwp 超噪声阈值再扩到二档筛选池（见 fit_route）。
    if models is not None:
        try:
            from fit_route import has_auto_token, fit_spectrum_auto
        except Exception:
            has_auto_token = None
        if has_auto_token is not None and has_auto_token(models):
            return fit_spectrum_auto(
                f, zre, zim, models, n_starts=n_starts, auto=auto,
                zim_sign=zim_sign, f_phase_deg=f_phase_deg,
                allow_extrapolate=allow_extrapolate,
                auto_L=auto_L, custom=custom, mask=mask, progress=progress)
    _models_arg = models            # 未展开/未补 fb 的原始请求（未采样族声明用）
    z = np.asarray(zre, float) + 1j*np.asarray(zim, float)*zim_sign
    f, z = _apply_mask(f, z, mask)
    o = np.argsort(f); f, z = f[o], z[o]
    w = 2*np.pi*f
    # 默认 = bmdrt 同款 K 扫描（V 族：K=1..4 ZARC ± W）；旧模板走 V:legacy
    base = expand_models(models or ['V'])
    # --- 自动 L（对齐 bmdrt 的 detect_L）------------------------------------
    # 没有 L 时，含感抗尾的谱（电池/大电流）会被 Rs 硬吃高频点：实测 2EMC1-1
    # 止步 Rwp 20.6%，同池加上 V-K1-L 后降到 4.6%。但全池常备 L 会让每条谱
    # 固定慢一倍，所以只在 detect_L 命中时补——判据是 bm_real 的那两条
    # （高频 3 点 Im Z>0 过半；或 Lin-KK 自由拟合的 L_fit 在 f_max 处 ωL≥2% |Z|）。
    # 只补「无扩散档」的 -L（V-K*-ZARC-L），不补 -W-L：串联 L 已够吃掉高频，
    # 再叠扩散对 BIC 无益，且候选数从 4 涨到 8。
    auto_L_hit = False
    _auto_L_why = ''
    # 2026-12-21 修混合池盲区：旧条件 `all(m in VK_NO_L for m in base)` 只在
    # 「池里清一色无 L 的 V-K*」时触发；一旦用户勾了 P / NA / ALL 或指纹路由
    # 给出混合短名单，detect_L 永远不跑，含感抗谱就没有 V-K*-L 候选
    # （38 池实测 K1L 谱 32% 落 C 态，加上 -L 后 0.985% A 态）。
    # 改为：池里只要有 V-K* 无 L 成员，且还没有任何带 L 的模型，就允许补。
    if auto_L and base and any(m in VK_NO_L for m in base) and not any(
            MODELS.get(m, {}).get('with_L') for m in base):
        auto_L_hit = _detect_L(f, z)
        if auto_L_hit:
            # P9：8° 不是物理结论，只是候选生成阈值；写明命中的是哪条判据。
            # P3：阈值常量取 fit_route.HF_PHASE_TRIGGER（单一口径，默认 8°）。
            try:
                _np = int(np.sum(z[-3:].imag > 0))
                _k = max(4, int(0.2 * len(f)))
                _hp = float(np.degrees(np.median(np.angle(z[-_k:]))))
                _thr = _hf_trigger()
                if _np >= 2:
                    _auto_L_why = '最高3点 Im>0 过半（%d/3）' % _np
                    if _hp > _thr:
                        _auto_L_why += '且相位 %.1f°>%g°' % (_hp, _thr)
                else:
                    _auto_L_why = ('高频20%%点相位中位 %.1f° > %g°'
                                   % (_hp, _thr))
            except Exception:
                _auto_L_why = '高频判据命中'
            extra = [m + '-L' for m in base
                     if not MODELS.get(m, {}).get('diffusion')
                     and (m + '-L') in MODELS]
            base = list(dict.fromkeys(base + extra))
    fb = _fallback_for(base)
    # bmdrt 口径：候选池全是 V-K* 时回退用 K 最小的那个（V-K1-ZARC），
    # 不再硬指向旧 M3_arc_W
    if fb == FALLBACK and all(m.startswith('V-K') for m in base):
        fb = min(base, key=lambda m: (_k_of(m) or 99, len(m)))
    models = list(dict.fromkeys(base + [fb]))
    style = ('classic' if all(m in V_LEGACY for m in base) and base
             and not any(m.startswith('V-K') for m in base) else 'bmdrt')
    # 按 (扩散档, K) 升序跑：同一扩散档的 K 递增链可以 warm start——
    # 用上一个 K 的解分裂出起点，K≥2 的收敛次数明显下降。
    def _order(m):
        # V-K*-RC（理想 RC 弧）排在同 K 的 ZARC 之后：它只有 3–5 个参数、却在
        # 结构不匹配的谱上永远收敛不到最优（early-stop 不触发，12 个起点各跑到
        # max_nfev），2026-12-12 实测 case27 单谱 5.1 s → 19.6 s，两条 RC 各占 7 s；
        # 而且它们跑在最前面会把 warm start 的最优解带偏，连带 ZARC 也要多迭代。
        return (1 if str(m).endswith('-RC') else 0,
                0 if _k_of(m) is not None else 1,
                str(MODELS.get(m, {}).get('diffusion')),
                _k_of(m) or 0, m)
    seq = sorted(models, key=_order)
    # 起点 seed 必须只由模型本身决定：VX 池里 V 模型的排序位置会被 X 插队改变，
    # 若继续用循环下标当 seed，同一 V 模型在 V-only / VX 里会跑出不同结果，
    # 看起来像「X 注册导致 V 回归」。V 模型按 V-only 的顺序重编号，保持与
    # 历史结果逐位一致；其余模型（X/NA/P）仍用当前池内位置，避免改动旧路径。
    _vseq = sorted([m for m in seq if m in VK_SCAN], key=_order)
    _seed_of = {m: 100 + i for i, m in enumerate(_vseq)}
    if seed_basis:
        # P9 分批早停：seed 按**完整池**的位置算，保证「第一批」拟合与
        # 「整池一次跑」逐位一致（否则 P/NA 模型的随机起点会随池大小变，
        # 早停结果就不是同一个模型了）。整池 seq = sorted(seed_basis, _order)，
        # V 模型按 V 子序列编号（与旧口径一致），其余按整池下标。
        # 2026-12-27（X 接入）：X_* 不占既有模型 seed 编号——先按不含 X 的
        # 池给 V/P/N/T 编号（与 X 接入前逐位相同），X 再按含 X 的完整池位置
        # 取 seed（与 P0 shadow 的 seed_basis=池∪X 口径一致）。
        _bseq_all = sorted([m for m in seed_basis if m in MODELS], key=_order)
        # Stage A shadow（候选池对等，2026-12-27）：V_K2_ZARC_W 作为 X-K2 的
        # V 同构对照加入池时不占既有模型 seed 编号——既有 V/P/N/T 与 X 的
        # seed 一律按「去掉 parity 新增模型」的基池编号（与接入前逐位相同），
        # parity 新增模型单独给 900+ 槽位。默认关闭（BMDRT_POOL_PARITY=0）。
        _parity_new = ()
        try:
            from fit_route import pool_parity_enabled, V_PARITY_POOL
            if pool_parity_enabled():
                _parity_new = tuple(m for m in V_PARITY_POOL
                                    if m in _bseq_all)
        except Exception:
            _parity_new = ()
        _bseq_base = [m for m in _bseq_all if m not in _parity_new]
        _bseq = [m for m in _bseq_base if not str(m).startswith('X-')]
        _bv = [m for m in _bseq if m in VK_SCAN]
        _seed_of = {m: 100 + i for i, m in enumerate(_bv)}
        for _i, _m in enumerate(_bseq):
            if _m not in _seed_of:
                _seed_of[_m] = 100 + _i
        for _i, _m in enumerate(_bseq_base):
            if str(_m).startswith('X-') and _m not in _seed_of:
                _seed_of[_m] = 100 + _i
        for _m in _parity_new:
            if _m not in _seed_of:
                _seed_of[_m] = 900 + _bseq_all.index(_m)
    # Q5：seed 按模型身份定址（BMDRT_SEED_MODE=model，默认）——同一模型在
    # prod / oracle / sched 任何池里拿到同一 seed，拟合与池成员无关；置
    # BMDRT_SEED_MODE=position 可回退到上面的历史「按池内位置」编号。
    if seed_mode() == 'model':
        _seed_of = {m: model_seed(m) for m in seq}
    _nseq = max(len(seq), 1)       # 谱内进度的分母（候选总数，剪枝前）
    _nskip = 0                     # 已被剪枝跳过、不会真跑的候选数
    fits = {}
    warm = {}                      # diff 档 → (model, p)，供下一 K 分裂
    # C4 剪枝：同一扩散档内 K 递增，参数的相关系数只会更高。某个 K 的
    # max_corr 已达「完全共线」阈值时，更大的 K 不可能回到可辨识区，
    # 直接跳过——省掉最贵的那几个 K4（14 参数）。
    # 阈值取 PRUNE_CORR=0.9995（Q13 落默认）：实测各电位 K=2/3 的 max_corr 一旦破 0.9995，
    # 同档更大的 K 必然 ≥0.999（1.0V 0.9959→0.99995、1.1V 0.99996→0.99995、
    # 1.2V 0.99991→0.99991）。注意这里和硬门的 0.99 不是同一个数：剪枝是
    # 「连跑都不必跑」，硬门是「跑了也不采纳」，前者更保守。
    # P43（2027-01-02）候选级剪枝审查：210 条谱反事实显示真实谱 K2 触发 24/24 被剪候选
    # 自身也共线（主表 16/16），但合成高噪声谱仅约一半；49 个「候选级放行」候选全部
    # 硬门失败、0 个改变 chosen、2 条谱状态降档 → 结论不替换模型级触发（见 P43 报告）。
    skip_after = {}                # diff 档 → (触发 K, max_corr, 触发模型名)
    prune_notes = []

    def _prune_group(_m):
        """X 的剪枝键 = (X, topology, diffusion)，其余模型沿用旧的全局口径。"""
        _md = MODELS.get(_m) or {}
        if _md.get('family') == 'X':
            return ('X', str(_md.get('topology')), str(_md.get('diffusion')))
        return None

    x_pool = any(_prune_group(_m) is not None for _m in seq)
    skip_after_x = {}              # X 分组 → (触发 K, max_corr, 触发模型名)
    skip_k_after_x = {}            # X 分组 → 该组要跳过的最大 K
    look_note_x = {}               # X 分组 → 对应的前瞻说明
    # DRT 引导：峰表算一次，所有 V-K* 模型共用（面板同款 Gaussian-RBF DRT）
    peaks = None
    if any(m.startswith('V-K') for m in seq) or any(
            _drt_p_layout(m) for m in seq):
        # V-K* 用 (R,Q,n) 布局的 DRT 起点；P 弧内 L 模型（Q,n,R + L1）另走
        # _drt_p0_p，需要同一份峰表，纯 P 池也要算一次
        peaks = _drt_peaks(f, z)
    # DRT 成功时省掉一部分随机起点——好初值在手，盲目撒点收益很低。
    # 实测 1 个 DRT 起点即可达盲扫最优，这里留 4–8 个兜底。
    ns_use = n_starts if n_starts not in (0, '') else None   # 0/'' 统一按"自动"
    if ns_use is None and peaks:
        ns_use = 'drt'
    # BIC 前瞻剪枝：见 _lookahead_stop 注释。当一个 K 档的变体全部跑完时判一次，
    # 结论存 skip_k_after —— 该值以上的 K 档不再拟合（仍写进 fits，标 skipped）。
    skip_k_after = None
    look_note = ''
    # P9 调度计数：真实拟合次数 / 缓存命中 / 复用（prefit）/ 跳过（剪枝）
    import time as _time
    _t_loop0 = _time.time()
    _cnt = dict(actual=0, cache=0, reuse=0, skipped=0)
    n_pts = 2*len(f)                 # BIC 的 n（实部、虚部各 len(f) 个残差）
    _k_left = {}                     # K 档 → 还没跑的变体数（非 X，旧口径）
    _k_left_x = {}                   # (X 分组, K) → 还没跑的变体数
    for _m in seq:
        _k = _k_of(_m)
        if _k is None:
            continue
        _g = _prune_group(_m)
        if _g is not None:
            _lk = (_g, _k)
            _k_left_x[_lk] = _k_left_x.get(_lk, 0) + 1
        else:
            _k_left[_k] = _k_left.get(_k, 0) + 1
    for i, m in enumerate(seq):
        p0x = []
        md = MODELS.get(m, {})
        key = str(md.get('diffusion'))
        kk = _k_of(m) or 0
        _grp = _prune_group(m)
        _pkey = _grp if _grp is not None else key
        _lk = (_grp, kk) if _grp is not None else kk
        _tag = (f'{_grp[1]}·{key}' if _grp is not None
                else (key if key != 'None' else '无扩散'))
        # --- BIC 前瞻拦截：更高 K 已判「数学上追不上」（见 _lookahead_stop） ---
        _skip_k = (skip_k_after_x.get(_grp) if _grp is not None
                   else skip_k_after)
        if _skip_k is not None and kk > _skip_k:
            fits[m] = dict(model=m, params={}, p=None, rmse=np.inf, bic=np.inf,
                           zmodel=None, rwp=np.inf, rwp_w=np.inf, acf=np.nan,
                           frac_best=1.0, max_corr=np.nan, q_bound=False,
                           rs_at_lo=False, skipped=True,
                           skip_reason=('BIC 前瞻剪枝：%s，K%d 不再拟合'
                                        % (look_note_x.get(_grp, look_note)
                                           if _grp is not None else look_note,
                                           kk)))
            prune_notes.append(f'K{kk}（{_tag}·前瞻）')
            _nskip += 1
            _cnt['skipped'] += 1
            continue
        # --- C4 剪枝拦截：本档更大的 K 已判不可辨识 ---
        _sa = skip_after_x if _grp is not None else skip_after
        if _c4_skip_hit(kk, _pkey, _sa, _prune_strict()):
            tK, tcorr, tsrc = _sa[_pkey]
            fits[m] = dict(model=m, params={}, p=None, rmse=np.inf, bic=np.inf,
                           zmodel=None, rwp=np.inf, rwp_w=np.inf, acf=np.nan,
                           frac_best=1.0, max_corr=np.nan, q_bound=False,
                           rs_at_lo=False, skipped=True,
                           skip_reason=('C4 剪枝：%s 的 max_corr=%.4f≥%g 已共线，'
                                        'K%d 不再单独拟合' % (tsrc, tcorr,
                                                             _prune_corr(), kk)))
            prune_notes.append(f'K{kk}（{_tag}）')
            _nskip += 1
            _cnt['skipped'] += 1
            continue
        _p_struct = False
        if peaks:
            dp = _drt_p0(m, f, z, peaks)
            if dp is not None:
                p0x.append(dp)
            else:
                dps = _drt_p0_p(m, f, z, peaks)
                if dps:
                    p0x.extend(dps)
                    _p_struct = True
        if _pkey in warm:
            src, psrc = warm[_pkey]
            sp = _warm_split(src, m, psrc)
            if sp is not None:
                p0x.append(sp)
                p0x.append(sp * np.exp(0.25))          # 轻微扰动版
        nsi = ns_use
        if nsi == 'drt':
            # 「DRT 好初值在手，盲目撒点收益低」这条只对拿到 DRT 起点的候选成立。
            # n/a 与 P 族拿不到（_drt_p0 的三元组校验会拒掉），不能跟着打折——
            # 否则它们既没初值又少起点，实测直接落到坏局部极小。
            # P 弧内 L 的结构化起点（4 个 L 尺度）按全自动起点数给预算：
            # 前 4 个一致时早停照常生效，不一致时还有 base/随机起点兜底；
            # 不能按「有初值就减 4」把 n_tot 压到 4——那样结构化假设不成立时
            # 连兜底随机起点都没有。
            nsi = (_auto_starts(md.get('nparam', 6))
                   if _p_struct
                   else int(max(4, _auto_starts(md.get('nparam', 6)) - 4))
                   if p0x else _auto_starts(md.get('nparam', 6)))
        # 子进度：把「第 i 个候选 × 起点比例」折算成谱内 0–1 比例。
        # 用默认参数把 i/_m 绑住，避免闭包在循环里被后续迭代改写；_nskip 故意
        # 不绑——它要在运行时读最新值：剪枝越多，真正要跑的候选越少，分母跟着
        # 缩小，进度才不会跑完 3 个候选就停在 30% 然后一步跳到 100%。
        # 上限压到 0.95，给 decide / 协方差 / DE 复核留出尾巴。
        _cb = None
        if progress is not None:
            def _cb(k, kt, _i=i, _m=m):
                try:
                    left = max(_nseq - _nskip, 1)
                    frac = ((_i - _nskip) + (k/kt if kt else 0.0))/left
                    progress(min(max(frac, 0.0), 0.95), _m, k, kt)
                except Exception:
                    pass
        try:
            _pre = (prefit or {}).get(m) if prefit else None
            if isinstance(_pre, dict) and (
                    _pre.get('zmodel') is not None or _pre.get('skipped')):
                import copy as _copy
                fits[m] = _copy.deepcopy(_pre)
                fits[m]['prefit'] = True
                _cnt['reuse'] += 1
            else:
                fits[m] = fit_one_cached(w, z, m, n_starts=nsi,
                                         seed=_seed_of.get(m, 100+i),
                                         p0_extra=p0x, progress=_cb)
                if fits[m].get('cache_hit'):
                    _cnt['cache'] += 1
                else:
                    _cnt['actual'] += 1
            if m == 'CUSTOM' and custom:
                # 自定义电路串必须随结果落盘：circuit_draw 靠 params['spec']
                # 走通用画法；没有它 CUSTOM 会被当成「1 个弧 + W」硬画，
                # 并联支路里的 R+CPE/W 整个画错。
                fits[m]['params']['spec'] = str(custom).strip()
            if fits[m].get('p') is not None:
                warm[_pkey] = (m, fits[m]['p'])
                # 本档 K 已完全共线 → 更大的 K 直接剪掉（见 skip_after 注释）
                mc = fits[m].get('max_corr', np.nan)
                _sa2 = skip_after_x if _grp is not None else skip_after
                if (kk >= 2 and _pkey not in _sa2
                        and np.isfinite(mc) and mc >= _prune_corr()):
                    _sa2[_pkey] = (kk, float(mc), m)
        except Exception as e:
            fits[m] = dict(model=m, params={}, p=None, rmse=np.inf, bic=np.inf,
                           zmodel=None, rwp=np.inf, rwp_w=np.inf, acf=np.nan,
                           frac_best=0.0, max_corr=np.nan, q_bound=False,
                           error=f'{type(e).__name__}: {str(e)[:80]}')
        # --- BIC 前瞻：本档最后一个变体跑完时判一次 ---
        # X 按 (topology, diffusion, K) 分组判，不能用别的拓扑或 V 的 K 档
        # 来决定 X 某档要不要剪；非 X 保留原来的全局口径，避免 V 回归。
        if kk:
            if _grp is not None:
                _k_left_x[_lk] = _k_left_x.get(_lk, 1) - 1
                if _k_left_x[_lk] <= 0 and _grp not in skip_k_after_x:
                    _sub = {mm: ff for mm, ff in fits.items()
                            if _prune_group(mm) == _grp}
                    _sk, _nt = _lookahead_stop(_sub, n_pts, peaks)
                    if _sk is not None:
                        skip_k_after_x[_grp] = _sk
                        look_note_x[_grp] = _nt
            else:
                _k_left[kk] = _k_left.get(kk, 1) - 1
                if _k_left[kk] <= 0 and skip_k_after is None:
                    _sk, _nt = _lookahead_stop(fits, n_pts, peaks)
                    if _sk is not None:
                        skip_k_after = _sk
                        look_note = _nt
    for r in fits.values():
        zm = r.get('zmodel')
        if zm is not None:
            r['rwp'], r['rwp_w'], r['acf'] = _resid_quality(zm, z)
            r['band'] = _band_resid(f, zm, z)
    # 2026-12-11：争议谱 DE 复核（见 _de_check_top 注释）。只在 BIC top2
    # 打平时触发，替换后重算 BIC/Rwp/band，并记录 de_checked 标记。
    try:
        _de_check_top(f, fits, w, z)
        # 复核可能改了 top 候选，重跑一次 rwp/band（_de_check_top 内已重算
        # 被替换项，这里兜底所有未触发 DE 的候选）
        for r in fits.values():
            zm = r.get('zmodel')
            if zm is not None and not r.get('de_checked'):
                r['rwp'], r['rwp_w'], r['acf'] = _resid_quality(zm, z)
                r['band'] = _band_resid(f, zm, z)
    except Exception:
        pass
    f_peak = float(f[np.argmax(-z.imag)])
    dec = decide(fits, z, f_peak=f_peak, fallback=fb, f=f,
                 allow_extrapolate=allow_extrapolate,
                 style=style) if auto else dict(
        chosen=models[0], reason='用户指定', winner=models[0], dbic=np.nan,
        keep=[models[0]], ranking=[], style=style)
    # Q8：review_required 硬门定向复核与 best_fit/best_admissible/review_candidate 三态
    if auto and _gate_review_enabled():
        try:
            fits, dec = _run_gate_review(
                f, fits, w, z, dec, f_peak=f_peak, fallback=fb,
                allow_extrapolate=allow_extrapolate, style=style)
        except Exception:
            pass                        # 复核异常不阻断主判决
    # 降维新插入的候选由 _validate_and_complete_rwp 补了 rwp/rwp_w/acf，
    # 但不含 band；在这里按同一口径补齐（已有 band 的不重算）。
    for r in fits.values():
        if r.get('band') is None and r.get('zmodel') is not None:
            try:
                r['band'] = _band_resid(f, r['zmodel'], z)
            except Exception:
                pass
    chosen = dec['chosen']
    if any(r.get('de_checked') for r in fits.values()):
        dec['de_checked'] = True
        if dec.get('reason'):
            dec['reason'] += '；争议谱已做 DE 全局复核'
    if auto_L_hit:
        dec['auto_L'] = True
        if _p9_enabled_pipeline():
            dec['auto_L_why'] = _auto_L_why
            if dec.get('reason'):
                dec['reason'] += ('；auto_L：%s → 候选已补 V-K*-L（由拟合裁决，'
                                  '8° 非物理结论）' % (_auto_L_why or '高频判据命中'))
        elif dec.get('reason'):
            # 回滚：与 8400856 的旧文案一致
            dec['reason'] += '；detect_L 判含感抗，候选已补 V-K*-L'
    # P9：Lin-KK 只作诊断记录（不参与补 L 决策）；仅当本次真的判过 L 时记。
    # 回滚（BMDRT_ROUTE_P9=0）不写 kk_diag（旧版没有该字段）。
    if _p9_enabled_pipeline() and auto_L and base and any(
            m in VK_NO_L for m in base):
        _kd = _kk_diag(f, z)
        if _kd is not None:
            dec['kk_diag'] = _kd
    if prune_notes and dec.get('reason'):
        # 让结果表的 reason 列能看出「哪些 K 是被剪掉的」而不是「没跑」
        dec['reason'] += '；C4 剪枝跳过 ' + '、'.join(prune_notes)
        # 扩散顶替弧的告警（2026-12-09，probe_usurp.py 证实）：
        # 真值 K3、τ 间距 0.7–1.0 dec 时，K2 的参数相关会触发 C4 剪枝，
        # 更高 K 的「无扩散」档没机会参赛，K2+W 常以 BIC 最优胜出——
        # 此时 W 顶替了被剪掉的第三个弧，不是真扩散。只告警不改判型。
        _ch_k = _k_of(dec.get('chosen') or '')
        _ch_d = MODELS.get(dec.get('chosen'), {}).get('diffusion')
        if _ch_k and _ch_d and any(f'K{_ch_k+1}' in s for s in prune_notes):
            dec['reason'] += ('；注意：采纳的是 K%d+扩散而 K%d 被剪枝，'
                              '扩散可能顶替一个未被拟合的弧（参数不可信）'
                              % (_ch_k, _ch_k + 1))
    if look_note and dec.get('reason'):
        # 前瞻剪枝的口径单独说一句：它是「按 BIC 打平线算出来的」，不是经验阈值
        dec['reason'] += '；' + look_note
    # P2：把判决结果回填到每个候选的权威元数据；下游只读 result_meta。
    for _nm, _r in fits.items():
        if isinstance(_r.get('result_meta'), dict):
            _r['result_meta']['decision'] = dict(
                chosen=dec.get('chosen'), winner=dec.get('winner'),
                adopt=bool(dec.get('adopt')),
                keep=_nm in set(dec.get('keep') or []),
                gates=(dec.get('gates') or {}).get(_nm))
    _chosen_md = MODELS.get(chosen) or {}
    # ns_use 可能是 'drt' 哨兵（自动起点 + DRT 好初值时按候选解析起点数），
    # 不是整数；不能原样塞进 fitting_config.n_starts（int('drt') 会炸）。
    # 真实起点数记在各候选 result_meta.fitting_config.n_starts，这里记 0。
    _top_ns = int(ns_use) if isinstance(ns_use, (int, float)) else 0
    top_meta = _result_meta(str(chosen or ''), _chosen_md,
                            n_starts=_top_ns, decision=dec)
    # 顶层 convergence 继承 chosen 候选的 convergence：顶层与候选级必须
    # 一致，下游（导出/面板）读顶层元数据时不再另算收敛状态。
    _ch_fit = fits.get(chosen) or {}
    _ch_meta = _ch_fit.get('result_meta') or {}
    top_meta['convergence'] = _ch_meta.get('convergence')
    # 缓存溯源（task 5）：本候选是真实计算还是进程内/磁盘缓存复用，键一并带上
    if isinstance(_ch_meta.get('cache'), dict):
        top_meta['cache'] = dict(_ch_meta['cache'])
    # 起点 seed 口径（Q5）：model = 按模型身份定址；position = 历史按池内位置
    top_meta['seed_mode'] = seed_mode()
    # 收尾报 1.0：最后一条谱跑完时前端拿到的 sub 是 1，紧接着 done 自增、
    # sub 归零，总进度 (done+sub)/total 才不会往回跳一格。
    if progress is not None:
        try:
            progress(1.0, '', 0, 0)
        except Exception:
            pass
    return dict(f=f, z=z, fits=fits, dec=_attach_state(dec, _models_arg, f=f, z=z),
                chosen=chosen,
                result_meta=top_meta,
                fit_counts=dict(_cnt, secs=round(_time.time() - _t_loop0, 2),
                                pool_n=len(models)),
                Rs_hf=float(np.median(z.real[-3:])),
                Rpol=float(z.real[0]-np.median(z.real[-3:])),
                f_peak=float(f[np.argmax(-z.imag)]))


def _gate_review_enabled():
    try:
        from fit_decide import gate_review_enabled
        return bool(gate_review_enabled())
    except Exception:
        return False


def _run_gate_review(f, fits, w, z, dec, f_peak=None, fallback=None,
                     allow_extrapolate=False, style='bmdrt'):
    """Q8：review_required 硬门定向复核（加起点 + 以原最优解作精修初值）。

    原则（专家评审 Q8）：
      · 只复核「可复核硬门」（多起点不稳 / 优化未收敛 / 电阻相对标准误超限）
        且 BIC 比当前 BIC 最优可采纳模型好 ≥6（或 rwp_w 相对低 ≥3%）的候选；
      · 结构性/物理硬门（贴界、Rs 偏差、τ 重合、弧尾外推、扩散顶替、剪枝跳过）
        不参与复核，也绝不放宽任何硬门阈值；
      · 复核后由 candidate_gate 按同一硬门重判：全部硬门通过才替换 fits[m]
        （标记 gate_reviewed=True）并重跑 decide；仍未通过则保留原拟合与
        原剔除结论，仅把复核证据写进 fits[m]['gate_review'] 与 dec['gate_review']；
      · 已复核模型带 gate_review 记录，跨批次 prefit 复用时不会重复复核；
      · 无论本轮有没有触发复核，都在 dec['gate_review'] 写出三态诊断：
        best_fit（全池 BIC 最优，不论硬门）/ best_admissible（BIC 最优可采纳）/
        review_candidate（首个复核对象，无则 None）+ chosen。
    """
    import time as _t
    from fit_decide import (
        GATE_REVIEW_MAX_STARTS, GATE_REVIEW_MIN_STARTS, GATE_REVIEW_POLICY,
        _rs_ref_bad, _usurp_diagnose, build_gate_review_summary,
        candidate_gate, decide as _decide, gate_review_select,
        window_gate_shadow_enabled,
    )
    t_all = _t.time()
    fits = dict(fits)
    sel = gate_review_select(fits, dec)
    cands = sel.get('candidates') or []
    if not cands:
        summary = build_gate_review_summary(fits, dec, wall_s=0.0, new_models=[])
        dec['gate_review'] = summary
        return fits, dec

    f_lo = float(np.min(f)) if f is not None else None
    f_hi = float(np.max(f)) if f is not None else None
    rs_hf = float(np.median(z.real[-3:]))
    arc_closed = (f_peak is None) or (f_peak > 0.15)
    ctx = dict(rs_hf=rs_hf, rs_ref_bad=_rs_ref_bad(z, f),
               usurp=(_usurp_diagnose(fits) if arc_closed else {}),
               f_lo=f_lo, f_hi=f_hi, f=f, z=z, arc_closed=arc_closed,
               allow_extrapolate=allow_extrapolate,
               win_shadow=window_gate_shadow_enabled())

    new_models, rescued_now, failed_now = [], [], []
    for c in cands:
        m = c['model']
        r0 = fits.get(m) or {}
        if r0.get('p') is None:
            continue
        new_models.append(m)
        t0 = _t.time()
        n0 = (r0.get('opt') or {}).get('n_starts') or (
            r0.get('opt') or {}).get('n_starts_planned') or 8
        try:
            n0 = int(n0)
        except (TypeError, ValueError):
            n0 = 8
        n_rev = int(min(GATE_REVIEW_MAX_STARTS,
                        max(GATE_REVIEW_MIN_STARTS, 2 * max(n0, 1))))
        try:
            r2 = fit_one_cached(
                w, z, m, n_starts=n_rev, seed=model_seed(m) + 200000,
                diag=True, p0_extra=[list(np.asarray(r0['p'], float))])
            zm2 = r2.get('zmodel')
            if zm2 is not None:
                r2['rwp'], r2['rwp_w'], r2['acf'] = _resid_quality(zm2, z)
                r2['band'] = _band_resid(f, zm2, z)
            if m == 'CUSTOM' and (r0.get('params') or {}).get('spec'):
                r2.setdefault('params', {})['spec'] = r0['params']['spec']
            g2 = candidate_gate(m, r2, ctx)
            after = dict(
                model=m,
                bic=(round(float(r2['bic']), 3)
                     if r2.get('bic') is not None and np.isfinite(r2['bic']) else None),
                rwp_w=(round(float(r2['rwp_w']), 4)
                       if r2.get('rwp_w') is not None and np.isfinite(r2['rwp_w']) else None),
                hard=[str(x) for x in (g2.get('hard') or [])],
                frac_best=r2.get('frac_best'),
                rel_se={k: round(float(v), 4)
                        for k, v in (r2.get('rel_se') or {}).items()
                        if str(k).startswith('R') and v is not None
                        and np.isfinite(v)},
            )
            ok = not g2.get('hard')
            rec = dict(
                model=m, policy=GATE_REVIEW_POLICY,
                outcome=('rescued' if ok else 'still_rejected'),
                triggers=list(c.get('triggers') or []),
                dbic_gain=c.get('dbic_gain'), rwp_gain_pct=c.get('rwp_gain_pct'),
                ref_model=sel.get('reference_model'),
                before=c.get('before'), after=after,
                n_starts=int((r2.get('opt') or {}).get('n_starts') or n_rev),
                n_starts_planned=n_rev,
                p0_refine=1, cache_hit=bool(r2.get('cache_hit')),
                wall_s=round(_t.time() - t0, 3),
            )
            if ok:
                r2['gate_reviewed'] = True
                r2['gate_review'] = rec
                fits[m] = r2
                rescued_now.append(m)
            else:
                r0['gate_review'] = rec
                fits[m] = r0
                failed_now.append(m)
        except Exception as e:
            r0['gate_review'] = dict(
                model=m, policy=GATE_REVIEW_POLICY, outcome='error',
                error='%s: %s' % (type(e).__name__, str(e)[:120]),
                before=c.get('before'), after=None,
                wall_s=round(_t.time() - t0, 3))
            fits[m] = r0
            failed_now.append(m)

    if rescued_now:
        dec = _decide(fits, z, f_peak=f_peak, fallback=fallback, f=f,
                      allow_extrapolate=allow_extrapolate, style=style)
    summary = build_gate_review_summary(
        fits, dec, wall_s=round(_t.time() - t_all, 3), new_models=new_models)
    dec['gate_review'] = summary
    if dec.get('reason'):
        notes = []
        if rescued_now:
            notes.append('加起点复核后通过全部硬门：' + '、'.join(rescued_now[:3]))
        if failed_now:
            notes.append('复核后仍未过 %d 个候选的硬门（维持剔除）' % len(failed_now))
        if notes:
            dec['reason'] = dec['reason'] + '；硬门复核（' + '；'.join(notes) + '）'
    return fits, dec


def _p9_enabled_pipeline():
    """回滚开关（与 fit_route._p9_enabled 同口径：BMDRT_ROUTE_P9=0 关）。"""
    import os as _os
    return _os.environ.get('BMDRT_ROUTE_P9', '1') != '0'


def _hf_trigger():
    """串联 L 相位判据阈值（单一口径：fit_route.HF_PHASE_TRIGGER，P3）。"""
    try:
        import fit_route
        return float(getattr(fit_route, 'HF_PHASE_TRIGGER', 8.0))
    except Exception:
        return 8.0


def _detect_L_legacy(f, z):
    """旧版（8400856，fingerprint_v3）补 L 判据：bm_real.detect_L → Lin-KK 回退。

    仅回滚时使用（BMDRT_ROUTE_P9=0）。独立版无 bmdrt 的 bm_real（父目录有
    bm_real.py 但依赖完整 bmdrt 环境，这里保持与旧版完全相同的 try/except
    语义：导入失败就落到 Lin-KK 回退）。判据：
      1) 最高 3 个频点里 Im Z>0 过半；
      2) Lin-KK 自由拟合 L_fit 在 f_max 处 ωL ≥ 2%·|Z(f_max)|。
    """
    f = np.asarray(f, float)
    z = np.asarray(z, complex)
    if f.size < 3:
        return False
    # LS-only 构建没有可导入的 bm_real（原 _ensure_bmd_root 已随贝叶斯段
    # 移除）；保留 try 只为与旧回滚口径逐条对齐：导入失败即落到 Lin-KK。
    try:
        import bm_real
        return bool(bm_real.detect_L(f, z))
    except Exception:
        pass
    try:
        o = np.argsort(f)
        f, z = f[o], z[o]
        if int(np.sum(z[-3:].imag > 0)) >= 2:
            return True
        import ls_kk
        g = ls_kk.lin_kk(f, z)
        lf = (g or {}).get('L_fit')
        if lf is None or not np.isfinite(lf) or lf <= 0:
            return False
        return bool(2 * np.pi * float(f[-1]) * float(lf) >= 0.02 * abs(z[-1]))
    except Exception:
        return False


def _detect_L(f, z):
    """要不要补串联 L 候选（P9 P0-3：只做候选生成，不做物理结论）。

    判据（两条并列，任一命中即给 -L 候选，最终由拟合证据裁决）：
      1) 最高 3 个频点里 Im Z>0 过半（高频感抗的物理符号判据）；
      2) 高频 20% 点相位中位 > 8°（`hf_phase`，与指纹路由同口径；
         阈值取 `fit_route.HF_PHASE_TRIGGER`，P3 扫描 6/8/10/12° 后仍冻结 8°）。
    不再做的事（2026-12-21 P9 改造）：
      - 删 `import bm_real` 分支（独立版无 bmdrt 的 bm_real，此前恒失败）；
      - 删 Lin-KK 自由拟合 `L_fit ≥ 2%·|Z|` 的**回退触发**：该口径在 140
        合成里给 31 条非感抗谱误补 -L（85 个多余拟合、选中 -L 为 0），
        真实 22 条中 MoO3-环氧化-0.7V（hf_phase −4.1°）也被误判。
      - 8° 不是物理结论，只是候选生成阈值；Lin-KK 结果只写诊断
        `dec['kk_diag']`，不参与补 L 决策。
    回滚：`BMDRT_ROUTE_P9=0` → 走 `_detect_L_legacy`（旧 bm_real/Lin-KK 口径），
    与 fit_route 的其他回滚分支同一开关，保证旧版候选池可完整恢复。
    """
    if not _p9_enabled_pipeline():
        return _detect_L_legacy(f, z)
    f = np.asarray(f, float)
    z = np.asarray(z, complex)
    if f.size < 3:
        return False
    try:
        o = np.argsort(f)
        f, z = f[o], z[o]
        n = f.size
        if int(np.sum(z[-3:].imag > 0)) >= 2:
            return True
        khf = max(4, int(0.2 * n))
        hp = float(np.degrees(np.median(np.angle(z[-khf:]))))
        return bool(hp > _hf_trigger())
    except Exception:
        return False


def _kk_diag(f, z):
    """Lin-KK 自由拟合诊断（只读，供 dec['kk_diag']，不参与任何判决）。

    返回 None（不可用）或 dict(L_fit, C_fit, omegaL_over_Zmax, note)。
    """
    try:
        import ls_kk
        f = np.asarray(f, float)
        z = np.asarray(z, complex)
        o = np.argsort(f)
        f, z = f[o], z[o]
        g = ls_kk.lin_kk(f, z) or {}
        lf = g.get('L_fit')
        cf = g.get('C_fit')
        ratio = None
        if lf is not None and np.isfinite(lf):
            ratio = float(2 * np.pi * float(f[-1]) * float(lf)
                          / max(abs(z[-1]), 1e-300))
        note = ('Lin-KK 仅作诊断：L_fit 回退触发已移除（P9）；'
                '补 L 由最高3点 Im>0 过半 / 高频相位 >%g° 决定，'
                '%g° 不是物理结论' % (_hf_trigger(), _hf_trigger()))
        return dict(L_fit=(float(lf) if lf is not None
                           and np.isfinite(lf) else None),
                    C_fit=(float(cf) if cf is not None
                           and np.isfinite(cf) else None),
                    omegaL_over_Zmax=(round(ratio, 5) if ratio is not None
                                      else None),
                    note=note)
    except Exception:
        return None



def _resolve_include_L(f, z, cfg):
    """include_L='auto' 时调用 bmdrt 的 bm_real.detect_L 自动判 L。"""
    v = cfg.get('include_L', 'auto')
    if v in ('auto', '', None):
        return _detect_L(f, z), 'detect_L'
    return bool(v), 'manual'

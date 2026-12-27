# -*- coding: utf-8 -*-
"""拟合流水线：fit_spectrum 最小二乘入口、贝叶斯 NUTS 入口与 bmdrt 全自动入口。

从 fit_engine.py 拆出（P1-3）。依赖 fit_models / fit_core / fit_decide；
不反向 import fit_engine。
"""
from __future__ import annotations

import os
import threading

import numpy as np

from fit_models import (
    FALLBACK, MODELS, NA_ALL, PRUNE_CORR, VK_NO_L, VK_SCAN, V_LEGACY,
    _T18, _T18_NUTS_NOTE, _auto_starts, _diff_label, _fallback_for,
    _gate_attribution, _k_of, _na_failure_note, _row_verdict,
    detect_spectrum_family, expand_models, gate_candidate_rows,
    n_free_params, name_family, unsampled_families,
)
from fit_core import _lookahead_stop, _result_meta, fit_one
from fit_cache import fit_one_cached
from fit_decide import (
    _acf_note, _apply_mask, _band_resid, _de_check_top, _drt_p0,
    _drt_p0_p, _drt_p_layout, _drt_peaks, _resid_quality, _warm_split,
    decide, result_state,
)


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

    engine='ls' → 本文件的加权最小二乘；'bayes' → bmdrt NUTS 后验（见下）。
    `custom`：自定义电路串。最小二乘走 MODELS['CUSTOM']（由调用方注册），
      贝叶斯走 `bm_top.fit_topo`（任意 spec），此时忽略 models。
    `mask`：坏点下标（导入序，0 基），这些点不进目标函数、不进 Rwp。
    auto_L=True：候选池含无 L 的 V-K* 时，按高频相位/最高3点 Im>0 判感抗
    （P9：移除 Lin-KK 回退触发，见 `_detect_L`），命中才补 V-K*-L 候选。
    `progress(frac, model, k, kt)`：谱内进度回调。frac 是本条谱的完成比例
      （0–1），model/k/kt 是当前模型名与已跑/计划起点数。候选池会被 C4 剪枝
      和 BIC 前瞻动态缩短，所以 frac 的分母取「排好序的候选总数」；剪枝掉的
      候选不跑，frac 会跳一格，这是对的——它确实没花时间。
      贝叶斯/bmdrt 全自动档没有起点循环可挂，不转发（前端退回按时间兜底）。
    `prefit`：已拟合过的 {模型: 拟合结果}（首轮/第一批的结果）。P9 二档分批
      早停用它把「已跑候选」原样并入，不重复拟合（结果逐位一致）；同时经
      `fit_cache.fit_one_cached` 走统一缓存，同谱同配置不重复计算。
    """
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
                zim_sign=zim_sign, f_phase_deg=f_phase_deg, engine=engine,
                bayes=bayes, allow_extrapolate=allow_extrapolate,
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
                zim_sign=zim_sign, f_phase_deg=f_phase_deg, engine=engine,
                bayes=bayes, allow_extrapolate=allow_extrapolate,
                auto_L=auto_L, custom=custom, mask=mask, progress=progress)
    _models_arg = models            # 未展开/未补 fb 的原始请求（未采样族声明用）
    if engine == 'bayes':
        return fit_spectrum_bayes(f, zre, zim, models=models,
                                  zim_sign=zim_sign, cfg=bayes or {},
                                  custom=custom, mask=mask)
    if engine == 'bmdrt_auto':
        return fit_spectrum_bmdrt_auto(f, zre, zim, models=models,
                                       zim_sign=zim_sign, cfg=bayes or {},
                                       mask=mask)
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
    _nseq = max(len(seq), 1)       # 谱内进度的分母（候选总数，剪枝前）
    _nskip = 0                     # 已被剪枝跳过、不会真跑的候选数
    fits = {}
    warm = {}                      # diff 档 → (model, p)，供下一 K 分裂
    # C4 剪枝：同一扩散档内 K 递增，参数的相关系数只会更高。某个 K 的
    # max_corr 已达「完全共线」阈值时，更大的 K 不可能回到可辨识区，
    # 直接跳过——省掉最贵的那几个 K4（14 参数）。
    # 阈值取 PRUNE_CORR=0.995：实测各电位 K=2/3 的 max_corr 一旦破 0.995，
    # 同档更大的 K 必然 ≥0.999（1.0V 0.9959→0.99995、1.1V 0.99996→0.99995、
    # 1.2V 0.99991→0.99991）。注意这里和硬门的 0.99 不是同一个数：剪枝是
    # 「连跑都不必跑」，硬门是「跑了也不采纳」，前者更保守。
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
        if kk >= 2 and _pkey in _sa:
            tK, tcorr, tsrc = _sa[_pkey]
            fits[m] = dict(model=m, params={}, p=None, rmse=np.inf, bic=np.inf,
                           zmodel=None, rwp=np.inf, rwp_w=np.inf, acf=np.nan,
                           frac_best=1.0, max_corr=np.nan, q_bound=False,
                           rs_at_lo=False, skipped=True,
                           skip_reason=('C4 剪枝：%s 的 max_corr=%.4f≥%.3f 已共线，'
                                        'K%d 不再单独拟合' % (tsrc, tcorr,
                                                             PRUNE_CORR, kk)))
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
                        and np.isfinite(mc) and mc >= PRUNE_CORR):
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


# ---------------------------------------------------------------------------
# 贝叶斯引擎：直接调用 bmdrt 的 NUTS（只读，不修改 bm_*.py）
#   n/a 族 → bm_top.fit_adr / fit_top；V 族 → bm_core.fit（K 分量 voigt）
# 后验曲线按样本逐条算 Z 再取中位，不用“中位参数拼一条曲线”。
# ---------------------------------------------------------------------------
def _ensure_bmd_root():
    """贝叶斯路径要只读调用 bmdrt 的 bm_top/bm_core（不改任何 bm_*.py）。"""
    import sys
    from pathlib import Path
    root = str(Path(__file__).resolve().parent.parent)
    if root not in sys.path:
        sys.path.insert(0, root)


# ---------------------------------------------------------------------------
# 扩散命名：面板与 bmdrt 内核**同名不同物**，必须显式翻译
#   面板（impedance.py / Bisquert 口径）：
#       W  = 半无限      Z = A_W (jω)^(-1/2)
#       Ws = 有限长透射  Z = R_W tanh(√(jωτ_D))/√(jωτ_D)
#       Wo = 有限长阻挡  Z = R_W coth(√(jωτ_D))/√(jωτ_D)
#   bmdrt（bm_core.make_model / bm_top）：
#       "Winf"   = 半无限（调 bm_diff.j_z_winf）——旧名 "Ws"，2026-12 起统一，
#                  与 impedance.py / bm_topo 的 Ws（透射）不再撞名
#       "Wo"     = 有限长阻挡（j_z_wopen）
#       "Wshort" = 有限长透射（j_z_wshort）
# 所以面板 W → bmdrt Winf、面板 Ws → bmdrt Wshort、面板 Wo → bmdrt Wo。
# 早先面板把 'Ws' 原样传给 bm_core，物理上是半无限、名字按透射讲，是错的。
# ---------------------------------------------------------------------------
_DIFF_TO_BMD = {None: None, 'W': 'Winf', 'Ws': 'Wshort', 'Wo': 'Wo'}
_DIFF_FROM_BMD = {None: None, 'Winf': 'W', 'Ws': 'W', 'Wshort': 'Ws', 'Wo': 'Wo'}
# 注：_DIFF_FROM_BMD 里 'Ws'→'W' 是给**旧持久化数据**用的——2026-12 之前
# 快照 params.diffusion_bmd 存的是内核旧名 "Ws"（半无限）；新数据一律写 "Winf"。


def _to_bmd_diff(d):
    """面板扩散名 → bmdrt 内核名（未知值原样传，让内核自己报错）。"""
    d = d or None
    return _DIFF_TO_BMD.get(d, d)


def _from_bmd_diff(d):
    """bmdrt 内核名 → 面板扩散名。"""
    return _DIFF_FROM_BMD.get(d or None, d)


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
    _ensure_bmd_root()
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


def _rmse(zpost, z):
    return float(np.sqrt(np.mean(np.abs(zpost-z)**2)/np.mean(np.abs(z)**2)))


def _median_z(zs):
    """后验曲线逐点中位：实部、虚部分别取中位。

    不能直接对复数数组做 np.median —— NumPy 对复数按字典序（先实部后虚部）
    排序，中位样本会随频率频繁跳变，画出来就是锯齿/台阶，且与采样预算无关。
    """
    zs = np.asarray(zs)
    return np.median(zs.real, axis=0) + 1j * np.median(zs.imag, axis=0)


def _dense_freq(f, per_interval=8):
    """绘图用密频率网格：每两个实测频点间再插 per_interval 个等比点。

    只用于把后验中位曲线画顺；拟合、RMSE/Rwp/ACF、K 门禁仍用原始 f。
    """
    f = np.asarray(f, float)
    if f.size < 2:
        return f.copy()
    chunks = [np.geomspace(f[i], f[i+1], per_interval + 1)[:-1]
              for i in range(f.size - 1)]
    return np.concatenate(chunks + [f[-1:]])


def _parse_ks(raw):
    """K 选择器：单值 / 列表 / "1,2,3" / 'auto'（扫 1,2,3）。"""
    if not isinstance(raw, (list, tuple, set, np.ndarray)):
        txt = str(raw).strip().lower()
        if txt in ('auto', 'all', '*'):
            return [1, 2, 3]
    if isinstance(raw, (list, tuple, set, np.ndarray)):
        vals = list(raw)
    else:
        txt = str(raw)
        vals = txt.split(',') if ',' in txt else [txt]
    ks = []
    for v in vals:
        try:
            k = int(v)
        except (TypeError, ValueError):
            continue
        k = max(1, min(4, k))
        if k not in ks:
            ks.append(k)
    return sorted(ks) or [1]


def _bayes_sample_keys(s, keys):
    params = {}
    for k in keys:
        arr = np.asarray(s[k])
        if arr.ndim == 1 and len(arr):
            params[k] = float(np.median(arr))
    return params





def _diff_candidates(raw):
    """面板扩散下拉值 → (要逐档跑的扩散列表, 档位模式)。

    面板默认值就是 'auto'，而 bmdrt 内核只认 ['Wo','Winf','Wshort'] 或 None：
    'auto' 若原样透传，内核直接 ValueError，三个 n/a 模型会一起失败。
    自动档口径与 V 族一致——只比 无 vs W(半无限)，Ws(透射) 必须显式选；
    'auto_wo' 额外把 Wo 拉进来一起按 RMSE 比。
    """
    txt = str(raw if raw is not None else '').strip().lower()
    if txt in ('auto', 'auto_ws', 'none/ws'):
        return [None, 'W'], 'auto'
    if txt in ('auto_wo', 'auto-all', 'autoall', 'auto_all'):
        return [None, 'W', 'Wo'], 'auto_wo'
    return [raw or None], 'fixed'


def _bayes_na(f, z, model, cfg, f_plot=None):
    """n/a 族（T15/T16/T17）NUTS 后验；扩散为自动档时逐档跑、按 RMSE 取本模型最优。

    逐档取优而不是把每个扩散档都摆成独立候选行：n/a 族的模型名是固定拓扑名
    （T15/T16/T17），挂 _W/_Wo 后缀会和结果表的模型识别、以及 T18 的提示文案
    打架；候选行的做法留给 V 族（名字本来就是 BAYES_V_K1_W 这种拼出来的）。
    代价是被淘汰档的 RMSE 只能写进 params.diffusion_scan 备查。
    """
    diffs, dmode = _diff_candidates(cfg.get('diffusion'))
    if len(diffs) == 1:
        return _bayes_na_one(f, z, model, cfg, f_plot=f_plot,
                             diff_panel=diffs[0], diff_mode=dmode)
    cands, errs = [], []
    for d in diffs:
        try:
            cands.append(_bayes_na_one(f, z, model, cfg, f_plot=f_plot,
                                       diff_panel=d, diff_mode=dmode))
        except Exception as e:
            errs.append(f'{_diff_label(d)}: {type(e).__name__}: {str(e)[:60]}')
    if not cands:
        raise RuntimeError('扩散各档全部失败：' + ' | '.join(errs))
    best = min(cands, key=lambda r: r['rmse'])
    best['params']['diffusion_scan'] = '; '.join(
        f"{_diff_label(c['params'].get('diffusion'))} RMSE={c['rmse']:.4f}"
        for c in cands)
    if errs:
        best['params']['diffusion_scan'] += '；失败：' + ' | '.join(errs)
    return best


def _bayes_na_one(f, z, model, cfg, f_plot=None, diff_panel=None,
                  diff_mode='fixed'):
    _ensure_bmd_root()
    import bm_top
    diffusion = _to_bmd_diff(diff_panel)               # 面板名 → 内核名
    include_L, l_source = _resolve_include_L(f, z, cfg)
    kw = dict(n_warmup=int(cfg.get('n_warmup', 100)),
              n_samples=int(cfg.get('n_samples', 160)),
              num_chains=max(1, int(cfg.get('num_chains', 2))),
              seed=int(cfg.get('seed', 0)), progress=False,
              diffusion=diffusion, include_L=include_L,
              sigma=('modulus' if str(cfg.get('sigma', 'free')).lower()
                     == 'modulus' else None))

    if model == 'T15_bmdrt_adr':
        keys = bm_top.adr_sampled_keys(diffusion, include_L)
        res = bm_top.fit_adr(f, z, **kw)
        kind = 'adr'
    elif model in ('T16_bmdrt_nested2', 'T17_bmdrt_nested1'):
        branch, layers = 'parallel', (2 if model.endswith('2') else 1)
        keys = bm_top.sampled_keys(branch, layers, diffusion, include_L)
        res = bm_top.fit_top(f, z, branch=branch, layers=layers, **kw)
        kind = 'nested'
    else:
        raise ValueError('bmdrt NUTS 只支持 T15/T16/T17；T18 三层请用最小二乘')

    s = res['s']
    n = len(np.asarray(s[keys[0]]))
    idx = np.linspace(0, n-1, min(n, 400)).astype(int)
    f_plot = _dense_freq(f) if f_plot is None else f_plot

    def _curves(ff):
        out = []
        for i in idx:
            p = {k: float(np.asarray(s[k])[i]) for k in keys}
            if kind == 'adr':
                out.append(bm_top.z_adr(ff, p, diffusion=diffusion,
                                        include_L=include_L))
            else:
                out.append(bm_top.z_nested(ff, p, branch=branch, layers=layers,
                                           diffusion=diffusion, include_L=include_L))
        return _median_z(out)

    zpost = _curves(f)
    zpost_plot = _curves(f_plot)
    params = _bayes_sample_keys(s, keys)
    params['include_L'] = include_L
    params['include_L_source'] = l_source
    params['diffusion'] = diff_panel
    params['diffusion_bmd'] = diffusion
    params['diffusion_mode'] = diff_mode
    params['sigma_mode'] = ('modulus' if str(cfg.get('sigma', 'free')).lower()
                            == 'modulus' else 'free')
    if kind == 'adr':
        params['G'] = 1.0/params['Rct'] + 1.0/params['R_ad']
        params['L_ad'] = params['R_ad']*params['tau_ad']
    # T03：内核原生采样诊断透传（此前只留 elpd，rhat/ESS/发散次数在引擎层
    # 就被丢掉，界面/快照/导出全链路看不到，诊断缺失被当成诊断通过）。
    # ELPD 与 V 族同口径写进 params（排序/表/导出都读 params['elpd']），
    # 同时保留顶层 elpd 键：LOO 不可用时两个位置一律 None，不编造 nan 冒充真值。
    _elpd = res.get('elpd')
    _elpd = None if _elpd is None else float(_elpd)
    _se = res.get('elpd_se')
    params['elpd'] = _elpd
    params['elpd_se'] = None if _se is None else float(_se)
    _pk = res.get('pareto_k')
    params['pareto_k_bad'] = (None if _pk is None
                              else float(np.mean(np.asarray(_pk) > 0.7)))
    _notes = [str(x) for x in (res.get('notes') or [])]
    if _elpd is None:
        _notes.append('ELPD 未算出（LOO 不可用），候选比较按 RMSE')
    # ELPD 两个位置都要给：顶层 `elpd` 是历史契约（老调用方按 r['elpd'] 取，
    # 给了 None 后必须继续存在，否则 KeyError）；params['elpd'] 是新口径。
    diag = dict(rhat_max=res.get('rhat_max'), ess_min=res.get('ess_min'),
                divergences=res.get('divergences'), elpd=_elpd,
                bayes_notes=_notes[:6])
    return dict(model=model, params=params, p=None, rmse=_rmse(zpost, z),
                bic=None, zmodel=zpost, zmodel_plot=zpost_plot, **diag)


def _nutz_diag(s_ch, mc):
    """T03：从链级样本算 R̂/ESS/发散次数（与 bm_top 内核同口径：
    numpyro.diagnostics.summary(group_by_chain=True)）。算不出返回 None，
    不阻断拟合。"""
    try:
        from numpyro.diagnostics import summary
        st = summary(s_ch, prob=0.9, group_by_chain=True)
        rhat = [float(np.nanmax(np.asarray(v["r_hat"]))) for v in st.values()]
        ess = [float(np.nanmin(np.asarray(v["n_eff"]))) for v in st.values()]
        div = None
        try:
            d = mc.get_extra_fields().get("diverging")
            div = int(np.sum(d)) if d is not None else None
        except Exception:
            pass
        return dict(rhat_max=(max(rhat) if rhat else None),
                    ess_min=(min(ess) if ess else None),
                    divergences=div)
    except Exception:
        return {}


def _bayes_voigt(f, z, cfg, f_plot=None):
    _ensure_bmd_root()
    import bm_core
    K = _parse_ks(cfg.get('K', 1))[0]
    diff_panel = cfg.get('diffusion') or None
    # 自动档由 _bayes_fit 展开成 [None, 'W', ('Wo')] 后逐个调用本函数；万一别处
    # 直接把 'auto' 塞进来，退到「无」而不是让内核抛 ValueError。
    if str(diff_panel).strip().lower().startswith('auto'):
        diff_panel = None
    diffusion = _to_bmd_diff(diff_panel)               # 面板名 → 内核名
    include_L, l_source = _resolve_include_L(f, z, cfg)
    # 噪声口径：'modulus' = 采相对噪声 k、σ_i=k·|Z_i|（与 LS 目标同构）；
    # 其它值沿用 bm_core 默认的自由 s_re/s_im。口径必须随结果落盘。
    sig_mode = ('modulus' if str(cfg.get('sigma', 'free')).lower() == 'modulus'
                else 'free')
    s, mc = bm_core.fit(f, z, K=K, include_L=include_L, diffusion=diffusion,
                        sigma=('modulus' if sig_mode == 'modulus' else None),
                        n_warmup=int(cfg.get('n_warmup', 100)),
                        n_samples=int(cfg.get('n_samples', 160)),
                        num_chains=max(1, int(cfg.get('num_chains', 2))),
                        seed=int(cfg.get('seed', 0)), progress=False,
                        extra_fields=("diverging",))
    # ---- 逐点对数似然 → PSIS-LOO（ELPD）----
    # 面板结果表 / 候选排名里的 ELPD 来自 `params['elpd']`；V 族此前根本不
    # 算这一项，于是贝叶斯行恒为「—」，而用户看到的是"拟合成功但没 ELPD"。
    # 口径与 bm_top._loglik_generic 一致：同一频率的 (Re, Im) 联合成一个观测。
    # LOO 失败只降级为 None（不编数、不中断），原因写进 notes 供排查。
    _elpd = _elpd_se = _pk_bad = None
    _loo_note = ''
    try:
        import bm_real as _BR
        # loglik_matrix 要的是扁平样本 dict（与 s 同构），不是链轴版本；
        # σ 在 V 族是自由采样参数，样本里有 s_re/s_im，无需显式传。
        _ll = _BR.loglik_matrix(s, f, z, include_L)
        _, _elpd, _elpd_se, _pk_bad, _, _ = _BR.loo_pointwise(_ll)
    except Exception as _e:                       # noqa: BLE001
        _loo_note = f'LOO 不可用：{type(_e).__name__}: {_e}'
    # T03：Voigt 链此前完全没算诊断，这里按内核同口径补算。
    try:
        _sc = {k: np.asarray(v)
               for k, v in mc.get_samples(group_by_chain=True).items()}
        _dg = _nutz_diag(_sc, mc)
    except Exception:
        _dg = {}
    n = len(s['pi'])
    idx = np.linspace(0, n-1, min(n, 400)).astype(int)
    f_plot = _dense_freq(f) if f_plot is None else f_plot

    def _curves(ff):
        zz = np.array([bm_core.model_z(ff, bm_core.sample_params(s, int(i), include_L),
                                       include_L=include_L) for i in idx])
        return _median_z(zz)

    zpost = _curves(f)
    zpost_plot = _curves(f_plot)
    params = {'K': K, 'diffusion': str(diff_panel),
              'diffusion_bmd': str(diffusion),
              'include_L': include_L, 'include_L_source': l_source,
              'sigma_mode': sig_mode}
    for k, v in s.items():
        arr = np.asarray(v)
        if arr.ndim == 1 and len(arr) == n and arr.dtype.kind in 'fiu':
            params[k] = float(np.median(arr))
    # ---- 面板口径的逐弧参数（R_i‖CPE_i）----
    # bm_core 的 V 族参数化是 (R_inf, W, π_i, τ_i, φ_i, ζ_i)：单个 W 乘权重
    # π_i 才是第 i 个弧的电阻，CPE 指数是 φ_i·ζ_i、幅值 Q_i=τ_i^n/R_i。
    # 图上的电路数值行、CSV 参数表都按 Rs/R1/Q1/n1 这套名字取值，不换算
    # 就只有 R_inf/W 这类名字，元件数值整行为空（实测过的现象）。
    # 逐样本换算再取中位，别把「中位数的乘积」当「乘积的中位数」。
    try:
        _pi = np.asarray(s['pi'], float)
        _tau = np.asarray(s['tau'], float)
        _phi = np.asarray(s['phi'], float)
        _zeta = np.asarray(s['zeta'], float)
        _w = np.asarray(s['W'], float).reshape(-1, 1) * _pi     # (n, K) 弧电阻
        _nn = _phi * _zeta                                     # (n, K) 等效 n
        _qq = (np.clip(_tau, 1e-300, None) ** _nn
               / np.clip(_w, 1e-300, None))                     # (n, K) 等效 Q
        for i in range(_w.shape[1]):
            params[f'R{i+1}'] = float(np.median(_w[:, i]))
            params[f'n{i+1}'] = float(np.median(_nn[:, i]))
            params[f'Q{i+1}'] = float(np.median(_qq[:, i]))
        if 'R_inf' in s:
            params['Rs'] = float(np.median(np.asarray(s['R_inf'], float)))
    except Exception:
        pass
    params['elpd'] = None if _elpd is None else float(_elpd)
    params['elpd_se'] = None if _elpd_se is None else float(_elpd_se)
    params['pareto_k_bad'] = _pk_bad
    if _loo_note:
        _dg = dict(_dg or {})
        _dg['bayes_notes'] = list(_dg.get('bayes_notes') or []) + [_loo_note]
    return dict(model=f'BAYES_V_K{K}', params=params, p=None,
                rmse=_rmse(zpost, z), bic=None, zmodel=zpost,
                zmodel_plot=zpost_plot, **_dg)


def _bayes_topo(f, z, spec, cfg, f_plot=None):
    """自定义电路（任意 spec）的 NUTS 后验。

    与 `_bayes_na` 同构返回，只是正演来自 `bm_topo` 的拓扑编译器，参数名就是
    spec 里的 R1/Qw1/nw1…；先验由 `bm_top.topo_prior_table` 按角色给。
    """
    _ensure_bmd_root()
    import bm_top
    m = bm_top.TOPO.compile_spec(spec)
    # 噪声模型：'free'=采样全局 s_re/s_im（默认）；'modulus'=逐点 |Z| 加权
    # （σ_i = k·|Z_i|，只采一个相对噪声 k，与最小二乘的目标同构）。
    sig = 'modulus' if str(cfg.get('sigma', 'free')).lower() == 'modulus' else None
    res = bm_top.fit_topo(
        f, z, spec, model=m,
        n_warmup=int(cfg.get('n_warmup', 100)),
        n_samples=int(cfg.get('n_samples', 160)),
        num_chains=max(1, int(cfg.get('num_chains', 2))),
        seed=int(cfg.get('seed', 0)), progress=False,
        sigma=sig)
    s, keys = res['s'], tuple(m.names)
    n = len(np.asarray(s[keys[0]]))
    idx = np.linspace(0, n-1, min(n, 400)).astype(int)
    f_plot = _dense_freq(f) if f_plot is None else f_plot
    w_ref = float(2*np.pi*np.sqrt(f.min()*f.max()))

    def _curves(ff):
        w = 2*np.pi*np.asarray(ff, float)
        return _median_z([m.z_np(w, {k: float(np.asarray(s[k])[i]) for k in keys},
                                   w_ref=w_ref) for i in idx])

    zpost, zpost_plot = _curves(f), _curves(f_plot)
    params = {k: float(np.median(np.asarray(s[k]))) for k in keys}
    params['spec'] = spec
    params['sigma_mode'] = sig or 'free'
    _elpd = res.get('elpd')
    _elpd = None if _elpd is None else float(_elpd)
    _se = res.get('elpd_se')
    params['elpd'] = _elpd
    params['elpd_se'] = None if _se is None else float(_se)
    _pk = res.get('pareto_k')
    params['pareto_k_bad'] = (None if _pk is None
                              else float(np.mean(np.asarray(_pk) > 0.7)))
    return dict(model='CUSTOM', params=params, p=None, rmse=_rmse(zpost, z),
                bic=None, zmodel=zpost, zmodel_plot=zpost_plot,
                elpd=_elpd,
                bayes_notes=list(res.get('notes') or []),
                rhat_max=res.get('rhat_max'),
                divergences=res.get('divergences'))



def _bayes_context_notes(f, z, cfg, ks, na_models, v_has):
    """贝叶斯手动档的只读标注：结构预检 / DRT 峰数 / KK 自洽性。

    全部只写 reason，不改 chosen、不设门禁——手动档的价值就是让用户
    自己指定假设；这里只把"已知但此前没摆出来"的信息补到说明里。
    """
    notes = []
    try:
        fam = detect_spectrum_family(f, z)
        if fam.get('family') == 'NA' and v_has:
            notes.append('结构预检：低频感抗 %s Hz（%s 点）⇒ V 族纯串联结构上'
                         '造不出低频 R∥L 环；V 曲线只作对照，参数不宜引用'
                         % (fam['stats'].get('f_ind_lo'),
                            fam['stats'].get('n_ind_lo')))
        elif fam.get('family') == 'V+L':
            notes.append('结构预检：只有高频感抗，V 挂 include_L 即可表达')
    except Exception:
        pass
    if v_has and ks:
        try:
            pk = _drt_peaks(f, z)
            if pk:
                notes.append('DRT 峰数=%d（λ=1e-3，对 λ 敏感，只作参考）；'
                             '当前手动 K=%s' % (len(pk), ','.join(str(k) for k in ks)))
        except Exception:
            pass
    try:
        import bm_kk
        kk = bm_kk.kk_check(f, z)
        st = str(kk.get('status') or '').lower()
        # unavailable（如本机没装 impedance）不写进每条 reason，避免刷屏；
        # 真有 warn/fail 才提示，且把长原因截短。
        if st in ('warn', 'fail'):
            notes.append('Lin-KK=%s%s' % (st, ('（%s）' % str(kk.get('reason'))[:40])
                                          if kk.get('reason') else ''))
    except Exception:
        pass
    return notes

def fit_spectrum_bayes(f, zre, zim, models=None, zim_sign=1, cfg=None,
                       custom=None, mask=None):
    """一条谱的贝叶斯拟合；与最小二乘返回同构，便于面板结果表/绘图复用。"""
    f = np.asarray(f, float)
    z = np.asarray(zre, float) + 1j*np.asarray(zim, float)*zim_sign
    f, z = _apply_mask(f, z, mask)
    o = np.argsort(f); f, z = f[o], z[o]
    cfg = cfg or {}
    spec = str(custom or '').strip()
    # 自定义电路只跑它自己：它的参数名/先验与 V 族、n/a 族都不是一套口径，
    # 混在一张表里按 RMSE 排序没有意义。
    base = [] if spec else expand_models(models or ['V'])
    # 'V' 经 expand_models 展开成 V-K* 模型名；n/a 族按名字识别。两族可混选：
    # 各自跑完按后验中位曲线 RMSE 同池排序。注意 V 族用 bm_core voigt 分量、
    # n/a 族用 bm_top adr/nested，参数口径不同，RMSE 可比但机制解释需外部证据。
    #
    # T18 三层在 NUTS 侧没有模型定义（`bm_top` 只到 nested-2）。以前这里
    # 不过滤，理由是「UI 把 T18 置灰了」，但置灰只挡单选——选「n/a 族 · 全部」
    # 时 `NA:all` 会把 T18 一起展开进来，于是每条谱的 reason 末尾都挂一句
    # 「失败：T18_bmdrt_nested3: ValueError: bmdrt NUTS 只支持 T15/T16/T17」
    # （实测 AZ31 路由开时就是这样）。这不是错误，是能力边界，所以：
    #   · 在这里就剔掉，不让它进候选池；
    #   · 在 reason 里单独写一句「T18 仅最小二乘」，不混进「失败」列表。
    na_req = [m for m in base if m in NA_ALL]
    na_models = [m for m in na_req if m != _T18]
    na_dropped = [m for m in na_req if m == _T18]
    v_has = any(m not in NA_ALL for m in base)
    fplot = _dense_freq(f)
    fits, errors, ks = {}, [], []
    # 扩散自动档判定放在两族之前：n/a 族也要按同一口径展开（原来只在 V 族
    # 分支里算，n/a 单跑时 'auto' 会原样漏进 bm_top 直接报错）。
    raw_diff = cfg.get('diffusion')
    diffs, dmode = _diff_candidates(raw_diff)      # 面板口径，进内核前才翻译
    auto_diff, auto_wo = dmode == 'auto', dmode == 'auto_wo'
    if spec:
        try:
            fits['CUSTOM'] = _bayes_topo(f, z, spec, cfg, f_plot=fplot)
        except Exception as e:
            raise RuntimeError(f'自定义电路贝叶斯失败：{type(e).__name__}: {e}')
    else:
        if na_models:
            for m in na_models:
                try:
                    fits[m] = _bayes_na(f, z, m, cfg, f_plot=fplot)
                except Exception as e:
                    errors.append(f'{m}: {type(e).__name__}: {str(e)[:80]}')
        if v_has:
            ks = _parse_ks(cfg.get('K', 1))
            # 扩散名一律用**面板口径**（W 半无限 / Ws tanh 透射 / Wo coth），
            # 进内核前由 _to_bmd_diff 翻译。自动档只比 无 与 W（半无限）——
            # bmdrt 的 diffusion_gate 也是这个口径；Ws(透射) 需要显式选。
            for k in ks:
                for diff in diffs:
                    kcfg = dict(cfg); kcfg['K'] = k; kcfg['diffusion'] = diff
                    try:
                        r = _bayes_voigt(f, z, kcfg, f_plot=fplot)
                        suffix = {'W': '_W', 'Ws': '_Ws', 'Wo': '_Wo'}.get(diff, '')
                        nm = f'BAYES_V_K{k}{suffix}'
                        r['model'] = nm
                        fits[nm] = r
                    except Exception as e:
                        tag = f'K{k}' + (f'+{diff}' if diff else '')
                        errors.append(f'{tag}: {type(e).__name__}: {str(e)[:80]}')
        if not fits:
            raise RuntimeError('贝叶斯全部失败：'+' | '.join(errors))

    # 自动含 Wo 时先做可分辨性前提检验：Ws/Wo 在 ωτ_D≫1 时同形，
    # 不可分就不能因为 RMSE 略小而宣称有限长扩散（沿用 bmdrt 口径）。
    wo_dres, wo_ok = None, True
    if auto_wo:
        _ensure_bmd_root()
        import bm_diff
        wofit = next((r for nm, r in fits.items() if nm.endswith('_Wo')), None)
        if wofit is None:   # n/a 族不做候选行，Wo 档只可能藏在 params.diffusion
            wofit = next((r for r in fits.values()
                          if (r.get('params') or {}).get('diffusion') == 'Wo'),
                         None)
        tau = (wofit or {}).get('params', {}).get('tauD')
        try:
            s_wo = {'tauD': np.asarray([float(tau)])} if tau is not None else None
            wo_dres = bm_diff.diffusion_resolution(f, s=s_wo, diffusion='Wo')
            wo_ok = (bool(wo_dres.get('resolvable'))
                     and str(wo_dres.get('level')) == 'resolvable')
        except Exception as e:
            wo_dres = {'level': 'unknown', 'note': f'{type(e).__name__}: {e}'}
            wo_ok = False

    # 显式选了“自动含 Wo”就把 Wo 一起排进去；判据只作警示，不偷偷剔除。
    rank_pool = fits
    # 采样门禁与 bmdrt 对齐：R̂>1.01 / ESS<400 / 有发散 → 不参与胜出。
    # 以前 chosen 只看 RMSE，NA 支没被同等检查，跨族比较不对称：
    # 0005mA 上 V 支被 R̂/ESS/div 拒绝，T16 却以 0.3% RMSE 优势“胜出”。
    def _samp_state(r):
        rh, ess, dv = r.get('rhat_max'), r.get('ess_min'), r.get('divergences')
        if rh is None and ess is None and dv is None:
            return None
        if ((rh is not None and float(rh) > 1.01) or
                (ess is not None and float(ess) < 400) or
                (dv is not None and int(dv) > 0)):
            return False
        return True
    ok = [m for m in rank_pool if _samp_state(rank_pool[m]) is True]
    unk = [m for m in rank_pool if _samp_state(rank_pool[m]) is None]
    pool = ok or unk or list(rank_pool)
    chosen = min(pool, key=lambda m: rank_pool[m]['rmse'])
    samp_status = 'converged' if ok else ('degraded' if unk else 'rejected')
    for r in fits.values():
        zm = r.get('zmodel')
        if zm is not None:
            r['rwp'], r['rwp_w'], r['acf'] = _resid_quality(zm, z)
            r['band'] = _band_resid(f, zm, z)
    order = sorted(rank_pool, key=lambda m: rank_pool[m]['rmse'])[:3]
    keep = list(dict.fromkeys([chosen] + order))[:4]
    best_rmse = float(rank_pool[order[0]]['rmse'])
    def _samp_verdict(m):
        """T03：采样可信度与曲线误差排名分开写。诊断缺失≠诊断通过——
        算不出时明说「未获得」，不能留空让用户以为没问题。"""
        r = fits[m]
        rh, ess, dv, bn = (r.get('rhat_max'), r.get('ess_min'),
                           r.get('divergences'), r.get('bayes_notes') or [])
        if rh is None and ess is None and dv is None and not bn:
            return '采样诊断未获得'
        bad = []
        if rh is not None and rh > 1.01:
            bad.append(f'R̂max={rh:.3f}>1.01')
        if ess is not None and ess < 400:
            bad.append(f'ESSmin={ess:.0f}<400')
        if dv:
            bad.append(f'{dv} 个发散')
        if not bad and bn:
            bad = [str(x)[:60] for x in bn[:2]]
        if bad:
            return '采样未收敛：' + '；'.join(bad)
        return '采样可用'

    ranking = [dict(model=m, metric='RMSE',
                    value=round(float(fits[m]['rmse']), 5),
                    delta=round(float(fits[m]['rmse'])-best_rmse, 5),
                    rwp=(round(float(fits[m]['rwp']), 3)
                         if np.isfinite(fits[m].get('rwp', np.nan)) else None),
                    rwp_w=(round(float(fits[m]['rwp_w']), 3)
                           if np.isfinite(fits[m].get('rwp_w', np.nan)) else None),
                    acf=(round(float(fits[m]['acf']), 3)
                         if np.isfinite(fits[m].get('acf', np.nan)) else None),
                    alarm=_acf_note(fits[m].get('acf')),
                    rhat_max=fits[m].get('rhat_max'),
                    ess_min=fits[m].get('ess_min'),
                    divergences=fits[m].get('divergences'),
                    sample_verdict=_samp_verdict(m),
                    verdict=('采纳' if m == chosen else '候选')) for m in keep]
    note = '贝叶斯后验中位数（NUTS）；按后验中位曲线 RMSE 取优，无 BIC 门'
    _bn = str(cfg.get('budget_note') or '').strip()
    if _bn:
        note += '；采样预算=' + _bn[:80]
    for _ctx in _bayes_context_notes(f, z, cfg, ks, na_models,
                                     any(m not in NA_ALL for m in base)):
        note += '；' + _ctx
    # T03：采纳候选的采样可信度直接写进结论行——RMSE 排名与链质量是两回事，
    # 低预算任务不能只凭「RMSE 最低」看起来像可信采纳。
    _sv = _samp_verdict(chosen) if chosen in fits else '采样诊断未获得'
    if _sv != '采样可用':
        note = f'【{_sv}】' + note
    if samp_status != 'converged':
        note += (f'；采样门禁（与 bmdrt 同线 R̂≤1.01/ESS≥400/div=0）：'
                 f'{samp_status}')
    if na_models and v_has:
        note += ('；跨族混池：V 族（voigt K 分量）与 n/a 族（adr/nested）同池比'
                 ' RMSE，两族参数口径不同，胜出不等于机制证据')
    if spec:
        note = f'自定义电路「{spec}」的 NUTS 后验（后验中位曲线）'
        bn = fits['CUSTOM'].get('bayes_notes') or []
        if bn:
            note += '；收敛诊断：' + '；'.join(bn)
    if str(cfg.get('sigma', 'free')).lower() == 'modulus':
        note += '；噪声口径=逐点 σ=k·|Z|（采相对噪声 k，与 LS 同构）'
    else:
        note += '；噪声口径=自由 σ（采 s_re/s_im，bmdrt 原版）'
    if ks:
        note += f'；扫描 K={",".join(str(x) for x in ks)}'
    if auto_diff:
        note += ('；扩散自动：无 vs W(半无限) 按 RMSE 取优（Ws 透射需手动选）'
                 + ('；n/a 族按模型各自取优，各档 RMSE 见参数 diffusion_scan'
                    if na_models else ''))
    if auto_wo:
        tag = '；n/a 族同样逐档取优' if na_models else ''
        if wo_ok:
            note += ('；扩散自动含 Wo：判据判为可分辨，无/W/Wo 一起按 RMSE 取优'
                     + tag)
        else:
            dmsg = (wo_dres or {}).get('note', '')
            note += ('；扩散自动含 Wo：W/Wo 在本频段不可分，Wo 仍参与 RMSE 统计取优'
                     '（不能作为有限长扩散的物理证据）'
                     + tag
                     + (f'（{dmsg[:60]}）' if dmsg else ''))
    if len(order) > 1:
        note += f'；保留 {len(keep)} 个候选（按 RMSE 排序）'
    if any(r['params'].get('include_L_source') == 'detect_L'
           for r in fits.values()):
        note += '；L 由 detect_L 自动判定'
    # T18 不进候选池是能力边界，不是「跑失败了」——单列一句，别混进 errors。
    # 否则用户会把它当故障去查（旧文案就是把它写在「失败：」后面）。
    if na_dropped:
        note += '；' + _T18_NUTS_NOTE + '（本次已跳过，未计入候选）'
    if errors:
        note += '；失败：'+' | '.join(errors)
    # 与 bmdrt 同构的状态字段：_merge_bmdrt_families 的 eligible 靠它排除
    # 采样不可用的 NA 候选，避免“V 被严格门禁踢掉、NA 无门禁捡漏”。
    for _m, _r in fits.items():
        _st = _samp_state(_r)
        _sm = ('converged' if _st is True else
               'degraded' if _st is None else 'rejected')
        _p = _r.get('params')
        if not isinstance(_p, dict):
            _p = {}
            _r['params'] = _p
        _p['selection_status'] = _sm
        _p['grade'] = {'converged': 2, 'degraded': 1, 'rejected': 0}[_sm]
        # 诊断数值也写进 params：merge 路径的候选行标签要靠它报出越线项，
        # 只写在 fit 层（rhat_max 等）时那边取不到，只能退回一句“未收敛”。
        _p['rhat_max'] = _r.get('rhat_max')
        _p['bulk_min'] = _r.get('ess_min')
        _p['tail_min'] = _r.get('ess_min')
        _p['divergences'] = _r.get('divergences')
        _p['n_draw'] = _r.get('n_draw')
    dec = dict(chosen=chosen, reason=note, winner=chosen, dbic=None,
               selection_status=samp_status,
               ranking=ranking, keep=keep, diffusion_resolution=wo_dres)
    dec = _attach_state(dec, models, f=f, z=z)
    return dict(f=f, fplot=fplot, z=z, fits=fits, dec=dec, chosen=chosen,
                Rs_hf=float(np.median(z.real[-3:])),
                Rpol=float(z.real[0]-np.median(z.real[-3:])),
                f_peak=float(f[np.argmax(-z.imag)]))


# ---------------------------------------------------------------------------
# bmdrt 全自动：V 族走 bm_real.run（K 扫描 + 扩散/W 门 + detect_L）；
#               n/a 族自动跑 T15/T16/T17 并取后验 RMSE 最优。
# 只读调用 bmdrt，输出改写到面板 workspace，不改 bmdrt 的 figures/results。
# ---------------------------------------------------------------------------
def _aligned_na_cfg(cfg):
    """n/a 支采样预算对齐 V 支（bm_real.KW = 3000/1000/3）。

    调用方显式给的 n_warmup / n_samples / num_chains 优先；没给才从内核
    KW 取。V 支与 n/a 支此前预算差 10–30 倍，门禁却用同一条线——
    AZ31 上 n/a rmse 0.106 远好于 V 0.471 却全被拒，就是这个原因。
    """
    out = dict(cfg or {})
    try:
        import bm_real as _bmr
        defaults = {k: int(_bmr.KW.get(k, d))
                    for k, d in (('n_warmup', 3000), ('n_samples', 1000),
                                 ('num_chains', 3))}
    except Exception:
        defaults = dict(n_warmup=3000, n_samples=1000, num_chains=3)
    for k, v in defaults.items():
        out.setdefault(k, v)
    return out


def _route_family(f, z, cfg, na_models):
    """bmdrt 全自动的族预判路由：返回 (route, note)。

    route ∈ {'V', 'NA', None}；None 表示判不出、维持两族全扫。

    两段式，兼顾速度和误判：
      1. 结构预检（免费）：没有低频感抗点 ⇒ V 族纯串联就能表达，直接只跑 V。
         这一步对绝大多数谱生效，不花任何拟合时间。
      2. 有低频感抗 ⇒ 不能盲信（2EMC 短接谱有 1–4 个噪声穿越，V 反而大胜）。
         用 LS 快筛两族（秒级，取各自全池最小 rmse、不套门），差距超过
         `family_route_margin`（默认 10%）才只跑判到的那族；差距小判不出，
         全扫兜底。10% 来自真实谱实测：AZ31 的 NA 优势 38.7%–86.6%，
         Blank 的 NA"优势"只有 5.2%（LS 噪声级），中间有明显空档。

    **只做路由，不做判决**：被跳过的族不采样、不进候选表；reason 里必须
    写明是预判跳过，避免用户把"没跑"读成"跑了但输了"。
    """
    if not cfg.get('family_route', True):
        return None, ''
    fam = detect_spectrum_family(f, z)
    n_lo = int(fam['stats'].get('n_ind_lo') or 0)
    if n_lo == 0:
        return 'V', ('族预判：结构预检无低频感抗点（Im Z>5%·max|Z|），'
                     'V 族纯串联可表达 → 只跑 V 支，n/a 支未采样')
    try:
        margin = max(0.0, float(cfg.get('family_route_margin', 0.10)))
    except (TypeError, ValueError):
        margin = 0.10
    try:
        ov = fit_spectrum(f, z.real, z.imag, models=['V'], auto=True,
                          zim_sign=1)
        on = fit_spectrum(f, z.real, z.imag, models=list(na_models), auto=True,
                          zim_sign=1)

        def _best(o):
            vals = [float(x['rmse']) for x in (o.get('fits') or {}).values()
                    if np.isfinite(x.get('rmse', np.nan))]
            return min(vals) if vals else np.nan
        rv, rn = _best(ov), _best(on)
    except Exception as e:                        # LS 快筛失败就全扫兜底
        return None, (f'族预判 LS 快筛失败（{type(e).__name__}: '
                      f'{str(e)[:60]}）→ 两族都跑')
    if not (np.isfinite(rv) and np.isfinite(rn)):
        return None, '族预判 LS 快筛无有效 rmse → 两族都跑'
    d = (rv - rn) / rv
    if d > margin:
        return 'NA', (f'族预判：低频感抗 {n_lo} 点，LS 快筛 n/a rmse={rn:.4g} '
                      f'低于 V {rv:.4g} 达 {d:.1%}（>{margin:.0%}）'
                      ' → 只跑 n/a 支，V 支未采样')
    if d < -margin:
        return 'V', (f'族预判：低频感抗 {n_lo} 点经 LS 快筛判为噪声/短接，'
                     f'V rmse={rv:.4g} 低于 n/a {rn:.4g} 达 {-d:.1%}'
                     ' → 只跑 V 支，n/a 支未采样')
    return None, (f'族预判：低频感抗 {n_lo} 点，但 LS 快筛两族只差 '
                  f'{abs(d):.1%}（<{margin:.0%}）判不出 → 两族都跑')



def _rank_diag(fd):
    """候选行可核对的采样/比较诊断，供结果表「判定 / 诊断」展开列显示。

    只放数值与状态，不放结论性形容词；判定列另行计算。
    """
    p = fd.get('params') or {}
    out = {}
    for src, dst in (('rhat_max', 'rhat_max'), ('bulk_min', 'ess_min'),
                     ('tail_min', 'ess_tail'), ('divergences', 'divergences'),
                     ('n_draw', 'n_draw'), ('elpd', 'elpd'),
                     ('dse', 'dse'), ('elpd_diff', 'elpd_diff'),
                     ('cmp_weight', 'cmp_weight'), ('cmp_rank', 'cmp_rank'),
                     ('selection_status', 'selection_status'), ('grade', 'grade'),
                     ('selection_tier', 'selection_tier'),
                     ('k_np', 'k_np')):
        v = p.get(src)
        if v is not None:
            out[dst] = round(float(v), 4) if isinstance(v, (int, float, np.floating)) else v
    return out

def _merge_bmdrt_families(out_v, f, z, na_models, cfg):
    """跨族：V 支（bm_real 全自动）+ n/a 支（T15–T17 后验）按 RMSE 同池比较。

    两支的原生判据不同（V 用 ELPD+门禁，n/a 用后验 RMSE），不能直接比 ELPD；
    但两支都给出后验中位曲线，RMSE 是共同口径。胜出只说明曲线贴数据，
    不等于机制证据——note 里写明，别让排序看起来像物理判定。
    """
    auto_cfg = _aligned_na_cfg(cfg)
    auto_cfg['include_L'] = 'auto'
    na_error = ''
    try:
        out_na = fit_spectrum_bayes(f, z.real, z.imag, models=na_models,
                                    zim_sign=1, cfg=auto_cfg)
    except Exception as e:      # n/a 支整体失败不能把整条谱判死：V 支结果仍可用
        na_error = f'{type(e).__name__}: {str(e)[:100]}'
        out_na = dict(fits={}, dec={})
    fits = dict(out_v['fits'])
    fits.update(out_na['fits'])
    for r in fits.values():
        zm = r.get('zmodel')
        if zm is not None and not np.isfinite(r.get('rmse', np.nan)):
            r['rmse'] = _rmse(zm, z)
            r['rwp'], r['rwp_w'], r['acf'] = _resid_quality(zm, z)
            r['band'] = _band_resid(f, zm, z)
    if not fits:
        raise RuntimeError(f'n/a 支全部失败且 V 支无结果：{na_error or "空候选池"}')
    # 采纳资格只给"收敛/可用"的候选：grade=0（R̂/ESS 未过）的 V 支对照曲线
    # 可以显示、可以进 ranking 供横向比较，但绝不参与胜出——否则 RMSE 恰好
    # 最小的未收敛链会被包装成"采纳"，与 bm_real 的门禁结论直接冲突。
    eligible = [m for m in fits
                if not (fits[m].get('params') or {}).get('unconverged')
                and str((fits[m].get('params') or {}).get('selection_status') or '')
                not in ('rejected',)
                and (fits[m].get('params') or {}).get('grade') != 0]
    _all_rejected = not eligible
    if _all_rejected:
        # 全部未过门禁：沿用 V 支原生 chosen（ELPD + 简约优先），
        # 不用 RMSE 重排——否则 merge 会用“曲线更贴”的 K3 推翻
        # bmdrt 自己选的 K2，两套口径打架。
        _vch = str(out_v.get('chosen') or '')
        eligible = [_vch] if _vch in fits else list(fits)
    order = sorted(fits, key=lambda m: fits[m]['rmse'])
    elig_order = [m for m in order if m in eligible]
    chosen = elig_order[0] if elig_order else order[0]
    # ---- 跨族简约保护（2026-12-06）------------------------------------
    # 背景：BIC 口径下多出来的参数要付 ln(n) 的代价，所以“多参数只换微小
    # 改善”会被判过拟合；但 merge 用 RMSE 同池比时没有这个惩罚，于是
    # 0005mA 上 T16 以 0.3% 的优势压过 V 就被包装成胜出。
    # 补一道门槛：n/a 必须比 V 最优低超过 na_margin 才算真胜出。
    #
    # 关键修正（2026-12-06 二次）：**这道保护的前提是「n/a 参数更多」，
    # 而这个前提不能假设，必须现算**。原代码先按 n/a 多 4–6 个参数写死，
    # 再拿 `len(params)` 粗略佐证；实测（probe_na_margin）V-K2-ZARC 带 L
    # 是 k=8、T17 是 k=7——n/a 反而更少。此时再按「多参数换微小改善」退回
    # V，结论与理由互相矛盾（n/a 既更贴又更简约，却被判过拟合）。
    # 现在的口径：只有 n/a 真的比 V 多参数时，才用 na_margin 挡；
    # 参数相等或更少时，n/a 赢了就是赢了，不拦。
    na_margin = 0.02
    if isinstance(cfg, dict) and cfg.get('na_margin') is not None:
        try:
            na_margin = max(0.0, float(cfg['na_margin']))
        except (TypeError, ValueError):
            na_margin = 0.02
    _margin_note = ''
    if not _all_rejected and name_family(chosen) == 'NA':
        v_elig = [m for m in elig_order if name_family(m) == 'V']
        if v_elig:
            v_best = v_elig[0]
            rv = float(fits[v_best]['rmse'])
            rn = float(fits[chosen]['rmse'])
            # 参数个数必须用统一口径（n_free_params），不能数 params 的键：
            # 两支的 params 装的东西根本不同——LS 分支的 T15 只有 8 个键且
            # 含派生量 G/L_ad（少算），后验分支的 T15 是 11–12 个键且含扩散/
            # σ/元信息（多算）。同一个模型换个引擎就换一个 k。
            _k_v = n_free_params(fits[v_best].get('params') or {}, v_best)
            _k_na = n_free_params(fits[chosen].get('params') or {}, chosen)
            _d_k = _k_na - _k_v
            _gain = (rv - rn) / rv if rv > 0 else -1.0
            if _d_k > 0 and 0 <= _gain < na_margin:
                _margin_note = (
                    f'；n/a 族 {chosen}（k={_k_na}）的 RMSE 只低 '
                    f'{_gain * 100:.2f}%（<{na_margin * 100:.0f}%）'
                    f'却多 {_d_k} 个参数——按过拟合处理，'
                    f'保留更简约的 {v_best}（k={_k_v}）')
                chosen = v_best
            elif _d_k <= 0:
                # n/a 赢了且参数不多于 V：na_margin 不适用。写一句，免得
                # 读者以为「没提门槛」=「门槛没生效」——这里是真的不该生效。
                _margin_note = (
                    f'；n/a 族 {chosen}（k={_k_na}）RMSE 低 {_gain * 100:.2f}%，'
                    f'且参数不多于 V 最优 {v_best}（k={_k_v}）——'
                    f'简约保护不适用（它只拦「多参数换微小改善」）')
    # 混池不再让 n/a 支把 V 支全挤掉：先按 RMSE 取前 5，
    # 再补到至少 2 条 V 族候选（用户要看同族不同 K 的横向比较）。
    keep = list(dict.fromkeys([chosen] + order))[:5]
    v_names = [m for m in order if name_family(m) == 'V']
    for m in v_names:
        if len([x for x in keep if name_family(x) == 'V']) >= 2:
            break
        if m not in keep:
            keep.append(m)
    keep = keep[:6]
    best = float(fits[chosen]['rmse'])
    ranking = []
    for m in keep:
        fd = fits[m]
        ranking.append(dict(model=m, metric='RMSE',
                            value=round(float(fd['rmse']), 5),
                            delta=round(float(fd['rmse'])-best, 5),
                            rmse=round(float(fd['rmse']), 5),
                            rwp=(round(float(fd['rwp']), 3)
                                 if np.isfinite(fd.get('rwp', np.nan)) else None),
                            rwp_w=(round(float(fd['rwp_w']), 3)
                                   if np.isfinite(fd.get('rwp_w', np.nan)) else None),
                            acf=(round(float(fd['acf']), 3)
                                 if np.isfinite(fd.get('acf', np.nan)) else None),
                            alarm=_acf_note(fd.get('acf')),
                            # 统一口径的自由参数个数：跨族 RMSE 比较没有
                            # BIC 的 ln n 惩罚，读者需要自己看到「这条比那条
                            # 多几个参数」才能判断 0.3% 的改善值不值。
                            k_np=n_free_params(fd.get('params') or {}, m),
                            verdict=_row_verdict(m, fd.get('params') or {},
                                                  chosen),
                            **_rank_diag(fd)))
    na_note = _na_failure_note(na_models, na_error)
    fam = detect_spectrum_family(f, z)
    # 结构预检与最终 chosen 冲突时**必须显式写出来**，不能让一个采样失败的
    # n/a 支静默地把族判成 V。AZ31-4Li_100 实测：n/a rmse 0.106–0.170
    # 远好于 V 的 0.471，但 T15/T16/T17 的 R̂=1.06–1.09、ESS=13–42
    # 全被门禁拒掉，chosen 落到 V——这是"n/a 支约束不了"而不是"V 族胜出"。
    # 按 detect_spectrum_family 的职责边界，这里只写 reason，不改 chosen。
    _conflict_note = ''
    if fam.get('family') == 'NA' and name_family(chosen) == 'V':
        _bad_na = [m for m in fits if name_family(m) == 'NA'
                   and int((fits[m].get('params') or {}).get('grade') or 0) == 0]
        if _bad_na:
            rv_best = min([fits[m]['rmse'] for m in fits
                           if name_family(m) == 'V'] or [np.nan])
            rn_best = min([fits[m]['rmse'] for m in fits
                           if name_family(m) == 'NA'] or [np.nan])
            _conflict_note = (
                f'；**结构预检判 n/a 族而 chosen 落在 V 支**：n/a 最优 rmse'
                f'={rn_best:.4f} 优于 V 最优 {rv_best:.4f}，但 n/a 候选 '
                f'{len(_bad_na)} 条全部未过采样门禁（R̂/ESS/div）——'
                '这是 n/a 族采样约束不了，不是 V 族胜出；本次族结论不可信，'
                'V 曲线只能作对照、参数不宜引用')
    ranking = gate_candidate_rows(fits, ranking, chosen, na_error, fam)
    # reason 里只追加「数据侧 V 族不适用」——与 chosen 是谁无关，V 行确实
    # 在表里（要么是 chosen，要么是候选），读者需要知道这条 V 曲线怎么来的。
    if fam['notes']:
        na_note = (na_note + '；' if na_note else '') + '；'.join(fam['notes'])
    if na_note:
        note = out_v['dec']['reason'] + '；' + na_note
    else:
        note = (out_v['dec']['reason']
                + '；跨族自动判族：V 支（bm_real 全自动，选 K/门禁按 ELPD）与'
                  ' n/a 支（T15–T17 后验 RMSE）已同时跑，上表按后验中位曲线 RMSE'
                  ' 同池排序；两族判据与参数口径不同，胜出只说明曲线贴数据，'
                  '不等于机制证据')
    if _all_rejected:
        note += ('；**V 支与 n/a 支均未过采样门禁**（R̂≤1.01/ESS≥400/div=0），'
                 f'chosen 沿用 bmdrt 原生 K（{chosen}），只是相对排序，不能当结论')
    if _margin_note:
        note += _margin_note
    if _conflict_note:
        note += _conflict_note
    dec = dict(chosen=chosen, reason=note, winner=chosen, dbic=None,
               ranking=ranking, keep=keep,
               selection_status=('rejected' if _all_rejected else 'converged'))
    dec = _attach_state(dec, unsampled=(out_v.get('dec') or {}).get(
        'unsampled_families'), f=f, z=z)
    return dict(out_v, fits=fits, dec=dec, chosen=chosen)


# T04：bm_real 内核用模块全局（KW/OUT）传配置，redirect_stdout 是进程级，
# 内核 API 没有逐任务参数入口——两个 bmdrt_auto 并发时后者会改写前者的
# seed/输出目录（已复现：job0 退出时读到 job1 的 seed）。这里把
# 「写全局 → 跑内核 → 恢复」整段互斥，**只串行化 bmdrt_auto 之间**；
# LS 与普通贝叶斯链的配置本来就是逐调用传参，不受这把锁影响。
_BMDRT_AUTO_LOCK = threading.Lock()


def _capture_loo_note(err, ctx=None):
    """bm_real 的 LOO 失败钩子：把失败原因记成共用的可读一行。

    只记账，不改判据：bm_real 那边 elpd 仍然是 NaN、`loo_error` 仍然照旧落盘，
    select_k 走"LOO 不可用"分支。这里多做的一件事是**带上上下文**
    （哪个 K、哪条谱）——否则面板只显示一句裸 ImportError，无法定位。
    """
    _cap_loo_note.append(f"K={ctx if ctx is not None else '?'}: "
                         f"{type(err).__name__}: {str(err)[:120]}")


_cap_loo_note: list = []


def fit_spectrum_bmdrt_auto(f, zre, zim, models=None, zim_sign=1, cfg=None,
                            mask=None):
    import io
    import os
    import time
    import contextlib
    from pathlib import Path
    import pandas as pd
    _ensure_bmd_root()
    import bm_real
    import bm_core

    f = np.asarray(f, float)
    z = np.asarray(zre, float) + 1j*np.asarray(zim, float)*zim_sign
    f, z = _apply_mask(f, z, mask)
    o = np.argsort(f); f, z = f[o], z[o]
    cfg = cfg or {}
    # 逐点口径在 bmdrt 原版链路里叫 'perpoint'（固定 2%·|Z|，σ 不进采样）；
    # 面板/NUTS 档的 'modulus' 在这里映射过去。口径随结果落盘。
    sig_mode = ('modulus' if str(cfg.get('sigma', 'free')).lower() == 'modulus'
                else 'free')
    base = expand_models(models or ['V'])
    # T18 同样剔掉（同 fit_spectrum_bayes 的理由：`NA:all` 会带进来，
    # 而全自动档的 n/a 支也是 NUTS）。最小二乘侧不从这条路走，不受影响。
    na_req = [m for m in base if m in NA_ALL]
    na_models = [m for m in na_req if m != _T18]
    na_dropped = [m for m in na_req if m == _T18]
    v_has = any(m not in NA_ALL for m in base)
    # 族预判路由（2026-12-06）：默认开。结构预检无低频感抗就直接只跑 V；
    # 有低频感抗再用 LS 快筛两族，差距够大才只跑判到的那族，判不出仍全扫。
    # 关闭方式：cfg['family_route']=False。阈值 cfg['family_route_margin']。
    route, route_note = None, ''
    if na_models and v_has:
        route, route_note = _route_family(f, z, cfg, na_models)
    if route == 'V':
        na_models = []                     # 末尾不再触发跨族 merge
    if na_models and (not v_has or route == 'NA'):
        auto_cfg = _aligned_na_cfg(cfg)
        auto_cfg['include_L'] = 'auto'
        out = fit_spectrum_bayes(f, z.real, z.imag, models=na_models,
                                 zim_sign=1, cfg=auto_cfg)
        out['dec']['reason'] = ('bmdrt 全自动（n/a）：T15/T16/T17 全部采样；'
                                + (route_note + '；' if route_note else '')
                                + out['dec']['reason'])
        out['dec']['family_route'] = route or 'n/a only'
        return out
    # P0（打包）：冻结后 __file__ 在只读 _MEIPASS；有 BMDRT_FIT_HOME 时
    # 写数据根，源码跑法（不设该变量）路径与改动前逐位一致。
    _home = os.environ.get('BMDRT_FIT_HOME')
    outdir = ((Path(_home) / 'workspace' / 'results' / 'bmdrt_auto')
              if _home else
              Path(__file__).resolve().parent / 'workspace' / 'results' / 'bmdrt_auto')
    outdir.mkdir(parents=True, exist_ok=True)
    tmp = outdir / f'auto_{time.time_ns()}.csv'
    pd.DataFrame({'freq_Hz': f, 'Zre_ohm': z.real,
                  'Zim_ohm': z.imag}).to_csv(tmp, index=False)

    # LS 预判 K（cfg['fast_k']）：bmdrt 的 K 扫描要把 krange 里每个 K 都跑一遍
    # 完整 NUTS（3000 warmup + 1000 samples × 3 链），是整条链路最贵的一步。
    # 本文件的 LS（DRT 引导初值，秒级）先定 K，再用 K_force 只跑这一个 K，
    # 省掉 2/3 采样时间。
    # **默认关闭**：LS 用 BIC+可辨识性门禁，bmdrt 用 PSIS-LOO，两者口径不同，
    # 需在目标数据上确认一致率后再开。
    k_force = None
    k_hint = None
    if cfg.get('fast_k'):
        try:
            _ls = fit_spectrum(f, z.real, z.imag, models=['V'], auto=True)
            _ck = _ls['dec'].get('chosen') or ''
            k_hint = _k_of(_ck) or int(_ls['dec'].get('K') or 1)
            k_force = int(min(max(int(k_hint), 1), 5))
        except Exception:
            k_force, k_hint = None, None

    with _BMDRT_AUTO_LOCK:
        old_kw, old_out = dict(bm_real.KW), bm_real.OUT
        try:
            # 采样预算直接用 bmdrt 代码默认（bm_real.KW：3000/1000/3 链），
            # 面板不下调、不覆盖——此前下调预算是 K=2/K=3 门禁失败、
            # 候选曲线不可信的总根源。只有显式传 cfg 才覆盖（不常用）。
            if cfg:
                bm_real.KW.update(
                    n_warmup=int(cfg.get('n_warmup', bm_real.KW.get('n_warmup', 3000))),
                    n_samples=int(cfg.get('n_samples', bm_real.KW.get('n_samples', 1000))),
                    num_chains=max(int(cfg.get('num_chains', bm_real.KW.get('num_chains', 3))), 1),
                    seed=int(cfg.get('seed', bm_real.KW.get('seed', 0))))
            bm_real.OUT = outdir
            # LOO / compare 的失败原因只被 bm_real.run **print** 出来，
            # 而这里 stdout 被重定向进 StringIO 就丢了——用户看到的只剩
            # 一句 "ImportError: cannot import name 'convert_to_dataset'
            # from 'arviz.data'"，既不知道哪条谱、也不知道哪一步。
            # 所以：① 重定向的同时保留内容，异常时贴进报错；
            # ② 注册 bm_real 的 LOO 失败钩子，把"哪个 K、什么错"记成 reason。
            _cap = io.StringIO()
            # 注意用 setattr：bm_real 是运行时 import 的，直接写属性在
            # 静态检查里会报"模块没有该属性"，也会掩盖真正的拼错。
            setattr(bm_real, "LOO_NOTE_HOOK", _capture_loo_note)
            _cap_loo_note.clear()
            # 只跑一个 K 用 krange='K,K' 而不是 K_force：
            #   · `ks = list(range(lo, hi+1))` 同样只得到 [K]；
            #   · K_force 路径会跳过 `skipped_K` 的初始化（bm_real.py 2910 行只在
            #     非 K_force 分支里赋值），而 3152 行无条件读它 → UnboundLocalError。
            #   · 传 krange 会让 large_k_opt_in=True，顺带避开 2911 行把 hi 降级的
            #     "播种前跳过 K"分支（LARGE_K_MIN=4）。
            if k_force:
                kr = f'{int(k_force)},{int(k_force)}'
            else:
                kr = '1,3'
            # 可选例外（默认关）：只在 API 显式传 grade1_override=true 时生效。
            # 不传时 select_opts=None，面板旧结果的 K 口径逐位不变。
            _sel_opts = None
            if cfg.get('grade1_override'):
                _sel_opts = {'grade1_override': True}
                if cfg.get('dse_mult') is not None:
                    _sel_opts['dse_mult'] = float(cfg['dse_mult'])
            with contextlib.redirect_stdout(_cap):
                best = bm_real.run(str(tmp), krange=kr,
                                   auto_mechanism=True, include_L=None,
                                   kk_mode='warn', flip_im=False, quick=False,
                                   seed=int(cfg.get('seed', bm_real.KW.get('seed', 0))),
                                   likelihood=('perpoint' if sig_mode == 'modulus'
                                               else 'free'),
                                   ref_rwp=False, select_opts=_sel_opts)
            # bm_real.run 只在控制台打印、在落盘 json 里写 k_selection，
            # 返回值本身不带这段 note。要在 reason 里转述第一手剔除原因
            # （「K=3 剔除：Pareto-k>0.7 占 12%」这类），就得自己读回来。
            # 读失败不致命：reason 少一句，不影响任何数值。
            try:
                import json as _json
                _bp = Path(bm_real.OUT) / f'real_{tmp.stem}.json'
                if _bp.exists():
                    _kd = _json.loads(_bp.read_text(encoding='utf-8'))
                    if _kd.get('k_selection'):
                        best['k_selection'] = list(_kd['k_selection'])
            except Exception:
                pass
        except Exception as _exc:
            # 全自动最容易被一句没上下文的 ImportError 掩盖（面板实测）。
            # 把 bm_real 打出来的上下文（哪一步、哪个 K、LOO 错在哪）附上。
            _tail = [ln.strip() for ln in _cap.getvalue().splitlines() if ln.strip()][-6:]
            if _tail:
                raise RuntimeError(f"{type(_exc).__name__}: {_exc}｜"
                                   f"上下文：{' / '.join(_tail)}") from _exc
            raise
        finally:
            setattr(bm_real, "LOO_NOTE_HOOK", None)
            bm_real.KW.clear(); bm_real.KW.update(old_kw)
            bm_real.OUT = old_out
        try: tmp.unlink()
        except OSError: pass

    if not best:
        raise RuntimeError('bmdrt 全自动未返回结果（可能 KK 门禁拒绝或采样失败）')
    include_L = bool(bm_real.detect_L(f, z))

    f_plot = _dense_freq(f)

    def _post_curve(sv, ff=None):
        """按后验样本逐条算 Z 再逐点取中位（不用中位参数拼曲线）。

        ff=None 用于指标（原始实测频点）；传 f_plot 时只生成绘图曲线。
        中位必须对 Re/Im 分量分别取：复数 np.median 按字典序排序，中位
        样本随频率跳变，曲线会呈锯齿状——这与采样预算无关。
        """
        ff = f if ff is None else ff
        nn = len(sv['pi'])
        ii = np.linspace(0, nn-1, min(nn, 400)).astype(int)
        zz = np.array([bm_core.model_z(ff, bm_core.sample_params(sv, int(j),
                                                                 include_L),
                                       include_L=include_L) for j in ii])
        return _median_z(zz)

    cands = [c for c in (best.get('k_candidates') or []) if c.get('s') is not None]

    # bmdrt 自己的 K 若被判 rejected / grade 0（多为采样预算不足），
    # 面板**不再翻盘重挑**：门禁拒绝时按 1% 量级的 rms 差异换 K 没有统计
    # 意义（fast 预算下 K=3 的 rms 只比 K=2 好 0.9%，但 R̂=1.88 未收敛，
    # 后验中位曲线不可信），且会让面板图与 bmdrt 原生六联图选的 K 不一致，
    # 看起来像"拟合出大问题"。改为：直接采用 bmdrt 原生的选择与门禁结论，
    # 状态原样透传；候选 K 仍全部列出（带各自 grade/status），供对比出图。
    st_bm = str(best.get('selection_status') or '')
    gr_bm = best.get('grade')
    note_extra = ''
    _bn = str(cfg.get('budget_note') or '').strip()
    if _bn:
        note_extra += '；采样预算=' + _bn[:80]
    if k_force is not None:
        note_extra = (f'；K 由 LS 预判固定为 {k_force}（fast_k 快速模式，'
                      f'已跳过 bmdrt 的 K 扫描）')
    # 状态只写一次、按 grade 分别归因（_gate_attribution）。
    # 旧写法是 `if st in ('rejected','degraded') or gr == 0` → 一句
    # 「门禁未过，采样预算可能不足，建议加大 warmup/samples」包打天下，
    # 于是出现两种实打实的错判：
    #   · not_compared/grade=2（全自动档 krange='K,K' 时**每条谱都这样**）
    #     被写成「门禁未过」，而 grade=2 是严格通过——状态与分级打架；
    #   · rejected/grade=2 的真实原因是 φζ>1 / Pareto-k / LOO 不可用，
    #     加预算根本救不回来，文案却让用户去加预算。
    # bmdrt 自己的 k_selection note 里已有最准确的原因，这里只补一句
    # 面板口径的短归因，不重复、不编造。
    if st_bm or gr_bm is not None:
        _tag, _why, _fix = _gate_attribution(st_bm, gr_bm)
        if _tag:
            note_extra += ('；bmdrt 选择状态=%s（%s/grade=%s）：%s'
                           % (_tag, st_bm or '—',
                              gr_bm if gr_bm is not None else '—', _why)
                           + (('；' + _fix) if _fix else ''))
    # 原生选择被降级/拒绝时，bmdrt 的 k_selection note 才是第一手原因
    # （它会把「K=3 剔除：Pareto-k>0.7 占 12%」这类具体条目带上来）。
    # 以前面板只转述状态名，用户得去翻 bmdrt 控制台才能知道为什么。
    if st_bm in ('rejected', 'degraded') or gr_bm == 0:
        _kn = [str(x) for x in (best.get('k_selection') or []) if str(x).strip()]
        if _kn:
            note_extra += '；bmdrt 原生说明：' + ' / '.join(x[:120] for x in _kn[:2])
    # LOO/compare 失败时 bm_real 只 print；被吞掉后用户只看到裸 ImportError。
    # 把钩子记下的原因带进 reason，让「elpd 为空」有第一手解释。
    if _cap_loo_note:
        note_extra += '；ELPD 未算出：' + ' / '.join(_cap_loo_note[:2])
    s_use = best['s']
    k_use = int(best.get('K', 0))
    st_use = st_bm
    gr_use = gr_bm
    elpd_use = (float(best['elpd'])
                if np.isfinite(best.get('elpd', np.nan)) else None)

    zpost = _post_curve(s_use)
    zpost_plot = _post_curve(s_use, f_plot)
    mech = best.get('auto_mechanism')
    if isinstance(mech, dict):
        _gate = mech.get('gate') or {}
        mech = {k: v for k, v in mech.items()
                if k in ('status', 'selected', 'family', 'diffusion', 'reason',
                         'choice', 'delta', 'dse', 'diffusion_tried', 'grade')}
        # 2026-12-07：门控按形态路由后，补跑的可能是 Winf（半无限）也可能是
        # Ws（有限长透射）。这两个必须能区分出来，否则用户只看到「补跑了一次
        # 扩散」却不知道补的是哪一支。gate 只挑展示要用的几个标量。
        mech['gate_status'] = _gate.get('status')
        mech['gate_family'] = _gate.get('ws_family')
        mech['gate_term'] = _gate.get('ws_term')
        # bmdrt 的 "Ws" 是半无限，面板叫 "W"：展示层统一成面板口径
        if isinstance(mech.get('diffusion'), str):
            mech['diffusion'] = _from_bmd_diff(mech['diffusion'])
        if isinstance(mech.get('diffusion_tried'), str):
            mech['diffusion_tried'] = _from_bmd_diff(mech['diffusion_tried'])
    params = {'K': k_use,
              'include_L': include_L, 'include_L_source': 'detect_L',
              'selection_status': st_use,
              'selection_tier': best.get('selection_tier'),
              # 落一份统一的参数个数，跨族比较/候选表都用它，不再各算各的
              # （V 族结构与 n/a 族不同，数 params 键会得出互相矛盾的结果）。
              'k_np': n_free_params({'K': k_use, 'include_L': include_L,
                                     'diffusion_bmd': str(
                                         (best.get('auto_mechanism') or {}
                                          ).get('diffusion') or ''),
                                     'Aw': best.get('Aw')}, ''),
              'grade': str(gr_use if gr_use is not None else ''),
              'elpd': elpd_use,
              # 必须和 BMDRT_K* 对照条目同口径：以前这里漏了 unconverged，
              # 于是 bmdrt 原生选的 K 无论 grade 多少都显示"采纳"，而其它
              # K 一旦 grade=0 就标"未收敛对照（不引用）"——0005mA 上就是
              # 最差的 K2（R̂=1.669/ESS=5）被采纳、较好的 K3（R̂=1.031）
              # 被标不引用，判定完全反了。
              'unconverged': int(gr_use or 0) == 0,
              # 采样诊断：既用于“都不可信”档内按健康度排序，也让 verdict
              # 能报出具体越线项（以前只说“未收敛”，用户不知道差多少）。
              'rhat_max': best.get('rhat_max'),
              'bulk_min': best.get('bulk_min'),
              'tail_min': best.get('tail_min'),
              'divergences': best.get('ndiv'),
              'n_draw': best.get('n_draw'),
              'sigma_mode': str(best.get('likelihood') or sig_mode),
              'ls_k_hint': k_hint,
              'k_forced': bool(k_force is not None),
              'auto_mechanism': str(mech)[:300]}
    name = f"BMDRT_AUTO_K{k_use}"
    fits = {name: dict(model=name, params=params, p=None,
                       rmse=_rmse(zpost, z), bic=None,
                       k=int(k_use), zmodel=zpost,
                       zmodel_plot=zpost_plot)}
    fits[name]['rwp'], fits[name]['rwp_w'], fits[name]['acf'] = _resid_quality(zpost, z)

    # 多输出：这次扫过的其他 K 也各给一条后验中位曲线。
    # 以前 grade=0（R̂/ESS 未过）的候选直接不给曲线，结果 V 族常常只剩
    # 采纳那一条，用户没法横向比较 K 值。现在**也生成曲线**，但在 verdict
    # 与 reason 里明确标"未收敛对照、不引用、不参与胜出"——可信度问题用
    # 标注解决，而不是把曲线藏起来。
    dropped = []
    for c in cands:
        k = int(c.get('K') or 0)
        if not k or k == k_use:
            continue
        try:
            zc = _post_curve(c['s'])
            zc_plot = _post_curve(c['s'], f_plot)
        except Exception:
            dropped.append(f"K{k}(后验曲线计算失败)")
            continue
        nm = f'BMDRT_K{k}'
        zp = zc
        fits[nm] = dict(model=nm, p=None, rmse=_rmse(zp, z), bic=None,
                        k=int(c.get('K') or k), zmodel=zp, zmodel_plot=zc_plot,
                        params={'K': k, 'include_L': include_L,
                                'include_L_source': 'detect_L',
                                'selection_status': (
                                    str(c.get('status') or '')
                                    # 内核只给 select_k 的 best 写 status，候选条目
                                    # 是 None → 落成空串，前端“状态”列空白。
                                    # 按 grade 补一个同义值，不新增语义。
                                    or {2: 'converged', 1: 'degraded'}
                                    .get(int(c.get('grade') or 0), 'rejected')),
                                'grade': str(c.get('grade') if c.get('grade') is not None else ''),
                                'elpd': c.get('elpd'),
                                'elpd_diff': c.get('elpd_diff'),
                                # bm_real.compare_models() 用 az.compare 做的
                                # 配对比较结果：rank/dse/weight。以前只透传 elpd，
                                # 面板按绝对值排，和原生"逐点差配对比较"口径不一致。
                                'cmp_rank': c.get('rank'),
                                'dse': c.get('dse'),
                                'cmp_weight': c.get('weight'),
                                'compared': c.get('comparison_performed'),
                                'selection_tier': c.get('selection_tier'),
                                'candidate': True,
                                'unconverged': int(c.get('grade') or 0) == 0,
                                # 与 k_use 条目同口径的采样诊断
                                'rhat_max': c.get('rhat_max'),
                                'bulk_min': c.get('bulk_min'),
                                'tail_min': c.get('tail_min'),
                                'divergences': c.get('ndiv'),
                                'n_draw': c.get('n_draw')})
        fits[nm]['rwp'], fits[nm]['rwp_w'], fits[nm]['acf'] = _resid_quality(zp, z)

    # delta 的基准：全局最好 elpd（az.compare rank=1 那个）。
    # 上一轮改排序时误删了这个定义，导致 bmdrt 拟合报
    # "name 'top' is not defined" —— 补回来。
    # LOO 不可用时内核记 elpd=None（不编造 -1e18），这里必须先滤掉 None，
    # 否则 max(None, ...) 直接 TypeError 把整条谱报废。
    els = [fd['params'].get('elpd') for fd in fits.values()]
    top = max([e for e in els if e is not None], default=None)
    # 排序严格对齐 bm_real.select_k() 的三层口径（不是单一排序键）：
    #   ① 采样分级分池：strict(grade 2) 先于 usable(grade 1)，grade 0 最后
    #   ② 池内按 compare_models() 的 cmp_rank（az.compare 配对比较名次）；
    #      LOO 不可用 / 未参与比较的排最后
    #   ③ 简约优先：只对"更小 K 且 comparison_performed 且
    #      |elpd_diff| < max(2, dse)"的候选生效，按 K 升序
    # 注意：同档判定必须用**配对的 elpd_diff**（以全局最优为基准），
    # 不能拿 |elpd − top| 绝对值差代替——两者口径不同，dse 是逐点差的标准误。
    best_k = None
    for fd in fits.values():
        p = fd['params']
        ti = p.get('selection_tier')
        if (not p.get('unconverged') and p.get('cmp_rank') is not None
                and (ti is None or int(ti) == 2)):   # 基准只在严格池里取
            k = int(fd.get('k') or 0)
            if best_k is None or k < best_k:
                best_k = k
    # 原生 select_k 选出的 best 可能就是简约优先后的小 K；这里用 cmp_rank=1
    # 对应的模型作为"全局最优"基准（az.compare 的 rank 1 即最好）
    top_rank1 = next((fd for fd in fits.values()
                      if fd['params'].get('cmp_rank') == 1), None)
    top_k = int((top_rank1 or {}).get('k') or best_k or 0)

    def _deficit(p):
        ed = p.get('elpd_diff')
        return abs(float(ed)) if ed is not None and np.isfinite(ed) else np.inf

    def _samp_health(p):
        """采样健康度，越小越好；只用于“都不可信”档内的排序。

        grade=0 意味着后验不可靠，而 elpd / dse 正是从这份后验算出来的
        （PSIS-LOO 依赖样本）。此时再按 elpd 排就是把不可信的量的输出
        当成可信的输入——0005mA 上最差的 K2（R̂=1.669/ESS=5）因此置顶。
        这里改成看 R̂ 偏离、ESS 缺口、div 占比三项，量纲归一到同一量级。
        """
        def _f(x):
            try:
                x = float(x)
                return x if np.isfinite(x) else None
            except (TypeError, ValueError):
                return None
        r, b, t = _f(p.get('rhat_max')), _f(p.get('bulk_min')), _f(p.get('tail_min'))
        d, nd = _f(p.get('divergences')), _f(p.get('n_draw'))
        pen = 0.0
        if r is not None:
            pen += max(0.0, r - 1.0) * 100.0          # R̂ 1.669 → 66.9
        if b is not None:
            pen += 400.0 / max(b, 1.0)                # ESS 5 → 80
        if t is not None:
            pen += 400.0 / max(t, 1.0)                # ESS 38 → 10.5
        if d is not None and nd:
            pen += 100.0 * d / nd                     # div 占比
        return pen

    # _samp_brief 在模块级定义（merge 路径也用它），此处直接引用。

    def _cmp_key(kv):
        nm, fd = kv
        p = fd['params']
        tier = p.get('selection_tier')
        grade0 = (bool(p.get('unconverged'))
                  or str(p.get('selection_status') or '') == 'rejected'
                  or (tier is not None and int(tier) == 0))
        rk = p.get('cmp_rank')
        # 简约优先：只在**同一采样档内**、更小 K、参与过比较、
        # |elpd_diff| < max(2,dse) 时把小 K 提前。跨档（严格 vs 可用）不比较。
        ti = int(tier) if tier is not None else 2
        simple = (ti == 2 and int(fd.get('k') or 0) < top_k
                  and bool(p.get('compared'))
                  and p.get('dse') is not None
                  and _deficit(p) < max(2.0, float(p['dse'])))
        # 不可信档（grade0）内先按采样健康度排，可信档内该键恒为 0，
        # 排序仍完全由 tier / cmp_rank / 简约规则决定——不改变合格候选的名次。
        health = _samp_health(p) if grade0 else 0.0
        return (grade0, health, ti,
                rk is None,
                0 if simple else 1,
                int(fd.get('k') or 0) if simple else 0,
                int(rk) if rk is not None else 10 ** 6,
                -(p.get('elpd') if p.get('elpd') is not None else -1e18))
    ordered = sorted(fits.items(), key=_cmp_key)
    # V 族候选保留：原来 1.5 倍 + 最多 3 条，常常只剩 K2 一条——
    # 用户看到"判到 V 族却没几条 V 曲线"，无法横向比较 K 值。
    # 放宽到 3 倍 Rwp_w、最多 5 条（V 支本来最多 K1–K4，不会再多）。
    best_rwp = min([v.get('rwp_w', np.inf) for v in fits.values()],
                   default=np.inf)
    keep = []
    for nm, fd in ordered:
        if nm == name:
            keep.append(nm)
            continue
        rwp = fd.get('rwp_w', np.nan)
        # 未收敛对照不受 Rwp 门槛拦（它本来就不参与胜出，留作横向比较）
        if (not fd['params'].get('unconverged') and np.isfinite(rwp)
                and rwp > max(best_rwp*3.0, best_rwp+0.6)):
            continue
        keep.append(nm)
        if len(keep) >= 5:
            break
    keep = list(dict.fromkeys([name] + keep))[:6]

    def _verdict_of(nm, p):
        """候选表标签（委托模块级 _row_verdict，与 merge 路径同口径）。"""
        return _row_verdict(nm, p, name)

    ranking = []
    for nm in keep:
        fd = fits[nm]
        e = fd['params'].get('elpd')
        ranking.append(dict(model=nm, metric='ELPD',
                            value=(round(e, 1) if e is not None else None),
                            delta=(round(e-top, 1)
                                   if (e is not None and top is not None) else None),
                            k=fd.get('k'),
                            rmse=round(fd['rmse'], 5),
                            rwp=(round(float(fd['rwp']), 3)
                                 if np.isfinite(fd.get('rwp', np.nan)) else None),
                            acf=(round(float(fd['acf']), 3)
                                 if np.isfinite(fd.get('acf', np.nan)) else None),
                            alarm=_acf_note(fd.get('acf')),
                            verdict=_verdict_of(nm, fd['params']),
                            **_rank_diag(fd)))
    note = 'bmdrt 全自动（K 扫描 + W/扩散门 + detect_L，选 K/门禁与 bmdrt 原版一致）'
    if sig_mode == 'modulus':
        note += ('；噪声口径=逐点固定 2%·|Z|（bm_real perpoint，σ 不采样；'
                 '与自由 σ 的 ELPD/rms/acf 不可直接比）')
    else:
        note += '；噪声口径=自由 σ（bmdrt 原版）'
    if len(ranking) > 1:
        note += f'；保留 {len(ranking)} 个 K 候选（按 ELPD 排序）'
    if dropped:
        note += '；剔除无曲线候选：' + '、'.join(dropped)
    note += note_extra
    if route_note:
        note += '；' + route_note
    dec = dict(chosen=name, reason=note, winner=name, dbic=None,
               ranking=ranking, keep=keep,
               family_route=(route or ('V only' if not na_models else 'both')))
    dec = _attach_state(dec, models, f=f, z=z)
    out = dict(f=f, fplot=f_plot, z=z, fits=fits, dec=dec, chosen=name,
               Rs_hf=float(np.median(z.real[-3:])),
               Rpol=float(z.real[0]-np.median(z.real[-3:])),
               f_peak=float(f[np.argmax(-z.imag)]))
    if na_models:
        out = _merge_bmdrt_families(out, f, z, na_models, cfg)
    return out

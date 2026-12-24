# -*- coding: utf-8 -*-
"""D7.3 阶段 B：完善的跨拓扑验证（只读研究，不改生产、不改 1.8）。

分组（分别报告）：
  A 严格去 L 对应模型（仅 V-K*-L → 去尾部 -L；P 族无严格对应 → A 为空并注明）
  B 最强可采纳非 L（可采纳集合中 rwp_w 最小非 L）
  C 被硬门排除但拟合最强的竞争模型（仅诊断 CV，不进主裁决、不做重拟合 bootstrap）

CV：guard band 每端 0.3 dec（永远留在训练集），K=4 内部连续块折；
    主 embargo 4 点/侧，敏感性 8 点/侧。
拟合：纯训练集两阶段——粗 16 起点（松收敛）→ 精修 ≤5 个盆地（严收敛）；
    盆地 >3 时追加到 32 起点；仍不稳定标 optimization_unstable，不进投票。
    训练权重 wt=1/max(|Z_train|, floor_train)，测试权重用测试点自身 |Z|。

Bootstrap：
  主分析 training_perturbation_ci：固定测试块；每折共同参考模型 =
  “两模型中原始训练 rss_w 更小者”（预设规则）；参考训练残差定义为 (z_tr - zref_tr)
  去复均值后按块长 b=4 循环块重采样，加到 zref_tr 生成 z_boot（E[z_boot]=zref_tr），
  同一份 z_boot 分别拟合两个模型（3 起点局部 LS），在原始测试块上算误差差。
  参考训练 wrms>5% → bootstrap_reference_unreliable。
  B=300（首轮探索）。辅助：oof_paired_block_bootstrap_ci（b=2/4/8，B=2000，近似）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

for _k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
           'NUMEXPR_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
    os.environ.setdefault(_k, '1')

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
OUT = BANK / 'staged_d7_3_b.json'

TARGETS = {
    'synth140': ['S069_arcRL_v8', 'S073_arc3RL_v2', 'S076_arc3RL_v5'],
    'real45': ['MoO3-OER-0.8V', 'MoO3-OER-0.9V', 'MoO3-环氧化-0.7V'],
}
GUARD_DEC = 0.3
K_FOLDS = 4
CONFIGS = dict(main=dict(embargo=4), sens_emb8=dict(embargo=8), sens_emb0=dict(embargo=0))
B_REFIT = 300
B_OOF = 2000
B_REFIT_BLOCK = 4
BLOCK_SENS = (2, 4, 8)   # 4 为主裁决块长；2/8 作块长敏感性（报告并列）
COARSE_N = 16
REFINE_BASINS = 5


# ---------------------------------------------------------------------------
# 基础拟合工具
# ---------------------------------------------------------------------------
def _bounds_tf(model, w, z):
    import numpy as np
    import fit_models as fm
    from fit_core import LOGSPACE_FIT, _param_transform
    m = fm.MODELS[model]
    b = m['bounds'](w, z) if callable(m['bounds']) else m['bounds']
    lo = np.array(b[0], float)
    hi = np.array(b[1], float)
    tf = _param_transform(m, lo, hi, enabled=LOGSPACE_FIT)
    return m, lo, hi, tf


def _lsq(m, tf, w, z, wt, y0, strict=True):
    import numpy as np
    from scipy.optimize import least_squares
    lo_e, hi_e = tf['lo_e'], tf['hi_e']
    npar = m['nparam']
    max_nfev = (int(min(3000, max(1000, 200 * npar))) if strict
                else int(min(1500, max(500, 100 * npar))))

    def resid(y):
        p = tf['decode'](y)
        with np.errstate(all='ignore'):
            r = (m['z'](w, p) - z) * wt
        r = np.concatenate([r.real, r.imag])
        if not np.all(np.isfinite(r)):
            raise FloatingPointError('non-finite')
        return r

    sol = least_squares(resid, np.clip(y0, lo_e, hi_e), bounds=(lo_e, hi_e),
                        max_nfev=max_nfev,
                        xtol=(1e-9 if strict else 1e-6),
                        ftol=(1e-9 if strict else 1e-6),
                        gtol=(1e-9 if strict else 1e-6), x_scale='jac')
    ok = bool(getattr(sol, 'success', True)) and int(getattr(sol, 'status', 1)) != 0
    return dict(cost=float(sol.cost), p=tf['decode'](sol.x).copy(), converged=ok)


def _fit_strict(model, w, z, wt, start_ps):
    """bootstrap 局部多起点精修（拍板建议 3 起点：点估计 + 2 个固定扰动起点）。

    起点 1 为原训练折点估计 p0；起点 2/3 在变换（log10 或原空间）坐标上加减固定步长：
      - log10 参数：±0.15（约 ±41% 乘性扰动，覆盖局部盆地内的参数跳动）
      - 线性参数（n、Rs、σ 等）：±5% 参数域宽度
    从 3 个起点分别局部最小二乘，取收敛解中 cost 最小者；均不收敛则返回 converged=False。
    max_nfev 限制保证预算可控；非有限残差用大罚向量代替抛异常，避免试探步直接中止。
    """
    import numpy as np
    from scipy.optimize import least_squares
    m, lo, hi, tf = _bounds_tf(model, w, z)
    lo_e, hi_e = tf['lo_e'], tf['hi_e']
    p0 = np.asarray(start_ps[0], float)
    y_base = np.clip(tf['encode'](p0), lo_e, hi_e)
    step = np.where(tf['mask'], 0.15, 0.05 * np.maximum(hi_e - lo_e, 1e-3))
    y_starts = [y_base,
                np.clip(y_base + step, lo_e, hi_e),
                np.clip(y_base - step, lo_e, hi_e)]
    npar = m['nparam']
    max_nfev = int(min(200, max(80, 25 * npar)))
    nres = 2 * len(z)

    def resid(y):
        pp = tf['decode'](y)
        with np.errstate(all='ignore'):
            r = (m['z'](w, pp) - z) * wt
        r = np.concatenate([r.real, r.imag])
        if not np.all(np.isfinite(r)):
            return np.full(nres, 1e3, dtype=float)
        return r

    best = None
    best_conv = None
    for ys in y_starts:
        try:
            sol = least_squares(resid, ys, bounds=(lo_e, hi_e), max_nfev=max_nfev,
                                xtol=1e-6, ftol=1e-6, gtol=1e-6, x_scale='jac')
        except Exception:
            continue
        ok = bool(getattr(sol, 'success', True)) and int(getattr(sol, 'status', 1)) != 0
        cand = dict(p=tf['decode'](sol.x), rss_w=2.0 * float(sol.cost),
                    cost=float(sol.cost), converged=ok, n_starts=3)
        if best is None or cand['cost'] < best['cost']:
            best = cand
        if ok and (best_conv is None or cand['cost'] < best_conv['cost']):
            best_conv = cand
    return best_conv or best


def _param_dist(y_a, y_b):
    import numpy as np
    a = np.asarray(y_a, float); b = np.asarray(y_b, float)
    return float(np.sqrt(np.mean((a - b) ** 2)))


def _two_stage_fit(model, w_tr, z_tr, seed=12345):
    """两阶段起点（基于生产 fit_core.fit_one）：粗 16 → 精修 ≤5 盆地 → 必要时追加 16。"""
    import numpy as np
    import fit_core
    from fit_core import _weights_for_z
    fit_core.EARLY_MIN_STARTS = 9999      # 禁止早停，跑满预算
    wt = _weights_for_z(z_tr)
    # 粗搜索：fit_one 内部按 P 族多尺度随机起点（只含训练集 init + 训练集随机扰动）
    c = fit_core.fit_one(w_tr, z_tr, model, n_starts=COARSE_N, seed=seed,
                         diag=False, p0_extra=None)
    cps = [np.asarray(p, float) for p in (c.get('all_starts_p') if c.get('all_starts_p') is not None else [])]
    ccs = [float(x) for x in (c.get('all_starts_cost') if c.get('all_starts_cost') is not None else [])]
    order = sorted(range(len(ccs)), key=lambda i: ccs[i])
    m, lo, hi, tf = _bounds_tf(model, w_tr, z_tr)

    def basin_reps(idxs):
        reps = []
        for i in idxs:
            p = cps[i]
            if all(_param_dist(tf['encode'](p), tf['encode'](q)) > 0.5 for q in reps):
                reps.append(p)
            if len(reps) >= REFINE_BASINS:
                break
        return reps

    reps = basin_reps(order)
    if not reps:
        reps = [np.asarray(c['p'], float)]

    def refine_from(ref_ps, n_rand, s_off):
        p0_extra = [np.asarray(p, float) for p in ref_ps]
        out = fit_core.fit_one(w_tr, z_tr, model,
                               n_starts=len(ref_ps) + n_rand, seed=seed + s_off,
                               diag=False, p0_extra=p0_extra)
        zp = np.asarray(out['p'], float)
        rss = float(np.sum(np.abs((out['zmodel'] - z_tr) * wt) ** 2))
        # 收集精修后的各起点解（all_starts_p）与 cost
        allp = [np.asarray(p, float) for p in (out.get('all_starts_p') if out.get('all_starts_p') is not None else [])]
        allc = [float(x) for x in (out.get('all_starts_cost') if out.get('all_starts_cost') is not None else [])]
        pairs = sorted(zip(allc, allp), key=lambda t: t[0])
        return zp, rss / 2.0, pairs

    p_best, cost_best, refined_pairs = refine_from(reps, 3, 0)
    n_refined = len(reps) + 3
    n_extra = 0
    # 盆地计数（基于粗+精修后所有起点解）
    def basins_from(pairs):
        cnt_c0 = pairs[0][0] if pairs else cost_best
        close = [p for cst, p in pairs if cst <= cnt_c0 * 1.02]
        basins = []
        for p in close:
            if all(_param_dist(tf['encode'](p), tf['encode'](q)) > 0.5 for q in basins):
                basins.append(p)
        return basins, close

    # 合并粗与精修起点解一起判盆地
    comb_pairs = sorted([(cst, p) for cst, p in zip(ccs, cps)] + refined_pairs,
                        key=lambda t: t[0])
    basins, _ = basins_from(comb_pairs)
    if len(basins) > 3:
        p_best2, cost_best2, rp2 = refine_from(
            [r for r in [np.asarray(p_best)]], 15, 1000)
        n_extra = 16
        n_refined += len(rp2)
        comb_pairs = sorted(comb_pairs + rp2, key=lambda t: t[0])
        if cost_best2 < cost_best:
            p_best, cost_best = p_best2, cost_best2
        basins, _ = basins_from(comb_pairs)
    near_best = sum(1 for cst, _ in comb_pairs if cst <= cost_best * 1.01)
    opt_unstable = bool(len(basins) > 3 or (n_extra > 0 and near_best < 2))
    # 第二个不同盆地 cost
    second_diff = next((cst for cst, p in comb_pairs
                       if cst > cost_best * 1.005
                       and _param_dist(tf['encode'](p), tf['encode'](p_best)) > 0.5), None)
    second = second_diff if second_diff is not None else cost_best
    return dict(
        p=p_best, cost=cost_best, rss_w=2.0 * cost_best,
        best_train_objective=cost_best, second_best_train_objective=second,
        basin_count=len(basins),
        optimization_stable=not opt_unstable, optimization_unstable=opt_unstable,
        n_starts_coarse=COARSE_N, n_starts_refined=n_refined,
        n_starts_total=COARSE_N + n_refined,
        n_extra_starts=n_extra,
    )


def _test_metrics_by_name(name, w_te, z_te, p):
    import numpy as np
    import fit_models as fm
    m = fm.MODELS[name]
    zm = m['z'](w_te, p)
    se = np.abs(zm - z_te) ** 2 / np.abs(z_te) ** 2
    re = (zm.real - z_te.real) / np.abs(z_te)
    im = (zm.imag - z_te.imag) / np.abs(z_te)
    return dict(mean_se=float(np.mean(se)),
                wrms_pct=round(float(np.sqrt(np.mean(se)) * 100), 4),
                re_rms_pct=round(float(np.sqrt(np.mean(re ** 2)) * 100), 4),
                im_rms_pct=round(float(np.sqrt(np.mean(im ** 2)) * 100), 4))


def _block_boot(d, b, B=B_OOF, seed=999):
    import numpy as np
    d = np.asarray(d, float)
    n = len(d)
    if n < 4:
        return None
    rng = np.random.default_rng(seed)
    nb = int(np.ceil(n / b))
    vals = np.empty(B)
    for i in range(B):
        st = rng.integers(0, n, size=nb)
        vals[i] = np.mean(np.concatenate([d[s:s + b] for s in st])[:n])
    lo, hi = np.percentile(vals, [2.5, 97.5])
    return dict(mean=float(np.mean(d)), ci_lo=float(lo), ci_hi=float(hi),
                prob_L_better=float(np.mean(vals < 0)),
                n_eff_blocks=round(float(n / b), 2))


def _make_folds(f, guard_dec, K, embargo):
    import numpy as np
    lf = np.log10(f)
    n = len(f)
    lo_lim, hi_lim = lf.min() + guard_dec, lf.max() - guard_dec
    internal = np.where((lf >= lo_lim) & (lf <= hi_lim))[0]
    i_lo, i_hi = internal[0], internal[-1]
    l_min, l_max = lf[i_lo], lf[i_hi]
    edges = l_min + np.arange(K + 1) * (l_max - l_min) / K
    n_guard_low = int(np.sum(lf < lo_lim))
    n_guard_high = int(np.sum(lf > hi_lim))
    folds = []
    for k in range(K):
        te = np.where((lf >= edges[k]) &
                      (lf <= edges[k + 1] if k == K - 1 else lf < edges[k + 1]))[0]
        te = np.intersect1d(te, internal)
        # embargo 只在内部验证区内部生效，绝不删除 guard band 锚点
        excl_lo = max(int(internal[0]), int(te[0]) - embargo)
        excl_hi = min(int(internal[-1]) + 1, int(te[-1]) + 1 + embargo)
        keep = np.ones(n, bool)
        keep[excl_lo:excl_hi] = False
        tr = np.where(keep)[0]
        embargo_pts = excl_hi - excl_lo - len(te)
        lf_tr = lf[tr]
        max_gap_dec = float(np.max(np.diff(lf_tr))) if len(lf_tr) > 1 else None
        folds.append(dict(k=k, tr=tr.tolist(), te=te.tolist(),
                          n_train=int(len(tr)), n_test=int(len(te)),
                          n_embargo=int(embargo_pts), max_train_gap_dec=(round(max_gap_dec, 4) if max_gap_dec else None),
                          n_guard_low=n_guard_low, n_guard_high=n_guard_high,
                          train_frequency_range=[float(f[tr[0]]), float(f[tr[-1]])],
                          test_frequency_range=[float(f[te[0]]), float(f[te[-1]])]))
    return folds


# ---------------------------------------------------------------------------
# 拟合任务（每个 (spectrum, cfg, fold, model) 一个任务，独立并行）
# ---------------------------------------------------------------------------
def _fit_fold_task(task):
    try:
        w, z, model, fold = task['w'], task['z'], task['model'], task['fold']
        import numpy as np
        tr = np.asarray(fold['tr'], int); te = np.asarray(fold['te'], int)
        w_tr, z_tr = np.asarray(w, float)[tr], np.asarray(z, complex)[tr]
        w_te, z_te = np.asarray(w, float)[te], np.asarray(z, complex)[te]
        import fit_models as fm
        r = _two_stage_fit(model, w_tr, z_tr, seed=12345 + fold['k'] * 100)
        if r is None:
            return task['key'], dict(model=model, fold_id=fold['k'],
                                     failed=True, test_score=None)
        t = _test_metrics_by_name(model, w_te, z_te, r['p'])
        npar = fm.MODELS[model]['nparam']
        lag = task.get('corr_lag') or 2
        audit = dict(
            fold_id=fold['k'],
            train_frequency_range=fold['train_frequency_range'],
            test_frequency_range=fold['test_frequency_range'],
            n_train=fold['n_train'], n_test=fold['n_test'],
            n_embargo=fold['n_embargo'], max_train_gap_dec=fold.get('max_train_gap_dec'),
            n_guard_low=fold['n_guard_low'], n_guard_high=fold['n_guard_high'],
            n_parameters=int(npar),
            effective_block_count=round(fold['n_train'] / max(2 * lag, 1), 2),
            n_starts_coarse=r['n_starts_coarse'],
            n_starts_refined=r['n_starts_refined'],
            n_starts_total=r['n_starts_total'],
            n_extra_starts=r['n_extra_starts'],
            best_train_objective=r['best_train_objective'],
            second_best_train_objective=r['second_best_train_objective'],
            basin_count=r['basin_count'],
            optimization_stable=r['optimization_stable'],
            optimization_unstable=r['optimization_unstable'],
            test_score=t,
            seed=12345 + fold['k'] * 100,
        )
        return task['key'], dict(model=model, fold_id=fold['k'], failed=False,
                                 p=r['p'].tolist(), rss_w=r['rss_w'],
                                 cost=r['cost'], audit=audit, test=t)
    except Exception:
        return task['key'], dict(failed=True, error=traceback.format_exc()[-600:])


# ---------------------------------------------------------------------------
# 重拟合 bootstrap（每个 pair 一个任务，内部逐折 B=300）
# ---------------------------------------------------------------------------
def _bootstrap_chunk(task):
    """计算一个 pair/block 的一段 replicate（B 个重采样），返回逐折 replicate 列表供合并。

    残差定义（修正符号）：r_resid = z_tr - zref_tr（观测−模型），复均值归零；
    z_boot = zref_tr + r_boot ⇒ E[z_boot] = zref_tr，无系统性偏移。
    """
    try:
        import numpy as np
        w = np.asarray(task['w'], float); z = np.asarray(task['z'], complex)
        L_model, nonL_model = task['L'], task['nonL']
        folds = task['folds']; fpts = task['fold_pts']
        B = task.get('B', 50); b_len = task.get('block', B_REFIT_BLOCK)
        rng = np.random.default_rng(task['seed'])
        reps_by_fold = {}
        fold_meta = []
        for fidx, fs in enumerate(folds):
            if L_model not in fpts[fidx] or nonL_model not in fpts[fidx]:
                return task['chunk_key'], dict(error=f'missing fold point estimate in fold {fs["k"]}')
            tr = np.asarray(fs['tr'], int); te = np.asarray(fs['te'], int)
            w_tr, z_tr = w[tr], z[tr]
            from fit_core import _weights_for_z
            wt_tr = _weights_for_z(z_tr)
            cands = []
            for mdl in (L_model, nonL_model):
                p0 = np.asarray(fpts[fidx][mdl], float)
                import fit_models as fm
                zz = fm.MODELS[mdl]['z'](w_tr, p0)
                r = (zz - z_tr) * wt_tr
                rss = float(np.sum(np.abs(r) ** 2))
                wrms = float(np.sqrt(np.mean(np.abs(zz - z_tr) ** 2 / np.abs(z_tr) ** 2)))
                cands.append((rss, mdl, zz, wrms))
            cands.sort(key=lambda x: (round(x[0], 12),))
            rss_ref, ref_m, zref_tr, ref_wrms = cands[0]
            ref_unrel = bool(ref_wrms > 0.05)
            # 观测 − 模型残差，去复均值（标准残差 bootstrap 定义）
            r_resid = (z_tr - zref_tr)
            r_resid = r_resid - r_resid.mean()
            ntr = len(tr)
            pL0 = np.asarray(fpts[fidx][L_model], float)
            pN0 = np.asarray(fpts[fidx][nonL_model], float)
            spsL = [pL0]
            spsN = [pN0]
            reps = np.full(B, np.nan)
            n_fail_L = n_fail_N = 0
            for bi in range(B):
                nb = int(np.ceil(ntr / b_len))
                st = rng.integers(0, ntr, size=nb)
                idx = (st[:, None] + np.arange(b_len)[None, :]).ravel() % ntr
                r_boot = r_resid[idx][:ntr]   # 循环块 wrap，保证长度 = ntr
                z_boot = zref_tr + r_boot
                rL = _fit_strict(L_model, w_tr, z_boot, wt_tr, spsL)
                rN = _fit_strict(nonL_model, w_tr, z_boot, wt_tr, spsN)
                badL = rL is None or not rL.get('converged')
                badN = rN is None or not rN.get('converged')
                if badL or badN:
                    if badL:
                        n_fail_L += 1
                    if badN:
                        n_fail_N += 1
                    continue
                tL = _test_metrics_by_name(L_model, w[te], z[te], rL['p'])
                tN = _test_metrics_by_name(nonL_model, w[te], z[te], rN['p'])
                reps[bi] = tL['mean_se'] - tN['mean_se']
            reps_by_fold[str(fidx)] = reps.tolist()
            fold_meta.append(dict(
                fold_id=fs['k'], reference_model=ref_m,
                reference_train_wrms_pct=round(ref_wrms * 100, 4),
                bootstrap_reference_unreliable=ref_unrel,
                n_boot_fail_L=n_fail_L, n_boot_fail_N=n_fail_N,
            ))
        return task['chunk_key'], dict(
            pair_key=task['pair_key'], chunk_id=task['chunk_id'],
            reps_by_fold=reps_by_fold, fold_meta=fold_meta)
    except Exception:
        return task['chunk_key'], dict(pair_key=task.get('pair_key'), error=traceback.format_exc()[-600:])


def _aggregate_boot_chunks(chunks, meta_base):
    """合并同一 pair/block 的所有 chunk 的 replicate，计算 pooled 区间与重尾指标。"""
    import numpy as np
    chunks = sorted(chunks, key=lambda c: c['chunk_id'])
    n_folds = meta_base['n_folds_total']
    per_fold = []
    reps_cat = {}
    for fidx in range(n_folds):
        arr = np.concatenate([np.asarray(c['reps_by_fold'][str(fidx)], float) for c in chunks]) \
            if chunks else np.array([])
        reps_cat[fidx] = arr
        fm0 = chunks[0]['fold_meta'][fidx] if chunks else {}
        ok = np.isfinite(arr)
        a = arr[ok]
        n_fail_L = sum(c['fold_meta'][fidx]['n_boot_fail_L'] for c in chunks)
        n_fail_N = sum(c['fold_meta'][fidx]['n_boot_fail_N'] for c in chunks)
        per_fold.append(dict(
            fold_id=fm0.get('fold_id'), reference_model=fm0.get('reference_model'),
            reference_train_wrms_pct=fm0.get('reference_train_wrms_pct'),
            bootstrap_reference_unreliable=fm0.get('bootstrap_reference_unreliable', True),
            n_boot_ok=int(ok.sum()), n_boot_fail_L=int(n_fail_L), n_boot_fail_N=int(n_fail_N),
            mean_diff=(float(a.mean()) if a.size else None),
            ci_lo=(float(np.percentile(a, 2.5)) if a.size >= 20 else None),
            ci_hi=(float(np.percentile(a, 97.5)) if a.size >= 20 else None),
            median=(float(np.median(a)) if a.size else None),
            iqr=(float(np.percentile(a, 75) - np.percentile(a, 25)) if a.size else None),
            q05=(float(np.percentile(a, 5)) if a.size else None),
            q95=(float(np.percentile(a, 95)) if a.size else None),
        ))
    rel_idx = [i for i, pf in enumerate(per_fold) if not pf['bootstrap_reference_unreliable']]
    if rel_idx:
        mat = np.array([reps_cat[i] for i in rel_idx])
        # 任一可靠折该 replicate 失败则整体剔除（配对完整性）
        good_col = np.all(np.isfinite(mat), axis=0)
        pooled = np.mean(mat, axis=0)[good_col]
        pooled = pooled[np.isfinite(pooled)]
    else:
        pooled = np.array([])
    ci = ([float(np.percentile(pooled, 2.5)), float(np.percentile(pooled, 97.5))]
          if pooled.size >= 20 else None)
    if pooled.size >= 20:
        q01, q05, q25, q50, q75, q95, q99 = [float(x) for x in np.percentile(
            pooled, [1, 5, 25, 50, 75, 95, 99])]
        iqr = q75 - q25
        heavy = bool(max(q99 - q50, q50 - q01) > 8 * max(iqr, 1e-12))
        rng_m = np.random.default_rng(20261225)
        med_samples = np.median(
            rng_m.choice(pooled, size=(2000, pooled.size), replace=True), axis=1)
        mci = [float(np.percentile(med_samples, 2.5)),
               float(np.percentile(med_samples, 97.5))]
        med_val = q50
    else:
        q01 = q05 = q25 = q50 = q75 = q95 = q99 = iqr = None
        heavy = None
        mci = None
        med_val = (float(np.median(pooled)) if pooled.size else None)
    return dict(
        L_model=meta_base['L_model'], nonL_model=meta_base['nonL_model'],
        cfg=meta_base['cfg'], B_requested=meta_base['B_requested'], block_length=meta_base['block_length'],
        method='training_perturbation_ci（固定测试块；r_resid=观测−参考模型残差去均值；同一份 z_boot 两模型重拟合）',
        heavy_tail_rule='max(q99-q50, q50-q01) > 8*IQR（双侧）；heavy 时要求均值分位区间与中位数区间同号才定 boot_dir',
        n_reliable_folds=len(rel_idx), n_folds_total=n_folds,
        n_replicates_total=sum(len(c['reps_by_fold'].get('0', [])) for c in chunks),
        n_pooled_complete=int(pooled.size),
        pooled_mean_diff=(float(np.mean(pooled)) if pooled.size else None),
        reliable_pooled_ci=ci, median_diff=med_val, median_ci=mci,
        q01=q01, q05=q05, q95=q95, q99=q99, iqr=iqr, heavy_tail=heavy,
        prob_L_better=(float(np.mean(pooled < 0)) if pooled.size else None),
        per_fold=per_fold,
    )


def _cv_dir_from_rows(rows):
    """统一 CV 方向规则（主配置与 embargo 敏感性共用）：剔除失败/不稳定/不可区分折。"""
    valid = []
    n_bad = 0
    for f in rows:
        bad_fit = bool(f.get('L_failed') or f.get('N_failed')
                       or f.get('L_unstable') or f.get('N_unstable'))
        if bad_fit:
            n_bad += 1
            continue
        if f.get('fold_non_discriminative'):
            continue
        w = f.get('fold_winner') or ('L' if f['L_mean_se'] < f['N_mean_se'] else 'nonL')
        valid.append(w)
    cv_dir = ('L' if valid and valid.count('L') == len(valid) else
              'nonL' if valid and valid.count('nonL') == len(valid) else
              'mixed' if len(valid) >= 2 else 'inconclusive')
    return valid, cv_dir, n_bad


def _cv_rows_for_cfg(fits_out, tag, cname, folds, L_model, N_model):
    rows = []
    for fl in folds:
        rL = fits_out[(tag, cname, fl['k'], L_model)]
        rN = fits_out[(tag, cname, fl['k'], N_model)]
        l_fail = bool(rL.get('failed')); n_fail = bool(rN.get('failed'))
        nd = False
        if not l_fail and not n_fail:
            denom = max(rL['rss_w'], rN['rss_w'], 1e-30)
            nd = abs(rL['rss_w'] - rN['rss_w']) / denom < 0.005
        rows.append(dict(
            fold_id=fl['k'], n_train=fl['n_train'], n_test=fl['n_test'],
            max_train_gap_dec=fl.get('max_train_gap_dec'),
            L_failed=l_fail, N_failed=n_fail,
            L_unstable=bool((rL.get('audit') or {}).get('optimization_unstable')),
            N_unstable=bool((rN.get('audit') or {}).get('optimization_unstable')),
            fold_non_discriminative=nd,
            L_wrms=(None if l_fail else rL['test']['wrms_pct']),
            N_wrms=(None if n_fail else rN['test']['wrms_pct']),
            L_mean_se=(None if l_fail else rL['test']['mean_se']),
            N_mean_se=(None if n_fail else rN['test']['mean_se']),
            fold_winner=(None if (l_fail or n_fail or nd) else
                         ('L' if rL['test']['mean_se'] < rN['test']['mean_se'] else 'nonL')),
        ))
    return rows


def _preferred_category(res):
    """映射到传给 preferred_simpler_decision 的 verdict 标签。

    L_consistent/L_cv_only/nonL_consistent 直接透传；optimization_unstable 与 nonL_cv_only
    原样保留（preferred_simpler_decision 对它们返回 None 且 policy_fallback=False）；
    CV 与 bootstrap 冲突（conflict_*）归入 inconclusive（是否标 policy_fallback 由 cons_pref 决定）。
    """
    if res in ('L_consistent', 'L_cv_only', 'nonL_consistent',
               'optimization_unstable', 'nonL_cv_only', 'fold_non_discriminative'):
        return res
    if res.startswith('conflict_'):
        return 'inconclusive'
    return 'inconclusive'


def _verdict_for_pair(cv_pair, boot, group):
    """单对手组（A 或 B）内一对 (L vs 非L) 的结果。"""
    # CV 统计（主配置）：排除 optimization_unstable / failed / fold_non_discriminative 的折
    valid_folds, cv_dir, _ = _cv_dir_from_rows(cv_pair['folds'])
    # 失败/不稳定折比例过高 → 不能算赢
    n_bad = sum(1 for f in cv_pair['folds']
                if f['L_failed'] or f['N_failed'] or f['L_unstable'] or f['N_unstable'])
    if n_bad > len(cv_pair['folds']) / 2:
        return dict(opponent_group=group, nonL_model=cv_pair['nonL_model'],
                    result='optimization_unstable',
                    preferred_category='optimization_unstable',
                    reason='optimization_unstable_or_failed_majority',
                    cv_dir=cv_dir, cv_valid_folds=valid_folds, bootstrap=boot,
                    oof_bootstrap=cv_pair['oof_bootstrap'],
                    cv_folds=cv_pair['folds'])
    # bootstrap 方向（主分析 b=4）
    ci = (boot or {}).get('reliable_pooled_ci')
    n_rel = (boot or {}).get('n_reliable_folds') or 0
    mci = (boot or {}).get('median_ci')
    heavy = (boot or {}).get('heavy_tail')
    if ci is None or n_rel == 0:
        boot_dir = 'inconclusive'
    elif ci[1] < 0:
        boot_dir = 'L' if (not heavy or (mci and mci[1] < 0)) else 'uncertain'
    elif ci[0] > 0:
        boot_dir = 'nonL' if (not heavy or (mci and mci[0] > 0)) else 'uncertain'
    else:
        boot_dir = 'uncertain'
    if cv_dir == 'L' and boot_dir == 'L':
        res = 'L_consistent'
    elif cv_dir == 'nonL' and boot_dir == 'nonL':
        res = 'nonL_consistent'
    elif cv_dir == 'L' and boot_dir == 'uncertain':
        res = 'L_cv_only'
    elif cv_dir == 'nonL' and boot_dir == 'uncertain':
        res = 'nonL_cv_only'
    elif boot_dir == 'inconclusive' and cv_dir == 'L':
        res = 'L_cv_only'
    elif boot_dir == 'inconclusive' and cv_dir == 'nonL':
        res = 'nonL_cv_only'
    else:
        res = 'inconclusive' if cv_dir == 'inconclusive' else f'conflict_cv_{cv_dir}_boot_{boot_dir}'
    return dict(opponent_group=group, nonL_model=cv_pair['nonL_model'],
                result=res, preferred_category=_preferred_category(res), cv_dir=cv_dir,
                cv_valid_folds=valid_folds, boot_dir=boot_dir,
                bootstrap=boot, oof_bootstrap=cv_pair['oof_bootstrap'],
                cv_folds=cv_pair['folds'])


# ---------------------------------------------------------------------------
# 汇总主 worker（先并行拟合各模型各折，再并行各 pair bootstrap）
# ---------------------------------------------------------------------------
def _load_tasks():
    sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                    str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import staged_d7_v2_shadow as d7s
    out = []
    for corp, want in TARGETS.items():
        ws = set(want)
        for t in d7s._load_tasks(corp):
            if t[1] in ws:
                out.append(t)
    return out


def _prep_spectrum(task):
    """跑 AUTO_REAL 拿参考 fits 与 dec，确定 L 与 A/B/C 对手，生成拟合任务。"""
    import numpy as np
    corpus, tag, sub, f, zre, zim = task
    sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import fit_engine as fe
    import fit_models as fm
    import fit_d7_v2 as d7
    f = np.asarray(f, float); z = np.asarray(zre, float) + 1j * np.asarray(zim, float)
    o = np.argsort(f); f = f[o]; z = z[o]
    res = fe.fit_spectrum(f, z.real, z.imag, models=['AUTO_REAL'], auto=True)
    dec = res.get('dec') or {}
    fits = res.get('fits') or {}
    # 模拟 Stage A 报告获取 best_nonL 等（也可直接算）
    adm = list(dec.get('admissible') or [])
    nonl_adm = [m for m in adm if m in fits and not d7.model_has_inductor(m)]
    b_models = sorted(nonl_adm, key=lambda m: (fits[m].get('rwp_w') or 1e30))
    b_model = b_models[0] if b_models else None
    # C 组：被硬门排除但 rwp_w 最优的模型
    adm_set = set(adm)
    excl = [m for m, ft in fits.items() if m not in adm_set
            and ft.get('rwp_w') is not None and not ft.get('skipped')]
    excl.sort(key=lambda m: fits[m].get('rwp_w') or 1e30)
    c_model = excl[0] if excl else None
    # L 模型：chosen 含 L 用 chosen，否则 Q11 被排除最优 L
    ch = dec.get('chosen')
    if ch and d7.model_has_inductor(ch):
        m_L = ch
    else:
        m_L = next((m for m in excl if d7.model_has_inductor(m)), None)
        if not m_L:
            for m in adm:
                if m in fits and d7.model_has_inductor(m):
                    m_L = m
                    break
    a_model = d7.paired_nonL_counterpart(m_L)
    a_models = [a_model] if a_model and not d7.model_has_inductor(a_model) else []
    # B 组严格 = 最强可采纳非 L（单个模型，定义见阶段 B 拍板）
    b_models_final = [b_model] if b_model else []
    c_models = [m for m in (c_model,) if m and m != m_L and m not in b_models_final and m not in a_models]
    models = list(dict.fromkeys([m_L] + a_models + b_models_final + c_models))
    # 各模型残差相关 lag（来自全谱参考拟合）
    corr_lag = {}
    for m in models:
        ft = fits.get(m) or {}
        e = None
        if ft.get('zmodel') is not None:
            e = (np.asarray(ft['zmodel']) - z) / np.abs(z)
        if e is not None:
            import numpy as np2
            lags = []
            for arr in (e.real, e.imag):
                a = arr - arr.mean(); v = float(np.sum(a * a))
                lk = 1
                for kk in range(1, min(12, len(a) // 2)):
                    if float(np.sum(a[:-kk] * a[kk:]) / v) < 0.2:
                        lk = kk; break
                    lk = kk + 1
                lags.append(lk)
            corr_lag[m] = max(lags)
        else:
            corr_lag[m] = 2
    cfg_folds = {cname: _make_folds(f, GUARD_DEC, K_FOLDS, cfg['embargo'])
                 for cname, cfg in CONFIGS.items()}
    fit_tasks = []
    w = 2 * np.pi * f
    for cname, folds in cfg_folds.items():
        for fold in folds:
            for m in models:
                fit_tasks.append(dict(key=(tag, cname, fold['k'], m),
                                      w=w, z=z, model=m, fold=fold,
                                      corr_lag=corr_lag[m]))
    fs_rwp = {m: (round(float(fits[m]['rwp_w']), 4)
                  if m in fits and fits[m].get('rwp_w') is not None else None)
              for m in models}
    fs_bic = {m: (round(float(fits[m]['bic']), 2)
                  if m in fits and fits[m].get('bic') is not None else None)
              for m in models}
    nonl_ranked = sorted([m for m, ft in fits.items()
                          if not d7.model_has_inductor(m) and not ft.get('skipped')
                          and ft.get('rwp_w') is not None],
                         key=lambda m: fits[m]['rwp_w'])[:5]
    info = dict(tag=tag, corpus=corpus, L_model=m_L, a_models=a_models,
                b_models=b_models_final, c_models=c_models, models=models,
                orig_chosen=ch, orig_state=dec.get('state'),
                full_spectrum_rwp_pct=fs_rwp, full_spectrum_bic=fs_bic,
                top5_nonL_fullspectrum=[dict(model=m, rwp_w=round(float(fits[m]['rwp_w']), 4),
                                            admissible=m in adm_set) for m in nonl_ranked],
                guard_dec=GUARD_DEC, K=K_FOLDS, embargo_main=4, embargo_sens=8,
                a_group_note=(None if a_models else 'no_strict_paired_nonL_model'))
    return info, fit_tasks, dict(f=w.tolist(), w=w.tolist(), z=z.tolist(),
                                 cfg_folds=cfg_folds)


def main():
    import numpy as np
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--B', type=int, default=B_REFIT)
    ap.add_argument('--out', default=str(OUT))
    ap.add_argument('--tags', default=None)
    ap.add_argument('--fold-cache', default=str(BANK / 'staged_d7_3_b_foldcache.json'))
    ap.add_argument('--chunks', type=int, default=4, help='每个 pair-block 的 bootstrap 分块数')
    a = ap.parse_args()
    t0 = time.time()
    tasks = _load_tasks()
    if a.tags:
        want = {x.strip() for x in a.tags.split(',') if x.strip()}
        tasks = [t for t in tasks if t[1] in want]
    preps = {}
    all_fit_tasks = []
    spec_data = {}
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        for t, (info, ft_list, sd) in zip(tasks, ex.map(_prep_spectrum, tasks)):
            preps[info['tag']] = info
            all_fit_tasks.extend(ft_list)
            spec_data[info['tag']] = sd
            print('prepared', info['tag'], 'L=', info['L_model'], 'A=', info['a_models'],
                  'B=', info['b_models'], 'C=', info['c_models'], flush=True)
    fits_out = {}
    cache_path = Path(a.fold_cache) if a.fold_cache else None
    loaded_cache = False
    if cache_path and cache_path.exists() and not a.tags:
        try:
            cd = json.loads(cache_path.read_text(encoding='utf-8'))
            if cd.get('meta', {}).get('n_fit_tasks') == len(all_fit_tasks):
                # key 结构 tag|cname|fold_k|model
                fits_out = {}
                for ks, v in cd['fits_out'].items():
                    tpart, cpart, kpart, mpart = ks.split('|', 3)
                    fits_out[(tpart, cpart, int(kpart), mpart)] = v
                loaded_cache = bool(len(fits_out) == len(all_fit_tasks))
        except Exception as e:
            print('fold cache load failed, recomputing:', e, flush=True)
            loaded_cache = False
    if not loaded_cache:
        with ProcessPoolExecutor(max_workers=a.workers) as ex:
            futs = [ex.submit(_fit_fold_task, ft) for ft in all_fit_tasks]
            for i, fu in enumerate(as_completed(futs), 1):
                key, r = fu.result()
                fits_out[key] = r
                if i % 20 == 0 or i == len(futs):
                    print(f'fold fits {i}/{len(futs)} {time.time()-t0:.0f}s', flush=True)
        if cache_path and not a.tags:
            ser = {f'{k[0]}|{k[1]}|{k[2]}|{k[3]}': v for k, v in fits_out.items()}
            cache_path.write_text(json.dumps(dict(meta=dict(n_fit_tasks=len(all_fit_tasks)), fits_out=ser)),
                                  encoding='utf-8')
            print('saved fold cache to', cache_path, flush=True)
    # 组装 CV 与 pair bootstrap 任务
    results = {}
    for tag, info in preps.items():
        sd = spec_data[tag]
        f = np.array(sd['f']); z = np.array(sd['z'])
        results[tag] = dict(info, configs={}, pair_comparisons=[],
                            c_group_diagnostic=[], error=None)
        # 每配置下各 pair 的 CV 汇总
        cv_by_pair_cfg = {}
        for cname, cfg in CONFIGS.items():
            folds = sd['cfg_folds'][cname]
            cres = dict(n_models=len(info['models']), models={})
            for m in info['models']:
                rows = [fits_out[(tag, cname, fl['k'], m)] for fl in folds]
                oos = np.full(len(f), np.nan)
                for fl, rr in zip(folds, rows):
                    if not rr.get('failed'):
                        te = np.asarray(fl['te'], int)
                        oos[te] = rr['test']['mean_se']
                valid = np.isfinite(oos)
                cres['models'][m] = dict(
                    wrms_pct=round(float(np.sqrt(np.nanmean(oos)) * 100), 4) if valid.any() else None,
                    mean_se=(float(np.nanmean(oos)) if valid.any() else None),
                    unstable_folds=sum(1 for rr in rows if rr.get('audit', {}).get('optimization_unstable')),
                    failed_folds=sum(1 for rr in rows if rr.get('failed')),
                    fold_audits=[(rr.get('audit') if not rr.get('failed') else dict(fold_id=fl['k'], failed=True, error=(rr.get('error') or 'fit_returned_none'))) for fl, rr in zip(folds, rows)],
                )
            results[tag]['configs'][cname] = cres
        # 主配置 pair CV + OOF bootstrap
        cname = 'main'
        folds = sd['cfg_folds'][cname]
        pairs = [('A', m) for m in info['a_models']] + [('B', m) for m in info['b_models']]
        boot_jobs = []
        for grp, mN in pairs:
            cv_rows = _cv_rows_for_cfg(fits_out, tag, cname, folds, info['L_model'], mN)
            oosL = np.full(len(f), np.nan); oosN = np.full(len(f), np.nan)
            for fl, row in zip(folds, cv_rows):
                if row['L_mean_se'] is not None and row['N_mean_se'] is not None:
                    te = np.asarray(fl['te'], int)
                    oosL[te] = row['L_mean_se']; oosN[te] = row['N_mean_se']
            ok = np.isfinite(oosL) & np.isfinite(oosN)
            oof_b = {str(b): _block_boot((oosL - oosN)[ok], b) for b in (2, 4, 8)}
            cv_pair = dict(L_model=info['L_model'], nonL_model=mN, group=grp,
                           folds=cv_rows, oof_bootstrap=oof_b)
            fpts = []
            for fl in folds:
                k = fl['k']
                fpts.append({m: fits_out[(tag, cname, k, m)].get('p')
                             for m in (info['L_model'], mN) if not fits_out[(tag, cname, k, m)].get('failed')})
            for blk in BLOCK_SENS:
                # 分块并行，消除少量长任务造成的尾波空转
                job_idx = len(boot_jobs)
                per_c = max(1, a.B // a.chunks)
                rem = a.B
                for ci_i in range(a.chunks):
                    b_c = per_c if ci_i < a.chunks - 1 else rem
                    if ci_i < a.chunks - 1:
                        rem -= per_c
                    if b_c <= 0:
                        continue
                    boot_jobs.append(dict(
                        pair_key=(tag, grp, mN, blk), chunk_id=ci_i,
                        chunk_key=((tag, grp, mN, blk), ci_i),
                        L=info['L_model'], nonL=mN, folds=folds, fold_pts=fpts,
                        w=sd['w'], z=sd['z'], cfg=cname,
                        B=b_c, block=blk, seed=20261224 + job_idx * 100 + ci_i, cv_pair=cv_pair))
        results[tag]['_cv_by_pair'] = {f'{p[1]}': None for p in pairs}
        results[tag]['_jobs'] = boot_jobs
    # C 组诊断 CV（不进主裁决、不做 bootstrap）
    sd_folds_main = None
    for tag, info in preps.items():
        sd_folds_main = spec_data[tag]['cfg_folds']['main']
        for mC in info['c_models']:
            r_cfg = results[tag]['configs']['main']['models'].get(mC) or {}
            rL_cfg = results[tag]['configs']['main']['models'].get(info['L_model']) or {}
            mC_rows = _cv_rows_for_cfg(
                fits_out, tag, 'main', sd_folds_main, info['L_model'], mC)
            _, c_cv_dir, c_nbad = _cv_dir_from_rows(mC_rows)
            results[tag]['c_group_diagnostic'].append(dict(
                model=mC, role='diagnostic_only_not_in_verdict',
                L_model=info['L_model'],
                L_main_wrms=rL_cfg.get('wrms_pct'), C_main_wrms=r_cfg.get('wrms_pct'),
                cv_dir=c_cv_dir, cv_n_bad_folds=c_nbad, cv_rows=mC_rows,
                note='C 组为被硬门排除模型；其 CV 预测优势不构成对主裁决的反证，也不取消其硬门',
            ))
    # 并行跑 bootstrap chunks，再按 pair-block 聚合
    all_jobs = []
    for tag in results:
        all_jobs.extend(results[tag]['_jobs'])
    print('bootstrap chunk jobs', len(all_jobs), flush=True)
    chunks_by_pk = {}
    meta_by_pk = {}
    for jb in all_jobs:
        meta_by_pk.setdefault(jb['pair_key'], dict(
            L_model=jb['L'], nonL_model=jb['nonL'], cfg=jb['cfg'],
            B_requested=a.B, block_length=jb['block'], n_folds_total=len(jb['folds'])))
    n_done_pk = {}
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(_bootstrap_chunk, jb) for jb in all_jobs]
        for i, fu in enumerate(as_completed(futs), 1):
            ckey, r = fu.result()
            pk = ckey[0] if isinstance(ckey, tuple) else r.get('pair_key')
            if r.get('error') or 'reps_by_fold' not in r:
                print('BOOT CHUNK ERROR', ckey, r.get('error'), flush=True)
                continue
            chunks_by_pk.setdefault(pk, []).append(r)
            n_done_pk[pk] = n_done_pk.get(pk, 0) + 1
            if i % 10 == 0 or i == len(all_jobs) or n_done_pk[pk] == a.chunks:
                print(f'boot chunks {i}/{len(all_jobs)} pk_done={n_done_pk.get(pk,0)} {pk} {time.time()-t0:.0f}s', flush=True)
    boot_results = {pk: _aggregate_boot_chunks(chs, meta_by_pk[pk])
                    for pk, chs in chunks_by_pk.items() if len(chs) == a.chunks}
    for pk, br in boot_results.items():
        print('boot pair merged', pk, 'ci=', br['reliable_pooled_ci'],
              'mci=', br['median_ci'], 'heavy=', br['heavy_tail'], flush=True)
    # 合并 pair 结果（主配置判定 + embargo 8 敏感性 CV 说明）
    for tag in results:
        jobs = results[tag].pop('_jobs')
        results[tag].pop('_cv_by_pair', None)
        seen_pairs = set()
        for jb in jobs:
            pk3 = (jb['pair_key'][0], jb['pair_key'][1], jb['pair_key'][2])
            if jb.get('block') != B_REFIT_BLOCK or pk3 in seen_pairs:
                continue   # 主 pair 只加一次；b=2/8 在下方作为敏感性挂到对应主 pair 上
            seen_pairs.add(pk3)
            tag_, grp, mN, _blk = jb['pair_key']
            cvp = jb['cv_pair']
            v = _verdict_for_pair(cvp, boot_results.get(jb['pair_key']) or {},
                                  grp)
            # 块长敏感性（b=2/8）：只报区间与方向，不改主 b=4 verdict
            blk_sens = {}
            for blk in BLOCK_SENS:
                br = boot_results.get((tag, grp, mN, blk)) or {}
                ci_b = br.get('reliable_pooled_ci')
                mci_b = br.get('median_ci')
                if not ci_b or (br.get('n_reliable_folds') or 0) == 0:
                    bd = 'inconclusive'
                elif ci_b[1] < 0:
                    bd = 'L' if (not br.get('heavy_tail') or (mci_b and mci_b[1] < 0)) else 'uncertain'
                elif ci_b[0] > 0:
                    bd = 'nonL' if (not br.get('heavy_tail') or (mci_b and mci_b[0] > 0)) else 'uncertain'
                else:
                    bd = 'uncertain'
                blk_sens[str(blk)] = dict(
                    block_length=blk, ci=ci_b, median_ci=mci_b,
                    median_diff=br.get('median_diff'), q01=br.get('q01'), q99=br.get('q99'),
                    heavy_tail=br.get('heavy_tail'), prob_L_better=br.get('prob_L_better'),
                    boot_dir=bd, n_reliable_folds=br.get('n_reliable_folds'),
                    n_boot_fail_total=sum((pf.get('n_boot_fail_L') or 0) + (pf.get('n_boot_fail_N') or 0)
                                          for pf in (br.get('per_fold') or [])),
                )
            v['block_sensitivity'] = blk_sens
            # embargo 8 / embargo 0 敏感性 CV 胜负（与主配置相同的折剔除规则）
            for key_s, cname_s in (('sens_emb8', 'sens_emb8'), ('sens_emb0', 'sens_emb0')):
                rows_s = _cv_rows_for_cfg(fits_out, tag, cname_s,
                                          spec_data[tag]['cfg_folds'][cname_s],
                                          jb['L'], mN)
                valid_s, dir_s, nbad_s = _cv_dir_from_rows(rows_s)
                v[key_s + '_cv_rows'] = rows_s
                v[key_s + '_cv_winners'] = valid_s
                v[key_s + '_cv_L_wins'] = valid_s.count('L')
                v[key_s + '_cv_dir'] = dir_s
                v[key_s + '_cv_n_bad_folds'] = nbad_s
                v[key_s + '_cv_n_valid'] = len(valid_s)
            results[tag]['pair_comparisons'].append(v)
    meta = dict(script='staged_d7_3_b_crosstopo.py',
                generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                n=len(results), wall_secs=round(time.time() - t0, 1), B_refit=a.B,
                design='guard 0.3 dec, K=4, embargo 4 (sens 8 and 0), coarse 16 -> refine <=5 basins (up to +16 extra); bootstrap 3-start local LS, block 4 primary (sens 2/8)',
                note='只读研究：A/B/C 分组报告；C 组仅诊断 CV；B=300 为首轮探索预算；残差循环块 wrap')
    Path(a.out).write_text(json.dumps(dict(meta=meta, results=results),
                                      ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', a.out, 'wall', meta['wall_secs'])


if __name__ == '__main__':
    main()

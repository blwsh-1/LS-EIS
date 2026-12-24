# -*- coding: utf-8 -*-
"""D7.3 bootstrap 训练 RSS 质量审计（只读研究，不改拟合器/硬门/生产）。

严格复用 staged_d7_3_b_foldcache.json 的折点估计与 staged_d7_3_b_crosstopo 的划分/起点/LS 参数，
并使用与 staged_d7_3_b_crosstopo.main 完全相同的分块种子，因此 z_boot 与重拟合轨迹应与原运行一致
（审计脚本会把重算出的测试 mean_se 差与原 staged_d7_3_b.json 的区间对照，输出最大绝对偏差作核验）。

每个 replicate 每个模型额外记录：
  rss_boot_refit        ：重拟合参数在 z_boot 上的加权训练 RSS
  rss_point_est_on_boot ：折点估计 p0 在同一 z_boot 上的加权训练 RSS
  rss_ratio             ：rss_boot_refit / rss_point_est_on_boot（起点即 p0 之一，局部下降应 ≤1）
  rss_genmodel_on_boot  ：共同参考模型点估计 p_ref 在同一 z_boot 上的加权训练 RSS（生成机制基线）
  excess_over_gen       ：(rss_boot_refit - rss_genmodel_on_boot) / rss_genmodel_on_boot
  train_wrms_pct        ：训练集相对 RMS 误差（百分数，不依赖权重）
  converged / status / nfev / optimality：优化器终止状态（3 起点合并最优解的属性）
  n_near_bound          ：归一化参数域距离边界 <1e-4 的参数个数；at_bound_flag（任意参数 <1e-4）
  max_y_shift           ：拟合解与折点估计在变换参数空间的最大绝对坐标偏移
  nonfinite_param_flag  ：拟合参数非有限或超出模型 bounds
  test_mean_se / test_wrms_pct：固定原始测试块误差
以及 pooled 指标、方向偏置检查（剔除规则是否偏向剔除某一符号的差值）与候选判据敏感性。
"""
from __future__ import annotations

import json
import os
import pickle
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

for _k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
           'NUMEXPR_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
    os.environ.setdefault(_k, '1')

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]

BLOCKS = (2, 4, 8)
CHUNKS = 4
B_PER_CHUNK = 75   # 与正式 B=300、chunks=4 相同（原脚本每块 b_c=75）


def _fit_lsq_audit(model, w, z, wt, p0, lo, hi, tf):
    """与 staged_d7_3_b_crosstopo._fit_strict 完全相同的 3 起点局部 LS，但额外返回诊断属性。"""
    import numpy as np
    from scipy.optimize import least_squares
    m, lo, hi, tf = _bounds_tf_local(model, w, z)
    lo_e, hi_e = tf['lo_e'], tf['hi_e']
    y_base = np.clip(tf['encode'](p0), lo_e, hi_e)
    step = np.where(tf['mask'], 0.15, 0.05 * np.maximum(hi_e - lo_e, 1e-3))
    y_starts = [y_base, np.clip(y_base + step, lo_e, hi_e), np.clip(y_base - step, lo_e, hi_e)]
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
        cand = dict(cost=float(sol.cost), y=np.asarray(sol.x, float), converged=ok,
                    status=int(sol.status), nfev=int(sol.nfev),
                    optimality=float(getattr(sol, 'optimality', np.nan)))
        if best is None or cand['cost'] < best['cost']:
            best = cand
        if ok and (best_conv is None or cand['cost'] < best_conv['cost']):
            best_conv = cand
    chosen = best_conv or best
    return chosen, lo_e, hi_e


def _bounds_tf_local(model, w, z):
    from staged_d7_3_b_crosstopo import _bounds_tf
    return _bounds_tf(model, w, z)


def _eval_model_train_test(model, w_tr, z_boot, wt_tr, w_te, z_te, p_fit):
    import numpy as np
    import fit_models as fm
    m = fm.MODELS[model]
    zm_tr = m['z'](w_tr, p_fit)
    zw = (zm_tr - z_boot) * wt_tr
    rss_w = float(np.sum(np.abs(zw) ** 2))
    se_tr = np.abs(zm_tr - z_boot) ** 2 / np.abs(z_boot) ** 2
    train_wrms = float(np.sqrt(np.mean(se_tr)) * 100) if np.all(np.isfinite(se_tr)) else float('nan')
    zm_te = m['z'](w_te, p_fit)
    se_te = np.abs(zm_te - z_te) ** 2 / np.abs(z_te) ** 2
    mse_te = float(np.mean(se_te)) if np.all(np.isfinite(se_te)) else float('nan')
    wrms_te = float(np.sqrt(np.mean(se_te)) * 100) if np.all(np.isfinite(se_te)) else float('nan')
    return rss_w, train_wrms, mse_te, wrms_te


def _run_chunk(task):
    try:
        import numpy as np
        import staged_d7_3_b_crosstopo as s
        from fit_core import _weights_for_z
        import fit_models as fm

        w = np.asarray(task['w'], float); z = np.asarray(task['z'], complex)
        L_model, N_model = task['L'], task['nonL']
        folds = task['folds']; fpts = task['fold_pts']
        b_len = task['block']; B = task['B']
        rng = np.random.default_rng(task['seed'])
        cache = {}
        rows = []
        for fidx, fs in enumerate(folds):
            tr = np.asarray(fs['tr'], int); te = np.asarray(fs['te'], int)
            w_tr, z_tr = w[tr], z[tr]
            w_te, z_te = w[te], z[te]
            wt_tr = _weights_for_z(z_tr)
            pL0 = np.asarray(fpts[fidx][L_model], float)
            pN0 = np.asarray(fpts[fidx][N_model], float)
            # 共同参考模型规则：与原脚本完全一致（训练加权 RSS 更小者）
            cands = []
            for mdl, p0 in ((L_model, pL0), (N_model, pN0)):
                zz = fm.MODELS[mdl]['z'](w_tr, p0)
                rss = float(np.sum(np.abs((zz - z_tr) * wt_tr) ** 2))
                cands.append((rss, mdl, zz, p0))
            cands.sort(key=lambda x: (round(x[0], 12),))
            _, ref_m, zref_tr, pref_p = cands[0]
            ref_is_L = (ref_m == L_model)
            r_resid = z_tr - zref_tr
            r_resid = r_resid - r_resid.mean()
            ntr = len(tr)
            bounds = {}
            tfs = {}
            for mdl in (L_model, N_model):
                _, lo, hi, tf = s._bounds_tf(mdl, w_tr, z_tr)
                bounds[mdl] = (np.asarray(lo, float), np.asarray(hi, float))
                tfs[mdl] = (lo, hi)
            rssL0_boot_gen = None
            for bi in range(B):
                nb = int(np.ceil(ntr / b_len))
                st = rng.integers(0, ntr, size=nb)
                idx = (st[:, None] + np.arange(b_len)[None, :]).ravel() % ntr
                z_boot = zref_tr + r_resid[idx][:ntr]

                rec = dict(fold_id=int(fs['k']), rep=bi, reference_model=ref_m, ref_is_L=ref_is_L)
                diff_me = None
                me_L = me_N = None
                for side, mdl, p0 in (('L', L_model, pL0), ('N', N_model, pN0)):
                    m, lo, hi, tf = s._bounds_tf(mdl, w_tr, z_boot)
                    sol, lo_e, hi_e = _fit_lsq_audit(mdl, w_tr, z_boot, wt_tr, p0, lo, hi, tf)
                    if sol is None:
                        rec[side] = dict(converged=False, failed=True)
                        continue
                    p_fit = tf['decode'](sol['y'])
                    rss_fit, tr_wrms, me, wrms_te = _eval_model_train_test(
                        mdl, w_tr, z_boot, wt_tr, w_te, z_te, p_fit)
                    # 点估计参数在同一 z_boot 上的训练 RSS
                    zm_p0 = m['z'](w_tr, p0)
                    rss_p0 = float(np.sum(np.abs((zm_p0 - z_boot) * wt_tr) ** 2))
                    # 生成参考模型点估计参数在同一 z_boot 上的训练 RSS
                    zm_gen = fm.MODELS[ref_m]['z'](w_tr, pref_p)
                    rss_gen = float(np.sum(np.abs((zm_gen - z_boot) * wt_tr) ** 2))
                    y_fit = sol['y']
                    span = np.maximum(hi_e - lo_e, 1e-12)
                    rel_bound_dist = np.minimum(y_fit - lo_e, hi_e - y_fit) / span
                    n_near_bound = int(np.sum(rel_bound_dist < 1e-4))
                    max_y_shift = float(np.max(np.abs(y_fit - tf['encode'](p0))))
                    bad_param = bool(not np.all(np.isfinite(p_fit))
                                     or np.any(p_fit < lo - 1e-9) or np.any(p_fit > hi + 1e-9))
                    rec[side] = dict(
                        converged=bool(sol['converged']), failed=False,
                        status=sol['status'], nfev=sol['nfev'], optimality=sol['optimality'],
                        rss_boot_refit=rss_fit, rss_point_est_on_boot=rss_p0,
                        rss_ratio=(rss_fit / rss_p0 if rss_p0 > 0 else None),
                        rss_genmodel_on_boot=rss_gen,
                        excess_over_gen=((rss_fit - rss_gen) / rss_gen if rss_gen > 0 else None),
                        train_wrms_pct=tr_wrms,
                        n_near_bound=n_near_bound,
                        at_bound_flag=(n_near_bound > 0),
                        max_y_shift=max_y_shift,
                        nonfinite_param_flag=bad_param,
                        test_mean_se=me, test_wrms_pct=wrms_te,
                    )
                    if side == 'L':
                        me_L = me
                    else:
                        me_N = me
                rec['diff_mean_se'] = (me_L - me_N) if (me_L is not None and me_N is not None) else None
                rows.append(rec)
        return task['chunk_key'], dict(rows=rows, error=None)
    except Exception:
        import traceback
        return task['chunk_key'], dict(rows=None, error=traceback.format_exc()[-800:])


def _pct(arr, q):
    import numpy as np
    a = [x for x in arr if x is not None and np.isfinite(x)]
    return float(np.percentile(a, q)) if a else None


def _agg_summary(rows_by_fold, fold_is_unreliable=None):
    """合并各折 rows（已对齐 replicate index 则取跨折均值；未对齐时这里按 (fold_id, rep) 对齐）。"""
    import numpy as np
    # 按 (fold_id, rep) 配对 L/N 两模型的完整数据与差值
    # rows_by_fold: list of lists（每折 300 条记录）
    n_folds = len(rows_by_fold)
    if n_folds == 0:
        return {}
    B = len(rows_by_fold[0])
    rel = [i for i in range(n_folds) if not (fold_is_unreliable and fold_is_unreliable[i])]
    # 2026-12-24 修正：与原 _bootstrap_chunk 的剔除口径一致——某折 L 或 N 任一
    # failed/未收敛（converged=False）即视该折该 replicate 为缺失，不得只凭
    # diff_mean_se 非空就把未收敛解算进 pooled（否则与发布 CI 在重尾块上不一致）。
    def _rep_ok(rec):
        for side in ('L', 'N'):
            rs = rec.get(side) or {}
            if rs.get('failed', False) or not rs.get('converged', False):
                return False
        return True

    diffs = []
    for r_i in range(B):
        vals = [(rows_by_fold[i][r_i]['diff_mean_se'] if _rep_ok(rows_by_fold[i][r_i]) else None)
                for i in rel]
        if all(v is not None and np.isfinite(v) for v in vals):
            diffs.append(sum(vals) / len(vals))
        else:
            diffs.append(None)
    arr = np.array([x for x in diffs if x is not None], float)

    def boot_stats(d_arr):
        if len(d_arr) < 20:
            return dict(n=int(len(d_arr)), mean=None, ci=None, median=None, mci=None,
                        heavy_tail=None, prob_L_better=None)
        q01, q25, q50, q75, q99 = np.percentile(d_arr, [1, 25, 50, 75, 99])
        iqr = q75 - q25
        heavy = bool(max(q99 - q50, q50 - q01) > 8 * max(iqr, 1e-12))
        rng_m = np.random.default_rng(20261225)
        ms = np.median(rng_m.choice(d_arr, size=(2000, len(d_arr)), replace=True), axis=1)
        return dict(
            n=int(len(d_arr)), mean=float(np.mean(d_arr)),
            ci=[float(np.percentile(d_arr, 2.5)), float(np.percentile(d_arr, 97.5))],
            median=float(q50), mci=[float(np.percentile(ms, 2.5)), float(np.percentile(ms, 97.5))],
            heavy_tail=heavy, prob_L_better=float(np.mean(d_arr < 0)),
        )

    base = boot_stats(arr)
    # 候选标记/排除规则敏感性（作用在 pooled replicate 级：任一可靠折对应模型触发即标记）
    def flagged(rule):
        out = []
        for r_i in range(B):
            any_f = False
            for i in rel:
                rec = rows_by_fold[i][r_i]
                L, N = rec.get('L') or {}, rec.get('N') or {}
                if L.get('failed') or N.get('failed'):
                    any_f = True; break
                if rule(L, N, rec):
                    any_f = True; break
            out.append(any_f)
        return np.array(out, bool)

    rules = {
        'R1_refit_worse_than_point_est(rss_ratio>1+1e-4)':
            lambda L, N, r: (L['rss_ratio'] or 0) > 1.0001 or (N['rss_ratio'] or 0) > 1.0001,
        'R2_excess_over_gen>0.5(任一模型训练RSS比生成模型差50%以上)':
            lambda L, N, r: (L['excess_over_gen'] if L['excess_over_gen'] is not None else 99) > 0.5
            or (N['excess_over_gen'] if N['excess_over_gen'] is not None else 99) > 0.5,
        'R3_excess_over_gen>0.2(差20%以上)':
            lambda L, N, r: (L['excess_over_gen'] if L['excess_over_gen'] is not None else 99) > 0.2
            or (N['excess_over_gen'] if N['excess_over_gen'] is not None else 99) > 0.2,
        'R4_near_bound(任一模型贴参数边界<1e-4域宽)':
            lambda L, N, r: L['at_bound_flag'] or N['at_bound_flag'],
        'R5_large_shift(max_y_shift>0.5)':
            lambda L, N, r: L['max_y_shift'] > 0.5 or N['max_y_shift'] > 0.5,
        'R6_nonconverged_or_nonfinite_or_extreme_test(test_wrms>100%)':
            lambda L, N, r: (not L['converged']) or (not N['converged'])
            or L['nonfinite_param_flag'] or N['nonfinite_param_flag']
            or (L['test_wrms_pct'] or 0) > 100 or (N['test_wrms_pct'] or 0) > 100,
        'R_comb_R1_or_R2_or_R6':
            lambda L, N, r: ((L['rss_ratio'] or 0) > 1.0001 or (N['rss_ratio'] or 0) > 1.0001
                             or (L['excess_over_gen'] if L['excess_over_gen'] is not None else 99) > 0.5
                             or (N['excess_over_gen'] if N['excess_over_gen'] is not None else 99) > 0.5
                             or (not L['converged']) or (not N['converged'])
                             or L['nonfinite_param_flag'] or N['nonfinite_param_flag']),
    }
    rules_out = {}
    for rname, fn in rules.items():
        mask = flagged(fn)
        # 方向不对称性：被标记者中 diff<0（L 更优）的比例 vs 未标记者中 diff<0 的比例
        diffs_np = np.array([np.nan if x is None else x for x in diffs])
        fin = np.isfinite(diffs_np)
        m_use = mask & fin
        keep_m = (~mask) & fin
        excl_Lfrac = float(np.mean(diffs_np[m_use] < 0)) if np.any(m_use) else None
        keep_Lfrac = float(np.mean(diffs_np[keep_m] < 0)) if np.any(keep_m) else None
        st = boot_stats(diffs_np[keep_m])
        rules_out[rname] = dict(
            n_flagged=int(np.sum(m_use)), n_remaining=int(np.sum(keep_m)),
            frac_flagged=round(float(np.sum(m_use)) / max(1, np.sum(fin)), 4),
            frac_L_better_in_flagged=(round(excl_Lfrac, 3) if excl_Lfrac is not None else None),
            frac_L_better_in_kept=(round(keep_Lfrac, 3) if keep_Lfrac is not None else None),
            remaining_stats=st,
        )
    # 训练质量异常与极端测试误差/重尾重合度：测试差绝对值最大的 5% replicate 与 excess_over_gen 关系
    import numpy as np
    valid_pairs = []
    for r_i in range(B):
        vals = [rows_by_fold[i][r_i]['diff_mean_se'] for i in rel]
        if all(v is not None and np.isfinite(v) for v in vals):
            valid_pairs.append((r_i, sum(vals) / len(vals)))
    abs_d = np.abs([x[1] for x in valid_pairs])
    top5_cut = float(np.percentile(abs_d, 95)) if abs_d.size else None
    # 按 diff 绝对值排序取前 5% 的 replicate 索引
    order = sorted(valid_pairs, key=lambda t: abs(t[1]), reverse=True)
    top_idx = set(r_i for r_i, _ in order[:max(1, int(round(0.05 * len(order))))])

    def frac_where(pred, idx_set):
        cnt = 0; hit = 0
        for r_i in idx_set:
            cnt += 1
            if pred(r_i):
                hit += 1
        return round(hit / cnt, 3) if cnt else None

    def any_excess_gt(r_i, thr):
        for i in rel:
            rec = rows_by_fold[i][r_i]
            for side in ('L', 'N'):
                eg = (rec[side].get('excess_over_gen'))
                if eg is None or eg > thr:
                    return True
        return False

    def any_bound(r_i):
        return any(rows_by_fold[i][r_i][s]['at_bound_flag'] for i in rel for s in ('L', 'N'))

    all_idx = set(x[0] for x in valid_pairs)
    rest_idx = all_idx - top_idx
    overlap = dict(
        top5pct_abs_diff_threshold=top5_cut,
        frac_any_excess_over_gen_gt0p5_in_top5pct_abs_diff=frac_where(lambda i: any_excess_gt(i, 0.5), top_idx),
        frac_any_excess_over_gen_gt0p5_in_rest=frac_where(lambda i: any_excess_gt(i, 0.5), rest_idx),
        frac_any_excess_over_gen_gt0p2_in_top5pct_abs_diff=frac_where(lambda i: any_excess_gt(i, 0.2), top_idx),
        frac_any_excess_over_gen_gt0p2_in_rest=frac_where(lambda i: any_excess_gt(i, 0.2), rest_idx),
        frac_any_at_bound_in_top5pct_abs_diff=frac_where(any_bound, top_idx),
        frac_any_at_bound_in_rest=frac_where(any_bound, rest_idx),
        n_top5pct=len(top_idx), n_rest=len(rest_idx),
    )
    return dict(baseline=base, candidate_rules=rules_out, tail_vs_train_quality_overlap=overlap)


def _compact_replicate_rows(rows_by_fold):
    """把 4 折 × 300 replicate 压成每折平行数组（浮点保留 6 位有效数字），便于独立复核。"""
    import numpy as np

    def r6(x):
        if x is None:
            return None
        try:
            if not np.isfinite(x):
                return None
        except Exception:
            return None
        return float(f'{float(x):.6g}')

    per_fold_out = []
    for rows in rows_by_fold:
        cols = {}
        keys_meta = ('fold_id', 'rep', 'diff_mean_se')
        for k in keys_meta:
            cols[k] = [r6(r.get(k)) if k != 'fold_id' and k != 'rep' else r.get(k) for r in rows]
        for side in ('L', 'N'):
            fields = ('converged', 'failed', 'status', 'nfev', 'optimality',
                      'rss_boot_refit', 'rss_point_est_on_boot', 'rss_ratio',
                      'rss_genmodel_on_boot', 'excess_over_gen', 'train_wrms_pct',
                      'n_near_bound', 'at_bound_flag', 'max_y_shift',
                      'nonfinite_param_flag', 'test_mean_se', 'test_wrms_pct')
            for fld in fields:
                vals = []
                for r in rows:
                    v = (r.get(side) or {}).get(fld)
                    if isinstance(v, bool) or v is None:
                        vals.append(v)
                    elif isinstance(v, (int,)):
                        vals.append(v)
                    else:
                        vals.append(r6(v))
                cols[f'{side}_{fld}'] = vals
        per_fold_out.append(cols)
    return per_fold_out


def main():
    t0 = time.time()
    import numpy as np
    import staged_d7_3_b_crosstopo as s

    bdoc = json.loads((BANK / 'staged_d7_3_b.json').read_text(encoding='utf-8'))
    cache = json.loads((BANK / 'staged_d7_3_b_foldcache.json').read_text(encoding='utf-8'))
    fits_cache = {}
    for ks, v in cache['fits_out'].items():
        tpart, cpart, kpart, mpart = ks.split('|', 3)
        fits_cache[(tpart, cpart, int(kpart), mpart)] = v

    tasks_all = {t[1]: t for t in s._load_tasks()}
    first6 = ['S069_arcRL_v8', 'S073_arc3RL_v2', 'S076_arc3RL_v5',
              'MoO3-OER-0.8V', 'MoO3-OER-0.9V', 'MoO3-环氧化-0.7V']

    jobs = []
    pair_meta = {}
    spec_cache = {}
    for tag in first6:
        t = tasks_all[tag]
        f = np.sort(np.asarray(t[3], float))
        z = np.asarray(t[4], float)[np.argsort(t[3])] + 1j * np.asarray(t[5], float)[np.argsort(t[3])]
        w = 2 * np.pi * f
        info = bdoc['results'][tag]
        mL = info['L_model']
        mN = info['b_models'][0]
        folds = s._make_folds(f, s.GUARD_DEC, s.K_FOLDS, 4)   # main embargo=4，与原运行一致
        # 核验 fold te/tr 与原 cache 中的测试误差一致
        fpts = []
        for fl in folds:
            k = fl['k']
            fpts.append({m: fits_cache[(tag, 'main', k, m)].get('p')
                         for m in (mL, mN) if not fits_cache[(tag, 'main', k, m)].get('failed')})
        for b_idx, blk in enumerate(BLOCKS):
            for ci_i in range(CHUNKS):
                # 原脚本：job_idx = len(boot_jobs) 在块循环内固定，块内 4 个 chunk 共用同一 job_idx，
                # seed = 20261224 + job_idx*100 + ci_i（每块 job_idx 递增 4）。
                # 2026-12-24 修正：原审计写成 job_idx = b_idx*CHUNKS + ci_i 导致 ci>0 的
                # chunk 种子多漂移 +100*ci（chunk 0 恰好同种），重放与发布 CI 不一致的根因。
                job_idx = b_idx * CHUNKS
                jobs.append(dict(
                    pair_key=(tag, 'B', mN, blk), chunk_id=ci_i,
                    chunk_key=((tag, 'B', mN, blk), ci_i),
                    L=mL, nonL=mN, folds=folds, fold_pts=fpts,
                    w=w.tolist(), z=z.tolist(), block=blk,
                    B=B_PER_CHUNK, seed=20261224 + job_idx * 100 + ci_i))
        pair_meta[tag] = dict(L=mL, nonL=mN, folds=folds, w=w.tolist(), z=z.tolist())
        spec_cache[tag] = dict(w=w, z=z, f=f)

    # chunk 级断点缓存：即使后续聚合报错也不丢失 22 分钟的重计算结果
    chunk_cache = BANK / '_rss_audit_chunk_cache_v2.pkl'   # v2: 修正种子后的缓存，不混用旧错误种子缓存
    by_pk_chunks = {}
    done_keys = set()
    if chunk_cache.exists():
        try:
            by_pk_chunks = pickle.loads(chunk_cache.read_bytes())
            for pk, lst in by_pk_chunks.items():
                done_keys.update((pk, ci) for ci, _ in lst)
            print('resumed cached chunks:', len(done_keys), flush=True)
        except Exception as exc:
            print('ignore broken chunk cache:', exc, flush=True)
            by_pk_chunks = {}
            done_keys = set()
    todo = [jb for jb in jobs if jb['chunk_key'] not in done_keys]
    print('audit chunk jobs:', len(jobs), 'todo:', len(todo), flush=True)
    try:
        with ProcessPoolExecutor(max_workers=8) as ex:
            futs = [ex.submit(_run_chunk, jb) for jb in todo]
            for i, fu in enumerate(as_completed(futs), 1):
                ck, res = fu.result()
                if res['error']:
                    print('ERROR', ck, res['error'], flush=True)
                    continue
                pk = ck[0]
                by_pk_chunks.setdefault(pk, []).append((ck[1], res['rows']))
                if i % 12 == 0 or i == len(todo):
                    chunk_cache.write_bytes(pickle.dumps(by_pk_chunks, protocol=5))
                    print(f'audit chunks {i}/{len(todo)} {time.time()-t0:.0f}s', flush=True)
    finally:
        if by_pk_chunks:
            chunk_cache.write_bytes(pickle.dumps(by_pk_chunks, protocol=5))

    out_spectra = {}
    verify_orig_max_abs_ci_diff = {}
    for tag in first6:
        out_spectra[tag] = {}
        for blk in BLOCKS:
            pk = (tag, 'B', mN if False else pair_meta[tag]['nonL'], blk)
            chs = sorted(by_pk_chunks[pk], key=lambda x: x[0])
            # 合并 chunk：每折按 chunk 顺序拼接 75 条 replicate
            n_folds = len(pair_meta[tag]['folds'])
            # _run_chunk 的 rows 按 fold 外层、replicate 内层追加：第 fidx 折切片为 [fidx*75:(fidx+1)*75]
            rows_by_fold = []
            for fidx in range(n_folds):
                seg = []
                for _, rlist in chs:
                    seg.extend(rlist[fidx * B_PER_CHUNK:(fidx + 1) * B_PER_CHUNK])
                rows_by_fold.append(seg)
            agg = _agg_summary(rows_by_fold)
            # 与原 staged_d7_3_b.json 的 b=blk 区间对比（验证完全同一批 replicate）
            orig_pair = bdoc['results'][tag]['pair_comparisons'][0]
            orig_bs = orig_pair['block_sensitivity'][str(blk)]
            new_ci = agg['baseline']['ci']
            max_ci_diff = (max(abs(new_ci[0] - orig_bs['ci'][0]), abs(new_ci[1] - orig_bs['ci'][1]))
                           if (new_ci and orig_bs.get('ci')) else None)
            verify_orig_max_abs_ci_diff[f'{tag}_b{blk}'] = max_ci_diff
            # 额外统计：训练侧指标分位数（区分参考模型与非参考模型）
            train_side_stats = {}
            for side in ('L', 'N'):
                all_recs = [r[side] for frows in rows_by_fold for r in frows if not r[side].get('failed')]
                ref_side_recs = [r[side] for frows in rows_by_fold for r in frows
                                 if r['reference_model'] == (pair_meta[tag]['L'] if side == 'L' else pair_meta[tag]['nonL'])
                                 and not r[side].get('failed')]
                nonref_side_recs = [r[side] for frows in rows_by_fold for r in frows
                                    if r['reference_model'] != (pair_meta[tag]['L'] if side == 'L' else pair_meta[tag]['nonL'])
                                    and not r[side].get('failed')]
                def qs(rr, key):
                    vals = [x.get(key) for x in rr if x.get(key) is not None and np.isfinite(x.get(key))]
                    return {q: round(float(np.percentile(vals, q)), 5) for q in (1, 5, 25, 50, 75, 95, 99)} if vals else {}
                def frac(rr, pred):
                    return round(sum(1 for x in rr if pred(x)) / len(rr), 4) if rr else None
                train_side_stats[side] = dict(
                    all=dict(
                        rss_ratio_q=qs(all_recs, 'rss_ratio'),
                        frac_rss_ratio_gt_1p0001=frac(all_recs, lambda x: (x['rss_ratio'] or 0) > 1.0001),
                        frac_rss_ratio_lt_0p95=frac(all_recs, lambda x: (x['rss_ratio'] or 0) < 0.95),
                        excess_over_gen_q=qs(all_recs, 'excess_over_gen'),
                        frac_excess_over_gen_gt0p5=frac(all_recs, lambda x: (x['excess_over_gen'] if x['excess_over_gen'] is not None else 99) > 0.5),
                        frac_excess_over_gen_gt0p2=frac(all_recs, lambda x: (x['excess_over_gen'] if x['excess_over_gen'] is not None else 99) > 0.2),
                        frac_near_bound=frac(all_recs, lambda x: x['at_bound_flag']),
                        max_y_shift_q=qs(all_recs, 'max_y_shift'),
                        train_wrms_pct_q=qs(all_recs, 'train_wrms_pct'),
                        test_wrms_pct_q=qs(all_recs, 'test_wrms_pct'),
                        test_wrms_gt50_frac=frac(all_recs, lambda x: (x['test_wrms_pct'] or 0) > 50),
                        test_wrms_gt100_frac=frac(all_recs, lambda x: (x['test_wrms_pct'] or 0) > 100),
                        nonconv_frac=frac(all_recs, lambda x: not x['converged']),
                    ),
                    when_this_model_is_reference=dict(
                        n=len(ref_side_recs),
                        excess_over_gen_q=qs(ref_side_recs, 'excess_over_gen'),
                        max_y_shift_q=qs(ref_side_recs, 'max_y_shift'),
                        train_wrms_pct_q=qs(ref_side_recs, 'train_wrms_pct'),
                    ),
                    when_other_model_is_reference=dict(
                        n=len(nonref_side_recs),
                        excess_over_gen_q=qs(nonref_side_recs, 'excess_over_gen'),
                        max_y_shift_q=qs(nonref_side_recs, 'max_y_shift'),
                        train_wrms_pct_q=qs(nonref_side_recs, 'train_wrms_pct'),
                    ),
                )
            out_spectra[tag][str(blk)] = dict(
                aggregate=agg, train_side_stats=train_side_stats,
                replicate_columns=_compact_replicate_rows(rows_by_fold),
            )

    # 把紧凑 replicate 明细单独存文件（避免报告汇总 JSON 过大），主审计 JSON 存统计与核验
    rep_out = BANK / 'staged_d7_3_b_rss_audit_replicates.json'
    rep_doc = {tag: {blk: out_spectra[tag][blk]['replicate_columns'] for blk in out_spectra[tag]} for tag in out_spectra}
    rep_out.write_text(json.dumps(rep_doc, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')

    main_out = {tag: {blk: dict(aggregate=out_spectra[tag][blk]['aggregate'],
                                 train_side_stats=out_spectra[tag][blk]['train_side_stats'])
                      for blk in out_spectra[tag]} for tag in out_spectra}
    dst = BANK / 'staged_d7_3_b_rss_audit.json'
    meta = dict(script='staged_d7_3_bootstrap_rss_audit.py', B=300, blocks=list(BLOCKS),
                method='与 staged_d7_3_b 同种子同起点局部 LS，额外记录训练 RSS 与参数边界/偏移审计',
                wall_secs=round(time.time() - t0, 1),
                verify_max_abs_ci_diff_vs_stageB=verify_orig_max_abs_ci_diff)
    dst.write_text(json.dumps(dict(meta=meta, spectra=main_out), ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', dst, 'wall', meta['wall_secs'])
    print('verify max abs CI diff vs original run:', verify_orig_max_abs_ci_diff)


if __name__ == '__main__':
    main()

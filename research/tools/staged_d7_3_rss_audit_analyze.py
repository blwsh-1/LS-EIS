# -*- coding: utf-8 -*-
"""D7.3 bootstrap 训练 RSS 审计后处理（只读研究，零重拟合）。

1. 用 foldcache 折点估计与原始 _bootstrap_chunk 相同规则计算每折共同参考模型与
   reference_train_wrms_pct / bootstrap_reference_unreliable（ref_wrms > 0.05）。
2. 精确复现原 B=300 pooled 口径（可靠折 + 任一可靠折 L 或 N 不收敛即剔除该 replicate），
   与 staged_d7_3_b.json 的区间对照（verify_exact_ci_diff），证明审计 replicate 与原运行同源。
3. 在“原口径有效 replicate”之上叠加候选异常标记规则，评估剔除比例、方向偏置与剩余区间；
   同时分析原运行“不收敛剔除”本身剔除的 replicate 方向分布。
4. 对照每折原始训练集上非参考模型相对参考模型的基线 RSS 超出比例，区分“模型固有拟合劣势”
   与“单 replicate 局部优化劣化”。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]

BLOCKS = (2, 4, 8)
FIRST6 = ['S069_arcRL_v8', 'S073_arc3RL_v2', 'S076_arc3RL_v5',
          'MoO3-OER-0.8V', 'MoO3-OER-0.9V', 'MoO3-环氧化-0.7V']


def boot_stats(d_arr, seed=20261225):
    import numpy as np
    d_arr = np.asarray([x for x in d_arr if x is not None and np.isfinite(x)], float)
    if len(d_arr) < 20:
        return dict(n=int(len(d_arr)), mean=None, ci=None, median=None, mci=None,
                    heavy_tail=None, prob_L_better=None)
    q01, q25, q50, q75, q99 = np.percentile(d_arr, [1, 25, 50, 75, 99])
    iqr = q75 - q25
    heavy = bool(max(q99 - q50, q50 - q01) > 8 * max(iqr, 1e-12))
    rng_m = np.random.default_rng(seed)
    ms = np.median(rng_m.choice(d_arr, size=(2000, len(d_arr)), replace=True), axis=1)
    return dict(
        n=int(len(d_arr)), mean=float(np.mean(d_arr)),
        ci=[float(np.percentile(d_arr, 2.5)), float(np.percentile(d_arr, 97.5))],
        median=float(q50), mci=[float(np.percentile(ms, 2.5)), float(np.percentile(ms, 97.5))],
        heavy_tail=heavy, prob_L_better=float(np.mean(d_arr < 0)),
        q05=float(np.percentile(d_arr, 5)), q95=float(np.percentile(d_arr, 95)),
    )


def qs(vals, probs=(1, 5, 25, 50, 75, 95, 99)):
    import numpy as np
    v = [x for x in vals if x is not None and np.isfinite(x)]
    if not v:
        return {}
    return {str(p): round(float(np.percentile(v, p)), 6) for p in probs}


def main():
    import numpy as np
    import staged_d7_3_b_crosstopo as s
    from fit_core import _weights_for_z
    import fit_models as fm

    bdoc = json.loads((BANK / 'staged_d7_3_b.json').read_text(encoding='utf-8'))
    adoc = json.loads((BANK / 'staged_d7_3_b_rss_audit.json').read_text(encoding='utf-8'))
    rep = json.loads((BANK / 'staged_d7_3_b_rss_audit_replicates.json').read_text(encoding='utf-8'))
    cache = json.loads((BANK / 'staged_d7_3_b_foldcache.json').read_text(encoding='utf-8'))
    fits_cache = {}
    for ks, v in cache['fits_out'].items():
        tpart, cpart, kpart, mpart = ks.split('|', 3)
        fits_cache[(tpart, cpart, int(kpart), mpart)] = v

    tasks_all = {t[1]: t for t in s._load_tasks()}
    out = {}
    for tag in FIRST6:
        t = tasks_all[tag]
        f = np.sort(np.asarray(t[3], float))
        z = np.asarray(t[4], float)[np.argsort(t[3])] + 1j * np.asarray(t[5], float)[np.argsort(t[3])]
        w = 2 * np.pi * f
        info = bdoc['results'][tag]
        mL, mN = info['L_model'], info['b_models'][0]
        folds = s._make_folds(f, s.GUARD_DEC, s.K_FOLDS, 4)
        fidx_info = []
        for fs in folds:
            k = fs['k']
            tr = np.asarray(fs['tr'], int)
            w_tr, z_tr = w[tr], z[tr]
            wt_tr = _weights_for_z(z_tr)
            pL0 = np.asarray(fits_cache[(tag, 'main', k, mL)]['p'], float)
            pN0 = np.asarray(fits_cache[(tag, 'main', k, mN)]['p'], float)
            cands = []
            for mdl, p0 in ((mL, pL0), (mN, pN0)):
                zz = fm.MODELS[mdl]['z'](w_tr, p0)
                rss = float(np.sum(np.abs((zz - z_tr) * wt_tr) ** 2))
                wrms = float(np.sqrt(np.mean(np.abs(zz - z_tr) ** 2 / np.abs(z_tr) ** 2)))
                cands.append((rss, mdl, zz, wrms, p0))
            cands.sort(key=lambda x: (round(x[0], 12),))
            rss_ref, ref_m, zref_tr, ref_wrms, p_ref = cands[0]
            ref_is_L = (ref_m == mL)
            # 非参考模型在原始训练集上相对参考模型 RSS 的超出比例
            nonref_c = cands[1]
            nonref_base_excess = (nonref_c[0] - rss_ref) / rss_ref
            # 参考模型与另一模型在原始训练集上的相对 RSS 差
            fidx_info.append(dict(
                fold_id=int(k), ref_is_L=ref_is_L, ref_model=ref_m,
                ref_wrms_pct=ref_wrms * 100, ref_unrel=bool(ref_wrms > 0.05),
                nonref_base_excess_over_gen=nonref_base_excess,
                L_base_excess_over_gen=(cands[1 if ref_is_L else 0][0] - rss_ref) / rss_ref,
                N_base_excess_over_gen=(cands[1 if not ref_is_L else 0][0] - rss_ref) / rss_ref,
            ))
        rel_idx = [i for i, fi in enumerate(fidx_info) if not fi['ref_unrel']]

        out[tag] = dict(L=mL, nonL=mN, fold_info=fidx_info, n_rel_folds=len(rel_idx), blocks={})
        for blk in BLOCKS:
            cols = rep[tag][str(blk)]
            B = len(cols[0]['diff_mean_se'])
            # 每折每 replicate 的 diff 与收敛标志
            diff_f = [np.array([np.nan if x is None else x for x in cols[i]['diff_mean_se']], float)
                      for i in range(4)]
            convL_f = [np.array([bool(x) for x in cols[i]['L_converged']], bool) for i in range(4)]
            convN_f = [np.array([bool(x) for x in cols[i]['N_converged']], bool) for i in range(4)]
            # 原运行 pooled 有效掩码：所有可靠折 L 与 N 均 converged 且 diff 有限
            orig_ok = np.ones(B, bool)
            for i in rel_idx:
                orig_ok &= convL_f[i] & convN_f[i] & np.isfinite(diff_f[i])
            d_mat_rel = np.array([diff_f[i] for i in rel_idx])     # (n_rel, B)
            d_orig = np.nanmean(d_mat_rel, axis=0)

            orig_bs = info['pair_comparisons'][0]['block_sensitivity'][str(blk)]
            st_orig = boot_stats(d_orig[orig_ok])
            ci_diff = (max(abs(st_orig['ci'][0] - orig_bs['ci'][0]),
                           abs(st_orig['ci'][1] - orig_bs['ci'][1]))
                       if (st_orig['ci'] and orig_bs.get('ci')) else None)
            mci_diff = (max(abs(st_orig['mci'][0] - orig_bs['median_ci'][0]),
                            abs(st_orig['mci'][1] - orig_bs['median_ci'][1]))
                        if (st_orig['mci'] and orig_bs.get('median_ci')) else None)

            # 原运行剔除（不收敛）的 replicate 的方向与误差幅度（用其算出的测试误差点估计，即使未收敛）
            dropped = ~orig_ok
            d_all_cols = []
            for r in range(B):
                vals = [diff_f[i][r] for i in rel_idx if np.isfinite(diff_f[i][r])]
                d_all_cols.append(np.mean(vals) if vals else np.nan)
            d_all = np.array(d_all_cols)
            drop_L_frac = float(np.mean(d_all[dropped] < 0)) if np.any(dropped) else None
            keep_L_frac = float(np.mean(d_orig[orig_ok] < 0)) if np.any(orig_ok) else None

            # 非收敛发生在 L 还是 N（可靠折中）
            nonconv_L_any = np.zeros(B, bool)
            nonconv_N_any = np.zeros(B, bool)
            for i in rel_idx:
                nonconv_L_any |= ~convL_f[i]
                nonconv_N_any |= ~convN_f[i]

            # 逐 replicate 辅助函数：可靠折中某侧某指标
            def col_f(i, key):
                vals = cols[i][key]
                out_v = np.full(B, np.nan)
                for r, v in enumerate(vals):
                    if isinstance(v, bool):
                        out_v[r] = 1.0 if v else 0.0
                    elif v is not None and np.isfinite(v):
                        out_v[r] = float(v)
                return out_v

            egL = [col_f(i, 'L_excess_over_gen') for i in range(4)]
            egN = [col_f(i, 'N_excess_over_gen') for i in range(4)]
            rrL = [col_f(i, 'L_rss_ratio') for i in range(4)]
            rrN = [col_f(i, 'N_rss_ratio') for i in range(4)]
            bdL = [col_f(i, 'L_at_bound_flag') for i in range(4)]
            bdN = [col_f(i, 'N_at_bound_flag') for i in range(4)]
            shL = [col_f(i, 'L_max_y_shift') for i in range(4)]
            shN = [col_f(i, 'N_max_y_shift') for i in range(4)]
            twL = [col_f(i, 'L_test_wrms_pct') for i in range(4)]
            twN = [col_f(i, 'N_test_wrms_pct') for i in range(4)]

            # 非参考侧指标矩阵（按每折 ref_is_L 取非参考侧）
            nonref_eg = np.array([ (egN[i] if fidx_info[i]['ref_is_L'] else egL[i]) for i in range(4) ])
            nonref_bd = np.array([ (bdN[i] if fidx_info[i]['ref_is_L'] else bdL[i]) for i in range(4) ])
            nonref_sh = np.array([ (shN[i] if fidx_info[i]['ref_is_L'] else shL[i]) for i in range(4) ])
            ref_eg = np.array([ (egL[i] if fidx_info[i]['ref_is_L'] else egN[i]) for i in range(4) ])

            def any_rel(mat):
                return np.any(mat[rel_idx] > 0.5, axis=0) if mat.dtype == bool else None

            # 布尔矩阵的 any over rel_idx
            def any_bool(mat_bool):
                sub = mat_bool[rel_idx]
                return np.any(sub, axis=0)

            cand_masks = {
                'C0_no_extra_filter(on orig_ok baseline)': np.zeros(B, bool),
                'C1_nonref_excess_over_gen_gt0.5':
                    any_bool(nonref_eg > 0.5),
                'C2_nonref_excess_over_gen_gt0.2':
                    any_bool(nonref_eg > 0.2),
                'C3_any_model_rss_ratio_gt1p0001':
                    any_bool(np.array([(rrL[i] > 1.0001) | (rrN[i] > 1.0001) for i in range(4)])),
                'C4_nonref_excess_above_baseline_gt0.2':  # 非参考 excess 超出其原始训练基线 excess 0.2 以上
                    any_bool(np.array([
                        ((egN[i] if fidx_info[i]['ref_is_L'] else egL[i])
                         - fidx_info[i]['nonref_base_excess_over_gen']) > 0.2
                        for i in range(4)])),
                'C5_nonref_at_bound':
                    any_bool(nonref_bd > 0.5),
                'C6_any_at_bound(L_or_N)':
                    any_bool(np.array([(bdL[i] > 0.5) | (bdN[i] > 0.5) for i in range(4)])),
                'C7_nonref_large_shift_gt0.5':
                    any_bool(nonref_sh > 0.5),
                'C8_extreme_test_wrms_gt100pct':
                    any_bool(np.array([(twL[i] > 100) | (twN[i] > 100) for i in range(4)])),
                'C9_numeric_combo(nonref_eg>0.5_or_rr>1.0001_or_extreme_test)':
                    any_bool(np.array([
                        (nonref_eg[i] > 0.5) | (rrL[i] > 1.0001) | (rrN[i] > 1.0001)
                        | (twL[i] > 100) | (twN[i] > 100) for i in range(4)])),
            }
            rules_out = {}
            base_st = boot_stats(d_orig[orig_ok])
            for cname, m in cand_masks.items():
                mk = m & orig_ok
                kp = (~m) & orig_ok
                dk = d_orig[kp]
                dm = d_orig[mk]
                st_k = boot_stats(dk)
                rules_out[cname] = dict(
                    n_flagged=int(np.sum(mk)), n_kept=int(np.sum(kp)),
                    frac_flagged_of_valid=round(float(np.sum(mk)) / max(1, int(np.sum(orig_ok))), 4),
                    frac_L_better_in_flagged=(round(float(np.mean(dm < 0)), 4) if len(dm) else None),
                    frac_L_better_in_kept=(round(float(np.mean(dk < 0)), 4) if len(dk) else None),
                    mean_diff_flagged=(round(float(np.mean(dm)), 6) if len(dm) else None),
                    median_diff_flagged=(round(float(np.median(dm)), 6) if len(dm) else None),
                    mean_diff_kept=(round(float(np.mean(dk)), 6) if len(dk) else None),
                    median_diff_kept=(round(float(np.median(dk)), 6) if len(dk) else None),
                    kept_ci=st_k['ci'], kept_mci=st_k['mci'],
                    kept_heavy_tail=st_k['heavy_tail'],
                    kept_prob_L_better=st_k['prob_L_better'],
                )

            # 训练指标分布（在有效 replicate 内、区分非参考/参考侧）
            def rel_vals_per_fold(mat, mask):
                out_l = []
                for i in rel_idx:
                    out_l.extend([mat[i][r] for r in range(B) if mask[r] and np.isfinite(mat[i][r])])
                return out_l

            train_q = {}
            for side_name, mats in (
                ('nonref_excess_over_gen', nonref_eg),
                ('ref_excess_over_gen', ref_eg),
                ('nonref_max_y_shift', nonref_sh),
            ):
                train_q[side_name] = qs(rel_vals_per_fold(mats, orig_ok))
            # 贴边界比例按 L 是否为参考侧分解
            ref_bd = np.array([(bdL[i] if fidx_info[i]['ref_is_L'] else bdN[i]) for i in range(4)])
            atb_nonref = float(np.mean(np.concatenate([
                nonref_bd[i][orig_ok] for i in rel_idx])) > 0.5)
            atb_ref = float(np.mean(np.concatenate([
                ref_bd[i][orig_ok] for i in rel_idx])) > 0.5)

            # 尾部重合：在 orig_ok 内按 |d_orig| 前 5% 与前/后方向尾部分析
            idx_valid = np.where(orig_ok)[0]
            abs_d = np.abs(d_orig[idx_valid])
            top5_set = set(idx_valid[np.argsort(-abs_d)[:max(1, int(round(0.05 * len(idx_valid))))]].tolist())
            neg_tail_cut = float(np.percentile(d_orig[idx_valid], 2.5))
            pos_tail_cut = float(np.percentile(d_orig[idx_valid], 97.5))
            neg_tail_set = set(idx_valid[d_orig[idx_valid] <= neg_tail_cut].tolist())  # L 显著更优尾
            pos_tail_set = set(idx_valid[d_orig[idx_valid] >= pos_tail_cut].tolist())  # L 显著更差尾

            def frac_in_set(mask, s):
                return round(float(np.mean([mask[r] for r in s])), 4) if s else None

            nonref_eg_gt05_any = any_bool(nonref_eg > 0.5)
            nonref_eg_dev02_any = np.array([
                any(( (egN[i][r] if fidx_info[i]['ref_is_L'] else egL[i][r]) - fidx_info[i]['nonref_base_excess_over_gen']) > 0.2
                     for i in rel_idx) for r in range(B)])
            nonref_bd_any = any_bool(nonref_bd > 0.5)
            rest_set = set(idx_valid.tolist()) - top5_set
            overlap = dict(
                top5pct_abs_diff=frac_in_set(nonref_eg_gt05_any, top5_set),
                rest_abs_diff=frac_in_set(nonref_eg_gt05_any, rest_set),
                top5pct_nonref_dev_from_base_gt0p2=frac_in_set(nonref_eg_dev02_any, top5_set),
                rest_nonref_dev_from_base_gt0p2=frac_in_set(nonref_eg_dev02_any, rest_set),
                neg_tail_L_better_nonref_eg_gt05=frac_in_set(nonref_eg_gt05_any, neg_tail_set),
                pos_tail_L_worse_nonref_eg_gt05=frac_in_set(nonref_eg_gt05_any, pos_tail_set),
                neg_tail_L_better_nonref_bound=frac_in_set(nonref_bd_any, neg_tail_set),
                pos_tail_L_worse_nonref_bound=frac_in_set(nonref_bd_any, pos_tail_set),
            )

            out[tag]['blocks'][str(blk)] = dict(
                verify_exact_ci_diff_vs_stageB=ci_diff,
                verify_exact_mci_diff_vs_stageB=mci_diff,
                audit_naive_baseline_ci=adoc['spectra'][tag][str(blk)]['aggregate']['baseline']['ci'],
                stageB_orig_ci=orig_bs['ci'],
                n_total_reps=B, n_orig_valid=int(np.sum(orig_ok)),
                n_orig_dropped_nonconv=int(np.sum(dropped)),
                frac_L_better_in_dropped=round(drop_L_frac, 4) if drop_L_frac is not None else None,
                frac_L_better_in_orig_valid=round(keep_L_frac, 4) if keep_L_frac is not None else None,
                n_dropped_L_nonconv_only=int(np.sum(nonconv_L_any & ~nonconv_N_any)),
                n_dropped_N_nonconv_only=int(np.sum(nonconv_N_any & ~nonconv_L_any)),
                n_dropped_both_nonconv=int(np.sum(nonconv_L_any & nonconv_N_any)),
                orig_valid_baseline_stats=st_orig,
                nonref_baseline_train_excess_range=[
                    round(min(fidx_info[i]['nonref_base_excess_over_gen'] for i in rel_idx), 4),
                    round(max(fidx_info[i]['nonref_base_excess_over_gen'] for i in rel_idx), 4)],
                train_quantiles_on_orig_valid=train_q,
                at_bound_frac_nonref_side=round(atb_nonref, 4),
                at_bound_frac_ref_side=round(atb_ref, 4),
                candidate_rules=rules_out,
                tail_overlap=overlap,
            )

    dst = BANK / 'staged_d7_3_b_rss_audit_analysis.json'
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', dst)
    for tag in FIRST6:
        print('===', tag, 'nonL=', out[tag]['nonL'], 'folds ref_unrel=',
              [fi['ref_unrel'] for fi in out[tag]['fold_info']])
        for blk in BLOCKS:
            b = out[tag]['blocks'][str(blk)]
            cd_ = b["verify_exact_ci_diff_vs_stageB"]; md_ = b["verify_exact_mci_diff_vs_stageB"]
            print(f'  b{blk}: ci_diff={(cd_ if cd_ is not None else float("nan")):.3e} mci_diff={(md_ if md_ is not None else float("nan")):.3e} '
                  f'n_valid={b["n_orig_valid"]}/{b["n_total_reps"]} dropped_L_only={b["n_dropped_L_nonconv_only"]} '
                  f'dropped_N_only={b["n_dropped_N_nonconv_only"]} both={b["n_dropped_both_nonconv"]} '
                  f'drop_Lfrac={b["frac_L_better_in_dropped"]} vs keep={b["frac_L_better_in_orig_valid"]}')
            print(f'      nonref_base_excess={b["nonref_baseline_train_excess_range"]} '
                  f'nonref_eg_q50/95={b["train_quantiles_on_orig_valid"]["nonref_excess_over_gen"].get("50")}/'
                  f'{b["train_quantiles_on_orig_valid"]["nonref_excess_over_gen"].get("95")} '
                  f'atb_nonref/ref={b["at_bound_frac_nonref_side"]}/{b["at_bound_frac_ref_side"]}')
            for ck, cv in b['candidate_rules'].items():
                print(f'      {ck[:46]:46s} flag={cv["frac_flagged_of_valid"]:.3f} '
                      f'Lfrac(flag/keep)={cv["frac_L_better_in_flagged"]}/{cv["frac_L_better_in_kept"]} '
                      f'keep_ci={[round(x,5) for x in cv["kept_ci"]] if cv["kept_ci"] else None} '
                      f'mci={[round(x,5) for x in cv["kept_mci"]] if cv["kept_mci"] else None} '
                      f'pL={cv["kept_prob_L_better"]} ht={cv["kept_heavy_tail"]}')
            print('      tail_overlap:', b['tail_overlap'])


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""D7.3 阶段 B 后续：CV 折几何审计（纯频率几何，零拟合、只读研究）。

目的（对应 reviewer 顺序 2–3）：
1. 统计首批 6 条目标谱与所有语料中不同频率网格（按 N 与 log10 频率端点分组代表）的网格特征。
2. 审计现有点数隔离（embargo 0/2/4/8 点/侧）与 log-f 距离隔离（每侧 δ dec）下：
   - 测试块跨度 T、实际单侧隔离宽度、最大训练空洞 max_train_gap_dec、训练点数与训练频率覆盖范围；
   - 在“最大训练空洞 ≤ G_max（候选 1.2/1.5 dec，不写死）且实际单侧隔离 ≥ δ_min”下哪些折满足、哪些 fold_geometry_invalid。
3. 探索不写死的候选新几何：
   - 全覆盖 K 折但增大 K（K=4/6/8/10/12）以收窄测试块；
   - 固定宽度局部连续测试窗（窗宽 W dec、单侧距离隔离 δ dec、非穷尽覆盖，未测试内部点仍留训练集）。
输出 research/synth_bank/staged_d7_3_geometry_audit.json 供写报告。
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]

GUARD_DEC = 0.3
K_MAIN = 4
G_MAX_CAND = (1.2, 1.5)          # reviewer 提出的待研究候选，不是已证明的阈值
DELTA_MIN_CAND = (0.05, 0.10)    # 单侧最小隔离候选
MIN_TRAIN_PTS_CAND = (20, 30)    # 训练点数下限候选


def _load_spectra_f():
    import staged_d7_v2_shadow as d7s
    first6 = ['S069_arcRL_v8', 'S073_arc3RL_v2', 'S076_arc3RL_v5',
              'MoO3-OER-0.8V', 'MoO3-OER-0.9V', 'MoO3-环氧化-0.7V']
    all_t = d7s._load_tasks('all')
    by_tag = {t[1]: np.sort(np.asarray(t[3], float)) for t in all_t}
    groups = defaultdict(list)
    for t in all_t:
        f = np.sort(np.asarray(t[3], float))
        lf = np.log10(f)
        step_med = float(np.median(np.diff(lf)))
        key = (len(f), round(float(lf.min()), 2), round(float(lf.max()), 2),
               round(step_med, 4))
        groups[key].append(t[1])
    return by_tag, first6, groups


def _fold_metrics(lf, te_test, excl_idx=None):
    """te_test 为真正测试点索引；excl_idx 为从训练剔除的总索引（测试+隔离），缺省=te_test。

    test_span_dec 用真实测试首末点计算；隔离距离用真实测试首/末点到左右最近训练点的距离。
    """
    n = len(lf)
    te = np.asarray(te_test, int)
    ex = np.asarray(excl_idx if excl_idx is not None else te, int)
    tr = np.setdiff1d(np.arange(n), ex)
    tr_left = tr[tr < te[0]]
    tr_right = tr[tr > te[-1]]
    last_left = int(tr_left[-1]) if len(tr_left) else None
    first_right = int(tr_right[0]) if len(tr_right) else None
    left_iso = float(lf[te[0]] - lf[last_left]) if last_left is not None else None
    right_iso = float(lf[first_right] - lf[te[-1]]) if first_right is not None else None
    lf_tr = lf[tr]
    max_gap = float(np.max(np.diff(lf_tr))) if len(lf_tr) > 1 else None
    return dict(
        n_train=int(len(tr)), n_test=int(len(te)), n_excluded_total=int(len(ex)),
        test_lo_lf=round(float(lf[te[0]]), 4), test_hi_lf=round(float(lf[te[-1]]), 4),
        test_span_dec=round(float(lf[te[-1]] - lf[te[0]]), 4),
        train_lo_lf=round(float(lf_tr[0]), 4) if len(lf_tr) else None,
        train_hi_lf=round(float(lf_tr[-1]), 4) if len(lf_tr) else None,
        train_span_dec=round(float(lf_tr[-1] - lf_tr[0]), 4) if len(lf_tr) else None,
        actual_left_iso_dec=(round(left_iso, 4) if left_iso is not None else None),
        actual_right_iso_dec=(round(right_iso, 4) if right_iso is not None else None),
        min_side_iso_dec=(round(min(left_iso, right_iso), 4)
                          if (left_iso is not None and right_iso is not None) else None),
        max_train_gap_dec=(round(max_gap, 4) if max_gap is not None else None),
    )


def _contiguous_folds(lf, guard_dec, K):
    n = len(lf)
    internal = np.where((lf >= lf.min() + guard_dec) & (lf <= lf.max() - guard_dec))[0]
    i_lo, i_hi = int(internal[0]), int(internal[-1])
    edges = lf[i_lo] + np.arange(K + 1) * (lf[i_hi] - lf[i_lo]) / K
    te_list = []
    for k in range(K):
        te = np.where((lf >= edges[k]) &
                      (lf <= edges[k + 1] if k == K - 1 else lf < edges[k + 1]))[0]
        te = np.intersect1d(te, internal)
        te_list.append(te.astype(int).tolist())
    return internal, te_list


def make_point_embargo_folds(lf, guard_dec, K, embargo_pts):
    """现有点数 embargo 规则（只在 internal 内生效，保护 guard 锚点）。"""
    internal, te_list = _contiguous_folds(lf, guard_dec, K)
    out = []
    i0, i1 = int(internal[0]), int(internal[-1])
    for te_l in te_list:
        if not te_l:
            continue
        ex_lo = max(i0, te_l[0] - embargo_pts)
        ex_hi = min(i1 + 1, te_l[-1] + 1 + embargo_pts)
        out.append(_fold_metrics(lf, te_l, list(range(ex_lo, ex_hi))))
    return out


def make_distance_isolation_folds(lf, guard_dec, K, delta_dec):
    """log-f 距离隔离：测试区间外侧距离测试首/末点 < δ 的内部非测试点全部移出训练。"""
    internal, te_list = _contiguous_folds(lf, guard_dec, K)
    out = []
    for te_l in te_list:
        if not te_l:
            continue
        ex_mask = np.zeros(len(lf), bool)
        ex_mask[te_l] = True
        # 左侧：internal 中，lf >= lf[te0] - delta 且 < lf[te0]
        left_band = internal[(lf[internal] >= lf[te_l[0]] - delta_dec - 1e-12) & (lf[internal] < lf[te_l[0]])]
        right_band = internal[(lf[internal] <= lf[te_l[-1]] + delta_dec + 1e-12) & (lf[internal] > lf[te_l[-1]])]
        ex_mask[left_band] = True
        ex_mask[right_band] = True
        ex_idx = np.where(ex_mask)[0].tolist()
        out.append(_fold_metrics(lf, te_l, ex_idx))
    return out


def make_window_folds(lf, guard_dec, n_windows, win_width_dec, delta_dec):
    """固定宽度局部连续测试窗（非穷尽覆盖）：未选为测试窗/隔离带的内部点全部留在训练集。

    窗中心在内部 log10 频率区间上等距分布（覆盖内部低、中、高位置但不强行铺满）。
    """
    lf_min, lf_max = float(lf.min()), float(lf.max())
    lo_lim, hi_lim = lf_min + guard_dec, lf_max - guard_dec
    internal = np.where((lf >= lo_lim) & (lf <= hi_lim))[0]
    i_lo, i_hi = int(internal[0]), int(internal[-1])
    centers = np.linspace(lf[i_lo], lf[i_hi], n_windows)
    half_w = win_width_dec / 2.0
    out = []
    for c in centers:
        lo_w, hi_w = c - half_w, c + half_w
        # 测试点：内部且落在 [lo_w, hi_w] 内
        te_pts = internal[(lf[internal] >= lo_w - 1e-12) & (lf[internal] <= hi_w + 1e-12)]
        if len(te_pts) < 2:
            continue
        # 隔离：测试首末点外侧 δ dec 内（单侧按实际测试首末点算距离隔离）
        left_band = internal[(lf[internal] >= lf[te_pts[0]] - delta_dec - 1e-12) & (lf[internal] < lf[te_pts[0]])]
        right_band = internal[(lf[internal] <= lf[te_pts[-1]] + delta_dec + 1e-12) & (lf[internal] > lf[te_pts[-1]])]
        excl = np.union1d(np.union1d(te_pts, left_band), right_band)
        out.append(_fold_metrics(lf, te_pts.tolist(), excl.tolist()))
    return out


def window_internal_coverage(lf, guard_dec, n_windows, win_width_dec, delta_dec):
    """非穷尽局部测试窗下，内部点（非 guard）中至少进入过一次测试折的比例，以及窗重叠对训练保留的影响。"""
    lo_lim, hi_lim = float(lf.min()) + guard_dec, float(lf.max()) - guard_dec
    internal = np.where((lf >= lo_lim) & (lf <= hi_lim))[0]
    i_lo, i_hi = int(internal[0]), int(internal[-1])
    centers = np.linspace(lf[i_lo], lf[i_hi], n_windows)
    half_w = win_width_dec / 2.0
    ever_test = np.zeros(len(lf), bool)
    ever_excl = np.zeros(len(lf), bool)
    for c in centers:
        lo_w, hi_w = c - half_w, c + half_w
        te_pts = internal[(lf[internal] >= lo_w - 1e-12) & (lf[internal] <= hi_w + 1e-12)]
        if len(te_pts) < 2:
            continue
        left_band = internal[(lf[internal] >= lf[te_pts[0]] - delta_dec - 1e-12) & (lf[internal] < lf[te_pts[0]])]
        right_band = internal[(lf[internal] <= lf[te_pts[-1]] + delta_dec + 1e-12) & (lf[internal] > lf[te_pts[-1]])]
        ever_test[te_pts] = True
        ever_excl[np.union1d(np.union1d(te_pts, left_band), right_band)] = True
    n_int = len(internal)
    return dict(
        frac_internal_ever_tested=round(float(np.sum(ever_test[internal])) / max(1, n_int), 4),
        frac_internal_ever_removed_from_train=round(float(np.sum(ever_excl[internal])) / max(1, n_int), 4),
    )


def _summarize_folds(folds, g_max, delta_min, min_train):
    if not folds:
        return dict(n_folds=0, n_valid=0, frac_valid=0.0, reasons=dict(no_folds=1))
    reasons = Counter()
    n_valid = 0
    gaps = []
    isos = []
    ntr = []
    tspan = []
    for f in folds:
        why = []
        g = f['max_train_gap_dec']
        iso = f['min_side_iso_dec']
        if f['n_test'] < 2:
            why.append('test_lt_2pts')
        if g is None or g > g_max + 1e-9:
            why.append('max_gap_gt_G_max')
        if iso is None or iso + 1e-9 < delta_min:
            why.append('side_iso_lt_delta_min')
        if f['n_train'] < min_train:
            why.append('n_train_lt_min')
        gaps.append(g); isos.append(iso); ntr.append(f['n_train']); tspan.append(f['test_span_dec'])
        if why:
            reasons.update(why)
        else:
            n_valid += 1
    return dict(
        n_folds=len(folds), n_valid=n_valid,
        frac_valid=round(n_valid / len(folds), 3),
        all_folds_valid=(n_valid == len(folds)),
        invalid_reason_counts=dict(reasons),
        max_train_gap_median=round(float(np.median(gaps)), 4) if gaps else None,
        max_train_gap_max=round(float(np.max(gaps)), 4) if gaps else None,
        side_iso_min=round(float(np.min(isos)), 4) if isos and all(x is not None for x in isos) else None,
        n_train_min=int(min(ntr)),
        test_span_median=round(float(np.median(tspan)), 4),
    )


def main():
    by_tag, first6, groups = _load_spectra_f()
    # 审计谱集：首批 6 条（优先全量出现）+ 每个不同频率网格的代表（标注代表谱与组内条数）
    grid_reps = []
    for key in sorted(groups):
        tags = sorted(groups[key])
        rep = next((t for t in first6 if t in tags), tags[0])
        grid_reps.append(dict(grid_key=key, rep_tag=rep, n_spectra_in_group=len(tags),
                              sample_tags=tags[:4]))
    audit_tags = list(first6)
    for g in grid_reps:
        if g['rep_tag'] not in audit_tags:
            audit_tags.append(g['rep_tag'])

    spectra_out = {}
    for tag in audit_tags:
        f = np.sort(by_tag[tag])
        lf = np.log10(f)
        df = np.diff(lf)
        internal, te4 = _contiguous_folds(lf, GUARD_DEC, K_MAIN)
        base = dict(
            n_points=len(f), lf_min=round(float(lf.min()), 4), lf_max=round(float(lf.max()), 4),
            total_span_dec=round(float(lf.max() - lf.min()), 4),
            step_dec_median=round(float(np.median(df)), 4),
            step_dec_min=round(float(np.min(df)), 4), step_dec_max=round(float(np.max(df)), 4),
            n_guard_low=int(np.sum(lf < lf.min() + GUARD_DEC)),
            n_guard_high=int(np.sum(lf > lf.max() - GUARD_DEC)),
            n_internal=int(len(internal)),
            internal_span_dec=round(float(lf[internal[-1]] - lf[internal[0]]), 4),
            test_span_dec_k4=[round(float(lf[np.asarray(t)[-1]] - lf[np.asarray(t)[0]]), 4) for t in te4 if len(t)],
        )

        # 1) 点数隔离对照（embargo 0/2/4/8）
        point_res = {}
        for emb in (0, 2, 4, 8):
            folds = make_point_embargo_folds(lf, GUARD_DEC, K_MAIN, emb)
            combos = {f'G{g}_d{d}_nt{m}': _summarize_folds(folds, g, d, m)
                      for g in G_MAX_CAND for d in DELTA_MIN_CAND for m in MIN_TRAIN_PTS_CAND}
            point_res[str(emb)] = dict(folds=folds, constraints=combos)

        # 2) log-f 距离隔离 δ（单侧）K=4
        dist_res = {}
        for delta in (0.0, 0.05, 0.10, 0.15, 0.20, 0.25):
            folds = make_distance_isolation_folds(lf, GUARD_DEC, K_MAIN, delta)
            combos = {f'G{g}_d{d}_nt{m}': _summarize_folds(folds, g, d, m)
                      for g in G_MAX_CAND for d in DELTA_MIN_CAND for m in MIN_TRAIN_PTS_CAND}
            dist_res[f'{delta:.2f}'] = dict(folds=folds, constraints=combos)

        # 3) 全覆盖 K 折但增大 K + 频率距离隔离 δ
        k_grid = {}
        for K in (4, 6, 8, 10, 12):
            for delta in (0.05, 0.10, 0.15):
                folds = make_distance_isolation_folds(lf, GUARD_DEC, K, delta)
                # 对 K>4，_summarize 汇总每折有效，所有折都有效才算 K 可行
                k_grid[f'K{K}_d{delta:.2f}'] = {
                    f'G{g}_nt{m}': _summarize_folds(folds, g, delta, m)
                    for g in G_MAX_CAND for m in (20,)
                }

        # 4) 固定宽度局部连续测试窗（非穷尽覆盖）+ 频率距离隔离
        win_grid = {}
        for n_w in (4, 5, 6):
            for W in (0.4, 0.6, 0.8):
                for delta in (0.05, 0.10, 0.15):
                    folds = make_window_folds(lf, GUARD_DEC, n_w, W, delta)
                    key = f'nw{n_w}_W{W:.2f}_d{delta:.2f}'
                    win_grid[key] = {
                        'folds_summary': _summarize_folds(folds, 1.2, 0.05, 20),
                        f'G1.2': _summarize_folds(folds, 1.2, delta, 20),
                        f'G1.5': _summarize_folds(folds, 1.5, delta, 20),
                        'fold_max_gaps': [f['max_train_gap_dec'] for f in folds],
                        'fold_side_iso': [f['min_side_iso_dec'] for f in folds],
                        'coverage': window_internal_coverage(lf, GUARD_DEC, n_w, W, delta),
                    }

        spectra_out[tag] = dict(base=base, point_embargo=point_res,
                                distance_isolation=dist_res,
                                full_coverage_K=k_grid, local_windows=win_grid)

    # 汇总可行性跨谱统计：每候选配置在多少个谱上“全部折满足约束”
    cross_spec = dict(full_coverage_K={}, local_windows={}, point_embargo={}, distance_K4={})
    # 按键名汇总
    sample_keys_k = list(spectra_out[first6[0]]['full_coverage_K'].keys())
    for sk in sample_keys_k:
        for g in G_MAX_CAND:
            n_all_ok = sum(1 for tag in audit_tags
                           if spectra_out[tag]['full_coverage_K'][sk][f'G{g}_nt20']['all_folds_valid'])
            n_first6_ok = sum(1 for tag in first6
                              if spectra_out[tag]['full_coverage_K'][sk][f'G{g}_nt20']['all_folds_valid'])
            cross_spec['full_coverage_K'][f'{sk}_G{g}'] = dict(
                n_grids_all_folds_ok=n_all_ok, n_grids_total=len(audit_tags),
                n_first6_ok=n_first6_ok, n_first6_total=len(first6))
    sample_keys_w = [k for k in spectra_out[first6[0]]['local_windows'].keys()]
    for wk in sample_keys_w:
        for g in G_MAX_CAND:
            n_all_ok = sum(1 for tag in audit_tags
                           if spectra_out[tag]['local_windows'][wk][f'G{g}']['all_folds_valid'])
            n_first6_ok = sum(1 for tag in first6
                              if spectra_out[tag]['local_windows'][wk][f'G{g}']['all_folds_valid'])
            cross_spec['local_windows'][f'{wk}_G{g}'] = dict(
                n_grids_all_folds_ok=n_all_ok, n_grids_total=len(audit_tags),
                n_first6_ok=n_first6_ok, n_first6_total=len(first6))
    for pk in ('0', '2', '4', '8'):
        for g in G_MAX_CAND:
            for d in DELTA_MIN_CAND:
                ck = f'G{g}_d{d}_nt20'
                cross_spec['point_embargo'][f'emb{pk}_{ck}'] = dict(
                    n_grids_all_folds_ok=sum(1 for tag in audit_tags if spectra_out[tag]['point_embargo'][pk]['constraints'][ck]['all_folds_valid']),
                    n_grids_total=len(audit_tags),
                    n_first6_ok=sum(1 for tag in first6 if spectra_out[tag]['point_embargo'][pk]['constraints'][ck]['all_folds_valid']),
                    n_first6_total=len(first6))
    for dk in spectra_out[first6[0]]['distance_isolation']:
        for g in G_MAX_CAND:
            for d in DELTA_MIN_CAND:
                ck = f'G{g}_d{d}_nt20'
                cross_spec['distance_K4'][f'dist{dk}_{ck}'] = dict(
                    n_grids_all_folds_ok=sum(1 for tag in audit_tags if spectra_out[tag]['distance_isolation'][dk]['constraints'][ck]['all_folds_valid']),
                    n_grids_total=len(audit_tags),
                    n_first6_ok=sum(1 for tag in first6 if spectra_out[tag]['distance_isolation'][dk]['constraints'][ck]['all_folds_valid']),
                    n_first6_total=len(first6))

    # 5) 内部相邻测试折边界隔离（首/末折朝向 guard 锚点的外侧不计 δ_min，因为 guard 锚点按设计保留在训练集）
    interior_iso_feas = {}
    n_spec_total = sum(g['n_spectra_in_group'] for g in grid_reps)
    for K in (4, 6, 8, 10):
        for delta in (0.05, 0.10):
            for G in G_MAX_CAND:
                n_grp_ok = 0; n_spec_ok = 0; n_f6_ok = 0; bad_grp = []
                max_gap_overall = 0.0
                for g in grid_reps:
                    t = g['rep_tag']
                    lf = np.log10(np.sort(by_tag[t]))
                    fs = make_distance_isolation_folds(lf, GUARD_DEC, K, delta)
                    ok_all = True
                    for k, f in enumerate(fs):
                        isos = []
                        if k > 0:
                            isos.append(f['actual_left_iso_dec'])
                        if k < len(fs) - 1:
                            isos.append(f['actual_right_iso_dec'])
                        iso_in = min(isos) if isos else 99.0
                        max_gap_overall = max(max_gap_overall, f['max_train_gap_dec'])
                        if (f['max_train_gap_dec'] > G + 1e-9 or f['n_train'] < 20
                                or f['n_test'] < 2 or iso_in + 1e-9 < delta):
                            ok_all = False
                    if ok_all:
                        n_grp_ok += 1
                        n_spec_ok += g['n_spectra_in_group']
                    else:
                        bad_grp.append(dict(rep_tag=t, n_spectra=g['n_spectra_in_group']))
                for t in first6:
                    lf = np.log10(np.sort(by_tag[t]))
                    fs = make_distance_isolation_folds(lf, GUARD_DEC, K, delta)
                    good = True
                    for k, f in enumerate(fs):
                        isos = []
                        if k > 0:
                            isos.append(f['actual_left_iso_dec'])
                        if k < len(fs) - 1:
                            isos.append(f['actual_right_iso_dec'])
                        if f['max_train_gap_dec'] > G + 1e-9 or f['n_train'] < 20 or min(isos) < delta - 1e-9:
                            good = False
                    if good:
                        n_f6_ok += 1
                interior_iso_feas[f'K{K}_d{delta:.2f}_G{G}'] = dict(
                    n_groups_ok=n_grp_ok, n_groups_total=len(grid_reps),
                    n_spectra_ok=n_spec_ok, n_spectra_total=n_spec_total,
                    n_first6_ok=n_f6_ok, max_train_gap_over_all_folds=round(max_gap_overall, 4),
                    failing_groups=bad_grp)
    cross_spec['interior_boundary_isolation'] = interior_iso_feas

    meta = dict(
        script='staged_d7_3_geometry_audit.py', guard_dec=GUARD_DEC, K_main=K_MAIN,
        G_max_candidates=list(G_MAX_CAND), delta_min_candidates=list(DELTA_MIN_CAND),
        min_train_pts_candidates=list(MIN_TRAIN_PTS_CAND),
        n_unique_frequency_grids=len(groups), n_grid_groups=grid_reps,
        n_spectra_audited=len(audit_tags), first6=first6, audit_tags=audit_tags,
        note='纯频率几何审计，零拟合；1.2/1.5 dec 等为待验证候选而非已证明阈值',
    )
    out = dict(meta=meta, cross_spectrum_feasibility=cross_spec, spectra=spectra_out)
    dst = BANK / 'staged_d7_3_geometry_audit.json'
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', dst, 'grids:', len(groups), 'audited:', len(audit_tags))
    print('grid groups:')
    for g in grid_reps:
        f = np.sort(by_tag[g['rep_tag']]); lf = np.log10(f)
        print(' ', g['grid_key'], 'count=', g['n_spectra_in_group'], 'rep=', g['rep_tag'],
              'step=', round(float(np.median(np.diff(lf))), 4),
              'k4 test_span=', spectra_out[g['rep_tag']]['base']['test_span_dec_k4'])


if __name__ == '__main__':
    main()

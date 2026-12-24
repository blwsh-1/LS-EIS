# -*- coding: utf-8 -*-
"""D7.3 Cross-topology evidence validation（首批方法验证，只读研究）。

问题：P-L 与竞争非 L 拓扑，在考虑频率残差相关和参数复杂度之后，对**未参与拟合**
的数据哪个预测更稳定？不做条件于 P-L 的 profile（profile 只做参数诊断）。

方法（两种主判据 + 稳定性检查）：
1. 连续频率段留出 CV（不随机打散）：K=4 / 5 / 7 个对数频宽等宽连续块，逐块留出，
   两边用相同训练点、相同权重（wt=1/max(|Z|,floor)）、同一最优化设置；
   同时报全部折与“内部折”（不含贴 f_min/f_max 的端块，端块为外推预测）结果。
   误差用复阻抗联合相对误差：e_re=ΔRe/|Z|、e_im=ΔIm/|Z|，主指标 se=|ΔZ|²/|Z|²。
2. 配对 block bootstrap：对全谱的 out-of-fold 逐点差值 d_i=se_L,i−se_nonL,i
   按连续频率块有放回抽样（块长 b=2/4/8），得到预测误差差值分布、95% CI 与
   P(L 更优)。块长敏感性 + 留出划分敏感性一起决定 verdict。

不修改生产、不改 1.8、不改 Stage C 快照。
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
OUT = BANK / 'staged_d7_3_crosstopo.json'

TARGETS = {
    'synth140': ['S069_arcRL_v8', 'S073_arc3RL_v2', 'S076_arc3RL_v5'],
    'real45': ['MoO3-OER-0.8V', 'MoO3-OER-0.9V', 'MoO3-环氧化-0.7V'],
}
SPLITS = (4, 5, 7)
BLOCKS = (2, 4, 8)
N_BOOT = 2000
N_STARTS_CV = 8
N_STARTS_FULL = 8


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


def _fit_subset(model, w, z, idx, wt):
    """纯训练集拟合（fit_core.fit_one）：起点只用训练集内初值 + 随机扰动，

    不使用全谱参考解做 warm-start（避免留出频段信息泄漏）。
    """
    import numpy as np
    from fit_core import fit_one
    ww = np.asarray(w, float)[idx]
    zz = np.asarray(z, complex)[idx]
    out = fit_one(ww, zz, model, n_starts=N_STARTS_CV, seed=12345,
                  diag=False, p0_extra=None)
    if out.get('p') is None:
        return None
    return np.asarray(out['p'], float)


def _model_pred(model, w, p):
    import fit_models as fm
    return fm.MODELS[model]['z'](w, p)


def _residual_corr_lag(e):
    """残差相关长度（lag 数）：Re/Im 自相关降到 0.2 以下前的最大 lag。"""
    import numpy as np
    out = []
    for arr in (e.real, e.imag):
        a = np.asarray(arr, float)
        a = a - a.mean()
        var = float(np.sum(a * a))
        if var <= 0:
            out.append(1)
            continue
        lag_last = 1
        for k in range(1, min(12, len(a) // 2)):
            r = float(np.sum(a[:-k] * a[k:]) / var)
            if r < 0.2:
                lag_last = k
                break
            lag_last = k + 1
        out.append(lag_last)
    return max(out)


def _block_boot_ci(d, b, B=N_BOOT, seed=12345):
    import numpy as np
    n = len(d)
    rng = np.random.default_rng(seed)
    nb = int(np.ceil(n / b))
    vals = np.empty(B)
    for i in range(B):
        starts = rng.integers(0, n, size=nb)
        samp = np.concatenate([d[s:s + b] for s in starts])[:n]
        vals[i] = np.mean(samp)
    lo, hi = np.percentile(vals, [2.5, 97.5])
    return dict(mean=float(np.mean(d)), ci_lo=float(lo), ci_hi=float(hi),
                prob_L_better=float(np.mean(vals < 0)))


def _cv_for_model(model, w, z, wt, o, p_full):
    import numpy as np
    f = o  # 排序后的频率
    n = len(f)
    lf = np.log10(f)
    span = lf.max() - lf.min()
    out = {}
    for K in SPLITS:
        edges = lf.min() + np.arange(K + 1) * (span / K)
        folds = []
        for k in range(K):
            lo_e, hi_e = edges[k], edges[k + 1]
            te = np.where((lf >= lo_e) & (lf <= hi_e if k == K - 1 else lf < hi_e))[0]
            tr = np.where(~np.isin(np.arange(n), te))[0]
            folds.append((tr, te, k == 0 or k == K - 1))
        oos_se = np.full(n, np.nan)
        oos_re = np.full(n, np.nan)
        oos_im = np.full(n, np.nan)
        fold_info = []
        for tr, te, is_edge in folds:
            p_hat = _fit_subset(model, w, z, tr, wt)
            if p_hat is None:
                fold_info.append(dict(n_te=len(te), failed=True, edge=is_edge))
                continue
            zm = _model_pred(model, w, p_hat)[te]
            zz = z[te]
            se = np.abs(zm - zz) ** 2 / np.abs(zz) ** 2
            re = (zm.real - zz.real) / np.abs(zz)
            im = (zm.imag - zz.imag) / np.abs(zz)
            oos_se[te] = se
            oos_re[te] = re
            oos_im[te] = im
            fold_info.append(dict(n_te=len(te), failed=False, edge=is_edge,
                                  test_wrms_pct=round(float(np.sqrt(np.mean(se)) * 100), 3)))
        ok = np.isfinite(oos_se)
        interior_mask = np.zeros(n, bool)
        for tr, te, is_edge in folds:
            if not is_edge:
                interior_mask[te] = True
        interior_mask &= ok
        def _m(mask):
            if not mask.any():
                return None
            return dict(wrms_pct=round(float(np.sqrt(np.mean(oos_se[mask])) * 100), 4),
                        re_rms_pct=round(float(np.sqrt(np.mean(oos_re[mask] ** 2)) * 100), 4),
                        im_rms_pct=round(float(np.sqrt(np.mean(oos_im[mask] ** 2)) * 100), 4),
                        mean_se=float(np.mean(oos_se[mask])))
        out[str(K)] = dict(all=_m(ok), interior=_m(interior_mask),
                           oos_se=[(float(x) if np.isfinite(x) else None) for x in oos_se],
                           fold_info=fold_info)
    return out


def _worker(task):
    corpus, tag, sub, f, zre, zim = task
    try:
        import numpy as np
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
        from fit_core import _weights_for_z, _param_transform, LOGSPACE_FIT
        import fit_models as fm
        import fit_d7_v2 as d7

        f = np.asarray(f, float)
        z = np.asarray(zre, float) + 1j * np.asarray(zim, float)
        o = np.argsort(f)
        f = f[o]; z = z[o]
        w = 2 * np.pi * f
        wt = _weights_for_z(z)

        shadow = json.loads((BANK / f'staged_d7_v2_{corpus}_r3.json').read_text(
            encoding='utf-8'))['results'].get(tag) or {}
        d7v = shadow.get('d7_v2') or {}
        la = d7v.get('l_advantage') or {}
        m_L = la.get('best_L_model')
        if not m_L:
            be = (d7v.get('adoption_diagnostics') or {}).get('best_overall_excluded')
            m_L = be if (be and d7.model_has_inductor(be)) else shadow.get('chosen')
        nonl_list = []
        for m in ('N-nested2-R', la.get('best_nonL_model'),
                  shadow.get('chosen')):
            if m and m in fm.MODELS and not d7.model_has_inductor(m) and m not in nonl_list:
                nonl_list.append(m)
        if not m_L or d7.model_has_inductor(m_L) is False:
            return tag, dict(corpus=corpus, tag=tag,
                             error=f'L model not L: {m_L}')
        models = [m_L] + nonl_list[:3]

        # 参考全谱解：直接取 AUTO_REAL 的 fits（保证与既有参考一致）
        import fit_engine as fe
        res_auto = fe.fit_spectrum(f, z.real, z.imag, models=['AUTO_REAL'], auto=True)
        auto_fits = res_auto.get('fits') or {}
        cv = {}
        full_info = {}
        from fit_core import fit_one
        for m in models:
            md = fm.MODELS[m]
            fta = auto_fits.get(m) or {}
            p_ref = np.asarray(fta['p'], float) if (fta.get('p') is not None and not fta.get('skipped')) else None
            ref_source = 'AUTO_REAL'
            if p_ref is None:
                fo = fit_one(w, z, m, n_starts=16, seed=100, diag=False)
                p_ref = np.asarray(fo['p'], float)
                ref_source = 'fit_one_16'
            zm = _model_pred(m, w, p_ref)
            se_full = np.abs(zm - z) ** 2 / np.abs(z) ** 2
            rss_w = float(np.sum(np.abs((zm - z) * wt) ** 2))
            nb = 2 * len(z); kpar = md['nparam']
            bic = nb * np.log(max(rss_w / nb, 1e-30)) + kpar * np.log(nb)
            full_info[m] = dict(rwp_w_full_pct=round(float(np.sqrt(np.mean(se_full)) * 100), 4),
                                bic_full=round(float(bic), 2), k=kpar, ref_source=ref_source,
                                L_param={nm: round(float(p_ref[i]), 6) for i, nm in
                                         enumerate(md.get('param_names') or [])
                                         if str(nm).startswith('L') and str(nm)[1:].isdigit()})
            cv[m] = _cv_for_model(m, w, z, wt, f, p_ref)
            e = (zm - z) / np.abs(z)
            full_info[m]['resid_corr_lag'] = _residual_corr_lag(e)

        comparisons = []
        for mn in nonl_list[:3]:
            # 逐划分比较
            votes = []       # 'L' / 'nonL'
            per_split = {}
            for K in SPLITS:
                a = cv[m_L][str(K)]
                b = cv[mn][str(K)]
                if a['all'] and b['all']:
                    mL = a['all']['mean_se']; mn_ = b['all']['mean_se']
                    votes.append('L' if mL < mn_ else 'nonL')
                if a['interior'] and b['interior']:
                    mL = a['interior']['mean_se']; mn_ = b['interior']['mean_se']
                    votes.append('L' if mL < mn_ else 'nonL')
                per_split[str(K)] = dict(
                    L_all_wrms=a['all']['wrms_pct'] if a['all'] else None,
                    nonL_all_wrms=b['all']['wrms_pct'] if b['all'] else None,
                    L_interior_wrms=a['interior']['wrms_pct'] if a['interior'] else None,
                    nonL_interior_wrms=b['interior']['wrms_pct'] if b['interior'] else None,
                    L_re_im=(a['all']['re_rms_pct'], a['all']['im_rms_pct']) if a['all'] else None,
                    nonL_re_im=(b['all']['re_rms_pct'], b['all']['im_rms_pct']) if b['all'] else None,
                )
            # 配对 block bootstrap（K=5 的 oos 差值）
            seL = np.array([x if x is not None else np.nan
                            for x in cv[m_L]['5']['oos_se']])
            seN = np.array([x if x is not None else np.nan
                            for x in cv[mn]['5']['oos_se']])
            ok = np.isfinite(seL) & np.isfinite(seN)
            diff = (seL - seN)[ok]
            boots = {str(b): _block_boot_ci(diff, b, seed=54321 + b) for b in BLOCKS}
            # 汇总 verdict
            nL = votes.count('L'); nN = votes.count('nonL')
            b_l = sum(1 for v in boots.values() if v['ci_hi'] < 0)
            b_n = sum(1 for v in boots.values() if v['ci_lo'] > 0)
            if nL == len(votes) and b_l >= 2:
                verdict = 'L_better_robust'
            elif nN == len(votes) and b_n >= 2:
                verdict = 'nonL_better_robust'
            elif nL == len(votes):
                verdict = 'L_better_cv_only'
            elif nN == len(votes):
                verdict = 'nonL_better_cv_only'
            elif nL > nN:
                verdict = 'mixed_lean_L'
            elif nN > nL:
                verdict = 'mixed_lean_nonL'
            else:
                verdict = 'tie_unstable'
            comparisons.append(dict(
                L_model=m_L, nonL_model=mn,
                per_split=per_split, cv_votes=votes,
                n_L_votes=nL, n_nonL_votes=nN,
                paired_boot_K5=boots,
                boot_sig_L_blocks=b_l, boot_sig_nonL_blocks=b_n,
                verdict=verdict,
            ))
        return tag, dict(corpus=corpus, sub=sub, tag=tag,
                         L_model=m_L, nonL_models=nonl_list[:3],
                         full_fit=full_info, cv=cv, comparisons=comparisons,
                         error=None)
    except Exception:
        return tag, dict(corpus=corpus, tag=tag,
                         error=traceback.format_exc()[-900:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--tags', default=None)
    ap.add_argument('--out', default=str(OUT))
    a = ap.parse_args()
    tasks = _load_tasks()
    if a.tags:
        want = {x.strip() for x in a.tags.split(',') if x.strip()}
        tasks = [t for t in tasks if t[1] in want]
    print('d7.3 tasks', len(tasks), flush=True)
    out = Path(a.out)
    results = {}
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(_worker, t): t[1] for t in tasks}
        for i, fu in enumerate(as_completed(futs), 1):
            tag, r = fu.result()
            results[tag] = r
            vs = [(c['nonL_model'], c['verdict']) for c in r.get('comparisons') or []]
            print(f'  {i}/{len(tasks)} {tag} {vs} err={r.get("error")} '
                  f'{time.time()-t0:.0f}s', flush=True)
    meta = dict(script='staged_d7_3_crosstopo.py',
                generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                n=len(results), wall_secs=round(time.time() - t0, 1),
                method='contiguous band CV (K=4,5,7, cold train-only starts n=8) + paired block bootstrap (b=2,4,8)',
                note='只读研究：不改生产、不改 1.8')
    out.write_text(json.dumps(dict(meta=meta, results=results),
                              ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', out, 'wall', meta['wall_secs'])


if __name__ == '__main__':
    main()

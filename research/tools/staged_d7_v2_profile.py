# -*- coding: utf-8 -*-
"""Stage D7 v2 / Q12：L 参数 profile likelihood 专项（只读研究工具）。

对 13 条重点谱的含 L 模型（chosen / best_L，单 L1）：
  · 先跑 AUTO_REAL 取该模型的参考解（p_ref / rwp_ref / cost_ref）；
  · 固定 L1 在一组网格值（含 L=0 与 L_ref），重新优化其余参数（多起点 +
    沿网格 warm-start 延续 + 邻点精修），目标函数与 fit_core 完全同源
    （wt=1/max(|Z|,floor)）；
  · 输出 profile 曲线 ΔRSS_w(L)、按残差方差归一化的 Δχ²(L)、参数轨迹、
    标称置信区间（Δχ²=2.706 等；**未做 bootstrap 校准**，仅作诊断）。

统计口径：加权残差 r=(Zm-Z)·wt，RSS_w=Σ|r|²=2·cost，dof=2N−nparam，
σ̂²=RSS_w(ref)/dof，Δχ²(L)=(RSS_w(L)−RSS_w(ref))/σ̂²（未知方差下与
F(1,dof) 等价；dof≈70–115 时 F 临界值与 χ²₁ 几乎相同）。

不修改生产代码、不改 D7 的 1.8 判据、不改 Stage C 快照。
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
OUT = BANK / 'staged_d7_v2_profile.json'

TARGETS = {
    'real45': ['MoO3-OER-0.8V', 'MoO3-OER-0.9V', 'MoO3-OER-1.0V',
               'MoO3-环氧化-1V', 'MoO3-环氧化-1.2V'],
    'gaps20': ['G09_p41', 'G10_p45a'],
    'synth140': ['S063_arcRL_v2', 'S069_arcRL_v8', 'S073_arc3RL_v2',
                 'S075_arc3RL_v4', 'S076_arc3RL_v5', 'S080_arc3RL_v9'],
}
THRESHOLDS = dict(one_sided_95=2.706, two_sided_95=3.841, one_sided_99=6.635)
N_GRID = 22
N_REFINE = 2
N_BISECT = 9


def _load_tasks():
    sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                    str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import staged_d7_v2_shadow as d7s
    tasks = []
    for corp in ('real45', 'gaps20', 'synth140'):
        want = set(TARGETS[corp])
        for t in d7s._load_tasks(corp):
            if t[1] in want:
                tasks.append(t)
    return tasks


def _make_solver(m, w, z, wt, p_ref, L_idx):
    """返回 solve(L_val, start_ps) → {rss_w, p, n_ok, n_starts} 或 None。"""
    import numpy as np
    from scipy.optimize import least_squares
    from fit_core import LOGSPACE_FIT, _param_transform

    b = m['bounds'](w, z) if callable(m['bounds']) else m['bounds']
    lo = np.array(b[0], float)
    hi = np.array(b[1], float)
    tf = _param_transform(m, lo, hi, enabled=LOGSPACE_FIT)
    lo_e, hi_e = tf['lo_e'], tf['hi_e']
    npar = len(p_ref)
    free = [i for i in range(npar) if i != L_idx]
    lo_f, hi_f = lo_e[free], hi_e[free]
    nfev_cap = int(min(3000, max(800, 160 * m['nparam'])))

    def solve(L_val, start_ps):
        if L_val < lo[L_idx] - 1e-15 or L_val > hi[L_idx] + 1e-15:
            return None
        yL = (float(np.log10(max(L_val, 1e-300)))
              if tf['mask'][L_idx] else float(L_val))

        def resid(yf):
            y = np.empty(npar, float)
            y[free] = yf
            y[L_idx] = yL
            p = tf['decode'](y)
            with np.errstate(all='ignore'):
                r = (m['z'](w, p) - z) * wt
            r = np.concatenate([r.real, r.imag])
            if not np.all(np.isfinite(r)):
                raise FloatingPointError('non-finite')
            return r

        best = None
        n_ok = 0
        for sp in start_ps:
            y = tf['encode'](np.asarray(sp, float)).copy()
            y[L_idx] = yL
            y0 = np.clip(y[free], lo_f, hi_f)
            if np.any(~np.isfinite(y0)) or np.any(hi_f <= lo_f):
                continue
            try:
                sol = least_squares(resid, y0, bounds=(lo_f, hi_f),
                                    max_nfev=nfev_cap, xtol=1e-9, ftol=1e-9,
                                    gtol=1e-9, x_scale='jac')
            except Exception:
                continue
            if not (bool(getattr(sol, 'success', True))
                    and int(getattr(sol, 'status', 1)) != 0):
                continue
            n_ok += 1
            if best is None or sol.cost < best[0]:
                yf = np.empty(npar, float)
                yf[free] = sol.x
                yf[L_idx] = yL
                best = (float(sol.cost), tf['decode'](yf))
        if best is None:
            return None
        return dict(rss_w=2.0 * best[0], p=np.asarray(best[1], float),
                    n_ok=n_ok, n_starts=len(start_ps))

    return solve


def _profile_one(solve, p_ref, L_idx, grid):
    """固定 L 扫描（双向 warm-start + 邻点精修）。"""
    import numpy as np

    rng = np.random.default_rng(20261224)

    def _perturb(p, sigma=0.25):
        q = np.asarray(p, float).copy()
        # 只扰动非零参数（正参数乘性扰动，n 加性小幅）
        scale = np.maximum(np.abs(q), 1e-12)
        q = q * np.exp(rng.normal(0, sigma, q.size))
        return np.where(np.abs(p) > 0, q, p)

    best = {}
    g = sorted(grid)
    p_ref_arr = np.asarray(p_ref, float)
    i0 = min(range(len(g)), key=lambda i: abs(g[i] - float(p_ref[L_idx])))
    r0 = solve(g[i0], [p_ref_arr])
    if r0 is not None:
        best[g[i0]] = r0
    warm = r0['p'] if r0 is not None else p_ref_arr
    for j in range(i0 + 1, len(g)):
        r = solve(g[j], [warm, p_ref_arr, _perturb(warm)])
        if r is not None:
            best[g[j]] = r
            warm = r['p']
    warm = r0['p'] if r0 is not None else p_ref_arr
    for j in range(i0 - 1, -1, -1):
        r = solve(g[j], [warm, p_ref_arr, _perturb(warm)])
        if r is not None:
            best[g[j]] = r
            warm = r['p']
    for _ in range(N_REFINE):
        changed = 0
        snap = {L: v['p'] for L, v in best.items()}
        for i, L in enumerate(g):
            starts = []
            if L in snap:
                starts.append(snap[L])
            if i > 0 and g[i - 1] in snap:
                starts.append(snap[g[i - 1]])
            if i + 1 < len(g) and g[i + 1] in snap:
                starts.append(snap[g[i + 1]])
            starts.append(p_ref_arr)
            if starts:
                starts.append(_perturb(starts[0], 0.35))
            r = solve(L, starts)
            if r is None:
                continue
            old = best.get(L)
            if old is None or r['rss_w'] < old['rss_w'] * (1 - 1e-6):
                best[L] = r
                changed += 1
        if changed == 0:
            break
    return best


def _bisect_edge(solve, L_in, p_in, L_out, thr, rss_ref, sigma2, side):
    """在 [L_in(Δ≤thr), L_out(Δ>thr)] 间二分求边界 L。side='right'/'left'。"""
    lo, hi = (L_in, L_out) if side == 'right' else (L_out, L_in)
    p_warm = p_in
    L_ok = L_in
    for _ in range(N_BISECT):
        mid = (lo + hi) / 2.0
        if mid <= 0:
            mid = hi / 2.0
        r = solve(mid, [p_warm, p_in])
        if r is None:
            break
        d = (r['rss_w'] - rss_ref) / sigma2
        if d <= thr:
            L_ok = mid
            p_warm = r['p']
            if side == 'right':
                lo = mid
            else:
                hi = mid
        else:
            if side == 'right':
                hi = mid
            else:
                lo = mid
    return L_ok


def _r(x, nd=4):
    try:
        v = float(x)
        return round(v, nd) if v == v and abs(v) != float('inf') else None
    except Exception:
        return None


def _worker(task):
    corpus, tag, sub, f, zre, zim = task
    try:
        os.environ['BMDRT_D7_V2'] = '1'
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
        import numpy as np
        import fit_engine as fe
        import fit_models as fm
        from fit_core import _weights_for_z, _rwp_of_cost

        f = np.asarray(f, float)
        zre = np.asarray(zre, float)
        zim = np.asarray(zim, float)
        z = zre + 1j * zim
        shadow = json.loads((BANK / f'staged_d7_v2_{corpus}.json').read_text(
            encoding='utf-8'))['results'].get(tag) or {}
        d7 = shadow.get('d7_v2') or {}
        la = d7.get('l_advantage') or {}
        target = la.get('best_L_model') or shadow.get('chosen')
        if not target:
            return tag, dict(corpus=corpus, tag=tag, error='no target model')

        t0 = time.time()
        res = fe.fit_spectrum(f, zre, zim, models=['AUTO_REAL'], auto=True)
        fits = res.get('fits') or {}
        ft = fits.get(target)
        if not ft or ft.get('p') is None:
            return tag, dict(corpus=corpus, tag=tag,
                             error=f'target {target} has no fit in AUTO_REAL')
        m = fm.MODELS[target]
        names = list(m.get('param_names') or [])
        idx = [i for i, nm in enumerate(names) if str(nm).startswith('L')
               and str(nm)[1:].isdigit()]
        if len(idx) != 1:
            return tag, dict(corpus=corpus, tag=tag,
                             error=f'L params not single: {idx}')
        L_idx = idx[0]
        p_ref = np.asarray(ft['p'], float)
        w = 2 * np.pi * f
        wt = _weights_for_z(z)
        wsum2 = float(np.sum(np.abs(z * wt) ** 2))
        cost_ref = 0.5 * float(np.sum(np.abs((ft['zmodel'] - z) * wt) ** 2))
        rss_ref = 2.0 * cost_ref
        rwp_ref = float(ft.get('rwp_w') or _rwp_of_cost(cost_ref, wsum2))
        npar = int(m['nparam'])
        dof = max(2 * len(z) - npar, 1)
        sigma2_hat = rss_ref / dof
        L_ref = float(p_ref[L_idx])
        b = m['bounds'](w, z) if callable(m['bounds']) else m['bounds']
        lo = np.array(b[0], float); hi = np.array(b[1], float)
        if L_ref > 0:
            g_lo = max(lo[L_idx], L_ref / 100.0, 1e-9)
            g_hi = min(hi[L_idx], max(L_ref * 30.0, g_lo * 10))
            grid = [0.0, L_ref] + list(np.logspace(
                np.log10(g_lo), np.log10(g_hi), N_GRID - 2))
        else:
            g_lo, g_hi = max(lo[L_idx], 1e-9), min(hi[L_idx], 1e2)
            grid = [0.0, 1e-6] + list(np.logspace(-5, 2, N_GRID - 2))
        grid = sorted(set(float(x) for x in grid))
        solve = _make_solver(m, w, z, wt, p_ref, L_idx)
        prof = _profile_one(solve, p_ref, L_idx, grid)
        # L=0 在并联支路模型里会触发 1/L → NaN（ls_topo 并行公式），
        # 用极小正数代理 L→0，并记录代理值（仅数值处理，不改变物理含义）
        zero_proxy = None
        if 0.0 in grid and 0.0 not in prof:
            for eps in (1e-12, 1e-10, 1e-8, 1e-6):
                if eps <= lo[L_idx] + 1e-15:
                    eps = max(lo[L_idx], 1e-15)
                r = solve(eps, [p_ref])
                if r is not None:
                    prof[0.0] = r
                    zero_proxy = eps
                    break

        def _chi(d):
            return d / sigma2_hat if (d is not None and sigma2_hat > 0) else None

        curve = []
        for L in grid:
            r = prof.get(L)
            if r is None:
                curve.append(dict(L=L, rss_w=None, delta_rss_w=None,
                                  delta_chi2=None, rwp_w=None, n_ok=0,
                                  failed=True))
                continue
            d = r['rss_w'] - rss_ref
            curve.append(dict(
                L=L,
                rss_w=round(r['rss_w'], 6),
                delta_rss_w=round(d, 6),
                delta_chi2=round(_chi(d), 3),
                rwp_w=round(100.0 * float(np.sqrt(max(r['rss_w'], 0.0) / wsum2)), 6),
                n_ok=r['n_ok'], n_starts=r['n_starts'], failed=False,
                zero_proxy_L=(zero_proxy if L == 0.0 else None),
                params={names[i]: round(float(r['p'][i]), 6)
                        for i in range(len(names))},
            ))
        ok = [c for c in curve if not c['failed']]
        d0 = next((c['delta_chi2'] for c in curve if c['L'] == 0.0), None)
        max_d = max((c['delta_chi2'] for c in ok), default=None)
        # 以 L_ref 为起点的置信区间（标称阈值，逐侧二分到边界）
        bounds = {}
        intervals = {}
        i_ref = min(range(len(curve)), key=lambda i: abs(curve[i]['L'] - L_ref))
        for k, thr in THRESHOLDS.items():
            inside = [i for i, c in enumerate(curve)
                      if not c['failed'] and c['delta_chi2'] <= thr]
            if not inside:
                bounds[k] = None
                intervals[k] = None
                continue
            # 含 L_ref 的连续区间
            l = i_ref
            while l - 1 >= 0 and (l - 1) in inside:
                l -= 1
            r = i_ref
            while r + 1 < len(curve) and (r + 1) in inside:
                r += 1
            # 左边界
            if l == 0:
                lo_b = curve[0]['L']
            else:
                lo_b = _bisect_edge(solve, curve[l]['L'],
                                    prof[curve[l]['L']]['p'],
                                    curve[l - 1]['L'], thr, rss_ref,
                                    sigma2_hat, 'left')
            # 右边界
            if r == len(curve) - 1:
                hi_b = None          # 扫描范围内未闭合
            else:
                hi_b = _bisect_edge(solve, curve[r]['L'],
                                    prof[curve[r]['L']]['p'],
                                    curve[r + 1]['L'], thr, rss_ref,
                                    sigma2_hat, 'right')
            bounds[k] = hi_b
            intervals[k] = dict(lo=(round(lo_b, 10) if lo_b is not None else None),
                                hi=(round(hi_b, 10) if hi_b is not None else None))
        b95 = bounds['one_sided_95']
        iv95 = intervals.get('one_sided_95') or {}
        lo95 = iv95.get('lo')
        zero_status = ('proxy' if (zero_proxy is not None)
                       else ('evaluated' if d0 is not None
                             else 'failed_degenerate'))
        if max_d is not None and max_d < 0.1:
            status = 'flat_profile'
        elif ((d0 is not None and d0 > THRESHOLDS['one_sided_95'])
              or (lo95 is not None and lo95 > 0 and iv95.get('hi') is not None)):
            status = 'supports_nonzero_L'
        elif b95 is None:
            status = 'unbounded_in_scan'
        else:
            status = 'finite_upper'
        return tag, dict(
            corpus=corpus, sub=sub, tag=tag, model=target,
            chosen=shadow.get('chosen'), v2_chosen=d7.get('v2_chosen'),
            reported_state=d7.get('reported_state'),
            ratio=la.get('best_L_vs_best_nonL_ratio'),
            l_advantage_valid=la.get('l_advantage_valid'),
            L_ref=round(L_ref, 8), rwp_ref=round(rwp_ref, 6),
            rss_ref=round(rss_ref, 6), dof=dof,
            sigma2_hat=float(f'{sigma2_hat:.6g}'),
            grid_lo=round(g_lo, 10), grid_hi=round(g_hi, 6),
            delta_chi2_at_zero=d0, max_delta_chi2=max_d,
            acf=_r(ft.get('acf'), 4),
            delta_chi2_at_zero_ar1=(round(d0 * max(1e-6, (1 - _r(ft.get('acf'), 4))
                                      / (1 + _r(ft.get('acf'), 4))), 3)
                                    if (d0 is not None
                                        and _r(ft.get('acf'), 4) is not None
                                        and _r(ft.get('acf'), 4) < 1) else None),
            upper_bounds_nominal=bounds,
            intervals_nominal=intervals,
            zero_point_status=zero_status,
            status=status,
            calibrated=False,
            threshold_note=('Δχ² 按 σ̂²=RSS_w(ref)/dof 归一化；标称 1-dof 阈值，'
                            '未做参数化 bootstrap 校准；L 位于非负边界，'
                            '最终 95% 上限需 bootstrap 校准'),
            curve=curve,
            ref_params={names[i]: round(float(p_ref[i]), 6)
                        for i in range(len(names))},
            auto_secs=round(time.time() - t0, 1),
            error=None,
        )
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
    print('profile tasks', len(tasks), flush=True)
    out = Path(a.out)
    results = {}
    t0 = time.time()
    if tasks:
        with ProcessPoolExecutor(max_workers=a.workers) as ex:
            futs = {ex.submit(_worker, t): t[1] for t in tasks}
            for i, fu in enumerate(as_completed(futs), 1):
                tag, r = fu.result()
                results[tag] = r
                print(f'  {i}/{len(tasks)} {tag} status={r.get("status")} '
                      f'err={r.get("error")} {time.time()-t0:.0f}s', flush=True)
    meta = dict(script='staged_d7_v2_profile.py',
                generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                n=len(results), wall_secs=round(time.time() - t0, 1),
                note='只读研究：不改生产、不改 D7 1.8 判据')
    out.write_text(json.dumps(dict(meta=meta, results=results),
                              ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', out, 'n', len(results), 'wall', meta['wall_secs'])


if __name__ == '__main__':
    main()

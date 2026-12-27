# -*- coding: utf-8 -*-
"""频窗截断扫描 + profile likelihood（只读研究，不改生产代码，2026-12-20）。

A. 频窗截断：合成谱保持真值与噪声不变，把低频端从 1e-2 Hz 逐步截到弧峰之上，
   看固定模型的 R 估计漂移、rel_se 与选用模型；给出「弧峰距 f_min 多远开始
   外推不可信」的本库经验边界（不设硬门，只作报告/实验依据）。

B. Profile likelihood：对两个典型场景（完整窗单弧、截断窗单弧、强压扁弧 n=0.42）
   固定 R1 扫描并优化其余参数，比较 profile 95% 区间与局部 Jacobian ±1.96·SE，
   验证「rel_se 只是局部近似」。

输出：research/reports/truncation_profile_2026-12-20.json
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]

import fit_engine as fe                    # noqa: E402
from fit_core import _weights_for_z, least_squares  # noqa: E402
from fit_models import MODELS              # noqa: E402
from circuit_builder import build_circuit  # noqa: E402

NOISE = 0.003
SEED = 20261212
OUT = ROOT / 'research' / 'reports' / 'truncation_profile_2026-12-20.json'


def q_of(R, fp, n):
    return 1.0 / (R * (2 * np.pi * fp) ** n)


def synth(spec, params, fmin, fmax, npts=61, seed=SEED):
    md = build_circuit(spec)
    p = np.array([float(params[n]) for n in md['param_names']], float)
    f = np.logspace(np.log10(fmin), np.log10(fmax), npts)
    z = md['z'](2 * np.pi * f, p)
    rng = np.random.default_rng(seed)
    z = z * (1 + NOISE * (rng.standard_normal(z.shape)
                          + 1j * rng.standard_normal(z.shape)))
    return f, z


# ---------------------------------------------------------------------------
# A. 频窗截断
# ---------------------------------------------------------------------------
TRUNC_CASES = [
    dict(name='single-arc R=300 fp=10 n=0.90', spec='R+(Q|R)',
         models=['V-K1-ZARC'], fmax=1e5, fpeak=10.0,
         params=dict(Rs=10.0, R1=300.0, Q1=q_of(300, 10, 0.90), n1=0.90),
         fmins=[1e-2, 3e-2, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0]),
    dict(name='double-arc R1=250@3Hz + R2=100@300Hz',
         spec='R+(Q|R)+(Q|R)', models=['V-K1-ZARC', 'V-K2-ZARC'],
         fmax=1e5, fpeak=3.0,
         params=dict(Rs=10.0, R1=250.0, Q1=q_of(250, 3, 0.90), n1=0.90,
                     R2=100.0, Q2=q_of(100, 300, 0.90), n2=0.90),
         fmins=[1e-2, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0]),
]


def _r_sum(params, md):
    tot = 0.0
    for nm in (md.get('param_names') or []):
        if nm.startswith('R') and nm[1:].isdigit():
            v = params.get(nm)
            if isinstance(v, (int, float)) and np.isfinite(v):
                tot += float(v)
    return tot


def run_truncation():
    out = []
    for c in TRUNC_CASES:
        rows = []
        for fmin in c['fmins']:
            f, z = synth(c['spec'], c['params'], fmin, c['fmax'])
            t0 = time.time()
            res = fe.fit_spectrum(f, z.real, z.imag, models=c['models'],
                                  auto=True)
            dec = res['dec']
            ch = res.get('chosen')
            fit = (res['fits'] or {}).get(ch) or {}
            md = MODELS.get(ch) or {}
            rp = _r_sum(fit.get('params') or {}, md)
            rel = fit.get('rel_se') or {}
            r_se = max([v for k, v in rel.items()
                        if k.startswith('R') and k[1:].isdigit()] or [None]) \
                if rel else None
            rows.append(dict(
                fmin=fmin, fpeak_over_fmin=round(c['fpeak'] / fmin, 4),
                chosen=ch, Rp=round(rp, 4),
                rel_se_R=(round(float(r_se), 4) if r_se is not None else None),
                rwp_w=(round(float(fit['rwp_w']), 4)
                       if fit.get('rwp_w') is not None else None),
                state=dec.get('state'),
                secs=round(time.time() - t0, 1)))
        # 相对最宽窗的漂移
        base_rp = next((r['Rp'] for r in rows if r['fmin'] == c['fmins'][0]),
                       None)
        for r in rows:
            r['Rp_drift_pct'] = (round(100 * (r['Rp'] - base_rp) / base_rp, 2)
                                 if base_rp and r['Rp'] else None)
        out.append(dict(name=c['name'], spec=c['spec'], rows=rows))
        print(f'== {c["name"]}')
        for r in rows:
            print(f"  fmin={r['fmin']:<7g} fpeak/fmin={r['fpeak_over_fmin']:<7g} "
                  f"chosen={r['chosen']:<14s} Rp={r['Rp']:<9.3f} "
                  f"drift={r['Rp_drift_pct']}% rel_se_R={r['rel_se_R']} "
                  f"rwp_w={r['rwp_w']} state={r['state']}", flush=True)
    return out


# ---------------------------------------------------------------------------
# B. Profile likelihood
# ---------------------------------------------------------------------------
def _resid(md, w, z, wt, vec):
    try:
        with np.errstate(all='ignore'):
            r = (md['z'](w, vec) - z) * wt
        if not np.all(np.isfinite(r)):
            return None
        return np.concatenate([r.real, r.imag])
    except Exception:
        return None


def _profile(md, w, z, wt, p_best, idx, grid, seed=0):
    """固定 p[idx]=v 的 profile RSS（自由参数多起点最小二乘）。"""
    pn = list(md.get('param_names') or [])
    _b = md.get('bounds')
    # V-K* 的 bounds 是 callable(w, z)（按频窗收窄 Q/R 范围）；其他模型是静态元组
    lo, hi = _b(w, z) if callable(_b) else _b
    lo = np.asarray(lo, float)
    hi = np.asarray(hi, float)
    # 下界为 0 的参数给极小正数，避免数值函数在 0 处不可导
    span = np.maximum(hi - lo, 1.0)
    lo_fit = np.where(lo <= 0, 1e-12 * span, lo)
    free = [j for j in range(len(pn)) if j != idx]
    rng = np.random.default_rng(seed)
    rows = []
    for v in grid:
        p0 = p_best.copy()
        p0[idx] = v
        best = None
        for s in range(3):
            x0 = p0[free].copy()
            if s:
                x0 = x0 * (1 + 0.04 * rng.standard_normal(len(free)))
            x0 = np.clip(x0, lo_fit[free], hi[free])
            full = p0.copy()

            def fun(x, full=full):
                full[free] = x
                r = _resid(md, w, z, wt, full)
                return r if r is not None else np.full(2 * len(z), 1e6)

            try:
                r = least_squares(fun, x0, bounds=(lo_fit[free], hi[free]),
                                  method='trf', x_scale='jac',
                                  max_nfev=600)
                val = 2.0 * float(r.cost)
                if np.isfinite(val) and (best is None or val < best):
                    best = val
            except Exception:
                continue
        rows.append(dict(v=float(v), rss=(best if best is not None else None)))
    return rows


def _profile_case(name, spec, params, fmin, fmax, target='R1',
                  models=('V-K1-ZARC',)):
    f, z = synth(spec, params, fmin, fmax)
    w = 2 * np.pi * f
    res = fe.fit_spectrum(f, z.real, z.imag, models=list(models), auto=True)
    ch = res.get('chosen') or 'V-K1-ZARC'
    md = MODELS[ch]
    pn = list(md['param_names'])
    if target not in pn:
        return dict(name=name, error=f'{target} not in {pn}')
    fit = res['fits'][ch]
    p_best = np.array([float(fit['params'][k]) for k in pn], float)
    wt = _weights_for_z(z)
    r0 = _resid(md, w, z, wt, p_best)
    rss_min = float(np.dot(r0, r0))
    idx = pn.index(target)
    rel = (fit.get('rel_se') or {}).get(target)
    se_loc = (float(rel) * float(p_best[idx])) if rel is not None else None
    # 网格：±4 个局部 SE（没有 SE 就按 ±40%）
    if se_loc and se_loc > 0:
        grid = np.linspace(max(1e-9, p_best[idx] - 4 * se_loc),
                           p_best[idx] + 4 * se_loc, 17)
    else:
        grid = np.linspace(p_best[idx] * 0.6, p_best[idx] * 1.4, 15)
    rows = _profile(md, w, z, wt, p_best, idx, grid)
    # 95% profile 区间：RSS/RSS_min <= 1 + F(1, N-p, 0.95)/(N-p)（未知方差 F 检验）
    N = 2 * len(z)
    pcount = len(pn)
    dof = max(N - pcount, 1)
    try:
        from scipy.stats import f as _fdist
        fcrit = float(_fdist.ppf(0.95, 1, dof))
    except Exception:
        fcrit = 3.84
    thr = rss_min * (1.0 + fcrit / dof)
    pts = [(r['v'], r['rss']) for r in rows if r['rss'] is not None]
    inside = [v for v, rss in pts if rss <= thr]
    lo_b = hi_b = None
    if inside:
        i0 = next(i for i, (v, rss) in enumerate(pts) if rss <= thr)
        i1 = max(i for i, (v, rss) in enumerate(pts) if rss <= thr)
        # 线性插值找 ΔRSS 穿过阈值的点（避免网格步长把区间量化收窄）
        if i0 > 0:
            v0, r0 = pts[i0 - 1]
            v1, r1 = pts[i0]
            lo_b = (v1 if r0 == r1
                    else v0 + (thr - r0) * (v1 - v0) / (r1 - r0))
        else:
            lo_b = pts[0][0]
        if i1 < len(pts) - 1:
            v0, r0 = pts[i1]
            v1, r1 = pts[i1 + 1]
            hi_b = (v0 if r0 == r1
                    else v0 + (thr - r0) * (v1 - v0) / (r1 - r0))
        else:
            hi_b = pts[-1][0]
    v_hat = float(p_best[idx])
    local_lo = (v_hat - 1.96 * se_loc) if se_loc else None
    local_hi = (v_hat + 1.96 * se_loc) if se_loc else None
    out = dict(
        name=name, target=target, fmin=fmin, fmax=fmax,
        model=ch, chosen=ch, state=res['dec'].get('state'),
        rwp_w=round(float(fit.get('rwp_w')), 4),
        target_hat=round(v_hat, 6),
        rel_se=(round(float(rel), 4) if rel is not None else None),
        se_local=round(se_loc, 6) if se_loc else None,
        local_ci95=([round(local_lo, 6), round(local_hi, 6)]
                    if se_loc else None),
        profile_ci95=([round(lo_b, 6), round(hi_b, 6)]
                      if inside else None),
        profile_points=len(rows),
        profile_width_vs_local=(
            round((hi_b - lo_b) / (2 * 1.96 * se_loc), 3)
            if (inside and se_loc) else None),
        rss_min=round(rss_min, 8), threshold=round(thr, 8),
        grid=[dict(v=round(r['v'], 6),
                   drss=(round((r['rss'] / rss_min - 1.0), 5)
                         if r['rss'] is not None else None)) for r in rows],
    )
    print(f'== profile {name}: target={target} hat={v_hat:.4g} '
          f'rel_se={rel} local95={out["local_ci95"]} '
          f'profile95={out["profile_ci95"]} width_ratio='
          f'{out["profile_width_vs_local"]}', flush=True)
    return out


def run_profiles():
    out = []
    # 1) 完整窗单弧（n=0.90）：profile 应接近局部 SE
    out.append(_profile_case(
        '单弧 完整窗 1e-2–1e5', 'R+(Q|R)',
        dict(Rs=10.0, R1=300.0, Q1=q_of(300, 10, 0.90), n1=0.90),
        fmin=1e-2, fmax=1e5))
    # 2) 截断窗单弧（fmin=3 Hz ≈ 0.3 f_peak）：弧未闭合 → 外推
    out.append(_profile_case(
        '单弧 截断窗 3–1e5', 'R+(Q|R)',
        dict(Rs=10.0, R1=300.0, Q1=q_of(300, 10, 0.90), n1=0.90),
        fmin=3.0, fmax=1e5))
    # 3) 强压扁弧 n=0.42（R–Q 强补偿）：profile 可能明显不对称/变宽
    out.append(_profile_case(
        '压扁弧 n=0.42 完整窗', 'R+(Q|R)',
        dict(Rs=10.0, R1=250.0, Q1=q_of(250, 30, 0.42), n1=0.42),
        fmin=1e-2, fmax=1e5))
    # 4) 单弧 峰在窗外（fmin=30 Hz > f_peak=10 Hz）：真实外推区，看 profile 是否更宽
    out.append(_profile_case(
        '单弧 峰在窗外 30–1e5', 'R+(Q|R)',
        dict(Rs=10.0, R1=300.0, Q1=q_of(300, 10, 0.90), n1=0.90),
        fmin=30.0, fmax=1e5))
    # 5) 两弧 慢弧峰在窗外（fmin=10 Hz > 3 Hz）：profile 慢弧 R1
    out.append(_profile_case(
        '两弧 慢弧峰在窗外 10–1e5', 'R+(Q|R)+(Q|R)',
        dict(Rs=10.0, R1=250.0, Q1=q_of(250, 3, 0.90), n1=0.90,
             R2=100.0, Q2=q_of(100, 300, 0.90), n2=0.90),
        fmin=10.0, fmax=1e5, models=('V-K1-ZARC', 'V-K2-ZARC')))
    return out


def main():
    t0 = time.time()
    trunc = run_truncation()
    prof = run_profiles()
    payload = dict(generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                   noise=NOISE, seed=SEED, secs=round(time.time() - t0, 1),
                   truncation=trunc, profiles=prof)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    print('wrote', OUT, f'({payload["secs"]}s)')


if __name__ == '__main__':
    main()

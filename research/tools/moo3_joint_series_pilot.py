#!/usr/bin/env python
"""MoO3 电位序列多谱联合拟合试点（2026-12-24）。

问题：单谱 P-3arcRL 拟合存在 Rs→0 的退化解（Rs 贴下界 / rel_se 爆表）与
参数贴界，导致大量 C 态。本试点把同一电极/同电解液的电位序列当作一个整体，
联合拟合“物理上应当跨电位共享”的参数，看能否从数据本身提升可辨识度。

模型：P-3arcRL = R + (Q1|R1) + (Q2|R2) + (Q3|(R3+L1))，11 参数。
变体（共享参数）：
  V0_indep         独立单谱（每谱 11 参，基线）
  V1_shareRs       仅共享 Rs
  V2_shareRs_n     共享 Rs + n1,n2,n3（CPE 指数）
  V3_shareRs_nL    共享 Rs + n1,n2,n3 + L1
（L1 在 V3 中一并共享，用于检查“L1 是夹具电感还是低频感抗环”的可检验性。）

口径：与生产一致 —— 权重 _weights_for_z(z)、参数变换 _param_transform、
残差 [Re, Im] 拼接、s²=2cost/(N_obs−k_joint)、硬门阈值同 fit_decide
（CPE n≤0.32 或 >1.0；Q 贴界；Rs 贴下界 / Rs 偏差>25%；弧 R 贴下界；
R/Rs 相对标准误>50%；多起点不稳）。注意 rs_hf=median(Re Z 最高 3 频点)
只作 Rs 的参考（含未衰减弧尾，偏大），仅用于“Rs 偏差”门。

产物：research/synth_bank/moo3_joint_series_pilot.json
"""
import json
import re
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'research' / 'tools'), str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]

BANK = ROOT / 'research' / 'synth_bank'
OUT = BANK / 'moo3_joint_series_pilot.json'
SINGLE_CACHE = BANK / '_joint_single_cache.json'
MODEL = 'P-3arcRL'

SERIES = {
    'OER': ['MoO3-OER-0.7V', 'MoO3-OER-0.8V', 'MoO3-OER-0.9V', 'MoO3-OER-1.0V',
            'MoO3-OER-1.1V', 'MoO3-OER-1.2V', 'MoO3-OER-1.3V'],
    'EPO': ['MoO3-环氧化-0.7V', 'MoO3-环氧化-0.8V', 'MoO3-环氧化-0.9V',
            'MoO3-环氧化-1V', 'MoO3-环氧化-1.1V', 'MoO3-环氧化-1.2V',
            'MoO3-环氧化-1.3V'],
}
VARIANTS = {
    'V1_shareRs': ['Rs'],
    'V2_shareRs_n': ['Rs', 'n1', 'n2', 'n3'],
    'V3_shareRs_nL': ['Rs', 'n1', 'n2', 'n3', 'L1'],
}


# ---------------------------------------------------------------------------
# 通用：加载数据 / 单谱基线
# ---------------------------------------------------------------------------
def _load(tag):
    # 合成验证用：'SYN*' 标签从 _joint_synth_data.json 读（见 moo3_joint_synth_validation.py）
    if str(tag).startswith('SYN'):
        d = json.loads((BANK / '_joint_synth_data.json').read_text(encoding='utf-8'))[tag]
        return np.asarray(d['f'], float), np.asarray(d['zre'], float) - 1j * np.asarray(d['nzim'], float)
    import moo3_d4_boundary as mb
    s = mb.load_spectra()[tag]
    f = np.asarray(s['f'], float)
    z = np.asarray(s['zre'], float) - 1j * np.asarray(s['nzim'], float)
    return f, z


def _model():
    import fit_models as fm
    return fm.MODELS[MODEL]


def _single_worker(tag):
    """单谱 P-3arcRL 基线（生产 fit_one，40 起点 × 3 种子取最优）。"""
    import fit_core as fc
    t0 = time.time()
    try:
        f, z = _load(tag)
        w = 2 * np.pi * f
        best = None
        for seed in (0, 1, 2):
            out = fc.fit_one(w, z, MODEL, n_starts=40, seed=seed, diag=True)
            if best is None or out['rss_w'] < best['rss_w']:
                best = out
        m = _model()
        pn = list(m['param_names'])
        wt = fc._weights_for_z(z)
        wsum2 = float(np.sum(np.abs(z * wt) ** 2))
        rwp = float(np.sqrt(best['rss_w'] / wsum2) * 100)
        p = [float(x) for x in best['p']]
        lo, hi = _bounds(m, w, z)
        rs_hf = float(np.median(z.real[-3:]))
        rel = {k_: float(v_) for k_, v_ in (best.get('rel_se') or {}).items()}
        hard, warn = _gates(np.asarray(p), pn, lo, hi, rel, rs_hf)
        # 多起点不稳（仅非 custom 族；P 族是 custom → 降级告警，保持与生产一致）
        if float(best.get('frac_best', 1.0)) < 0.5:
            warn.append(f"多起点不一致（最优解占 {best.get('frac_best', 0):.0%}）")
        return dict(tag=tag, p=p, rwp=round(rwp, 4), bic=float(best['bic']),
                    rel_se={k_: round(v_, 4) for k_, v_ in rel.items()},
                    q_bound=bool(best.get('q_bound', False)),
                    rs_at_lo=bool(best.get('rs_at_lo', False)),
                    arc_at_lo=list(best.get('arc_at_lo') or []),
                    frac_best=best.get('frac_best'),
                    max_corr=None if best.get('max_corr') is None else float(best['max_corr']),
                    cond_number=None if best.get('cond_number') is None else float(best['cond_number']),
                    rs_hf=rs_hf, hard=hard, warn=warn, wsum2=wsum2,
                    secs=round(time.time() - t0, 1))
    except Exception:
        return dict(tag=tag, error=traceback.format_exc()[-600:])


def _bounds(m, w, z):
    b = m['bounds'](w, z) if callable(m['bounds']) else m['bounds']
    return np.array(b[0], float), np.array(b[1], float)


def _gates(p, pn, lo, hi, rel, rs_hf):
    """复刻 fit_decide 的硬门/告警（与本试点相关的那部分）。"""
    hard, warn = [], []
    import fit_core as fc
    ns = [float(p[i]) for i, nm in enumerate(pn) if fc._cpe_index_name(nm)]
    if any(v <= 0.32 or v > 1.0 for v in ns):
        hard.append('CPE 指数贴界')
    elif any(v >= 0.98 for v in ns):
        warn.append(f'CPE 指数接近理想电容（n={max(ns):.4f}≥0.98）')
    for i, nm in enumerate(pn):
        if (nm.startswith('Q') or nm.startswith('Qw')) and lo[i] > 0 and hi[i] > lo[i]:
            lq, hq = np.log10(lo[i]), np.log10(hi[i])
            lv = np.log10(max(float(p[i]), 1e-300))
            if (lv - lq) / (hq - lq) < 0.02 or (hq - lv) / (hq - lq) < 0.02:
                hard.append('Q 贴界（对数空间）')
                break
    if pn and pn[0] in ('R1', 'Rs') and float(p[0]) <= lo[0] * 1.02:
        hard.append('Rs 贴下界（某弧退化成纯电阻抢走 Rs）')
    for i, nm in enumerate(pn):
        if re.fullmatch(r'R[0-9]+', str(nm)) and lo[i] > 0 and hi[i] > lo[i] \
                and float(p[i]) <= lo[i] * 1.02:
            hard.append(f'{nm} 贴下界（该弧退化成短路）')
    for nm_, v_ in rel.items():
        if not str(nm_).startswith('R') or not np.isfinite(v_):
            continue
        if v_ > 0.5:
            hard.append(f'{nm_} 标准误 ±{100 * v_:.0f}%（该电阻不可辨识）')
        elif v_ > 0.2:
            warn.append(f'{nm_} 标准误 ±{100 * v_:.0f}%')
    if pn and pn[0] in ('R1', 'Rs') and rs_hf:
        rs_dev = 100 * (float(p[0]) - rs_hf) / rs_hf
        if abs(rs_dev) > 25.0:
            hard.append(f'Rs 偏差 {rs_dev:+.1f}% >25%')
        elif abs(rs_dev) > 10.0:
            warn.append(f'Rs 偏差 {rs_dev:+.1f}%')
    return hard, warn


# ---------------------------------------------------------------------------
# 联合拟合
# ---------------------------------------------------------------------------
def _prep_series(tags):
    import fit_core as fc
    m = _model()
    pn = list(m['param_names'])
    D = []
    for tag in tags:
        f, z = _load(tag)
        w = 2 * np.pi * f
        lo, hi = _bounds(m, w, z)
        tf = fc._param_transform(m, lo, hi, enabled=fc.LOGSPACE_FIT)
        wt = fc._weights_for_z(z)
        D.append(dict(tag=tag, f=f, z=z, w=w, lo=lo, hi=hi, tf=tf, wt=wt,
                      wsum2=float(np.sum(np.abs(z * wt) ** 2))))
    return D, m, pn


def _layout(D, tfs_mask):
    pass


def _encode(v, mask):
    v = np.asarray(v, float).copy()
    if mask.any():
        v = v.astype(float)
        v[mask] = np.log10(np.maximum(v[mask], 1e-300))
    return v


def _decode(v, mask):
    v = np.asarray(v, float).copy()
    if mask.any():
        v = v.astype(float)
        v[mask] = 10.0 ** v[mask]
    return v


def _run_joint(args):
    """对一个 (series, variant) 做联合拟合。args=(series, variant, single_p[, extra_starts])"""
    series, variant, single_p = args[:3]
    extra_starts = int(args[3]) if len(args) > 3 else 0
    tags = list(args[4]) if len(args) > 4 and args[4] else SERIES[series]
    shared_names = VARIANTS[variant]
    t0 = time.time()
    try:
        D, m, pn = _prep_series(tags)
        nparam = len(pn)
        nsp = len(D)
        sh_idx = [i for i, nm in enumerate(pn) if nm in shared_names]
        free_idx = [i for i in range(nparam) if i not in sh_idx]
        nsh, nfr = len(sh_idx), len(free_idx)

        # shared bounds = 交集；mask 各谱应一致（静态 bounds）
        lo_sh = np.max([d['lo'][sh_idx] for d in D], axis=0) if nsh else np.zeros(0)
        hi_sh = np.min([d['hi'][sh_idx] for d in D], axis=0) if nsh else np.zeros(0)
        mask_sh = D[0]['tf']['mask'][sh_idx].copy() if nsh else np.zeros(0, bool)
        for d in D[1:]:
            assert np.array_equal(d['tf']['mask'][sh_idx], mask_sh) or nsh == 0
        sh_lo_e = _encode(lo_sh, mask_sh) if nsh else np.zeros(0)
        sh_hi_e = _encode(hi_sh, mask_sh) if nsh else np.zeros(0)

        fr_lo_e = np.concatenate([d['tf']['lo_e'][free_idx] for d in D]) if nfr else np.zeros(0)
        fr_hi_e = np.concatenate([d['tf']['hi_e'][free_idx] for d in D]) if nfr else np.zeros(0)
        fr_mask = np.concatenate([d['tf']['mask'][free_idx] for d in D]) if nfr else np.zeros(0, bool)
        fr_lo_p = np.concatenate([d['lo'][free_idx] for d in D]) if nfr else np.zeros(0)
        fr_hi_p = np.concatenate([d['hi'][free_idx] for d in D]) if nfr else np.zeros(0)

        lb = np.concatenate([sh_lo_e, fr_lo_e])
        ub = np.concatenate([sh_hi_e, fr_hi_e])
        lb_phys = np.concatenate([lo_sh, fr_lo_p])
        ub_phys = np.concatenate([hi_sh, fr_hi_p])

        N_pre = 2 * sum(len(d['z']) for d in D)

        def decode_x(x):
            sh_p = _decode(x[:nsh], mask_sh) if nsh else np.zeros(0)
            ps = []
            for si, d in enumerate(D):
                yf = x[nsh + si * nfr: nsh + (si + 1) * nfr]
                pf = _decode(yf, d['tf']['mask'][free_idx]) if nfr else np.zeros(0)
                p = np.zeros(nparam)
                if nsh:
                    p[sh_idx] = sh_p
                if nfr:
                    p[free_idx] = pf
                ps.append(p)
            return sh_p, ps

        def resid_parts(p):
            out = []
            for d, pp in zip(D, p):
                with np.errstate(all='ignore'):
                    r = (m['z'](d['w'], pp) - d['z']) * d['wt']
                out.append(np.concatenate([r.real, r.imag]))
            return out

        def resid(x):
            _, ps = decode_x(x)
            return np.concatenate(resid_parts(ps))

        # ---- 起点池：由单谱最优参数拼装 ----
        sh_candidates = []
        if nsh:
            vals = np.array([[single_p[t][i] for i in sh_idx] for t in tags], float)  # (7, nsh)
            # (a) 各谱中位数
            med = np.median(vals, axis=0)
            sh_candidates.append(med)
            # (b) 非退化 Rs 的中位数（Rs 值 > 1Ω 的谱）
            if 'Rs' in shared_names:
                ri = shared_names.index('Rs')
                ok = vals[:, ri] > 1.0
                if ok.any():
                    v2 = med.copy()
                    v2[ri] = float(np.median(vals[ok, ri]))
                    sh_candidates.append(v2)
            # (c) 每个谱自己的共享参数（轮流当起点，捕捉不同盆地）
            for si in range(nsp):
                sh_candidates.append(vals[si].copy())
            # (d) 随机抽样
            rng = np.random.default_rng(20261224)
            for _ in range(3):
                sel = rng.integers(0, nsp, size=nsh)
                sh_candidates.append(vals[sel, np.arange(nsh)])
            # 去重（数值接近的）
            uniq = []
            for c in sh_candidates:
                if not any(np.allclose(c, u, rtol=1e-3, atol=1e-9) for u in uniq):
                    uniq.append(c)
            sh_candidates = uniq[:6]

        starts = []
        if nsh == 0:
            x0 = np.concatenate([d['tf']['encode'](np.asarray(single_p[d['tag']], float))[free_idx] for d in D])
            starts.append(x0)
        else:
            for c in sh_candidates:
                x = [np.clip(_encode(c, mask_sh), sh_lo_e, sh_hi_e)]
                for si, d in enumerate(D):
                    ps = np.asarray(single_p[d['tag']], float)
                    x.append(np.clip(d['tf']['encode'](ps)[free_idx],
                                     d['tf']['lo_e'][free_idx], d['tf']['hi_e'][free_idx]))
                starts.append(np.concatenate(x))
        # 对每个起点再做 2 次共享参数的 log-扰动（只扰动共享参数，自由参数保持单谱解）
        if nsh:
            rng = np.random.default_rng(7)
            base_starts = list(starts)
            for x0 in base_starts[:1]:
                for scale in (0.2, 0.5):
                    x = x0.copy()
                    sh_e = x[:nsh]
                    x[:nsh] = np.clip(sh_e + rng.normal(0, scale, size=nsh), sh_lo_e, sh_hi_e)
                    starts.append(x)

        # 解析（物理空间中心差分）Jacobian：每谱只对它自己的 11 个参数求差分，
        # 共享列按链式法则从各谱对应列拼起来 → 每步 ~154 次模型评估而不是 497。
        sh_pos = {i: j for j, i in enumerate(sh_idx)}
        free_pos = {i: j for j, i in enumerate(free_idx)}
        scale_cache = None
        def jac_x(x):
            nonlocal scale_cache
            _, ps = decode_x(x)
            J = np.zeros((N_pre, len(x)), float)
            off = 0
            st = []
            for si, (d, pp) in enumerate(zip(D, ps)):
                r0_len = 2 * len(d['z'])
                jac_p = np.empty((r0_len, nparam), float)
                for j in range(nparam):
                    h = 1e-6 * abs(pp[j]) if abs(pp[j]) > 0 else 1e-6
                    p1 = pp.copy(); p2 = pp.copy()
                    p1[j] = min(max(pp[j] + h, d['lo'][j]), d['hi'][j])
                    p2[j] = min(max(pp[j] - h, d['lo'][j]), d['hi'][j])
                    den = float(p1[j] - p2[j])
                    if den == 0.0:
                        jac_p[:, j] = 0.0
                        continue
                    with np.errstate(all='ignore'):
                        r1 = (m['z'](d['w'], p1) - d['z']) * d['wt']
                        r2 = (m['z'](d['w'], p2) - d['z']) * d['wt']
                    jac_p[:, j] = (np.concatenate([r1.real, r1.imag])
                                   - np.concatenate([r2.real, r2.imag])) / den
                # 链式因子 dy/dx
                fac = np.where(d['tf']['mask'], np.log(10.0) * np.maximum(pp, 1e-300), 1.0)
                jac_xp = jac_p * fac[None, :]
                if nsh:
                    for i, j in sh_pos.items():
                        J[off:off + r0_len, j] = jac_xp[:, i]
                for i, j in free_pos.items():
                    J[off:off + r0_len, nsh + si * nfr + j] = jac_xp[:, i]
                off += r0_len
            return J

        if nsh and extra_starts > 0:
            rng = np.random.default_rng(99)
            mid = np.median(np.array([[single_p[t][i] for i in sh_idx] for t in tags], float), axis=0)
            mid_e = _encode(mid, mask_sh)
            for _ in range(extra_starts):
                x = np.zeros(len(lb))
                x[:nsh] = np.clip(mid_e + rng.normal(0, 0.35, size=nsh), sh_lo_e, sh_hi_e)
                for si, d in enumerate(D):
                    ps = np.asarray(single_p[d['tag']], float)
                    x[nsh + si * nfr: nsh + (si + 1) * nfr] = np.clip(
                        d['tf']['encode'](ps)[free_idx],
                        d['tf']['lo_e'][free_idx], d['tf']['hi_e'][free_idx])
                starts.append(x)

        nfev_cap = 800
        best = None
        all_costs = []
        for si, x0 in enumerate(starts):
            try:
                sol = least_squares(resid, np.clip(x0, lb, ub),
                                    jac=jac_x,
                                    bounds=(lb, ub), max_nfev=nfev_cap,
                                    xtol=1e-9, ftol=1e-9, gtol=1e-9,
                                    x_scale='jac')
                c = float(sol.cost)
                all_costs.append(c)
                if best is None or c < best[0]:
                    best = (c, sol.x.copy(), sol)
            except Exception:
                all_costs.append(float('inf'))
        if best is None:
            return dict(series=series, variant=variant, error='all starts failed')
        cost, xb, sol = best
        nconv = sum(1 for c in all_costs if np.isfinite(c))
        frac_best = float(np.mean([c <= cost * 1.01 for c in all_costs if np.isfinite(c)])) if nconv else 0.0

        sh_p, ps = decode_x(xb)
        rparts = resid_parts(ps)
        rss_s = [float(np.sum(r ** 2)) for r in rparts]
        rwp_s = [float(np.sqrt(rss / d['wsum2']) * 100) for rss, d in zip(rss_s, D)]
        N = sum(len(r) for r in rparts)
        k_joint = nsh + nsp * nfr

        # ---- 联合诊断：物理空间中心差分 Jacobian → 协方差 → rel_se ----
        def phys_resid(phi):
            pv_sh = phi[:nsh] if nsh else np.zeros(0)
            out = []
            for si, d in enumerate(D):
                pfr = phi[nsh + si * nfr: nsh + (si + 1) * nfr]
                p = np.zeros(nparam)
                if nsh:
                    p[sh_idx] = pv_sh
                if nfr:
                    p[free_idx] = pfr
                with np.errstate(all='ignore'):
                    r = (m['z'](d['w'], p) - d['z']) * d['wt']
                out.append(np.concatenate([r.real, r.imag]))
            return np.concatenate(out)

        phi = np.concatenate([sh_p if nsh else np.zeros(0)] +
                             [ps[si][free_idx] for si in range(nsp)])
        J = np.empty((N, len(phi)), float)
        for j in range(len(phi)):
            h = 1e-6 * abs(phi[j]) if abs(phi[j]) > 0 else 1e-6
            pp = phi.copy(); pm = phi.copy()
            pp[j] = min(max(phi[j] + h, lb_phys[j]), ub_phys[j])
            pm[j] = min(max(phi[j] - h, lb_phys[j]), ub_phys[j])
            den = float(pp[j] - pm[j])
            if den == 0.0:
                J[:, j] = 0.0
                continue
            J[:, j] = (phys_resid(pp) - phys_resid(pm)) / den
        pscale = np.maximum(np.abs(phi), 1e-30)
        Js = J * pscale[None, :]
        sv = np.linalg.svd(Js, compute_uv=False)
        cond = float(sv[0] / max(sv[-1], 1e-300)) if len(sv) and sv[0] > 0 else float('inf')
        C_s = np.linalg.pinv(Js.T @ Js, rcond=1e-12)
        C = C_s * np.outer(pscale, pscale)
        sd = np.sqrt(np.maximum(np.diag(C), 0.0))
        R = np.nan_to_num(C / np.maximum(np.outer(sd, sd), 1e-300), nan=0.0)
        max_corr = float(np.max(np.abs(R - np.eye(len(R))))) if len(R) > 1 else 0.0
        s2 = 2.0 * cost / max(N - k_joint, 1)

        rel_sh = {}
        for j, i in enumerate(sh_idx):
            rel_sh[pn[i]] = float(np.sqrt(max(C[j, j], 0.0) * s2) / max(abs(phi[j]), 1e-30))
        rel_per = []
        for si, d in enumerate(D):
            base = nsh + si * nfr
            rel = {}
            for k, i in enumerate(free_idx):
                sdv = float(np.sqrt(max(C[base + k, base + k], 0.0) * s2))
                rel[pn[i]] = sdv / max(abs(phi[base + k]), 1e-30)
            rel.update(rel_sh)           # 共享参数的标准误对每谱都适用
            rel_per.append(rel)

        rows = []
        for si, d in enumerate(D):
            p = ps[si]
            rs_hf = float(np.median(d['z'].real[-3:]))
            hard, warn = _gates(p, pn, d['lo'], d['hi'], rel_per[si], rs_hf)
            # 每谱自身噪声尺度（同单谱生产口径：s_s² = rss_s/(122-11)）缩放后的
            # rel_se 与门控：用于和单谱 fit_one 的标准误做同噪声口径对比
            ss2 = rss_s[si] / max(len(rparts[si]) - len(pn), 1)
            fac = float(np.sqrt(max(ss2, 0.0) / max(s2, 1e-300)))
            rel_own = {k_: float(v_) * fac for k_, v_ in rel_per[si].items()}
            hard_own, warn_own = _gates(p, pn, d['lo'], d['hi'], rel_own, rs_hf)
            rows.append(dict(
                tag=d['tag'], rwp_w=round(rwp_s[si], 4),
                params={nm: float(p[i]) for i, nm in enumerate(pn)},
                rel_se={k_: round(float(v_), 4) for k_, v_ in rel_per[si].items()},
                rel_se_own={k_: round(float(v_), 4) for k_, v_ in rel_own.items()},
                hard=hard, warn=warn, hard_own=hard_own, warn_own=warn_own,
                rwp_wsum2=d['wsum2']))

        return dict(series=series, variant=variant, shared=list(shared_names),
                    k_joint=k_joint, n_obs=N, cost=float(cost),
                    rss_total=float(sum(rss_s)),
                    rwp_total=round(float(np.sqrt(sum(rss_s) /
                                               sum(d['wsum2'] for d in D)) * 100), 4),
                    delta_bic_joint_vs_indep=None,   # 由外部填
                    n_starts=len(starts), n_conv=nconv, frac_best=round(frac_best, 3),
                    max_corr=max_corr, cond_number=cond, s2=float(s2),
                    shared_params={nm: float(sh_p[j]) for j, nm in enumerate(shared_names)},
                    shared_rel_se={k_: round(float(v_), 4) for k_, v_ in rel_sh.items()},
                    rows=rows, secs=round(time.time() - t0, 1))
    except Exception:
        return dict(series=series, variant=variant, error=traceback.format_exc()[-800:])


def main():
    t_all = time.time()
    # 1) 单谱基线（14 条，生产 fit_one 40×3 起点）
    if SINGLE_CACHE.exists():
        single = json.loads(SINGLE_CACHE.read_text(encoding='utf-8'))
    else:
        tags = SERIES['OER'] + SERIES['EPO']
        with ProcessPoolExecutor(max_workers=7) as ex:
            single = list(ex.map(_single_worker, tags))
        SINGLE_CACHE.write_text(json.dumps(single, ensure_ascii=False, indent=1), encoding='utf-8')
    sdict = {r['tag']: r for r in single if 'error' not in r}
    single_p = {t: np.asarray(r['p'], float) for t, r in sdict.items()}

    # 2) 联合拟合：2 序列 × 4 变体
    jobs = [(se, va, single_p, 14) for se in SERIES for va in VARIANTS]
    with ProcessPoolExecutor(max_workers=8) as ex:
        jres = list(ex.map(_run_joint, jobs))
    out = {}
    for r in jres:
        out.setdefault(r['series'], {})[r['variant']] = r

    # 3) 基线对比：独立 BIC = Σ [122 ln(RSS_s/122) + 11 ln 122]
    route = json.loads((BANK / 'route_auto_moo3_series.json').read_text(encoding='utf-8'))
    for se, tags in SERIES.items():
        ind_rwp = {}
        rss_ind = 0.0
        for t in tags:
            s = sdict[t]
            ind_rwp[t] = s['rwp']
            rss_ind += (s['rwp'] / 100.0) ** 2 * s['wsum2']
        k_ind = sum(11 for _ in tags)          # 独立：每谱 11 参
        N = 2 * 61 * len(tags)
        bic_ind = N * np.log(max(rss_ind / N, 1e-300)) + k_ind * np.log(N)
        for va in VARIANTS:
            r = out[se].get(va)
            if not r or 'error' in r:
                continue
            # 嵌套模型 ΔBIC（共同噪声方差 MLE 口径）：
            #   ΔBIC = BIC_joint − BIC_indep = N ln(RSS_j/RSS_i) − (k_i−k_j) ln N
            #   <0 支持共享，>0 反对共享
            k = r['k_joint']; rss = r['rss_total']
            bic_j = N * np.log(max(rss / N, 1e-300)) + k * np.log(N)
            r['bic_joint_common'] = float(bic_j)
            r['bic_indep_common'] = float(bic_ind)
            r['delta_bic_vs_indep'] = round(float(bic_j - bic_ind), 2)
            r['delta_aic_vs_indep'] = round(float(N * np.log(rss / rss_ind) - 2 * (k_ind - k)), 2)
            r['rss_ratio_joint_over_indep'] = round(float(rss / rss_ind), 4)
            for row in r['rows']:
                t = row['tag']
                row['rwp_w_indep'] = ind_rwp[t]
                row['delta_rwp'] = round(row['rwp_w'] - ind_rwp[t], 4)
                rt = route.get(t) or {}
                row['chosen'] = rt.get('chosen'); row['state'] = rt.get('state')
                row['chosen_rwp'] = rt.get('rwp_w_chosen')
                row['series_state_indep'] = sdict[t].get('hard')

    doc = dict(generated=time.strftime('%Y-%m-%d %H:%M:%S'),
               model=MODEL, note='MoO3 电位序列多谱联合拟合试点（共享参数）',
               series=SERIES, variants=VARIANTS,
               single=single, joint=out)
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print('wrote', OUT, 'wall %.0f s' % (time.time() - t_all))

    # 摘要打印
    for se in SERIES:
        print('\n===', se, 'series ===')
        for va in VARIANTS:
            r = out[se].get(va)
            if not r or 'error' in r:
                print(va, 'ERROR', (r or {}).get('error'))
                continue
            print(f"  {va:<15} k={r['k_joint']} rwp_tot={r['rwp_total']:.3f}% "
                  f"dBIC={r.get('delta_bic_vs_indep')} dAIC={r.get('delta_aic_vs_indep')} "
                  f"frac_best={r.get('frac_best')} shared={ {k_: round(v_, 3) for k_, v_ in r['shared_params'].items()} } "
                  f"rel_sh={r['shared_rel_se']}")
            for row in r['rows']:
                print(f"      {row['tag']:<20} rwp={row['rwp_w']:.3f} (indep {row['rwp_w_indep']:.3f}) "
                      f"Rs={row['params']['Rs']:.2f} hard={row['hard']} hard_own={row['hard_own']}")


if __name__ == '__main__':
    main()

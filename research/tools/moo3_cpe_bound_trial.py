#!/usr/bin/env python
"""CPE 指数贴界两条谱的收口实验（2026-12-25，v2 修正）。

对象：生产里「唯一硬门 = CPE 指数贴界」的两条 C 态谱的最优被剔模型 P-3arcRL
（先在 fit_spectrum(AUTO) 生产路径里跑一遍拿真实 p）：
  - MoO3-OER-1.0V  : chosen P-arcLpar 2.734%（C）；P-3arcRL best 1.6107%
  - MoO3-环氧化-1V : chosen P-arcLpar 3.348%（C）；P-3arcRL best 2.2080%

v1 的教训（已修）：① 生产 P-3arcRL 是 custom=True（build_circuit 族），
  · Rs 偏差门的“参考 Rs”是 Re(zmodel[-1])（不是 p['Rs']）；
  · 参数贴上/下界对 custom 只进 warn、不进 hard（所以 R1=1e7 没被剔除）；
  ② CPE 门判据是 n<=0.32 或 >1.0（不是 n<=0.30），所以修 n 时被修对象要按
     这个阈值 + 模型边界取。

变体：
  relax_n      : CPE 下界 0.30 → 0.05（上界仍 1.0），看 n 是否往下走、Rwp 变不变；
  fix_n_flagged: 把“触发 CPE 门或贴 n 边界（>=0.999 或 <=0.3005）”的 n 固定为其
                 当前边界/阈值值（k_free=11−固定数），看剩余硬门、Rwp/BIC 与
                 chosen 对比。
产物：research/synth_bank/moo3_cpe_bound_trial.json
"""
import json
import re
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'research' / 'tools'), str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]

BANK = ROOT / 'research' / 'synth_bank'
OUT = BANK / 'moo3_cpe_bound_trial.json'
TARGETS = ['MoO3-OER-1.0V', 'MoO3-环氧化-1V']
MODEL = 'P-3arcRL'


def _load(tag):
    import moo3_d4_boundary as mb
    s = mb.load_spectra()[tag]
    f = np.asarray(s['f'], float)
    z = np.asarray(s['zre'], float) - 1j * np.asarray(s['nzim'], float)
    return f, z


def _prod(args):
    tag, = args
    import moo3_d4_boundary as mb
    import fit_pipeline as fp
    t0 = time.time()
    s = mb.load_spectra()[tag]
    f = np.asarray(s['f'], float)
    zre = np.asarray(s['zre'], float)
    nzim = np.asarray(s['nzim'], float)
    try:
        res = fp.fit_spectrum(f, zre, nzim, models=['AUTO'], zim_sign=-1)
        fits = res['fits']; dec = res['dec']
        ft = fits.get(MODEL) or {}
        g = (dec.get('gates') or {}).get(MODEL) or {}
        return dict(tag=tag, chosen=dec.get('chosen'), state=dec.get('state'),
                    p=[float(x) for x in ft['p']] if ft.get('p') is not None else None,
                    rwp_w=ft.get('rwp_w'), bic=ft.get('bic'),
                    rel_se={k: float(v) for k, v in (ft.get('rel_se') or {}).items()},
                    q_bound=bool(ft.get('q_bound')), rs_at_lo=bool(ft.get('rs_at_lo')),
                    arc_at_lo=list(ft.get('arc_at_lo') or []),
                    hard=list(g.get('hard') or []), warn=list(g.get('warn') or [])[:8],
                    secs=round(time.time() - t0, 1))
    except Exception:
        return dict(tag=tag, error=traceback.format_exc()[-800:], secs=round(time.time() - t0, 1))


def _prod_gates(p, pn, lo, hi, rel, m, w, z, fixed=()):
    """复刻生产 decide 对本试点相关的判据（custom 模型的 Rs 用 Re zmodel[-1]）。"""
    import fit_core as fc
    p = np.asarray(p, float)
    rs_hf = float(np.median(z.real[-3:]))
    rs_ref_bad = bool(z.size >= 3 and int(np.sum(z[-3:].imag > 0)) >= 2)
    hard, warn = [], []
    # CPE 指数
    ns = [(nm, float(p[i])) for i, nm in enumerate(pn) if fc._cpe_index_name(nm)]
    if any(v <= 0.32 or v > 1.0 for _, v in ns if _ not in fixed):
        hard.append('CPE 指数贴界')
    elif any(v >= 0.98 for _, v in ns):
        warn.append(f'CPE 指数接近理想电容（n={max(v for _, v in ns):.4f}≥0.98）')
    # Q 贴界（仅 lo>0 的参数）
    for i, nm in enumerate(pn):
        if (nm.startswith('Q') or nm.startswith('Qw')) and lo[i] > 0 and hi[i] > lo[i]:
            lq, hq = np.log10(lo[i]), np.log10(hi[i])
            lv = np.log10(max(float(p[i]), 1e-300))
            if (lv - lq) / (hq - lq) < 0.02 or (hq - lv) / (hq - lq) < 0.02:
                hard.append('Q 贴界（对数空间）'); break
    # Rs 贴下界
    if pn and pn[0] in ('R1', 'Rs') and float(p[0]) <= lo[0] * 1.02:
        hard.append('Rs 贴下界（某弧退化成纯电阻抢走 Rs）')
    # 弧 R 贴下界（R[0-9]+ 且 lo>0）
    for i, nm in enumerate(pn):
        if re.fullmatch(r'R[0-9]+', nm) and lo[i] > 0 and hi[i] > lo[i] \
                and float(p[i]) <= lo[i] * 1.02:
            hard.append(f'{nm} 贴下界（该弧退化成短路）')
    # 相对标准误（R 打头含 Rs）
    for nm_, v_ in rel.items():
        if not nm_.startswith('R') or not np.isfinite(v_):
            continue
        if v_ > 0.5:
            hard.append(f'{nm_} 标准误 ±{100 * v_:.0f}%（该电阻不可辨识）')
        elif v_ > 0.2:
            warn.append(f'{nm_} 标准误 ±{100 * v_:.0f}%')
    # Rs 偏差：custom 模型参考取 Re(zmodel[-1])
    rs = float(np.real(m['z'](w, p)[-1])) if m.get('custom') else float(p[0])
    rs_dev = 100 * (rs - rs_hf) / rs_hf
    if abs(rs_dev) > 25.0:
        if rs_ref_bad:
            warn.append(f'高频感抗端：Rs 偏差 {rs_dev:+.1f}%（降级为告警）')
        else:
            hard.append(f'Rs 偏差 {rs_dev:+.1f}% >25%')
    elif abs(rs_dev) > 10.0:
        warn.append(f'Rs 偏差 {rs_dev:+.1f}%')
    # custom 模型的参数贴界：生产只进 warn
    if m.get('custom'):
        hits = []
        for i, nm in enumerate(pn):
            if hi[i] > 0 and p[i] >= hi[i] * (1 - 1e-3):
                hits.append(f'{nm} 贴上界 {hi[i]:.3g}（该支路近乎开路/失效）')
            elif lo[i] > 0 and p[i] <= lo[i] * (1 + 1e-3):
                hits.append(f'{nm} 贴下界 {lo[i]:.3g}（该元件退化成短路）')
        warn.extend(hits[:6])
    return hard, warn, dict(rs_ref_bad=rs_ref_bad, rs_used=rs, rs_dev=round(rs_dev, 2))


def _trial(args):
    tag, prod = args
    p_prod = np.asarray(prod['p'], float)
    t0 = time.time()
    try:
        import fit_models as fm
        import fit_core as fc
        f, z = _load(tag)
        w = 2 * np.pi * f
        m = fm.MODELS[MODEL]
        pn = list(m['param_names'])
        ob = m['bounds']
        b0 = ob(w, z) if callable(ob) else ob
        lo0, hi0 = np.array(b0[0], float), np.array(b0[1], float)
        p_prod = np.asarray(p_prod, float)
        wt = fc._weights_for_z(z)
        wsum2 = float(np.sum(np.abs(z * wt) ** 2))

        def _run(lo2, hi2, p0, n_starts=24):
            m['bounds'] = (lambda ww, zz: (np.asarray(lo2, float), np.asarray(hi2, float)))
            try:
                best = None
                for seed in (0, 1):
                    out = fc.fit_one(w, z, MODEL, n_starts=n_starts, seed=seed,
                                     diag=True, p0_extra=[p0])
                    if best is None or out['rss_w'] < best['rss_w']:
                        best = out
                return best
            finally:
                m['bounds'] = ob

        def _pack(out, lo, hi, fixed):
            p = np.asarray(out['p'], float)
            rwp = float(np.sqrt(out['rss_w'] / wsum2) * 100)
            n = 122; k_eff = len(pn) - len(fixed)
            bic = float(n * np.log(max(out['rss_w'] / n, 1e-300)) + k_eff * np.log(n))
            rel = {k_: float(v_) for k_, v_ in (out.get('rel_se') or {}).items()}
            hard, warn, extra = _prod_gates(p, pn, lo, hi, rel, m, w, z, fixed=fixed)
            return dict(params={nm: float(p[i]) for i, nm in enumerate(pn)},
                        rwp_w=round(rwp, 4), bic=round(bic, 2), k_free=k_eff,
                        rel_se={k_: round(v_, 4) for k_, v_ in rel.items()},
                        hard=hard, warn=warn, gate_extra=extra, fixed=fixed)

        out = {}
        # 0) 生产解（原样用生产门核一遍）
        rss0 = float(np.sum(np.abs((m['z'](w, p_prod) - z) * wt) ** 2))
        out['prod_recheck'] = _pack(
            dict(p=p_prod, rss_w=rss0, rel_se=prod.get('rel_se') or {}),
            lo0, hi0, fixed={})

        # 1) relax_n：下界 0.05
        lo2 = lo0.copy(); hi2 = hi0.copy()
        for i, nm in enumerate(pn):
            if fc._cpe_index_name(nm):
                lo2[i] = 0.05
        out['relax_n'] = _pack(_run(lo2, hi2, p_prod), lo2, hi2, fixed={})

        # 2) fix_n_flagged：触发 CPE 门（<=0.32 或 >1.0）或贴 n 边界（>=0.9995 / <=0.3005）
        lo3 = lo0.copy(); hi3 = hi0.copy(); fixed = {}
        for i, nm in enumerate(pn):
            if fc._cpe_index_name(nm):
                v = float(p_prod[i])
                if v <= 0.32 or v > 1.0 or v >= 0.9995 or v <= 0.3005:
                    vv = round(v, 6)
                    lo3[i] = vv * (1 - 1e-9); hi3[i] = vv * (1 + 1e-9)
                    fixed[nm] = vv
        out['fix_n_flagged'] = _pack(_run(lo3, hi3, p_prod), lo3, hi3, fixed=fixed)
        return dict(tag=tag, secs=round(time.time() - t0, 1), params_prod=dict(zip(pn, p_prod)),
                    variants=out)
    except Exception:
        return dict(tag=tag, error=traceback.format_exc()[-900:], secs=round(time.time() - t0, 1))


def main():
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=2) as ex:
        prods = list(ex.map(_prod, [(t,) for t in TARGETS]))
    p_by = {}
    for pr in prods:
        print('PROD', pr.get('tag'), {k: pr.get(k) for k in ('chosen', 'state', 'rwp_w', 'bic', 'hard', 'secs', 'error')}, flush=True)
        if pr.get('p') is not None:
            p_by[pr['tag']] = pr['p']
    trials = []
    prod_by = {pr['tag']: pr for pr in prods}
    for t in TARGETS:
        tr = _trial((t, prod_by[t]))
        trials.append(tr)
        print('TRIAL', t, 'secs', tr.get('secs'), tr.get('error'), flush=True)
        print('  prod params:', {k: round(v, 4) for k, v in (tr.get('params_prod') or {}).items()})
        for vn, vv in (tr.get('variants') or {}).items():
            print('  ', vn, 'rwp=%.3f' % vv['rwp_w'], 'bic=%.1f' % vv['bic'], 'kfree', vv['k_free'],
                  'hard=', vv['hard'], 'extra=', vv['gate_extra'], 'fixed=', vv['fixed'], flush=True)
    doc = dict(generated=time.strftime('%Y-%m-%d %H:%M:%S'), model=MODEL,
               targets=TARGETS, prod=prods, trials=trials)
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print('wrote', OUT, 'wall', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

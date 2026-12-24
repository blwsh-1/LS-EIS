# -*- coding: utf-8 -*-
"""MoO3 14 条可辨识性归因 + 数据侧救援试验（Stage Pilot，只读研究）。

Part A：用 route_auto_moo3_series.json（AUTO 生产结果）+ moo3_d4_light.json
（KK/DRT/band 证据）拆解每条 C 态的真实成因：
  · 是 chosen 自身不可采纳？还是全池最优被硬门剔除导致 chosen 相对最优 Rwp 超 1.5×？
  · 被剔除的“更好模型”卡在哪道门：Rs 贴下界 / CPE 贴界 / 电阻标准误 / 弧尾外推 / 多起点…
Part B：针对“只因 Rs 贴下界被剔”的最优模型做约束重拟合试验：
  · 用数据本身的高频截距 rs_hf = median(Re Z at top-3 f) 固定 Rs（或设下界 0.98*rs_hf）；
  · 重新拟合其余参数（生产同源：wt=1/max(|Z|,floor)，log 参数空间，多起点），
    看 Rwp/BIC/rel_se/贴界 是否能把原来被硬门挡掉的更好模型救回可采纳。
不修改生产代码、判决与数据。
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

for _k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
           'NUMEXPR_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
    os.environ.setdefault(_k, '1')

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]

OUT = BANK / 'moo3_identifiability_pilot.json'


def _hard_flags(hard_list):
    out = []
    for h in hard_list or []:
        h = str(h)
        if 'Rs 贴下界' in h:
            out.append('rs_at_lo')
        elif 'CPE 指数贴界' in h:
            out.append('cpe_bound')
        elif '标准误' in h:
            out.append('rel_se')
        elif '弧尾外推' in h:
            out.append('arc_tail')
        elif '多起点' in h:
            out.append('multistart')
        elif 'Q 贴界' in h:
            out.append('q_bound')
        elif 'Rs 偏差' in h:
            out.append('rs_dev')
        elif '贴下界' in h:
            out.append('elem_at_lo')
        elif '贴上界' in h:
            out.append('elem_at_hi')
        else:
            out.append('other:' + h[:30])
    return out


def part_a():
    route = json.loads((BANK / 'route_auto_moo3_series.json').read_text(encoding='utf-8'))
    light = json.loads((BANK / 'moo3_d4_light.json').read_text(encoding='utf-8'))['spectra']
    rows = []
    for tag, v in route.items():
        fits = sorted(v['fits'], key=lambda f: (f.get('rwp_w') or 1e9))
        chosen = v['chosen']
        chosen_rwp = float(v['rwp_w_chosen'])
        best = fits[0]
        best_hard = _hard_flags(best.get('hard'))
        # 比 chosen 好到满足 adopt 比例（1.5×）且会被考虑替换的模型
        better = [f for f in fits if f['model'] != chosen
                  and (f.get('rwp_w') or 1e9) < chosen_rwp / 1.5]
        better_info = []
        for f in better:
            hf = _hard_flags(f.get('hard'))
            better_info.append(dict(model=f['model'], rwp_w=round(float(f['rwp_w']), 4),
                                    bic=round(float(f['bic']), 2) if f.get('bic') is not None else None,
                                    hard=f.get('hard') or [], flags=hf))
        errs = light.get(tag, {})
        drt = errs.get('drt') or {}
        kk = errs.get('kk') or {}
        band = errs.get('band_evidence') or {}
        window_flag = bool(band.get('insufficient')) or float(drt.get('outside_rp_frac') or 0) >= 0.30
        # 归因标签（非互斥）
        all_better_hard = [h for b in better_info for h in b['hard']]
        flags = dict(
            window=window_flag,
            band_open=bool(band.get('insufficient')),
            drt_outside_ge30=float(drt.get('outside_rp_frac') or 0) >= 0.30,
            better_blocked_by_rs_lo=any('Rs 贴下界' in str(h) for h in all_better_hard),
            better_blocked_by_cpe_bound=any('CPE 指数贴界' in str(h) for h in all_better_hard),
            better_blocked_by_rel_se=any('标准误' in str(h) for h in all_better_hard),
            better_blocked_by_arc_tail=any('弧尾外推' in str(h) for h in all_better_hard),
            better_blocked_by_multistart=any('多起点' in str(h) for h in all_better_hard),
        )
        # 单因救援候选：最优被剔模型只有一种硬门原因
        clean_rescue = []
        for b in better_info:
            fl = b['flags']
            if len(fl) == 1 and fl[0] in ('rs_at_lo', 'cpe_bound'):
                clean_rescue.append(dict(model=b['model'], reason=fl[0],
                                         rwp_w=b['rwp_w']))
        # primary 归因
        if v['state'] != 'C':
            primary = 'not_C'
        elif clean_rescue:
            primary = 'clean_rescue:' + clean_rescue[0]['reason']
        elif flags['better_blocked_by_rel_se']:
            primary = 'blocked_rel_se'
        elif flags['better_blocked_by_arc_tail']:
            primary = 'blocked_arc_tail'
        elif flags['better_blocked_by_rs_lo'] or flags['better_blocked_by_cpe_bound']:
            primary = 'blocked_param_mixed'
        elif not better_info:
            primary = 'adopt_other'
        else:
            primary = 'blocked_other'
        rows.append(dict(tag=tag, state=v['state'], chosen=chosen,
                         chosen_rwp=round(chosen_rwp, 4),
                         best_model=best['model'], best_rwp=round(float(best['rwp_w']), 4),
                         best_hard=best.get('hard') or [], best_flags=best_hard,
                         n_better_excluded=len(better_info), better_excluded=better_info,
                         clean_rescue_candidates=clean_rescue,
                         flags=flags, primary=primary,
                         n_admissible=v.get('n_admissible'),
                         n_fits=len(v['fits']),
                         kk_status=kk.get('status'), kk_rms_mid=kk.get('rms_raw', {}).get('mid'),
                         drt_n_supported=drt.get('n_supported'), drt_outside_rp=round(float(drt.get('outside_rp_frac') or 0), 3),
                         n_peaks=drt.get('n_peaks'),
                         band_open=bool(band.get('insufficient'))))
    from collections import Counter
    tally = dict(state=Counter(r['state'] for r in rows),
                 primary=Counter(r['primary'] for r in rows),
                 flags=dict(
                     window=sum(1 for r in rows if r['flags']['window']),
                     rs_lo=sum(1 for r in rows if r['flags']['better_blocked_by_rs_lo']),
                     cpe_bound=sum(1 for r in rows if r['flags']['better_blocked_by_cpe_bound']),
                     rel_se=sum(1 for r in rows if r['flags']['better_blocked_by_rel_se']),
                     arc_tail=sum(1 for r in rows if r['flags']['better_blocked_by_arc_tail']),
                     multistart=sum(1 for r in rows if r['flags']['better_blocked_by_multistart']),
                 ))
    tally = json.loads(json.dumps(tally, default=dict))
    return dict(rows=rows, tally=tally)


# ---------------- Part B: constrained refit ----------------
# 数据侧救援：用数据高频截距 rs_hf = median(Re Z top-3 f) 约束被 Rs 贴下界卡住的
# “最优被剔模型”。先跑生产 AUTO 取该模型的原始拟合 p（验证与 route json 一致），
# 再用生产 fit_one（相同目标/变换/多起点机制）在 Rs 固定/下界约束下重拟合。

def _baseline_worker(args):
    """跑生产 AUTO，返回目标模型的原始 p 与门信息（供约束重拟合起点）。"""
    tag, model = args
    import numpy as np
    import moo3_d4_boundary as mb
    import fit_engine as fe
    import fit_cache as fc
    import time as _t
    t0 = _t.time()
    try:
        sp = mb.load_spectra()
        s = sp[tag]
        f = np.asarray(s['f'], float); zre = np.asarray(s['zre'], float); nzim = np.asarray(s['nzim'], float)
        fc.reset()
        res = fe.fit_spectrum(f, zre, -nzim, models=['AUTO'], auto=True)
        fits = res['fits']
        ft = fits.get(model)
        dec = res.get('dec') or {}
        gates = (dec.get('gates') or {}).get(model) or {}
        rs_hf = float(np.median((zre + 1j * (-nzim)).real[-3:]))
        return dict(tag=tag, model=model, secs=round(_t.time() - t0, 1),
                    chosen=dec.get('chosen'), state=dec.get('state'),
                    p=(None if ft is None else [float(x) for x in ft.get('p')]),
                    rwp_w=(None if ft is None else ft.get('rwp_w')),
                    bic=(None if ft is None else ft.get('bic')),
                    hard=list(gates.get('hard') or []), warn=list(gates.get('warn') or [])[:6],
                    rs_hf=rs_hf)
    except Exception:
        return dict(tag=tag, model=model, error=traceback.format_exc()[-500:])


def _diag_free(m, p, w, z, lo, hi, cost, k_total, n, free_idx):
    import fit_core as fc
    pn = list(m.get('param_names') or [])
    wt = fc._weights_for_z(z)
    p = np.asarray(p, float)
    jac = np.zeros((2 * len(z), len(free_idx)), float)
    for col, j in enumerate(free_idx):
        h = fc.JAC_REL_STEP * abs(p[j]) if abs(p[j]) > 0 else 1e-6
        pp = p.copy(); pm = p.copy()
        pp[j] = min(max(p[j] + h, lo[j]), hi[j])
        pm[j] = min(max(p[j] - h, lo[j]), hi[j])
        den = float(pp[j] - pm[j])
        if den == 0.0:
            continue
        rp = (m['z'](w, pp) - z) * wt
        rm = (m['z'](w, pm) - z) * wt
        rp = np.concatenate([rp.real, rp.imag]); rm = np.concatenate([rm.real, rm.imag])
        if not (np.all(np.isfinite(rp)) and np.all(np.isfinite(rm))):
            continue
        jac[:, col] = (rp - rm) / den
    pf = p[free_idx]
    pscale = np.maximum(np.abs(pf), 1e-30)
    Js = jac * pscale[None, :]
    sv = np.linalg.svd(Js, compute_uv=False)
    cond = float(sv[0] / max(sv[-1], 1e-300)) if len(sv) and sv[0] > 0 else float('inf')
    C_s = np.linalg.pinv(Js.T @ Js, rcond=1e-12)
    C = C_s * np.outer(pscale, pscale)
    sd = np.sqrt(np.maximum(np.diag(C), 0.0))
    R = np.nan_to_num(C / np.maximum(np.outer(sd, sd), 1e-300), nan=0.0)
    s2 = 2.0 * float(cost) / max(n - k_total, 1)
    rel = {}
    for col, j in enumerate(free_idx):
        rel[pn[j]] = float(np.sqrt(max(C[col, col], 0.0) * s2) / max(abs(p[j]), 1e-30))
    max_corr = float(np.max(np.abs(R - np.eye(len(R))))) if len(R) > 1 else 0.0
    q_bound = False
    for i, nm in enumerate(pn):
        if nm.startswith('Q') or nm.startswith('Qw'):
            l, h = lo[i], hi[i]
            if l > 0 and h > l:
                lq, hq = np.log10(l), np.log10(h)
                lv = np.log10(max(p[i], 1e-300))
                if (lv - lq) / (hq - lq) < 0.02 or (hq - lv) / (hq - lq) < 0.02:
                    q_bound = True
    ns = [p[i] for i, nm in enumerate(pn) if fc._cpe_index_name(nm)]
    return dict(rel_se=rel, cond_number=cond, max_corr=max_corr, q_bound=q_bound,
                cpe_bound=any(v <= 0.32 or v > 1.0 for v in ns),
                cpe_near_rc=any(0.98 <= v <= 1.0 for v in ns))


def _constrained_worker(task):
    """对单个 (tag, model) 在 Rs 固定/下界约束下用生产 fit_one 重拟合。"""
    tag, model, variant, p_orig, rs_hf = task
    import numpy as np
    import fit_models as fm
    import fit_core as fc
    import moo3_d4_boundary as mb
    import time as _t
    t0 = _t.time()
    try:
        sp = mb.load_spectra(); s = sp[tag]
        f = np.asarray(s['f'], float)
        z = np.asarray(s['zre'], float) + 1j * np.asarray(s['nzim'], float)
        w = 2 * np.pi * f
        m = fm.MODELS[model]
        pn = list(m['param_names']); ri = pn.index('Rs')
        orig_b = m['bounds']
        b = orig_b(w, z) if callable(orig_b) else orig_b
        lo0 = np.array(b[0], float); hi0 = np.array(b[1], float)
        lo2, hi2 = lo0.copy(), hi0.copy()
        if variant == 'fix':
            lo2[ri] = rs_hf * (1 - 1e-7); hi2[ri] = rs_hf * (1 + 1e-7)
        elif variant == 'floor':
            lo2[ri] = max(lo0[ri], rs_hf * 0.98)
        else:
            raise ValueError(variant)
        p0 = np.array(p_orig, float)
        p0[ri] = rs_hf if variant == 'fix' else np.clip(p0[ri], lo2[ri], hi2[ri])

        def wrapped(ww, zz):
            return (lo2, hi2)
        m['bounds'] = wrapped
        try:
            fc.EARLY_MIN_STARTS = 9999
            out = fc.fit_one(w, z, model, n_starts=8, seed=123, diag=True,
                             p0_extra=[p0])
        finally:
            m['bounds'] = orig_b
        p = np.asarray(out['p'], float)
        wt = fc._weights_for_z(z)
        wsum2 = float(np.sum(np.abs(z * wt) ** 2))
        rss_w = float(out['rss_w']); cost = rss_w / 2.0
        n = 2 * len(z); k = m['nparam']
        free = [i for i in range(len(pn)) if not (variant == 'fix' and i == ri)]
        d = _diag_free(m, p, w, z, lo0, hi0, cost, k, n, free)
        rwp_w = float(np.sqrt(max(rss_w / wsum2, 0.0)) * 100)
        hard = []
        ns = [v for nm, v in zip(pn, p) if fc._cpe_index_name(nm)]
        if any(v <= 0.32 or v > 1.0 for v in ns):
            hard.append('CPE 指数贴界')
        if d['q_bound']:
            hard.append('Q 贴界（对数空间）')
        for nm3, v3 in d['rel_se'].items():
            if nm3.startswith('R') and np.isfinite(v3) and v3 > 0.5:
                hard.append(f'{nm3} 标准误 ±{100*v3:.0f}%')
        rs_dev = 100 * (p[ri] - rs_hf) / rs_hf
        if abs(rs_dev) > 25:
            hard.append(f'Rs 偏差 {rs_dev:+.1f}%')
        return dict(tag=tag, model=model, variant=variant, rs_hf=rs_hf,
                    rs_fit=float(p[ri]), rwp_w=round(rwp_w, 4), bic=round(float(out['bic']), 2),
                    rel_se={k_: round(float(v_), 4) for k_, v_ in d['rel_se'].items()},
                    cond_number=float(d['cond_number']), max_corr=d['max_corr'],
                    cpe_bound=d['cpe_bound'], cpe_near_rc=d['cpe_near_rc'],
                    q_bound=d['q_bound'], params={k_: float(v_) for k_, v_ in zip(pn, p)},
                    hard_after_constraint=hard, frac_best=out.get('frac_best'),
                    secs=round(_t.time() - t0, 1))
    except Exception:
        return dict(tag=tag, model=model, variant=variant,
                    error=traceback.format_exc()[-600:], secs=round(_t.time() - t0, 1))


def main():
    t0 = time.time()
    a = part_a()
    print('=== PART A attribution ===')
    print('tally', json.dumps(a['tally'], ensure_ascii=False))
    for r in a['rows']:
        print(f"{r['tag']:<18} {r['state']} chosen={r['chosen']:<14} rwp={r['chosen_rwp']:.2f} "
              f"best={r['best_model']:<16} {r['best_rwp']:.2f} primary={r['primary']}"
              f" win={r['flags']['window']} drt_out={r['drt_outside_rp']} nsup={r['drt_n_supported']}")
    # Part B targets: 单因 Rs 贴下界的最优被剔模型
    targets = []
    for r in a['rows']:
        for c in r['clean_rescue_candidates']:
            if c['reason'] == 'rs_at_lo':
                targets.append((r['tag'], c['model']))
    print('\n=== PART B targets ===', targets, flush=True)
    out = dict(generated=time.strftime('%Y-%m-%d %H:%M:%S'), part_a=a, part_b=[])
    if targets:
        with ProcessPoolExecutor(max_workers=min(5, len(targets))) as ex:
            baselines = list(ex.map(_baseline_worker, targets))
        for b in baselines:
            print(' baseline', {k: b.get(k) for k in ('tag', 'model', 'chosen', 'state', 'rwp_w', 'bic', 'rs_hf', 'secs', 'error')}, flush=True)
            if b.get('error') or b.get('p') is None:
                continue
            for var in ('fix', 'floor'):
                res = _constrained_worker((b['tag'], b['model'], var, b['p'], b['rs_hf']))
                res['baseline'] = {k: b.get(k) for k in ('chosen', 'state', 'rwp_w', 'bic', 'hard')}
                out['part_b'].append(res)
                print('  ', var, {k: res.get(k) for k in ('tag', 'model', 'rwp_w', 'bic', 'rs_fit',
                                                        'max_corr', 'hard_after_constraint', 'frac_best',
                                                        'secs', 'error') if k in res}, flush=True)
        out['baselines'] = baselines
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print('wrote', OUT, 'wall', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""四条 MoO3 实谱 V/X 专项审查（只读研究，不改生产代码/门控/快照，2026-12-27）。

回应 X 接入复核意见，针对 4 条 X 当选的 MoO3 实谱做：
  P0 逐谱候选竞争/硬门/状态变化汇总（读 track2_eval / x_integrated_eval /
     p0_x_shadow_confirm，不重跑全池）；
  P1 频窗截断敏感性：把低频端逐级截掉（drop 0/3/5/7/10/13/17 点），对聚焦候选
     {V-K1-ZARC-W, V-K1-ZARC, V-K2-ZARC-W, V-K2-ZARC,
      X-QSER-K1-ZARC-W, X-QSER-K2-ZARC-W} 重新拟合，记录窗内 rwp_w/BIC 与
     被截掉低频点的样本外尾部预测误差（RMS 相对误差 %）；
  P2 参数可辨识性与边界审计：
     (a) n1=1.0000 是内点 RC 极限还是边界截断 —— 放宽 n 上界到 1.3 重拟合同一模型；
     (b) 硬门口径对照 —— V 与 X 的慢过程峰位 / 弧尾外推硬门 / 形式 τ。
  P3 等价类核对（数值恒等式 + 退化极限），不依赖汇总统计。

输出：research/synth_bank/moo3_vx_audit.json
用法：python research/tools/moo3_vx_audit.py --workers 4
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

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
OUT = BANK / 'moo3_vx_audit.json'

FOUR = ['MoO3-OER-0.7V', 'MoO3-环氧化-0.7V', 'MoO3-环氧化-0.8V', 'MoO3-环氧化-1V']
FOCUS = ['V-K1-ZARC-W', 'V-K1-ZARC', 'V-K2-ZARC-W', 'V-K2-ZARC',
         'X-QSER-K1-ZARC-W', 'X-QSER-K2-ZARC-W']
DROPS = [0, 3, 5, 7, 10, 13, 17]


def _f(x, nd=6):
    try:
        v = float(x)
        return round(v, nd) if np.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _params_brief(m, p):
    md_keys = ('Rs', 'R1', 'Q1', 'n1', 'R2', 'Q2', 'n2', 'sigma1', 'Rws1', 'taus1',
               'Rw1', 'taud1')
    out = {}
    for k in md_keys:
        if k in p:
            out[k] = _f(p[k], 8 if k in ('Q1', 'Q2') else 6)
    return out


def _worker(task):
    rid, drop, f, zre, zim = task
    try:
        for p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app')):
            if p not in sys.path:
                sys.path.insert(0, p)
        import fit_engine as fe
        import fit_cache as fc
        from fit_models import MODELS
        fc.reset()
        f = np.asarray(f, float); zre = np.asarray(zre, float); zim = np.asarray(zim, float)
        o = np.argsort(f); f, zre, zim = f[o], zre[o], zim[o]
        z = zre + 1j * zim
        if drop:
            hold = slice(0, drop)
            keep = slice(drop, None)
        else:
            hold = None
            keep = slice(None)
        fk, zk = f[keep], z[keep]
        res = fe.fit_spectrum(fk, zre[keep], zim[keep], models=FOCUS, auto=False)
        fits = res.get('fits') or {}
        out = {}
        for m in FOCUS:
            d = fits.get(m)
            if not isinstance(d, dict):
                continue
            rec = dict(rwp_w=_f(d.get('rwp_w')), rwp=_f(d.get('rwp')), bic=_f(d.get('bic'), 4),
                       frac_best=_f(d.get('frac_best'), 4),
                       max_corr=_f(d.get('max_corr'), 4),
                       rel_se={k: _f(v, 5) for k, v in (d.get('rel_se') or {}).items()},
                       params=_params_brief(m, d.get('params') or {}))
            # 被截掉的低频点样本外预测
            if hold is not None:
                try:
                    pv = np.asarray(d.get('p'), float)
                    zz = MODELS[m]['z'](2 * np.pi * f[hold], pv)
                    zh = z[hold]
                    rel = np.abs(zz - zh) / np.maximum(np.abs(zh), 1e-30)
                    rec['holdout_rms_pct'] = _f(np.sqrt(np.mean(rel ** 2)) * 100.0, 4)
                    rec['holdout_max_pct'] = _f(np.max(rel) * 100.0, 4)
                    # 最低频点的实部/虚部偏差（看尾部形状）
                    rec['holdout_tail_re_im'] = [
                        [_f(zz[0].real, 4), _f(zz[0].imag, 4)],
                        [_f(zh[0].real, 4), _f(zh[0].imag, 4)]]
                except Exception:
                    rec['holdout_err'] = 'predict_failed'
            out[m] = rec
        return rid, drop, dict(drop=int(drop), f_min=_f(fk[0], 6), n=int(fk.size),
                               fits=out,
                               wall=round(time.time() - 0, 2))
    except Exception:
        return rid, drop, dict(error=traceback.format_exc()[-1200:])


def _relax_worker(task):
    """P2(a)：n 上界放宽探针。"""
    rid, m, f, zre, zim = task
    try:
        for p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app')):
            if p not in sys.path:
                sys.path.insert(0, p)
        import fit_engine as fe
        import fit_cache as fc
        from fit_models import MODELS
        f = np.asarray(f, float); zre = np.asarray(zre, float); zim = np.asarray(zim, float)
        o = np.argsort(f); f, zre, zim = f[o], zre[o], zim[o]
        md = MODELS[m]
        orig = md['bounds']
        pn = list(md['param_names'])
        n_idx = [i for i, x in enumerate(pn) if x.startswith('n')]
        res = {}
        for hi_n in (1.0, 1.3):
            def mk(hi_n=hi_n, orig=orig, n_idx=n_idx):
                def b(w, z):
                    lo, hi = orig(w, z)
                    lo = list(lo); hi = list(hi)
                    for i in n_idx:
                        hi[i] = max(hi[i], hi_n)
                    return lo, hi
                return b
            md['bounds'] = mk()
            fc.reset()
            r = fe.fit_spectrum(f, zre, zim, models=[m], auto=False)
            d = r['fits'][m]
            res[str(hi_n)] = dict(
                n1=_f((d.get('params') or {}).get('n1'), 8),
                rwp_w=_f(d.get('rwp_w')), bic=_f(d.get('bic'), 4),
                rel_se_n1=_f((d.get('rel_se') or {}).get('n1'), 5),
                q_bound=bool(d.get('q_bound')), max_corr=_f(d.get('max_corr'), 4),
                q1=_f((d.get('params') or {}).get('Q1'), 8),
                r1=_f((d.get('params') or {}).get('R1'), 4),
                sigma1=_f((d.get('params') or {}).get('sigma1'), 4),
            )
        md['bounds'] = orig
        return rid, m, res
    except Exception:
        return rid, m, dict(error=traceback.format_exc()[-1200:])


def p0_summary():
    old = json.loads((BANK / 'track2_eval.json').read_text(encoding='utf-8'))['results']
    new = json.loads((BANK / 'x_integrated_eval.json').read_text(encoding='utf-8'))['results']
    conf = json.loads((BANK / 'p0_x_shadow_confirm.json').read_text(encoding='utf-8'))['results']
    out = {}
    for k in FOUR:
        a, b, c = old[k], new[k], conf.get(k, {})
        fits_b = b.get('fits') or {}
        rwps = {m: v.get('rwp_w', v.get('rwp')) for m, v in fits_b.items()}
        best_m = min(rwps, key=lambda m: rwps[m])
        rows = []
        for m, d in fits_b.items():
            rows.append(dict(model=m, rwp_w=_f(d.get('rwp', d.get('rwp_w'))),
                             bic=_f(d.get('bic'), 3),
                             dbic_vs_best=_f((d.get('bic') or 0) - min(
                                 (x.get('bic') or 0) for x in fits_b.values()), 3),
                             hard=list(d.get('hard') or []),
                             admissible=('X-' not in m and m in (b.get('admissible') or []))
                             or m in (b.get('admissible') or [])))
        rows.sort(key=lambda r: (r['bic'] if r['bic'] is not None else 1e9))
        xfits = c.get('x_fits') or {}
        out[k] = dict(
            old=dict(chosen=a.get('chosen'), state=a.get('state'),
                     rwp_w=_f(a.get('rwp_w_chosen')), bic=_f(a.get('bic_chosen'), 3),
                     admissible=list(a.get('admissible') or [])),
            new=dict(chosen=b.get('chosen'), state=b.get('state'),
                     rwp_w=_f(b.get('rwp_w_chosen')), bic=_f(b.get('bic_chosen'), 3),
                     state_note=str(b.get('state_note') or ''),
                     x_state_cap=list(b.get('x_state_cap') or []),
                     admissible=list(b.get('admissible') or [])),
            pool_best=dict(model=best_m, rwp_w=_f(rwps[best_m]),
                           ratio_chosen=_f((b.get('rwp_w_chosen') or 0) / rwps[best_m], 3)),
            candidates=rows,
            x_full=xfits,
            vx_in_prod_pool=sorted(m for m in fits_b if m.startswith(('V-', 'X-'))),
        )
    return out


def p2_gate_summary(p1):
    """从 P1 全窗（drop=0）拟合同参数核对：V/X 慢过程峰位、弧尾外推门、形式 τ。

    注意：X 特殊弧被 `_slow_tau` 显式跳过（口径红线），这里另算形式 τ 作对照。
    """
    out = {}
    for k in FOUR:
        fits = (p1.get(k, {}).get('0', {}) or {}).get('fits') or {}
        f_min = ((p1.get(k, {}).get('0', {}) or {}).get('f_min')) or 0.1
        row = {}
        for m in ('V-K1-ZARC-W', 'V-K1-ZARC', 'X-QSER-K1-ZARC-W', 'X-QSER-K2-ZARC-W'):
            d = fits.get(m)
            if not d:
                continue
            p = d.get('params') or {}
            taus = []
            for i in (1, 2):
                R, Q, n = p.get(f'R{i}'), p.get(f'Q{i}'), p.get(f'n{i}')
                if R and Q and n:
                    taus.append((i, float((R * Q) ** (1.0 / float(n)))))
            peaks = {f'arc{i}': _f(1.0 / (2 * np.pi * t), 5) for i, t in taus}
            slow = min(peaks.values()) if peaks else None
            is_x = m.startswith('X-')
            row[m] = dict(
                formal_peaks_hz=peaks,
                slow_formal_peak_hz=slow,
                f_min=f_min,
                would_tail_gate=bool(slow is not None and slow < f_min / 2.0),
                # X 特殊弧在 _slow_tau 里被跳过；V 的普通弧会被计入
                slow_tau_applies_to=('normal arcs only' if is_x else 'all arcs'),
            )
        out[k] = row
    return out


def p3_equiv_checks():
    from fit_models import MODELS, canonical_model_name, is_duplicate_alias
    rng = np.random.default_rng(20261227)
    f = np.logspace(-1, 5, 61)
    w = 2 * np.pi * f
    res = {}
    # 1) 注册别名
    aliases = {}
    for m, md in MODELS.items():
        if md.get('equivalent_of'):
            aliases[m] = md['equivalent_of']
    res['registered_aliases'] = aliases
    # 2) 数值恒等：X-RSER-K1-* ≈ N-nested1-*
    # X 参数名 → N 参数名
    maps = {
        'W': ({'sigma1': 'Aw'}, {'Rs': 10.0, 'R1': 300.0, 'Q1': 2e-4, 'n1': 0.82,
                                  'sigma1': 150.0}),
        'Ws': ({'Rws1': 'Rws', 'taus1': 'tauD'},
               {'Rs': 10.0, 'R1': 300.0, 'Q1': 2e-4, 'n1': 0.82,
                'Rws1': 150.0, 'taus1': 3.0}),
        'Wo': ({'Rw1': 'Rwo', 'taud1': 'tauD'},
               {'Rs': 10.0, 'R1': 300.0, 'Q1': 2e-4, 'n1': 0.82,
                'Rw1': 150.0, 'taud1': 3.0}),
    }
    ident = {}
    for suf, (x2n, pv) in maps.items():
        xm, nm = f'X-RSER-K1-ZARC-{suf}', f'N-nested1-{suf}'
        xn = list(MODELS[xm]['param_names'])
        nn = list(MODELS[nm]['param_names'])
        n2x = {v: k for k, v in x2n.items()}
        zx = MODELS[xm]['z'](w, np.array([pv[k] for k in xn], float))
        zn = MODELS[nm]['z'](w, np.array([pv[n2x.get(k, k)] for k in nn], float))
        rel = float(np.max(np.abs(zx - zn) / np.maximum(np.abs(zn), 1e-30)))
        ident[f'{xm} == {nm}'] = dict(max_rel_diff=rel, identical=bool(rel < 1e-10))
    res['rs_k1_nested1'] = ident
    # 3) 退化极限 sigma→0：X-*-K{k}-* → V-K{k}-ZARC
    lim = {}
    for topo in ('PALL', 'QSER', 'RSER'):
        for k in (1, 2):
            for suf in ('W', 'Ws', 'Wo'):
                xm = f'X-{topo}-K{k}-ZARC-{suf}'
                vm = f'V-K{k}-ZARC'
                pn = list(MODELS[xm]['param_names'])
                pv = {'Rs': 10.0, 'R1': 40.0, 'Q1': 3e-4, 'n1': 0.85,
                      'R2': 700.0, 'Q2': 1e-4, 'n2': 0.78}
                # 扩散振幅置 0
                for nm in pn:
                    if nm.startswith(('sigma', 'Rws', 'Rw')):
                        pv[nm] = 0.0
                    elif nm.startswith(('taus', 'taud')):
                        pv[nm] = 1.0
                vn = list(MODELS[vm]['param_names'])
                pvv = {kk: pv[kk] for kk in vn}
                zx = MODELS[xm]['z'](w, np.array([pv[kk] for kk in pn], float))
                zv = MODELS[vm]['z'](w, np.array([pvv[kk] for kk in vn], float))
                if topo == 'PALL':
                    # W 与弧并联：sigma→0 把弧短路（Z→Rs），不是 V 的并联弧
                    rel_rs = float(np.max(np.abs(zx - pv['Rs']) / np.maximum(np.abs(zx), 1e-30)))
                    lim[f'{xm}[sigma=0] vs {vm}'] = dict(
                        max_rel_diff=rel, identical=False,
                        note='PALL 中 W 与弧并联，sigma→0 使 Z→Rs（退化为短路/纯电阻），'
                             '不是 V-K 弧；max|Z-Rs|/|Z|=%.3g' % rel_rs)
                else:
                    rel = float(np.max(np.abs(zx - zv) / np.maximum(np.abs(zv), 1e-30)))
                    lim[f'{xm}[sigma=0] vs {vm}'] = dict(max_rel_diff=rel,
                                                         identical=bool(rel < 1e-8))
    res['degenerate_sigma0'] = lim
    res['canonical'] = {m: canonical_model_name(m) for m in aliases}
    res['alias_count'] = sum(1 for m in MODELS if is_duplicate_alias(m))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=4)
    a = ap.parse_args()
    sys.path[:0] = [str(ROOT / 'research' / 'tools'), str(ROOT / 'app' / 'panel'),
                    str(ROOT / 'app')]
    import staged_d6_auto_real_shadow as sh
    specs = {s['tag']: s for s in sh.load_specs()}
    assert all(k in specs for k in FOUR), [k for k in FOUR if k not in specs]
    t0 = time.time()

    # ---- P1 截断 ----
    tasks = [(k, d, list(map(float, specs[k]['f'])), list(map(float, specs[k]['zre'])),
              list(map(float, specs[k]['zim']))) for k in FOUR for d in DROPS]
    p1 = {k: {} for k in FOUR}
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(_worker, t) for t in tasks]
        for i, fu in enumerate(as_completed(futs), 1):
            rid, drop, rec = fu.result()
            p1[rid][str(drop)] = rec
            if i % 7 == 0 or i == len(futs):
                print('P1 %d/%d %.0fs' % (i, len(futs), time.time() - t0), flush=True)

    # ---- P2(a) 放宽 n 上界 ----
    tasks2 = [(k, m, list(map(float, specs[k]['f'])), list(map(float, specs[k]['zre'])),
               list(map(float, specs[k]['zim'])))
              for k in FOUR for m in ('X-QSER-K1-ZARC-W', 'X-QSER-K2-ZARC-W')]
    p2 = {k: {} for k in FOUR}
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(_relax_worker, t) for t in tasks2]
        for fu in as_completed(futs):
            rid, m, rec = fu.result()
            p2[rid][m] = rec
    print('P2 %.0fs' % (time.time() - t0), flush=True)

    payload = dict(
        meta=dict(script='moo3_vx_audit.py', generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                  spectra=FOUR, focus_models=FOCUS, drops=DROPS,
                  wall_secs=round(time.time() - t0, 1)),
        p0=p0_summary(),
        p1=p1,
        p2_boundary=p2,
        p2_gate=p2_gate_summary(p1),
        p3=p3_equiv_checks(),
    )
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', OUT, 'wall', round(time.time() - t0, 1), flush=True)


if __name__ == '__main__':
    main()

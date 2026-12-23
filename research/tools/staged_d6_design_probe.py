# -*- coding: utf-8 -*-
"""Stage D6 设计输入标定：真实谱上 frac_best / acf 与 KK / DRT / 窗口证据的分布。

只读：对真实 22 条 + MoO3-OER-0.7V（共 23 条唯一真实谱）跑一次生产
models=['AUTO']，读取 chosen 的 frac_best、acf、rel_se_max、告警，以及
ls_kk.kk_check 与 drt_gaussian.analyze_peaks(cv1se) 的概要指标。
用于校准 D6 证据层的阈值（不改变任何判决/路由）。

输出：research/synth_bank/staged_d6_design_probe.json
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
STATE = Path(r'C:/Users/chiyu/AppData/Local/ls_fit/workspace/state.json')
OUT = BANK / 'staged_d6_design_probe.json'


def load_specs():
    sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                    str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import new_models_regress as nmr
    out = {}
    for s in nmr.load_real22():
        out[s['tag']] = (s['f'], s['zre'], s['zim'])
    sp = json.loads(STATE.read_text(encoding='utf-8'))['spectra']
    if 'MoO3-OER-0.7V' in sp and 'MoO3-OER-0.7V' not in out:
        s = sp['MoO3-OER-0.7V']
        out['MoO3-OER-0.7V'] = (s['f'], s['zre'], s['zim'])
    return out


def _acf_max(x, lags=(1, 2, 3, 4, 5)):
    import numpy as np
    x = np.asarray(x, float)
    x = x - x.mean()
    d = float(np.dot(x, x))
    if d <= 0 or x.size < 3:
        return 0.0
    return max(abs(float(np.dot(x[:-k], x[k:])) / d)
               for k in range(1, min(lags[-1], x.size - 1) + 1))


def _worker(task):
    tag, f, zre, zim = task
    try:
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
        import numpy as np
        import fit_engine as fe
        import fit_cache as fc
        import fit_route as fr
        import ls_kk
        from drt_gaussian import analyze_peaks
        fc.reset()
        f = np.asarray(f, float); zre = np.asarray(zre, float)
        zim = np.asarray(zim, float)
        o = np.argsort(f)
        f, zre, zim = f[o], zre[o], zim[o]
        # state.json / load_real22 的 zim 已是负的 Z''（Z = Z' + j Z''），
        # 不能用 zre - 1j*zim（那是把正 -Z'' 转成负虚部时的写法）。
        z = zre + 1j * zim
        t0 = time.time()
        res = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
        secs = time.time() - t0
        dec = res.get('dec') or {}
        fits = res.get('fits') or {}
        ch = res.get('chosen')
        ft = fits.get(ch) or {}
        gate = (dec.get('gates') or {}).get(ch) or {}
        rel = ft.get('rel_se') or {}
        vals = [float(v) for v in rel.values()
                if isinstance(v, (int, float)) and v == v]
        warn = [str(x) for x in (gate.get('warn') or [])]
        # residual acf recompute (same formula as fit_decide._resid_quality)
        acf = None
        bmr = None
        try:
            zm = np.asarray(ft.get('zmodel'), complex)
            e = zm - z
            acf = round(max(_acf_max(e.real), _acf_max(e.imag)), 4)
        except Exception:
            pass
        try:
            rt_ = dec.get('route') if isinstance(dec.get('route'), dict) else {}
            d = fr.resid_structure(f, z, ft.get('zmodel'),
                                   noise_est=rt_.get('noise_est'))
            bmr = d.get('bmr_loc')
        except Exception:
            pass
        # KK
        kk = {}
        try:
            g = ls_kk.kk_check(f, z)
            kk = dict(status=g.get('status'), mu=g.get('mu'),
                      M=g.get('M'),
                      rms_mid=round(100 * (g.get('rms_clean') or {}).get('mid', 0), 3),
                      rms_low=round(100 * (g.get('rms_clean') or {}).get('low', 0), 3),
                      phase_sys=(g.get('phase_resid') or {}).get('systematic'))
        except Exception as e:
            kk = dict(error=str(e)[:120])
        # DRT
        drt = {}
        try:
            dr = analyze_peaks(f, z, lambda_method='cv1se')
            wt = dr.get('window_tau') or [0, 0]
            fmin = float(np.min(f))
            pk = dr.get('peaks') or []
            out_frac = sum(float(p.get('frac_rp') or 0) for p in pk
                           if (p.get('window_edge') or p.get('f', 1e9) < fmin
                               or p.get('tau', 1) > wt[1]
                               or p.get('tau', 1) < wt[0]))
            dom = max(pk, key=lambda p: p.get('frac_rp', 0)) if pk else None
            drt = dict(n_peaks=len(pk), n_supported=dr.get('n_supported'),
                       outside_rp_frac=round(float(out_frac), 3),
                       dom_tau=(round(float(dom['tau']), 4) if dom else None),
                       dom_f=(round(float(dom['f']), 5) if dom else None),
                       dom_frac=(round(float(dom['frac_rp']), 3) if dom else None),
                       dom_edge=(bool(dom.get('window_edge')) if dom else None))
        except Exception as e:
            drt = dict(error=str(e)[:120])
        fb = ft.get('frac_best')
        fb_class = None
        if fb is not None:
            fb_class = ('stable' if fb >= 0.8 else
                        ('weak' if fb >= 0.5 else 'unstable'))
        acf_class = None
        if acf is not None:
            acf_class = ('clean' if acf <= 0.65 else
                         ('borderline' if acf <= 0.85 else 'structured'))
        f_peak_at_min = bool(np.argmax(-zim) == 0)
        return tag, dict(
            tag=tag, chosen=ch, state=dec.get('state'),
            rwp_w_chosen=(round(float(ft['rwp_w']), 4)
                          if ft.get('rwp_w') is not None else None),
            nparam=((__import__('fit_complexity').describe(ch) or {}).get('nparam')
                    if ch else None),
            frac_best=(round(float(fb), 3) if fb is not None else None),
            frac_best_class=fb_class,
            acf=acf, acf_class=acf_class, bmr_loc=bmr,
            rel_se_max=(round(max(vals), 4) if vals else None),
            warnings=warn,
            f_min=float(f.min()), f_max=float(f.max()), n_points=int(f.size),
            f_peak_at_min=f_peak_at_min,
            kk=kk, drt=drt,
            search_scope=(dec.get('route') or {}).get('search_scope'),
            actual_fits=(dec.get('route') or {}).get('actual_fits'),
            secs=round(secs, 2),
        )
    except Exception:
        return tag, dict(tag=tag, error=traceback.format_exc()[-800:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--fresh', action='store_true')
    a = ap.parse_args()
    specs = load_specs()
    out_path = OUT
    done = {}
    partial = OUT.with_suffix('.json.partial.json')
    if not a.fresh:
        for p in (OUT, partial):
            if p.exists():
                try:
                    d = json.loads(p.read_text(encoding='utf-8'))
                    done.update(d.get('results') or {})
                except Exception:
                    pass
    tasks = [(t, f, zr, zi) for t, (f, zr, zi) in sorted(specs.items())
             if t not in done]
    print('specs', len(specs), 'done', len(done), 'todo', len(tasks))
    t0 = time.time()
    results = dict(done)
    if tasks:
        with ProcessPoolExecutor(max_workers=a.workers) as ex:
            futs = [ex.submit(_worker, t) for t in tasks]
            for i, fu in enumerate(as_completed(futs), 1):
                tag, rec = fu.result()
                results[tag] = rec
                if i % 4 == 0 or i == len(futs):
                    partial.write_text(json.dumps(
                        dict(meta=dict(n=len(results)), results=results),
                        ensure_ascii=False, indent=1), encoding='utf-8')
                    print('  %d/%d  %.0fs' % (i, len(futs), time.time() - t0),
                          flush=True)
    payload = dict(meta=dict(script='staged_d6_design_probe.py',
                             generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                             n=len(results)), results=results)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    errs = [k for k, v in results.items() if v.get('error')]
    print('wrote', OUT, 'n', len(results), 'errors', len(errs),
          'wall', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

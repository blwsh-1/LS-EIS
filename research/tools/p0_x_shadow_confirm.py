# -*- coding: utf-8 -*-
"""P0 Shadow 确认：对预筛出的 15 条谱（X 可采纳且与当前 chosen 的 ΔBIC<6，
含 6 条 X 更优），用完整 AUTO 基线 + X 两个模型的合并判决做反事实确认。

只读：不改生产代码/默认池/既有快照；不接管 chosen。
做法（每条谱）：
  1) 跑当前 AUTO（完整基线），核对与 track2_eval 一致；
  2) 单独拟合 X-QSER-K1/K2-ZARC-W（seed_basis=假设池：d pool ∪ {X1,X2}）；
  3) 把 X 拟合并入基线全部 fits，重跑 fit_decide.decide → result_state，
     得到「若 X 在二档池中」的反事实 chosen/state/admissible/equivalent；
  4) 校验基线 fits 重算 decide 能逐项复现原始基线（chosen/state）。
输出：research/synth_bank/p0_x_shadow_confirm.json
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
SCREEN = BANK / 'p0_x_shadow_screen.json'
BASE = BANK / 'track2_eval.json'
OUT = BANK / 'p0_x_shadow_confirm.json'
PARTIAL = BANK / 'p0_x_shadow_confirm.partial.json'
X_MODELS = ['X-QSER-K1-ZARC-W', 'X-QSER-K2-ZARC-W']


def _f(x):
    try:
        v = float(x)
        return v if (v == v and abs(v) != float('inf')) else None
    except (TypeError, ValueError):
        return None


def _fit_summ(r, g):
    rel = {k: _f(v) for k, v in (r.get('rel_se') or {}).items()}
    rel_ok = [v for v in rel.values() if v is not None]
    params = {k: _f(v) for k, v in (r.get('params') or {}).items()
              if isinstance(v, (int, float))}
    return dict(
        rwp_w=_f(r.get('rwp_w')), bic=_f(r.get('bic')),
        frac_best=_f(r.get('frac_best')), skipped=bool(r.get('skipped')),
        hard=list((g or {}).get('hard') or []),
        warn=list((g or {}).get('warn') or []),
        max_corr=_f(r.get('max_corr')), q_bound=bool(r.get('q_bound')),
        rel_se_max=(max(rel_ok) if rel_ok else None), params=params)


def _worker(task):
    kind, rid, f, zre, zim = task
    try:
        for p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app')):
            if p not in sys.path:
                sys.path.insert(0, p)
        import numpy as np
        import fit_engine as fe
        import fit_route as fr
        import fit_decide as fd
        import fit_cache as fc
        from fit_models import _fallback_for
        fc.reset()
        f = np.asarray(f, float)
        zre = np.asarray(zre, float)
        zim = np.asarray(zim, float)
        # 与 fit_spectrum 同口径：先按频率升序排序，再算 rs_hf/门控/窗口证据
        o = np.argsort(f)
        f, zre, zim = f[o], zre[o], zim[o]
        z = zre + 1j * zim
        sel, why, flags, ft = fr.route_models(f, z)
        pool, b1, b2 = fr.escalation_batches(sel, ft=ft)
        pool_x, b1x, b2x = fr.escalation_batches(list(sel) + X_MODELS, ft=ft)
        f_peak = float(f[np.argmax(-z.imag)])
        fb = _fallback_for(pool)

        t0 = time.time()
        res = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
        t_base = time.time() - t0
        dec = res.get('dec') or {}
        ch0 = res.get('chosen')
        rt0 = dec.get('route') or {}
        fits0 = res.get('fits') or {}

        dec_r = fd.decide(fits0, z, f_peak=f_peak, fallback=fb, f=f,
                          allow_extrapolate=False, style='bmdrt')
        st_r = fd.result_state(dec_r, f=f, z=z)
        recon_ok = (dec_r.get('chosen') == ch0
                    and st_r.get('state') == dec.get('state'))

        t1 = time.time()
        resx = fe.fit_spectrum(f, zre, zim, models=X_MODELS, auto=True,
                               seed_basis=pool_x)
        t_x = time.time() - t1
        gx = (resx.get('dec') or {}).get('gates') or {}
        xfits = {}
        for m in X_MODELS:
            xfits[m] = _fit_summ((resx.get('fits') or {}).get(m) or {},
                                 gx.get(m) or {})

        fits_all = dict(fits0)
        fits_all.update(resx.get('fits') or {})
        dec_a = fd.decide(fits_all, z, f_peak=f_peak, fallback=fb, f=f,
                          allow_extrapolate=False, style='bmdrt')
        st_a = fd.result_state(dec_a, f=f, z=z)
        ch_a = dec_a.get('chosen')
        ga = (dec_a.get('gates') or {}).get(ch_a) or {}

        # 窗口独立证据（只读）
        try:
            wev = fd.window_evidence_from_data(f, z)
        except Exception:
            wev = None

        def _info(ch, st, decx):
            ft = ((fits_all if decx is dec_a else fits0).get(ch) or {})
            return dict(chosen=ch, state=st.get('state'),
                        state_note=st.get('state_note'),
                        surrogate=st.get('surrogate'),
                        x_window_risk=st.get('x_window_risk'),
                        admissible=list(st.get('admissible') or []),
                        equivalent=list(st.get('equivalent') or []),
                        rwp_w_chosen=_f(ft.get('rwp_w')),
                        bic_chosen=_f(ft.get('bic')),
                        frac_best_chosen=_f(ft.get('frac_best')))

        b0 = _info(ch0, dec, dec)
        a1 = _info(ch_a, st_a, dec_a)
        a1['dbic_vs_base'] = (a1['bic_chosen'] - b0['bic_chosen']
                              if (a1['bic_chosen'] is not None
                                  and b0['bic_chosen'] is not None) else None)
        a1['frac_best_chosen'] = _f(ga.get('frac_best'))
        return rid, dict(
            kind=kind, rid=rid, secs=dict(base=round(t_base, 1),
                                          x=round(t_x, 1)),
            route=dict(early_stop=bool(rt0.get('early_stop')),
                       search_scope=rt0.get('search_scope'),
                       search_complete=rt0.get('search_complete'),
                       selected_from=rt0.get('selected_from'),
                       pool_n=len(pool), pool_x_n=len(pool_x),
                       b1_n=len(b1x), b2_n=len(b2x),
                       x_in_b1=[m for m in X_MODELS if m in set(b1x)],
                       x_in_b2=[m for m in X_MODELS if m in set(b2x)],
                       early_stop_blocks_x=bool(rt0.get('early_stop'))),
            recon_ok=bool(recon_ok),
            baseline=b0,
            x_fits=xfits,
            combined=a1,
            changed=dict(
                chosen=(ch_a != ch0),
                state=(a1['state'] != b0['state']),
                equivalent_added=[m for m in a1['equivalent']
                                  if m not in set(b0['equivalent'])],
                admissible_added=[m for m in a1['admissible']
                                  if m not in set(b0['admissible'])],
            ),
            window_evidence=wev,
        )
    except Exception:
        return rid, dict(kind=kind, rid=rid, error=traceback.format_exc()[-1500:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=5)
    a = ap.parse_args()
    scr = json.loads(SCREEN.read_text(encoding='utf-8'))['results']
    base = json.loads(BASE.read_text(encoding='utf-8'))['results']
    ids = [rid for rid, v in scr.items()
           if ((v.get('screen') or {}).get('x_near_6')
               or (v.get('screen') or {}).get('x_beats_chosen'))]
    ids.sort()
    sys.path.insert(0, str(ROOT / 'research' / 'tools'))
    import q_bound_ab_eval as qbe
    rows = {t[1]: t for t in qbe._rows('all')}
    tasks = [rows[r] for r in ids]
    out = {}
    if PARTIAL.exists():
        try:
            out = json.loads(PARTIAL.read_text(encoding='utf-8'))
        except Exception:
            out = {}
    todo = [t for t in tasks if t[1] not in out]
    print(f'confirm rows={len(ids)} done={len(out)} todo={len(todo)}', flush=True)
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(_worker, t) for t in todo]
        for i, fu in enumerate(as_completed(futs), 1):
            rid, rec = fu.result()
            out[rid] = rec
            print(f'  {i}/{len(futs)} {rid} {time.time()-t0:.0f}s', flush=True)
            PARTIAL.write_text(json.dumps(out, ensure_ascii=False), encoding='utf-8')
    # 标注与 track2_eval 基线一致性
    for rid, rec in out.items():
        if rec.get('error'):
            continue
        b = base.get(rid) or {}
        bl = rec['baseline']
        rec['matches_track2'] = bool(
            bl['chosen'] == b.get('chosen') and bl['state'] == b.get('state')
            and bl['bic_chosen'] is not None and b.get('bic_chosen') is not None
            and abs(bl['bic_chosen'] - b['bic_chosen']) < 0.01)
    OUT.write_text(json.dumps(dict(
        meta=dict(generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                  n=len(out), x_models=X_MODELS,
                  screen=str(SCREEN.relative_to(ROOT)),
                  baseline=str(BASE.relative_to(ROOT)),
                  script='p0_x_shadow_confirm.py'),
        results=out), ensure_ascii=False, indent=1), encoding='utf-8')
    try:
        PARTIAL.unlink()
    except Exception:
        pass
    print('wrote', OUT, 'n', len(out), 'errors',
          [r for r, v in out.items() if v.get('error')], flush=True)
    for rid in sorted(out):
        v = out[rid]
        if v.get('error'):
            print('ERR', rid, v['error'][-200:])
            continue
        print(f"{rid:42s} recon={v['recon_ok']} match={v.get('matches_track2')} "
              f"{v['baseline']['chosen']}({v['baseline']['state']}) -> "
              f"{v['combined']['chosen']}({v['combined']['state']}) "
              f"dbic={v['combined']['dbic_vs_base']} "
              f"early_stop={v['route']['early_stop']}")


if __name__ == '__main__':
    main()

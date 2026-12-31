#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""task 6 测量：生产拟合耗时分布 / 起点收益 / 剪枝命中率（MoO3 14 条谱）。

在不改生产代码的前提下，于子进程里包一层 `fit_core.fit_one` 记录每次真实
拟合的 wall 时间、起点数、逐起点 cost 序列；分别跑：
  - AUTO  ：models=['AUTO']（当前生产指纹路由路径）
  - V     ：models=['V']（V 族 18 模型，含 C4/BIC 前瞻剪枝）
然后对 V 路径被剪枝跳过的候选做「补拟」：按单谱固定拓扑走生产门控，检查
它们事后是否会击败当时的 winner 或过门。

产物：research/synth_bank/p9_measure_moo3.json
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

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'research' / 'tools'), str(ROOT / 'app' / 'panel'),
                str(ROOT / 'app')]
BANK = ROOT / 'research' / 'synth_bank'
OUT = BANK / 'p9_measure_moo3.json'


def _load_all():
    import moo3_d4_boundary as mb
    return mb.load_spectra()


def _cat_skip(reason):
    s = str(reason or '')
    if 'C4' in s:
        return 'C4_collinear'
    if '前瞻' in s or 'BIC' in s:
        return 'bic_lookahead'
    return 'other'


def _worker(tag, modes=('AUTO', 'V')):
    # 测量要真实计算耗时：关闭磁盘缓存（父进程已设，这里再保险一次）
    os.environ['BMDRT_FIT_CACHE_DIR'] = ''
    import fit_core
    import fit_engine as fe
    rec = dict(tag=tag, ok=False)
    try:
        sp = _load_all()[tag]
        f = np.asarray(sp['f'], float)
        z = np.asarray(sp['zre'], float) - 1j * np.asarray(sp['nzim'], float)
        # --- 包 fit_core.fit_one 记录逐次真实拟合 ---
        orig = fit_core.fit_one

        def _timed(calls, w, zz, model, *a, **kw):
            t0 = time.perf_counter()
            out = orig(w, zz, model, *a, **kw)
            dt = time.perf_counter() - t0
            costs = out.get('all_starts_cost')
            opt = out.get('opt') or {}
            calls.append(dict(
                model=str(model), secs=round(dt, 4),
                n_plan=int(opt.get('n_starts_planned') or 0),
                n_run=(len(costs) if costs is not None else None),
                n_struct=int(opt.get('n_struct') or 0),
                frac_best=(float(out['frac_best'])
                           if isinstance(out.get('frac_best'), (int, float))
                           and np.isfinite(out['frac_best']) else None),
                rss_w=float(out.get('rss_w')),
                converged=bool(opt.get('converged')),
                status=opt.get('status'),
                n_unconv=int(opt.get('n_unconv') or 0),
                seed=kw.get('seed'),
                costs=([float(c) for c in np.asarray(costs, float)]
                       if costs is not None else [])))
            return out

        try:
            for mode in tuple(modes):
                calls = []

                def timed(w, zz, model, *a, _c=calls, **kw):
                    return _timed(_c, w, zz, model, *a, **kw)

                fit_core.fit_one = timed
                t0 = time.perf_counter()
                out = fe.fit_spectrum(f, z.real, z.imag, models=[mode],
                                      auto=True)
                wall = time.perf_counter() - t0
                dec = out.get('dec') or {}
                cm = out.get('chosen')
                wp = out.get('winner')
                fits = out.get('fits') or {}
                skipped = [dict(model=m, reason=str(r.get('skip_reason') or ''),
                                cat=_cat_skip(r.get('skip_reason')))
                           for m, r in fits.items() if r.get('skipped')]
                rec[mode] = dict(
                    wall_s=round(wall, 3),
                    chosen=cm, state=dec.get('state'), winner=wp,
                    fit_counts=out.get('fit_counts'),
                    chosen_bic=(float(fits[cm]['bic'])
                                if cm in fits else None),
                    chosen_rwp_w=(float(fits[cm]['rwp_w'])
                                  if cm in fits else None),
                    winner_bic=(float(fits[wp]['bic'])
                                if wp in fits else None),
                    n_fits=len(fits),
                    skipped=skipped,
                    calls=calls)
        finally:
            fit_core.fit_one = orig
        # --- V 路径剪枝补拟：被跳过的候选事后会不会赢 ---
        refits = []
        try:
            import joint_fit as jf
            wbic = (rec.get('V') or {}).get('winner_bic')
            cbic = (rec.get('V') or {}).get('chosen_bic')
            for sk in ((rec.get('V') or {}).get('skipped') or []):
                m = sk['model']
                r = jf.fit_topology_one(f, z, m, sid=tag, n_starts=None)
                refits.append(dict(
                    model=m, cat=sk['cat'], reason=sk['reason'][:160],
                    ok=bool(r.get('ok')), passed=bool(r.get('passed')),
                    bic=r.get('bic'), rwp_w=r.get('rwp_w'),
                    hard=list(r.get('hard') or [])[:3],
                    beats_winner=(bool(r.get('bic') is not None
                                       and wbic is not None
                                       and r['bic'] < wbic - 1e-9)),
                    beats_chosen=bool(bool(r.get('passed'))
                                      and r.get('bic') is not None
                                      and cbic is not None
                                      and r['bic'] < cbic - 1e-9)))
        except Exception:
            refits.append(dict(error=traceback.format_exc()[-400:]))
        if 'V' in tuple(modes):
            rec['V']['skipped_refit'] = refits
        rec['ok'] = True
    except Exception:
        rec['error'] = traceback.format_exc()[-800:]
    return rec


def _aggregate(recs):
    agg = {'AUTO': {}, 'V': {}}
    all_calls = []
    for mode in ('AUTO', 'V'):
        calls = [c for r in recs for c in ((r.get(mode) or {}).get('calls') or [])]
        for c in calls:
            c['mode'] = mode
        all_calls.extend(calls)
        by_model = {}
        for c in calls:
            e = by_model.setdefault(c['model'], dict(
                n=0, secs=0.0, rss=[], frac=[]))
            e['n'] += 1
            e['secs'] += float(c['secs'])
            if c.get('rss_w') is not None:
                e['rss'].append(float(c['rss_w']))
            if c.get('frac_best') is not None:
                e['frac'].append(float(c['frac_best']))
        tot = sum(e['secs'] for e in by_model.values()) or 1.0
        for m, e in by_model.items():
            e['secs'] = round(e['secs'], 2)
            e['share_pct'] = round(100.0 * e['secs'] / tot, 1)
            e['mean_s'] = round(e['secs'] / max(e['n'], 1), 3)
            e['frac_mean'] = (round(float(np.mean(e['frac'])), 3)
                              if e['frac'] else None)
            e.pop('rss', None)
            e.pop('frac', None)
        agg[mode] = dict(
            n_calls=len(calls),
            secs=round(sum(c['secs'] for c in calls), 2),
            by_model=dict(sorted(by_model.items(),
                                 key=lambda kv: -kv[1]['secs'])),
            fit_counts={k: sum(int((r.get(mode) or {}).get('fit_counts', {}).get(k) or 0)
                               if isinstance((r.get(mode) or {}).get('fit_counts'), dict)
                               else 0 for r in recs)
                        for k in ('actual', 'cache', 'reuse', 'skipped')},
            skipped_cats={},
        )
        for r in recs:
            for sk in (r.get(mode) or {}).get('skipped') or []:
                cc = agg[mode]['skipped_cats']
                cc[sk['cat']] = cc.get(sk['cat'], 0) + 1

    # 起点收益（逐次真实拟合，按 mode 分）
    def _yield(calls):
        rows = []
        for c in calls:
            costs = [x for x in (c.get('costs') or []) if np.isfinite(x)]
            if len(costs) < 2:
                continue
            best = min(costs)
            tol = max(abs(best) * 1e-6, 1e-30)
            tol1 = max(abs(best) * 0.01, 1e-30)
            run = np.minimum.accumulate(np.asarray(costs, float))
            k_final = int(np.argmax(run <= best + tol)) + 1
            k_1p = int(np.argmax(run <= best + tol1)) + 1
            rows.append(dict(model=c['model'], n_plan=int(c.get('n_plan') or 0),
                             n_run=int(len(costs)), k_final=k_final,
                             k_1p=k_1p,
                             frac_best=c.get('frac_best'),
                             family=('P' if c['model'].startswith('P-') else
                                     'V' if c['model'].startswith('V-K') else
                                     'X' if c['model'].startswith('X-') else
                                     'N' if c['model'].startswith('N-') else 'T')))
        out = dict(n=len(rows))
        if not rows:
            return out
        kf = np.array([r['k_final'] for r in rows], float)
        kp = np.array([r['k_1p'] for r in rows], float)
        nr = np.array([r['n_run'] for r in rows], float)
        fb = np.array([r['frac_best'] for r in rows
                       if r['frac_best'] is not None], float)
        out.update(
            k_final_median=float(np.median(kf)),
            k_final_p90=float(np.percentile(kf, 90)),
            k_1pct_median=float(np.median(kp)),
            k_1pct_p90=float(np.percentile(kp, 90)),
            reached_by_4=round(float(np.mean(kf <= 4)), 3),
            reached_by_8=round(float(np.mean(kf <= 8)), 3),
            mean_n_run=round(float(np.mean(nr)), 2),
            mean_k_final=round(float(np.mean(kf)), 2),
            frac_best_mean=(round(float(np.mean(fb)), 3) if fb.size else None),
            frac_best_lt05=round(float(np.mean(fb < 0.5)), 3) if fb.size else None,
        )
        by_fam = {}
        for fam in sorted({r['family'] for r in rows}):
            sub = [r for r in rows if r['family'] == fam]
            sf = np.array([r['k_final'] for r in sub], float)
            sn = np.array([r['n_run'] for r in sub], float)
            sfb = [r['frac_best'] for r in sub if r['frac_best'] is not None]
            by_fam[fam] = dict(
                n=len(sub), k_final_median=float(np.median(sf)),
                reached_by_4=round(float(np.mean(sf <= 4)), 3),
                mean_n_run=round(float(np.mean(sn)), 2),
                frac_best_mean=(round(float(np.mean(sfb)), 3)
                                if sfb else None))
        out['by_family'] = by_fam
        return out

    agg['start_yield'] = {m: _yield([c for c in all_calls if c['mode'] == m])
                          for m in ('AUTO', 'V')}
    # 剪枝命中
    refits = [x for r in recs for x in ((r.get('V') or {}).get('skipped_refit') or [])]
    good = [x for x in refits if x.get('ok')]
    agg['pruning'] = dict(
        skipped_total=len(refits),
        refit_ok=len(good),
        refit_beats_winner=sum(1 for x in good if x.get('beats_winner')),
        refit_beats_chosen=sum(1 for x in good if x.get('beats_chosen')),
        refit_passed_gate=sum(1 for x in good if x.get('passed')),
        by_model=[(x.get('model'), x.get('cat'), x.get('bic'), x.get('rwp_w'),
                   x.get('passed'), x.get('beats_winner'))
                  for x in good],
    )
    return agg


def main(argv=None):
    workers = 6
    if argv:
        for i, a in enumerate(argv):
            if a == '--workers' and i + 1 < len(argv):
                workers = max(1, int(argv[i + 1]))
    os.environ['BMDRT_FIT_CACHE_DIR'] = ''
    os.environ.setdefault('OMP_NUM_THREADS', '1')
    os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')
    os.environ.setdefault('MKL_NUM_THREADS', '1')
    tags = sorted(_load_all().keys())
    t0 = time.time()
    recs = []
    with ProcessPoolExecutor(max_workers=workers) as ex:
        for i, r in enumerate(ex.map(_worker, tags)):
            recs.append(r)
            print(f'  [{i+1}/{len(tags)}] {r["tag"]} ok={r.get("ok")} '
                  f'err={str(r.get("error") or "")[:120]}', flush=True)
    wall = time.time() - t0
    try:
        import build_info
        build = build_info.BUILD_ID
    except Exception:
        build = 'unknown'
    data = dict(meta=dict(generated='2026-12-30', build=build, workers=workers,
                          wall_s=round(wall, 1), tags=tags),
                summary=_aggregate(recs), results=recs)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    print(f'WROTE {OUT} wall={wall:.1f}s', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

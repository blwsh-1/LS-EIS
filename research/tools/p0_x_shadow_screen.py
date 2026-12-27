# -*- coding: utf-8 -*-
"""P0 Shadow 预筛：对 track2_eval 中实际扩到二档的 128 条谱，
分别单独拟合 X-QSER-K1-ZARC-W / X-QSER-K2-ZARC-W（Stage A 已同步 Q 下界），
与当前 chosen 的 Rwp/BIC 对比，筛出可能改变判决的候选行。

只读：不改生产代码/判据/默认池/既有快照。
用法：
  python research/tools/p0_x_shadow_screen.py --workers 5
输出：research/synth_bank/p0_x_shadow_screen.json（含 partial 断点）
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
BASE = BANK / 'track2_eval.json'
OUT = BANK / 'p0_x_shadow_screen.json'
PARTIAL = BANK / 'p0_x_shadow_screen.partial.json'
X_MODELS = ['X-QSER-K1-ZARC-W', 'X-QSER-K2-ZARC-W']


def _f(x):
    try:
        v = float(x)
        return v if (v == v and abs(v) != float('inf')) else None
    except (TypeError, ValueError):
        return None


def _load_tasks():
    sys.path[:0] = [str(ROOT / 'research' / 'tools')]
    import q_bound_ab_eval as qbe
    rows = qbe._rows('all')
    base = json.loads(BASE.read_text(encoding='utf-8'))['results']
    esc = {rid for rid, v in base.items()
           if (v.get('route') or {}).get('escalated')}
    tasks = [t for t in rows if t[1] in esc]
    return tasks, base


def _worker(task):
    kind, rid, f, zre, zim = task
    try:
        for p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app')):
            if p not in sys.path:
                sys.path.insert(0, p)
        import numpy as np
        import fit_engine as fe
        import fit_route as fr
        import fit_cache as fc
        fc.reset()
        f = np.asarray(f, float)
        zre = np.asarray(zre, float)
        zim = np.asarray(zim, float)
        z = zre + 1j * zim
        o = np.argsort(f)
        sel, why, flags, ft = fr.route_models(f[o], z[o])
        pool, b1, b2 = fr.escalation_batches(sel, ft=ft)
        pool_x, b1x, b2x = fr.escalation_batches(list(sel) + X_MODELS, ft=ft)
        t0 = time.time()
        res = fe.fit_spectrum(f, zre, zim, models=X_MODELS, auto=True,
                              seed_basis=pool_x)
        secs = time.time() - t0
        dec = res.get('dec') or {}
        gates = dec.get('gates') if isinstance(dec.get('gates'), dict) else {}
        fits = res.get('fits') or {}
        xinfo = {}
        for m in X_MODELS:
            r = fits.get(m) or {}
            g = gates.get(m) or {}
            rel = {}
            for kk, vv in (r.get('rel_se') or {}).items():
                rel[kk] = _f(vv)
            rel_ok = [v for v in rel.values() if v is not None]
            xinfo[m] = dict(
                rwp_w=_f(r.get('rwp_w')), rwp=_f(r.get('rwp')),
                bic=_f(r.get('bic')), frac_best=_f(r.get('frac_best')),
                skipped=bool(r.get('skipped')),
                skip_reason=(str(r.get('skip_reason'))[:100]
                             if r.get('skip_reason') else None),
                hard=list(g.get('hard') or []),
                warn=list(g.get('warn') or []),
                max_corr=_f(r.get('max_corr')),
                q_bound=bool(r.get('q_bound')),
                rel_se=rel,
                rel_se_max=(max(rel_ok) if rel_ok else None),
                params={kk: _f(vv) for kk, vv in (r.get('params') or {}).items()
                        if isinstance(vv, (int, float))},
                error=(str(r.get('error'))[:120] if r.get('error') else None),
                in_b1=m in set(b1x), in_b2=m in set(b2x),
            )
        return rid, dict(
            kind=kind, rid=rid, secs=round(secs, 2),
            pool_n_base=len(pool), pool_n_x=len(pool_x),
            b1_has_x=[m for m in X_MODELS if m in set(b1x)],
            b2_has_x=[m for m in X_MODELS if m in set(b2x)],
            x=xinfo,
        )
    except Exception:
        return rid, dict(kind=kind, rid=rid, error=traceback.format_exc()[-1500:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=5)
    ap.add_argument('--fresh', action='store_true')
    a = ap.parse_args()
    tasks, base = _load_tasks()
    out = {}
    if not a.fresh and PARTIAL.exists():
        try:
            out = json.loads(PARTIAL.read_text(encoding='utf-8'))
        except Exception:
            out = {}
    todo = [t for t in tasks if t[1] not in out]
    print(f'total escalated={len(tasks)} done={len(out)} todo={len(todo)}',
          flush=True)
    t0 = time.time()
    failed = []
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(_worker, t) for t in todo]
        for i, fu in enumerate(as_completed(futs), 1):
            rid, rec = fu.result()
            if rec.get('error'):
                failed.append(rid)
            out[rid] = rec
            if i % 10 == 0 or i == len(futs):
                PARTIAL.write_text(json.dumps(out, ensure_ascii=False),
                                   encoding='utf-8')
                print(f'  {i}/{len(futs)} {time.time()-t0:.0f}s fail={len(failed)}',
                      flush=True)
    # 与基线 chosen 合并做预筛标记
    marked = {}
    for rid, rec in out.items():
        if rec.get('error'):
            marked[rid] = rec
            continue
        b = base.get(rid) or {}
        bc = b.get('bic_chosen')
        br = b.get('rwp_w_chosen')
        xs = rec.get('x') or {}
        ok_x = {}
        for m, x in xs.items():
            adm = (not x.get('skipped')) and (not x.get('hard')) and x.get('bic') is not None
            ok_x[m] = dict(admissible=adm, bic=x.get('bic'),
                           dbic=(x.get('bic') - bc if (adm and bc is not None)
                                 and x.get('bic') is not None else None))
        admissible_any = any(v['admissible'] for v in ok_x.values())
        best = None
        for m, v in ok_x.items():
            if v['admissible'] and v['bic'] is not None:
                if best is None or v['bic'] < best[1]:
                    best = (m, v['bic'])
        rec2 = dict(rec)
        rec2['baseline'] = dict(chosen=b.get('chosen'), state=b.get('state'),
                                bic=bc, rwp=br,
                                early_stop=bool((b.get('route') or {}).get('early_stop')),
                                kind=b.get('kind'))
        rec2['screen'] = dict(
            admissible_any=admissible_any,
            best_x=(best[0] if best else None),
            best_x_bic=(best[1] if best else None),
            dbic_vs_chosen=(best[1] - bc if (best and bc is not None) else None),
            x_beats_chosen=bool(best and bc is not None and best[1] < bc),
            x_near_6=bool(best and bc is not None and (best[1] - bc) < 6.0),
        )
        marked[rid] = rec2
    OUT.write_text(json.dumps(dict(
        meta=dict(generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                  n=len(marked), x_models=X_MODELS,
                  baseline=str(BASE.relative_to(ROOT)),
                  script='p0_x_shadow_screen.py'),
        results=marked), ensure_ascii=False, indent=1), encoding='utf-8')
    try:
        PARTIAL.unlink()
    except Exception:
        pass
    # 摘要
    n = len([v for v in marked.values() if not v.get('error')])
    adm = [rid for rid, v in marked.items()
           if (v.get('screen') or {}).get('admissible_any')]
    beats = [rid for rid, v in marked.items()
             if (v.get('screen') or {}).get('x_beats_chosen')]
    near = [rid for rid, v in marked.items()
            if (v.get('screen') or {}).get('x_near_6')]
    from collections import Counter
    print(f'wrote {OUT} n={n} errors={len(failed)} x_admissible_rows={len(adm)} '
          f'x_beats_chosen={len(beats)} x_within_6={len(near)}')
    print('admissible by kind', Counter(marked[r]['kind'] for r in adm))
    print('beats by kind', Counter(marked[r]['kind'] for r in beats))
    for rid in sorted(beats):
        v = marked[rid]
        s = v['screen']
        print('  BEAT', rid, v['kind'], v['baseline']['chosen'],
              v['baseline']['state'], 'bic', round(v['baseline']['bic'], 2),
              'rwp', v['baseline']['rwp'], '->', s['best_x'],
              'bic', round(s['best_x_bic'], 2), 'dbic', round(s['dbic_vs_chosen'], 2))


if __name__ == '__main__':
    main()

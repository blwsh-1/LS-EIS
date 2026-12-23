# -*- coding: utf-8 -*-
"""Stage D6 池评估补充：仅把 W 型弧内扩散加入合并池（X-*-K*-ZARC-W，12 个）。

与 staged_d6_pool_rc_x_union.py 同口径（14 条 MoO3、seed_basis=原 AUTO 池），
只把 X 子集换为 12 条 W-only（PALL/QSER/RSER × K1–4），验证用户问题：
「仅加入 K-ZARC-W 这种的弧内扩散、不加 Ws/Wo」会怎样。
"""
from __future__ import annotations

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
EVAL = BANK / 'staged_d6_pool_rc_x_eval.json'
OUT = BANK / 'staged_d6_pool_rc_x_union_w.json'
PARTIAL = BANK / 'staged_d6_pool_rc_x_union_w.partial.json'
sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]

MOO3_TAGS = ([f'MoO3-OER-{v}V' for v in ('0.7', '0.8', '0.9', '1.0', '1.1', '1.2', '1.3')]
             + [f'MoO3-环氧化-{v}' for v in ('0.7V', '0.8V', '0.9V', '1V', '1.1V', '1.2V', '1.3V')])


def _worker(task):
    tag, f, zre, zim, extra, base_pool = task
    try:
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
        import numpy as np
        import fit_engine as fe
        import fit_cache as fc
        import staged_d6_pool_rc_x_eval as ev
        fc.reset()
        f = np.asarray(f, float); zre = np.asarray(zre, float)
        zim = np.asarray(zim, float)
        models = list(dict.fromkeys(list(base_pool) + list(extra)))
        t0 = time.time()
        res = fe.fit_spectrum(f, zre, zim, models=models, auto=True,
                              seed_basis=list(base_pool))
        secs = time.time() - t0
        fits = res.get('fits') or {}
        dec = res.get('dec') or {}
        gates = dec.get('gates') if isinstance(dec.get('gates'), dict) else {}
        return tag, dict(
            tag=tag, secs=round(secs, 3), n_models=len(models), extra=list(extra),
            chosen=res.get('chosen'), state=dec.get('state'),
            fits=ev._summ_fits(fits, gates),
            dec=ev._dec_summ(res, fits, models),
        )
    except Exception:
        return tag, dict(tag=tag, error=traceback.format_exc()[-1200:])


def main():
    import fit_models as fm
    import staged_d6_pool_rc_x_eval as evmod
    ev = json.loads(EVAL.read_text(encoding='utf-8'))['results']
    specs = evmod.load_specs()
    tags = [t for t in MOO3_TAGS if t in specs]
    w_only = [m for m in fm.FAMILY_MODELS['X'] if m.endswith('-W')
              and not m.endswith('-Ws') and not m.endswith('-Wo')]
    print('W-only X', len(w_only), w_only, flush=True)
    done = {}
    if PARTIAL.exists():
        try:
            done = json.loads(PARTIAL.read_text(encoding='utf-8')).get('results') or {}
        except Exception:
            done = {}
    tasks = []
    for tag in tags:
        if tag in done:
            continue
        base = ev.get(f'auto|{tag}') or {}
        base_pool = sorted((base.get('fits') or {}).keys())
        f, zre, zim = specs[tag]
        tasks.append((tag, f.tolist() if hasattr(f, 'tolist') else f,
                      zre.tolist() if hasattr(zre, 'tolist') else zre,
                      zim.tolist() if hasattr(zim, 'tolist') else zim,
                      w_only, base_pool))
    print('todo', len(tasks), 'done', len(done), flush=True)
    t0 = time.time()
    results = dict(done)
    if tasks:
        with ProcessPoolExecutor(max_workers=8) as ex:
            futs = [ex.submit(_worker, t) for t in tasks]
            for i, fu in enumerate(as_completed(futs), 1):
                tag, rec = fu.result()
                results[tag] = rec
                PARTIAL.write_text(json.dumps(dict(results=results),
                                              ensure_ascii=False),
                                   encoding='utf-8')
                print('  %d/%d %.0fs %s %.1fs chosen=%s state=%s' % (
                    i, len(tasks), time.time() - t0, tag,
                    rec.get('secs', -1), rec.get('chosen'), rec.get('state')),
                    flush=True)
    OUT.write_text(json.dumps(dict(
        meta=dict(script='staged_d6_pool_rc_x_union_w.py',
                  xsub='W-only 12', extra=w_only,
                  note='AUTO 已跑池 + X-W 12 合并池；14 MoO3；seed_basis=原池'),
        results=results), ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', OUT, 'n', len(results), 'wall', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

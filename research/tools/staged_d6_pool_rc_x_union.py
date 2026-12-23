# -*- coding: utf-8 -*-
"""Stage D6 池评估：合并池确认（AUTO 生产池 + X 族 36 模型），仅 14 条 MoO3 真实谱。

目的：验证「若把 X 弧内扩散加入 real 候选池，生产判决/状态/Rwp 会怎么变」。
只读：不改生产代码/基线。seed_basis 固定为原 AUTO 已跑池，尽量保持基线模型
的随机起点不变，隔离 X 加入的影响。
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
OUT = BANK / 'staged_d6_pool_rc_x_union.json'
PARTIAL = BANK / 'staged_d6_pool_rc_x_union.partial.json'
sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]

MOO3_TAGS = ([f'MoO3-OER-{v}V' for v in ('0.7', '0.8', '0.9', '1.0', '1.1', '1.2', '1.3')]
             + [f'MoO3-环氧化-{v}' for v in ('0.7V', '0.8V', '0.9V', '1V', '1.1V', '1.2V', '1.3V')])


def _worker(task):
    tag, f, zre, zim, pool, base_pool = task
    try:
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
        import numpy as np
        import fit_engine as fe
        import fit_cache as fc
        import fit_models as fm
        import staged_d6_pool_rc_x_eval as ev
        fc.reset()
        f = np.asarray(f, float); zre = np.asarray(zre, float)
        zim = np.asarray(zim, float)
        models = list(dict.fromkeys(list(pool) + list(fm.FAMILY_MODELS['X'])))
        t0 = time.time()
        res = fe.fit_spectrum(f, zre, zim, models=models, auto=True,
                              seed_basis=list(base_pool))
        secs = time.time() - t0
        fits = res.get('fits') or {}
        dec = res.get('dec') or {}
        gates = dec.get('gates') if isinstance(dec.get('gates'), dict) else {}
        rec = dict(
            tag=tag, secs=round(secs, 3), n_models=len(models),
            pool=models, base_pool=list(base_pool),
            chosen=res.get('chosen'), state=dec.get('state'),
            fits=ev._summ_fits(fits, gates),
            dec=ev._dec_summ(res, fits, models),
        )
        return tag, rec
    except Exception:
        return tag, dict(tag=tag, error=traceback.format_exc()[-1200:])


def main():
    ev = json.loads(EVAL.read_text(encoding='utf-8'))['results']
    sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                    str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import staged_d6_pool_rc_x_eval as evmod
    specs = evmod.load_specs()
    partial = PARTIAL
    done = {}
    if partial.exists():
        try:
            done = json.loads(partial.read_text(encoding='utf-8')).get('results') or {}
        except Exception:
            done = {}
    tasks = []
    for tag in MOO3_TAGS:
        if tag in done:
            continue
        base = ev.get(f'auto|{tag}') or {}
        base_pool = sorted((base.get('fits') or {}).keys())
        if not base_pool:
            print('skip no base', tag)
            continue
        f, zre, zim = specs[tag]
        tasks.append((tag, f.tolist() if hasattr(f, 'tolist') else f,
                      zre.tolist() if hasattr(zre, 'tolist') else zre,
                      zim.tolist() if hasattr(zim, 'tolist') else zim,
                      list(base_pool), base_pool))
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
        meta=dict(script='staged_d6_pool_rc_x_union.py',
                  note='AUTO 已跑池 + X 36 合并池；14 MoO3；seed_basis=原池',
                  generated=time.strftime('%Y-%m-%d %H:%M:%S')),
        results=results), ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', OUT, 'n', len(results), 'wall', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""反事实：四条 MoO3 谱在 AUTO 池中补入 V-K2-ZARC-W（X-K2 的同构 V 对照）后重判。

只读研究（不改生产池/快照）。背景：X 接入前，四条谱的指纹路由池里都没有
V-K2-ZARC-W；聚焦拟合显示它在 OER-0.7 与 X-QSER-K2-ZARC-W 几乎相同
（rwp 2.018 vs 2.016），在 epox-0.8 优于 X-K1（1.718 vs 1.947）。
用 models=['AUTO','V-K2-ZARC-W'] 让生产 AUTO 多跑这一个候选，看 chosen/state
是否仍归 X。

输出：research/synth_bank/moo3_vx_counterfactual.json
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
OUT = BANK / 'moo3_vx_counterfactual.json'
FOUR = ['MoO3-OER-0.7V', 'MoO3-环氧化-0.7V', 'MoO3-环氧化-0.8V', 'MoO3-环氧化-1V']
ADD = 'V-K2-ZARC-W'


def _f(x, nd=6):
    try:
        v = float(x)
        return round(v, nd) if v == v and abs(v) != float('inf') else None
    except (TypeError, ValueError):
        return None


def _worker(task):
    rid, f, zre, zim = task
    try:
        for p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app')):
            if p not in sys.path:
                sys.path.insert(0, p)
        import numpy as np
        import fit_engine as fe
        import fit_cache as fc
        fc.reset()
        f = np.asarray(f, float); zre = np.asarray(zre, float); zim = np.asarray(zim, float)
        t0 = time.time()
        res = fe.fit_spectrum(f, zre, zim, models=['AUTO', ADD], auto=True)
        dec = res.get('dec') or {}
        fits = res.get('fits') or {}
        gates = dec.get('gates') or {}
        ch = res.get('chosen')
        rows = {}
        for m in ('V-K1-ZARC-W', 'V-K2-ZARC-W', 'X-QSER-K1-ZARC-W', 'X-QSER-K2-ZARC-W', ch):
            if not m or m not in fits:
                continue
            d = fits[m] or {}
            g = gates.get(m) or {}
            rows[m] = dict(rwp_w=_f(d.get('rwp_w', d.get('rwp'))), bic=_f(d.get('bic'), 4),
                           frac_best=_f(d.get('frac_best'), 4),
                           hard=list(g.get('hard') or []), warn=list(g.get('warn') or [])[:4],
                           params={k: _f(v) for k, v in (d.get('params') or {}).items()
                                   if isinstance(v, (int, float))})
        adm = list(dec.get('admissible') or [])
        return rid, dict(
            chosen=ch, state=dec.get('state'), state_note=str(dec.get('state_note') or '')[:400],
            rwp_w_chosen=_f((fits.get(ch) or {}).get('rwp_w')),
            bic_chosen=_f((fits.get(ch) or {}).get('bic'), 4),
            admissible=adm, equivalent=list(dec.get('equivalent') or []),
            x_state_cap=list(dec.get('x_state_cap') or []),
            selected_from=(dec.get('route') or {}).get('selected_from'),
            n_fits=len(fits),
            v_k2w_admissible=(ADD in adm),
            rows=rows, secs=round(time.time() - t0, 1),
        )
    except Exception:
        return rid, dict(error=traceback.format_exc()[-1500:])


def main():
    sys.path[:0] = [str(ROOT / 'research' / 'tools'), str(ROOT / 'app' / 'panel'),
                    str(ROOT / 'app')]
    import staged_d6_auto_real_shadow as sh
    specs = {s['tag']: s for s in sh.load_specs()}
    tasks = [(k, list(map(float, specs[k]['f'])), list(map(float, specs[k]['zre'])),
              list(map(float, specs[k]['zim']))) for k in FOUR]
    t0 = time.time()
    out = {}
    with ProcessPoolExecutor(max_workers=4) as ex:
        for fu in as_completed([ex.submit(_worker, t) for t in tasks]):
            rid, rec = fu.result()
            out[rid] = rec
            print(rid, rec.get('chosen'), rec.get('state'), 'err' if rec.get('error') else '',
                  flush=True)
    OUT.write_text(json.dumps(dict(meta=dict(script='moo3_vx_counterfactual.py',
                                             added=ADD,
                                             wall_secs=round(time.time() - t0, 1)),
                                   results=out), ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', OUT, 'wall', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""Stage A/B 影子验证（2026-12-27 复核意见）：四条 MoO3 谱三路对照。

三路以下列环境变量区隔（全部默认关闭，不改生产默认行为）：
  A   = BMDRT_POOL_PARITY=1          （V-K2-ZARC-W 与 X-K2 同入 batch2）
  B   = BMDRT_WINDOW_GATE_SHADOW=1   （X 特殊弧走统一窗口证据/尾部外推门）
  AB  = 两者同时开启
基线 = research/synth_bank/x_integrated_eval.json（生产默认，无影子开关）

输出：research/synth_bank/stage_ab_shadow_four.json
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
OUT = BANK / 'stage_ab_shadow_four.json'
FOUR = ['MoO3-OER-0.7V', 'MoO3-环氧化-0.7V', 'MoO3-环氧化-0.8V', 'MoO3-环氧化-1V']
ARMS = {
    'A': {'BMDRT_POOL_PARITY': '1'},
    'B': {'BMDRT_WINDOW_GATE_SHADOW': '1'},
    'AB': {'BMDRT_POOL_PARITY': '1', 'BMDRT_WINDOW_GATE_SHADOW': '1'},
}


def _f(x, nd=6):
    try:
        v = float(x)
        return round(v, nd) if v == v and abs(v) != float('inf') else None
    except (TypeError, ValueError):
        return None


def _worker(task):
    arm, env, rid, f, zre, zim = task
    try:
        for k in ('BMDRT_POOL_PARITY', 'BMDRT_WINDOW_GATE_SHADOW'):
            os.environ.pop(k, None)
        os.environ.update(env)
        for p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app')):
            if p not in sys.path:
                sys.path.insert(0, p)
        import numpy as np
        import fit_engine as fe
        import fit_cache as fc
        fc.reset()
        f = np.asarray(f, float)
        zre = np.asarray(zre, float)
        zim = np.asarray(zim, float)
        t0 = time.time()
        res = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
        dec = res.get('dec') or {}
        fits = res.get('fits') or {}
        gates = dec.get('gates') or {}
        rt = dec.get('route') or {}
        ch = res.get('chosen')
        focus = {}
        for m in ('V-K1-ZARC-W', 'V-K2-ZARC-W',
                  'X-QSER-K1-ZARC-W', 'X-QSER-K2-ZARC-W'):
            if m not in fits:
                continue
            d = fits[m] or {}
            g = gates.get(m) or {}
            focus[m] = dict(
                rwp_w=_f(d.get('rwp_w', d.get('rwp'))),
                bic=_f(d.get('bic'), 4),
                frac_best=_f(d.get('frac_best'), 4),
                hard=list(g.get('hard') or []),
                warn=list(g.get('warn') or [])[:5],
                candidate_window=g.get('candidate_window'),
                params={k: _f(v) for k, v in (d.get('params') or {}).items()
                        if isinstance(v, (int, float))},
            )
        return (arm, rid), dict(
            chosen=ch, state=dec.get('state'),
            state_note=str(dec.get('state_note') or '')[:400],
            rwp_w_chosen=_f((fits.get(ch) or {}).get('rwp_w')),
            bic_chosen=_f((fits.get(ch) or {}).get('bic'), 4),
            admissible=list(dec.get('admissible') or []),
            equivalent=list(dec.get('equivalent') or []),
            x_state_cap=list(dec.get('x_state_cap') or []),
            x_window_risk=dec.get('x_window_risk'),
            diagnostics=dec.get('diagnostics'),
            route={k: rt.get(k) for k in (
                'escalated', 'early_stop', 'search_complete', 'selected_from',
                'actual_fits', 'esc_pool_n', 'unrun_models')},
            n_fits=len(fits), vx_in_pool=sorted(
                m for m in fits if m.startswith(('V-', 'X-'))),
            focus=focus, secs=round(time.time() - t0, 1),
        )
    except Exception:
        return (arm, rid), dict(error=traceback.format_exc()[-1500:])


def main():
    sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                    str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import staged_d6_auto_real_shadow as sh
    specs = {s['tag']: s for s in sh.load_specs()}
    tasks = []
    for arm, env in ARMS.items():
        for rid in FOUR:
            s = specs[rid]
            tasks.append((arm, env, rid, list(map(float, s['f'])),
                          list(map(float, s['zre'])), list(map(float, s['zim']))))
    base = json.loads((BANK / 'x_integrated_eval.json').read_text(
        encoding='utf-8'))['results']
    t0 = time.time()
    out = {arm: {} for arm in ARMS}
    with ProcessPoolExecutor(max_workers=4) as ex:
        for fu in as_completed([ex.submit(_worker, t) for t in tasks]):
            (arm, rid), rec = fu.result()
            out[arm][rid] = rec
            print(arm, rid, rec.get('chosen'), rec.get('state'),
                  'ERR' if rec.get('error') else '', flush=True)
    diff = {}
    for rid in FOUR:
        b = base[rid]
        row = dict(baseline=dict(chosen=b.get('chosen'), state=b.get('state'),
                                 rwp_w_chosen=b.get('rwp_w_chosen'),
                                 x_state_cap=b.get('x_state_cap')))
        for arm in ARMS:
            r = out[arm][rid]
            row[arm] = dict(chosen=r.get('chosen'), state=r.get('state'),
                            rwp_w_chosen=r.get('rwp_w_chosen'),
                            x_state_cap=r.get('x_state_cap'),
                            changed=(r.get('chosen') != b.get('chosen')
                                     or r.get('state') != b.get('state')))
        diff[rid] = row
    meta = dict(script='stage_ab_shadow_eval.py',
                arms=ARMS, baseline='x_integrated_eval.json',
                wall_secs=round(time.time() - t0, 1))
    OUT.write_text(json.dumps(dict(meta=meta, arms=out, diff=diff),
                              ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', OUT, 'wall', meta['wall_secs'])


if __name__ == '__main__':
    main()

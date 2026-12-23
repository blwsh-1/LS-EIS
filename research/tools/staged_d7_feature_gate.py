# -*- coding: utf-8 -*-
"""Stage D7 感抗特征门离线 shadow：BMDRT_FEATURE_GATE=1 vs 基线（关）。

特征门（fit_route.py，实验默认关）：数据无可观测感抗特征（回环带 / 低频 Im>0 /
串联 L 折半判据——Bode 高频相位>8° 或最高3点 Im>0 过半）时，二档池剔除含 L 的
P 拓扑（L_TOPOLOGY_P 9 个）；其余池、阈值、判选逻辑一律不动。

语料：45 条真实谱（旧 23 + 新 real_eis 子集 22）+ gaps20 + synth140，共 205 条。
每条跑 models=['AUTO']（门开），与以下基线逐条对比：
  · 45 真实：research/synth_bank/staged_d6_slowtau_shadow.json（auto 块）
  · gaps20：research/reports/_slowtau_gaps20.json
  · synth140：research/reports/_slowtau_synth140.json

输出：research/synth_bank/staged_d7_feature_gate.json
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
OUT = BANK / 'staged_d7_feature_gate.json'
PART = BANK / 'staged_d7_feature_gate.partial.json'


def _load_tasks():
    sys.path[:0] = [str(ROOT / 'research' / 'tools'), str(ROOT / 'app' / 'panel'),
                    str(ROOT / 'app')]
    import numpy as np
    import route_prod_eval as rpe
    import staged_d6_auto_real_shadow as sh

    tasks = []
    for s in sh.load_specs():
        tasks.append(('real45', s['tag'], s['corpus'], list(map(float, s['f'])),
                      list(map(float, s['zre'])), list(map(float, s['zim']))))
    for rid, f, zre, zim in rpe._gap_rows():
        tasks.append(('gaps20', rid, 'gaps20', list(map(float, f)),
                      list(map(float, zre)), list(map(float, zim))))
    for rid, f, zre, zim in rpe._synth_rows():
        tasks.append(('synth140', rid, 'synth140', list(map(float, f)),
                      list(map(float, zre)), list(map(float, zim))))
    return tasks


def _worker(task):
    corpus, tag, sub, f, zre, zim = task
    try:
        os.environ['BMDRT_FEATURE_GATE'] = '1'
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
        import numpy as np
        import fit_engine as fe
        import fit_cache as fc
        import fit_route as fr

        f = np.asarray(f, float)
        zre = np.asarray(zre, float)
        zim = np.asarray(zim, float)
        z = zre + 1j * zim
        ft = fr.extract_features(f, z)
        gated_in = fr.inductive_evidence(ft)
        fc.reset()
        t0 = time.time()
        res = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
        secs = time.time() - t0
        dec = res.get('dec') or {}
        rt = dec.get('route') or {}
        ch = res.get('chosen')
        fits = res.get('fits') or {}
        fch = fits.get(ch) or {}
        return tag, dict(
            corpus=corpus, sub=sub, tag=tag,
            chosen=ch, state=dec.get('state'),
            rwp_w_chosen=(round(float(fch['rwp_w']), 4)
                          if fch.get('rwp_w') is not None else None),
            bic_chosen=(round(float(fch['bic']), 2)
                        if fch.get('bic') is not None else None),
            admissible=list(dec.get('admissible') or []),
            state_note=str(dec.get('state_note') or '')[:300],
            pool_n=len(rt.get('pool') or []),
            inductive_evidence=gated_in,
            ft=dict(hf_phase=ft.get('hf_phase'), loop_amp=ft.get('loop_amp'),
                    loop_pts=ft.get('loop_pts'),
                    lf_im_frac=ft.get('lf_im_frac'),
                    top3_im_pos=ft.get('top3_im_pos'),
                    n_peaks=ft.get('n_peaks')),
            secs=round(secs, 2),
            error=None,
        )
    except Exception:
        return tag, dict(corpus=corpus, sub=sub, tag=tag,
                         error=traceback.format_exc()[-800:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--fresh', action='store_true')
    a = ap.parse_args()
    tasks = _load_tasks()
    done = {}
    if not a.fresh:
        for p in (OUT, PART):
            if p.exists():
                try:
                    done.update(json.loads(p.read_text(encoding='utf-8')).get('results') or {})
                except Exception:
                    pass
    todo = [t for t in tasks if t[1] not in done]
    print('tasks', len(tasks), 'done', len(done), 'todo', len(todo), flush=True)
    t0 = time.time()
    results = dict(done)
    if todo:
        with ProcessPoolExecutor(max_workers=a.workers) as ex:
            futs = [ex.submit(_worker, t) for t in todo]
            for i, fu in enumerate(as_completed(futs), 1):
                tag, rec = fu.result()
                results[tag] = rec
                if i % 5 == 0 or i == len(futs):
                    PART.write_text(json.dumps(
                        dict(meta=dict(n=len(results)), results=results),
                        ensure_ascii=False), encoding='utf-8')
                    print('  %d/%d  %.0fs' % (i, len(todo), time.time() - t0),
                          flush=True)
    OUT.write_text(json.dumps(dict(meta=dict(
        script='staged_d7_feature_gate.py',
        generated=time.strftime('%Y-%m-%d %H:%M:%S'), n=len(results),
        wall_secs=round(time.time() - t0, 1)), results=results),
        ensure_ascii=False), encoding='utf-8')
    print('wrote', OUT, 'n', len(results), 'wall', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

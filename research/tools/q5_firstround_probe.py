# -*- coding: utf-8 -*-
"""Q5 首轮决策消融（2027-01-01）：q5_v1（新）vs p9_v1（旧）在 140 合成谱上。

每条谱只跑「指纹首轮」池（route_models → fit_spectrum(models=sel, seed_basis=二档池)），
同一结果分别交给 BMDRT_STOP_Q5=0（旧判据）与 =1（新判据）的 need_escalate，
比较扩池决策与理由；不跑二档（省时，只量首轮层的决策变化）。

用法：
    runtime\\python.exe research\\tools\\q5_firstround_probe.py --workers 6
输出：research/synth_bank/q5_firstround_probe.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / 'app' / 'panel', ROOT / 'app', ROOT / 'research' / 'tools'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

BANK = ROOT / 'research' / 'synth_bank'
SYNTH = BANK / 'synth_140_20261220.jsonl'
OUT = BANK / 'q5_firstround_probe.json'


def work(task):
    rid, f, zre, zim, circuit = task
    os.environ['BMDRT_FIT_CACHE_DIR'] = ''
    for k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
        os.environ.setdefault(k, '1')
    os.environ.setdefault('BMDRT_SEED_MODE', 'model')
    for _p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
               str(ROOT / 'research' / 'tools')):
        if _p not in sys.path:
            sys.path.insert(0, _p)
    import numpy as np
    import fit_engine as fe
    import fit_route as fr

    fa = np.asarray(f, float)
    zre_a = np.asarray(zre, float)
    zim_a = np.asarray(zim, float)
    t0 = time.perf_counter()
    sel, why, flags, ft = fr.route_models(fa, zre_a + 1j * zim_a)
    try:
        sb0 = fr.escalation_batches(sel, ft=ft)[0]
    except Exception:
        sb0 = None
    res = fe.fit_spectrum(fa, zre_a, zim_a, models=sel, seed_basis=sb0)
    wall = round(time.perf_counter() - t0, 2)
    out = dict(id=rid, circuit=circuit, sel=list(sel), first_n=len(sel),
               chosen=res.get('chosen'),
               state=(res.get('dec') or {}).get('state'),
               noise=ft.get('noise_est'),
               rwp=((res.get('fits') or {}).get(res.get('chosen')) or {}
                    ).get('rwp_w'),
               wall_s=wall)
    dec = res.get('dec') or {}
    out['state'] = dec.get('state')
    # 同一结果切两次开关判旧/新
    old = os.environ.get('BMDRT_STOP_Q5')
    try:
        os.environ['BMDRT_STOP_Q5'] = '0'
        e0, w0, m0 = fr.need_escalate(res, ft, flags=flags)
        os.environ['BMDRT_STOP_Q5'] = '1'
        e1, w1, m1 = fr.need_escalate(res, ft, flags=flags)
    finally:
        if old is None:
            os.environ.pop('BMDRT_STOP_Q5', None)
        else:
            os.environ['BMDRT_STOP_Q5'] = old
    out.update(old_esc=bool(e0), old_why=w0, old_tag=m0.get('why'),
               new_esc=bool(e1), new_why=w1, new_tag=m1.get('why'),
               thr=m1.get('thr'), frac_best=m1.get('frac_best'),
               implied=m1.get('structures_implied'),
               missing=m1.get('structures_missing'),
               low_noise=m1.get('low_noise'))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--out', default=str(OUT))
    args = ap.parse_args(argv)
    rows = [json.loads(l) for l in open(SYNTH, encoding='utf-8') if l.strip()]
    tasks = [(r['id'], r['f'], r['zre'], r['zim'], r['circuit'])
             for r in rows]
    out = {}
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(work, t) for t in tasks]
        for fu in as_completed(futs):
            r = fu.result()
            out[r['id']] = r
            print('%-20s %-10s st=%s rwp=%.3f ne=%.3f esc %s->%s %s'
                  % (r['id'], r['circuit'], r['state'],
                     r['rwp'] if r['rwp'] is not None else -1,
                     r['noise'] if r['noise'] is not None else -1,
                     r['old_esc'], r['new_esc'], r['new_tag']), flush=True)
    rows_o = list(out.values())
    n = len(rows_o)
    new_only = [r for r in rows_o if r['new_esc'] and not r['old_esc']]
    old_only = [r for r in rows_o if r['old_esc'] and not r['new_esc']]
    summ = dict(
        n=n,
        old_esc=sum(1 for r in rows_o if r['old_esc']),
        new_esc=sum(1 for r in rows_o if r['new_esc']),
        new_only=len(new_only), old_only=len(old_only),
        new_only_ids=[r['id'] for r in new_only],
        new_only_tags=dict(Counter(r['new_tag'] for r in new_only)),
        new_only_circuits=dict(Counter(r['circuit'] for r in new_only)),
        old_esc_circuits=dict(Counter(r['circuit'] for r in rows_o
                                      if r['old_esc'])),
        new_only_wall_sum=round(sum(r['wall_s'] for r in new_only), 1),
        wall_sum_all=round(sum(r['wall_s'] for r in rows_o), 1),
    )
    res = dict(meta=dict(generated='2027-01-01',
                         script='research/tools/q5_firstround_probe.py',
                         workers=args.workers, elapsed_s=round(time.time() - t0, 1)),
               summary=summ, results=out)
    Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=1),
                              encoding='utf-8')
    print('WALL', round(time.time() - t0, 1))
    print(json.dumps(summ, ensure_ascii=False, indent=1))
    print('->', args.out)


if __name__ == '__main__':
    main()

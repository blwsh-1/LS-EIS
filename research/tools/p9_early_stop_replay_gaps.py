# -*- coding: utf-8 -*-
"""缺口 20 条：对「批一后早停」样本做早停安全重放（Stage B）。

与 p9_early_stop_replay 同口径（首轮/批一/seed_basis/prefit/哨兵全走生产
路径，只把「批一后停」换成「继续跑到整池」）。数据来自
gap_circuits_probe.CASES（20 条唯一缺口）。

用法：
    python research/tools/p9_early_stop_replay_gaps.py --workers 7
输出：research/synth_bank/p9_early_stop_verify_gaps_stageb.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
                str(ROOT / 'research' / 'tools')]


def _worker(task):
    tid, f, zre, zim = task
    try:
        import numpy as np
        import fit_route as fr
        from fit_pipeline import fit_spectrum
        f = np.asarray(f, float)
        zre = np.asarray(zre, float)
        zim = np.asarray(zim, float)
        z = zre + 1j * zim
        o = np.argsort(f)
        sel, why, flags, ft = fr.route_models(f[o], z[o])
        pool, b1, b2 = fr.escalation_batches(sel, ft=ft)
        r0 = fit_spectrum(f, zre, zim, models=sel, seed_basis=pool)
        esc, ewhy, emeta = fr.need_escalate(r0, ft)
        if not esc:
            return tid, dict(id=tid, note='not escalated')
        rb1 = fit_spectrum(f, zre, zim, models=b1, prefit=r0['fits'],
                           seed_basis=pool)
        sent = tuple(m for m in fr.SENTINEL_MODELS if m in set(pool))
        ok, fail, sm = fr.early_stop_check(
            rb1, ft, first=dict(state=emeta.get('state'),
                                chosen=r0['chosen'], rwp=emeta.get('rwp')),
            first_pool=sel, sentinels=sent)
        if not ok:
            return tid, dict(id=tid, note='not early-stopped', why=fail)
        rf = fit_spectrum(f, zre, zim, models=pool, prefit=rb1['fits'],
                          seed_basis=pool)
        dec_b1 = rb1.get('dec') or {}
        dec_f = rf.get('dec') or {}
        ch1, chf = rb1.get('chosen'), rf.get('chosen')
        rwp1 = (rb1['fits'].get(ch1) or {}).get('rwp_w')
        rwpf = (rf['fits'].get(chf) or {}).get('rwp_w')
        gates = dec_f.get('gates') or {}
        rows = []
        for m in b2:
            d = rf['fits'].get(m) or {}
            g = gates.get(m) if isinstance(gates.get(m), dict) else {}
            rows.append(dict(
                model=m,
                rwp_w=(round(float(d['rwp_w']), 4)
                       if d.get('rwp_w') is not None else None),
                bic=(round(float(d['bic']), 2)
                     if d.get('bic') is not None else None),
                hard=list(g.get('hard') or []),
                skipped=bool(d.get('skipped'))))
        return tid, dict(
            id=tid, note='early-stopped',
            b1_state=dec_b1.get('state'), b1_chosen=ch1,
            b1_rwp=round(float(rwp1), 4) if rwp1 is not None else None,
            full_state=dec_f.get('state'), full_chosen=chf,
            full_rwp=round(float(rwpf), 4) if rwpf is not None else None,
            chosen_changed=(ch1 != chf),
            state_changed=(dec_b1.get('state') != dec_f.get('state')),
            rwp_gain=((round(1 - rwp1 / rwpf, 4))
                      if (rwp1 and rwpf) else None),
            batch2=rows)
    except Exception:
        return tid, dict(id=tid, error=traceback.format_exc()[-500:])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--archive', default=str(
        ROOT / 'research' / 'synth_bank' / 'route_auto_gaps20_p9_stageb.json'))
    ap.add_argument('--out', default=str(
        ROOT / 'research' / 'synth_bank'
        / 'p9_early_stop_verify_gaps_stageb.json'))
    a = ap.parse_args(argv)
    import numpy as np
    import gap_circuits_probe as gcp
    arc = json.loads(Path(a.archive).read_text('utf-8'))
    es = {k for k, v in arc.items() if (v.get('route') or {}).get('early_stop')}
    tasks = []
    for i, (key, cid, spec, desc, params) in enumerate(gcp.CASES):
        if cid not in es:
            continue
        md, pn, f, zc, zn = gcp.synth(spec, params, gcp.SEED0 + i)
        tasks.append((cid, np.asarray(f, float).tolist(),
                      np.asarray(zn.real, float).tolist(),
                      np.asarray(zn.imag, float).tolist()))
    print('gap early-stop samples', len(tasks), flush=True)
    out = {}
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(_worker, t) for t in tasks]
        for i, fu in enumerate(as_completed(futs), 1):
            tid, r = fu.result()
            out[tid] = r
            print(f'  {i}/{len(futs)} {tid} {r.get("note")} '
                  f'{time.time()-t0:.0f}s', flush=True)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1),
                           encoding='utf-8')
    done = {k: v for k, v in out.items() if v.get('note') == 'early-stopped'}
    ch = [k for k, v in done.items() if v['chosen_changed']]
    st = [k for k, v in done.items() if v['state_changed']]
    g05 = [(k, v['rwp_gain']) for k, v in done.items()
           if v.get('rwp_gain') is not None and v['rwp_gain'] > 0.05]
    g10 = [(k, v['rwp_gain']) for k, v in done.items()
           if v.get('rwp_gain') is not None and v['rwp_gain'] > 0.10]
    print('replayed', len(done), 'chosen_changed', ch, 'state_changed', st,
          'gain>5%', g05, 'gain>10%', g10)
    print('wrote', a.out, 'wall', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

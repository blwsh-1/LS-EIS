# -*- coding: utf-8 -*-
"""早停安全性重放（P9 交付审查用）：对 140 条里所有「批一后早停」的样本，
用同一 policy/同 seed 再跑一遍批二（整池），看早停是否丢了竞争拓扑。

与「和旧基线比」不同，这里**只换早停这一个变量**：首轮、批一、seed_basis、
prefit 全部走生产代码路径，唯一差异是「批一后停」还是「继续跑到整池」。
判定：
  - chosen 是否改变
  - state 是否改变（A→B 表示批二里有 BIC 等价候选）
  - rwp 是否改善 >5% / >10%
  - 批二里是否有与 chosen |ΔBIC|<6 的可采纳候选（等价集合保护）
  - 批二里是否有 rwp 优于 chosen 的可采纳候选

用法：
    python research/tools/p9_early_stop_replay.py --workers 4
输出：research/synth_bank/p9_early_stop_verify.json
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
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]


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
        esc, ewhy, emeta = fr.need_escalate(
            dict(dec={}, fits={}, chosen=None, f=f, z=z), ft)  # placeholder
        pool, b1, b2 = fr.escalation_batches(sel, ft=ft)
        # 首轮（Stage B：与生产 fit_spectrum_auto 同口径，seed_basis=整池）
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
            return tid, dict(id=tid, note='not early-stopped')
        # 重放批二（整池；批一/首轮走 prefit，不重算）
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
            batch2=rows,
        )
    except Exception:
        return tid, dict(id=tid, error=traceback.format_exc()[-500:])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--out', default=str(ROOT / 'research' / 'synth_bank'
                                         / 'p9_early_stop_verify.json'))
    ap.add_argument('--archive', default=str(
        ROOT / 'research' / 'synth_bank' / 'route_auto_synth140_p9.json'),
        help='从该归档里取「早停样本」集合来重放（Stage B 用 _stageb 归档）')
    a = ap.parse_args(argv)
    rows = [json.loads(l) for l in (
        ROOT / 'research' / 'synth_bank' / 'synth_140_20261220.jsonl')
        .read_text(encoding='utf-8').splitlines() if l.strip()]
    p9 = json.loads(Path(a.archive).read_text('utf-8'))
    es = [k for k, v in p9.items() if (v['route'] or {}).get('early_stop')]
    tasks = [(r['id'], r['f'], r['zre'], r['zim']) for r in rows
             if r['id'] in set(es)]
    print('early-stop samples', len(tasks), flush=True)
    out = {}
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(_worker, t) for t in tasks]
        for i, fu in enumerate(as_completed(futs), 1):
            tid, r = fu.result()
            out[tid] = r
            if i % 5 == 0 or i == len(futs):
                print(f'  {i}/{len(futs)} {time.time()-t0:.0f}s', flush=True)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1),
                           encoding='utf-8')
    done = {k: v for k, v in out.items() if v.get('note') == 'early-stopped'}
    ch = [k for k, v in done.items() if v['chosen_changed']]
    st = [k for k, v in done.items() if v['state_changed']]
    g10 = [k for k, v in done.items()
           if v.get('rwp_gain') is not None and v['rwp_gain'] > 0.10]
    g05 = [k for k, v in done.items()
           if v.get('rwp_gain') is not None and v['rwp_gain'] > 0.05]
    print('replayed', len(done), 'chosen_changed', ch,
          'state_changed', st, 'gain>5%', g05, 'gain>10%', g10)
    print('wrote', a.out, 'wall', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""Q8：review_required 硬门复核实测探针（ON vs OFF 配对，记录复核明细）。

用途：
  · synth_diff：从两份 synth140 JSON 找 chosen/state/rwp 发生变化的谱，对它们跑
    Q8 ON / OFF 配对，抓回 dec.gate_review 明细；
  · real：对真实谱集（real22 + moo3，去重）跑 Q8 ON / OFF 配对；
  · ids：指定谱 ID 列表（逗号分隔，按 synth 库查）。

输出：research/synth_bank/gate_review_probe_{tag}.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
           str(ROOT / 'research' / 'tools')):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _brief_gr(gr):
    gr = gr or {}
    return dict(
        policy=gr.get('policy'),
        best_fit=gr.get('best_fit'),
        best_admissible=gr.get('best_admissible'),
        chosen=gr.get('chosen'),
        review_candidate=gr.get('review_candidate'),
        n_reviewed=gr.get('n_reviewed'),
        n_rescued=gr.get('n_rescued'),
        wall_s=gr.get('wall_s'),
        candidates=[dict(
            model=c.get('model'), outcome=c.get('outcome'),
            triggers=c.get('triggers'),
            dbic_gain=c.get('dbic_gain'), rwp_gain_pct=c.get('rwp_gain_pct'),
            n_starts=c.get('n_starts'), cache_hit=c.get('cache_hit'),
            wall_s=c.get('wall_s'),
            before=c.get('before'),
            after_bic=(c.get('after') or {}).get('bic'),
            after_rwp=(c.get('after') or {}).get('rwp_w'),
            after_hard=(c.get('after') or {}).get('hard'),
            after_frac_best=(c.get('after') or {}).get('frac_best'),
            after_rel_se=(c.get('after') or {}).get('rel_se'),
        ) for c in (gr.get('candidates') or [])],
    )


def work(task):
    tag, mode, f, zre, zim = task
    sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import numpy as np
    import fit_engine as fe
    if mode == 'off':
        os.environ['BMDRT_GATE_REVIEW'] = '0'
    else:
        os.environ.pop('BMDRT_GATE_REVIEW', None)
    t0 = time.time()
    res = fe.fit_spectrum(np.asarray(f, float), np.asarray(zre, float),
                          np.asarray(zim, float), models=['AUTO'], auto=True)
    wall = round(time.time() - t0, 2)
    dec = res.get('dec') or {}
    ch = res.get('chosen')
    fit = (res.get('fits') or {}).get(ch) or {}
    return tag, mode, dict(
        chosen=ch, state=dec.get('state'),
        bic=(round(float(fit['bic']), 3)
             if fit.get('bic') is not None else None),
        rwp_w=fit.get('rwp_w'),
        wall_s=wall,
        reason=dec.get('reason'),
        gate_review=(_brief_gr(dec.get('gate_review')) if mode == 'on' else None),
    )


def _load_real():
    import real_eis_subset as rs
    import moo3_d4_boundary as mb
    items = {}
    for r in rs.load_subset():
        items['real22:' + r['tag']] = (r['f'], r['zre'], r['zim'])
    S = mb.load_spectra()
    for k, sp in S.items():
        # 与 sched_eval._load_moo3 一致：z = zre - 1j*nzim → zim = -nzim
        items['moo3:' + k] = (sp['f'], sp['zre'], -sp['nzim'])
    return items


def summarize(rows):
    n_on_reviewed = sum(1 for r in rows.values()
                        if ((r.get('on') or {}).get('gate_review') or {}).get('n_reviewed'))
    n_rescued_any = sum(1 for r in rows.values()
                        if ((r.get('on') or {}).get('gate_review') or {}).get('n_rescued'))
    changed = [k for k, r in rows.items()
               if (r.get('on') or {}).get('chosen') != (r.get('off') or {}).get('chosen')
               or (r.get('on') or {}).get('state') != (r.get('off') or {}).get('state')]
    outcomes = {}
    review_wall_sum = 0.0
    n_cache_hit_reviews = 0
    n_review_fits = 0
    for r in rows.values():
        gr = (r.get('on') or {}).get('gate_review') or {}
        for c in gr.get('candidates') or []:
            outcomes[c['outcome']] = outcomes.get(c['outcome'], 0) + 1
            review_wall_sum += float(c.get('wall_s') or 0.0)
            n_review_fits += 1
            if c.get('cache_hit'):
                n_cache_hit_reviews += 1
    return dict(
        n=len(rows), n_spectra_reviewed=n_on_reviewed,
        n_spectra_rescued=n_rescued_any,
        n_changed_on_vs_off=len(changed), changed_ids=sorted(changed),
        outcomes=outcomes,
        review_wall_s_sum=round(review_wall_sum, 1),
        n_review_candidates=n_review_fits,
        n_review_cache_hits=n_cache_hit_reviews,
        mean_review_s_per_reviewed_spectrum=(
            round(review_wall_sum / max(n_on_reviewed, 1), 2)),
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dataset', default='real', choices=['real', 'synth_diff', 'ids'])
    ap.add_argument('--base', default=str(ROOT / 'research' / 'synth_bank' / 'route_auto_synth140_20270101_q5.json'))
    ap.add_argument('--cur', default=str(ROOT / 'research' / 'synth_bank' / 'route_auto_synth140_20270101_q8.json'))
    ap.add_argument('--ids', default='')
    ap.add_argument('--tag', default='real')
    ap.add_argument('--workers', type=int, default=6)
    args = ap.parse_args()

    if args.dataset == 'real':
        items = _load_real()
    else:
        bank = {json.loads(l)['id']: json.loads(l)
                for l in open(ROOT / 'research' / 'synth_bank' / 'synth_140_20261220.jsonl',
                              encoding='utf-8') if l.strip()}
        if args.dataset == 'ids':
            wanted = [x.strip() for x in args.ids.split(',') if x.strip()]
        else:
            b = json.load(open(args.base, encoding='utf-8'))
            c = json.load(open(args.cur, encoding='utf-8'))
            b = b.get('results') or b
            c = c.get('results') or c
            wanted = sorted(k for k in c if k in b and (
                c[k].get('chosen') != b[k].get('chosen')
                or c[k].get('state') != b[k].get('state')
                or abs((c[k].get('rwp_w_chosen') or 0) - (b[k].get('rwp_w_chosen') or 0)) > 1e-4))
        items = {k: (bank[k]['f'], bank[k]['zre'], bank[k]['zim']) for k in wanted}

    tasks = [(k, m, v[0], v[1], v[2]) for k, v in items.items() for m in ('on', 'off')]
    out = dict(meta=dict(dataset=args.dataset, tag=args.tag, n_items=len(items),
                         started=time.strftime('%Y-%m-%d %H:%M:%S')),
               rows={}, summary={})
    out_path = ROOT / 'research' / 'synth_bank' / f'gate_review_probe_{args.tag}.json'
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(work, t) for t in tasks]
        done = 0
        for fu in as_completed(futs):
            tag, mode, rec = fu.result()
            out['rows'].setdefault(tag, {})[mode] = rec
            done += 1
            if done % 10 == 0 or done == len(tasks):
                out['summary'] = summarize(out['rows'])
                out['meta']['elapsed_s'] = round(time.time() - t0, 1)
                out_path.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                                    encoding='utf-8')
                print(f'[{done}/{len(tasks)}] {tag} {mode} -> {rec["chosen"]} {rec["state"]}',
                      flush=True)
    out['summary'] = summarize(out['rows'])
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(out['summary'], ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""R/Rs 贴上界硬门（6ba966b）对 AUTO_REAL（D6 v0）45 条真实谱的复核。

背景：AUTO_REAL 与 AUTO 共用 fit_decide.decide；硬门落地后只在 AUTO 路径做过
205 条普查与 50 条受影响谱验证，45 条真实谱（real22 + MoO3-OER-0.7V +
real_eis_new 22）的 AUTO_REAL 输出尚未复核。本脚本只读重跑生产
`fit_spectrum(models=['AUTO_REAL'])`，逐条对比基线
`staged_d6_auto_real_shadow.json`（12-23 22:28 生成，45/45 chosen+state 与 AUTO 一致）。

输出：research/synth_bank/auto_real_gate_recheck.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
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
BASE = BANK / 'staged_d6_auto_real_shadow.json'
OUT = BANK / 'auto_real_gate_recheck.json'
PART = BANK / 'auto_real_gate_recheck.partial.json'

_RHI_RE = re.compile(r'^(R\d+|Rs) 贴上界')


def _r(v, nd=4):
    try:
        x = float(v)
        return round(x, nd) if x == x and abs(x) != float('inf') else None
    except (TypeError, ValueError):
        return None


def _worker(task):
    tag, f, zre, zim = task
    t0 = time.time()
    try:
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
        import numpy as np
        import fit_engine as fe
        import fit_cache as fc
        f = np.asarray(f, float)
        zre = np.asarray(zre, float)
        zim = np.asarray(zim, float)
        fc.reset()
        t1 = time.time()
        res = fe.fit_spectrum(f, zre, zim, models=['AUTO_REAL'], auto=True)
        secs = time.time() - t1
        dec = res.get('dec') or {}
        fits = res.get('fits') or {}
        ch = res.get('chosen')
        ft = fits.get(ch) or {}
        adm = list(dec.get('admissible') or [])
        adm_set = set(adm)
        gates = dec.get('gates') or {}
        rhi_hard = []
        residual = []
        for m in fits:
            g = gates.get(m) or {}
            hard = list(g.get('hard') or [])
            for h in hard:
                if _RHI_RE.match(str(h)):
                    rhi_hard.append([m, str(h)])
                    if m in adm_set:
                        residual.append([m, str(h)])
        chosen_hard = list((gates.get(ch) or {}).get('hard') or []) if ch else []
        return tag, dict(
            tag=tag,
            chosen=ch,
            state=dec.get('state'),
            state_note=str(dec.get('state_note') or '')[:300],
            rwp_w_chosen=_r(ft.get('rwp_w')),
            bic_chosen=_r(ft.get('bic'), 2),
            admissible=adm,
            equivalent=list(dec.get('equivalent') or []),
            chosen_hard=chosen_hard,
            n_fits=len(fits),
            rhi_hard=sorted(set(map(tuple, rhi_hard))),
            residual_rhi_admissible=residual,
            secs=round(secs, 2),
            wall=round(time.time() - t0, 2),
        )
    except Exception:
        return tag, dict(tag=tag, error=traceback.format_exc()[-900:],
                         wall=round(time.time() - t0, 2))


def compare(base_results, results):
    out = dict(changed_chosen=[], changed_state=[], changed_admissible=[],
               rwp_changed=[], residual_rhi=[], errors=[],
               unchanged_count=0)
    for tag, rec in sorted(results.items()):
        if rec.get('error'):
            out['errors'].append(tag)
            continue
        b = (base_results.get(tag) or {}).get('auto_real') or {}
        if not b:
            out['errors'].append(tag + ':no_baseline')
            continue
        if rec['chosen'] != b.get('chosen') or rec['state'] != b.get('state'):
            out['changed_chosen' if rec['chosen'] != b.get('chosen') else 'changed_state'].append(dict(
                tag=tag,
                base_chosen=b.get('chosen'), base_state=b.get('state'),
                base_rwp=b.get('rwp_w_chosen'),
                new_chosen=rec['chosen'], new_state=rec['state'],
                new_rwp=rec['rwp_w_chosen'],
                state_note=rec.get('state_note'),
            ))
        ba = set(b.get('admissible') or [])
        na = set(rec.get('admissible') or [])
        if ba != na:
            out['changed_admissible'].append(dict(
                tag=tag, removed=sorted(ba - na), added=sorted(na - ba)))
        if rec['rwp_w_chosen'] is not None and b.get('rwp_w_chosen') is not None:
            d = round(rec['rwp_w_chosen'] - b['rwp_w_chosen'], 6)
            if abs(d) > 1e-9:
                out['rwp_changed'].append(dict(tag=tag, base=b['rwp_w_chosen'],
                                               new=rec['rwp_w_chosen'], diff=d))
        if rec.get('residual_rhi_admissible'):
            out['residual_rhi'].append(dict(tag=tag, residual=rec['residual_rhi_admissible']))
        if rec['chosen'] == b.get('chosen') and rec['state'] == b.get('state') and ba == na:
            out['unchanged_count'] += 1
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=3)
    ap.add_argument('--fresh', action='store_true')
    args = ap.parse_args()
    sys.path[:0] = [str(ROOT / 'research' / 'tools')]
    import staged_d6_auto_real_shadow as shadow
    specs = shadow.load_specs()
    base = json.loads(BASE.read_text(encoding='utf-8'))['results']
    assert len(specs) == 45, len(specs)
    done = {}
    if not args.fresh and PART.exists():
        done = json.loads(PART.read_text(encoding='utf-8')).get('results') or {}
    tasks = [(s['tag'], list(map(float, s['f'])), list(map(float, s['zre'])),
              list(map(float, s['zim']))) for s in specs if s['tag'] not in done]
    print('specs', len(specs), 'done', len(done), 'todo', len(tasks),
          'workers', args.workers, flush=True)
    t0 = time.time()
    results = dict(done)
    if tasks:
        with ProcessPoolExecutor(max_workers=args.workers) as ex:
            futs = [ex.submit(_worker, t) for t in tasks]
            for i, fu in enumerate(as_completed(futs), 1):
                tag, rec = fu.result()
                results[tag] = rec
                if i % 3 == 0 or i == len(futs):
                    PART.write_text(json.dumps(dict(results=results),
                                              ensure_ascii=False), encoding='utf-8')
                    print('  %d/%d %.0fs' % (i, len(tasks), time.time() - t0), flush=True)
    cmp_ = compare(base, results)
    payload = dict(meta=dict(script='auto_real_gate_recheck.py',
                             generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                             n=len(results), wall_secs=round(time.time() - t0, 1),
                             gate_commit='6ba966b',
                             baseline=str(BASE.relative_to(ROOT)),
                             baseline_generated=json.loads(
                                 BASE.read_text(encoding='utf-8')).get('meta', {}).get('generated')),
                   comparison=cmp_, results=results)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', OUT, 'n', len(results), 'errors', len(cmp_['errors']),
          'changed_chosen', len(cmp_['changed_chosen']),
          'changed_state', len(cmp_['changed_state']),
          'changed_adm', len(cmp_['changed_admissible']),
          'residual_rhi', len(cmp_['residual_rhi']),
          'wall', round(time.time() - t0, 1), flush=True)
    for x in cmp_['changed_chosen']:
        print('  CHOSEN', x['tag'], x['base_chosen'], x['base_state'], x['base_rwp'],
              '->', x['new_chosen'], x['new_state'], x['new_rwp'], flush=True)
    for x in cmp_['changed_state']:
        print('  STATE', x['tag'], x['base_state'], '->', x['new_state'], flush=True)
    for x in cmp_['changed_admissible']:
        print('  ADM', x['tag'], 'removed', x['removed'], 'added', x['added'], flush=True)
    for x in cmp_['rwp_changed']:
        print('  RWP', x, flush=True)


if __name__ == '__main__':
    main()

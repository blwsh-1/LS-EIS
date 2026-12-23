# -*- coding: utf-8 -*-
"""Stage D2：V 族覆盖缺口定向验证（V-K2-ZARC-W / V-K1-ZARC-Ws）。

在 Stage C 冻结版本上做只读消融，不写生产代码：
  core：两个模型加入 batch1（核心竞争池）
  cond：两个模型加入 batch2（条件触发池，仅批一未早停时执行）

语料：MoO3 V 族反超 3 条 + 140 合成 + 22 真实 + 80 扩充真实。
基线：Stage C 冻结归档 route_auto_*_p9.json / route_auto_real_ext_p9_8deg.json /
      moo3_vs_auto_ab.json。

用法：python research/tools/staged_d2_v_coverage.py --workers 8
输出：research/synth_bank/staged_d2_v_coverage.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

for _k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
           'NUMEXPR_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
    os.environ.setdefault(_k, '1')

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
STATE = Path(r'C:/Users/chiyu/AppData/Local/ls_fit/workspace/state.json')
OUT = BANK / 'staged_d2_v_coverage.json'
ADD = ('V-K2-ZARC-W', 'V-K1-ZARC-Ws')
MOO3_3 = ('MoO3-OER-0.7V', 'MoO3-环氧化-0.8V', 'MoO3-环氧化-1V')


def load_specs():
    sys.path[:0] = [str(ROOT / 'research' / 'tools')]
    import new_models_regress as nmr
    import route_real_ext_eval as rre
    out = []
    rows = [json.loads(l) for l in (BANK / 'synth_140_20261220.jsonl')
            .read_text(encoding='utf-8').splitlines() if l.strip()]
    for r in rows:
        out.append(('synth140', r['id'], r['f'], r['zre'], r['zim']))
    for s in nmr.load_real22():
        out.append(('real22', s['tag'], s['f'], s['zre'], s['zim']))
    for s in rre.build_specs():
        out.append(('ext80', s['tag'], s['f'], s['zre'], s['zim']))
    sp = json.loads(STATE.read_text(encoding='utf-8'))['spectra']
    for tag in MOO3_3:
        s = sp[tag]
        out.append(('moo3_3', tag, s['f'], s['zre'], s['zim']))
    return out


def _worker(task):
    corpus, tag, f, zre, zim, variant = task
    try:
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
        import numpy as np
        import fit_engine as fe
        import fit_route as fr
        import fit_models as fm
        import fit_cache as fc
        fc.reset()
        orig = fr.escalation_batches

        def patched(extra, ft=None):
            pool, b1, b2 = orig(extra, ft)
            # 关键：保持原池顺序完全不变，仅把新增模型追加到池尾，
            # 否则 seed_basis=pool 的下标会平移，污染原有模型的 seed 与判决。
            add = [m for m in ADD if m in fm.MODELS and m not in pool]
            if variant == 'core':
                b1 = list(b1) + add
            else:
                b2 = list(b2) + add
            pool = list(pool) + add
            return pool, b1, b2

        fr.escalation_batches = patched
        t0 = time.time()
        res = fe.fit_spectrum(np.asarray(f, float), np.asarray(zre, float),
                              np.asarray(zim, float), models=['AUTO'],
                              auto=True)
        secs = time.time() - t0
        dec = res.get('dec') or {}
        ch = res.get('chosen')
        rt = dec.get('route') or {}
        fits = res.get('fits') or {}
        rtab = fits.get(ch) or {}
        gch = (dec.get('gates') or {}).get(ch) or {}
        added = {m: dict(rwp_w=(round(float(fits[m]['rwp_w']), 4)
                                if m in fits and fits[m].get('rwp_w')
                                is not None else None),
                         bic=(round(float(fits[m]['bic']), 2)
                              if m in fits and fits[m].get('bic')
                              is not None else None),
                         hard=list(((dec.get('gates') or {}).get(m) or {})
                                   .get('hard') or []))
                 for m in ADD}
        return corpus, tag, variant, dict(
            chosen=ch, state=dec.get('state'),
            rwp_w_chosen=(round(float(rtab['rwp_w']), 4)
                          if rtab.get('rwp_w') is not None else None),
            bic_chosen=(round(float(rtab['bic']), 2)
                        if rtab.get('bic') is not None else None),
            n_admissible=len(dec.get('admissible') or []),
            n_equivalent=len(dec.get('equivalent') or []),
            secs=round(secs, 2),
            early_stop=bool(rt.get('early_stop')),
            search_scope=rt.get('search_scope'),
            actual_fits=rt.get('actual_fits'),
            diagnostics=dec.get('diagnostics'),
            chosen_warn=list(gch.get('warn') or []),
            chosen_hard=list(gch.get('hard') or []),
            added=added,
        )
    except Exception:
        import traceback
        return corpus, tag, variant, dict(error=traceback.format_exc()[-800:])


def main():
    global OUT
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--variants', default='core,cond')
    ap.add_argument('--only', default=None,
                    help='逗号分隔语料：synth140,real22,ext80,moo3_3')
    ap.add_argument('--out', default=str(OUT))
    a = ap.parse_args()
    OUT = Path(a.out)
    specs = load_specs()
    if a.only:
        keep = set(a.only.split(','))
        specs = [s for s in specs if s[0] in keep]
    variants = a.variants.split(',')
    tasks = [(c, t, f, zr, zi, v) for c, t, f, zr, zi in specs for v in variants]
    out = {}
    partial = OUT.with_suffix('.json.partial.json')
    if partial.exists():
        try:
            out = json.loads(partial.read_text(encoding='utf-8'))
        except Exception:
            out = {}
    todo = [t for t in tasks
            if '%s|%s|%s' % (t[0], t[1], t[5]) not in out]
    print('tasks total', len(tasks), 'todo', len(todo), flush=True)
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(_worker, t) for t in todo]
        for i, fu in enumerate(as_completed(futs), 1):
            c, tag, v, rec = fu.result()
            out['%s|%s|%s' % (c, tag, v)] = dict(corpus=c, tag=tag,
                                                 variant=v, **rec)
            if i % 10 == 0 or i == len(todo):
                partial.write_text(json.dumps(out, ensure_ascii=False,
                                              indent=1), encoding='utf-8')
                print('[%d/%d] %.0fs %s/%s %s' % (i, len(todo), time.time() - t0,
                                                  c, tag, v), flush=True)
    OUT.write_text(json.dumps(dict(summary=dict(
        n=len(out), variants=variants, wall_s=round(time.time() - t0, 1),
        workers=a.workers), results=out), ensure_ascii=False, indent=1),
        encoding='utf-8')
    print('wrote', OUT, 'n', len(out), 'wall', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

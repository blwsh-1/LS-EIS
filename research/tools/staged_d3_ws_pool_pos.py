# -*- coding: utf-8 -*-
"""Stage D（收尾）：V-K1-ZARC-Ws 池位消融——batch1 vs batch2，保持原池顺序。

只读消融，不改生产代码；新增模型只追加在池尾，原模型在 seed_basis=pool
中的下标不变（脚本逐条校验 pool 前缀不变）。两种安排：
  ws_b1：V-K1-ZARC-Ws 追加进 batch1（早停前必跑）
  ws_b2：V-K1-ZARC-Ws 追加进 batch2（批一未早停才跑；批一早停时未跑）
V-K2-ZARC-W 不进入本次核心评估（D2 结论：仅作条件候选）。

语料：synth140、real22、ext80、moo3_14（14 条，不含 _clean）。
基线：Stage C 冻结归档 route_auto_*_p9.json / route_auto_real_ext_p9_8deg.json /
      moo3_vs_auto_ab.json 的 AUTO 条目。

用法：python research/tools/staged_d3_ws_pool_pos.py --workers 8
输出：research/synth_bank/staged_d3_ws_pool_pos.json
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
OUT = BANK / 'staged_d3_ws_pool_pos.json'
ADD = 'V-K1-ZARC-Ws'

MOO3_14 = [
    'MoO3-OER-0.7V', 'MoO3-OER-0.8V', 'MoO3-OER-0.9V', 'MoO3-OER-1.0V',
    'MoO3-OER-1.1V', 'MoO3-OER-1.2V', 'MoO3-OER-1.3V',
    'MoO3-环氧化-0.7V', 'MoO3-环氧化-0.8V', 'MoO3-环氧化-0.9V',
    'MoO3-环氧化-1V', 'MoO3-环氧化-1.1V', 'MoO3-环氧化-1.2V',
    'MoO3-环氧化-1.3V',
]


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
    for tag in MOO3_14:
        s = sp[tag]
        out.append(('moo3_14', tag, s['f'], s['zre'], s['zim']))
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
        # 每个任务恢复进程内的 pristine 模块状态（worker 进程会被复用；
        # 否则上一个任务的 monkeypatch 闭包会串到本任务）
        if not hasattr(fr, '_staged_pristine'):
            fr._staged_pristine = fr.escalation_batches
        fr.escalation_batches = fr._staged_pristine
        orig = fr.escalation_batches
        probe = {}

        def patched(extra, ft=None):
            pool, b1, b2 = orig(extra, ft)
            if not probe:
                probe['orig_pool'] = list(pool)
                probe['orig_b1'] = list(b1)
                probe['orig_b2'] = list(b2)
            add = [ADD] if (ADD in fm.MODELS and ADD not in pool) else []
            if variant == 'ws_b1':
                b1 = list(b1) + add
            else:
                b2 = list(b2) + add
            pool = list(pool) + add
            probe['pool'] = list(pool)
            probe['b1'] = list(b1)
            probe['b2'] = list(b2)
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
        op = probe.get('orig_pool') or []
        npool = probe.get('pool') or []
        prefix_ok = bool(npool[:len(op)] == op)
        # 不改原模型 seed 的检查：Ws 必须追加在池尾
        tail_ok = bool(ADD in npool and npool[-1] == ADD
                       and ADD not in op)
        ws_fit = fits.get(ADD) or {}
        g = (dec.get('gates') or {}).get(ADD) or {}
        return corpus, tag, variant, dict(
            chosen=ch, state=dec.get('state'),
            rwp_w_chosen=(round(float(rtab['rwp_w']), 4)
                          if rtab.get('rwp_w') is not None else None),
            n_admissible=len(dec.get('admissible') or []),
            secs=round(secs, 2),
            early_stop=bool(rt.get('early_stop')),
            search_scope=rt.get('search_scope'),
            stopped_by=(rt.get('early_stop_detail') or {}).get('stopped_by'),
            actual_fits=rt.get('actual_fits'),
            pool_len=len(npool), pool_prefix_unchanged=prefix_ok,
            ws_appended_tail=tail_ok, ws_in_batch=(variant == 'ws_b1'),
            ws_ran=bool(ADD in fits),
            ws_rwp=(round(float(ws_fit['rwp_w']), 4)
                    if ws_fit.get('rwp_w') is not None else None),
            ws_hard=list(g.get('hard') or []),
            diagnostics=dec.get('diagnostics'),
            wpos=dict(b1=len(probe.get('b1') or []),
                      b2=len(probe.get('b2') or [])),
            b1_models=probe.get('b1'), b2_models=probe.get('b2'),
        )
    except Exception:
        import traceback
        return corpus, tag, variant, dict(error=traceback.format_exc()[-800:])


def main():
    global OUT
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--variants', default='ws_b1,ws_b2')
    ap.add_argument('--only', default=None,
                    help='逗号分隔语料：synth140,real22,ext80,moo3_14')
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

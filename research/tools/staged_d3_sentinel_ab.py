# -*- coding: utf-8 -*-
"""Stage D3：真实谱哨兵消融（全哨兵 / 无哨兵 / 条件触发）。

语料：real22（22 条）+ ext80（80 条）+ MoO3 14 条 = 116 条真实谱。
基线（full）= Stage C 归档：
  research/synth_bank/route_auto_real22_p9.json
  research/synth_bank/route_auto_real_ext_p9_8deg.json
  research/synth_bank/moo3_vs_auto_ab.json（AUTO 侧）

方案（仅 monkeypatch fit_route.SENTINEL_MODELS / escalation_batches，不改生产代码）：
  none：SENTINEL_MODELS=()，二档池 17 核心（13 核心 + 4 低优先级）
  cond：条件触发——仅当指纹给出竞争证据时纳入相关哨兵：
        P-2arc-Win / P-par2-W 需要 warb（Warburg 尾）；
        N-nested2-R 需要 lf_ind / loop / nested（嵌套或低频感抗/回环）。

用法：python research/tools/staged_d3_sentinel_ab.py --workers 8
输出：research/synth_bank/staged_d3_sentinel_ab.json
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
OUT = BANK / 'staged_d3_sentinel_ab.json'


def series_tags():
    oer = ['MoO3-OER-%sV' % v for v in ('0.7', '0.8', '0.9', '1.0',
                                         '1.1', '1.2', '1.3')]
    ox = ['MoO3-环氧化-%s' % v for v in ('0.7V', '0.8V', '0.9V', '1V',
                                         '1.1V', '1.2V', '1.3V')]
    return oer + ox


def load_specs():
    sys.path[:0] = [str(ROOT / 'research' / 'tools')]
    import new_models_regress as nmr
    import route_real_ext_eval as rre
    out = []
    for s in nmr.load_real22():
        out.append(('real22', s['tag'], s['f'], s['zre'], s['zim']))
    for s in rre.build_specs():
        out.append(('ext80', s['tag'], s['f'], s['zre'], s['zim']))
    sp = json.loads(STATE.read_text(encoding='utf-8'))['spectra']
    for tag in series_tags():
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
        import fit_cache as fc
        fc.reset()
        # 每个任务恢复进程内的 pristine 模块状态（worker 进程会被复用；
        # 否则上一个任务的 monkeypatch / SENTINEL_MODELS 变更会串到本任务）
        if not hasattr(fr, '_staged_pristine'):
            fr._staged_pristine = (fr.escalation_batches,
                                   tuple(fr.SENTINEL_MODELS))
        fr.escalation_batches, _sent0 = fr._staged_pristine
        fr.SENTINEL_MODELS = _sent0
        orig = fr.escalation_batches
        orig_sent = fr.SENTINEL_MODELS
        if variant == 'none':
            fr.SENTINEL_MODELS = ()
        elif variant == 'cond':
            def patched(extra, ft=None):
                ft = ft or {}
                act = []
                if ft.get('warb'):
                    act.extend(['P-2arc-Win', 'P-par2-W'])
                if ft.get('lf_ind') or ft.get('loop') or ft.get('nested'):
                    act.append('N-nested2-R')
                fr.SENTINEL_MODELS = tuple(act)
                return orig(extra, ft)
            fr.escalation_batches = patched
        t0 = time.time()
        res = fe.fit_spectrum(np.asarray(f, float), np.asarray(zre, float),
                              np.asarray(zim, float), models=['AUTO'],
                              auto=True)
        secs = time.time() - t0
        dec = res.get('dec') or {}
        ch = res.get('chosen')
        rt = dec.get('route') or {}
        rtab = (res.get('fits') or {}).get(ch) or {}
        return corpus, tag, variant, dict(
            chosen=ch, state=dec.get('state'),
            rwp_w_chosen=(round(float(rtab['rwp_w']), 4)
                          if rtab.get('rwp_w') is not None else None),
            n_admissible=len(dec.get('admissible') or []),
            secs=round(secs, 2),
            actual_fits=rt.get('actual_fits'),
            esc_pool_n=rt.get('esc_pool_n'),
            batch1_n=rt.get('batch1_n'), batch2_n=rt.get('batch2_n'),
            early_stop=bool(rt.get('early_stop')),
            search_scope=rt.get('search_scope'),
            active_sentinels=list(fr.SENTINEL_MODELS),
            diagnostics=dec.get('diagnostics'),
        )
    except Exception:
        import traceback
        return corpus, tag, variant, dict(error=traceback.format_exc()[-800:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--variants', default='none,cond')
    ap.add_argument('--only', default=None)
    a = ap.parse_args()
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
                print('[%d/%d] %.0fs %s/%s %s' % (i, len(todo),
                                                  time.time() - t0, c, tag,
                                                  v), flush=True)
    OUT.write_text(json.dumps(dict(summary=dict(
        n=len(out), variants=variants, wall_s=round(time.time() - t0, 1),
        workers=a.workers), results=out), ensure_ascii=False, indent=1),
        encoding='utf-8')
    print('wrote', OUT, 'n', len(out), 'wall', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

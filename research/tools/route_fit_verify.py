# -*- coding: utf-8 -*-
"""按指纹路由 v2 的候选池「真实重拟合」，检验 proxy（子集 oracle）近似是否可靠。

背景漏洞：`routing_v2.evaluate` 的 `rwp_pool` 是从 UNION(14) 全池拟合结果里
挑选中模型的 rwp_w；但拟合结果对池组成敏感（非 V 模型 seed 按池内序号取 `100+i`、
C4/BIC 前瞻剪枝看池内顺序、早期停止），所以「在 14 模型池里的好结果」不保证
「在 3 个模型的路由池里也能复现」。

本脚本对 140 条合成谱各跑一次 `fit_spectrum(models=路由池, auto=True)`，
记录真实 chosen/state/rwp_w/耗时，并与 oracle、proxy 对比。
输出：research/synth_bank/route_pool_fits_140.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
                str(ROOT / 'research' / 'tools')]

SYNTH = ROOT / 'research' / 'synth_bank' / 'synth_140_20261220.jsonl'
OUT = ROOT / 'research' / 'synth_bank' / 'route_pool_fits_140.json'


def _load_rows():
    rows = []
    with open(SYNTH, encoding='utf-8') as fh:
        for ln in fh:
            if ln.strip():
                rows.append(json.loads(ln))
    return rows


def _work(task):
    rid, sel, r = task
    import fit_engine as fe
    f = np.asarray(r['f'], float)
    zre = np.asarray(r['zre'], float)
    zim = np.asarray(r['zim'], float)
    t0 = time.time()
    try:
        res = fe.fit_spectrum(f, zre, zim, models=list(sel), auto=True)
        ch = res.get('chosen')
        d = (res.get('fits') or {}).get(ch) or {}
        dec = res.get('dec') or {}
        # 记录池内每个模型的 rwp_w / bic / hard（与 oracle 对比池敏感性）
        fits = {}
        gates = dec.get('gates') or {}
        for m, dd in (res.get('fits') or {}).items():
            if dd.get('skipped'):
                fits[m] = dict(skipped=True)
                continue
            fits[m] = dict(
                rwp_w=(round(float(dd['rwp_w']), 4)
                       if dd.get('rwp_w') is not None else None),
                bic=(round(float(dd['bic']), 2)
                     if dd.get('bic') is not None else None),
                hard=list((gates.get(m) or {}).get('hard') or []))
        entry = dict(id=rid, pool=list(sel), chosen=ch,
                     state=dec.get('state'),
                     rwp_w_chosen=(round(float(d['rwp_w']), 4)
                                   if d.get('rwp_w') is not None else None),
                     bic_chosen=(round(float(d['bic']), 2)
                                 if d.get('bic') is not None else None),
                     fits=fits, secs=round(time.time() - t0, 1))
    except Exception as e:
        entry = dict(id=rid, pool=list(sel),
                     error=f'{type(e).__name__}: {e}',
                     secs=round(time.time() - t0, 1), fits={})
    return rid, entry


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=7)
    ap.add_argument('--limit', type=int, default=None)
    args = ap.parse_args(argv)
    import routing_v2 as r2
    rows = _load_rows()
    if args.limit:
        rows = rows[:args.limit]
    tasks = []
    for r in rows:
        ft = r2.extract_features(np.asarray(r['f'], float),
                                 np.asarray(r['zre'], float)
                                 + 1j * np.asarray(r['zim'], float))
        sel, why, flags = r2.suggest_models(ft)
        if not sel:
            sel = ['V-K1-ZARC']
        tasks.append((r['id'], sel, r))
    done = {}
    if OUT.exists():
        try:
            done = json.loads(OUT.read_text(encoding='utf-8'))
        except Exception:
            done = {}
    todo = [t for t in tasks if t[0] not in done]
    print(f'total={len(tasks)} done={len(done)} todo={len(todo)}', flush=True)
    if not todo:
        return
    t0 = time.time()
    nfin = 0
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(_work, t) for t in todo]
        for fut in as_completed(futs):
            rid, entry = fut.result()
            done[rid] = entry
            nfin += 1
            OUT.write_text(json.dumps(done, ensure_ascii=False, indent=1),
                           encoding='utf-8')
            if nfin % 10 == 0 or nfin == len(todo):
                print(f'[{nfin}/{len(todo)}] {rid} {entry.get("chosen")} '
                      f'{entry.get("state")} {entry.get("rwp_w_chosen")} '
                      f'({entry.get("secs")}s) elapsed={time.time()-t0:.0f}s',
                      flush=True)
    print('done', len(done), 'elapsed', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

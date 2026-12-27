# -*- coding: utf-8 -*-
"""对 synth_bank 全部合成谱跑 UNION(14) 并集池拟合，产出路由评估用的 oracle 数据。

与 `fingerprint_probe.run_fit` 的逐例 JSON 同构（id → {chosen, state, fits,
secs}），但支持多进程；增量写盘、断点续跑。只读研究脚本，不改生产。

输出：research/synth_bank/oracle_fits_140.json
用法：
  python research/tools/oracle_fit_all.py [--workers 7] [--limit N]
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
OUT = ROOT / 'research' / 'synth_bank' / 'oracle_fits_140.json'

# 与 fingerprint_probe.UNION 保持一致（评估用 14 模型并集）
UNION = ['V-K1-ZARC', 'V-K2-ZARC', 'V-K3-ZARC', 'V-K1-ZARC-W',
         'V-K1-ZARC-L', 'V-K2-ZARC-L', 'P-RW', 'P-arcRL', 'P-3arcRL',
         'P-3branch', 'P-ads', 'T16_bmdrt_nested2', 'N-nested1-Wo',
         'N-nested1-Ws']


def _load_rows():
    rows = []
    with open(SYNTH, encoding='utf-8') as fh:
        for ln in fh:
            if ln.strip():
                rows.append(json.loads(ln))
    return rows


def _fit_row(r):
    import fit_engine as fe
    rid = r['id']
    t0 = time.time()
    f = np.asarray(r['f'], float)
    z = np.asarray(r['zre'], float) + 1j * np.asarray(r['zim'], float)
    try:
        res = fe.fit_spectrum(f, z.real, z.imag, models=list(UNION),
                              auto=True)
        rec = {}
        gates = ((res.get('dec') or {}).get('gates') or {})
        for m, d in (res.get('fits') or {}).items():
            if d.get('skipped'):
                rec[m] = dict(skipped=True)
                continue
            g = gates.get(m) or {}
            rec[m] = dict(
                rwp_w=(round(float(d['rwp_w']), 4)
                       if d.get('rwp_w') is not None else None),
                rwp=(round(float(d['rwp']), 4)
                     if d.get('rwp') is not None else None),
                bic=(round(float(d['bic']), 2)
                     if d.get('bic') is not None else None),
                hard=list(g.get('hard') or []))
        entry = dict(id=rid, circuit=r['circuit'], spec=r.get('spec'),
                     secs=round(time.time() - t0, 1),
                     chosen=res.get('chosen'),
                     state=(res.get('dec') or {}).get('state'),
                     fits=rec)
    except Exception as e:
        entry = dict(id=rid, circuit=r['circuit'], spec=r.get('spec'),
                     error=f'{type(e).__name__}: {e}',
                     secs=round(time.time() - t0, 1), fits={})
    return rid, entry


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=7)
    ap.add_argument('--limit', type=int, default=None)
    args = ap.parse_args(argv)
    rows = _load_rows()
    if args.limit:
        rows = rows[:args.limit]
    done = {}
    if OUT.exists():
        try:
            done = json.loads(OUT.read_text(encoding='utf-8'))
        except Exception:
            done = {}
    todo = [r for r in rows if r['id'] not in done]
    print(f'total={len(rows)} done={len(done)} todo={len(todo)} '
          f'workers={args.workers}', flush=True)
    if not todo:
        return
    t0 = time.time()
    nfin = 0
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(_fit_row, r) for r in todo]
        for fut in as_completed(futs):
            rid, entry = fut.result()
            done[rid] = entry
            nfin += 1
            OUT.write_text(json.dumps(done, ensure_ascii=False, indent=1),
                           encoding='utf-8')
            if nfin % 10 == 0 or nfin == len(todo):
                print(f'[{nfin}/{len(todo)}] {rid} {entry.get("chosen")} '
                      f'{entry.get("state")} ({entry.get("secs")}s) '
                      f'elapsed={time.time()-t0:.0f}s', flush=True)
    print('done', len(done), 'elapsed', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

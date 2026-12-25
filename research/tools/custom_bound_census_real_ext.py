# -*- coding: utf-8 -*-
"""门控普查补充：real45 中的 real_eis_new 子集 22 条真实谱（205 语料缺口）。

复用 custom_bound_census._worker 的生产 AUTO 全候选采集与落盘格式。
输出：research/synth_bank/census_custom_bound_fits_real_ext.json
"""
from __future__ import annotations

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
OUT = BANK / 'census_custom_bound_fits_real_ext.json'
PARTIAL = BANK / 'census_custom_bound_fits_real_ext.partial.json'


def _rows():
    sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                    str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import staged_d6_auto_real_shadow as sh
    out = []
    for s in sh.load_specs():
        if s.get('corpus') == 'real_eis_new':
            out.append((s['tag'], list(map(float, s['f'])),
                        list(map(float, s['zre'])), list(map(float, s['zim']))))
    return out


def main():
    sys.path[:0] = [str(ROOT / 'research' / 'tools')]
    import custom_bound_census as C
    rows = _rows()
    print('real_ext rows:', len(rows), flush=True)
    tasks = [('auto', tag, f, zre, zim) for tag, f, zre, zim in rows]
    tags = {tag for tag, *_ in rows}
    out = {}
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(C._worker, t): t[1] for t in tasks}
        for i, fu in enumerate(as_completed(futs), 1):
            rid, r = fu.result()
            if rid is None:
                rid = futs[fu]
            r['rid'] = rid
            r['kind'] = 'real_ext'
            out[rid] = r
            print(f'  {i}/{len(futs)} {rid} {r.get("chosen")}/{r.get("state")} '
                  f'{time.time()-t0:.0f}s err={bool(r.get("error"))}', flush=True)
            if i % 5 == 0 or i == len(futs):
                PARTIAL.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                                   encoding='utf-8')
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    try:
        PARTIAL.unlink()
    except Exception:
        pass
    print('wrote', OUT, 'n', len(out), 'wall', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

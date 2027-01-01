# -*- coding: utf-8 -*-
"""Q7 验证：6 条「真实谱干净胜出在 AUTO 声明池外」样本上，AUTO 对比 AUTO_FULL_SEARCH。

选择依据（P36 / real_fullpool_audit.json）：全池 competitive oracle 有干净胜出、
但现行 AUTO（声明池 25±3 模型）从未评估该模型的 6 条谱。
每条谱跑两路（无磁盘缓存，seed_mode=model）：
  · AUTO（现行默认，含 Q5 早停）
  · AUTO_FULL_SEARCH（Q7 彻底模式：L0 全 76 → L1 晋级池不设 cap，关 C4/前瞻）

用法：
    runtime\\python.exe research/tools/q7_full_search_probe.py --workers 6
输出：research/synth_bank/q7_full_search_probe.json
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
for _p in (ROOT / 'app' / 'panel', ROOT / 'app', ROOT / 'research' / 'tools'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

BANK = ROOT / 'research' / 'synth_bank'
OUT = BANK / 'q7_full_search_probe.json'

TAGS = [
    ('real22', 'z3633835:EIS_state_IV_35C02__first', 'X-RSER-K3-ZARC-W'),
    ('real22', 'z3633835:EIS_state_I_25C08__first', 'V-K4-ZARC-L'),
    ('real22', 'z3633835:EIS_state_IX_35C01__first', 'V-K2-ZARC-W'),
    ('moo3', 'MoO3-OER-1.1V', 'X-QSER-K2-ZARC-Ws'),
    ('moo3', 'MoO3-环氧化-0.8V', 'V-K1-ZARC-Ws'),
    ('holdout', 'real:zenodo_3633835:EIS_state_III_25C02__last', 'V-K2-ZARC-W'),
]


def work(task):
    key, f, zre, zim, expect = task
    os.environ['BMDRT_FIT_CACHE_DIR'] = ''
    for k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
        os.environ.setdefault(k, '1')
    os.environ.setdefault('BMDRT_SEED_MODE', 'model')
    for _p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
               str(ROOT / 'research' / 'tools')):
        if _p not in sys.path:
            sys.path.insert(0, _p)
    import numpy as np
    import fit_engine as fe
    import fit_cache as fc

    f = np.asarray(f, float)
    zre = np.asarray(zre, float)
    zim = np.asarray(zim, float)
    out = dict(key=key, expect=expect)
    t0 = time.perf_counter()
    fc.reset()
    ra = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
    out['auto'] = dict(chosen=ra.get('chosen'),
                       state=(ra.get('dec') or {}).get('state'),
                       bic=((ra.get('fits') or {}).get(ra.get('chosen')) or {}).get('bic'),
                       rwp=((ra.get('fits') or {}).get(ra.get('chosen')) or {}).get('rwp_w'),
                       wall_s=round(time.perf_counter() - t0, 1))
    t1 = time.perf_counter()
    fs = fe.fit_spectrum(f, zre, zim, models=['AUTO_FULL_SEARCH'], auto=True)
    st = fs.get('search_stages') or {}
    out['full'] = dict(chosen=fs.get('chosen'),
                       state=(fs.get('dec') or {}).get('state'),
                       bic=((fs.get('fits') or {}).get(fs.get('chosen')) or {}).get('bic'),
                       rwp=((fs.get('fits') or {}).get(fs.get('chosen')) or {}).get('rwp_w'),
                       wall_s=round(time.perf_counter() - t1, 1),
                       status=st.get('status'),
                       l0=st.get('l0'), l1={k: v for k, v in (st.get('l1') or {}).items()
                                           if k != 'missing'},
                       stages_complete=st.get('complete'),
                       expect_in_pool=(expect in ((fs.get('fits') or {}).keys())))
    out['expect_hit_auto'] = (ra.get('chosen') == expect)
    out['expect_hit_full'] = (fs.get('chosen') == expect)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--out', default=str(OUT))
    args = ap.parse_args(argv)
    import real_fullpool_audit as R
    items, _dups = R._load_all(['real22', 'moo3', 'holdout'])
    idx = {(it['source'], it['tag']): it for it in items}
    tasks = []
    for src, tag, expect in TAGS:
        it = idx.get((src, tag))
        if it is None:
            print('missing', src, tag)
            continue
        tasks.append(('%s:%s' % (src, tag), it['f'], it['zre'], it['zim'],
                      expect))
    rows = {}
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(work, t) for t in tasks]
        for fu in as_completed(futs):
            r = fu.result()
            rows[r['key']] = r
            print('%-62s AUTO %-18s(%s)  FULL %-18s(%s)  status=%s'
                  % (r['key'][:62], r['auto']['chosen'], r['auto']['state'],
                     r['full']['chosen'], r['full']['state'],
                     r['full']['status']), flush=True)
    out = dict(meta=dict(generated='2027-01-01',
                         script='research/tools/q7_full_search_probe.py',
                         workers=args.workers,
                         elapsed_s=round(time.time() - t0, 1)),
               n=len(rows), rows=rows,
               summary=dict(
                   expect_hit_auto=sum(1 for r in rows.values()
                                       if r['expect_hit_auto']),
                   expect_hit_full=sum(1 for r in rows.values()
                                       if r['expect_hit_full']),
                   full_status={k: sum(1 for r in rows.values()
                                       if r['full']['status'] == k)
                                for k in {r['full']['status']
                                          for r in rows.values()}},
                   auto_wall_mean=round(sum(r['auto']['wall_s']
                                            for r in rows.values())
                                        / max(len(rows), 1), 1),
                   full_wall_mean=round(sum(r['full']['wall_s']
                                            for r in rows.values())
                                        / max(len(rows), 1), 1)))
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1),
                              encoding='utf-8')
    print(json.dumps(out['summary'], ensure_ascii=False))
    print('->', args.out)


if __name__ == '__main__':
    main()

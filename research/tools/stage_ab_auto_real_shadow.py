# -*- coding: utf-8 -*-
"""Stage A/B 影子下的 AUTO_REAL 45 条复核（只读，不覆盖 tracked 基线）。

复用 auto_real_gate_recheck 的 _worker/compare；用 BMDRT_POOL_PARITY=1
与 BMDRT_WINDOW_GATE_SHADOW=1 启动子进程，输出到独立文件。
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
BANK = ROOT / 'research' / 'synth_bank'
sys.path.insert(0, str(ROOT / 'research' / 'tools'))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=2)
    a = ap.parse_args()
    os.environ['BMDRT_POOL_PARITY'] = '1'
    os.environ['BMDRT_WINDOW_GATE_SHADOW'] = '1'
    import auto_real_gate_recheck as ar
    import staged_d6_auto_real_shadow as sh
    specs = sh.load_specs()
    base = json.loads(ar.BASE.read_text(encoding='utf-8'))['results']
    tasks = [(s['tag'], list(map(float, s['f'])), list(map(float, s['zre'])),
              list(map(float, s['zim']))) for s in specs]
    t0 = time.time()
    results = {}
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        for fu in as_completed([ex.submit(ar._worker, t) for t in tasks]):
            tag, rec = fu.result()
            results[tag] = rec
    cmp_ = ar.compare(base, results)
    payload = dict(
        meta=dict(script='stage_ab_auto_real_shadow.py',
                  generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                  n=len(results), wall_secs=round(time.time() - t0, 1),
                  flags=['BMDRT_POOL_PARITY=1', 'BMDRT_WINDOW_GATE_SHADOW=1'],
                  baseline=str(ar.BASE.relative_to(ROOT))),
        comparison=cmp_, results=results)
    out = BANK / 'stage_ab_auto_real_shadow.json'
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    print('wrote', out, 'n', len(results),
          'changed_chosen', len(cmp_['changed_chosen']),
          'changed_state', len(cmp_['changed_state']),
          'changed_adm', len(cmp_['changed_admissible']),
          'rwp_changed', len(cmp_['rwp_changed']),
          'errors', len(cmp_['errors']),
          'wall', round(time.time() - t0, 1), flush=True)
    for x in cmp_['changed_chosen']:
        print('  CHOSEN', x['tag'], x['base_chosen'], x['base_state'], x['base_rwp'],
              '->', x['new_chosen'], x['new_state'], x['new_rwp'], flush=True)
    for x in cmp_['changed_state']:
        print('  STATE', x['tag'], x['base_state'], '->', x['new_state'], flush=True)


if __name__ == '__main__':
    main()

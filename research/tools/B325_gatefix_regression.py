# -*- coding: utf-8 -*-
"""CPE 上界判据修改后的回归：第一批 17 例。

只做回归，不覆盖任何冻结产物：
  * 输入沿用 B325_test_matrix_batch1.json 与 run_b325_batch1.preflight 的观测解析；
  * 与 B325_batch1_results.json（冻结基线）逐例比较 chosen 与四轴；
  * 结果写 B325_batch1_gatefix_regression.json。

用法：python B325_gatefix_regression.py
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, r'D:\bmdrt_fit\panel'):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import make_b325_matrix_batch1 as gen   # noqa: E402
import run_b325_batch1 as ex            # noqa: E402

MATRIX = os.path.join(HERE, 'B325_test_matrix_batch1.json')
FROZEN = os.path.join(HERE, 'B325_batch1_results.json')
OUT = os.path.join(HERE, 'B325_batch1_gatefix_regression.json')
AXES = ('fit_ok', 'par_ok', 'id_ok', 'dec_ok')


def main():
    with open(MATRIX, encoding='utf-8') as fh:
        doc = json.load(fh)
    with open(FROZEN, encoding='utf-8') as fh:
        frozen = {c['case_id']: c for c in json.load(fh)['cases']}

    pf = ex.preflight(doc)
    _, zmap, snrmap, seedmap, fmap, obs_source, cache = pf

    rows, diffs = [], []
    for c in doc['cases']:
        cid = c['case_id']
        f = fmap[cid]
        z_obs, sha, draw = gen.resolve_obs(
            cid, obs_source, zmap, snrmap, seedmap, cache)
        t0 = time.time()
        out = ex.call_fit_spectrum(f, z_obs.real, z_obs.imag,
                                   models=list(c['pool']), n_starts=10,
                                   auto=True, auto_L=False, zim_sign=1)
        dt = time.time() - t0
        m = ex.evaluate_axes(c, out, zmap[cid], z_obs, f)
        ax = m['axes']
        old = frozen[cid]
        old_ax = old.get('axes') or (old.get('metrics') or {}).get('axes') or {}
        same = all(str(ax.get(k)) == str(old_ax.get(k)) for k in AXES)
        same = same and out['dec'].get('chosen') == old['fit']['chosen']
        if not same:
            diffs.append(cid)
        rows.append(dict(case_id=cid,
                         chosen=out['dec'].get('chosen'),
                         frozen_chosen=old['fit']['chosen'],
                         axes={k: ax.get(k) for k in AXES},
                         frozen_axes={k: old_ax.get(k) for k in AXES},
                         rwp_percent=m['rwp_percent'],
                         rwp_max_percent=m['rwp_max_percent'],
                         same_as_frozen=bool(same),
                         elapsed_s=dt))
        print('%s %-12s %s %s' % (cid, out['dec'].get('chosen'),
                                  'OK ' if same else 'DIFF',
                                  {k: ax.get(k) for k in AXES}), flush=True)

    doc_out = dict(stage='B-3.2.6-pre', kind='GATEFIX_REGRESSION_BATCH1',
                   mode='EXECUTED_PRODUCTION_CHANGED',
                   change='fit_engine.decide: CPE 上界 0.98 硬门改为告警；下界 0.32 保留',
                   source_audit=ex.source_audit('gatefix 回归时记录。'),
                   n_cases=len(rows), n_diff=len(diffs), diff_cases=diffs,
                   all_pass_17=(len(diffs) == 0), rows=rows)
    with open(OUT, 'w', encoding='utf-8') as fh:
        json.dump(doc_out, fh, indent=2, ensure_ascii=False, default=str)
    print('diff =', diffs, '| all_pass_17 =', len(diffs) == 0)
    return 0 if len(diffs) == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())

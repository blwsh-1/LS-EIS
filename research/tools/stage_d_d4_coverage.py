# -*- coding: utf-8 -*-
"""Stage D4：搜索覆盖语义核对（只读）。

输出：research/synth_bank/stage_d_d4_coverage.json
"""
from __future__ import annotations

import json
import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]


def main():
    base = json.loads((BANK / 'x_integrated_eval.json').read_text(
        encoding='utf-8'))['results']
    shad = json.loads((BANK / 'stage_ab_shadow_205.json').read_text(
        encoding='utf-8'))['results']
    met = 'V-K2-ZARC-W'
    sc = Counter()
    violation = []
    for rid in sorted(base):
        rb, rs = base[rid]['route'], shad[rid]['route']
        b_sc, s_sc = bool(rb.get('search_complete')), bool(rs.get('search_complete'))
        b_un = met in (rb.get('unrun_models') or [])
        s_un = met in (rs.get('unrun_models') or [])
        b_run = met in (base[rid].get('fits') or {})
        s_run = met in (shad[rid].get('fits') or {})
        sc[(b_sc, s_sc, b_un, s_un, b_run, s_run)] += 1
        if s_sc and s_un:
            violation.append(rid)
        if s_sc != s_run:
            violation.append(rid + ':sc_vs_run')
    # AUTO_REAL 边界字段抽检（3 条）
    os.environ['BMDRT_POOL_PARITY'] = '1'
    os.environ['BMDRT_WINDOW_GATE_SHADOW'] = '1'
    import numpy as np
    import fit_engine as fe
    import q_bound_ab_eval as qb
    data = {rid: (f, zre, zim) for _, rid, f, zre, zim in qb._rows('all')}
    probes = {}
    for rid in ('MoO3-OER-0.7V', 'MoO3-环氧化-0.7V',
                'z3633835:EIS_state_III_25C01__last'):
        f, zre, zim = data[rid]
        f = np.asarray(f, float); zre = np.asarray(zre, float); zim = np.asarray(zim, float)
        o = np.argsort(f); f, zre, zim = f[o], zre[o], zim[o]
        ra = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)['dec']['route']
        rr = fe.fit_spectrum(f, zre, zim, models=['AUTO_REAL'], auto=True)['dec']['route']
        probes[rid] = dict(
            auto={k: ra.get(k) for k in ('search_scope', 'search_complete', 'early_stop', 'unrun_models')},
            auto_real={k: rr.get(k) for k in ('search_scope', 'search_complete', 'early_stop', 'unrun_models')},
        )
    out = dict(
        meta=dict(script='stage_d_d4_coverage.py'),
        semantics=dict(
            search_complete='not route["unrun_models"]，其中 unrun_models 针对条件计划池 pool（fit_route.py:1309）；'
                            '语义为「本次条件搜索范围完成」，不是「完整注册模型库全部搜索完成」',
            search_scope='full_pool 指条件计划池（fit_route.py:1310 / fit_auto_real.py:364）',
            early_stop='早停时 route["search_complete"]=False 且 unrun_models 如实列未跑模型（fit_route.py:1208/1286）',
            auto_real='search_complete=(len(unrun)==0)，同样针对 AUTO_REAL 自己的条件池（fit_auto_real.py:366）',
        ),
        combinatorial_counts=dict(
            base_sc_shadow_sc_base_unrun_shadow_unrun_base_ran_shadow_ran=dict(
                {str(k): v for k, v in sc.items()}),
            ),
        contradictory_records=violation,
        auto_real_probes=probes,
    )
    p = BANK / 'stage_d_d4_coverage.json'
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print('counts', dict(sc))
    print('violations', violation)
    for rid, pr in probes.items():
        print('probe', rid, 'AUTO', pr['auto']['search_complete'], len(pr['auto']['unrun_models']),
              'AUTO_REAL', pr['auto_real']['search_complete'], len(pr['auto_real']['unrun_models']))
    print('wrote', p)


if __name__ == '__main__':
    main()

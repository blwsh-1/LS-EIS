# -*- coding: utf-8 -*-
"""Stage A/B 影子 205 全量回归差异（只读）。

基线：research/synth_bank/x_integrated_eval.json（生产默认，A/B 均关闭）
影子：research/synth_bank/stage_ab_shadow_205.json（BMDRT_POOL_PARITY=1
      + BMDRT_WINDOW_GATE_SHADOW=1）
输出：research/synth_bank/stage_ab_shadow_diff.json
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
sys.path.insert(0, str(ROOT / 'research' / 'tools'))


def main():
    base = json.loads((BANK / 'x_integrated_eval.json').read_text(encoding='utf-8'))
    shad = json.loads((BANK / 'stage_ab_shadow_205.json').read_text(encoding='utf-8'))
    A, B = base['results'], shad['results']
    assert set(A) == set(B), (len(A), len(B))
    import synth140_hit_metrics as hm
    truth, oracle = hm.load_truth(), hm.load_oracle()
    hit_base = hm.evaluate(str(BANK / 'x_integrated_eval.json'), truth, oracle,
                           verbose=False)
    hit_shad = hm.evaluate(str(BANK / 'stage_ab_shadow_205.json'), truth, oracle,
                           verbose=False)
    hit_base.pop('rows', None)
    hit_shad.pop('rows', None)

    rows = []
    drift_existing = []
    route_diff = []
    for rid in sorted(A):
        a, b = A[rid], B[rid]
        if a.get('error') or b.get('error'):
            rows.append(dict(rid=rid, kind=a.get('kind'), error=True))
            continue
        ch_chg = a.get('chosen') != b.get('chosen')
        st_chg = a.get('state') != b.get('state')
        adm_chg = set(a.get('admissible') or []) != set(b.get('admissible') or [])
        # 既有候选 Rwp/BIC 是否逐位一致（排除新增 V-K2-ZARC-W）
        fa, fb = a.get('fits') or {}, b.get('fits') or {}
        for m, d in fa.items():
            if m in fb and m != 'V-K2-ZARC-W':
                if (d.get('rwp'), d.get('bic')) != (fb[m].get('rwp'), fb[m].get('bic')):
                    drift_existing.append([rid, m, d.get('rwp'), fb[m].get('rwp')])
        ra, rb = a.get('route') or {}, b.get('route') or {}
        if any(ra.get(k) != rb.get(k) for k in ('search_complete', 'early_stop',
                                                'unrun_models', 'esc_pool_n')):
            route_diff.append(dict(rid=rid, kind=a.get('kind'),
                                   base={k: ra.get(k) for k in ('search_complete', 'early_stop', 'esc_pool_n', 'unrun_models')},
                                   shadow={k: rb.get(k) for k in ('search_complete', 'early_stop', 'esc_pool_n', 'unrun_models')}))
        if ch_chg or st_chg or adm_chg:
            rows.append(dict(
                rid=rid, kind=a.get('kind'),
                base_chosen=a.get('chosen'), base_state=a.get('state'),
                base_rwp=a.get('rwp_w_chosen'),
                shadow_chosen=b.get('chosen'), shadow_state=b.get('state'),
                shadow_rwp=b.get('rwp_w_chosen'),
                chosen_changed=ch_chg, state_changed=st_chg,
                admissible_changed=adm_chg,
                adm_added=sorted(set(b.get('admissible') or []) - set(a.get('admissible') or [])),
                adm_removed=sorted(set(a.get('admissible') or []) - set(b.get('admissible') or [])),
                base_diag={k: (a.get('diagnostics') or {}).get(k) for k in
                           ('window_risk_candidate_seen', 'window_insufficient')},
                shadow_diag={k: (b.get('diagnostics') or {}).get(k) for k in
                             ('window_risk_candidate_seen', 'window_insufficient')},
            ))
    summary = dict(
        n=len(A),
        chosen_changed=sum(1 for r in rows if r.get('chosen_changed')),
        state_changed=sum(1 for r in rows if r.get('state_changed')),
        admissible_changed=sum(1 for r in rows if r.get('admissible_changed')),
        by_kind_chosen=dict(Counter(r['kind'] for r in rows if r.get('chosen_changed'))),
        by_kind_state=dict(Counter(r['kind'] for r in rows if r.get('state_changed'))),
        existing_fit_rwp_bic_drift=len(drift_existing),
        route_field_diff=len(route_diff),
        shadow_errors=sum(1 for r in B.values() if r.get('error')),
        state_move=dict(Counter(f"{r['base_state']}->{r['shadow_state']}"
                                for r in rows if r.get('state_changed'))),
        chosen_to=dict(Counter(f"{r['base_chosen']}->{r['shadow_chosen']}"
                               for r in rows if r.get('chosen_changed'))),
    )
    # AUTO_REAL 影子 vs 当前生产 AUTO_REAL（xint）
    ar_shadow = BANK / 'stage_ab_auto_real_shadow.json'
    ar_base = BANK / 'auto_real_gate_recheck_xint_20261227.json'
    auto_real_diff = None
    if ar_shadow.exists() and ar_base.exists():
        s = json.loads(ar_shadow.read_text(encoding='utf-8'))['results']
        b = json.loads(ar_base.read_text(encoding='utf-8'))['results']
        ch = [tag for tag in sorted(s) if s[tag].get('chosen') != b[tag].get('chosen')]
        st = [tag for tag in sorted(s) if s[tag].get('state') != b[tag].get('state')]
        adm = [tag for tag in sorted(s)
               if set(s[tag].get('admissible') or []) != set(b[tag].get('admissible') or [])]
        auto_real_diff = dict(n=len(s), chosen_changed=ch, state_changed=st,
                              admissible_changed=adm,
                              matches_auto_shadow=(set(ch) ==
                                                   {r['rid'] for r in rows
                                                    if r.get('chosen_changed')}))
    out = dict(
        meta=dict(script='stage_ab_shadow_diff.py',
                  base='x_integrated_eval.json',
                  shadow='stage_ab_shadow_205.json',
                  flags=['BMDRT_POOL_PARITY=1', 'BMDRT_WINDOW_GATE_SHADOW=1']),
        summary=summary,
        synth140_hit=dict(base=hit_base, shadow=hit_shad),
        auto_real_vs_prod=auto_real_diff,
        drift_existing=drift_existing[:100],
        route_diff=route_diff[:100],
        changes=rows,
    )
    p = BANK / 'stage_ab_shadow_diff.json'
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    for tag, h in (('base', hit_base), ('shadow', hit_shad)):
        print('hit', tag, 'strict', h['strict'], 'family', h['family'],
              'oracle_tol', h['oracle_tol'], 'states', h['states'])
    print('wrote', p)


if __name__ == '__main__':
    main()

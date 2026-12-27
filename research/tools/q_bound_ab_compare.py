# -*- coding: utf-8 -*-
"""对比 Track 1 A/B 两臂（旧 Q 下界 0.3 vs 新下界 1.0）的快照差异。

用法：
  python research/tools/q_bound_ab_compare.py \
    --old research/synth_bank/q_bound_ab_old.json \
    --new research/synth_bank/q_bound_ab_new.json \
    --out research/synth_bank/q_bound_ab_diff.json
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path


def _fam(m):
    if not m:
        return '?'
    return m.split('-')[0].split('_')[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--old', required=True)
    ap.add_argument('--new', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    old = json.loads(Path(a.old).read_text(encoding='utf-8'))
    new = json.loads(Path(a.new).read_text(encoding='utf-8'))
    ro, rn = old['results'], new['results']
    only_old = sorted(set(ro) - set(rn))
    only_new = sorted(set(rn) - set(ro))
    changed_chosen, changed_state, changed_adm, rwp_diff = [], [], [], []
    same_rwp_max = 0.0
    by_kind = defaultdict(Counter)
    fam_mat = defaultdict(Counter)
    for rid in sorted(set(ro) & set(rn)):
        o, n = ro[rid], rn[rid]
        kind = n.get('kind') or o.get('kind') or '?'
        if o.get('error') or n.get('error'):
            by_kind[kind]['error'] += 1
            continue
        by_kind[kind]['n'] += 1
        fam_mat[_fam(o.get('chosen'))][_fam(n.get('chosen'))] += 1
        ch_o, ch_n = o.get('chosen'), n.get('chosen')
        st_o, st_n = o.get('state'), n.get('state')
        rw_o, rw_n = o.get('rwp_w_chosen'), n.get('rwp_w_chosen')
        if ch_o != ch_n:
            by_kind[kind]['chosen_changed'] += 1
            changed_chosen.append(dict(
                kind=kind, rid=rid, old_chosen=ch_o, old_state=st_o,
                old_rwp=rw_o, old_bic=o.get('bic_chosen'),
                new_chosen=ch_n, new_state=st_n, new_rwp=rw_n,
                new_bic=n.get('bic_chosen'),
                old_hard=((o.get('fits') or {}).get(ch_o) or {}).get('hard'),
                new_hard=((n.get('fits') or {}).get(ch_n) or {}).get('hard'),
                old_params=(o.get('params_chosen') or {}),
                new_params=(n.get('params_chosen') or {}),
            ))
        if st_o != st_n:
            by_kind[kind]['state_changed'] += 1
            changed_state.append(dict(kind=kind, rid=rid, chosen=ch_n,
                                      old_state=st_o, new_state=st_n,
                                      old_chosen=ch_o, rwp=rw_n))
        ao, an = set(o.get('admissible') or []), set(n.get('admissible') or [])
        if ao != an:
            by_kind[kind]['adm_changed'] += 1
            changed_adm.append(dict(kind=kind, rid=rid, chosen=ch_n,
                                    removed=sorted(ao - an),
                                    added=sorted(an - ao)))
        if rw_o is not None and rw_n is not None:
            d = rw_n - rw_o
            rel = abs(d) / max(abs(rw_o), 1e-12)
            if rel > 1e-9:
                rwp_diff.append(dict(kind=kind, rid=rid, chosen=ch_n,
                                     old_rwp=rw_o, new_rwp=rw_n, rel=rel))
                by_kind[kind]['rwp_changed'] += 1
            else:
                same_rwp_max = max(same_rwp_max, abs(d))
        else:
            if rw_o != rw_n:
                rwp_diff.append(dict(kind=kind, rid=rid, chosen=ch_n,
                                     old_rwp=rw_o, new_rwp=rw_n, rel=None))
    out = dict(
        old_meta=old.get('meta'), new_meta=new.get('meta'),
        n_old=len(ro), n_new=len(rn), only_old=only_old, only_new=only_new,
        by_kind={k: dict(v) for k, v in sorted(by_kind.items())},
        fam_matrix={k: dict(v) for k, v in sorted(fam_mat.items())},
        changed_chosen=changed_chosen, changed_state=changed_state,
        changed_admissible=changed_adm, rwp_changed=rwp_diff,
        same_rwp_max_abs_diff=same_rwp_max,
    )
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1),
                           encoding='utf-8')
    print('n', len(ro), '->', len(rn), 'only_old', only_old, 'only_new', only_new)
    print('by_kind:', json.dumps(out['by_kind'], ensure_ascii=False))
    print('fam matrix (old->new):', json.dumps(out['fam_matrix'],
                                               ensure_ascii=False))
    print('changed chosen', len(changed_chosen), 'state', len(changed_state),
          'adm', len(changed_adm), 'rwp', len(rwp_diff),
          'same_rwp_max', same_rwp_max)
    for x in changed_chosen:
        print(f"  CH {x['kind']} {x['rid']}: {x['old_chosen']}({x['old_state']},{x['old_rwp']})"
              f" -> {x['new_chosen']}({x['new_state']},{x['new_rwp']})")
    for x in changed_state:
        if x['old_chosen'] == x.get('chosen') or True:
            print(f"  ST {x['kind']} {x['rid']}: {x['old_state']} -> {x['new_state']}"
                  f" (chosen {x['old_chosen']} -> {x['chosen']})")


if __name__ == '__main__':
    main()

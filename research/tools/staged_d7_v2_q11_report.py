# -*- coding: utf-8 -*-
"""汇总 Stage D7 v2 的 Q11 采纳诊断（读取 r3 回放，输出 JSON + Markdown 摘要）。"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

BANK = Path(__file__).resolve().parents[2] / 'research' / 'synth_bank'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--suffix', default='r3')
    ap.add_argument('--out', default=str(BANK / 'staged_d7_v2_q11_summary.json'))
    a = ap.parse_args()
    out = {'corpora': {}, 'synth_truth': {}}
    for corp in ('real45', 'gaps20', 'synth140'):
        p = BANK / f'staged_d7_v2_{corp}_{a.suffix}.json'
        r = json.loads(p.read_text(encoding='utf-8'))['results']
        p0 = BANK / f'staged_d7_v2_{corp}.json'
        r0 = json.loads(p0.read_text(encoding='utf-8'))['results']
        acts = Counter()
        valid = 0
        c_rows = []
        chg_vs_r1 = []
        st_chg_vs_r1 = []
        prod_chg_vs_r1 = []
        for tag, row in r.items():
            d7 = row.get('d7_v2') or {}
            la = d7.get('l_advantage') or {}
            ad = d7.get('adoption_diagnostics') or {}
            acts[d7.get('action')] += 1
            valid += int(bool(la.get('l_advantage_valid')))
            if d7.get('v2_fit_state') == 'C':
                among_ok = (ad.get('adopt_gate_among_admissible') or {}).get('ok')
                c_rows.append(dict(
                    tag=tag, chosen=d7.get('chosen'), v2_chosen=d7.get('v2_chosen'),
                    c_subreason=ad.get('c_subreason'),
                    c_subreason_all=ad.get('c_subreason_all'),
                    excluded=ad.get('best_overall_excluded'),
                    ex_reason_class=ad.get('excluded_reason_class'),
                    ex_reason=(ad.get('excluded_reason') or [])[:2],
                    ex_rwp=(ad.get('gap_to_best_excluded') or {}).get('excluded_rwp_w'),
                    chosen_rwp=(ad.get('gap_to_best_excluded') or {}).get('chosen_rwp_w'),
                    ratio_ex=(ad.get('gap_to_best_excluded') or {}).get('ratio'),
                    among_admissible_gate_ok=among_ok,
                    adopt_gate=ad.get('adopt_gate_result'),
                ))
            o = r0.get(tag) or {}
            od = o.get('d7_v2') or {}
            if d7.get('v2_chosen') != od.get('v2_chosen'):
                chg_vs_r1.append(dict(tag=tag, r1=od.get('v2_chosen'),
                                      r_new=d7.get('v2_chosen'),
                                      reason=(la.get('invalid_reasons') or []),
                                      detail=(la.get('incomplete_detail') or [])[:3]))
            if d7.get('reported_state') != od.get('reported_state'):
                st_chg_vs_r1.append(tag)
            if row.get('chosen') != o.get('chosen') or row.get('state') != o.get('state'):
                prod_chg_vs_r1.append(tag)
        cross = Counter()
        for c in c_rows:
            cross[(c['c_subreason'], c['ex_reason_class'])] += 1
        c_stats = dict(
            n_c=len(c_rows),
            primary=dict(Counter(c['c_subreason'] for c in c_rows)),
            with_all=dict(Counter(x for c in c_rows for x in (c['c_subreason_all'] or []))),
            cross_subreason_x_exclass={f'{k[0]} | {k[1]}': v for k, v in cross.items()},
            excluded_better_among_adm_gate_ok=sum(
                1 for c in c_rows if c['c_subreason'] == 'C_excluded_competitor_better'
                and c['among_admissible_gate_ok'] is True),
            excluded_better_among_adm_gate_fail=sum(
                1 for c in c_rows if c['c_subreason'] == 'C_excluded_competitor_better'
                and c['among_admissible_gate_ok'] is False),
            rows=c_rows,
        )
        out['corpora'][corp] = dict(
            n=len(r), valid_adv=valid, actions=dict(acts),
            chosen_changes_vs_r1=chg_vs_r1, state_changes_vs_r1=st_chg_vs_r1,
            prod_changes_vs_r1=prod_chg_vs_r1, c=c_stats,
        )
    # synth truth
    import sys
    sys.path[:0] = [str(BANK.parent / 'tools')]
    import staged_d7_v2_analyze as az
    truth = az._truth_map()
    tr = dict(n=0, chosen_before=0, chosen_v2=0, L_total=0, L_before=0, L_v2=0)
    for corp in ('synth140',):
        r = json.loads((BANK / f'staged_d7_v2_{corp}_{a.suffix}.json').read_text(
            encoding='utf-8'))['results']
        for tag, row in r.items():
            t = (truth.get(tag) or {}).get('tset') or set()
            tr['n'] += 1
            hb = row.get('chosen') in t
            hv = (row.get('d7_v2') or {}).get('v2_chosen') in t
            tr['chosen_before'] += int(hb)
            tr['chosen_v2'] += int(hv)
            tl = (truth.get(tag) or {}).get('truth_has_L')
            if tl:
                tr['L_total'] += 1
                tr['L_before'] += int(hb)
                tr['L_v2'] += int(hv)
    out['synth_truth'] = tr
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1),
                           encoding='utf-8')
    for corp, c in out['corpora'].items():
        print('==', corp, 'n', c['n'], 'valid_adv', c['valid_adv'], c['actions'])
        print('   C:', c['c']['n_c'], c['c']['primary'])
        print('   cross:', c['c']['cross_subreason_x_exclass'])
        print('   excluded-better & among-adm gate ok:',
              c['c']['excluded_better_among_adm_gate_ok'],
              'fail:', c['c']['excluded_better_among_adm_gate_fail'])
        print('   v2 chosen changed vs r1:', len(c['chosen_changes_vs_r1']),
              [x['tag'] for x in c['chosen_changes_vs_r1']])
        print('   prod chosen/state changed vs r1:', len(c['prod_changes_vs_r1']))
    print('synth truth', tr)


if __name__ == '__main__':
    main()

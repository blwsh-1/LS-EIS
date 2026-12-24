# -*- coding: utf-8 -*-
"""分析 Stage D7 v2 Shadow 结果：动作/状态/命中率/关键谱明细。"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]


def _truth_map():
    import fit_models as fm
    by = {}
    for m, md in fm.MODELS.items():
        c = md.get('circuit') or md.get('spec')
        if c:
            try:
                k = fm._canon_circuit(str(c))
            except Exception:
                k = str(c)
            by.setdefault(k, set()).add(m)
    out = {}
    rows = [json.loads(l) for l in open(BANK / 'synth_140_20261220.jsonl',
                                        encoding='utf-8') if l.strip()]
    for r in rows:
        try:
            k = fm._canon_circuit(str(r.get('spec') or ''))
        except Exception:
            k = None
        tset = by.get(k, set())
        tl = any(any(str(x).startswith('L') and x[1:].isdigit()
                     for x in (fm.MODELS[t].get('param_names') or []))
                 for t in tset)
        out[r['id']] = dict(tset=tset, spec=r.get('spec'), truth_has_L=tl)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--in', dest='inp',
                    default=str(BANK / 'staged_d7_v2_shadow.json'))
    ap.add_argument('--out', default=str(BANK / 'staged_d7_v2_shadow_summary.json'))
    a = ap.parse_args()
    d = json.loads(Path(a.inp).read_text(encoding='utf-8'))
    res = d.get('results') or d
    truth = _truth_map()
    out = dict(meta=d.get('meta'), by_corpus={}, truth={}, rows=[])

    for corpus in ('real45', 'gaps20', 'synth140'):
        sub = {k: v for k, v in res.items()
               if (v.get('corpus') == corpus) and not v.get('error')}
        if not sub:
            continue
        acts = Counter()
        flags = Counter()
        state_chg = []
        chosen_chg = []
        for tag, r in sorted(sub.items()):
            d7 = r.get('d7_v2') or {}
            acts[d7.get('action')] += 1
            for fl in (d7.get('evidence_flags') or []):
                flags[fl] += 1
            if d7.get('chosen_model') != r.get('chosen'):
                chosen_chg.append([tag, r.get('chosen'), d7.get('chosen_model'),
                                   r.get('rwp_w_chosen'), r.get('v2_rwp_w'),
                                   d7.get('l_advantage', {}).get('best_L_vs_best_nonL_ratio')])
            if d7.get('reported_state') != r.get('state'):
                state_chg.append([tag, r.get('state'), d7.get('reported_state'),
                                  d7.get('v2_fit_state'), d7.get('action')])
            out['rows'].append(dict(
                corpus=corpus, tag=tag, chosen=r.get('chosen'),
                v2_chosen=d7.get('chosen_model'), state=r.get('state'),
                fit_state=d7.get('fit_state'),
                v2_fit_state=d7.get('v2_fit_state'),
                reported_state=d7.get('reported_state'),
                action=d7.get('action'), flags=d7.get('evidence_flags'),
                ratio=d7.get('l_advantage', {}).get('best_L_vs_best_nonL_ratio'),
                valid=d7.get('l_advantage', {}).get('l_advantage_valid'),
                inductive=d7.get('inductive_evidence'),
                rwp=r.get('rwp_w_chosen'), v2_rwp=r.get('v2_rwp_w'),
                bode=(d7.get('bode') or {}).get('hf_phase_deg'),
                n_pos_im=(d7.get('bode') or {}).get('n_pos_im'),
            ))
        out['by_corpus'][corpus] = dict(
            n=len(sub), actions=dict(acts), flags=dict(flags),
            chosen_changed=len(chosen_chg), chosen_changes=chosen_chg,
            state_changed=len(state_chg), state_changes=state_chg,
            invalid_advantage=sum(1 for r in sub.values()
                                  if not (r.get('d7_v2') or {}).get(
                                      'l_advantage', {}).get('l_advantage_valid', False)),
        )

    # synth truth metrics
    if any(v.get('corpus') == 'synth140' for v in res.values()):
        tr = dict(n=0, chosen_before=0, chosen_v2=0, accepted_before=0,
                  accepted_v2=0, admissible_v2=0, L_total=0,
                  L_before=0, L_v2=0, L_rollback=0, noL_total=0,
                  noL_before=0, noL_v2=0)
        for tag, r in res.items():
            if r.get('corpus') != 'synth140' or r.get('error'):
                continue
            trec = truth.get(tag) or {}
            t = trec.get('tset') or set()
            tr['n'] += 1
            ch = r.get('chosen')
            v2 = (r.get('d7_v2') or {}).get('chosen_model')
            st = r.get('state')
            rs = (r.get('d7_v2') or {}).get('reported_state')
            adm = set(r.get('admissible') or [])
            hb = ch in t
            hv = v2 in t
            tr['chosen_before'] += int(hb)
            tr['chosen_v2'] += int(hv)
            tr['accepted_before'] += int(hb and st in ('A', 'B'))
            tr['accepted_v2'] += int(hv and rs in ('A', 'B'))
            tr['admissible_v2'] += int(bool(t & adm))
            tl = bool(trec.get('truth_has_L'))
            if tl:
                tr['L_total'] += 1
                tr['L_before'] += int(hb)
                tr['L_v2'] += int(hv)
                if (r.get('d7_v2') or {}).get('l_rollback'):
                    tr['L_rollback'] += 1
            else:
                tr['noL_total'] += 1
                tr['noL_before'] += int(hb)
                tr['noL_v2'] += int(hv)
        out['truth'] = tr

    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1),
                           encoding='utf-8')
    print(json.dumps(dict(by_corpus=out['by_corpus'], truth=out['truth']),
                     ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()

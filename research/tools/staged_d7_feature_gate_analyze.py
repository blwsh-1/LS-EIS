# -*- coding: utf-8 -*-
"""分析 Stage D7 感抗特征门 shadow 结果：门开（staged_d7_feature_gate.json）
对基线（门关）的 chosen/state/rwp 变化 + synth140 真值命中。"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
REP = ROOT / 'research' / 'reports'

sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
import fit_models as fm  # noqa: E402


def _load(p, key='results'):
    d = json.loads(Path(p).read_text(encoding='utf-8'))
    return d.get(key, d) if isinstance(d, dict) else d


def _canon_map():
    by = {}
    for m, md in fm.MODELS.items():
        c = md.get('circuit') or md.get('spec')
        if c:
            try:
                k = fm._canon_circuit(str(c))
            except Exception:
                k = str(c)
            by.setdefault(k, set()).add(m)
    return by


def main():
    new = _load(BANK / 'staged_d7_feature_gate.json')
    base = {}
    sh = _load(BANK / 'staged_d6_slowtau_shadow.json')
    for tag, rec in sh.items():
        a = rec.get('auto') or {}
        base[tag] = dict(corpus='real45', sub=rec.get('corpus'),
                         chosen=a.get('chosen'), state=a.get('state'),
                         rwp=a.get('rwp_w_chosen'))
    for corpus, p in (('gaps20', REP / '_slowtau_gaps20.json'),
                      ('synth140', REP / '_slowtau_synth140.json')):
        for tag, rec in _load(p).items():
            base[tag] = dict(corpus=corpus, sub=corpus,
                             chosen=rec.get('chosen'), state=rec.get('state'),
                             rwp=rec.get('rwp_w_chosen'))

    truth = {}
    rows = [json.loads(l) for l in open(BANK / 'synth_140_20261220.jsonl',
                                        encoding='utf-8') if l.strip()]
    cmap = _canon_map()
    for r in rows:
        try:
            k = fm._canon_circuit(str(r.get('spec') or ''))
        except Exception:
            k = None
        tset = cmap.get(k, set())
        truth[r['id']] = dict(circuit=r.get('circuit'), spec=r.get('spec'),
                              tset=sorted(tset),
                              truth_has_L=any(
                                  any(str(x).startswith('L') and x[1:].isdigit()
                                      for x in (fm.MODELS[t].get('param_names') or []))
                                  for t in tset))

    out = dict(by_corpus={}, changed=[], truth={}, gate_stats={})
    chg_rows = []
    for tag, r in sorted(new.items()):
        if r.get('error'):
            continue
        b = base.get(tag) or {}
        old_ch, old_st, old_rw = b.get('chosen'), b.get('state'), b.get('rwp')
        new_ch, new_st, new_rw = r.get('chosen'), r.get('state'), r.get('rwp_w_chosen')
        corpus = r.get('corpus')
        d = out['by_corpus'].setdefault(corpus, dict(
            n=0, chosen_changed=0, state_changed=[], rwp_better=0, rwp_worse=0,
            gate_open=0, gate_closed=0, gate_closed_changed=0, errors=0))
        d['n'] += 1
        if r.get('inductive_evidence'):
            d['gate_open'] += 1
        else:
            d['gate_closed'] += 1
        ch_c = (old_ch != new_ch)
        st_c = (old_st != new_st)
        if ch_c:
            d['chosen_changed'] += 1
            if not r.get('inductive_evidence'):
                d['gate_closed_changed'] += 1
        if st_c:
            d['state_changed'].append([tag, old_st, new_st])
        if old_rw is not None and new_rw is not None:
            if new_rw < old_rw - 1e-9:
                d['rwp_better'] += 1
            elif new_rw > old_rw + 1e-9:
                d['rwp_worse'] += 1
        if ch_c or st_c or (old_rw is not None and new_rw is not None
                            and abs(new_rw - old_rw) > 1e-6) or (
                r.get('admissible') is not None and False):
            chg_rows.append(dict(
                tag=tag, corpus=corpus, sub=r.get('sub'),
                gate=r.get('inductive_evidence'), ft=r.get('ft'),
                old=dict(chosen=old_ch, state=old_st, rwp=old_rw),
                new=dict(chosen=new_ch, state=new_st, rwp=new_rw,
                         bic=r.get('bic_chosen'),
                         admissible=r.get('admissible'),
                         note=r.get('state_note')),
                new_adm=r.get('admissible')))
    out['changed'] = chg_rows
    out['gate_stats'] = dict(
        total_open=sum(1 for r in new.values() if r.get('inductive_evidence')),
        total_closed=sum(1 for r in new.values() if not r.get('inductive_evidence')))

    # synth140 truth hit
    tr = dict(before=0, after=0, n=0, by_gate={}, by_truthL={})
    for tag, r in sorted(new.items()):
        if r.get('corpus') != 'synth140':
            continue
        t = truth.get(tag) or {}
        tset = set(t.get('tset') or [])
        b = base[tag]
        hb = (b.get('chosen') in tset) if tset else None
        ha = (r.get('chosen') in tset) if tset else None
        g = bool(r.get('inductive_evidence'))
        key = ('open' if g else 'closed')
        d = tr['by_gate'].setdefault(key, dict(n=0, before=0, after=0))
        d['n'] += 1
        d['before'] += int(bool(hb))
        d['after'] += int(bool(ha))
        tl = bool(t.get('truth_has_L'))
        d2 = tr['by_truthL'].setdefault(('L' if tl else 'noL') + '_' + key,
                                       dict(n=0, before=0, after=0))
        d2['n'] += 1
        d2['before'] += int(bool(hb))
        d2['after'] += int(bool(ha))
        tr['n'] += 1
        tr['before'] += int(bool(hb))
        tr['after'] += int(bool(ha))
    out['truth'] = tr

    (BANK / 'staged_d7_feature_gate_summary.json').write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')

    print('=== by_corpus ===')
    for c, d in out['by_corpus'].items():
        print(c, {k: v for k, v in d.items() if k != 'state_changed'},
              'state_changed=', d['state_changed'])
    print('gate stats', out['gate_stats'])
    print('=== changed rows (%d) ===' % len(chg_rows))
    for r in chg_rows:
        print('%-6s %-42s gate=%s | %s/%s/%s -> %s/%s/%s' % (
            r['corpus'], r['tag'][:42], r['gate'],
            r['old']['chosen'], r['old']['state'], r['old']['rwp'],
            r['new']['chosen'], r['new']['state'], r['new']['rwp']))
        print('      ft', r['ft'])
        print('      note', (r['new']['note'] or '')[:160])
    print('=== synth140 truth hit ===')
    print(json.dumps(tr, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()

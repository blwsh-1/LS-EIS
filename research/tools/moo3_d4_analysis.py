# -*- coding: utf-8 -*-
"""Stage D4：截断敏感性分析的汇总统计（读 moo3_d4_light/fits，输出 JSON + 控制台）。"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
SCHEMES = ['orig', 'drop_lo1', 'drop_lo2', 'drop_lo3', 'drop_hi3', 'drop_hi6']


def load(n):
    return json.loads((BANK / n).read_text(encoding='utf-8'))


def rel_drift(p0, p1):
    out = {}
    for k, v in (p0 or {}).items():
        if k not in (p1 or {}):
            continue
        a, b = v, p1[k]
        if a is None or b is None:
            continue
        try:
            a = float(a); b = float(b)
        except Exception:
            continue
        if abs(a) < 1e-12:
            continue
        out[k] = abs(b - a) / abs(a)
    return out


def main():
    light = load('moo3_d4_light.json')
    fits = load('moo3_d4_fits.json')['results']
    tags = list(light['spectra'])
    out = dict(stable_all={}, per_scheme={}, drift={}, new_models={},
               diagnostics={})
    for kind in ('V', 'AUTO'):
        stable = []
        for t in tags:
            chs = [(fits.get('%s|%s|%s' % (s, t, kind)) or {}).get('chosen')
                   for s in SCHEMES]
            sts = [(fits.get('%s|%s|%s' % (s, t, kind)) or {}).get('state')
                   for s in SCHEMES]
            if len(set(chs)) == 1:
                stable.append(t)
            # 参数漂移（同 chosen 模型相对 orig）
            r0 = fits.get('orig|%s|%s' % (t, kind)) or {}
            base_ch = r0.get('chosen')
            worst = dict(param=None, rel=0.0, scheme=None, model=base_ch)
            for s in SCHEMES[1:]:
                r = fits.get('%s|%s|%s' % (s, t, kind)) or {}
                if r.get('chosen') != base_ch:
                    continue
                d = rel_drift(r0.get('chosen_params'), r.get('chosen_params'))
                for k, v in d.items():
                    if v > worst['rel']:
                        worst = dict(param=k, rel=round(v, 4), scheme=s,
                                     model=base_ch)
            out['drift'].setdefault(kind, {})[t] = worst
        out['stable_all'][kind] = stable
        for s in SCHEMES[1:]:
            rec = dict(
                chosen_chg=0, state_chg=0, chg_tags=[], state_tags=[],
                rwp_worse5=0, rwp_better5=0, rwp_worse_tags=[],
                rwp_better_tags=[], none_rwp=0)
            for t in tags:
                a = fits.get('orig|%s|%s' % (t, kind)) or {}
                b = fits.get('%s|%s|%s' % (s, t, kind)) or {}
                if a.get('error') or b.get('error'):
                    rec['none_rwp'] += 1
                    continue
                if a.get('chosen') != b.get('chosen'):
                    rec['chosen_chg'] += 1
                    rec['chg_tags'].append(t)
                if a.get('state') != b.get('state'):
                    rec['state_chg'] += 1
                    rec['state_tags'].append([t, a.get('state'), b.get('state')])
                ra, rb = a.get('rwp_w_chosen'), b.get('rwp_w_chosen')
                if ra and rb:
                    if rb / ra > 1.05:
                        rec['rwp_worse5'] += 1
                        rec['rwp_worse_tags'].append([t, ra, rb])
                    elif rb / ra < 0.95:
                        rec['rwp_better5'] += 1
                        rec['rwp_better_tags'].append([t, ra, rb])
            out['per_scheme'].setdefault(kind, {})[s] = rec
    # 新增候选（V 族内含 V-K1-ZARC-Ws / V-K2-ZARC-W）
    for s in SCHEMES:
        chosen_new = []
        pass_ws = pass_k2 = 0
        for t in tags:
            r = fits.get('%s|%s|V' % (s, t)) or {}
            nm = r.get('new_models') or {}
            if r.get('chosen') in ('V-K1-ZARC-Ws', 'V-K2-ZARC-W'):
                chosen_new.append(t)
            for m, key in (('V-K1-ZARC-Ws', 'pass_ws'), ('V-K2-ZARC-W', 'pass_k2')):
                x = nm.get(m) or {}
                if x.get('rwp_w') is not None and not x.get('hard'):
                    if m == 'V-K1-ZARC-Ws':
                        pass_ws += 1
                    else:
                        pass_k2 += 1
        cnt_ws = 0
        for t in tags:
            r = fits.get('%s|%s|V' % (s, t)) or {}
            x = (r.get('new_models') or {}).get('V-K1-ZARC-Ws') or {}
            if x.get('rwp_w') is not None:
                cnt_ws += 1
        out['new_models'][s] = dict(chosen=chosen_new, pass_ws=pass_ws,
                                    pass_k2=pass_k2, fit_ws=cnt_ws)
    # AUTO 的 diagnostics 统计
    for s in SCHEMES:
        c = Counter()
        for t in tags:
            r = fits.get('%s|%s|AUTO' % (s, t)) or {}
            d = r.get('diagnostics') or {}
            c['win_ins'] += int(bool(d.get('window_insufficient')))
            c['win_risk'] += int(bool(d.get('window_risk_candidate_seen')))
            c['param'] += int(bool(d.get('parameter_nonidentifiable')))
        out['diagnostics'][s] = dict(c)
    p = BANK / 'moo3_d4_analysis.json'
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    # console summary
    for kind in ('V', 'AUTO'):
        print('====', kind, 'stable_all', len(out['stable_all'][kind]), '/', len(tags))
        for s in SCHEMES[1:]:
            r = out['per_scheme'][kind][s]
            print(' ', s, 'chosen_chg', r['chosen_chg'], r['chg_tags'],
                  'state_chg', r['state_chg'], 'worse5', r['rwp_worse5'],
                  r['rwp_worse_tags'], 'better5', r['rwp_better5'],
                  r['rwp_better_tags'])
        for t in tags:
            w = out['drift'][kind][t]
            if w['rel'] > 0.5:
                print('   drift>50%:', t, w)
    print('=== new models')
    for s in SCHEMES:
        print(' ', s, out['new_models'][s])
    print('=== diagnostics')
    for s in SCHEMES:
        print(' ', s, out['diagnostics'][s])
    print('wrote', p)


if __name__ == '__main__':
    main()

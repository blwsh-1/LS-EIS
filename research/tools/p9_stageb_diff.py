# -*- coding: utf-8 -*-
"""Stage B 归档比对（只读，不改任何数据/代码）。

对比旧 P9 归档（route_auto_*_p9.json）与 Stage B 归档（route_auto_*_p9_stageb.json），
输出 chosen/state/rwp 变化、早停集合、搜索边界字段、批次规模与耗时统计。

用法：
    python research/tools/p9_stageb_diff.py [--tag synth140|gaps20|real22|all]
"""
from __future__ import annotations

import argparse
import json
import statistics as st
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SB = ROOT / 'research' / 'synth_bank'


def load(fn):
    """归档均为 {id: entry} 的 dict。"""
    return json.loads((SB / fn).read_text(encoding='utf-8'))


def diff_one(old_fn, new_fn, label):
    o = load(old_fn)
    n = load(new_fn)
    print('=' * 72)
    print(label)
    print('spectra:', len(o), len(n), 'ids equal:', set(o) == set(n))
    chg, stg, rwg = [], [], []
    for k in o:
        if k not in n:
            continue
        a, b = o[k], n[k]
        if a.get('chosen') != b.get('chosen'):
            chg.append((k, a.get('chosen'), a.get('state'), a.get('rwp_w_chosen'),
                        b.get('chosen'), b.get('state'), b.get('rwp_w_chosen')))
        if a.get('state') != b.get('state'):
            stg.append((k, a.get('state'), b.get('state')))
        ra, rb = a.get('rwp_w_chosen'), b.get('rwp_w_chosen')
        if ra is not None and rb is not None and abs(ra - rb) > 1e-4:
            rwg.append((k, ra, rb))
    print('chosen changed:', len(chg))
    for t in chg:
        print('   %s %s/%s/%s -> %s/%s/%s' % t)
    print('state changed:', len(stg))
    for t in stg:
        print('   %s %s -> %s' % t)
    print('rwp changed (>1e-4):', len(rwg))
    for t in rwg:
        print('   %s %s -> %s' % t)

    def ro(x):
        return (x.get('route') or {})

    eo = {k for k in o if ro(o[k]).get('early_stop')}
    en = {k for k in n if ro(n[k]).get('early_stop')}
    print('early_stop old/new:', len(eo), len(en), 'add:', sorted(en - eo),
          'remove:', sorted(eo - en))
    print('escalated old/new:',
          sum(1 for k in o if ro(o[k]).get('escalated')),
          sum(1 for k in n if ro(n[k]).get('escalated')))
    for lbl, d in (('old', o), ('new', n)):
        rows = list(d.values())
        sf = Counter(ro(x).get('selected_from') for x in rows)
        sc = Counter(ro(x).get('search_scope') for x in rows)
        cp = Counter(ro(x).get('search_complete') for x in rows)
        b1n = Counter(ro(x).get('batch1_n') for x in rows)
        b2n = Counter(ro(x).get('batch2_n') for x in rows)
        af = sum((ro(x).get('actual_fits') or 0) for x in rows)
        re = sum((ro(x).get('reuse_hits') or 0) for x in rows)
        secs = sum(x.get('secs') or 0 for x in rows)
        print(' %s from=%s scope=%s complete=%s' % (lbl, dict(sf), dict(sc), dict(cp)))
        print('   b1n=%s b2n=%s actual=%d reuse=%d secs=%.1f'
              % (dict(b1n), dict(b2n), af, re, secs))
    # 分组耗时中位数
    for lbl, d in (('old', o), ('new', n)):
        g = {'first': [], 'early': [], 'full': []}
        for x in d.values():
            rt = ro(x)
            if rt.get('early_stop'):
                g['early'].append(x.get('secs') or 0)
            elif rt.get('selected_from') == 'first' and not rt.get('escalated'):
                g['first'].append(x.get('secs') or 0)
            else:
                g['full'].append(x.get('secs') or 0)
        print(' %s medians: %s' % (lbl, {k: (len(v), round(st.median(v), 2) if v else None)
                                         for k, v in g.items()}))
    return dict(chosen=chg, state=stg, rwp=rwg)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--tag', default='all')
    a = ap.parse_args(argv)
    if a.tag in ('all', 'gaps20'):
        diff_one('route_auto_gaps20_p9.json', 'route_auto_gaps20_p9_stageb.json',
                 'gaps20: old -> Stage B')
    if a.tag in ('all', 'synth140'):
        diff_one('route_auto_synth140_p9.json',
                 'route_auto_synth140_p9_stageb.json',
                 'synth140: old -> Stage B')
    if a.tag in ('all', 'real22'):
        diff_one('route_auto_real22_p9.json', 'route_auto_real22_p9_stageb.json',
                 'real22: old -> Stage B')


if __name__ == '__main__':
    main()

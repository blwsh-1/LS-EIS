# -*- coding: utf-8 -*-
"""Q12/Q13 结构等价审计 / 真值标签 / universe 一致性（纯静态，不拟合）。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / 'app' / 'panel', ROOT / 'app',
          ROOT / 'research' / 'tools'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


def test_equiv_canonical_pairs():
    import equiv_audit as ea
    c1, _ = ea.canonical_of('R + (Qw|(R+RL))')
    c2, _ = ea.canonical_of('R+(Q|(R+(L|R)))')
    assert c1 == c2, (c1, c2)
    # 真值 nested1/p03 精确匹配 N-nested2-R；p40 是唯一缺口
    t1, _ = ea.canonical_of('R+(Q|(R+(Q|R)))')
    t2, _ = ea.canonical_of('R+(Q|(R+(R|Q)))')
    assert t1 == t2
    import fit_models as fm
    import ls_topo
    c_n, _ = ea.canonical_of(fm.MODELS['N-nested2-R']['circuit'])
    assert t1 == c_n


def test_truth_labels_and_universe():
    d = json.load(open(ROOT / 'research' / 'synth_bank' /
                       'synth_truth_labels.json', encoding='utf-8'))
    cnt = d['meta']['counts']
    assert sum(cnt.values()) == 140
    assert cnt.get('identifiable_truth') == 94
    assert cnt.get('no_library_model') == 10
    u = json.load(open(ROOT / 'research' / 'synth_bank' /
                       'universe_consistency.json', encoding='utf-8'))
    assert u['meta']['ok'] is True
    assert u['meta']['universe_n'] == 76
    dups = [g['models'] for g in u['duplicate_groups_in_universe']]
    assert ['P-arcLpar', 'T17_bmdrt_nested1'] in dups

# -*- coding: utf-8 -*-
"""模型注册表（model_registry）测试：U0=76、universe hash、别名折叠、父子边、退化恒等式。"""
from __future__ import annotations

import hashlib
import re
import sys
from collections import Counter
from pathlib import Path

import numpy as np

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import fit_models as fm        # noqa: E402
import model_registry as mr    # noqa: E402


def test_universe_v0_composition():
    u = mr.universe()
    assert len(u) == 76, len(u)
    assert len(set(u)) == 76
    fam = Counter(fm.name_family(m) for m in u)
    assert fam == Counter({'V': 22, 'NA': 8, 'P': 13, 'X': 33}), fam
    assert 'V-K1-ZARC-L' in u and 'V-K4-ZARC-L' in u
    for m in u:
        assert mr.canonical(m) == m, m
    assert 'X-RSER-K1-ZARC-W' not in u      # 别名不进 U0
    assert 'N-nested1-W' in u
    try:
        mr.universe('univ_v9')
        raise AssertionError('未知版本应报错')
    except ValueError:
        pass


def test_universe_id_stable_and_hash():
    uid = mr.universe_id()
    assert re.fullmatch(r'univ_v0:[0-9a-f]{12}', uid), uid
    h = hashlib.sha1('\n'.join(sorted(mr.universe()))
                     .encode('utf-8')).hexdigest()[:12]
    assert uid == 'univ_v0:' + h
    assert mr.universe_id() == uid and mr.universe_id('univ_v0') == uid


def test_alias_canonicalization():
    assert mr.canonical('X-RSER-K1-ZARC-W') == 'N-nested1-W'
    assert mr.canonical('X-RSER-K1-ZARC-Wo') == 'N-nested1-Wo'
    assert mr.canonical('N-nested1-W') == 'N-nested1-W'
    assert mr.canonical('M1_Rs_RctCPE') == 'V-K1-ZARC'
    assert mr.canonical('T05_RQ_Wo') == 'V-K1-ZARC-Wo'
    assert mr.canonical('NO-SUCH') == 'NO-SUCH'
    assert mr.is_alias('X-RSER-K1-ZARC-W') and not mr.is_alias('V-K1-ZARC')
    cls = mr.equivalent_class('N-nested1-W')
    assert cls[0] == 'N-nested1-W' and 'X-RSER-K1-ZARC-W' in cls
    assert len(cls) == 2, cls
    cls_v = mr.equivalent_class('V-K1-ZARC')
    assert cls_v[0] == 'V-K1-ZARC'
    assert 'M1_Rs_RctCPE' in cls_v and 'T03_RQ' in cls_v, cls_v


def test_edges_children_parents_neighbors():
    e = mr.edges()
    cnt = Counter(k for _, _, k in e)
    assert len(e) == 88, len(e)
    assert cnt == Counter({'add_arc': 24, 'add_diffusion': 24, 'add_L': 16,
                           'x_qser': 12, 'x_rser': 12}), cnt
    assert all(mr.canonical(p) == p and mr.canonical(c) == c
               for p, c, _ in e)
    ch = mr.children('V-K1-ZARC')
    assert ch == sorted([
        'V-K2-ZARC', 'V-K1-ZARC-W', 'V-K1-ZARC-Ws', 'V-K1-ZARC-Wo',
        'V-K1-ZARC-L', 'X-QSER-K1-ZARC-W', 'X-QSER-K1-ZARC-Ws',
        'X-QSER-K1-ZARC-Wo', 'N-nested1-W', 'N-nested1-Ws',
        'N-nested1-Wo',
    ]), ch
    assert 'X-RSER-K1-ZARC-W' not in ch
    assert mr.parents('V-K2-ZARC') == ['V-K1-ZARC']
    assert mr.parents('N-nested1-W') == ['V-K1-ZARC']
    assert mr.edge_kind('V-K1-ZARC', 'V-K1-ZARC-W') == 'add_diffusion'
    assert mr.edge_kind('V-K1-ZARC', 'X-QSER-K1-ZARC-W') == 'x_qser'
    assert mr.edge_kind('V-K1-ZARC', 'N-nested1-W') == 'x_rser'
    assert mr.edge_kind('V-K1-ZARC', 'P-arcRL') is None
    nb = mr.neighbors('V-K2-ZARC')
    assert nb == sorted(set(mr.children('V-K2-ZARC'))
                        | {'V-K1-ZARC'}), nb
    # 别名输入按规范名解释
    assert mr.children('X-RSER-K1-ZARC-W') == []
    # 无已验证映射的族（P/NA 顶层）不乱连边
    assert mr.neighbors('P-arcRL') == []


def test_degenerate_map_and_identity():
    assert mr.validate() == []
    p = np.array([8.0, 50.0, 2e-3, 0.88])
    q = mr.degenerate_map('V-K1-ZARC', 'V-K1-ZARC-L', p)
    assert q is not None and q.size == 5 and q[-1] == 0.0
    assert q[:4].tolist() == p.tolist()
    assert mr.degenerate_map('V-K1-ZARC', 'P-arcRL', p) is None
    assert mr.degenerate_map('V-K1-ZARC', 'V-K3-ZARC', p) is None
    assert mr.degenerate_map('V-K1-ZARC', 'V-K1-ZARC-L', [1.0]) is None
    probs = mr.verify_mappings(n=3)
    assert probs == [], probs[:5]

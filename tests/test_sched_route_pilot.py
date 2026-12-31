# -*- coding: utf-8 -*-
"""P3 接线 pilot（sched_route_pilot）摘要口径测试。

只验 summarize 的判定（on==shadow_sched、相对 prod 的变化与差值），不跑拟合。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app'),
           str(_ROOT / 'research' / 'tools')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import sched_route_pilot as rp   # noqa: E402


def _rec(prod, shadow, on, *, wall=10.0):
    pch, pb, pst = prod
    sch, sb, sst = shadow
    och, ob, ost = on
    return dict(
        ok=True, error=None,
        shadow=dict(
            chosen=pch, state=pst, bic=pb, rwp_w=1.0, wall_s=wall,
            prod=dict(chosen=pch, state=pst, bic=pb, rwp_w=1.0),
            shadow_sched=dict(
                chosen=sch, state=sst, bic=sb,
                same_chosen=(sch == pch),
                bic_delta=(round(sb - pb, 2) if sb is not None else None),
                l0_elapsed_s=4.0, l1_elapsed_s=5.0, truncated=False),
            shadow_error=None),
        on=dict(chosen=och, state=ost, bic=ob, rwp_w=1.0, wall_s=wall,
                on=dict(chosen=och, state=ost, bic=ob, rwp_w=1.0,
                        policy='sched', sched_mode='on',
                        coverage_claim='覆盖：声明全集共 76 个规范模型',
                        export_claim_col='覆盖：声明全集共 76 个规范模型',
                        sched=dict(truncated=False))),
    )


def test_summarize_route_pilot():
    items = {
        'same': _rec(('V-K1-ZARC', -100.0, 'A'), ('V-K1-ZARC', -100.0, 'A'),
                     ('V-K1-ZARC', -100.0, 'A')),
        'better': _rec(('P-arcRL', -100.0, 'B'),
                       ('X-QSER-K1-ZARC-W', -110.0, 'B'),
                       ('X-QSER-K1-ZARC-W', -110.0, 'B')),
        'worse': _rec(('N-nested1-Wo', -400.0, 'C'),
                      ('V-K1-ZARC-Wo', -395.0, 'C'),
                      ('V-K1-ZARC-Wo', -395.0, 'C')),
        'wired_off': _rec(('V-K1-ZARC', -100.0, 'A'),
                          ('N-nested2-Qb', -150.0, 'B'),
                          ('N-nested2-Qb', -150.0, 'B')),
    }
    # wired_off：prod 与 shadow 的 shadow_sched 不一致不算 diff——diff 只看 on vs shadow_sched
    s = rp.summarize(items)
    assert s['n'] == 4 and s['n_ok'] == 4 and s['n_failed'] == 0
    assert s['shadow_errors'] == 0
    assert s['on_eq_shadow'] == 4 and s['on_shadow_diffs'] == []
    assert s['n_changed_vs_prod'] == 3        # same 不变；其余三条 chosen/差值不同
    assert s['better'] == 2 and s['worse'] == 1
    assert s['min_delta'] == -50.0 and s['max_delta'] == 5.0
    assert s['on_truncated'] == [] and s['shadow_truncated'] == []
    assert s['policy_bad'] == [] and s['claim_bad'] == []
    assert s['on_wall_mean'] == 10.0 and s['l0_mean'] == 4.0

    # on 与影子结论不一致（chosen 不同）必须被点名
    bad = dict(items)
    bad['better'] = _rec(('P-arcRL', -100.0, 'B'),
                         ('X-QSER-K1-ZARC-W', -110.0, 'B'),
                         ('V-K2-ZARC-W', -110.0, 'B'))
    s2 = rp.summarize(bad)
    assert s2['on_eq_shadow'] == 3
    assert [d['tag'] for d in s2['on_shadow_diffs']] == ['better']
    assert s2['on_shadow_diffs'][0]['kind'] == 'on!=shadow'

    # policy 不是 sched / claim 缺列 → 审计项点名
    bad2 = dict(items)
    r = _rec(('V-K1-ZARC', -100.0, 'A'), ('V-K1-ZARC', -100.0, 'A'),
             ('V-K1-ZARC', -100.0, 'A'))
    r['on']['on']['policy'] = 'p9_v1'
    r['on']['on']['export_claim_col'] = ''
    bad2['same'] = r
    s3 = rp.summarize(bad2)
    assert s3['policy_bad'] == ['same'] and s3['claim_bad'] == ['same']

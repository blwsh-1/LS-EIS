# -*- coding: utf-8 -*-
"""shadow 记分板（shadow_scoreboard）口径测试：扫描 blob / state、降级与差错点名。"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app'),
           str(_ROOT / 'research' / 'tools')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import shadow_scoreboard as sb   # noqa: E402


def _shadow(prod, shadow, state_p='C', state_s='C', truncated=False):
    return dict(mode='shadow', chosen=shadow[0] if shadow else None,
                state=state_s, bic=(shadow[1] if shadow else None),
                truncated=truncated, l0_elapsed_s=20.0, l1_elapsed_s=15.0,
                total_s=35.0, same_chosen=bool(prod and shadow
                                               and prod[0] == shadow[0]),
                bic_delta=(round(shadow[1] - prod[1], 2)
                           if prod and shadow else None),
                prod=dict(chosen=prod[0], state=state_p, bic=prod[1]))


def test_shadow_row_and_summarize():
    recs = {
        'same': dict(name='same', route=dict(shadow_sched=_shadow(
            ('V-K1-ZARC', -100.0), ('V-K1-ZARC', -100.0)))),
        'regress': dict(name='regress', route=dict(shadow_sched=_shadow(
            ('N-nested2-R', -1053.87), ('V-K2-ZARC-Wo', -1053.23),
            state_p='A', state_s='C'))),
        'better': dict(name='better', route=dict(shadow_sched=_shadow(
            ('P-arcRL', -830.92), ('V-K4-ZARC-L', -1440.96),
            state_p='C', state_s='A'))),
        'bigworse': dict(name='bigworse', route=dict(shadow_sched=_shadow(
            ('V-K1-ZARC', -100.0), ('V-K1-RC', -92.0), truncated=True))),
        'err': dict(name='err', route=dict(shadow_sched=dict(
            mode='shadow', error='ValueError: boom'))),
        'none': dict(name='none', route=dict(token='AUTO')),
    }
    rows = []
    for k, r in recs.items():
        row = sb.shadow_row(r, source=k)
        if row is not None:
            rows.append(row)
        assert (row is None) == (k == 'none')
    s = sb.summarize(rows)
    assert s['n'] == 5 and s['n_error'] == 1
    assert s['same_chosen'] == 1 and s['changed'] == 3
    assert s['bic_better'] == 1 and s['bic_worse'] == 2
    assert s['bic_delta_max_improve'] == -610.04
    assert s['bic_delta_max_worsen'] == 8.0
    # 大变化不看方向：改善 -610 与变差 +8 都算 |ΔBIC|>6
    assert s['n_big_delta'] == 2 and s['big_delta_tags'] == ['better', 'bigworse']
    assert s['n_state_regress'] == 1
    assert s['state_regress_tags'] == ['regress']
    assert s['n_state_improve'] == 1
    assert s['n_truncated'] == 1
    assert set(s['need_review_tags']) == {'regress', 'bigworse', 'better'}
    assert 'same' not in s['need_review_tags']
    # 变差 +0.64 但降级也要被 need_review 点名
    row = sb.shadow_row(dict(name='r2', route=dict(shadow_sched=_shadow(
        ('N-nested2-R', -1053.87), ('V-K2-ZARC-Wo', -1053.23),
        state_p='A', state_s='C'))))
    assert row['bic_delta'] == 0.64 and row['state_dir'] == 'regress'
    assert row['need_review'] is True
    # A↔B 同属可采纳档：不算 state 升降（A→B 只是多出等价候选）
    row_ab = sb.shadow_row(dict(name='ab', route=dict(shadow_sched=_shadow(
        ('V-K1-ZARC', -100.0), ('V-K1-ZARC', -100.0),
        state_p='A', state_s='B'))))
    assert row_ab['state_dir'] == 'same' and row_ab['need_review'] is False


def test_load_records_blob_and_state(tmp_path=None):
    td = tempfile.mkdtemp(prefix='sb_')
    ws = Path(td)
    (ws / 'results').mkdir()
    blob = dict(name='blob1',
                route=dict(shadow_sched=_shadow(('V-K1-ZARC', -100.0),
                                                ('V-K1-ZARC', -100.0))))
    (ws / 'results' / 'aa.json').write_text(json.dumps(blob), encoding='utf-8')
    inline = dict(name='inline1', fits={'V-K1-ZARC': {}},
                  route=dict(shadow_sched=_shadow(('V-K1-ZARC', -100.0),
                                                  ('N-nested2-Qb', -140.0),
                                                  state_p='C', state_s='B')))
    st = dict(results={
        'r1': inline,
        'r2': {'_ref': 'x' * 32, 'id': 'r2', 'chosen': 'V-K1-ZARC'}})
    (ws / 'state.json').write_text(json.dumps(st), encoding='utf-8')
    res = sb.run(workspace=str(ws))
    s = res['summary']
    assert s['records_scanned'] == 2 and s['n'] == 2
    assert s['same_chosen'] == 1 and s['changed'] == 1
    assert s['bic_better'] == 1 and s['n_state_improve'] == 1
    # --files 直读：单条记录或含 results 的包装文件都支持
    one = ws / 'one.json'
    one.write_text(json.dumps(blob), encoding='utf-8')
    pack = ws / 'pack.json'
    pack.write_text(json.dumps(dict(results={'k': inline})), encoding='utf-8')
    r2 = sb.run(files=[str(one), str(pack)])
    assert r2['summary']['n'] == 2

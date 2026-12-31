# -*- coding: utf-8 -*-
"""sched_eval 数据集（规格 §10.1 A/B/D）与摘要字段测试。

只测装载口径与摘要拼装，不跑真实拟合（重活在 research/tools/sched_eval.py）。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app'),
           str(_ROOT / 'research' / 'tools')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import sched_eval as se   # noqa: E402


def test_dataset_loaders_and_tags():
    m = se.load_dataset('moo3')
    r = se.load_dataset('real22')
    s = se.load_dataset('stress')
    assert len(m) == 14 and len(r) == 22 and len(s) == 6
    assert se.dataset_tags('moo3') == list(m.keys())
    assert se.dataset_tags('real22') == list(r.keys())
    assert se.dataset_tags('stress') == list(s.keys()) == [t for _, _, t in se.STRESS]
    # 每条都是 (f, zre, zim) 且等长（频点单调，方向不强求：fit_pipeline 内部 argsort）
    for ds in (m, r, s):
        for tag, (f, zre, zim) in ds.items():
            assert len(f) == len(zre) == len(zim) >= 20, tag
            sgn = 1 if f[1] > f[0] else -1
            assert all(sgn * (f[i + 1] - f[i]) > 0
                       for i in range(len(f) - 1)), tag
    # 未知数据集显式报错
    for fn in (se.load_dataset, se.dataset_tags):
        try:
            fn('nope')
        except KeyError:
            pass
        else:
            raise AssertionError('unknown dataset should raise')


def test_stress_points_to_same_arrays():
    m = se.load_dataset('moo3')
    r = se.load_dataset('real22')
    s = se.load_dataset('stress')
    a, b = s['epox-0.7'], m['MoO3-环氧化-0.7V']
    assert all(list(a[i]) == list(b[i]) for i in range(3))
    a, b = s['state-III'], r['z3633835:EIS_state_III_25C01__first']
    assert all(list(a[i]) == list(b[i]) for i in range(3))
    assert 'z15422339:ID01' in r and '21700-ID01' in s


def test_real_sign_convention_and_window():
    """real_eis standard 口径：zim 直接给 fit_spectrum（容性为负），不取反。"""
    r = se.load_dataset('real22')
    f, zre, zim = r['z15422339:ID01']
    assert len(f) == 44
    assert sum(1 for v in zim if v < 0) > len(zim) * 0.6
    # 21700 窗口 0.05 Hz–10 kHz（规格 §10.1 「44 点」）
    assert abs(min(f) - 0.05) < 1e-6 and abs(max(f) - 10000.0) < 1e-3
    # bio 域外：频率上探到 MHz
    fb, _, _ = r['z15795175:ID0001']
    assert max(fb) > 1e6
    # MoO3 口径：nzim 取负后 zim 为负（容性）
    fm_, _, zm = se.load_dataset('moo3')['MoO3-环氧化-0.7V']
    assert sum(1 for v in zm if v < 0) > len(zm) * 0.6


def _fake_rec():
    """最小三路记录：oracle 两个可采纳（V/N），sched 选 V、L1 只含 V/K1 与 X。"""
    om = {
        'V-K1-ZARC': dict(bic=-100.0, rwp_w=1.0, passed=True, hard=[],
                          skipped=False, converged=True),
        'N-nested1-W': dict(bic=-101.0, rwp_w=1.1, passed=True, hard=[],
                            skipped=False, converged=True),
        'X-QSER-K1-ZARC-W': dict(bic=-90.0, rwp_w=1.5, passed=False,
                                 hard=['x'], skipped=False, converged=True),
    }
    return dict(tag='t', ok=True,
                oracle=dict(chosen='N-nested1-W', state='A', rwp_w=1.0,
                            bic=-101.0, wall_s=1.0, n_pass=2, n_ok=3,
                            models=om),
                sched=dict(chosen='V-K1-ZARC', state='A', rwp_w=1.0,
                           bic=-100.0, wall_s=2.0, actual_fits=5,
                           l1_pool=['V-K1-ZARC', 'N-nested1-W'],
                           l0_elapsed_s=0.5, l1_elapsed_s=1.5,
                           truncated=False, n_l0_failed=0,
                           models={k: dict(v) for k, v in om.items()}),
                prod=dict(chosen='V-K1-ZARC', state='A', rwp_w=1.0,
                          bic=-100.0, wall_s=3.0, actual_fits=7,
                          models={k: dict(v) for k, v in om.items()}))


def test_summarize_new_fields():
    sm = se.summarize({'t': _fake_rec()})
    assert sm['n_tags'] == 1 and sm['silent_miss_total'] == 0
    assert sm['admissible_recall_mean'] == 1.0
    assert sm['regret_bic_median'] == 1.0 and sm['regret_bic_max'] == 1.0
    assert sm['regret_rwp_median'] == 0.0
    # 族偏置：oracle 可采纳 1V+1NA；L1 含 1V+1NA → 两族均为 1.0
    assert sm['family_bias']['V'] == 1.0 and sm['family_bias']['NA'] == 1.0
    # 无 oracle 可采纳样本的族不定义偏置（不给伪 0）
    assert 'P' not in sm['family_bias'] and 'X' not in sm['family_bias']
    # 起点比与截断/失败统计
    assert sm['fits']['prod_mean'] == 7.0 and sm['fits']['sched_mean'] == 5.0
    assert abs(sm['fits']['ratio'] - 0.71) < 0.01
    assert sm['truncated_tags'] == [] and sm['l0_failed_max'] == 0
    assert sm['failed_tags'] == []
    # 无 oracle 的计时表（tasks=prod,sched）：仍是合法摘要
    rec = _fake_rec()
    rec.pop('oracle')
    sm2 = se.summarize({'t': rec})
    assert sm2['n_tags'] == 0 and sm2['wall']['ratio'] == round(2.0 / 3.0, 2)


def test_oracle_key_auto_prefers_policy():
    """R1：--oracle-key 默认 auto——有 oracle_policy 用它，否则退回 oracle。"""
    import copy
    r = _fake_rec()
    # 理想 oracle：X-QSER 更优（-120）且通过硬门，但没进 L1 → silent 1
    r['oracle']['models']['X-QSER-K1-ZARC-W'] = dict(
        bic=-120.0, rwp_w=0.8, passed=True, hard=[], skipped=False,
        converged=True)
    m_auto = se.metrics_for(copy.deepcopy(r), 'auto')
    assert m_auto['silent_miss'] == 1 and m_auto['admissible_recall'] is False
    # policy oracle（C4 剪掉 X-QSER）：最优回到 N-nested1-W → sched 选 V 在 ΔBIC≤6 内
    rp = copy.deepcopy(r)
    rp['oracle_policy'] = copy.deepcopy(r['oracle'])
    rp['oracle_policy']['models'].pop('X-QSER-K1-ZARC-W')
    m_pol = se.metrics_for(copy.deepcopy(rp), 'auto')
    assert m_pol['silent_miss'] == 0 and m_pol['admissible_recall'] is True
    assert m_pol['oracle_best_admissible'] == 'N-nested1-W'
    # 显式传 oracle 仍可取回理想口径
    m_ideal = se.metrics_for(copy.deepcopy(rp), 'oracle')
    assert m_ideal['silent_miss'] == 1


def test_l0_false_kill_band_metric():
    """Q14：带内误杀 = oracle 可采纳且 ΔBIC≤6 却没进 L1；带外只记普通计数。"""
    rec = _fake_rec()
    rec['sched']['l1_pool'] = ['V-K1-ZARC']
    m = se.metrics_for(rec)
    assert m['silent_miss'] == 1
    assert m['l0_false_kill']['n'] == 1
    assert m['l0_false_kill_band']['n'] == 1
    assert m['l0_false_kill_band']['models'] == ['N-nested1-W']
    # 再加一个可采纳但 ΔBIC=21 的模型、且不在 L1：普通计数 +1，带内不变
    rec2 = _fake_rec()
    rec2['oracle']['models']['P-arcRL'] = dict(
        bic=-80.0, rwp_w=2.0, passed=True, hard=[], skipped=False,
        converged=True)
    rec2['sched']['l1_pool'] = ['V-K1-ZARC', 'N-nested1-W']
    m2 = se.metrics_for(rec2)
    assert m2['l0_false_kill']['n'] == 1 and m2['l0_false_kill_band']['n'] == 0
    sm = se.summarize({'t': rec2})
    assert sm['l0_false_kill_total'] == 1
    assert sm['l0_false_kill_band_total'] == 0

# -*- coding: utf-8 -*-
"""Q13 留出探针：c4_holdout_probe.summarize 的对比口径。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / 'app' / 'panel', ROOT / 'app', ROOT / 'research' / 'tools'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import c4_holdout_probe as hp  # noqa: E402


def _rec(tag, variant, chosen, bic, fitted, c4=0):
    return dict(tag=tag, variant=variant, ok=True, kind='synth', truth='K2',
                chosen=chosen, state='A', bic=bic, rwp_w=1.0, wall_s=1.0,
                n_fitted=len(fitted), n_c4_skipped=c4, c4_skipped=[],
                fitted=fitted)


def test_summarize_metrics_and_added_models():
    res = {
        ('synth:A', 'base'): _rec('synth:A', 'base', 'V-K2-ZARC', -100.0,
                                  ['V-K2-ZARC'], c4=1),
        ('synth:A', 'q13'): _rec('synth:A', 'q13', 'V-K2-ZARC', -100.0,
                                 ['V-K2-ZARC', 'V-K2-ZARC-L'], c4=0),
        # 结论变好：q13 换到更低 BIC 的 L 模型
        ('synth:B', 'base'): _rec('synth:B', 'base', 'V-K1-ZARC', -90.0,
                                  ['V-K1-ZARC']),
        ('synth:B', 'q13'): _rec('synth:B', 'q13', 'V-K1-ZARC-L', -95.0,
                                 ['V-K1-ZARC', 'V-K1-ZARC-L']),
    }
    s = hp.summarize(res)
    assert s['n'] == 2 and s['n_ok'] == 2
    assert s['changed'] == ['synth:B']
    assert s['better'] == ['synth:B'] and s['worse'] == []
    assert s['extra_fitted_total'] == 2
    per = {r['tag']: r for r in s['per_tag']}
    a = per['synth:A']
    assert a['bic_delta'] == 0.0 and a['changed'] is False
    assert a['added_models'] == ['V-K2-ZARC-L']
    assert a['n_c4_base'] == 1 and a['n_c4_q13'] == 0
    b = per['synth:B']
    assert b['changed'] is True and b['bic_delta'] == -5.0
    assert (b['base_chosen'], b['q13_chosen']) == ('V-K1-ZARC',
                                                   'V-K1-ZARC-L')


def test_summarize_worse_direction():
    res = {
        ('synth:C', 'base'): _rec('synth:C', 'base', 'V-K2-ZARC', -120.0,
                                  ['V-K2-ZARC']),
        ('synth:C', 'q13'): _rec('synth:C', 'q13', 'V-K2-ZARC', -118.0,
                                 ['V-K2-ZARC']),
    }
    s = hp.summarize(res)
    assert s['changed'] == ['synth:C'] and s['worse'] == ['synth:C']
    assert s['better'] == []

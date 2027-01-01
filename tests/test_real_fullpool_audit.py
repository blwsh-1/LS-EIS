# -*- coding: utf-8 -*-
"""Q2 真实谱全池审计的派生逻辑（纯函数，不拟合）。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / 'app' / 'panel', ROOT / 'app',
          ROOT / 'research' / 'tools'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


def _rec(prod_models, prod_chosen, prod_bic, ora_models, best, best_bic):
    return dict(
        prod=dict(chosen=prod_chosen, state='B', bic=prod_bic,
                  rwp_w=0.5, models=prod_models),
        oracle=dict(chosen=prod_chosen, state='B', n_pass=len(ora_models),
                    best_admissible=dict(model=best, bic=best_bic),
                    best_any=None, models=ora_models, wall_s=1.0),
        route=dict(escalated=True, early_stop=False, search_complete=True,
                   claim='test', first_pool=[], first_n=0, threshold=0.5,
                   coverage=None, unrun_n=0, unrun_sample=[]),
    )


def test_derive_recovered_and_not_run_and_lower_bic():
    import real_fullpool_audit as A
    # 1) chosen 就是干净胜出（gap=20>=6）→ recovered
    pm = {'A': dict(passed=True, bic=-120.0, skipped=False),
          'B': dict(passed=True, bic=-100.0, skipped=False)}
    om = {'A': dict(passed=True, bic=-120.0, skipped=False),
          'B': dict(passed=True, bic=-100.0, skipped=False)}
    d = A._derive(_rec(pm, 'A', -120.0, om, 'A', -120.0))
    assert d['clean_winner'] == 'A' and d['clean_winner_status'] == 'recovered'
    assert d['band_n'] == 1 and d['band_models'] == ['A']
    assert d['top_band_recall'] == 1.0
    assert d['delta_bic_vs_best_adm'] == 0.0

    # 2) 干净胜出模型 prod 根本没跑（不在 fits）→ not_run
    om2 = {'A': dict(passed=True, bic=-100.0, skipped=False),
           'B': dict(passed=True, bic=-120.0, skipped=False)}
    pm2 = {'A': dict(passed=True, bic=-100.0, skipped=False)}
    d2 = A._derive(_rec(pm2, 'A', -100.0, om2, 'B', -120.0))
    assert d2['clean_winner'] == 'B' and d2['clean_winner_status'] == 'not_run'
    assert d2['delta_bic_vs_best_adm'] == 20.0
    assert d2['chosen_is_admissible'] is True
    assert d2['band_n'] == 1 and d2['top_band_recall'] == 0.0

    # 3) prod 跑了但 BIC 明显更差 → prod_lower_bic
    pm3 = {'A': dict(passed=True, bic=-100.0, skipped=False),
           'B': dict(passed=True, bic=-90.0, skipped=False)}
    d3 = A._derive(_rec(pm3, 'A', -100.0, om2, 'B', -120.0))
    assert d3['clean_winner_status'] == 'prod_lower_bic'

    # 4) 竞争带（ΔBIC<=6 的并列）无干净胜出
    om4 = {'A': dict(passed=True, bic=-120.0, skipped=False),
           'B': dict(passed=True, bic=-116.0, skipped=False)}
    pm4 = {'A': dict(passed=True, bic=-120.0, skipped=False)}
    d4 = A._derive(_rec(pm4, 'A', -120.0, om4, 'A', -120.0))
    assert d4['clean_winner'] is None and d4['clean_winner_status'] is None
    assert d4['band_n'] == 2 and d4['top_band_recall'] == 0.5


def test_audit_summary_consistency():
    p = (ROOT / 'research' / 'synth_bank' / 'real_fullpool_audit.json')
    if not p.exists():
        return
    d = json.load(open(p, encoding='utf-8'))
    s = d['summary']['all']
    assert s['ok'] == s['n']
    assert s['n'] <= 63 + 0 and s['n'] >= 1
    cws = s['clean_winner_status']
    assert sum(cws.values()) == s['clean_winner_n']
    assert cws.get('recovered', 0) == s['clean_winner_recovered']
    assert sum(s['states'].values()) == s['n']

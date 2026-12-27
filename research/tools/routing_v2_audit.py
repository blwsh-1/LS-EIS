# -*- coding: utf-8 -*-
"""合并 v2 路由 proxy 评估 + 真实路由池拟合 + oracle，产出可复现的审计 JSON。

输入：
  research/synth_bank/routing_eval_140_v2.json   （指纹特征 + 规则池 + proxy 指标）
  research/synth_bank/oracle_fits_140.json       （UNION14 全池拟合）
  research/synth_bank/route_pool_fits_140.json   （路由池真实重拟合）
输出：
  research/synth_bank/routing_v2_audit.json
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
EVAL = ROOT / 'research' / 'synth_bank' / 'routing_eval_140_v2.json'
ORACLE = ROOT / 'research' / 'synth_bank' / 'oracle_fits_140.json'
ACTUAL = ROOT / 'research' / 'synth_bank' / 'route_pool_fits_140.json'
OUT = ROOT / 'research' / 'synth_bank' / 'routing_v2_audit.json'


def main():
    ev = json.loads(EVAL.read_text(encoding='utf-8'))
    rows = {x['id']: x for x in ev['rows']}
    oracle = json.loads(ORACLE.read_text(encoding='utf-8'))
    act = json.loads(ACTUAL.read_text(encoding='utf-8'))

    merged = []
    for rid, e in rows.items():
        a = act.get(rid) or {}
        o = float(e['oracle'])
        ar = a.get('rwp_w_chosen')
        ok_act = (ar is not None
                  and ar <= max(o * 1.10, o + 0.10))
        ne = float((e.get('fp') or {}).get('noise_est') or 0.8)
        thr = max(1.25 * ne, 0.55)
        st = a.get('state')
        hi = (ar is None) or (ar > thr)
        uc = (oracle.get(rid) or {}).get('chosen')
        ur = (((oracle.get(rid) or {}).get('fits') or {}).get(uc) or {}).get(
            'rwp_w')
        merged.append(dict(
            id=rid, circuit=e['circuit'],
            pool=e['pool'], n_pool=e['n_pool'],
            n_pool_eval=e['n_pool_avail'], families=e['families'],
            n_families=e['n_families'], flags=e['flags'],
            oracle=round(o, 4), oracle_model=e['oracle_model'],
            oracle_ok=bool(e['oracle_ok']),
            union_chosen=uc, union_chosen_rwp=ur,
            proxy_model=e.get('pool_model'), proxy_rwp=e.get('rwp_pool'),
            proxy_ok=bool(e['pool_ok']),
            actual_chosen=a.get('chosen'), actual_state=st,
            actual_rwp=ar, actual_secs=a.get('secs'),
            actual_ok=bool(ok_act),
            noise_est=round(ne, 3), esc_thr=round(thr, 3),
            esc_hi=bool(hi), esc_proxy=bool(e['esc_trigger']),
            esc_state=st != 'A',
            esc_state_cd=st in ('C', 'D', None),
            esc_a_or_hi=bool((st != 'A') or hi),
            esc_cd_or_hi=bool((st in ('C', 'D', None)) or hi),
        ))

    def summ(sub):
        n = len(sub)
        if not n:
            return {}
        rr = [x['actual_rwp'] / x['oracle']
              for x in sub if x['actual_rwp'] is not None]
        return dict(
            n=n,
            proxy_recall=round(sum(x['proxy_ok'] for x in sub) / n, 3),
            actual_recall=round(sum(x['actual_ok'] for x in sub) / n, 3),
            regret_mean=round(float(np.mean(rr)), 3) if rr else None,
            regret_median=round(float(np.median(rr)), 3) if rr else None,
            regret_max=round(float(np.max(rr)), 3) if rr else None,
            mean_pool=round(float(np.mean([x['n_pool'] for x in sub])), 2),
            mean_pool_eval=round(float(np.mean([x['n_pool_eval']
                                                 for x in sub])), 2),
            mean_families=round(float(np.mean([x['n_families']
                                                for x in sub])), 2),
            actual_mean_secs=round(float(np.mean([
                x['actual_secs'] for x in sub
                if x['actual_secs'] is not None])), 1),
        )

    valid = [x for x in merged if x['oracle_ok']]
    poor = [x for x in merged if not x['oracle_ok']]
    stc = Counter(x['actual_state'] for x in merged)
    famc = Counter(tuple(x['families']) for x in merged)
    # proxy vs actual 一致性
    agree = Counter()
    mism = []
    for x in merged:
        agree[(x['proxy_ok'], x['actual_ok'])] += 1
        if (x['proxy_rwp'] is not None and x['actual_rwp'] is not None
                and x['proxy_rwp'] > 0
                and abs(x['actual_rwp'] - x['proxy_rwp'])
                / x['proxy_rwp'] > 0.10):
            mism.append(dict(id=x['id'], proxy=x['proxy_rwp'],
                             actual=x['actual_rwp'],
                             proxy_model=x['proxy_model'],
                             actual_chosen=x['actual_chosen']))
    # 状态 vs 是否达标（有效样本）
    state_fail = {}
    for st in ('A', 'B', 'C', 'D', None):
        sub = [x for x in valid if x['actual_state'] == st]
        state_fail[str(st)] = dict(n=len(sub),
                                   fail=sum(not x['actual_ok'] for x in sub))
    # 扩池策略（覆盖 = 原本达标 or 触发后并集兜底；并集兜底按 oracle 计）
    esc = {}
    for key in ('esc_proxy', 'esc_hi', 'esc_state', 'esc_state_cd',
                'esc_a_or_hi', 'esc_cd_or_hi'):
        trig = [x for x in merged if x[key]]

        def cov(rs):
            return round(sum(1 for x in rs
                             if x['actual_ok'] or x[key]) / len(rs), 3)
        esc[key] = dict(
            triggered=len(trig),
            valid_coverage=cov(valid), all_coverage=cov(merged),
            mean_pool_esc=round(float(np.mean([
                (len(ev['union']) if x[key] else x['n_pool'])
                for x in merged])), 2),
            extra_unnecessary=sum(1 for x in trig if x['actual_ok']),
        )
    fam_dist = {('+'.join(k) if k else '(none)'): v
                for k, v in famc.items()}
    # 无效 oracle 清单
    poor_ids = [(x['id'], x['circuit'], x['oracle'],
                 x['oracle_model']) for x in poor]
    out = dict(
        n=len(merged),
        proxy_agree=dict(tt=agree[(True, True)], tf=agree[(True, False)],
                         ft=agree[(False, True)], ff=agree[(False, False)],
                         mism_gt10pct=mism),
        first_stage=dict(all=summ(merged), valid_oracle=summ(valid),
                         poor_oracle=dict(n=len(poor), items=poor_ids)),
        states=dict(stc),
        state_vs_fail_valid=state_fail,
        escalation=esc,
        families=dict(distribution=fam_dist,
                      mean_families=round(float(np.mean(
                          [x['n_families'] for x in merged])), 2)),
        mean_secs_actual=round(float(np.mean([
            x['actual_secs'] for x in merged
            if x['actual_secs'] is not None])), 1),
        mean_secs_union14=round(float(np.mean([
            o.get('secs', 0) for o in oracle.values()])), 1),
        rows=merged,
    )
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    print(json.dumps({k: v for k, v in out.items() if k != 'rows'},
                     ensure_ascii=False, indent=1))
    print('wrote', OUT)


if __name__ == '__main__':
    main()

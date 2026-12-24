# -*- coding: utf-8 -*-
"""阶段 A（D7 v2 取消自动回退）回放汇总：只读校验，不修改回放 JSON。

对比：
  - 与 r1（初版 v2 生产结果）和 r3（Q11 增强版）的 chosen/state/rwp_w_chosen/bic_chosen/admissible 逐条比对
  - 旧版 v2_chosen 回退次数 vs 阶段 A 的 0 回退、chosen_model == chosen
  - reported_state 相对 fit_state 的分轴封顶分布与具体名单
  - preferred_simpler_model（未接 D7.3 verdict 时全为 None）与 available_simpler_alternative
  - synth140 拓扑集真值命中：chosen 命中、reported_state 为 A/B 的接受命中、旧 r1 v2 对照
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]


def main():
    from staged_d7_v2_analyze import _truth_map
    truth = _truth_map()
    out = dict(meta=dict(
        note='Stage A d7_v2_shadow_norollback_20261224 汇总（只读）',
        prod_keys_checked=['chosen', 'state', 'rwp_w_chosen', 'bic_chosen', 'admissible'],
    ), by_corpus={}, total={}, truth={})
    prod_keys = ['chosen', 'state', 'rwp_w_chosen', 'bic_chosen', 'admissible']
    tot_n = 0
    tot_diff_r1 = tot_diff_r3 = 0

    for tag in ('real45', 'gaps20', 'synth140'):
        sA = json.loads((BANK / f'staged_d7_v2_{tag}_stageA.json').read_text(encoding='utf-8'))
        r1 = json.loads((BANK / f'staged_d7_v2_{tag}.json').read_text(encoding='utf-8'))['results']
        r3 = json.loads((BANK / f'staged_d7_v2_{tag}_r3.json').read_text(encoding='utf-8'))['results']
        res = sA['results']
        diffs_r1 = []
        diffs_r3 = []
        for t, r in res.items():
            for k in prod_keys:
                if r.get(k) != r1[t].get(k):
                    diffs_r1.append((t, k))
                if r.get(k) != r3[t].get(k):
                    diffs_r3.append((t, k))
        tot_diff_r1 += len(diffs_r1)
        tot_diff_r3 += len(diffs_r3)
        downs = []
        for t, r in sorted(res.items()):
            d = r['d7_v2']
            if r['reported_state'] != r['state']:
                downs.append(dict(tag=t, model=r['chosen'], fit_state=r['state'],
                                  reported_state=r['reported_state'],
                                  reasons=d['state_reasons']))
        old_rb = sorted(t for t, r in r1.items()
                        if (r.get('d7_v2') or {}).get('v2_chosen')
                        and r['d7_v2']['v2_chosen'] != r['chosen'])
        out['by_corpus'][tag] = dict(
            n=len(res), wall_secs=sA.get('meta', {}).get('wall_secs'),
            errors=sum(1 for r in res.values() if r.get('error')),
            prod_diffs_vs_r1=len(diffs_r1), prod_diffs_vs_r3=len(diffs_r3),
            v2_chosen_key_present=sum(1 for r in res.values() if 'v2_chosen' in r['d7_v2']),
            chosen_model_ne_chosen=sum(1 for r in res.values() if r['chosen_model'] != r['chosen']),
            l_rollback_true=sum(1 for r in res.values() if r['d7_v2'].get('l_rollback')),
            actions=dict(Counter(r['d7_v2']['action'] for r in res.values())),
            cons_pref_true=sum(1 for r in res.values() if r['d7_v2'].get('conservative_simplicity_preference')),
            fit_state_dist=dict(Counter(r['state'] for r in res.values())),
            reported_state_dist=dict(Counter(r['reported_state'] for r in res.values())),
            downgraded_from_fit_state_n=len(downs), downgrades=downs,
            old_r1_rollback_n=len(old_rb), old_r1_rollback_tags=old_rb,
            paired_nonL_nonnull=sum(1 for r in res.values() if r['d7_v2'].get('paired_nonL_model')),
            preferred_simpler_nonnull=sum(1 for r in res.values() if r['preferred_simpler_model'] is not None),
            policy_fallback_true=sum(1 for r in res.values() if (r['d7_v2'].get('preferred_simpler_info') or {}).get('policy_fallback')),
            available_alt_nonnull=sum(1 for r in res.values() if r['d7_v2'].get('available_simpler_alternative')),
            competition_set_rows_mean=round(sum(len(r['d7_v2']['competition_set']) for r in res.values()) / len(res), 2),
        )
        tot_n += len(res)

    out['total'] = dict(
        n=tot_n, prod_diffs_vs_r1=tot_diff_r1, prod_diffs_vs_r3=tot_diff_r3,
        old_r1_rollback_n=sum(v['old_r1_rollback_n'] for v in out['by_corpus'].values()),
        downgraded_from_fit_state_n=sum(v['downgraded_from_fit_state_n'] for v in out['by_corpus'].values()),
        preferred_simpler_nonnull=sum(v['preferred_simpler_nonnull'] for v in out['by_corpus'].values()),
    )

    # synth140 真值口径（与 staged_d7_v2_analyze.py 完全一致：tset 拓扑规范式集合）
    res_s = json.loads((BANK / 'staged_d7_v2_synth140_stageA.json').read_text(encoding='utf-8'))['results']
    r1_s = json.loads((BANK / 'staged_d7_v2_synth140.json').read_text(encoding='utf-8'))['results']
    tr = dict(n=0, chosen_hit=0, accepted_fit_AB=0, accepted_reported_AB=0,
              r1_v2_chosen_hit=0, r1_v2_accepted_AB=0,
              L_total=0, L_hit=0, L_r1_v2_hit=0,
              nonL_total=0, nonL_hit=0, nonL_r1_v2_hit=0)
    for t, r in res_s.items():
        tset = (truth.get(t) or {}).get('tset') or set()
        tl = bool((truth.get(t) or {}).get('truth_has_L'))
        ch = r['chosen']
        v2_old = r1_s[t]['d7_v2'].get('v2_chosen') or ch
        hb, hv_old = ch in tset, v2_old in tset
        tr['n'] += 1
        tr['chosen_hit'] += int(hb)
        tr['accepted_fit_AB'] += int(hb and r['state'] in ('A', 'B'))
        tr['accepted_reported_AB'] += int(hb and r['reported_state'] in ('A', 'B'))
        tr['r1_v2_chosen_hit'] += int(hv_old)
        tr['r1_v2_accepted_AB'] += int(hv_old and r1_s[t]['d7_v2'].get('v2_state', r1_s[t]['state']) in ('A', 'B'))
        if tl:
            tr['L_total'] += 1
            tr['L_hit'] += int(hb)
            tr['L_r1_v2_hit'] += int(hv_old)
        else:
            tr['nonL_total'] += 1
            tr['nonL_hit'] += int(hb)
            tr['nonL_r1_v2_hit'] += int(hv_old)
    out['truth']['synth140'] = tr

    dst = BANK / 'staged_d7_v2_stageA_summary.json'
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
    brief = {k: {kk: vv for kk, vv in v.items() if kk != 'downgrades'}
             for k, v in out['by_corpus'].items()}
    print(json.dumps(dict(by_corpus=brief, total=out['total'], truth=out['truth']), ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()

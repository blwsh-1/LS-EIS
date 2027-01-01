# -*- coding: utf-8 -*-
"""Q14 C4 同机配对复测汇总（3 轮 × 3 数据集，prod/sched 无缓存）。

读取 `research/synth_bank/sched_eval_{ds}_round{r}.json`（r=1..3），逐数据集输出：
  · 每轮 prod 均值 / sched 均值 / 比值（均值比 + 逐谱配对比值中位/p90）；
  · 3 轮中位数（时间闸口径：比值 ≤1.1× 且 sched 均值 ≤60 s）；
  · 逐谱配对跨轮平均后的比值中位 / p90 / 最慢谱；
  · 与旧单轮基线 `sched_eval_{ds}_uncached.json` 的对照。

用法：
    runtime\\python.exe research/tools/c4_timing_retest.py
输出：research/synth_bank/c4_timing_retest_summary.json
"""
from __future__ import annotations

import json
import statistics as st
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
OUT = BANK / 'c4_timing_retest_summary.json'
DATASETS = ('moo3', 'real22', 'stress')
N_ROUNDS = 3


def _load(ds, r):
    p = BANK / f'sched_eval_{ds}_round{r}.json'
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding='utf-8'))


def _round_stats(d, ds):
    rs = d.get('results') or {}
    pw = {t: (v.get('prod') or {}).get('wall_s') for t, v in rs.items()}
    sw = {t: (v.get('sched') or {}).get('wall_s') for t, v in rs.items()}
    tags = sorted(t for t in pw if pw[t] and sw.get(t))
    ratios = sorted(sw[t] / pw[t] for t in tags)
    agree = sum(1 for t in tags
                if rs[t].get('prod', {}).get('chosen')
                == rs[t].get('sched', {}).get('chosen'))
    pm = st.mean(pw[t] for t in tags)
    sm = st.mean(sw[t] for t in tags)
    def _pct(v, q):
        if not v:
            return None
        k = (len(v) - 1) * q
        lo, hi = int(k), min(int(k) + 1, len(v) - 1)
        return v[lo] + (v[hi] - v[lo]) * (k - lo)
    return dict(
        n=len(tags), prod_mean=round(pm, 2), sched_mean=round(sm, 2),
        ratio_of_means=round(sm / max(pm, 1e-9), 4),
        ratio_median=round(st.median(ratios), 4),
        ratio_p90=round(_pct(ratios, 0.90), 4),
        ratio_max=round(max(ratios), 4),
        chosen_agree=agree,
        per_spectrum={t: dict(prod=round(pw[t], 2),
                              sched=round(sw[t], 2),
                              ratio=round(sw[t] / pw[t], 4))
                      for t in tags},
    )


def main():
    out = dict(meta=dict(script='research/tools/c4_timing_retest.py',
                         rounds=N_ROUNDS, datasets=list(DATASETS),
                         gates=dict(ratio_le=1.1, sched_s_mean_le=60.0)),
               by_dataset={})
    for ds in DATASETS:
        rounds = []
        for r in range(1, N_ROUNDS + 1):
            d = _load(ds, r)
            if d is None:
                continue
            s = _round_stats(d, ds)
            s['round'] = r
            rounds.append(s)
        if not rounds:
            continue
        # 跨轮
        pm = [x['prod_mean'] for x in rounds]
        sm = [x['sched_mean'] for x in rounds]
        rm = [x['ratio_of_means'] for x in rounds]
        rmed = [x['ratio_median'] for x in rounds]
        rp90 = [x['ratio_p90'] for x in rounds]
        # 逐谱跨轮平均
        per = {}
        for x in rounds:
            for t, v in x['per_spectrum'].items():
                per.setdefault(t, []).append(v['ratio'])
        mean_ratio = {t: st.mean(v) for t, v in per.items()}
        vr = sorted(mean_ratio.values())
        def _pct(v, q):
            if not v:
                return None
            k = (len(v) - 1) * q
            lo, hi = int(k), min(int(k) + 1, len(v) - 1)
            return v[lo] + (v[hi] - v[lo]) * (k - lo)
        agg = dict(
            n_rounds=len(rounds),
            prod_mean_median=round(st.median(pm), 2),
            prod_mean_min=round(min(pm), 2), prod_mean_max=round(max(pm), 2),
            sched_mean_median=round(st.median(sm), 2),
            sched_mean_min=round(min(sm), 2), sched_mean_max=round(max(sm), 2),
            ratio_of_means_median=round(st.median(rm), 4),
            ratio_of_means_min=round(min(rm), 4),
            ratio_of_means_max=round(max(rm), 4),
            ratio_median_median=round(st.median(rmed), 4),
            ratio_p90_median=round(st.median(rp90), 4),
            per_spectrum_ratio_median=round(st.median(vr), 4),
            per_spectrum_ratio_p90=round(_pct(vr, 0.90), 4),
            per_spectrum_slowest=sorted(
                mean_ratio.items(), key=lambda kv: -kv[1])[:5],
            gate_ratio_pass=bool(st.median(rm) <= 1.1),
            gate_sched_abs_pass=bool(st.median(sm) <= 60.0),
            chosen_agree_per_round=[x['chosen_agree'] for x in rounds],
        )
        # 旧单轮基线对照
        base = None
        bp = BANK / f'sched_eval_{ds}_uncached.json'
        if bp.exists():
            try:
                bd = json.loads(bp.read_text(encoding='utf-8'))
                bs = _round_stats(bd, ds)
                bs.pop('per_spectrum', None)
                base = bs
            except Exception:
                base = None
        out['by_dataset'][ds] = dict(rounds=rounds, aggregate=agg,
                                     baseline_uncached=base)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    for ds, v in out['by_dataset'].items():
        a = v['aggregate']
        print('==', ds, a['n_rounds'], 'rounds')
        for x in v['rounds']:
            print('  r%d: prod %.1f sched %.1f ratio_means %.3f '
                  'ratio_med %.3f p90 %.3f agree %d/%d'
                  % (x['round'], x['prod_mean'], x['sched_mean'],
                     x['ratio_of_means'], x['ratio_median'], x['ratio_p90'],
                     x['chosen_agree'], x['n']))
        print('  median over rounds: prod %.1f sched %.1f ratio %.3f '
              '(min %.3f max %.3f) gate_ratio=%s gate_abs=%s'
              % (a['prod_mean_median'], a['sched_mean_median'],
                 a['ratio_of_means_median'], a['ratio_of_means_min'],
                 a['ratio_of_means_max'], a['gate_ratio_pass'],
                 a['gate_sched_abs_pass']))
        print('  per-spectrum mean ratio: median %.3f p90 %.3f slowest %s'
              % (a['per_spectrum_ratio_median'],
                 a['per_spectrum_ratio_p90'],
                 [(t[:40], round(x, 3))
                  for t, x in a['per_spectrum_slowest']]))
        if v['baseline_uncached']:
            b = v['baseline_uncached']
            print('  baseline(uncached 12-31): prod %.1f sched %.1f ratio %.3f'
                  % (b['prod_mean'], b['sched_mean'], b['ratio_of_means']))
    print('->', OUT)


if __name__ == '__main__':
    main()

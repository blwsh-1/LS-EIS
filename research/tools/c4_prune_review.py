# -*- coding: utf-8 -*-
"""Q13：C4 共线剪枝回看（离线，只读 sched_eval 表）。

C4 规则（fit_pipeline）：同一扩散档里某模型 max_corr >= PRUNE_CORR 时，
后续 kk>=2 的模型标 skipped 不再拟合（X 按 topology+diffusion 分组，其余
按 diffusion 全局分组）。本工具做三件事：

1. 从 oracle_policy / oracle / sched 三列还原每一条 C4 剪枝记录（触发者、
   触发 corr、被剪模型）、并按「被剪模型在 ideal（C4 关）里是否可采纳、
   是否优于 policy 最优」统计真实损失；
2. 量化语义缺陷：skipped K <= 触发 K 的记录（旧条件 kk>=2 会误剪同 K 或
   更低 K 的模型，例如 K2 主模型剪掉同 K 的 -L 变体、K4 剪掉排在后面的 K2-RC）；
3. 比较候选规则（阈值 / strict K）在「sched 实际 L1 池」里会多拟合多少模型。

用法（仓库根目录）：
    runtime\\python.exe research\\tools\\c4_prune_review.py
    runtime\\python.exe research\\tools\\c4_prune_review.py --json research\\synth_bank\\c4_prune_review.json
"""
from __future__ import annotations

import argparse
import collections
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
DATASETS = ('moo3', 'real22', 'stress')
_C4_RE = re.compile(r'C4 剪枝：([^ ]+) 的 max_corr=([^≥ ]+)')
_K_RE = re.compile(r'-K(\d+)')


def _k_of(name):
    m = _K_RE.search(str(name or ''))
    return int(m.group(1)) if m else None


def _corr(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        try:
            return float(str(s)[:12])          # 溢出型字符串（3.87e+25）兜底
        except (TypeError, ValueError):
            return None


def load_results(ds, suffix=''):
    p = BANK / ('sched_eval_%s%s.json' % (ds, suffix))
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding='utf-8')).get('results') or {}


def skip_rows(results):
    """逐条 C4 剪枝记录（含 ideal 对照与 sched 池标记）。"""
    rows = []
    for tag, r in (results or {}).items():
        op = r.get('oracle_policy') or {}
        oi = r.get('oracle') or {}
        sc = r.get('sched') or {}
        pm = op.get('models') or {}
        im = oi.get('models') or {}
        pool = set(sc.get('l1_pool') or [])
        pbest = (op.get('best_admissible') or {}).get('bic')
        for m, v in pm.items():
            if not v.get('skipped'):
                continue
            fl = ' '.join(v.get('hard') or [])
            if 'C4' not in fl:
                continue
            mm = _C4_RE.search(fl)
            if not mm:
                continue
            trig, corr = mm.group(1), _corr(mm.group(2))
            iv = im.get(m) or {}
            passed = bool(iv.get('passed'))
            ibic = iv.get('bic')
            rows.append(dict(
                tag=tag, model=m, trigger=trig, corr=corr,
                km=_k_of(m), kt=_k_of(trig),
                ideal_passed=passed, ideal_bic=ibic,
                policy_best=pbest,
                better=bool(passed and ibic is not None and pbest is not None
                            and ibic < pbest - 1e-6),
                in_l1_pool=bool(m in pool)))
    return rows


def bucket(c):
    if c is None:
        return 'NA'
    if c > 1.0:
        return '>1'
    for lo in (0.9999, 0.9995, 0.999, 0.995):
        if c >= lo:
            return '>=%.4f' % lo
    return '<0.995'


def summarize(rows):
    by_bucket = collections.Counter(bucket(x['corr']) for x in rows)
    by_model = collections.Counter(x['model'] for x in rows)
    return dict(
        n_c4_skips=len(rows),
        n_admissible=sum(1 for x in rows if x['ideal_passed']),
        n_better=sum(1 for x in rows if x['better']),
        better=[dict(tag=x['tag'], model=x['model'], trigger=x['trigger'],
                     corr=x['corr'], ideal_bic=x['ideal_bic'],
                     policy_best=x['policy_best'])
                for x in rows if x['better']],
        n_non_monotonic=sum(1 for x in rows
                            if x['km'] is not None and x['kt'] is not None
                            and x['km'] <= x['kt']),
        corr_buckets=dict(by_bucket),
        top_models=by_model.most_common(12),
    )


def rule_release(rows, corr_thr=0.995, strict=False):
    """在给定规则下会被「放行」的剪枝（即不再被 C4 剪掉的模型）。

    旧规则（strict=False）：corr>=thr 触发、被剪条件是 kk>=2；
    strict：触发仍 corr>=thr、被剪条件 kk>触发K。
    """
    rel = []
    for x in rows:
        if x['corr'] is None:
            trig_hit = False
        else:
            trig_hit = x['corr'] >= corr_thr
        if not trig_hit:
            rel.append(x)
            continue
        if strict:
            if x['kt'] is not None and x['km'] is not None and x['km'] <= x['kt']:
                rel.append(x)
    return rel


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default='')
    args = ap.parse_args(argv)
    out = {}
    for ds in DATASETS:
        res = load_results(ds)
        rows = skip_rows(res)
        s = summarize(rows)
        s['in_pool_released'] = {
            'thr_0.9995': sum(1 for x in rule_release(rows, 0.9995, False)
                              if x['in_l1_pool']),
            'strict_0.995': sum(1 for x in rule_release(rows, 0.995, True)
                                if x['in_l1_pool']),
            'thr_0.9995_strict': sum(
                1 for x in rows
                if x['in_l1_pool']
                and not (x['corr'] is not None and x['corr'] >= 0.9995
                         and not (x['kt'] is not None and x['km'] is not None
                                  and x['km'] <= x['kt']))),
        }
        out[ds] = s
        print('==', ds, {k: s[k] for k in
                         ('n_c4_skips', 'n_admissible', 'n_better',
                          'n_non_monotonic', 'in_pool_released')})
        print('   corr buckets', s['corr_buckets'])
    if args.json:
        p = Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                     encoding='utf-8')
        print('wrote', p)
    return out


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""真实流量 shadow 记分板：汇总已保存结果里的 route.shadow_sched 对照。

面板在 `BMDRT_SCHED=shadow` 下跑 AUTO 时，会把调度影子写进
`dec['route']['shadow_sched']`（`prod` 对照 + `same_chosen` / `bic_delta` /
state / l0/l1 耗时 / coverage 等），并随结果落盘（完整载荷在
`<workspace>/results/<hash>.json`，state.json 里是索引）。本工具扫描这些
已保存结果，给出切 `on` 前的真实流量闸门指标：

- `same_chosen` 比例、BIC 变好/变差、|ΔBIC|>6 条数；
- state 降级（prod A/B → shadow C/D）与升级；
- 影子错误、截断、L0/L1 墙钟均值；
- `need_review` 明细（降级 / ΔBIC>6 / 错误 / 截断）。

用法（仓库根目录）：
    runtime\\python.exe research\\tools\\shadow_scoreboard.py
    runtime\\python.exe research\\tools\\shadow_scoreboard.py --workspace <ws> --json out.json
    runtime\\python.exe research\\tools\\shadow_scoreboard.py --files a.json,b.json --limit 40
默认工作区：`BMDRT_FIT_HOME/workspace`，没有则 `app/panel/workspace`。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# 可采纳档：A（唯一可采纳）与 B（多候选等价）同属可采纳；C 不可采纳；D 无法解释。
# A↔B 只是「是否还有等价候选」的区分，不算可采纳性升降。
_STATE_TIER = {'A': 2, 'B': 2, 'C': 1, 'D': 0}


def _tier(s):
    return _STATE_TIER.get(str(s or '').upper(), -1)


def resolve_workspace(explicit=None):
    if explicit:
        return Path(explicit)
    home = os.environ.get('BMDRT_FIT_HOME')
    if home:
        return Path(home) / 'workspace'
    return ROOT / 'app' / 'panel' / 'workspace'


def _route_of(rec):
    rt = rec.get('route')
    if not isinstance(rt, dict):
        dec = rec.get('dec')
        rt = dec.get('route') if isinstance(dec, dict) else None
    return rt if isinstance(rt, dict) else {}


def shadow_row(rec, source=''):
    """单条已保存结果 → 影子对照行；没有 shadow_sched 返回 None。"""
    sh = _route_of(rec).get('shadow_sched')
    if not isinstance(sh, dict):
        return None
    tag = str(rec.get('name') or rec.get('id') or source)
    if 'error' in sh and 'chosen' not in sh:
        return dict(tag=tag, source=source, error=str(sh.get('error'))[:200],
                    need_review=True, kind='error')
    prod = sh.get('prod') if isinstance(sh.get('prod'), dict) else {}
    pch, pst = prod.get('chosen'), prod.get('state')
    pbic, sbic = prod.get('bic'), sh.get('bic')
    delta = None
    if sbic is not None and pbic is not None:
        try:
            delta = round(float(sbic) - float(pbic), 2)
        except (TypeError, ValueError):
            delta = None
    if delta is not None:
        bic_dir = 'better' if delta < -1e-9 else ('worse' if delta > 1e-9
                                                  else 'same')
    else:
        bic_dir = 'unknown'
    t0_, t1_ = _tier(pst), _tier(sh.get('state'))
    state_dir = ('improve' if t0_ >= 0 and t1_ >= 0 and t1_ > t0_
                 else ('regress' if t0_ >= 0 and t1_ >= 0 and t1_ < t0_
                       else 'same'))
    same_ch = (sh.get('chosen') == pch)
    trunc = bool(sh.get('truncated'))
    big_delta = bool(delta is not None and abs(delta) > 6.0)
    need = (not same_ch or state_dir == 'regress' or big_delta or trunc)
    return dict(
        tag=tag, source=source, error=None,
        prod_chosen=pch, prod_state=pst, prod_bic=pbic,
        shadow_chosen=sh.get('chosen'), shadow_state=sh.get('state'),
        shadow_bic=sbic, same_chosen=bool(same_ch), bic_delta=delta,
        bic_dir=bic_dir, state_dir=state_dir, truncated=trunc,
        big_delta=big_delta, need_review=bool(need),
        l0_elapsed_s=sh.get('l0_elapsed_s'),
        l1_elapsed_s=sh.get('l1_elapsed_s'),
        total_s=sh.get('total_s'),
    )


def load_records(workspace=None, files=None, include_prev=False):
    """读已保存结果（blob 全量载荷 + state.json 内联旧结果）。返回 [(rec, src)]。"""
    out = []
    if files:
        for f in files:
            p = Path(f)
            if p.is_file():
                try:
                    obj = json.loads(p.read_text(encoding='utf-8'))
                except Exception:
                    continue
                if isinstance(obj, dict) and isinstance(obj.get('results'),
                                                        dict):
                    for sid, r in obj['results'].items():
                        if isinstance(r, dict):
                            out.append((r, str(p.name) + ':' + str(sid)))
                elif isinstance(obj, dict):
                    out.append((obj, p.name))
        return out
    ws = resolve_workspace(workspace)
    rdir = ws / 'results'
    if rdir.is_dir():
        for p in sorted(rdir.glob('*.json')):
            try:
                obj = json.loads(p.read_text(encoding='utf-8'))
            except Exception:
                continue
            if isinstance(obj, dict):
                out.append((obj, p.name))
    state_files = [ws / 'state.json']
    if include_prev:
        state_files.append(ws / 'state.prev.json')
    for sf in state_files:
        if not sf.is_file():
            continue
        try:
            st = json.loads(sf.read_text(encoding='utf-8'))
        except Exception:
            continue
        for sid, r in (st.get('results') or {}).items():
            # schema 4 索引没有 fits，跳过（载荷在 blob 里已读）；旧格式内联保留
            if isinstance(r, dict) and 'fits' in r:
                out.append((r, sf.name + ':' + str(sid)))
    return out


def collect(workspace=None, files=None, include_prev=False):
    rows, records = [], 0
    for rec, src in load_records(workspace=workspace, files=files,
                                 include_prev=include_prev):
        records += 1
        row = shadow_row(rec, source=src)
        if row is not None:
            rows.append(row)
    return rows, records


def _mean(xs):
    xs = [x for x in xs if isinstance(x, (int, float))]
    return round(sum(xs) / len(xs), 1) if xs else None


def summarize(rows):
    ok = [r for r in rows if not r.get('error')]
    n = len(rows)
    if not n:
        return dict(n=0, n_error=0, note='没有带 route.shadow_sched 的已保存结果')
    same_ch = sum(1 for r in ok if r['same_chosen'])
    better = sum(1 for r in ok if r['bic_dir'] == 'better')
    worse = sum(1 for r in ok if r['bic_dir'] == 'worse')
    ties = sum(1 for r in ok if r['bic_dir'] == 'same')
    regress = [r for r in ok if r['state_dir'] == 'regress']
    improve = [r for r in ok if r['state_dir'] == 'improve']
    big = [r for r in ok if r['big_delta']]
    trunc = [r for r in ok if r['truncated']]
    deltas = [r['bic_delta'] for r in ok if r['bic_delta'] is not None]
    return dict(
        n=n, n_error=sum(1 for r in rows if r.get('error')),
        same_chosen=same_ch, changed=n - sum(1 for r in rows
                                             if r.get('error')) - same_ch,
        bic_better=better, bic_worse=worse, bic_tie=ties,
        bic_delta_max_improve=(min(deltas) if deltas else None),
        bic_delta_max_worsen=(max(deltas) if deltas else None),
        n_big_delta=len(big), big_delta_tags=[r['tag'] for r in big][:20],
        n_state_regress=len(regress),
        state_regress_tags=[r['tag'] for r in regress][:20],
        n_state_improve=len(improve),
        n_truncated=len(trunc),
        truncated_tags=[r['tag'] for r in trunc][:20],
        l0_elapsed_s_mean=_mean([r.get('l0_elapsed_s') for r in ok]),
        l1_elapsed_s_mean=_mean([r.get('l1_elapsed_s') for r in ok]),
        need_review_tags=[r['tag'] for r in ok if r.get('need_review')][:30],
        need_review_n=sum(1 for r in ok if r.get('need_review')),
    )


def run(workspace=None, files=None, include_prev=False, limit=20):
    rows, records = collect(workspace=workspace, files=files,
                            include_prev=include_prev)
    s = summarize(rows)
    s['records_scanned'] = records
    review = [r for r in rows if r.get('need_review')][:max(0, limit)]
    return dict(summary=s, review=review)


def _fmt(r):
    if r.get('error'):
        return '%-44s ERROR %s' % (r['tag'][:44], r['error'][:80])
    return ('%-44s prod=%-20s %-1s %9s | shadow=%-20s %-1s %9s | d=%+7.2f %s%s'
            % (r['tag'][:44], str(r['prod_chosen'])[:20],
               str(r['prod_state']), str(r['prod_bic']),
               str(r['shadow_chosen'])[:20], str(r['shadow_state']),
               str(r['shadow_bic']), (r['bic_delta'] or 0.0),
               r['state_dir'] if r['state_dir'] != 'same' else '',
               ' TRUNC' if r['truncated'] else ''))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--workspace', default=None)
    ap.add_argument('--files', default='')
    ap.add_argument('--include-prev', action='store_true')
    ap.add_argument('--limit', type=int, default=20)
    ap.add_argument('--json', default='')
    args = ap.parse_args(argv)
    files = [x.strip() for x in args.files.split(',') if x.strip()] or None
    res = run(workspace=args.workspace, files=files,
              include_prev=args.include_prev, limit=args.limit)
    if args.json:
        Path(args.json).write_text(
            json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(res['summary'], ensure_ascii=False, indent=1))
    for r in res['review']:
        print(_fmt(r))


if __name__ == '__main__':
    main()

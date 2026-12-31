# -*- coding: utf-8 -*-
"""P3 接线验证：经 fit_spectrum(models=['AUTO']) 走 BMDRT_SCHED=shadow / on。

对三组数据（moo3 14 / real22 22 / stress 6）逐条比较：

- shadow 的生产结果（prod：chosen/state/bic）与同一次调用内写入的
  `dec['route']['shadow_sched']`（调度器影子结论）；
- 随后 BMDRT_SCHED=on 再跑一次：chosen/state/bic 是否与 shadow_sched 逐位一致
  （验证接线本身确定、无额外副作用）；
- on（= 切换后用户看到的结论）相对 prod 改了几条、BIC 差多少；
- 接线产物是否齐：on 的 route.policy='sched'、coverage、export coverage_claim 列。

用法（仓库根目录）：
    runtime\\python.exe research\\tools\\sched_route_pilot.py --datasets moo3,real22,stress --workers 6
    runtime\\python.exe research\\tools\\sched_route_pilot.py --datasets stress --summarize
结果：research/synth_bank/sched_route_<dataset>.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / 'research' / 'tools'
OUT_DIR = ROOT / 'research' / 'synth_bank'
DATASETS = ('moo3', 'real22', 'stress')


def _ensure_paths():
    for p in (str(TOOLS), str(ROOT / 'app' / 'panel'), str(ROOT / 'app')):
        if p not in sys.path:
            sys.path.insert(0, p)


def _num(x, nd=4):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v or v in (float('inf'), float('-inf')):
        return None
    return round(v, nd)


def _out_path(dataset):
    return OUT_DIR / ('sched_route_%s.json' % dataset)


def _one_call(dataset, tag, mode):
    """在同一进程里以指定 BMDRT_SCHED 跑一次 AUTO；调用方负责 reset 缓存。"""
    _ensure_paths()
    os.environ['BMDRT_FIT_CACHE_DIR'] = ''          # 无缓存公平计时
    os.environ['BMDRT_SCHED'] = mode
    import fit_cache as fc
    import fit_engine as fe
    import sched_eval as se
    f, zre, zim = se.load_dataset(dataset)[tag]
    fc.reset()
    t0 = time.perf_counter()
    r = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
    wall = time.perf_counter() - t0
    dec = r.get('dec') or {}
    rt = dec.get('route') or {}
    ch = r.get('chosen')
    ft = (r.get('fits') or {}).get(ch) or {}
    base = dict(chosen=ch, state=dec.get('state'),
                bic=_num(ft.get('bic'), 2), rwp_w=_num(ft.get('rwp_w')),
                wall_s=round(wall, 1),
                n_fits=len(r.get('fits') or {}),
                actual_fits=rt.get('actual_fits'),
                cache_hits=rt.get('cache_hits'),
                reason=(dec.get('reason') or '')[:300])
    if mode == 'shadow':
        sh = rt.get('shadow_sched')
        cob = r.get('coverage')
        base['prod'] = dict(chosen=ch, state=dec.get('state'),
                            bic=base['bic'], rwp_w=base['rwp_w'],
                            actual_fits=rt.get('actual_fits'),
                            cache_hits=rt.get('cache_hits'))
        base['route_keys'] = sorted(rt.keys())
        base['prod_coverage_claim'] = (
            str((cob or {}).get('claim') or '')[:200]
            if isinstance(cob, dict) else '')
        base['shadow_sched'] = sh
        base['shadow_error'] = (
            None if not isinstance(sh, dict) or 'error' not in sh
            else sh.get('error'))
    else:
        try:
            from export_data import _coverage_claim
            claim_col = _coverage_claim(r)
        except Exception as e:                       # pragma: no cover
            claim_col = 'ERR:%s' % e
        cov = r.get('coverage') or {}
        base['on'] = dict(
            chosen=ch, state=dec.get('state'), bic=base['bic'],
            rwp_w=base['rwp_w'],
            policy=rt.get('policy'), sched_mode=rt.get('sched_mode'),
            token=rt.get('token'), selected_from=rt.get('selected_from'),
            search_scope=rt.get('search_scope'),
            search_complete=rt.get('search_complete'),
            final_selected=rt.get('final_selected'),
            n_unrun=len(rt.get('unrun_models') or []),
            sched=rt.get('sched'),
            route_coverage_stage=(rt.get('coverage') or {}).get('stage')
            if isinstance(rt.get('coverage'), dict) else None,
            coverage_stage=cov.get('stage') if isinstance(cov, dict) else None,
            coverage_claim=str((cov.get('claim') or '')[:200]
                               if isinstance(cov, dict) else ''),
            export_claim_col=str(claim_col or '')[:200],
            route_keys=sorted(rt.keys()),
            fits_models=sorted((r.get('fits') or {}).keys()),
        )
    return base


def _worker(dataset, tag):
    rec = dict(tag=tag, ok=True, error=None)
    try:
        rec['shadow'] = _one_call(dataset, tag, 'shadow')
        rec['on'] = _one_call(dataset, tag, 'on')
    except Exception as e:                           # pragma: no cover
        import traceback
        rec['ok'] = False
        rec['error'] = '%s: %s' % (type(e).__name__, e)
        rec['trace'] = traceback.format_exc()[-1200:]
    return rec


def summarize(items):
    """items: {tag: rec}（rec 来自 _worker）。"""
    per = {}
    for tag, rec in items.items():
        if not rec.get('ok'):
            per[tag] = dict(ok=False, error=rec.get('error'))
            continue
        sh = rec.get('shadow') or {}
        on = rec.get('on') or {}
        prod = sh.get('prod') or {}
        ss = sh.get('shadow_sched') if isinstance(sh.get('shadow_sched'),
                                                  dict) else {}
        err = sh.get('shadow_error')
        onb = on.get('on') or {}
        s_bic = _num(ss.get('bic'), 2)
        p_bic = _num(prod.get('bic'), 2)
        o_bic = _num(onb.get('bic'), 2)
        same_ss_on = bool(
            ss.get('chosen') == onb.get('chosen')
            and ss.get('state') == onb.get('state')
            and ((s_bic is None and o_bic is None)
                 or (s_bic is not None and o_bic is not None
                     and abs(s_bic - o_bic) <= 1e-6)))
        d_prod = (round(o_bic - p_bic, 2)
                  if o_bic is not None and p_bic is not None else None)
        per[tag] = dict(
            ok=True,
            prod_chosen=prod.get('chosen'), prod_bic=p_bic,
            shadow_chosen=ss.get('chosen'), shadow_bic=s_bic,
            on_chosen=onb.get('chosen'), on_bic=o_bic,
            shadow_same=bool(ss.get('same_chosen')),
            shadow_bic_delta=ss.get('bic_delta'),
            on_eq_shadow=same_ss_on,
            on_vs_prod_delta=d_prod,
            shadow_error=err,
            shadow_truncated=ss.get('truncated'),
            on_truncated=((onb.get('sched') or {}).get('truncated')
                          if isinstance(onb.get('sched'), dict) else None),
            mod_policy=onb.get('policy'),
            sched_mode=onb.get('sched_mode'),
            claim_ok=bool((onb.get('coverage_claim') or '')
                          and (onb.get('export_claim_col') or '')),
            claim_eq=bool(onb.get('coverage_claim')
                          and onb.get('coverage_claim')
                          == onb.get('export_claim_col')),
            shadow_wall=sh.get('wall_s'), on_wall=on.get('wall_s'),
            l0_elapsed=(ss.get('l0_elapsed_s')),
            l1_elapsed=(ss.get('l1_elapsed_s')),
            ss_actual_fits=ss.get('params'),
        )
    ok = [v for v in per.values() if v.get('ok')]
    n = len(ok)
    diffs = []
    for tag, v in per.items():
        if not v.get('ok'):
            continue
        if not v['on_eq_shadow']:
            diffs.append(dict(tag=tag, shadow=v['shadow_chosen'],
                              on=v['on_chosen'], kind='on!=shadow'))
    changed = []
    for tag, v in per.items():
        if not v.get('ok'):
            continue
        if v['prod_chosen'] != v['on_chosen'] or (
                v.get('on_vs_prod_delta') not in (None, 0.0)):
            changed.append(dict(tag=tag, prod=v['prod_chosen'],
                                on=v['on_chosen'],
                                delta=v['on_vs_prod_delta']))
    better = sum(1 for c in changed
                 if c['delta'] is not None and c['delta'] < -1e-6)
    worse = sum(1 for c in changed
                if c['delta'] is not None and c['delta'] > 1e-6)
    deltas = [c['delta'] for c in changed if c['delta'] is not None]
    times = [v['on_wall'] for v in ok if v.get('on_wall') is not None]
    sh_times = [v['shadow_wall'] for v in ok
                if v.get('shadow_wall') is not None]
    return dict(
        n=len(per), n_ok=n,
        n_failed=sum(1 for v in per.values() if not v.get('ok')),
        shadow_errors=sum(1 for v in ok if v.get('shadow_error')),
        on_eq_shadow=n - len(diffs),
        on_shadow_diffs=diffs,
        n_changed_vs_prod=len(changed),
        changed_vs_prod=changed,
        better=better, worse=worse,
        max_delta=max(deltas) if deltas else None,
        min_delta=min(deltas) if deltas else None,
        on_truncated=[t for t, v in per.items()
                      if v.get('ok') and v.get('on_truncated')],
        shadow_truncated=[t for t, v in per.items()
                          if v.get('ok') and v.get('shadow_truncated')],
        policy_bad=[t for t, v in per.items()
                    if v.get('ok') and v.get('mod_policy') != 'sched'],
        claim_bad=[t for t, v in per.items()
                   if v.get('ok') and not (v.get('claim_ok')
                                           and v.get('claim_eq'))],
        on_wall_mean=round(sum(times) / len(times), 1) if times else None,
        shadow_wall_mean=(round(sum(sh_times) / len(sh_times), 1)
                          if sh_times else None),
        l0_mean=(round(sum(v['l0_elapsed'] for v in ok
                           if v.get('l0_elapsed') is not None)
                       / max(1, sum(1 for v in ok
                                    if v.get('l0_elapsed') is not None)), 1)),
        per_tag=per,
    )


def _load_or_init(dataset, resume=True):
    p = _out_path(dataset)
    if resume and p.exists():
        try:
            return json.loads(p.read_text(encoding='utf-8'))
        except Exception:
            pass
    return dict(meta=dict(dataset=dataset,
                          started=time.strftime('%Y-%m-%d %H:%M:%S')),
                results={})


def _save(dataset, data):
    p = _out_path(dataset)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    tmp.replace(p)


def run(dataset, workers=6, tags=None, resume=True):
    _ensure_paths()
    import sched_eval as se
    data = _load_or_init(dataset, resume=resume)
    all_tags = list(se.dataset_tags(dataset))
    todo = [t for t in (tags or all_tags)
            if not (resume and (data['results'].get(t) or {}).get('ok'))]
    print('[%s] tags=%d todo=%d' % (dataset, len(all_tags), len(todo)),
          flush=True)
    if not todo:
        return data
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = {ex.submit(_worker, dataset, t): t for t in todo}
        for i, fut in enumerate(as_completed(futs), 1):
            t = futs[fut]
            try:
                rec = fut.result()
            except Exception as e:                   # pragma: no cover
                rec = dict(tag=t, ok=False, error=str(e))
            data['results'][t] = rec
            _save(dataset, data)
            print('  [%s] %d/%d %s ok=%s %.1fs' % (
                dataset, i, len(todo), str(t)[:44], rec.get('ok'),
                time.time() - t0), flush=True)
    data['meta']['elapsed_s'] = round(time.time() - t0, 1)
    data['summary'] = summarize(data['results'])
    _save(dataset, data)
    return data


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--datasets', default=','.join(DATASETS))
    ap.add_argument('--tags', default='')
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--resume', action='store_true')
    ap.add_argument('--summarize', action='store_true')
    args = ap.parse_args(argv)
    dsets = [d.strip() for d in args.datasets.split(',') if d.strip()]
    tags = [t.strip() for t in args.tags.split(',') if t.strip()] or None
    if args.summarize:
        for d in dsets:
            p = _out_path(d)
            if not p.exists():
                print(d, 'MISSING')
                continue
            data = json.loads(p.read_text(encoding='utf-8'))
            s = summarize(data.get('results') or {})
            data['summary'] = s
            _save(d, data)
            brief = {k: v for k, v in s.items() if k != 'per_tag'}
            print('==', d, json.dumps(brief, ensure_ascii=False)[:2000])
        return
    for d in dsets:
        data = run(d, workers=args.workers, tags=tags, resume=args.resume)
        brief = {k: v for k, v in (data.get('summary') or {}).items()
                 if k != 'per_tag'}
        print('==', d, json.dumps(brief, ensure_ascii=False)[:1500])


if __name__ == '__main__':
    main()

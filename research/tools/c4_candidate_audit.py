# -*- coding: utf-8 -*-
"""Q14 后续：C4「模型级触发剪枝」vs「候选级剪枝」离线审查（42 条主表）。

对每条谱用生产入口跑两遍（同进程、同磁盘缓存）：
  A) 现行默认：C4 0.9995 + strict，BIC 前瞻照旧；
  B) 反事实对照：关闭 C4（BMDRT_PRUNE_CORR=1e9）并关闭 BIC 前瞻
     （monkeypatch fit_pipeline._lookahead_stop）。

A 里被 C4 跳过的每个候选，在 B 里拿到它**自己**的拟合结果：
  · 自己的 max_corr 是否也 ≥ 0.9995 —— 若是，候选级剪枝也会剪它
    （模型级触发的前提「更高 K 更共线」在该候选上成立）；
  · 若自己的 max_corr < 0.9995 —— 候选级剪枝会放行它（release），
    再看它是否过硬门、是否低 BIC 于默认 chosen、是否改变 chosen/state。

用法（仓库根目录）：
    runtime\\python.exe research\\tools\\c4_candidate_audit.py --workers 6
    runtime\\python.exe research\\tools\\c4_candidate_audit.py --summary
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
OUT = BANK / 'c4_candidate_audit.json'

_C4_RE = re.compile(r'C4 剪枝：([^ ]+) 的 max_corr=([0-9.eE+-]+)')


def _num(x, nd=6):
    try:
        v = float(x)
        if v != v or v in (float('inf'), float('-inf')):
            return None
        return round(v, nd)
    except (TypeError, ValueError):
        return None


def _extract(res):
    """从 fit_spectrum 返回值抽审计所需的最小信息。"""
    fits = res.get('fits') or {}
    dec = res.get('dec') or {}
    gates = dec.get('gates') or {}
    models = {}
    for m, f in fits.items():
        if not isinstance(f, dict):
            continue
        g = gates.get(m) or {}
        hard = [str(x) for x in (g.get('hard') or [])]
        models[m] = dict(
            bic=_num(f.get('bic'), 4),
            rwp_w=_num(f.get('rwp_w'), 5),
            max_corr=_num(f.get('max_corr'), 6),
            p_present=f.get('p') is not None,
            skipped=bool(f.get('skipped')),
            skip_reason=str(f.get('skip_reason') or ''),
            hard=hard,
        )
    ch = res.get('chosen')
    return dict(
        chosen=ch,
        state=dec.get('state'),
        bic=_num((fits.get(ch) or {}).get('bic'), 4) if ch else None,
        n_models=len(fits),
        n_fitted=sum(1 for x in models.values() if x['p_present']),
        n_skipped=sum(1 for x in models.values() if x['skipped']),
        models=models,
    )


def work(task):
    ds, tag, f, zre, zim = task
    import numpy as np
    import fit_engine as fe
    import fit_pipeline as fp

    f = np.asarray(f, float)
    zre = np.asarray(zre, float)
    zim = np.asarray(zim, float)

    os.environ.pop('BMDRT_PRUNE_CORR', None)
    os.environ.pop('BMDRT_PRUNE_STRICT', None)
    t0 = time.perf_counter()
    r = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
    w_def = round(time.perf_counter() - t0, 2)
    dft = _extract(r)
    dft['wall_s'] = w_def

    os.environ['BMDRT_PRUNE_CORR'] = '1e9'
    _orig = fp._lookahead_stop
    fp._lookahead_stop = lambda *a, **k: (None, '')
    t0 = time.perf_counter()
    try:
        r2 = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
    finally:
        fp._lookahead_stop = _orig
        os.environ.pop('BMDRT_PRUNE_CORR', None)
    w_off = round(time.perf_counter() - t0, 2)
    off = _extract(r2)
    off['wall_s'] = w_off

    # 默认里被 C4 剪掉的候选（另有 BIC 前瞻剪枝，单独标注区分）
    c4_skips = []
    for m, rec in dft['models'].items():
        if not rec['skipped']:
            continue
        sr = rec['skip_reason']
        mm = _C4_RE.search(sr)
        is_c4 = bool(mm) or ('C4 剪枝' in sr)
        trig = mm.group(1) if mm else None
        tcorr = _num(mm.group(2), 6) if mm else None
        o = (off['models'].get(m) or {})
        c4_skips.append(dict(
            model=m, reason=sr, is_c4=is_c4, trigger=trig, trigger_corr=tcorr,
            off_present=bool(o.get('p_present')),
            off_max_corr=o.get('max_corr'),
            off_bic=o.get('bic'),
            off_hard=o.get('hard') or [],
            off_passed=(bool(o.get('p_present')) and not (o.get('hard') or [])),
        ))
    return f'{ds}:{tag}', dict(ds=ds, tag=tag, default=dft, c4off=off,
                              c4_skips=c4_skips)


def _load_tasks(corpus='main42'):
    sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
                    str(ROOT / 'research' / 'tools')]
    tasks = []
    if corpus == 'main42':
        import sched_eval as se
        for ds in ('moo3', 'real22', 'stress'):
            dd = se.load_dataset(ds)
            for tag in sorted(dd):
                f, zre, zim = dd[tag]
                tasks.append((ds, tag, f, zre, zim))
    elif corpus == 'extra_real':
        import real_fullpool_audit as A
        items, _ = A._load_all(['2emc', 'holdout'])
        for it in items:
            tasks.append((it['source'], it['tag'], it['f'], it['zre'],
                          it['zim']))
    elif corpus == 'synth140':
        for ln in (BANK / 'synth_140_20261220.jsonl').read_text(
                encoding='utf-8').splitlines():
            if not ln.strip():
                continue
            r = json.loads(ln)
            tasks.append(('synth', r['id'], r['f'], r['zre'], r['zim']))
    else:
        raise SystemExit('unknown corpus: %s' % corpus)
    return tasks


def collect(workers, corpus='main42'):
    out = {'meta': dict(script='research/tools/c4_candidate_audit.py',
                        started=time.strftime('%Y-%m-%d %H:%M:%S'),
                        workers=workers, corpus=corpus),
           'rows': {}}
    if OUT.exists():
        try:
            old = json.loads(OUT.read_text(encoding='utf-8'))
            out['rows'] = old.get('rows') or {}
            out['meta'].update(old.get('meta') or {})
            out['meta'].update(dict(workers=workers, corpus=corpus,
                                    started=time.strftime('%Y-%m-%d %H:%M:%S')))
        except Exception:
            pass
    tasks = [t for t in _load_tasks(corpus)
             if f'{t[0]}:{t[1]}' not in out['rows']]
    print('pending tasks:', len(tasks), flush=True)
    t_start = time.time()
    if tasks:
        with ProcessPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(work, t): f'{t[0]}:{t[1]}' for t in tasks}
            for i, fu in enumerate(as_completed(futs), 1):
                key, rec = fu.result()
                out['rows'][key] = rec
                out['meta']['elapsed_s'] = round(time.time() - t_start, 1)
                OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                               encoding='utf-8')
                d = rec['default']
                print(f"[{i}/{len(tasks)}] {key[:48]} "
                      f"def={d['chosen']}/{d['state']} fits={d['n_fitted']} "
                      f"skip={d['n_skipped']} wall={d['wall_s']}s "
                      f"| c4off={rec['c4off']['chosen']} "
                      f"wall2={rec['c4off']['wall_s']}s", flush=True)
    out['meta']['elapsed_s'] = round(time.time() - t_start, 1)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print('DONE rows=', len(out['rows']), flush=True)


def _group_of(key, rec):
    if key.startswith('synth:'):
        return 'synth140'
    ds = rec.get('ds')
    if ds in ('moo3', 'real22', 'stress'):
        return 'main42'
    if ds == 'holdout' and str(rec.get('tag') or '').startswith('synth:'):
        return 'holdout_synth'
    return 'extra_real'


def _feat(m):
    toks = str(m).split('-')
    arc = 'RC' if 'RC' in str(m) else 'ZARC'
    lf = 'L' if str(m).endswith('-L') else ''
    return (toks[0], arc + ('-L' if lf else ''))


def summarize():
    """按语料分组汇总 210 条审计：C4 跳过 / 自身共线 / 候选级放行 / 结论变化。"""
    d = json.loads(OUT.read_text(encoding='utf-8'))
    rows = d['rows']
    THR = 0.9995
    groups = {}
    released = []
    chosen_c4 = []
    chosen_other = []
    state_changes = []

    def _g(name):
        return groups.setdefault(name, dict(
            spectra=0, c4_skips=0, own_ge=0, own_lt=0, own_missing=0,
            k2_total=0, k2_ge=0, k2_lt=0, rel_same=0, rel_diffstruct=0,
            released=0, released_passed=0, released_lower_bic=0,
            released_chosen=0, default_off_chosen_changed=0,
            default_off_state_changed=0))

    for key, rec in sorted(rows.items()):
        g = _g(_group_of(key, rec))
        g['spectra'] += 1
        dft, off = rec['default'], rec['c4off']
        skip_models = {s['model'] for s in rec['c4_skips'] if s['is_c4']}
        if dft['chosen'] != off['chosen']:
            g['default_off_chosen_changed'] += 1
            rec_c = (key, dft['chosen'], off['chosen'], dft['bic'], off['bic'])
            if off['chosen'] in skip_models:
                chosen_c4.append(rec_c)
            else:
                chosen_other.append(rec_c)
        if dft['state'] != off['state']:
            g['default_off_state_changed'] += 1
            state_changes.append((key, dft['chosen'], off['chosen'],
                                  dft['state'], off['state']))
        for sk in rec['c4_skips']:
            if not sk['is_c4']:
                continue
            g['c4_skips'] += 1
            c = sk['off_max_corr']
            v = ('missing' if c is None else
                 ('ge' if c >= THR else 'lt'))
            g['own_' + v] += 1
            mm = re.search(r'-K(\d+)', sk['trigger'] or '')
            tk = int(mm.group(1)) if mm else None
            if tk == 2:
                g['k2_total'] += 1
                g['k2_' + ('ge' if v == 'ge' else 'lt')] += 1
            if _feat(sk['trigger']) == _feat(sk['model']):
                g['rel_same'] += 1
            else:
                g['rel_diffstruct'] += 1
            if v == 'lt':
                g['released'] += 1
                if sk['off_passed']:
                    g['released_passed'] += 1
                if sk['off_bic'] is not None and dft['bic'] is not None \
                        and sk['off_bic'] < dft['bic'] - 1e-9:
                    g['released_lower_bic'] += 1
                if sk['model'] == off['chosen']:
                    g['released_chosen'] += 1
                released.append(dict(group=_group_of(key, rec), key=key,
                                     model=sk['model'],
                                     trigger=sk['trigger'], own_corr=c,
                                     off_bic=sk['off_bic'], def_bic=dft['bic'],
                                     off_passed=sk['off_passed'],
                                     off_hard=sk['off_hard'] or [],
                                     off_chosen=off['chosen']))

    tot = {}
    for k in next(iter(groups.values())).keys():
        tot[k] = sum(g[k] for g in groups.values())

    out = dict(threshold=THR, groups=groups, total=tot,
               chosen_changed_due_to_c4_skip=chosen_c4,
               chosen_changed_other=chosen_other,
               state_changes=state_changes, released=released)
    (BANK / 'c4_candidate_audit_summary.json').write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({k: out[k] for k in
                      ('threshold', 'groups', 'total',
                       'chosen_changed_due_to_c4_skip', 'state_changes')},
                     ensure_ascii=False, indent=1))
    print('released n=', len(released), 'passed=',
          sum(1 for r in released if r['off_passed']),
          'became_chosen=', sum(1 for r in released
                               if r['model'] == r['off_chosen']))
    print('wrote c4_candidate_audit_summary.json')


def fullpool_structure():
    """42 条主表 oracle_policy（全池 U0，保持 C4）的剪枝结构统计。"""
    sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
                    str(ROOT / 'research' / 'tools')]
    import collections
    import c4_prune_review as R

    def rel(a, b):
        fa, fb = _feat(a), _feat(b)
        if fa == fb:
            return 'same'
        return ('same_family_diff_struct' if fa[0] == fb[0]
                else 'cross_family')

    allrows = []
    for ds in ('moo3', 'real22', 'stress'):
        res = R.load_results(ds)
        for x in R.skip_rows(res):
            op = (res.get(x['tag']) or {}).get('oracle_policy') or {}
            tr = (op.get('models') or {}).get(x['trigger']) or {}
            x['trig_passed'] = bool(tr.get('passed'))
            x['trig_hard_n'] = len(tr.get('hard') or [])
            x['rel'] = rel(x['trigger'], x['model'])
            allrows.append(x)

    by_kt_rel = collections.Counter((x['kt'], x['rel']) for x in allrows)
    k2 = [x for x in allrows if x['kt'] == 2]
    out = dict(
        total=len(allrows),
        by_kt_rel={f'{k[0]}|{k[1]}': v for k, v in by_kt_rel.items()},
        trig_passed=sum(1 for x in allrows if x['trig_passed']),
        trig_hard_pos=sum(1 for x in allrows if x['trig_hard_n'] > 0),
        k2_total=len(k2),
        k2_trig_passed=sum(1 for x in k2 if x['trig_passed']),
        k2_ideal_adm=sum(1 for x in k2 if x['ideal_passed']),
        k2_ideal_better=sum(1 for x in k2 if x['better']),
        cross_struct=sum(1 for x in allrows if x['rel'] != 'same'),
        cross_struct_ideal_adm=sum(1 for x in allrows
                                   if x['rel'] != 'same' and x['ideal_passed']),
        ideal_adm_total=sum(1 for x in allrows if x['ideal_passed']),
        ideal_better_total=sum(1 for x in allrows if x['better']),
        in_l1_pool=sum(1 for x in allrows if x['in_l1_pool']),
        in_l1_cross=sum(1 for x in allrows
                        if x['rel'] != 'same' and x['in_l1_pool']),
    )
    (BANK / 'c4_fullpool_skip_structure.json').write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--corpus', default='main42',
                    choices=['main42', 'extra_real', 'synth140'])
    ap.add_argument('--summary', action='store_true')
    ap.add_argument('--fullpool', action='store_true')
    args = ap.parse_args()
    if args.fullpool:
        fullpool_structure()
    elif args.summary:
        summarize()
    else:
        collect(args.workers, args.corpus)

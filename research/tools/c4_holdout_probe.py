# -*- coding: utf-8 -*-
"""Q13 留出探针：合成谱 + real_eis/standard 真实谱上对比 C4 基线与 Q13 候选规则。

对每条谱用生产入口 `fit_spectrum(models=['AUTO'], auto=True)` 跑两遍：
  - base：旧口径回滚（PRUNE_CORR=0.995，kk>=2；2026-12-31 前为默认）
  - q13 ：现行默认 Q13 规则（PRUNE_CORR=0.9995，strict：只剪严格更高 K）
中间缓存关闭（BMDRT_FIT_CACHE_DIR=''），seed 用按模型身份（BMDRT_SEED_MODE=model），
与 sched_eval 同一口径。

用法（仓库根目录）：
    runtime\\python.exe research\\tools\\c4_holdout_probe.py --workers 6
    runtime\\python.exe research\\tools\\c4_holdout_probe.py --summarize
结果：research/synth_bank/c4_holdout_probe.json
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
for _p in (ROOT / 'app' / 'panel', ROOT / 'app', ROOT / 'research' / 'tools'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

BANK = ROOT / 'research' / 'synth_bank'
STD = ROOT / 'research' / 'real_eis' / 'standard'
SYNTH_FILE = BANK / 'synth_140_20261220.jsonl'
OUT = BANK / 'c4_holdout_probe.json'

# 合成谱：覆盖 L 相关（K1L 串联、arcRL/arc3RL 弧内感性）、常规 K2/K3、p39 并联 RL、nested1
SYNTH = [
    'S051_K1L_v0',      # series L + 单弧
    'S053_K1L_v2',
    'S061_arcRL_v0',    # 弧内感性支路
    'S063_arcRL_v2',
    'S072_arc3RL_v1',   # 三弧 + 弧内感性
    'S012_K2_v1',       # 双容抗弧
    'S023_K3_v2',       # 三容抗弧
    'S103_p39_v2',      # 弧内并联 RL
    'S084_nested1_v3',  # 嵌套梯形
]

# 真实谱：real_eis/standard 中不在 22 条调参子集里的样本，覆盖 5 个来源
REAL = [
    ('zenodo_3633835', 'EIS_state_I_25C01__first'),
    ('zenodo_3633835', 'EIS_state_III_25C02__last'),
    ('zenodo_3633835', 'EIS_state_IV_45C01__last'),
    ('zenodo_3633835', 'EIS_state_V_25C02__first'),
    ('zenodo_15422339', 'ID05'),
    ('zenodo_15422339', 'ID28'),
    ('zenodo_15422339', 'ID47'),
    ('zenodo_24564758', '20260522_1520_INRIM_Brand1_10F_3_EIS_pot_1V50_65C_4k4_964'),
    ('zenodo_15528138', 'RECIRCULATE_cell_01_cycle_370'),
    ('zenodo_15795175', 'ID0500'),
]

# 2026-12-31 起默认已是 q13 规则；base 显式回滚到旧口径（0.995 + kk>=2）
VARIANTS = {
    'base': {'BMDRT_PRUNE_CORR': '0.995', 'BMDRT_PRUNE_STRICT': '0'},
    'q13': {'BMDRT_PRUNE_CORR': None, 'BMDRT_PRUNE_STRICT': None},
}


def _tag_synth(sid):
    return 'synth:' + sid


def _tag_real(src, sid):
    return 'real:%s:%s' % (src, sid)


def load_inputs():
    """→ {tag: dict(f, zre, zim, kind, truth, origin)}"""
    out = {}
    with open(SYNTH_FILE, encoding='utf-8') as fh:
        rows = {json.loads(l)['id']: json.loads(l)
                for l in fh if l.strip()}
    for sid in SYNTH:
        r = rows[sid]
        out[_tag_synth(sid)] = dict(
            f=r['f'], zre=r['zre'], zim=r['zim'], kind='synth',
            truth=r.get('circuit'), origin=sid)
    man = json.loads((ROOT / 'research' / 'real_eis' / 'manifest.json')
                     .read_text(encoding='utf-8'))
    idx = {(s['source'], s['id']): s for s in man['spectra']}
    import csv
    for src, sid in REAL:
        meta = idx.get((src, sid))
        if meta is None:
            # 有的 manifest id 不带 .csv；按文件名兜底
            import glob
            cand = list(STD.glob('%s/%s*' % (src, sid)))
            if not cand:
                continue
            p = cand[0]
        else:
            p = ROOT / 'research' / 'real_eis' / 'standard' / meta['path']
        f, zre, zim = [], [], []
        with open(p, encoding='utf-8') as fh:
            for row in csv.DictReader(fh):
                f.append(float(row['f_Hz']))
                zre.append(float(row['Z_re']))
                zim.append(float(row['Z_im']))
        out[_tag_real(src, sid)] = dict(
            f=f, zre=zre, zim=zim, kind='real', truth=None,
            origin='%s/%s' % (src, sid))
    return out


def _summary(tag, kind, truth, variant, wall, r):
    fits = r.get('fits') or {}
    dec = r.get('dec') or {}
    ch = r.get('chosen')
    ft = fits.get(ch) or {}
    c4_skipped, other_skipped, fitted = [], [], []
    for m, v in fits.items():
        if v.get('skipped'):
            rs = str(v.get('skip_reason') or '')
            (c4_skipped if rs.startswith('C4') else other_skipped).append(m)
        else:
            fitted.append(m)
    rt = dec.get('route') or {}
    return dict(
        tag=tag, kind=kind, truth=truth, variant=variant, ok=True,
        chosen=ch, state=dec.get('state'),
        bic=_round(ft.get('bic'), 4), rwp_w=_round(ft.get('rwp_w'), 4),
        wall_s=round(wall, 1),
        n_fitted=len(fitted),
        n_c4_skipped=len(c4_skipped),
        c4_skipped=c4_skipped,
        n_other_skipped=len(other_skipped),
        fitted=fitted,
        route_policy=rt.get('policy'),
        n_fits_total=len(fits),
    )


def _round(x, nd=4):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v or v in (float('inf'), float('-inf')):
        return None
    return round(v, nd)


def _worker(item):
    tag, kind, truth, variant = item
    import fit_cache as fc
    import fit_engine as fe
    import os
    inp = load_inputs().get(tag)
    if inp is None:
        return dict(tag=tag, variant=variant, ok=False, error='missing input')
    for k in ('BMDRT_PRUNE_CORR', 'BMDRT_PRUNE_STRICT'):
        os.environ.pop(k, None)
    for k, v in VARIANTS[variant].items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    os.environ['BMDRT_SEED_MODE'] = 'model'
    fc.reset()
    t0 = time.perf_counter()
    try:
        r = fe.fit_spectrum(inp['f'], inp['zre'], inp['zim'],
                            models=['AUTO'], auto=True)
    except Exception as e:
        return dict(tag=tag, variant=variant, ok=False,
                    error='%s: %s' % (type(e).__name__, e))
    return _summary(tag, kind, truth, variant, time.perf_counter() - t0, r)


def summarize(results):
    """按 tag 对比 base / q13（results: {(tag, variant): rec}）。"""
    tags = sorted({(k[0] if isinstance(k, tuple) else v['tag'])
                   for k, v in (results.items() if isinstance(results, dict)
                                else [(None, v) for v in results])})
    rows = []
    for tag in tags:
        b = results.get((tag, 'base')) or {}
        q = results.get((tag, 'q13')) or {}
        if not b.get('ok') or not q.get('ok'):
            rows.append(dict(tag=tag, ok=False,
                             error=b.get('error') or q.get('error')))
            continue
        added = sorted(set(q.get('fitted') or []) - set(b.get('fitted') or []))
        removed = sorted(set(b.get('fitted') or []) - set(q.get('fitted') or []))
        changed = (b.get('chosen') != q.get('chosen')
                   or b.get('bic') != q.get('bic')
                   or b.get('state') != q.get('state'))
        rows.append(dict(
            tag=tag, kind=b.get('kind'), truth=b.get('truth'), ok=True,
            base_chosen=b.get('chosen'), base_bic=b.get('bic'),
            base_state=b.get('state'), base_wall=b.get('wall_s'),
            q13_chosen=q.get('chosen'), q13_bic=q.get('bic'),
            q13_state=q.get('state'), q13_wall=q.get('wall_s'),
            changed=bool(changed),
            bic_delta=(round((q.get('bic') or 0) - (b.get('bic') or 0), 4)
                       if (b.get('bic') is not None
                           and q.get('bic') is not None) else None),
            added_models=added, removed_models=removed,
            n_c4_base=b.get('n_c4_skipped'),
            n_c4_q13=q.get('n_c4_skipped'),
            base_fitted=b.get('n_fitted'), q13_fitted=q.get('n_fitted'),
        ))
    ok = [r for r in rows if r.get('ok')]
    return dict(
        n=len(rows), n_ok=len(ok),
        changed=[r['tag'] for r in ok if r['changed']],
        better=[r['tag'] for r in ok
                if r['changed'] and (r['bic_delta'] or 0) < -1e-6],
        worse=[r['tag'] for r in ok
               if r['changed'] and (r['bic_delta'] or 0) > 1e-6],
        extra_fitted_total=sum(len(r['added_models']) for r in ok),
        per_tag=rows)


def main(argv=None):
    for k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
        os.environ.setdefault(k, '1')
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--variants', default='base,q13')
    ap.add_argument('--tags', default='')
    ap.add_argument('--out', default=str(OUT))
    ap.add_argument('--resume', action='store_true')
    ap.add_argument('--summarize', action='store_true')
    args = ap.parse_args(argv)
    outp = Path(args.out)

    if args.summarize:
        d = json.loads(outp.read_text(encoding='utf-8'))
        res = {}
        for r in d.get('results') or []:
            res[(r['tag'], r['variant'])] = r
        print(json.dumps(summarize(res), ensure_ascii=False, indent=1))
        return

    inputs = load_inputs()
    tags = [t.strip() for t in args.tags.split(',') if t.strip()] or list(inputs)
    variants = [v.strip() for v in args.variants.split(',') if v.strip()]
    data = dict(meta=dict(tags=tags, variants=variants,
                          seed_mode='model', started=time.strftime(
                              '%Y-%m-%d %H:%M:%S')),
                results=[])
    seen = set()
    if args.resume and outp.exists():
        try:
            old = json.loads(outp.read_text(encoding='utf-8'))
            data['results'] = old.get('results') or []
            seen = {(r['tag'], r['variant']) for r in data['results']}
        except Exception:
            pass
    items = []
    for tag in tags:
        inp = inputs.get(tag)
        if inp is None:
            print('skip missing', tag)
            continue
        for v in variants:
            if (tag, v) in seen:
                continue
            items.append((tag, inp['kind'], inp['truth'], v))
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=max(1, args.workers)) as ex:
        futs = {ex.submit(_worker, it): it for it in items}
        for i, fut in enumerate(as_completed(futs), 1):
            it = futs[fut]
            try:
                rec = fut.result()
            except Exception as e:
                rec = dict(tag=it[0], variant=it[3], ok=False,
                           error='%s: %s' % (type(e).__name__, e))
            data['results'].append(rec)
            print('[%d/%d] %s %s ok=%s' % (i, len(items), it[0], it[3],
                                           rec.get('ok')), flush=True)
            outp.write_text(json.dumps(data, ensure_ascii=False),
                            encoding='utf-8')
    data['meta']['elapsed_s'] = round(time.time() - t0, 1)
    res = {(r['tag'], r['variant']): r for r in data['results']}
    s = summarize(res)
    data['summary'] = s
    outp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    print('DONE', data['meta']['elapsed_s'], 's ->', outp)
    print('changed:', s['changed'], 'better:', s['better'], 'worse:', s['worse'],
          'extra_fitted:', s['extra_fitted_total'])


if __name__ == '__main__':
    main()

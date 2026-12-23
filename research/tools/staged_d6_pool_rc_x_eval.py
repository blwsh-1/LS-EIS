# -*- coding: utf-8 -*-
"""Stage D6 池设计评估：真实谱上「RC 理想弧是否剔除 / 弧内扩散 X 族是否加入」。

只读评估：不修改任何生产代码 / 判据 / 基线 / Stage C 快照。
对 23 条唯一真实谱（real22 + MoO3-OER-0.7V）跑四组拟合（各自独立、每任务 fc.reset）：
  auto : models=['AUTO']（当前 p9_v1 生产池，逐条基线）
  v18  : V 默认池 18 个（含 V-K1-RC / V-K2-RC）
  v16  : V 默认池去掉两条 RC（16 个）
  x    : X 族 36 个（X-PALL/QSER/RSER × K1–4 × W/Ws/Wo，弧内扩散）

输出：research/synth_bank/staged_d6_pool_rc_x_eval.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

for _k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
           'NUMEXPR_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
    os.environ.setdefault(_k, '1')

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
STATE = Path(r'C:/Users/chiyu/AppData/Local/ls_fit/workspace/state.json')
OUT = BANK / 'staged_d6_pool_rc_x_eval.json'
PARTIAL = BANK / 'staged_d6_pool_rc_x_eval.partial.json'


def load_specs():
    """23 条唯一真实谱：real22（13 MoO3 + 9 2EMC1-1） + MoO3-OER-0.7V。"""
    sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                    str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import new_models_regress as nmr
    out = {}
    for s in nmr.load_real22():
        out[s['tag']] = (s['f'], s['zre'], s['zim'])
    sp = json.loads(STATE.read_text(encoding='utf-8'))['spectra']
    if 'MoO3-OER-0.7V' in sp and 'MoO3-OER-0.7V' not in out:
        s = sp['MoO3-OER-0.7V']
        out['MoO3-OER-0.7V'] = (s['f'], s['zre'], s['zim'])
    return out


def _f(x):
    try:
        v = float(x)
        return v if v == v and abs(v) != float('inf') else None
    except (TypeError, ValueError):
        return None


def _summ_fits(fits, gates):
    out = {}
    for m, r in (fits or {}).items():
        if not isinstance(r, dict):
            continue
        g = (gates or {}).get(m) or {}
        hard = list(g.get('hard') or []) if isinstance(g, dict) else []
        warn = list(g.get('warn') or []) if isinstance(g, dict) else []
        params = {}
        for k, v in (r.get('params') or {}).items():
            if k == 'spec':
                continue
            fv = _f(v)
            params[k] = fv if fv is not None else (v if isinstance(v, str) else None)
        rel = {}
        for k, v in (r.get('rel_se') or {}).items():
            fv = _f(v)
            rel[k] = fv if fv is not None else None
        rel_vals = [v for v in rel.values() if isinstance(v, (int, float))]
        out[m] = dict(
            bic=_f(r.get('bic')), rwp_w=_f(r.get('rwp_w')), rwp=_f(r.get('rwp')),
            frac_best=_f(r.get('frac_best')), acf=_f(r.get('acf')),
            skipped=bool(r.get('skipped')),
            skip_reason=(str(r.get('skip_reason'))[:80]
                         if r.get('skip_reason') else None),
            q_bound=bool(r.get('q_bound')),
            max_corr=_f(r.get('max_corr')),
            cond_number=_f(r.get('cond_number')),
            ci_outside=(list(r.get('ci_outside') or [])
                        if isinstance(r.get('ci_outside'), (list, tuple)) else []),
            rel_se=rel, rel_se_max=(max(rel_vals) if rel_vals else None),
            hard=hard, warn=warn,
            params=params,
            error=(str(r.get('error'))[:120] if r.get('error') else None),
        )
    return out


def _dec_summ(res, fits, pool):
    dec = res.get('dec') or {}
    gates = dec.get('gates') if isinstance(dec.get('gates'), dict) else {}
    ch = res.get('chosen')
    chf = fits.get(ch) or {}
    return dict(
        chosen=ch, state=dec.get('state'), state_label=dec.get('state_label'),
        winner=dec.get('winner'), dbic=_f(dec.get('dbic')),
        rwp_w_chosen=_f(chf.get('rwp_w')),
        bic_chosen=_f(chf.get('bic')),
        admissible=list(dec.get('admissible') or []),
        equivalent=list(dec.get('equivalent') or []),
        gates={m: {'hard': list((g or {}).get('hard') or []),
                   'warn': list((g or {}).get('warn') or [])}
               for m, g in gates.items()},
        diagnostics=dec.get('diagnostics'),
        reason=str(dec.get('reason') or ''),
        extra_fits=[m for m in fits if m not in set(pool)],
    )


def _worker(task):
    exp, tag, f, zre, zim, pool = task
    try:
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
        import numpy as np
        import fit_engine as fe
        import fit_cache as fc
        import fit_models as fm
        fc.reset()
        f = np.asarray(f, float)
        zre = np.asarray(zre, float)
        zim = np.asarray(zim, float)
        if exp == 'auto':
            models = ['AUTO']
        elif exp == 'v18':
            models = list(fm.FAMILY_MODELS['V'])
        elif exp == 'v16':
            models = [m for m in fm.FAMILY_MODELS['V']
                      if not str(m).endswith('-RC')]
        elif exp == 'x':
            models = list(fm.FAMILY_MODELS['X'])
        else:
            raise ValueError(exp)
        t0 = time.time()
        res = fe.fit_spectrum(f, zre, zim, models=models, auto=True)
        secs = time.time() - t0
        fits = res.get('fits') or {}
        dec = res.get('dec') or {}
        gates = dec.get('gates') if isinstance(dec.get('gates'), dict) else {}
        rec = dict(
            exp=exp, tag=tag, secs=round(secs, 3), n_models=len(models),
            pool=list(models) if exp != 'auto' else sorted(fits),
            n_fits=len(fits),
            chosen=res.get('chosen'),
            state=dec.get('state'),
            fits=_summ_fits(fits, gates),
            dec=_dec_summ(res, fits, models if exp != 'auto' else fits),
        )
        return key(exp, tag), rec
    except Exception:
        return key(exp, tag), dict(exp=exp, tag=tag,
                                   error=traceback.format_exc()[-1200:])


def key(exp, tag):
    return f'{exp}|{tag}'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--fresh', action='store_true')
    ap.add_argument('--exps', default='auto,v18,v16,x')
    a = ap.parse_args()
    specs = load_specs()
    exps = [e.strip() for e in a.exps.split(',') if e.strip()]
    done = {}
    if not a.fresh:
        for p in (OUT, PARTIAL):
            if p.exists():
                try:
                    d = json.loads(p.read_text(encoding='utf-8'))
                    done.update(d.get('results') or {})
                except Exception:
                    pass
    tasks = []
    for exp in exps:
        for tag in sorted(specs):
            k = key(exp, tag)
            if k in done:
                continue
            f, zre, zim = specs[tag]
            tasks.append((exp, tag, f.tolist() if hasattr(f, 'tolist') else f,
                          zre.tolist() if hasattr(zre, 'tolist') else zre,
                          zim.tolist() if hasattr(zim, 'tolist') else zim, None))
    print('specs', len(specs), 'exps', exps, 'done', len(done),
          'todo', len(tasks), flush=True)
    t0 = time.time()
    results = dict(done)
    if tasks:
        with ProcessPoolExecutor(max_workers=a.workers) as ex:
            futs = [ex.submit(_worker, t) for t in tasks]
            for i, fu in enumerate(as_completed(futs), 1):
                k, rec = fu.result()
                results[k] = rec
                if i % 2 == 0 or i == len(tasks):
                    PARTIAL.write_text(json.dumps(
                        dict(meta=dict(n=len(results),
                                       generated=time.strftime('%H:%M:%S')),
                             results=results), ensure_ascii=False),
                        encoding='utf-8')
                    print('  %d/%d  %.0fs  %s  %s  chosen=%s' % (
                        i, len(tasks), time.time() - t0, k,
                        ('ERR' if rec.get('error') else
                         '%.1fs' % rec.get('secs', -1)),
                        rec.get('chosen')), flush=True)
    payload = dict(
        meta=dict(script='staged_d6_pool_rc_x_eval.py',
                  generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                  n=len(results), exps=exps,
                  note='只读评估；23 条唯一真实谱；AUTO=p9_v1 生产池；'
                       'v18=V18含RC；v16=V16去RC；x=X族36弧内扩散'),
        results=results)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    errs = [k for k, v in results.items() if v.get('error')]
    print('wrote', OUT, 'n', len(results), 'errors', len(errs),
          'wall', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

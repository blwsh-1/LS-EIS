# -*- coding: utf-8 -*-
"""Stage D5：复杂度受控拓扑选择 —— Shadow 模式评估（只读，不改生产 chosen）。

对语料逐谱跑生产 models=['AUTO']，随后用 app/panel/fit_complexity.py 的
Shadow 规则计算：
  · 模型复杂度元数据（fit_complexity.tables()）；
  · 近优集合（可采纳且与最优 BIC 差 < 6）内按简约键选取的 shadow_chosen；
  · 生产 chosen 的新增结构准入证据（相对更简可采纳候选的 ΔBIC、可辨识性）。

语料：
  synth140  140 条合成谱（research/synth_bank/synth_140_20261220.jsonl）
  gaps20    20 条缺口谱（gap_circuits_probe.CASES）
  real22    22 条真实谱（new_models_regress.load_real22）
  moo3_14   MoO3 OER 0.7–1.3V + 环氧化 0.7–1.3V（state.json）

不 monkeypatch 任何生产函数；每个任务重置 fit_cache。
输出：research/synth_bank/staged_d5_complexity_shadow.json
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
OUT = BANK / 'staged_d5_complexity_shadow.json'


def series_tags():
    oer = ['MoO3-OER-%sV' % v for v in ('0.7', '0.8', '0.9', '1.0',
                                         '1.1', '1.2', '1.3')]
    ox = ['MoO3-环氧化-%s' % v for v in ('0.7V', '0.8V', '0.9V', '1V',
                                         '1.1V', '1.2V', '1.3V')]
    return oer + ox


def load_specs(corpora):
    sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                    str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    out = []
    if 'synth140' in corpora:
        p = BANK / 'synth_140_20261220.jsonl'
        for ln in p.read_text(encoding='utf-8').splitlines():
            if ln.strip():
                r = json.loads(ln)
                out.append(('synth140', r['id'], r['f'], r['zre'], r['zim']))
    if 'gaps20' in corpora:
        import route_prod_eval as rpe
        for cid, f, zre, zim in rpe._gap_rows():
            out.append(('gaps20', cid, f, zre, zim))
    if 'real22' in corpora:
        import new_models_regress as nmr
        for s in nmr.load_real22():
            out.append(('real22', s['tag'], s['f'].tolist(),
                        s['zre'].tolist(), s['zim'].tolist()))
    if 'moo3_14' in corpora:
        sp = json.loads(STATE.read_text(encoding='utf-8'))['spectra']
        for tag in series_tags():
            s = sp[tag]
            out.append(('moo3_14', tag, s['f'], s['zre'], s['zim']))
    return out


def _worker(task):
    corpus, tag, f, zre, zim = task
    try:
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
        import numpy as np
        import fit_engine as fe
        import fit_cache as fc
        import fit_complexity as fcx
        fc.reset()
        t0 = time.time()
        res = fe.fit_spectrum(np.asarray(f, float), np.asarray(zre, float),
                              np.asarray(zim, float), models=['AUTO'],
                              auto=True)
        secs = time.time() - t0
        dec = res.get('dec') or {}
        fits = res.get('fits') or {}
        ch = res.get('chosen')
        rtab = fits.get(ch) or {}
        rt = dec.get('route') or {}
        sd = fcx.shadow_decision(dec, fits)
        adm = sd.get('admission') or {}
        adm_infos = []
        for m in (sd.get('admissible') or []):
            dm = fcx.describe(m) or {}
            adm_infos.append(dict(
                model=m,
                nparam=dm.get('nparam'),
                n_arcs=dm.get('n_arcs'),
                diffusion=dm.get('diffusion'),
                n_L=dm.get('n_L'),
                ideal_c=dm.get('ideal_c'),
                nested_layers=dm.get('nested_layers'),
                structural_load=fcx._structural_load(dm) if dm else None,
                bic=(round(float(fits[m]['bic']), 3)
                     if fits.get(m, {}).get('bic') is not None else None),
            ))
        prod_rwp = sd.get('prod_rwp_w')
        sh_rwp = sd.get('shadow_rwp_w')
        rwp_delta_pct = None
        if prod_rwp and sh_rwp and prod_rwp > 0:
            rwp_delta_pct = round(100.0 * (sh_rwp / prod_rwp - 1.0), 3)
        rec = dict(
            corpus=corpus, tag=tag,
            chosen=ch, state=dec.get('state'),
            rwp_w_chosen=(round(float(rtab['rwp_w']), 4)
                          if rtab.get('rwp_w') is not None else None),
            nparam_chosen=(adm.get('nparam') if adm.get('available')
                           else (fcx.describe(ch) or {}).get('nparam')
                           if ch else None),
            bic_chosen=adm.get('bic'),
            best_model=sd.get('best_model'),
            best_bic=sd.get('best_bic'),
            tie_n=sd.get('tie_n'),
            n_admissible=sd.get('n_admissible'),
            shadow_chosen=sd.get('shadow_chosen'),
            shadow_changed=bool(sd.get('shadow_changed')),
            shadow_change_kind=sd.get('shadow_change_kind'),
            shadow_nparam=((fcx.describe(sd['shadow_chosen']) or {}).get('nparam')
                           if sd.get('shadow_chosen') else None),
            shadow_rwp_w=sh_rwp,
            rwp_delta_pct=rwp_delta_pct,
            evidence=adm.get('evidence'),
            delta_bic_vs_simpler=adm.get('delta_bic_vs_simpler'),
            best_simpler=adm.get('best_simpler'),
            best_simpler_bic=adm.get('best_simpler_bic'),
            severe_identifiability=adm.get('severe_identifiability'),
            identifiability_caution=adm.get('identifiability_caution'),
            identifiability=adm.get('identifiability'),
            direct_reductions=adm.get('direct_reductions'),
            admissible_info=adm_infos,
            diagnostics=dec.get('diagnostics'),
            search_scope=rt.get('search_scope'),
            early_stop=bool(rt.get('early_stop')),
            actual_fits=rt.get('actual_fits'),
            stopped_by=(rt.get('early_stop_detail') or {}).get('stopped_by')
            if isinstance(rt.get('early_stop_detail'), dict) else rt.get('stopped_by'),
            secs=round(secs, 2),
        )
        return corpus, tag, rec
    except Exception:
        return corpus, tag, dict(error=traceback.format_exc()[-900:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--corpora', default='synth140,gaps20,real22,moo3_14')
    ap.add_argument('--limit', type=int, default=None,
                    help='每个语料只取前 N 条（冒烟）')
    ap.add_argument('--out', default=str(OUT))
    ap.add_argument('--fresh', action='store_true')
    a = ap.parse_args()
    corpora = [c.strip() for c in a.corpora.split(',') if c.strip()]
    specs = load_specs(corpora)
    if a.limit:
        cnt = {}
        kept = []
        for sp in specs:
            c = sp[0]
            if cnt.get(c, 0) < a.limit:
                kept.append(sp)
                cnt[c] = cnt.get(c, 0) + 1
        specs = kept
    out_path = Path(a.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    partial = out_path.with_suffix(out_path.suffix + '.partial.json')
    done = {}
    if not a.fresh:
        for p in (out_path, partial):
            if p.exists():
                try:
                    d = json.loads(p.read_text(encoding='utf-8'))
                    if isinstance(d, dict) and 'results' in d:
                        done.update(d['results'])
                except Exception:
                    pass
    tasks = []
    for c, tag, f, zre, zim in specs:
        key = '%s|%s' % (c, tag)
        if key not in done:
            tasks.append((c, tag, f, zre, zim))
    print('specs', len(specs), 'done', len(done), 'todo', len(tasks),
          flush=True)
    t0 = time.time()
    results = dict(done)
    if tasks:
        with ProcessPoolExecutor(max_workers=a.workers) as ex:
            futs = [ex.submit(_worker, t) for t in tasks]
            for i, fu in enumerate(as_completed(futs), 1):
                c, tag, rec = fu.result()
                results['%s|%s' % (c, tag)] = rec
                if i % 10 == 0 or i == len(futs):
                    payload = dict(meta=dict(script='staged_d5_complexity_shadow.py',
                                             updated=time.strftime('%Y-%m-%d %H:%M:%S'),
                                             n=len(results)),
                                   results=results)
                    partial.write_text(json.dumps(payload, ensure_ascii=False,
                                                  indent=1), encoding='utf-8')
                    err = sum(1 for v in results.values() if v.get('error'))
                    print('  %d/%d  err=%d  %.0fs' % (i, len(futs), err,
                                                       time.time() - t0),
                          flush=True)
    payload = dict(meta=dict(script='staged_d5_complexity_shadow.py',
                             generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                             dbic_threshold=6.0, n=len(results)),
                   results=results)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                        encoding='utf-8')
    err = [k for k, v in results.items() if v.get('error')]
    print('wrote', out_path, 'n', len(results), 'errors', len(err),
          'wall', round(time.time() - t0, 1))
    if err:
        for k in err[:5]:
            print(' ERR', k, str(results[k]['error'])[:300])


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""反事实门控探针：把「custom 模型 R/Rs 贴上界」当硬门后，生产 AUTO 结果会怎么变。

做法：在进程内 monkeypatch `fit_decide.decide`（只在该探针进程中，不改生产文件），
在 decide 之前把 custom 模型中任一 R/Rs 参数贴有效上界的拟合标成
skipped=True（发 `R 贴上界（该支路开路/失效）` 原因，走 decide 现有硬门通道），
然后跑 `fit_spectrum(models=['AUTO'])`，与基线（census JSON / D6 auto 结果）比较
chosen / state / admissible / equivalent。

用法：
  python research/tools/custom_bound_gate_probe.py [--tags tag1,tag2,...]
默认从 census JSON 与 D6 auto 臂中自动收集「有 hard-empty R@hi 拟合」的 tag。
输出：research/synth_bank/custom_bound_gate_probe.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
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
OUT = BANK / 'custom_bound_gate_probe.json'
CENSUS = BANK / 'census_custom_bound_fits.json'
D6 = BANK / 'staged_d6_pool_rc_x_eval.json'


def _install_gate_patch():
    """把 decide 包一层：custom 模型 R/Rs 贴有效上界 → skipped 硬门。"""
    sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import numpy as np
    import fit_decide as fd
    import fit_pipeline
    old = fd.decide
    if getattr(old, '_cb_gate_wrapped', False):
        return old

    def new_decide(fits, z, rs_hf=None, f_peak=None, fallback=None,
                   allow_extrapolate=False, style='bmdrt', f=None):
        if style != 'classic' and f is not None:
            z_arr = np.asarray(z)
            w_arr = 2 * np.pi * np.asarray(f, float)
            for m, fit in fits.items():
                if not isinstance(fit, dict):
                    continue
                md = fd.MODELS.get(m) or {}
                if not md.get('custom'):
                    continue
                b = md.get('bounds')
                pn = md.get('param_names') or []
                if not pn:
                    continue
                try:
                    lo, hi = b(w_arr, z_arr) if callable(b) else b
                except Exception:
                    continue
                p = fit.get('p')
                params = fit.get('params') or {}
                for i, nm in enumerate(pn):
                    if not (re.fullmatch(r'R\d+', nm) or nm == 'Rs'):
                        continue
                    val = params.get(nm)
                    if val is None and p is not None and i < len(p):
                        val = p[i]
                    if val is None or i >= len(hi):
                        continue
                    h = float(hi[i])
                    if h > 0 and float(val) >= h * (1 - 1e-3):
                        fit['skipped'] = True
                        fit['skip_reason'] = f'{nm} 贴上界（该支路开路/失效）'
                        break
        return old(fits, z, rs_hf=rs_hf, f_peak=f_peak, fallback=fallback,
                   allow_extrapolate=allow_extrapolate, style=style, f=f)

    new_decide._cb_gate_wrapped = True
    fd.decide = new_decide
    # 把各模块里 from fit_decide import decide 的绑定也换掉
    import fit_engine  # noqa: F401
    for mod in list(sys.modules.values()):
        try:
            if getattr(mod, 'decide', None) is old:
                setattr(mod, 'decide', new_decide)
        except Exception:
            pass
    return old


def _load_tag(source, tag):
    sys.path[:0] = [str(ROOT / 'research' / 'tools'), str(ROOT / 'app' / 'panel'),
                    str(ROOT / 'app')]
    import numpy as np
    if source == 'synth140':
        with open(BANK / 'synth_140_20261220.jsonl', encoding='utf-8') as fh:
            for ln in fh:
                if ln.strip():
                    r = json.loads(ln)
                    if r['id'] == tag:
                        return r['f'], r['zre'], r['zim']
    elif source == 'gaps20':
        import gap_circuits_probe as gcp
        for i, (key, cid, spec, desc, params) in enumerate(gcp.CASES):
            if cid == tag:
                md, pn, f, zc, zn = gcp.synth(spec, params, gcp.SEED0 + i)
                return f.tolist(), zn.real.tolist(), zn.imag.tolist()
    elif source == 'real23':
        if str(tag).startswith('MoO3-'):
            import moo3_d4_boundary as mb
            s = mb.load_spectra()[tag]
            return s['f'], s['zre'], (-np.asarray(s['nzim'], float)).tolist()
        import new_models_regress as nmr
        for s in nmr.load_real22():
            if s['tag'] == tag:
                return s['f'], s['zre'], s['zim']
    raise KeyError(f'tag {tag} not found in {source}')


def _worker(task):
    source, tag = task
    try:
        t0 = time.time()
        f, zre, zim = _load_tag(source, tag)
        _install_gate_patch()
        import numpy as np
        import fit_engine as fe
        res = fe.fit_spectrum(np.asarray(f, float), np.asarray(zre, float),
                              np.asarray(zim, float), models=['AUTO'], auto=True)
        dec = res.get('dec') or {}
        fits = res.get('fits') or {}
        ch = dec.get('chosen') or res.get('chosen')
        flagged = []
        for m, d in fits.items():
            if isinstance(d, dict) and d.get('skipped') and '贴上界' in str(d.get('skip_reason') or ''):
                flagged.append(m)
        rtab = fits.get(ch) or {}
        return tag, dict(tag=tag, source=source, secs=round(time.time() - t0, 1),
                         chosen=ch, state=dec.get('state'),
                         winner=dec.get('winner'),
                         rwp_w_chosen=(round(float(rtab['rwp_w']), 4)
                                       if rtab.get('rwp_w') is not None else None),
                         admissible=list(dec.get('admissible') or []),
                         equivalent=list(dec.get('equivalent') or []),
                         newly_flagged=flagged,
                         reason=str(dec.get('reason') or '')[:300])
    except Exception:
        return tag, dict(tag=tag, source=source, error=traceback.format_exc()[-1200:])


def _baseline_index():
    base = {}
    if CENSUS.exists():
        cen = json.loads(CENSUS.read_text(encoding='utf-8'))
        for rid, v in cen.items():
            if v.get('error'):
                continue
            src = 'synth140' if v.get('kind') == 'synth140' else 'gaps20'
            base[rid] = dict(source=src, chosen=v.get('chosen'), state=v.get('state'),
                             winner=v.get('winner'),
                             rwp_w_chosen=v.get('rwp_w_chosen'),
                             admissible=v.get('admissible') or [],
                             equivalent=v.get('equivalent') or [],
                             fits=v.get('fits') or {})
    if D6.exists():
        d6 = json.loads(D6.read_text(encoding='utf-8'))['results']
        for key, v in d6.items():
            if not key.startswith('auto|'):
                continue
            tag = key.split('|', 1)[1]
            dec = v.get('dec') or {}
            ch = dec.get('chosen')
            fch = (v.get('fits') or {}).get(ch) or {}
            base[tag] = dict(source='real23', chosen=ch, state=dec.get('state'),
                             winner=dec.get('winner'),
                             rwp_w_chosen=(round(float(fch['rwp_w']), 4)
                                           if fch.get('rwp_w') is not None else None),
                             admissible=dec.get('admissible') or [],
                             equivalent=dec.get('equivalent') or [],
                             fits=v.get('fits') or {})
    return base


def _has_hard_empty_rhi(rec):
    sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import re
    for m, f in (rec.get('fits') or {}).items():
        if not isinstance(f, dict):
            continue
        hard = f.get('hard') or []
        if hard:
            continue
        at_hi = f.get('at_hi')
        if at_hi is None:
            # D6 格式：params + static/callable bounds 需外部判定；这里看至少静态 P 标记
            continue
        if any(re.fullmatch(r'R\d+', x[0]) or x[0] == 'Rs' for x in at_hi):
            return True
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--tags', default='')
    a = ap.parse_args()
    base = _baseline_index()
    if a.tags:
        tags = [t.strip() for t in a.tags.split(',') if t.strip()]
        tasks = [(base[t]['source'], t) for t in tags]
    else:
        # 自动选择：census 中 hard_empty 的 R@hi 拟合所在 tag + D6 中已知 6 个 real tag
        tasks = []
        for rid, v in base.items():
            if _has_hard_empty_rhi(v):
                tasks.append((v['source'], rid))
        for t in ('MoO3-OER-0.9V', 'MoO3-OER-0.7V', '2EMC1-1_200mA',
                  '2EMC1-1_500mA', '2EMC1-1_5mA', '2EMC1-1_750mA'):
            if t in base:
                tasks.append(('real23', t))
        seen = set()
        tasks = [x for x in tasks if not (x in seen or seen.add(x))]
    print('probe tags:', len(tasks), flush=True)
    out, t0 = {}, time.time()
    with ProcessPoolExecutor(max_workers=2) as ex:
        futs = [ex.submit(_worker, t) for t in tasks]
        for i, fu in enumerate(as_completed(futs), 1):
            try:
                tag, r = fu.result()
            except Exception as _e:
                print('FUTURE_FAIL', repr(_e), flush=True)
                continue
            b = base.get(tag) or {}
            r['baseline'] = {k: b.get(k) for k in ('source', 'chosen', 'state',
                                                    'rwp_w_chosen', 'admissible',
                                                    'equivalent')}
            r['changed_chosen'] = (r.get('chosen') != b.get('chosen'))
            r['changed_state'] = (r.get('state') != b.get('state'))
            out[tag] = r
            print(f'{i}/{len(tasks)} {tag} base={b.get("chosen")}/{b.get("state")} '
                  f'-> gated={r.get("chosen")}/{r.get("state")} '
                  f'changed={r.get("changed_chosen")}/{r.get("changed_state")} '
                  f'flagged={r.get("newly_flagged")}', flush=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', OUT, 'wall', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""最小验收：用真实硬门代码（不改 fit_decide，直接走生产）重跑受影响谱 + 抽查未受影响谱。

输入基线：
  - census_custom_bound_fits.json（synth140 + gaps20）
  - census_custom_bound_fits_real_ext.json（real_eis_new 22）
  - staged_d6_pool_rc_x_eval.json auto 臂（real23）
受影响 = 基线中存在「R/Rs 贴有效上界且 hard 为空」拟合的谱；
未受影响抽样 = 其余谱按固定步长取 8 条。
输出：research/synth_bank/custom_bound_gate_verify.json
"""
from __future__ import annotations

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
OUT = BANK / 'custom_bound_gate_verify.json'
SRC_FILES = [BANK / 'census_custom_bound_fits.json',
             BANK / 'census_custom_bound_fits_real_ext.json',
             BANK / 'staged_d6_pool_rc_x_eval.json']


def _is_r_bnd(n):
    return bool(re.fullmatch(r'R\d+', str(n))) or n == 'Rs'


def _r_at_hi_names(md, params, w, z):
    pn = md.get('param_names') or []
    b = md.get('bounds')
    try:
        lo, hi = b(w, z) if callable(b) else b
    except Exception:
        return []
    out = []
    for nm, h in zip(pn, hi):
        v = params.get(nm)
        if v is None or h is None:
            continue
        if _is_r_bnd(nm) and float(h) > 0 and float(v) >= float(h) * (1 - 1e-3):
            out.append(nm)
    return out


def _load_data(tag):
    """返回 (source, f, zre, zim) —— 覆盖 synth140/gaps20/real45。"""
    sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                    str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    with open(BANK / 'synth_140_20261220.jsonl', encoding='utf-8') as fh:
        for ln in fh:
            if ln.strip():
                r = json.loads(ln)
                if r['id'] == tag:
                    return 'synth140', r['f'], r['zre'], r['zim']
    import gap_circuits_probe as gcp
    for i, (key, cid, spec, desc, params) in enumerate(gcp.CASES):
        if cid == tag:
            md, pn, f, zc, zn = gcp.synth(spec, params, gcp.SEED0 + i)
            return 'gaps20', f.tolist(), zn.real.tolist(), zn.imag.tolist()
    import staged_d6_auto_real_shadow as sh
    for s in sh.load_specs():
        if s['tag'] == tag:
            return 'real45', s['f'], s['zre'], s['zim']
    raise KeyError('tag not found: ' + tag)


def _baseline():
    sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                    str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import numpy as np
    import fit_models as fm
    base = {}
    for fn in (SRC_FILES[0], SRC_FILES[1]):
        d = json.loads(fn.read_text(encoding='utf-8'))
        for rid, v in d.items():
            if v.get('error'):
                continue
            base[rid] = dict(source=v.get('kind'), chosen=v.get('chosen'),
                             state=v.get('state'), winner=v.get('winner'),
                             rwp_w_chosen=v.get('rwp_w_chosen'),
                             admissible=v.get('admissible') or [],
                             equivalent=v.get('equivalent') or [],
                             fits=v.get('fits') or {})
    # D6 real23 auto
    d6 = json.loads(SRC_FILES[2].read_text(encoding='utf-8'))['results']
    # 需要谱数据求 callable bounds；懒加载
    for key, v in d6.items():
        if not key.startswith('auto|'):
            continue
        tag = key.split('|', 1)[1]
        dec = v.get('dec') or {}
        fits = v.get('fits') or {}
        ch = dec.get('chosen')
        fch = fits.get(ch) or {}
        base[tag] = dict(source='real45', chosen=ch, state=dec.get('state'),
                         winner=dec.get('winner'),
                         rwp_w_chosen=(round(float(fch['rwp_w']), 4)
                                       if fch.get('rwp_w') is not None else None),
                         admissible=dec.get('admissible') or [],
                         equivalent=dec.get('equivalent') or [],
                         fits=fits)
    return base


def _affected_tags(base):
    sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                    str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import numpy as np
    import fit_models as fm
    affected = []
    for tag, b in base.items():
        if b['fits'] and 'at_hi' in next(iter(b['fits'].values())):
            ok = any((not (f.get('hard') or []))
                     and any(_is_r_bnd(x[0]) for x in (f.get('at_hi') or []))
                     for f in b['fits'].values())
        else:
            # D6：无 at_hi，按谱数据即时算
            _, f_, zre_, zim_ = _load_data(tag)
            w = 2 * np.pi * np.asarray(f_, float)
            z = np.asarray(zre_, float) + 1j * np.asarray(zim_, float)
            ok = False
            for m, f in b['fits'].items():
                if f.get('hard'):
                    continue
                md = fm.MODELS.get(m) or {}
                if _r_at_hi_names(md, f.get('params') or {}, w, z):
                    ok = True
                    break
        if ok:
            affected.append(tag)
    return sorted(affected)


def _worker(task):
    tag, source = task
    try:
        t0 = time.time()
        sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                        str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
        import numpy as np
        import fit_engine as fe
        import fit_models as fm
        src, f, zre, zim = _load_data(tag)
        res = fe.fit_spectrum(np.asarray(f, float), np.asarray(zre, float),
                              np.asarray(zim, float), models=['AUTO'], auto=True)
        dec = res.get('dec') or {}
        fits = res.get('fits') or {}
        ch = dec.get('chosen') or res.get('chosen')
        gates = dec.get('gates') or {}
        w = 2 * np.pi * np.asarray(f, float)
        z = np.asarray(zre, float) + 1j * np.asarray(zim, float)
        resid = []
        for m, d in fits.items():
            if not isinstance(d, dict):
                continue
            g = gates.get(m) or {}
            hard = list(g.get('hard') or d.get('hard') or [])
            if hard:
                continue
            md = fm.MODELS.get(m) or {}
            rhi = _r_at_hi_names(md, d.get('params') or {}, w, z)
            if rhi:
                resid.append([m, rhi])
        rtab = fits.get(ch) or {}
        return tag, dict(
            tag=tag, source=source, secs=round(time.time() - t0, 1),
            chosen=ch, state=dec.get('state'), winner=dec.get('winner'),
            rwp_w_chosen=(round(float(rtab['rwp_w']), 4)
                          if rtab.get('rwp_w') is not None else None),
            admissible=list(dec.get('admissible') or []),
            equivalent=list(dec.get('equivalent') or []),
            residual_rhi_hard_empty=resid,
        )
    except Exception:
        return tag, dict(tag=tag, source=source,
                         error=traceback.format_exc()[-1200:])


def main():
    base = _baseline()
    aff = _affected_tags(base)
    # 未受影响抽样：按排序等距取 8 条
    rest = sorted(t for t in base if t not in set(aff))
    step = max(1, len(rest) // 8)
    sample = rest[::step][:8]
    tasks = [(t, base[t]['source']) for t in aff] + [(t, base[t]['source']) for t in sample]
    print(f'affected={len(aff)} sample={len(sample)} total={len(tasks)}', flush=True)
    out = {'affected': [], 'sample': []}
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=2) as ex:
        futs = {ex.submit(_worker, task): task for task in tasks}
        for i, fu in enumerate(as_completed(futs), 1):
            tag, r = fu.result()
            b = base[tag]
            r['baseline'] = {k: b.get(k) for k in ('source', 'chosen', 'state',
                                                    'winner', 'rwp_w_chosen')}
            r['changed_chosen'] = (r.get('chosen') != b.get('chosen'))
            r['changed_state'] = (r.get('state') != b.get('state'))
            r['changed_admissible_set'] = (set(r.get('admissible') or [])
                                           != set(b.get('admissible') or []))
            bucket = 'affected' if tag in set(aff) else 'sample'
            out[bucket].append(r)
            print(f"  {i}/{len(tasks)} {tag} {b.get('chosen')}/{b.get('state')} -> "
                  f"{r.get('chosen')}/{r.get('state')} "
                  f"chg={r.get('changed_chosen')}/{r.get('changed_state')} "
                  f"resid={len(r.get('residual_rhi_hard_empty') or [])} "
                  f"err={bool(r.get('error'))}", flush=True)
    out['meta'] = dict(generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                       n_affected=len(aff), n_sample=len(sample),
                       affected_tags=aff, sample_tags=sample,
                       wall_secs=round(time.time() - t0, 1))
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', OUT, 'wall', round(time.time() - t0, 1))


if __name__ == '__main__':
    main()

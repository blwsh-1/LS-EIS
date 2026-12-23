# -*- coding: utf-8 -*-
"""Stage D4：MoO3 14 条谱「数据窗与可辨识边界」分析（只读，不改生产）。

数据：research/moo3_full_analysis_20261214/raw/MoO3-*.xlsx（14 条，原始 xlsx）。
     已核对与 state.json 的数组一致（63/61 点、f 0.1 Hz–100 kHz）。
任务：
  A  KK 与频段质量（逐谱；含分频段残差）
  B  DRT 窗口支持（cv1se；峰位/强度/边界/受支持数/窗外 Rp 占比）
  C  环氧化-0.7V 专项候选（V/ AUTO 全候选表）
  D  频段截断敏感性（orig / 去最低 1·2·3 点 / 去最高 3·6 点）
     每方案重算 KK、DRT、V 族、AUTO，并记录新增候选 V-K1-ZARC-Ws / V-K2-ZARC-W
阶段（--stage）：
  light    KK/DRT/频段（原窗 + 各截断），输出 research/synth_bank/moo3_d4_light.json
  fits     截断 × (V, AUTO) 拟合，输出 research/synth_bank/moo3_d4_fits.json
  special  环氧化-0.7V 候选表（V/AUTO 池内全部候选），输出 moo3_d4_special.json
  all      以上全部

用法：
  python research/tools/moo3_d4_boundary.py --stage light
  python research/tools/moo3_d4_boundary.py --stage fits --workers 8
  python research/tools/moo3_d4_boundary.py --stage special
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import zipfile
import xml.etree.ElementTree as ET
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

for _k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
           'NUMEXPR_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
    os.environ.setdefault(_k, '1')

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / 'research' / 'moo3_full_analysis_20261214' / 'raw'
BANK = ROOT / 'research' / 'synth_bank'

# 截断方案：去掉最低 drop_low 个点、最高 drop_high 个点（不插值、不补零）
SCHEMES = [
    ('orig', 0, 0),
    ('drop_lo1', 1, 0),
    ('drop_lo2', 2, 0),
    ('drop_lo3', 3, 0),
    ('drop_hi3', 0, 3),
    ('drop_hi6', 0, 6),
]
NEW_MODELS = ('V-K1-ZARC-Ws', 'V-K2-ZARC-W')
NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'

TAGS = []
for _v in ('0.7', '0.8', '0.9', '1.0', '1.1', '1.2', '1.3'):
    TAGS.append('MoO3-OER-%sV' % _v)
for _v in ('0.7V', '0.8V', '0.9V', '1V', '1.1V', '1.2V', '1.3V'):
    TAGS.append('MoO3-环氧化-%s' % _v)


def _parse_id(name):
    cond = 'OER' if 'OER' in name else ('环氧化' if '环氧化' in name else '?')
    import re
    m = re.search(r'(\d+(?:\.\d+)?)V', name)
    return cond, (float(m.group(1)) if m else None)


def read_xlsx(p):
    """不依赖 openpyxl 的 xlsx 读取（inlineStr + 数值单元）。"""
    z = zipfile.ZipFile(p)
    shared = []
    if 'xl/sharedStrings.xml' in z.namelist():
        ss = ET.fromstring(z.read('xl/sharedStrings.xml'))
        for si in ss.findall(NS + 'si'):
            shared.append(''.join(t.text or '' for t in si.iter(NS + 't')))
    sh = ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
    rows = []
    for row in sh.iter(NS + 'row'):
        d = {}
        for c in row.findall(NS + 'c'):
            col = ''.join(ch for ch in c.get('r') if ch.isalpha())
            t = c.get('t')
            v = c.find(NS + 'v')
            if t == 'inlineStr':
                is_ = c.find(NS + 'is')
                val = (''.join(x.text or '' for x in is_.iter(NS + 't'))
                       if is_ is not None else None)
            elif t == 's' and v is not None:
                val = shared[int(v.text)]
            elif v is not None:
                val = v.text
            else:
                val = None
            if val is not None:
                d[col] = val
        rows.append(d)
    hdr = rows[0]
    data = rows[1:]
    cols = {h: [r.get(k) for r in data] for k, h in hdr.items()}
    return cols


def load_spectra():
    import numpy as np
    out = {}
    for tag in TAGS:
        fp = RAW / (tag + '.xlsx')
        c = read_xlsx(fp)
        f = np.array([float(x) for x in c['Frequency (Hz)']], float)
        zre = np.array([float(x) for x in c["Z' (Ω)"]], float)
        nzim = np.array([float(x) for x in c["-Z'' (Ω)"]], float)
        o = np.argsort(f)
        out[tag] = dict(f=f[o], zre=zre[o], nzim=nzim[o],
                        sha256=hashlib.sha256(fp.read_bytes()).hexdigest())
    return out


def _scheme_slice(f, zre, nzim, dl, dh):
    import numpy as np
    n = f.size
    lo = dl
    hi = n - dh if dh else n
    f2 = f[lo:hi]
    zre2 = zre[lo:hi]
    nzim2 = nzim[lo:hi]
    z = zre2 - 1j * nzim2
    return np.asarray(f2, float), z


def _kk_summary(f, z):
    sys.path[:0] = [str(ROOT / 'app'), str(ROOT / 'app' / 'panel')]
    import numpy as np
    import ls_kk
    g = ls_kk.kk_check(f, z)
    curve = g.get('curve') or {}
    conc = None
    try:
        rr = np.asarray(curve.get('rre'), float)
        ri = np.asarray(curve.get('rim'), float)
        ff = np.asarray(curve.get('f'), float)
        mag = np.sqrt(rr ** 2 + ri ** 2)
        # 逐点相对残差在最低 10% 频点 / 中间 10% 频点上的均值比
        k = max(1, int(round(0.1 * mag.size)))
        conc = dict(mean_abs_low10=round(float(np.mean(mag[:k])), 5),
                    mean_abs_mid10=round(float(np.mean(
                        mag[mag.size // 2 - k // 2: mag.size // 2 + k // 2 + 1])), 5),
                    max_point=round(float(np.max(mag)), 5))
    except Exception:
        conc = None
    return dict(
        status=g.get('status'), reason=g.get('reason'), mu=g.get('mu'),
        M=g.get('M'), mu_overfit=g.get('mu_overfit'),
        rms_raw=g.get('rms_raw'), rms_clean=g.get('rms_clean'),
        rms_cap=g.get('rms_cap'), phase_resid=g.get('phase_resid'),
        residual_structure=g.get('residual_structure'),
        f_cut=g.get('f_cut'), tail_slope=g.get('tail_slope'),
        tail_is_candidate=bool(((g.get('tail') or {}).get('is_candidate'))),
        L_fit=g.get('L_fit'), L_est=g.get('L_est'),
        attribution=list(g.get('attribution') or []),
        pointwise_low_concentration=conc,
        n=g.get('n'), f_min=g.get('f_min'), f_max=g.get('f_max'))


def _drt_summary(f, z):
    sys.path[:0] = [str(ROOT / 'app'), str(ROOT / 'app' / 'panel')]
    from drt_gaussian import analyze_peaks
    dr = analyze_peaks(f, z, lambda_method='cv1se')
    f_min = float(min(f))
    wt = dr['window_tau']
    peaks = []
    out_frac = 0.0
    sup_n = 0
    boundary_n = 0
    for p in dr.get('peaks') or []:
        pe = bool(p.get('window_edge') or p['f'] < f_min
                  or p['tau'] > wt[1] or p['tau'] < wt[0])
        if pe:
            out_frac += float(p.get('frac_rp') or 0)
            boundary_n += 1
        if p.get('supported'):
            sup_n += 1
        peaks.append(dict(
            index=p.get('index'), tau=round(float(p['tau']), 4),
            f=round(float(p['f']), 6),
            frac_rp=round(float(p.get('frac_rp') or 0), 4),
            resistance=round(float(p.get('resistance') or 0), 2),
            lambda_sensitivity=p.get('lambda_sensitivity'),
            sensitivity_detail=p.get('sensitivity_detail'),
            window_edge=bool(p.get('window_edge')),
            supported=bool(p.get('supported')),
            outside_window=pe,
            prominence=round(float(p.get('prominence') or 0), 2)))
    return dict(
        method='cv1se', lambda_=round(float(dr['lambda_']), 8),
        rp=round(float(dr['rp']), 2), rs=round(float(dr['rs']), 3),
        rmse=round(float(dr['rmse']), 4),
        relative_rmse=round(float(dr['relative_rmse']), 5),
        window_tau=[round(float(wt[0]), 8), round(float(wt[1]), 5)],
        center_tau=[round(float(x), 6) for x in dr.get('center_tau', [])],
        n_peaks=len(peaks), n_supported=int(sup_n),
        n_window_edge=int(boundary_n),
        outside_rp_frac=round(float(out_frac), 4),
        peaks=peaks)


def stage_light():
    import numpy as np
    sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import fit_decide as fd
    sp = load_spectra()
    out = dict(generated=time.strftime('%Y-%m-%d %H:%M:%S'),
               source=str(RAW),
               schemes={n: dict(drop_low=a, drop_high=b)
                        for n, a, b in SCHEMES},
               spectra={}, trunc={})
    for tag in TAGS:
        s = sp[tag]
        f, zre, nzim = s['f'], s['zre'], s['nzim']
        z = zre - 1j * nzim
        cond, pot = _parse_id(tag)
        band = fd.window_evidence_from_data(f, z)
        out['spectra'][tag] = dict(
            cond=cond, pot=pot, n=int(f.size),
            f_min=round(float(f.min()), 5), f_max=round(float(f.max()), 2),
            sha256=s['sha256'],
            f_peak_hz=round(float(f[np.argmax(-z.imag)]), 6),
            band_evidence=band,
            kk=_kk_summary(f, z), drt=_drt_summary(f, z))
        print('light', tag, 'KK', out['spectra'][tag]['kk']['status'],
              'DRT n_sup', out['spectra'][tag]['drt']['n_supported'],
              'out_frac', out['spectra'][tag]['drt']['outside_rp_frac'],
              flush=True)
    for name, dl, dh in SCHEMES:
        out['trunc'][name] = {}
        for tag in TAGS:
            s = sp[tag]
            f2, z2 = _scheme_slice(s['f'], s['zre'], s['nzim'], dl, dh)
            out['trunc'][name][tag] = dict(
                n=int(f2.size), f_min=round(float(f2.min()), 5),
                f_max=round(float(f2.max()), 2),
                kk=_kk_summary(f2, z2), drt=_drt_summary(f2, z2))
        print('light trunc', name, 'done', flush=True)
    p = BANK / 'moo3_d4_light.json'
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', p)


def _num(v, nd=6):
    try:
        x = float(v)
        if x != x or abs(x) == float('inf'):
            return None
        return round(x, nd)
    except Exception:
        return None


def _summarize(res, kind):
    dec = res.get('dec') or {}
    fits = res.get('fits') or {}
    ch = res.get('chosen')
    f = fits.get(ch) or {}
    gates = dec.get('gates') or {}
    g = gates.get(ch) or {}
    rec = dict(
        chosen=ch, state=dec.get('state'),
        rwp_w_chosen=_num(f.get('rwp_w'), 4),
        bic_chosen=_num(f.get('bic'), 2),
        n_admissible=len(dec.get('admissible') or []),
        n_equivalent=len(dec.get('equivalent') or []),
        admissible=list((dec.get('admissible') or []))[:8],
        chosen_hard=list(g.get('hard') or []),
        chosen_warn=list(g.get('warn') or []),
        chosen_max_corr=_num(f.get('max_corr'), 4),
        chosen_cond=_num(f.get('cond_number'), 1),
        chosen_params={k: _num(v) for k, v in (f.get('params') or {}).items()},
        auto_L=bool(dec.get('auto_L')),
        diagnostics=dec.get('diagnostics'),
    )
    if kind == 'AUTO':
        rt = dec.get('route') or {}
        rec['route'] = dict(
            policy=rt.get('policy'), escalated=rt.get('escalated'),
            early_stop=rt.get('early_stop'),
            search_scope=rt.get('search_scope'),
            search_complete=rt.get('search_complete'),
            stopped_by=(rt.get('early_stop_detail') or {}).get('stopped_by'),
            first_pool=rt.get('first_pool'),
            actual_fits=rt.get('actual_fits'),
            reuse_hits=rt.get('reuse_hits'))
    else:
        nm = {}
        for m in NEW_MODELS:
            fm_ = fits.get(m) or {}
            gm = gates.get(m) or {}
            nm[m] = dict(
                rwp_w=_num(fm_.get('rwp_w'), 4), bic=_num(fm_.get('bic'), 2),
                hard=list(gm.get('hard') or []), warn=list(gm.get('warn') or []),
                max_corr=_num(fm_.get('max_corr'), 4),
                params={k: _num(v) for k, v in (fm_.get('params') or {}).items()})
        rec['new_models'] = nm
        rec['v_chosen_in'] = {'V-K1-ZARC-Ws': ch == 'V-K1-ZARC-Ws',
                              'V-K2-ZARC-W': ch == 'V-K2-ZARC-W'}
    return rec


def _fit_worker(task):
    scheme, tag, dl, dh, kind = task
    try:
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
        import numpy as np
        import fit_engine as fe
        import fit_cache as fc
        sp = load_spectra()
        s = sp[tag]
        f, z = _scheme_slice(s['f'], s['zre'], s['nzim'], dl, dh)
        # fit_spectrum 需要 zre/zim 两个实数组（zim 为负虚部）
        lo = dl
        hi = s['f'].size - dh if dh else s['f'].size
        zre2 = s['zre'][lo:hi]
        nz2 = s['nzim'][lo:hi]
        fc.reset()
        t0 = time.time()
        if kind == 'V':
            res = fe.fit_spectrum(f, zre2, -nz2, models=['V'], auto=True)
        else:
            res = fe.fit_spectrum(f, zre2, -nz2, models=['AUTO'], auto=True)
        secs = time.time() - t0
        rec = _summarize(res, kind)
        rec['secs'] = round(secs, 2)
        return scheme, tag, kind, rec
    except Exception:
        import traceback
        return scheme, tag, kind, dict(error=traceback.format_exc()[-800:])


def stage_fits(workers=8, only=None, schemes=None):
    tasks = []
    for name, dl, dh in SCHEMES:
        if schemes and name not in schemes:
            continue
        for tag in TAGS:
            if only and tag not in only:
                continue
            for kind in ('V', 'AUTO'):
                tasks.append((name, tag, dl, dh, kind))
    out_p = BANK / 'moo3_d4_fits.json'
    out = {}
    if out_p.exists():
        try:
            out = json.loads(out_p.read_text(encoding='utf-8'))
        except Exception:
            out = {}
    res = out.get('results') or {}
    todo = [t for t in tasks if '%s|%s|%s' % (t[0], t[1], t[4]) not in res]
    print('fits tasks', len(tasks), 'todo', len(todo), flush=True)
    t0 = time.time()
    partial = out_p.with_suffix('.json.partial.json')
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_fit_worker, t) for t in todo]
        for i, fu in enumerate(as_completed(futs), 1):
            scheme, tag, kind, rec = fu.result()
            res['%s|%s|%s' % (scheme, tag, kind)] = dict(
                scheme=scheme, tag=tag, kind=kind, **rec)
            if i % 8 == 0 or i == len(todo):
                payload = dict(generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                               summary=dict(n=len(res), wall_s=round(time.time() - t0, 1),
                                            workers=workers),
                               results=res)
                partial.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                                   encoding='utf-8')
                print('[%d/%d] %.0fs %s/%s/%s' % (i, len(todo), time.time() - t0,
                                                  scheme, tag, kind), flush=True)
    payload = dict(generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                   summary=dict(n=len(res), wall_s=round(time.time() - t0, 1),
                                workers=workers),
                   results=res)
    out_p.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                     encoding='utf-8')
    if partial.exists():
        try:
            partial.unlink()
        except Exception:
            pass
    print('wrote', out_p, 'n', len(res), 'wall', round(time.time() - t0, 1))


def stage_special():
    """环氧化-0.7V：V 族与 AUTO 全部候选明细（rwp/bic/门/相关/参数）。"""
    sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import numpy as np
    import fit_engine as fe
    import fit_cache as fc
    tag = 'MoO3-环氧化-0.7V'
    sp = load_spectra()
    s = sp[tag]
    out = dict(tag=tag, generated=time.strftime('%Y-%m-%d %H:%M:%S'),
               runs={}, candidates={})
    for kind in ('V', 'AUTO'):
        fc.reset()
        t0 = time.time()
        if kind == 'V':
            res = fe.fit_spectrum(s['f'], s['zre'], -s['nzim'],
                                  models=['V'], auto=True)
        else:
            res = fe.fit_spectrum(s['f'], s['zre'], -s['nzim'],
                                  models=['AUTO'], auto=True)
        secs = time.time() - t0
        dec = res.get('dec') or {}
        fits = res.get('fits') or {}
        gates = dec.get('gates') or {}
        out['runs'][kind] = _summarize(res, kind)
        out['runs'][kind]['secs'] = round(secs, 2)
        for m, fit in fits.items():
            g = gates.get(m) or {}
            row = out['candidates'].setdefault(m, {})
            row[kind] = dict(
                rwp_w=_num(fit.get('rwp_w'), 4),
                bic=_num(fit.get('bic'), 2),
                nparam=_num(fit.get('nparam'), 0),
                hard=list(g.get('hard') or []),
                warn=list(g.get('warn') or []),
                max_corr=_num(fit.get('max_corr'), 4),
                cond_number=_num(fit.get('cond_number'), 1),
                corr_top=([str(fit.get('corr_top')[0]), str(fit.get('corr_top')[1]),
                           _num(fit.get('corr_top')[2], 4)]
                          if fit.get('corr_top') else None),
                params={k: _num(v) for k, v in (fit.get('params') or {}).items()},
                rel_se={k: _num(v, 4) for k, v in (fit.get('rel_se') or {}).items()})
    out['route'] = out['runs']['AUTO'].get('route')
    out['diagnostics'] = out['runs']['AUTO'].get('diagnostics')
    p = BANK / 'moo3_d4_special.json'
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', p, 'candidates', len(out['candidates']))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--stage', default='all',
                    choices=['light', 'fits', 'special', 'all'])
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--only', default=None,
                    help='逗号分隔 tag 过滤（fits 阶段）')
    ap.add_argument('--schemes', default=None,
                    help='逗号分隔方案过滤（fits 阶段）')
    a = ap.parse_args()
    only = set(a.only.split(',')) if a.only else None
    schemes = set(a.schemes.split(',')) if a.schemes else None
    if a.stage in ('light', 'all'):
        stage_light()
    if a.stage in ('special', 'all'):
        stage_special()
    if a.stage in ('fits', 'all'):
        stage_fits(workers=a.workers, only=only, schemes=schemes)


if __name__ == '__main__':
    main()

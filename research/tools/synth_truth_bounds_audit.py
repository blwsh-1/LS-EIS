# -*- coding: utf-8 -*-
"""合成谱真值-边界可行性审计（Track 0，2026-12-27）。

目的：检查 synth_140 的真值参数是否落在对应库模型的有效 bounds 内并留足边，
区分「算法路由错误」与「合成真值本身越界/贴边」。重点复核 V 族 Q 下界：
  · 现行口径 `_register_vk._bounds`：Q_lo = tau_lo**0.3 / r_max（n=0.3 端）
  · 修正口径（待 Track 1 落地）：Q_lo = tau_lo / r_max（n=1 端，最小包络）
同时复算当前 AUTO 路线（research/synth_bank/route_auto_synth140_p9.json）在
全量 140 与“干净子集”（剔除真值越界/贴边行）上的 V 族→P 族误判数。

输出：research/synth_bank/synth_truth_bounds_audit.json
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

for _k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
           'NUMEXPR_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
    os.environ.setdefault(_k, '1')

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]

import fit_models as fm  # noqa: E402
from circuit_builder import build_circuit  # noqa: E402

BANK = ROOT / 'research' / 'synth_bank'
SYNTH = BANK / 'synth_140_20261220.jsonl'
ROUTE = BANK / 'route_auto_synth140_p9.json'
OUT = BANK / 'synth_truth_bounds_audit.json'

# 合成电路 -> 库中对应模型（p40 库里无对应拓扑）
MAP = {
    'K1': 'V-K1-ZARC', 'K2': 'V-K2-ZARC', 'K3': 'V-K3-ZARC',
    'K1W': 'V-K1-ZARC-W', 'K1L': 'V-K1-ZARC-L',
    'RW': 'P-RW', 'arcRL': 'P-arcRL', 'arc3RL': 'P-3arcRL',
    'nested1': 'N-nested2-R', 'p03': 'N-nested2-R',
    'p39': 'P-arcLpar', 'p3branch': 'P-3branch', 'pads': 'P-ads',
    'p40': None,
}
V_TRUTH = ('K1', 'K2', 'K3', 'K1W', 'K1L')
V_EQUIV_EXTRA = ('nested1',)

# 与 fit_decide.decide 的 q_bound 判据一致：占 log 区间 <2% 即判贴界
Q_BOUND_FRAC = 0.02


def _v_bounds(md, w, z, q_exp):
    """复刻 fit_models._register_vk._bounds，Q 下界指数可切换（0.3 现行 / 1.0 修正）。"""
    cb = build_circuit(fm._vk_circuit(md['K'], 'ZARC', md.get('diffusion'),
                                      md.get('with_L')))
    slo, shi = cb['bounds']
    lo, hi = list(map(float, slo)), list(map(float, shi))
    pn = list(md['param_names'])
    q_idx = [i for i, p in enumerate(pn) if p.startswith('Q')]
    r_idx = [i for i, p in enumerate(pn) if re.fullmatch(r'R\d+', p)]
    rs_idx = (pn.index('Rs') if 'Rs' in pn
              else (pn.index('R1') if 'R1' in pn else None))
    w = np.asarray(w, float)
    z = np.asarray(z, complex)
    w_min, w_max = max(float(np.min(w)), 1e-12), float(np.max(w))
    zmax = max(float(np.max(np.abs(z))), 1e-9)
    r_max, r_min = 10.0 * zmax, 0.01 * zmax
    tau_lo, tau_hi = 1.0 / w_max / 10.0, 10.0 / w_min
    for i in q_idx:
        lo[i] = max(lo[i], tau_lo ** float(q_exp) / r_max)
        hi[i] = min(hi[i], tau_hi / r_min)
    for i in r_idx:
        lo[i] = max(lo[i], r_min)
        hi[i] = min(hi[i], r_max)
    if rs_idx is not None:
        lo[rs_idx] = max(lo[rs_idx], 0.3 * float(np.min(np.real(z))))
        hi[rs_idx] = min(hi[rs_idx], r_max)
    return lo, hi


def _bounds(md, w, z, q_exp):
    if md.get('K') is not None and callable(md.get('bounds')):
        return _v_bounds(md, w, z, q_exp)
    b = md.get('bounds')
    if callable(b):
        lo, hi = b(w, z)
    else:
        lo, hi = b
    return list(map(float, lo)), list(map(float, hi))


def _check(params, pn, lo, hi):
    out, qnear = [], []
    for nm, l, h in zip(pn, lo, hi):
        v = float(params[nm])
        if v < l * (1 - 1e-9):
            out.append(f'{nm}={v:.4g} < lo={l:.4g}（{v/l:.3g}×）')
        elif v > h * (1 + 1e-9):
            out.append(f'{nm}={v:.4g} > hi={h:.4g}（{v/h:.3g}×）')
        if nm.startswith('Q') and l > 0 and h > l and v > 0:
            lq, hq, lv = np.log10(l), np.log10(h), np.log10(v)
            frac = (lv - lq) / (hq - lq)
            if frac < Q_BOUND_FRAC or frac > 1.0 - Q_BOUND_FRAC:
                qnear.append(f'{nm} log位置 {frac:.3f}（距边界 '
                             f'{min(lv-lq, hq-lv):.3f} dec）')
    return out, qnear


def main():
    rows = [json.loads(ln) for ln in open(SYNTH, encoding='utf-8') if ln.strip()]
    route = json.load(open(ROUTE, encoding='utf-8'))

    out_rows, flagged_old_ids, flagged_new_ids = [], [], []
    for r in rows:
        circ = r['circuit']
        mn = MAP.get(circ)
        f = np.asarray(r['f'], float)
        z = np.asarray(r['zre'], float) + 1j * np.asarray(r['zim'], float)
        w = 2 * np.pi * f
        ch = (route.get(r['id']) or {}).get('chosen')
        st = (route.get(r['id']) or {}).get('state')
        rec = dict(id=r['id'], circuit=circ, spec=r['spec'],
                   mapped_model=mn, chosen=ch, state=st)
        if mn is None:
            rec.update(status='no_library_model')
            out_rows.append(rec)
            continue
        md = fm.MODELS[mn]
        pn = list(md['param_names'])
        miss = [nm for nm in pn if nm not in r['params']]
        if miss:
            rec.update(status='param_name_mismatch', missing=miss)
            out_rows.append(rec)
            continue
        res = {}
        for tag, qe in (('old', 0.3), ('new', 1.0)):
            lo, hi = _bounds(md, w, z, qe)
            o, qn = _check(r['params'], pn, lo, hi)
            res[tag] = dict(out=o, q_near=qn)
        flag_old = bool(res['old']['out'] or res['old']['q_near'])
        flag_new = bool(res['new']['out'] or res['new']['q_near'])
        rec.update(status='ok', old=res['old'], new=res['new'],
                   flagged_old=flag_old, flagged_new=flag_new)
        if flag_old:
            flagged_old_ids.append(r['id'])
        if flag_new:
            flagged_new_ids.append(r['id'])
        out_rows.append(rec)

    def _metrics(circuits):
        ids = [r['id'] for r in rows if r['circuit'] in circuits]
        clean = [i for i in ids if i not in set(flagged_old_ids)]
        p_full = [i for i in ids
                  if str((route.get(i) or {}).get('chosen', '')).startswith('P-')]
        p_clean = [i for i in clean
                   if str((route.get(i) or {}).get('chosen', '')).startswith('P-')]
        return dict(n_full=len(ids), p_full=len(p_full), p_full_ids=p_full,
                    n_clean=len(clean), p_clean=len(p_clean),
                    p_clean_ids=p_clean)

    seen_circ = {}
    for r in rows:
        seen_circ.setdefault(r['circuit'], r['spec'])
    summary = dict(
        n_rows=len(rows),
        n_mapped=sum(1 for x in out_rows if x.get('status') == 'ok'),
        unmapped_circuits=[c for c, m in MAP.items() if m is None],
        flagged_old_n=len(flagged_old_ids), flagged_old_ids=flagged_old_ids,
        flagged_new_n=len(flagged_new_ids), flagged_new_ids=flagged_new_ids,
        flagged_detail=[x for x in out_rows
                        if x.get('flagged_old') or x.get('flagged_new')],
        v_truth=_metrics(set(V_TRUTH)),
        v_equiv=_metrics(set(V_TRUTH) | set(V_EQUIV_EXTRA)),
        mapping=MAP, circuits={k: seen_circ[k] for k in MAP},
        q_bound_frac=Q_BOUND_FRAC,
        old_formula='Q_lo = tau_lo**0.3 / r_max',
        new_formula='Q_lo = tau_lo / r_max',
    )
    OUT.write_text(json.dumps(dict(summary=summary, rows=out_rows),
                              ensure_ascii=False, indent=1), encoding='utf-8')
    print('wrote', OUT)
    for k in ('flagged_old_n', 'flagged_old_ids', 'flagged_new_n',
              'flagged_new_ids', 'v_truth', 'v_equiv'):
        print(k, '=', summary[k])
    for x in summary['flagged_detail']:
        print(' ', x['id'], x['circuit'], x['mapped_model'],
              'old:', x.get('old'), 'new:', x.get('new'))


if __name__ == '__main__':
    main()

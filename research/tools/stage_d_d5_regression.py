# -*- coding: utf-8 -*-
"""Stage D5：生产开关关闭时与当前生产基线一致性抽检（只读）。

输出：research/synth_bank/stage_d_d5_prod_off_check.json
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]

SPOT = [
    'MoO3-OER-0.7V', 'MoO3-环氧化-0.7V', 'MoO3-环氧化-0.8V', 'MoO3-环氧化-1V',
    'z3633835:EIS_state_III_25C01__last', 'z3633835:EIS_state_I_25C08__first',
    'S134_pads_v3', 'S049_RW_v8', 'S097_p39_v3', 'G04_par2w_v3',
]


def main():
    for k in ('BMDRT_POOL_PARITY', 'BMDRT_WINDOW_GATE_SHADOW'):
        os.environ.pop(k, None)
    import fit_route as fr
    import fit_decide as fd
    import numpy as np
    import fit_engine as fe
    import q_bound_ab_eval as qb
    assert not fr.pool_parity_enabled() and not fd.window_gate_shadow_enabled()
    base = json.loads((BANK / 'x_integrated_eval.json').read_text(
        encoding='utf-8'))['results']
    data = {rid: (f, zre, zim) for _, rid, f, zre, zim in qb._rows('all')}
    rows = {}
    for rid in SPOT:
        if rid not in data or rid not in base:
            continue
        f, zre, zim = data[rid]
        f = np.asarray(f, float); zre = np.asarray(zre, float); zim = np.asarray(zim, float)
        o = np.argsort(f); f, zre, zim = f[o], zre[o], zim[o]
        res = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
        dec = res['dec']; b = base[rid]
        ch = res.get('chosen')
        ft = (res.get('fits') or {}).get(ch) or {}
        rows[rid] = dict(
            chosen=ch, state=dec.get('state'),
            rwp_w=(round(float(ft['rwp_w']), 5) if ft.get('rwp_w') is not None else None),
            bic=(round(float(ft['bic']), 3) if ft.get('bic') is not None else None),
            admissible=list(dec.get('admissible') or []),
            base_chosen=b.get('chosen'), base_state=b.get('state'),
            base_rwp=b.get('rwp_w_chosen'), base_bic=b.get('bic_chosen'),
            base_admissible=list(b.get('admissible') or []),
            identical=(ch == b.get('chosen') and dec.get('state') == b.get('state')
                       and (round(float(ft['rwp_w']), 5) if ft.get('rwp_w') is not None else None)
                       == b.get('rwp_w_chosen')
                       and (round(float(ft['bic']), 3) if ft.get('bic') is not None else None)
                       == b.get('bic_chosen')
                       and set(dec.get('admissible') or []) == set(b.get('admissible') or [])),
        )
    out = dict(meta=dict(script='stage_d_d5_regression.py',
                         flags=dict(BMDRT_POOL_PARITY=False,
                                    BMDRT_WINDOW_GATE_SHADOW=False),
                         baseline='x_integrated_eval.json'),
               n=len(rows), identical=sum(1 for r in rows.values() if r['identical']),
               results=rows)
    p = BANK / 'stage_d_d5_prod_off_check.json'
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print('spot n', out['n'], 'identical', out['identical'])
    for rid, r in rows.items():
        if not r['identical']:
            print(' DIFF', rid, r)
    print('wrote', p)


if __name__ == '__main__':
    main()

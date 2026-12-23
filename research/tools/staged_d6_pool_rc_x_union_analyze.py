# -*- coding: utf-8 -*-
"""汇总合并池确认结果（AUTO 池 + X 36）并与基线对比。只读。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
U = BANK / 'staged_d6_pool_rc_x_union.json'
EV = BANK / 'staged_d6_pool_rc_x_eval.json'
OUT = BANK / 'staged_d6_pool_rc_x_union_summary.json'
TAB = ROOT / 'research' / 'reports' / 'staged_d6_pool_rc_x_union_tables.md'
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]

DUP_PAIRS = [('X-RSER-K1-ZARC-W', 'N-nested1-W'),
             ('X-RSER-K1-ZARC-Ws', 'N-nested1-Ws'),
             ('X-RSER-K1-ZARC-Wo', 'N-nested1-Wo')]


def main():
    import fit_complexity as fcx
    u = json.loads(U.read_text(encoding='utf-8'))['results']
    ev = json.loads(EV.read_text(encoding='utf-8'))['results']
    tags = sorted(u)
    rows = []
    for tag in tags:
        r = u[tag]
        b = ev['auto|' + tag]
        if r.get('error'):
            rows.append(dict(tag=tag, error=r['error'][:200]))
            continue
        ch, st = r['chosen'], r['state']
        ft = (r.get('fits') or {}).get(ch) or {}
        gate = {'hard': ft.get('hard') or [], 'warn': ft.get('warn') or []}
        idt = fcx._identifiability(ft, gate)
        br = b['dec']['rwp_w_chosen']
        ur = r['dec']['rwp_w_chosen']
        # baseline-model drift check in union run
        max_drift = 0.0
        for m, v in (b.get('fits') or {}).items():
            uv = (r.get('fits') or {}).get(m)
            if uv and uv.get('bic') is not None and v.get('bic') is not None:
                max_drift = max(max_drift, abs(uv['bic'] - v['bic']))
        # duplicate-pair differences in union run
        dup = []
        for xm, nm in DUP_PAIRS:
            xv = (r.get('fits') or {}).get(xm) or {}
            nv = (r.get('fits') or {}).get(nm) or {}
            if xv.get('bic') is not None and nv.get('bic') is not None:
                dup.append(dict(
                    x=xm, n=nm,
                    bic_diff=round(xv['bic'] - nv['bic'], 6),
                    rwp_diff=round((xv.get('rwp_w') or 0) - (nv.get('rwp_w') or 0), 6),
                    x_hard=list(xv.get('hard') or []),
                    n_hard=list(nv.get('hard') or []),
                ))
        fb = ft.get('frac_best')
        flags = []
        if fb is not None and fb < 0.8:
            flags.append('multi_start_unstable')
        if ft.get('acf') is not None and ft['acf'] > 0.85:
            flags.append('residual_structured')
        rows.append(dict(
            tag=tag,
            base_chosen=b['chosen'], base_state=b['state'],
            base_rwp=round(br, 4) if br is not None else None,
            base_bic=round(b['dec']['bic_chosen'], 3),
            union_chosen=ch, union_state=st,
            union_rwp=round(ur, 4) if ur is not None else None,
            union_bic=round(ft.get('bic'), 3) if ft.get('bic') is not None else None,
            chosen_changed=(ch != b['chosen']),
            state_changed=(st != b['state']),
            rwp_delta_pct=(round(100.0 * (ur / br - 1.0), 2)
                           if br and ur else None),
            chosen_nparam=(fcx.describe(ch) or {}).get('nparam'),
            chosen_severe=bool(idt.get('severe')),
            chosen_caution=bool(idt.get('caution')),
            chosen_flags=flags,
            frac_best=fb, acf=ft.get('acf'),
            rel_se_max=ft.get('rel_se_max'),
            hard=list(ft.get('hard') or []),
            warn=[str(x) for x in (ft.get('warn') or [])][:6],
            is_rsr_k1_dup=bool(str(ch).startswith('X-RSER-K1-')),
            max_baseline_bic_drift=round(max_drift, 6),
            dup_pairs=dup,
            secs=round(r.get('secs') or 0, 1),
            base_secs=round(b.get('secs') or 0, 1),
        ))
    ok = [x for x in rows if 'error' not in x]
    summarized = dict(
        n=len(ok),
        chosen_changed=[(x['tag'], x['base_chosen'], x['union_chosen'])
                        for x in ok if x['chosen_changed']],
        state_changed=[(x['tag'], x['base_state'], x['union_state'])
                       for x in ok if x['state_changed']],
        state_improved=[(x['tag'], x['base_state'], x['union_state'])
                        for x in ok if x['state_changed']
                        and x['union_state'] == 'A'],
        state_worsened=[(x['tag'], x['base_state'], x['union_state'])
                        for x in ok if x['state_changed']
                        and x['base_state'] == 'A'
                        and x['union_state'] != 'A'],
        chosen_dup_rsr_k1=[x['tag'] for x in ok if x['is_rsr_k1_dup']],
        chosen_with_evidence_flags=[(x['tag'], x['union_chosen'], x['chosen_flags'],
                                     x['frac_best'], x['rel_se_max'],
                                     x['chosen_severe'])
                                    for x in ok if x['chosen_flags'] or x['chosen_severe']],
        max_baseline_bic_drift=max((x['max_baseline_bic_drift'] for x in ok),
                                   default=None),
        secs_base=round(sum(x['base_secs'] for x in ok), 1),
        secs_union=round(sum(x['secs'] for x in ok), 1),
        secs_ratio=round(sum(x['secs'] for x in ok)
                         / max(sum(x['base_secs'] for x in ok), 1e-9), 2),
    )
    OUT.write_text(json.dumps(dict(summary=summarized, rows=rows),
                              ensure_ascii=False, indent=1), encoding='utf-8')

    L = ['# 合并池确认表（AUTO 池 + X 36；14 条 MoO3）\n',
         '| 谱 | 基线 chosen/state/Rwp | 合并 chosen/state/Rwp | ΔRwp% | chosen 属性 | frac_best | rel_se_max | 备注 |',
         '|---|---|---|---|---|---|---|---|']
    for x in ok:
        L.append('| %s | %s/%s/%.2f | %s/%s/%.2f | %+.1f | %s | %s | %s | %s |' % (
            x['tag'], x['base_chosen'], x['base_state'], x['base_rwp'] or 0,
            x['union_chosen'], x['union_state'], x['union_rwp'] or 0,
            x['rwp_delta_pct'] or 0,
            ('severe' if x['chosen_severe'] else 'ok')
            + (',dup-RSER-K1' if x['is_rsr_k1_dup'] else ''),
            ('%.2f' % x['frac_best']) if x['frac_best'] is not None else '-',
            ('%.2f' % x['rel_se_max']) if x['rel_se_max'] is not None else '-',
            ('flags=' + ','.join(x['chosen_flags'])) if x['chosen_flags'] else ''))
    L.append('')
    TAB.write_text('\n'.join(L), encoding='utf-8')
    print(json.dumps(summarized, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()

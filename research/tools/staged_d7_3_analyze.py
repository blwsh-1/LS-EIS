# -*- coding: utf-8 -*-
"""汇总 D7.3 首批结果：内部 CV / 全折 CV / 配对 block bootstrap 三路判定。"""
import json
from pathlib import Path

BANK = Path(__file__).resolve().parents[2] / 'research' / 'synth_bank'


def _dir(a, b):
    if a is None or b is None:
        return None
    return 'L' if a < b else 'nonL'


def main():
    d = json.loads((BANK / 'staged_d7_3_crosstopo.json').read_text(encoding='utf-8'))['results']
    out = {}
    for tag, r in sorted(d.items()):
        if r.get('error'):
            out[tag] = dict(error=r['error'])
            continue
        rows = []
        for c in r['comparisons']:
            iv, av = [], []
            k5i = None
            for K in ('4', '5', '7'):
                v = c['per_split'][K]
                iv.append(_dir(v['L_interior_wrms'], v['nonL_interior_wrms']))
                av.append(_dir(v['L_all_wrms'], v['nonL_all_wrms']))
                if K == '5':
                    k5i = (v['L_interior_wrms'], v['nonL_interior_wrms'])
            bl, bn = c['boot_sig_L_blocks'], c['boot_sig_nonL_blocks']
            bd = 'L' if bl >= 2 else ('nonL' if bn >= 2 else 'none')
            il_d = ('L' if all(x == 'L' for x in iv) else
                    'nonL' if all(x == 'nonL' for x in iv) else 'mixed')
            if il_d == 'L' and bd == 'L':
                ver = 'L_consistent'
            elif il_d == 'nonL' and bd == 'nonL':
                ver = 'nonL_consistent'
            elif il_d in ('L', 'nonL') and bd == 'none':
                ver = f'{il_d}_cv_only'
            elif il_d in ('L', 'nonL') and bd in ('L', 'nonL'):
                ver = f'conflict_cv_{il_d}_boot_{bd}'
            else:
                ver = f'cv_mixed_boot_{bd}'
            b4 = c['paired_boot_K5']['4']
            rows.append(dict(
                L=c['L_model'], nonL=c['nonL_model'],
                interior_votes=iv, all_votes=av,
                K5_interior_wrms_L=k5i[0] if k5i else None,
                K5_interior_wrms_nonL=k5i[1] if k5i else None,
                boot_b4_ci=[round(b4['ci_lo'], 7), round(b4['ci_hi'], 7)],
                boot_b4_prob_L=round(b4['prob_L_better'], 3),
                verdict=ver,
            ))
        failed_folds = sum(1 for m in r['cv'] for K in r['cv'][m]
                           for fi in r['cv'][m][K]['fold_info'] if fi.get('failed'))
        out[tag] = dict(
            L_model=r['L_model'],
            corr_lag={m: r['full_fit'][m]['resid_corr_lag'] for m in r['full_fit']},
            full_rwp={m: r['full_fit'][m]['rwp_w_full_pct'] for m in r['full_fit']},
            failed_folds=failed_folds, rows=rows,
        )
    (BANK / 'staged_d7_3_summary.json').write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    for tag, v in out.items():
        print(tag, 'L=', v.get('L_model'), 'corr_lag', v.get('corr_lag'), 'failed_folds', v.get('failed_folds'))
        for row in v.get('rows') or []:
            print('   vs', row['nonL'], row['verdict'], 'int', row['interior_votes'],
                  'all', row['all_votes'], 'K5i', row['K5_interior_wrms_L'], row['K5_interior_wrms_nonL'],
                  'b4CI', row['boot_b4_ci'])


if __name__ == '__main__':
    main()

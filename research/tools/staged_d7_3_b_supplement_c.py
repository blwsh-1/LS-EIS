# -*- coding: utf-8 -*-
"""补算 MoO3-环氧化-0.7V 的 C 组最佳可区分的被排除非 L 候选（P-2arc-Win）诊断 CV。

原因：主流程 c_model 取被排除总体最优，在环氧化-0.7 上恰好就是 L 候选 P-3arcRL 本身，
过滤 m != m_L 后 C 组为空。按“被硬门排除的强竞争模型”定义，补最强被排除非 L 候选的诊断 CV。
仅诊断、不进主裁决、不做 bootstrap。结果直接合并进 staged_d7_3_b.json 与 summary。
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

for _k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
    import os
    os.environ.setdefault(_k, '1')

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
sys.path[:0] = [str(ROOT / 'research' / 'tools'),
                str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]


def main():
    import numpy as np
    import fit_models as fm
    import fit_d7_v2 as d7
    import staged_d7_3_b_crosstopo as s
    import fit_engine as fe

    bpath = BANK / 'staged_d7_3_b.json'
    bdoc = json.loads(bpath.read_text(encoding='utf-8'))
    r = bdoc['results']['MoO3-环氧化-0.7V']
    already = [c['model'] for c in r['c_group_diagnostic']]
    if already:
        print('C diagnostic already populated:', already)
        return

    # 从 fit cache 恢复任务需要的 w/z/folds；_prep_spectrum 需要 fe 拟合，直接取任务谱
    tasks = [t for t in s._load_tasks() if t[1] == 'MoO3-环氧化-0.7V']
    corpus, tag, sub, f, zre, zim = tasks[0]
    f = np.asarray(f, float)
    z = np.asarray(zre, float) + 1j * np.asarray(zim, float)
    o = np.argsort(f)
    f, z = f[o], z[o]
    w = 2 * np.pi * f

    # 用 fold cache 里已有的 P-3arcRL audit 对齐 folds（直接从 _make_folds 重现，完全确定）
    cfg_folds = {cn: s._make_folds(f, s.GUARD_DEC, s.K_FOLDS, cfg['embargo'])
                 for cn, cfg in s.CONFIGS.items()}

    # 重新跑 AUTO_REAL 只为拿 admissible/gates 与该被排模型 rwp 的核对信息（约 20s）
    res = fe.fit_spectrum(f, z.real, z.imag, models=['AUTO_REAL'], auto=True)
    dec = res.get('dec') or {}
    fits = res.get('fits') or {}
    adm_set = set(dec.get('admissible') or [])
    mL = r['L_model']
    bmods = r['b_models']
    excl_nonl = sorted([m for m, ft in fits.items()
                        if m not in adm_set and not d7.model_has_inductor(m)
                        and ft.get('rwp_w') is not None and not ft.get('skipped')
                        and m not in bmods],
                       key=lambda m: fits[m]['rwp_w'])
    mC = excl_nonl[0]
    print('supplement C model:', mC, 'rwp=', fits[mC]['rwp_w'],
          'hard gates=', ((dec.get('gates') or {}).get(mC) or {}).get('hard'))

    fit_tasks = []
    for cn, folds in cfg_folds.items():
        for fl in folds:
            fit_tasks.append(dict(key=(tag, cn, fl['k'], mC), w=w, z=z, model=mC,
                                  fold=fl, corr_lag=4))
    fout = {}
    with ProcessPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(s._fit_fold_task, ft) for ft in fit_tasks]
        for fu in as_completed(futs):
            k, rr = fu.result()
            fout[k] = rr
    # 从折缓存取同一次主流程跑出的 L 折结果，保证配对一致
    cd = json.loads((BANK / 'staged_d7_3_b_foldcache.json').read_text(encoding='utf-8'))
    for ks, v in cd['fits_out'].items():
        tpart, cpart, kpart, mpart = ks.split('|', 3)
        if tpart == tag and mpart == mL:
            fout[(tpart, cpart, int(kpart), mpart)] = v
    rL_cfg = r['configs']['main']['models'][mL]
    mC_rows = s._cv_rows_for_cfg(fout, tag, 'main', cfg_folds['main'], mL, mC)
    _, c_dir, c_bad = s._cv_dir_from_rows(mC_rows)
    # 同步把该模型的 configs 摘要补上，便于复查
    for cn in s.CONFIGS:
        rows_c = [fout[(tag, cn, fl['k'], mC)] for fl in cfg_folds[cn]]
        oos = np.full(len(f), np.nan)
        for fl, rr in zip(cfg_folds[cn], rows_c):
            if not rr.get('failed'):
                oos[np.asarray(fl['te'], int)] = rr['test']['mean_se']
        r['configs'][cn]['models'][mC] = dict(
            wrms_pct=round(float(np.sqrt(np.nanmean(oos)) * 100), 4) if np.isfinite(oos).any() else None,
            mean_se=(float(np.nanmean(oos)) if np.isfinite(oos).any() else None),
            unstable_folds=sum(1 for rr in rows_c if (rr.get('audit') or {}).get('optimization_unstable')),
            failed_folds=sum(1 for rr in rows_c if rr.get('failed')),
            fold_audits=[(rr.get('audit') if not rr.get('failed') else dict(fold_id=fl['k'], failed=True)) for fl, rr in zip(cfg_folds[cn], rows_c)],
        )
    r['c_models'] = [mC]
    r['models'] = list(dict.fromkeys(list(r['models']) + [mC]))
    r['c_group_diagnostic'].append(dict(
        model=mC, role='diagnostic_only_not_in_verdict',
        L_model=mL, L_main_wrms=rL_cfg.get('wrms_pct'),
        C_main_wrms=r['configs']['main']['models'][mC]['wrms_pct'],
        cv_dir=c_dir, cv_n_bad_folds=c_bad, cv_rows=mC_rows,
        hard_gates=[str(x) for x in (((dec.get('gates') or {}).get(mC) or {}).get('hard') or [])][:6],
        full_spectrum_rwp_pct=round(float(fits[mC]['rwp_w']), 4),
        note='C 组补算：最强被排除非 L 竞争模型；仅诊断 CV，不进主裁决、不做 bootstrap',
    ))
    r['c_supplement_note'] = ('主脚本 c_model 取被排除总体最优恰为 m_L 本身导致 C 为空；'
                              f'由 staged_d7_3_b_supplement_c.py 补最强被排除非 L {mC}')
    bpath.write_text(json.dumps(bdoc, ensure_ascii=False, indent=1), encoding='utf-8')
    print('merged supplemental C diagnostic into', bpath)


if __name__ == '__main__':
    main()

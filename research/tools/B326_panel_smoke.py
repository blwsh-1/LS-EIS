# -*- coding: utf-8 -*-
"""面板契约冒烟：两条「拆门后有模型但不可采纳」的真实谱。

只读验证，不改生产代码。检查四件事：
  1. fit_spectrum 能给出 chosen，且 adopt.ok=False（不可采纳被正确标注）；
  2. 导出层 export_data._unadoptable() 判为不可采纳；
  3. 导出层的拟合线模型 _fit_model() 改用 winner（不拿不可采纳的 chosen 画线）；
  4. 采纳/电路图模型 _picked_model() 仍取 chosen（便于检查它为何不合格）。

用法：python B326_panel_smoke.py [--negative-control]
输出：B326_panel_smoke.json
      （--negative-control 时另写 B326_panel_smoke_negative_control.json）

--negative-control：把 adopt 改成 ok=True（可采纳），导出应得 adoptable=1 且
fit_model 回落 chosen。若断言仍为真，说明测试恒真、无区分力。这是为排除
"假阳性"而加的自动化阴性对照（审核 2026-12-14 要求）。
"""
import argparse
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, r'D:\bmdrt_fit\panel'):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import fit_engine as FE           # noqa: E402
import export_data                # noqa: E402

STATE = r'C:/Users/chiyu/AppData/Local/ls_fit/workspace/state.json'
CASES = ['2EMC1-1_0670mA', '2EMC1-1_0750mA']
OUT = os.path.join(HERE, 'B326_panel_smoke.json')


def negative_control(rec, spec, cid, winner):
    """阴性对照：把 adopt 改成 ok=True（可采纳），导出应得 adoptable=1、
    fit_model 回落 chosen。若断言仍为真，说明测试无区分力。"""
    rec2 = dict(rec)
    rec2['adopt'] = dict(ok=True, ratio=1.0)
    try:
        tables = export_data.build_datasets(
            [rec2], {cid: spec}, ['summary'], models=FE.MODELS)
        tbl = tables[0]
        idx = {h: i for i, h in enumerate(tbl['header'])}
        data = tbl['rows'][0]
        got = dict(chosen_model=data[idx['chosen_model']],
                   adoptable=data[idx['adoptable']],
                   fit_model=data[idx['fit_model']])
        # 期望：adoptable 非 0，且 fit_model 不再是 winner（回落 chosen）
        detected = (got['adoptable'] not in (0, '0')
                    and got['fit_model'] != winner)
        return dict(case=cid, adopt_override='ok=True', export_summary=got,
                    expected_detected=True, detected=bool(detected),
                    pass_=bool(detected))
    except Exception as exc:
        return dict(case=cid, adopt_override='ok=True',
                    error=f'{type(exc).__name__}: {exc}', pass_=False)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--negative-control', action='store_true',
                    help='另跑阴性对照，写独立 JSON')
    args = ap.parse_args(argv)

    st = json.load(open(STATE, encoding='utf-8'))['spectra']
    rows = []
    built = []
    for cid in CASES:
        sp = st[cid]
        f = np.array(sp['f'], float)
        zre = np.array(sp['zre'], float)
        zim = np.array(sp['zim'], float)
        r = FE.fit_spectrum(f, zre, zim, models=list(FE.FAMILY_MODELS['ALL']),
                            n_starts=None, auto=True, auto_L=False)
        dec, fits = r.get('dec') or {}, r.get('fits') or {}
        chosen, winner, adopt = r.get('chosen'), dec.get('winner'), dec.get('adopt')

        rec = dict(id=cid, name=sp.get('name') or (cid + '.csv'),
                   chosen=chosen, winner=winner, adopt=adopt,
                   fits=[dict(model=m, rwp_w=fits[m].get('rwp_w'),
                              rwp=fits[m].get('rwp')) for m in fits])
        # spec 按生产契约用 JSON 可序列化的 list，不要传 ndarray：
        # build_datasets 内部有 `sp.get('f') or ...` 的布尔判断，ndarray 会抛
        # ValueError: truth value of an array is ambiguous。
        spec = dict(id=cid, name=rec['name'],
                    f=f.tolist(), zre=zre.tolist(), zim=zim.tolist(), n=len(f))

        unad = export_data._unadoptable(rec)
        fit_model = export_data._fit_model(rec)
        picked = export_data._picked_model(rec)
        row = dict(
            case=cid,
            chosen=chosen, winner=winner,
            chosen_rwp=fits.get(chosen, {}).get('rwp_w') if chosen else None,
            adopt_ok=(adopt or {}).get('ok'),
            adopt_ratio=(adopt or {}).get('ratio'),
            unadoptable=bool(unad),
            fit_model=fit_model,
            picked_model=picked,
            fit_model_is_winner=(fit_model == winner),
            picked_is_chosen=(picked == chosen),
            pass_=bool(chosen and (adopt or {}).get('ok') is False
                       and unad and fit_model == winner and picked == chosen),
        )
        # 导出汇总行。契约：build_datasets(recs, specs, what)，specs 是
        # {id: spec} 的 dict；返回 [{'header': [...], 'rows': [[...], ...]}]。
        # 导出失败一律判本用例不通过（此前只记录 error、pass_ 仍为 True，
        # 导致 all_pass 假阳性）。
        try:
            tables = export_data.build_datasets(
                [rec], {cid: spec}, ['summary'], models=FE.MODELS)
            tbl = tables[0]
            hdr = tbl['header']
            data = tbl['rows'][0]
            idx = {h: i for i, h in enumerate(hdr)}
            got = {
                'chosen_model': data[idx['chosen_model']],
                'adoptable': data[idx['adoptable']],
                'fit_model': data[idx['fit_model']],
            }
            row['export_summary'] = got
            row['export_ok'] = True
            row['pass_'] = bool(row['pass_']
                                and got['adoptable'] in (0, '0')
                                and got['fit_model'] == winner)
        except Exception as exc:
            row['export_summary'] = dict(error=f'{type(exc).__name__}: {exc}')
            row['export_ok'] = False
            row['pass_'] = False
        rows.append(row)
        built.append((rec, spec, cid, winner))
        print('%s chosen=%s winner=%s rwp=%s adopt_ok=%s fit_model=%s pass=%s'
              % (cid, chosen, winner, row['chosen_rwp'], row['adopt_ok'],
                 fit_model, row['pass_']), flush=True)

    doc = dict(stage='B-3.2.6', kind='PANEL_CONTRACT_SMOKE',
               mode='READ_ONLY_NO_PRODUCTION_CHANGE',
               note='验证 adopt.ok=False 时导出/出图契约；不改代码、不写 state。',
               cases=rows, all_pass=all(r['pass_'] for r in rows))
    json.dump(doc, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    print('all_pass =', doc['all_pass'])

    if args.negative_control:
        nc = [negative_control(*b) for b in built]
        ndoc = dict(stage='B-3.2.6', kind='PANEL_CONTRACT_SMOKE_NEGATIVE_CONTROL',
                    mode='READ_ONLY_NO_PRODUCTION_CHANGE',
                    note='阴性对照：adopt.ok=True 时导出必须给出 adoptable!=0 且 '
                         'fit_model!=winner，用于排除断言恒真（假阳性）。',
                    cases=nc, all_pass=all(c['pass_'] for c in nc))
        nout = os.path.join(HERE, 'B326_panel_smoke_negative_control.json')
        json.dump(ndoc, open(nout, 'w', encoding='utf-8'),
                  ensure_ascii=False, indent=2)
        for c in nc:
            print('NEG %s -> adoptable=%s fit_model=%s detected=%s'
                  % (c['case'], (c.get('export_summary') or {}).get('adoptable'),
                     (c.get('export_summary') or {}).get('fit_model'),
                     c['detected']), flush=True)
        print('negative_control all_pass =', ndoc['all_pass'], '->', nout)
        return 0 if (doc['all_pass'] and ndoc['all_pass']) else 1
    return 0 if doc['all_pass'] else 1


if __name__ == '__main__':
    raise SystemExit(main())

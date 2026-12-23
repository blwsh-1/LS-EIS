# -*- coding: utf-8 -*-
"""S066 完整批一/批二逐模型明细（P9 交付第四组材料，只读重跑）。

用法：python research/tools/p9_s066_detail.py [--out path]
"""
from __future__ import annotations
import argparse, json, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
                str(ROOT / 'research' / 'tools')]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=str(ROOT / 'research' / 'synth_bank'
                                         / 'p9_s066_detail.json'))
    a = ap.parse_args(argv)
    import numpy as np
    import fit_engine as fe
    import fit_route as fr
    from fit_pipeline import fit_spectrum
    rows = [json.loads(l) for l in open(
        ROOT / 'research' / 'synth_bank' / 'synth_140_20261220.jsonl',
        encoding='utf-8') if l.strip()]
    r = [x for x in rows if x['id'] == 'S066_arcRL_v5'][0]
    f = np.asarray(r['f'], float)
    zre = np.asarray(r['zre'], float)
    zim = np.asarray(r['zim'], float)
    z = zre + 1j * zim
    o = np.argsort(f)
    sel, why, flags, ft = fr.route_models(f[o], z[o])
    out = dict(id=r['id'], spec=r['spec'], desc=r['desc'], circuit=r['circuit'],
               noise=r['noise'], npts=r['npts'], l_mode=r.get('l_mode'),
               fingerprint=ft, route_why=why, flags={k: bool(v) for k, v in flags.items()
                                                     if isinstance(v, (bool, int)) and k != 'confidence'},
               first_pool=sel, first=dict(why=why))
    t0 = time.time()
    # 批次划分（Stage B：核心 13 + 哨兵 3 / 低优先级 4）
    pool, b1, b2 = fr.escalation_batches(sel, ft=ft)
    out['pool'] = pool; out['batch1'] = b1; out['batch2'] = b2
    out['pool_sizes'] = dict(pool=len(pool), b1=len(b1), b2=len(b2))
    # 首轮：reproduce（Stage B：seed_basis=pool，与生产 fit_spectrum_auto 同口径）
    r0 = fit_spectrum(f, zre, zim, models=sel, seed_basis=pool)
    out['first'].update(chosen=r0['chosen'], state=(r0['dec'] or {}).get('state'),
                        rwp_w=(r0['fits'].get(r0['chosen']) or {}).get('rwp_w'))
    out['first']['fits'] = {m: dict(rwp_w=round(float(v['rwp_w']), 4) if v.get('rwp_w') is not None else None,
                                    bic=round(float(v['bic']), 2) if v.get('bic') is not None else None)
                            for m, v in r0['fits'].items()}
    esc, ewhy, emeta = fr.need_escalate(r0, ft)
    out['need_escalate'] = dict(esc=esc, why=ewhy, meta={k: emeta.get(k) for k in
                                                        ('state','rwp','thr','k','noise','why','veto')})
    out['need_escalate']['meta']['resid'] = emeta.get('resid')
    # 批一
    rb1 = fit_spectrum(f, zre, zim, models=b1, prefit=r0['fits'], seed_basis=pool)
    dec1 = rb1['dec'] or {}
    out['batch1_res'] = dict(chosen=rb1['chosen'], state=dec1.get('state'),
                             rwp_w=(rb1['fits'].get(rb1['chosen']) or {}).get('rwp_w'),
                             admissible=list(dec1.get('admissible') or []),
                             equivalent=list(dec1.get('equivalent') or []),
                             fit_counts=rb1.get('fit_counts'),
                             fits={m: dict(rwp_w=round(float(v['rwp_w']), 4) if v.get('rwp_w') is not None else None,
                                           bic=round(float(v['bic']), 2) if v.get('bic') is not None else None,
                                           prefit=bool(v.get('prefit')),
                                           hard=[str(x) for x in ((dec1.get('gates') or {}).get(m) or {}).get('hard', [])]
                                           if isinstance((dec1.get('gates') or {}).get(m), dict) else [])
                                   for m, v in rb1['fits'].items()})
    _sent = tuple(m for m in fr.SENTINEL_MODELS if m in set(pool))
    ok, fail, sm = fr.early_stop_check(rb1, ft, first=dict(
        state=emeta.get('state'), chosen=r0['chosen'], rwp=emeta.get('rwp')),
        first_pool=sel, sentinels=_sent)
    out['early_stop'] = dict(ok=ok, fail=fail, meta=sm, sentinels=list(_sent))
    # 批二（对完整池重跑，prefit 批一）
    # 用 full pool 而不是 batch2 only，是为了取到最终池内全部逐模型表
    rb2 = fit_spectrum(f, zre, zim, models=pool, prefit=rb1['fits'], seed_basis=pool)
    dec2 = rb2['dec'] or {}
    out['batch2_res'] = dict(chosen=rb2['chosen'], state=dec2.get('state'),
                             rwp_w=(rb2['fits'].get(rb2['chosen']) or {}).get('rwp_w'),
                             admissible=list(dec2.get('admissible') or []),
                             equivalent=list(dec2.get('equivalent') or []),
                             fit_counts=rb2.get('fit_counts'),
                             fits={m: dict(rwp_w=round(float(v['rwp_w']), 4) if v.get('rwp_w') is not None else None,
                                           bic=round(float(v['bic']), 2) if v.get('bic') is not None else None,
                                           prefit=bool(v.get('prefit')),
                                           in_batch1=(m in set(b1)),
                                           in_batch2=(m in set(b2)),
                                           hard=[str(x) for x in ((dec2.get('gates') or {}).get(m) or {}).get('hard', [])]
                                           if isinstance((dec2.get('gates') or {}).get(m), dict) else [])
                                   for m, v in rb2['fits'].items()})
    out['batch2_ran'] = sum(1 for v in rb2['fits'].values() if not v.get('prefit'))
    # 新跑批二明细（只列 batch2 里真正新拟合的）
    out['batch2_new'] = {m: out['batch2_res']['fits'][m] for m in b2 if m in out['batch2_res']['fits']}
    out['wall_s'] = round(time.time() - t0, 1)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print('first', out['first']['chosen'], out['first']['state'], out['first']['rwp_w'])
    print('esc', out['need_escalate']['esc'], out['need_escalate']['why'])
    print('b1', out['batch1_res']['chosen'], out['batch1_res']['state'], out['batch1_res']['rwp_w'])
    print('early_stop', ok, fail)
    print('b2', out['batch2_res']['chosen'], out['batch2_res']['state'], out['batch2_res']['rwp_w'])
    print('wrote', a.out, out['wall_s'], 's')


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
import os,sys,json,numpy as np
for k in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS'): os.environ.setdefault(k,'1')
sys.path[:0]=['app/panel','app']
import fit_engine as fe, fit_models as fm
rows=[json.loads(l) for l in open('research/synth_bank/synth_140_20261220.jsonl',encoding='utf-8') if l.strip()]
info={r['id']:r for r in rows}
for rid,model in [('S084_nested1_v3','P-arcRL1'),('S030_K3_v9','P-2arc-LR')]:
    r=info[rid]; f=np.asarray(r['f'],float); zre=np.asarray(r['zre'],float); zim=np.asarray(r['zim'],float)
    res=fe.fit_spectrum(f,zre,zim,models=[model],auto=False)
    dd=(res.get('fits') or {}).get(model,{})
    md=fm.MODELS[model]
    print('==',rid,model,md.get('circuit'))
    print(' rwp',dd.get('rwp_w'),'bic',dd.get('bic'),'frac_best',dd.get('frac_best'))
    p=dd.get('p'); rel=dd.get('rel_se') or {}
    if p is not None:
        b=md['bounds'](2*np.pi*f, zre+1j*zim) if callable(md['bounds']) else md['bounds']
        for nm,v,l,h in zip(md['param_names'],p,b[0],b[1]):
            print(f'   {nm:5s} = {v:.6g}  [{l:.3g},{h:.3g}]  rel_se={rel.get(nm)}')
    # check model's own positive-Im points
    try:
        zm=dd.get('zmodel')
        if zm is not None:
            print('   model pos Im points:', int(np.sum(np.asarray(zm).imag>0)), '/', len(zm), 'max Im/|Z|:', float(np.max(np.asarray(zm).imag/np.abs(zm))))
    except Exception as e: print(e)

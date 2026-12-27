# -*- coding: utf-8 -*-
"""试验：把 V 族 Q 下界包络从 tau_lo^0.3/r_max 放宽到 tau_lo/r_max（n=1 包络），
看 S007/S029/S030 的 V 真值模型能否恢复正常拟合。"""
import os,sys,json,re,numpy as np
for k in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS'): os.environ.setdefault(k,'1')
sys.path[:0]=['app/panel','app']
import fit_engine as fe, fit_models as fm

def wrap_relax(orig_fn, pn):
    q_idx=[i for i,p in enumerate(pn) if p.startswith('Q')]
    def b(w,z):
        lo,hi=orig_fn(w,z)
        lo=list(lo); hi=list(hi)
        w=np.asarray(w,float); w_max=max(float(np.max(w)),1e-12)
        z=np.asarray(z); zmax=max(float(np.max(np.abs(z))),1e-9); r_max=10*zmax
        tau_lo=1.0/w_max/10.0
        for i in q_idx:
            lo[i]=max(1e-30, min(float(lo[i]), tau_lo/r_max))
        return lo,hi
    return b

rows=[json.loads(l) for l in open('research/synth_bank/synth_140_20261220.jsonl',encoding='utf-8') if l.strip()]
info={r['id']:r for r in rows}
cases=[('S007_K1_v6','V-K1-ZARC'),('S029_K3_v8','V-K3-ZARC'),('S030_K3_v9','V-K3-ZARC')]
orig={nm:fm.MODELS[nm]['bounds'] for nm in set(m for _,m in cases)}
for rid,model in cases:
    r=info[rid]; f=np.asarray(r['f'],float); zre=np.asarray(r['zre'],float); zim=np.asarray(r['zim'],float)
    out={}
    for label,relax in [('orig',False),('qlo_n1',True)]:
        if relax:
            fm.MODELS[model]['bounds']=wrap_relax(orig[model], fm.MODELS[model]['param_names'])
        else:
            fm.MODELS[model]['bounds']=orig[model]
        res=fe.fit_spectrum(f,zre,zim,models=[model],auto=False)
        dd=(res.get('fits') or {}).get(model,{}); dec=res.get('dec') or {}
        g=(dec.get('gates') or {}).get(model,{})
        out[label]=dict(rwp=dd.get('rwp_w'),bic=dd.get('bic'),q_bound=dd.get('q_bound'),
                        frac_best=dd.get('frac_best'),hard=g.get('hard'),p=dd.get('p'))
    print('====',rid,model)
    for label in out:
        o=out[label]; print(f"  {label:6s} rwp={o['rwp']} bic={o['bic']} q_bound={o['q_bound']} frac={o['frac_best']} hard={o['hard']}")
        if o.get('p') is not None: print('     p=',np.round(np.asarray(o['p'],float),8))
    fm.MODELS[model]['bounds']=orig[model]

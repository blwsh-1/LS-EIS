# -*- coding: utf-8 -*-
"""整条 AUTO：V 族 Q 下界放宽到 tau_lo/r_max 后，4 个 V→P 案例的判决变化。"""
import os,sys,json,numpy as np
for k in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS'): os.environ.setdefault(k,'1')
sys.path[:0]=['app/panel','app']
import fit_models as fm

# 先给全部 V 族模型套上放宽的 Q 下界（仅试验用，不改源码）
def wrap_relax(orig_fn, pn):
    q_idx=[i for i,p in enumerate(pn) if p.startswith('Q')]
    def b(w,z):
        lo,hi=orig_fn(w,z); lo=list(lo); hi=list(hi)
        w=np.asarray(w,float); w_max=max(float(np.max(w)),1e-12)
        z=np.asarray(z); zmax=max(float(np.max(np.abs(z))),1e-9); r_max=10*zmax
        tau_lo=1.0/w_max/10.0
        for i in q_idx: lo[i]=max(1e-30,min(float(lo[i]),tau_lo/r_max))
        return lo,hi
    return b
for nm,md in list(fm.MODELS.items()):
    if nm.startswith('V-') and callable(md.get('bounds')):
        md['bounds']=wrap_relax(md['bounds'], list(md.get('param_names') or []))

import fit_engine as fe
rows=[json.loads(l) for l in open('research/synth_bank/synth_140_20261220.jsonl',encoding='utf-8') if l.strip()]
info={r['id']:r for r in rows}
out={}
for rid in ['S007_K1_v6','S029_K3_v8','S030_K3_v9','S084_nested1_v3']:
    r=info[rid]; f=np.asarray(r['f'],float); zre=np.asarray(r['zre'],float); zim=np.asarray(r['zim'],float)
    res=fe.fit_spectrum(f,zre,zim,models=['AUTO'],auto=True)
    dec=res.get('dec') or {}
    ch=res.get('chosen'); dd=(res.get('fits') or {}).get(ch,{})
    out[rid]=dict(circuit=r['circuit'],chosen=ch,state=dec.get('state'),rwp=dd.get('rwp_w'),bic=dd.get('bic'))
    print(rid,'->',ch,dec.get('state'),round(dd.get('rwp_w') or 0,4),round(dd.get('bic') or 0,2),flush=True)
json.dump(out,open('research/synth_bank/_probe_qlo_fix_auto.json','w',encoding='utf-8'),ensure_ascii=False,indent=1)

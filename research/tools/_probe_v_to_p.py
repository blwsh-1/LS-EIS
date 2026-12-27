# -*- coding: utf-8 -*-
"""复现 V族真值谱被判到 P族模型的 4 个案例（当前代码，AUTO 完整拟合）。"""
from __future__ import annotations
import json, os, sys, time
from pathlib import Path
import numpy as np
for k in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS'):
    os.environ.setdefault(k,'1')
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'app'/'panel'),str(ROOT/'app')]
import fit_engine as fe

IDS=['S007_K1_v6','S029_K3_v8','S030_K3_v9','S084_nested1_v3']
rows=[json.loads(l) for l in open(ROOT/'research'/'synth_bank'/'synth_140_20261220.jsonl',encoding='utf-8') if l.strip()]
info={r['id']:r for r in rows}
out={}
for rid in IDS:
    r=info[rid]
    f=np.asarray(r['f'],float); zre=np.asarray(r['zre'],float); zim=np.asarray(r['zim'],float)
    t0=time.time()
    res=fe.fit_spectrum(f,zre,zim,models=['AUTO'],auto=True)
    dec=res.get('dec') or {}
    gates=dec.get('gates') or {}
    fits={}
    for m,dd in (res.get('fits') or {}).items():
        if not isinstance(dd,dict) or dd.get('skipped'):
            fits[m]={'skipped':True}; continue
        fits[m]=dict(rwp_w=dd.get('rwp_w'),bic=dd.get('bic'),
                     hard=list((gates.get(m) or {}).get('hard') or []),
                     warn=list((gates.get(m) or {}).get('warn') or []))
    rt=res.get('route') or {}
    out[rid]=dict(circuit=r['circuit'],spec=r['spec'],chosen=res.get('chosen'),state=dec.get('state'),
                  rwp_w=(res.get('fits') or {}).get(res.get('chosen'),{}).get('rwp_w'),
                  secs=round(time.time()-t0,1),
                  route={k:rt.get(k) for k in ('first_pool','why','decide_why','escalated','escaped','esc_pool_n','early_stop','early_stop_reasons','selected_from','search_scope','search_complete','unrun_models','veto','final_selected','esc_chosen','esc_state')},
                  fits=fits)
    print('DONE',rid,out[rid]['chosen'],out[rid]['state'],out[rid]['rwp_w'],out[rid]['secs'],flush=True)
    json.dump(out,open(ROOT/'research'/'synth_bank'/'_probe_v_to_p.json','w',encoding='utf-8'),ensure_ascii=False,indent=1)

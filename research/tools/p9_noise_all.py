# -*- coding: utf-8 -*-
"""给缺口20 / 真实22 也算 loc 噪声估计（供决策表反事实用）。"""
import json, sys
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'research' / 'tools'), str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
from p9_noise_proto import noise_local, noise_d2

s = json.loads((ROOT / 'research' / 'synth_bank' / 'p9_first_round_struct.json').read_text(encoding='utf-8'))
out = {}
# gaps
import gap_circuits_probe as gcp
for i, (key, cid, spec, desc, params) in enumerate(gcp.CASES):
    md, pn, f, zc, zn = gcp.synth(spec, params, gcp.SEED0 + i)
    f = np.asarray(f, float); z = np.asarray(zn, complex)
    out[cid] = dict(kind='gaps', loc=noise_local(f, z), d2=noise_d2(f, z), noise_true=None)
# real
import new_models_regress as nmr
for sp in nmr.load_real22():
    f = np.asarray(sp['f'], float)
    z = np.asarray(sp['zre'], float) + 1j * np.asarray(sp['zim'], float)
    out[sp['tag']] = dict(kind='real', loc=noise_local(f, z), d2=noise_d2(f, z), noise_true=None)
# synth from proto
proto = json.loads((ROOT / 'research' / 'synth_bank' / 'p9_noise_proto.json').read_text(encoding='utf-8'))
for k, v in proto.items():
    out[k] = dict(kind='synth', loc=v['loc'], d2=v['d2'], noise_true=v['truth'])
(ROOT / 'research' / 'synth_bank' / 'p9_noise_all.json').write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
for k, v in out.items():
    if v['kind'] != 'synth':
        st = s.get(k, {})
        print('%-24s %-5s loc=%.3f d2=%.3f st=%s rwp=%s' % (k, v['kind'], v['loc'], v['d2'], st.get('state'), st.get('rwp_w')))

# -*- coding: utf-8 -*-
"""新模型 A/B（公平池版，2026-12-20）。

前一版 `new_models_probe` 用 V+NA+P 33 池（不含任何 `-L` 模型），阴性对照
K1L 在旧/新池都缺 `-L`，无法与旧 oracle（15 模型并集，含 V-K1/K2-ZARC-L）
对比。这里改用 **旧评估并集 UNION(15) + NEW(5) = 20 模型**，对：
  · 5 条严重缺口谱（G04/G08/G09/G10/G11）
  · 5 条阴性对照（K1/K2/K3/K1L/arcRL v0，与 oracle_fits_eval.json 基线可比）
做同池 A/B，输出 `research/synth_bank/new_models_eval_20261220.json`。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
                str(ROOT / 'research' / 'tools')]

import fit_engine as fe                    # noqa: E402
import fingerprint_probe as fpp            # noqa: E402
import gap_circuits_probe as gcp           # noqa: E402
from new_models_probe import NEW_MODELS, register, _rec  # noqa: E402

OUT = ROOT / 'research' / 'synth_bank' / 'new_models_eval_20261220.json'


def main():
    made = register()
    union = list(dict.fromkeys(list(fpp.UNION) + made))
    print('union', len(union), union, flush=True)

    targets = []
    for i, (key, cid, spec, desc, params) in enumerate(gcp.CASES):
        if cid not in ('G04_p44a', 'G08_p25', 'G09_p41', 'G10_p45a', 'G11_p45d'):
            continue
        md, pn, f, zc, zn = gcp.synth(spec, params, gcp.SEED0 + i)
        targets.append(dict(id=cid + '_UNIONNEW', key=key, spec=spec,
                            f=f.tolist(), zre=zn.real.tolist(),
                            zim=zn.imag.tolist(), noise=gcp.NOISE))
    neg = ['S001_K1_v0', 'S011_K2_v0', 'S021_K3_v0', 'S051_K1L_v0',
           'S061_arcRL_v0']
    rows = {}
    for line in (ROOT / 'research' / 'synth_bank'
                 / 'synth_140_20261220.jsonl').read_text(
                     encoding='utf-8').splitlines():
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get('id') in neg:
            rows[r['id']] = r
    for rid in neg:
        r = rows.get(rid)
        if r:
            targets.append(dict(id=rid + '_UNIONNEW', key=r['circuit'],
                                spec=r['spec'], f=r['f'], zre=r['zre'],
                                zim=r['zim'], noise=r.get('noise')))

    done = {}
    if OUT.exists():
        try:
            done = json.loads(OUT.read_text(encoding='utf-8'))
        except Exception:
            done = {}
    for t in targets:
        tid = t['id']
        if tid in done:
            continue
        t0 = time.time()
        f = np.asarray(t['f'], float)
        try:
            res = fe.fit_spectrum(f, np.asarray(t['zre'], float),
                                  np.asarray(t['zim'], float),
                                  models=union, auto=True)
            e = _rec(res)
            e.update(key=t['key'], spec=t['spec'], noise=t['noise'],
                     secs=round(time.time() - t0, 1))
        except Exception as ex:
            e = dict(key=t['key'], spec=t['spec'],
                     error=f'{type(ex).__name__}: {ex}',
                     secs=round(time.time() - t0, 1))
        done[tid] = e
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(done, ensure_ascii=False, indent=1),
                       encoding='utf-8')
        print(f"{tid}: chosen={e.get('chosen')} state={e.get('state')} "
              f"rwp_w={e.get('rwp_w_chosen')} ({e['secs']}s) "
              f"[{len(done)}/{len(targets)}]", flush=True)
        for m in made:
            d = (e.get('fits') or {}).get(m) or {}
            if d:
                print(f"     {m}: rwp_w={d.get('rwp_w')} bic={d.get('bic')} "
                      f"hard={d.get('hard')}", flush=True)
    print('done', len(done))


if __name__ == '__main__':
    main()

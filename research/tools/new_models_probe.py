# -*- coding: utf-8 -*-
"""候选补库模型离线 A/B 探针（2026-12-20）。

在**本进程内临时注册** 5 个针对严重缺口的新模型（不改任何生产文件/模型库），
用 V+NA+P(7)+NEW(5)=38 模型的合并池跑 `fit_spectrum`：
  · 目标：G08 P25 / G09 P41 / G10 P45a / G11 P45d / G04 P44a（缺口探针中
    chosen rwp 明显高于 best 或全池拟合差的 5 条）；
  · 阴性对照：5 条 V/P 已有合成谱（K1/K2/K3/K1L/arcRL v0，synth_140）——
    看新模型会不会被误选或改写原 chosen。

输出 `research/synth_bank/new_models_probe_20261220.json`。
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

from circuit_builder import build_circuit  # noqa: E402
import fit_engine as fe                    # noqa: E402
import fit_models as fm                    # noqa: E402
import gap_circuits_probe as gcp           # noqa: E402

OUT = ROOT / 'research' / 'synth_bank' / 'new_models_probe_20261220.json'

# 新候选模型（名称暂用 NEW- 前缀，避免与生产 P-* 混淆）
NEW_MODELS = [
    ('NEW-arcRL1', 'R+(Q|(R+L))', '单弧 + 弧内串联 L', 'G08 / P25'),
    ('NEW-2arc-endLR', 'R+(Q|R)+(Q|R)+(L|R)', '两弧 + 末端 L∥R', 'G09 / P41'),
    ('NEW-arcRL-mix', 'R+(Q|((R|(R+L))+(Q|R)))',
     '弧内 R∥(R+L) + 内层弧', 'G10 / P45-102a'),
    ('NEW-2arc-Win', 'R+(Q|(R+W))+(Q|(R+W))', '两弧各自弧内 W', 'G11 / P45-102d'),
    ('NEW-par2-W', 'R+((C|R)|(C|R))+(C|R)+W', '并联双弧 + 弧 + W', 'G04 / P44a'),
]


def register():
    """临时注册新模型到 MODELS 与 FAMILY_MODELS['P']（仅本进程）。"""
    made = []
    for name, spec, label, src in NEW_MODELS:
        md = build_circuit(spec, description=label)
        md.update(custom=True, family='P', spec=spec, circuit=spec,
                  lib_source=src, label=label)
        fm.MODELS[name] = md
        fm.FAMILY_MODELS['P'].append(name)
        made.append(name)
    return made


def _rec(r):
    fits = r.get('fits') or {}
    dec = r.get('dec') or {}
    gates = dec.get('gates') or {}
    out = {}
    for m, d in fits.items():
        if d.get('skipped'):
            out[m] = dict(skipped=True)
            continue
        g = gates.get(m) or {}
        out[m] = dict(
            rwp_w=(round(float(d['rwp_w']), 4)
                   if d.get('rwp_w') is not None else None),
            bic=(round(float(d['bic']), 2)
                 if d.get('bic') is not None else None),
            hard=list(g.get('hard') or [])[:3])
    chosen = r.get('chosen')
    return dict(chosen=chosen, state=dec.get('state'),
                state_label=dec.get('state_label'),
                reason=str(dec.get('reason') or '')[:400],
                rwp_w_chosen=(out.get(chosen, {}).get('rwp_w')
                              if chosen else None),
                fits=out)


def run(limit=None, only_new=False):
    made = register()
    print('registered', made, 'P size', len(fm.FAMILY_MODELS['P']), flush=True)
    union = list(dict.fromkeys(
        list(fm.FAMILY_MODELS['V']) + list(fm.FAMILY_MODELS['NA'])
        + list(fm.FAMILY_MODELS['P'])))
    print('union', len(union), flush=True)

    # 目标：gap_probe 已有 5 条严重谱
    targets = []
    for i, (key, cid, spec, desc, params) in enumerate(gcp.CASES):
        if cid not in ('G04_p44a', 'G08_p25', 'G09_p41', 'G10_p45a', 'G11_p45d'):
            continue
        md, pn, f, zc, zn = gcp.synth(spec, params, gcp.SEED0 + i)
        targets.append(dict(id=cid + '_NEWPOOL', key=key, spec=spec,
                            desc=desc, noise=gcp.NOISE,
                            fwin=[gcp.FMIN, gcp.FMAX],
                            f=f.tolist(), zre=zn.real.tolist(),
                            zim=zn.imag.tolist()))

    # 阴性对照：synth_140 的 5 条 v0
    neg_keys = ['K1', 'K2', 'K3', 'K1L', 'arcRL']
    rows = {}
    for line in (ROOT / 'research' / 'synth_bank'
                 / 'synth_140_20261220.jsonl').read_text(
                     encoding='utf-8').splitlines():
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get('circuit') in neg_keys and r['id'].endswith('_v0'):
            rows[r['circuit']] = r
    for k in neg_keys:
        r = rows.get(k)
        if r:
            targets.append(dict(id=r['id'] + '_NEWPOOL', key=k,
                                spec=r['spec'], desc='neg ' + k,
                                noise=r.get('noise', gcp.NOISE),
                                fwin=r.get('fwin'), f=r['f'],
                                zre=r['zre'], zim=r['zim']))
    if only_new:
        targets = [t for t in targets if t['id'].startswith('G')]
    if limit:
        targets = targets[:int(limit)]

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
            e.update(key=t['key'], spec=t['spec'], desc=t['desc'],
                     noise=t['noise'], fwin=t['fwin'],
                     secs=round(time.time() - t0, 1))
        except Exception as ex:
            e = dict(key=t['key'], spec=t['spec'], error=f'{type(ex).__name__}: {ex}',
                     secs=round(time.time() - t0, 1))
        done[tid] = e
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(done, ensure_ascii=False, indent=1),
                       encoding='utf-8')
        print(f"{tid}: chosen={e.get('chosen')} state={e.get('state')} "
              f"rwp_w={e.get('rwp_w_chosen')} ({e['secs']}s) "
              f"[{len(done)}/{len(targets)}]", flush=True)
        # 打印新模型在候选中的表现
        for m in made:
            d = (e.get('fits') or {}).get(m) or {}
            if d:
                print(f"     {m}: rwp_w={d.get('rwp_w')} bic={d.get('bic')} "
                      f"hard={d.get('hard')}", flush=True)
    print('done', len(done))


if __name__ == '__main__':
    lim = None
    if '--limit' in sys.argv:
        lim = int(sys.argv[sys.argv.index('--limit') + 1])
    run(limit=lim, only_new='--only-new' in sys.argv)

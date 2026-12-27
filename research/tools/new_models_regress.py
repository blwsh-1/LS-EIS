# -*- coding: utf-8 -*-
"""候选补库 5 模型的扩大回归（离线研究，不改生产）。

  `--gaps`：20 条唯一缺口谱，用 UNION14+NEW5（19 模型）重拟合；
  `--real`：11 条真实谱子集（13 条 MoO3 取 OER 0.8–1.3V 六档 + 环氧化 0.7V/1V，
            2EMC1-1 取 5/50/100 mA 三档；来自旧工作区 state.json 与 EISmeasurements xlsx），
            对比 V核心+P(12) vs +NEW(17)。

注意：只在本进程临时注册 NEW-*，不写生产模型库/文件。NEW-2arc-endLR 用
改过的初值（(L|R) 并联支路的 L 初值按 R/ω_mid 估计，原 `_l_init` 只适合
串联 L，给 1e-9 起点导致池内依赖随机种子），脚本内单独说明。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
                str(ROOT / 'research' / 'tools')]

GAPS_OUT = ROOT / 'research' / 'synth_bank' / 'new_models_gaps20.json'
REAL_OUT = ROOT / 'research' / 'synth_bank' / 'new_models_real_subset.json'
# 真实谱 A/B 子集（11 条：OER 0.8–1.3V 全档 + 环氧化 0.7/1V + 2EMC 5/50/100mA）
# —— 33/38 模型全池单条可达 80 s，子集保证一轮在 1–2 min 内完成；
#    每条谱 old(V核心+P 12) vs new(+NEW 5=17) 跑同一份数据。
REAL_KEEP = ['MoO3-OER-0.8V', 'MoO3-OER-0.9V', 'MoO3-OER-1.0V',
             'MoO3-OER-1.1V', 'MoO3-OER-1.2V', 'MoO3-OER-1.3V',
             'MoO3-环氧化-1V', 'MoO3-环氧化-0.7V',
             '2EMC1-1_5mA', '2EMC1-1_50mA', '2EMC1-1_100mA']

STATE_JSON = Path(r'C:/Users/chiyu/AppData/Local/ls_fit/workspace/state.json')
EIS_XLSX = Path(r'D:/bmdrt_fit/EISmeasurements/2EMC1-1 EIS data.xlsx')


def _register_new():
    from circuit_builder import build_circuit
    import fit_models as fm
    from new_models_probe import NEW_MODELS
    made = []
    for name, spec, label, src in NEW_MODELS:
        md = build_circuit(spec, description=label)
        # (L|R) 末端并联支路：初值 L = R/ω_mid（原 _l_init 从高频 Im 反推，
        # 对并联 L 会低估 4 个数量级 → 池内只靠随机起点，seed 一变就掉坏盆地）
        if spec.endswith('(L|R)'):
            base_init = md['init']
            names = list(md['param_names'])
            iL = [i for i, n in enumerate(names) if n.startswith('L')]
            iR = [i for i, n in enumerate(names) if n.startswith('R')
                  and i > 0]
            if iL and iR:
                i_l, i_r = iL[0], iR[-1]

                def init_lr(w, z, _base=base_init, _il=i_l, _ir=i_r):
                    p = np.array(_base(w, z), float)
                    omid = float(np.sqrt(np.min(w) * np.max(w)))
                    p[_il] = max(float(p[_ir]) / max(omid, 1e-12), 1e-8)
                    return p
                md['init'] = init_lr
        md.update(custom=True, family='P', spec=spec, circuit=spec,
                  lib_source=src, label=label)
        fm.MODELS[name] = md
        fm.FAMILY_MODELS['P'].append(name)
        made.append(name)
    return made


def _rec(res):
    fits = res.get('fits') or {}
    dec = res.get('dec') or {}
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
    chosen = res.get('chosen')
    return dict(chosen=chosen, state=dec.get('state'),
                reason=str(dec.get('reason') or '')[:300],
                rwp_w_chosen=(out.get(chosen, {}).get('rwp_w')
                              if chosen else None),
                fits=out)


def _fit_task(task):
    tid, f, zre, zim, pool, meta = task
    import fit_engine as fe
    import fit_models as fm
    # Windows spawn：子进程有自己独立的 MODELS，必须在 worker 内临时注册 NEW-*
    if not all(m in fm.MODELS for m in pool if str(m).startswith('NEW-')):
        _register_new()
    t0 = time.time()
    try:
        res = fe.fit_spectrum(np.asarray(f, float), np.asarray(zre, float),
                              np.asarray(zim, float), models=list(pool),
                              auto=True)
        e = _rec(res)
        e.update(meta)
        e['secs'] = round(time.time() - t0, 1)
    except Exception as ex:
        e = dict(meta)
        e.update(error=f'{type(ex).__name__}: {ex}',
                 secs=round(time.time() - t0, 1), fits={})
    return tid, e


def load_real22():
    """13 条 MoO3（state.json）+ 9 条 2EMC1-1（xlsx 各电流表）。"""
    import spectrum_io as sio
    out = []
    d = json.loads(STATE_JSON.read_text(encoding='utf-8'))
    sp = d.get('spectra') or {}
    want = ['MoO3-OER-0.8V', 'MoO3-OER-0.9V', 'MoO3-OER-1.0V',
            'MoO3-OER-1.1V', 'MoO3-OER-1.2V', 'MoO3-OER-1.3V',
            'MoO3-环氧化-1V', 'MoO3-环氧化-0.7V', 'MoO3-环氧化-0.8V',
            'MoO3-环氧化-0.9V', 'MoO3-环氧化-1.1V', 'MoO3-环氧化-1.2V',
            'MoO3-环氧化-1.3V']
    for k in want:
        if k not in sp:
            continue
        s = sp[k]
        f = np.asarray(s['f'], float)
        zre = np.asarray(s['zre'], float)
        zim = np.asarray(s['zim'], float)
        o = np.argsort(f)
        out.append(dict(tag=k, f=f[o], zre=zre[o], zim=zim[o],
                        src='state.json'))
    sheets = ['5 mA cm-2', '50 mA cm-2', '100 mA cm-2', '150 mA cm-2',
              '200 mA cm-2', '350 mA cm-2', '500 mA cm-2', '670 mA cm-2',
              '750 mA cm-2']
    for sh in sheets:
        try:
            p = sio.parse(str(EIS_XLSX), sheet=sh)
            if p.kind == '|Z|/phase':
                mag, ph = p.v1, p.v2
                unit = sio.phase_unit(ph, p.phase_name) or 'deg'
                rad = np.deg2rad(ph) if unit == 'deg' else ph
                zre, zim = mag * np.cos(rad), mag * np.sin(rad)
            else:
                zre, zim = p.v1, p.v2
            fin = np.isfinite(zim)
            pos = float(np.mean(zim[fin] > 0)) if fin.any() else 0.0
            sign = -1 if pos >= 0.98 else 1
            f, zre, zim, _dup = sio.merge_duplicate_freq(
                np.asarray(p.f, float), np.asarray(zre, float),
                np.asarray(zim, float))
            o = np.argsort(f)
            out.append(dict(tag=f'2EMC1-1_{sh.split(" ")[0]}mA',
                            f=f[o], zre=zre[o], zim=(zim * sign)[o],
                            src=f'2EMC1-1.xlsx[{sh}]'))
        except Exception as e:
            print('skip sheet', sh, e)
    return out


def run_gaps(workers=7):
    import gap_circuits_probe as gcp
    import fingerprint_probe as fpp
    made = _register_new()
    pool = list(dict.fromkeys(list(fpp.UNION) + made))
    tasks = []
    for i, (key, cid, spec, desc, params) in enumerate(gcp.CASES):
        md, pn, f, zc, zn = gcp.synth(spec, params, gcp.SEED0 + i)
        tasks.append((cid + '_G20', f.tolist(), zn.real.tolist(),
                      zn.imag.tolist(), pool,
                      dict(id=cid, key=key, spec=spec, noise=gcp.NOISE)))
    done = {}
    if GAPS_OUT.exists():
        try:
            done = json.loads(GAPS_OUT.read_text(encoding='utf-8'))
        except Exception:
            done = {}
    todo = [t for t in tasks if t[0] not in done]
    print('gaps todo', len(todo), 'pool', len(pool), flush=True)
    if todo:
        with ProcessPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(_fit_task, t) for t in todo]
            for fut in as_completed(futs):
                tid, e = fut.result()
                done[tid] = e
                GAPS_OUT.write_text(json.dumps(done, ensure_ascii=False,
                                               indent=1), encoding='utf-8')
                print(f"{tid}: {e.get('chosen')} {e.get('state')} "
                      f"{e.get('rwp_w_chosen')} ({e.get('secs')}s)",
                      flush=True)
    print('gaps done', len(done))


def run_real(workers=7):
    made = _register_new()
    # 真实谱单条拟合慢（33 模型池约 80 s/条），这里用「V 核心 + 全部 P 族(7)」
    # 的 12 模型旧池 vs 17 模型新池做 A/B：足以判断 5 个 NEW（均拟入 P 族）
    # 是否会在真实谱上改写原 chosen / 提升拟合，又不至于跑不完 22 条。
    old = ['V-K1-ZARC', 'V-K2-ZARC', 'V-K3-ZARC', 'V-K1-ZARC-L',
           'V-K2-ZARC-L', 'P-3branch', 'P-ads', 'P-4branch', 'P-arcRL',
           'P-3arcRL', 'P-RW', 'T15_bmdrt_adr']
    new = list(dict.fromkeys(old + made))
    print('old pool', len(old), 'new pool', len(new), flush=True)
    specs = [s for s in load_real22() if s['tag'] in REAL_KEEP]
    print('real spectra', len(specs), 'old pool', len(old), 'new pool',
          len(new), flush=True)
    tasks = []
    for s in specs:
        for variant, pool in (('old', old), ('new', new)):
            tasks.append((f"{s['tag']}__{variant}", s['f'].tolist(),
                          s['zre'].tolist(), s['zim'].tolist(), pool,
                          dict(tag=s['tag'], variant=variant,
                               n_pool=len(pool))))
    done = {}
    if REAL_OUT.exists():
        try:
            done = json.loads(REAL_OUT.read_text(encoding='utf-8'))
        except Exception:
            done = {}
    todo = [t for t in tasks if t[0] not in done]
    print('real todo', len(todo), flush=True)
    if todo:
        with ProcessPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(_fit_task, t) for t in todo]
            for fut in as_completed(futs):
                tid, e = fut.result()
                done[tid] = e
                REAL_OUT.write_text(json.dumps(done, ensure_ascii=False,
                                               indent=1), encoding='utf-8')
                print(f"{tid}: {e.get('chosen')} {e.get('state')} "
                      f"{e.get('rwp_w_chosen')} ({e.get('secs')}s)",
                      flush=True)
    print('real done', len(done))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--gaps', action='store_true')
    ap.add_argument('--real', action='store_true')
    ap.add_argument('--workers', type=int, default=7)
    a = ap.parse_args()
    if a.gaps:
        run_gaps(a.workers)
    if a.real:
        run_real(a.workers)


if __name__ == '__main__':
    main()

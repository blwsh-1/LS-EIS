# -*- coding: utf-8 -*-
"""阶段3-5：14 条谱 LS 真拟合 + DRT 统一重算 + 状态导纳结果汇总。

- LS：绿色版 fit_engine.fit_spectrum，传统 V 族全池，zim_sign=-1，auto=True。
  n_starts 固定，记录运行态。参数贴边/收敛/相关从 fits[] 真实字段读。
- DRT：drt_gaussian.analyze_peaks，统一 lambda_method='cv1se'、cv_k=3、
  mode='pyDRTtools'、shape_coeff=0.5，不逐谱调参。
- 状态导纳：读已有 reports/moo3_full_compare.json（旧结果，仅作候选，不冒充新运行）。
"""
from __future__ import annotations
import sys, json, time, platform, hashlib
from pathlib import Path
_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
import common as C
sys.path.insert(0, C.GREEN_PANEL)
sys.path.insert(0, C.ROOT)

import numpy as np
import fit_engine as fe
import drt_gaussian as dg

OUT = C.OUT
SEED = 20261214
N_STARTS = 12
MODEL_POOL = ['V']          # 传统 V 族全池（含单弧/双弧/扩散），auto 选模
np.random.seed(SEED)


def jsonable(o):
    if isinstance(o, (np.integer,)): return int(o)
    if isinstance(o, (np.floating,)): return float(o)
    if isinstance(o, np.ndarray): return o.tolist()
    if isinstance(o, (np.bool_,)): return bool(o)
    return o


def clean(o):
    """递归转 JSON 安全（NaN/Inf→None，numpy→原生）。"""
    import math
    if isinstance(o, dict): return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)): return [clean(v) for v in o]
    if isinstance(o, np.ndarray): return clean(o.tolist())
    if isinstance(o, (np.integer,)): return int(o)
    if isinstance(o, (np.bool_,)): return bool(o)
    if isinstance(o, (np.floating, float)):
        x = float(o)
        return x if math.isfinite(x) else None
    return o


def fit_one(d):
    f, zre, nzim = d["f"], d["zre"], d["nzim"]
    t = time.time()
    r = fe.fit_spectrum(f, zre, nzim, models=MODEL_POOL, zim_sign=-1,
                        n_starts=N_STARTS, auto=True)
    chosen = r["chosen"]
    fits_slim = {}
    for m, fr in r["fits"].items():
        fits_slim[m] = dict(
            params=clean(fr.get("params")),
            bic=clean(fr.get("bic")), rwp_w=clean(fr.get("rwp_w")),
            rwp=clean(fr.get("rwp")), rss_w=clean(fr.get("rss_w")),
            rel_se=clean(fr.get("rel_se")), max_corr=clean(fr.get("max_corr")),
            cond_number=clean(fr.get("cond_number")),
            q_bound=clean(fr.get("q_bound")),
            identifiable=clean(fr.get("identifiable")),
            ci95=clean(fr.get("ci95")), ci_outside=clean(fr.get("ci_outside")),
            frac_best=clean(fr.get("frac_best")),
            n_starts_done=(len(fr.get("all_starts_p")) if fr.get("all_starts_p") is not None else None),
            band=clean(fr.get("band")),
        )
    return dict(
        name=d["name"], cond=d["cond"], pot=d["pot"], sha256=d["sha256"],
        chosen=chosen, dec=clean(r["dec"]),
        Rs_hf=clean(r["Rs_hf"]), Rpol=clean(r["Rpol"]), f_peak=clean(r["f_peak"]),
        chosen_params=fits_slim.get(chosen, {}).get("params"),
        n_models=len(r["fits"]), fits=fits_slim,
        elapsed_s=round(time.time() - t, 2),
    )


def drt_one(d):
    t = time.time()
    pk = dg.analyze_peaks(d["f"], d["z"], lambda_method="cv1se", cv_k=3,
                          mode="pyDRTtools", shape_coeff=0.5,
                          rel_prom=0.03, edge_dex=0.35)
    return dict(
        name=d["name"], cond=d["cond"], pot=d["pot"],
        lambda_=clean(pk.get("lambda_")), lambda_method=pk.get("lambda_method"),
        rp=clean(pk.get("rp")), rs=clean(pk.get("rs")),
        rmse=clean(pk.get("rmse")), relative_rmse=clean(pk.get("relative_rmse")),
        n_peaks=len(pk.get("peaks", [])), n_supported=clean(pk.get("n_supported")),
        peaks=clean(pk.get("peaks", [])),
        window_tau=clean(pk.get("window_tau")), center_tau=clean(pk.get("center_tau")),
        elapsed_s=round(time.time() - t, 2),
    )


def main():
    specs = C.all_spectra()
    meta = dict(
        generated="2026-12-14", seed=SEED, n_starts=N_STARTS,
        model_pool=MODEL_POOL, engine="LS green fit_spectrum",
        fit_engine_rel="LS拟合绿色版/app/panel/fit_engine.py",
        zim_sign=-1, drt=dict(method="pyDRTtools Gaussian-RBF", lambda_method="cv1se",
                              cv_k=3, shape_coeff=0.5, rel_prom=0.03, edge_dex=0.35),
        python=platform.python_version(), numpy=np.__version__,
        input_sha256={d["name"]: d["sha256"] for d in specs},
    )
    try:
        import scipy, matplotlib
        meta["scipy"] = scipy.__version__; meta["matplotlib"] = matplotlib.__version__
    except Exception:
        pass
    (OUT / "run_meta.json").write_text(json.dumps(clean(meta), ensure_ascii=False, indent=2), encoding="utf-8")

    fits, drts = [], []
    for i, d in enumerate(specs, 1):
        print(f"[{i}/{len(specs)}] fit {d['name']}", flush=True)
        fr = fit_one(d)
        fits.append(fr)
        (OUT / "fit_results.json").write_text(json.dumps(clean(fits), ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"   chosen={fr['chosen']}  rw={fr['fits'].get(fr['chosen'],{}).get('rwp_w')}  {fr['elapsed_s']}s", flush=True)

        print(f"[{i}/{len(specs)}] drt {d['name']}", flush=True)
        dr = drt_one(d)
        drts.append(dr)
        (OUT / "drt_results.json").write_text(json.dumps(clean(drts), ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"   peaks={dr['n_peaks']} supported={dr['n_supported']} lam={dr['lambda_']} {dr['elapsed_s']}s", flush=True)

    # 状态导纳旧结果（标注：旧运行，仅候选，不冒充本次）
    sa_src = Path(C.ROOT) / "state_admittance" / "reports" / "moo3_full_compare.json"
    if sa_src.exists():
        old = json.loads(sa_src.read_text(encoding="utf-8"))
        (OUT / "state_admittance_prior.json").write_text(
            json.dumps(dict(note="旧运行结果，生成于2026-12-09，仅作候选，不作为本次新拟合", data=old),
                       ensure_ascii=False, indent=2), encoding="utf-8")
        print("state_admittance prior copied:", len(old), "spectra")
    print("DONE. total fit_s=%.1f" % sum(f["elapsed_s"] for f in fits))


if __name__ == "__main__":
    main()

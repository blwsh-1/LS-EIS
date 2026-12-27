# -*- coding: utf-8 -*-
"""扩散位置与弧参数敏感性验证（独立分析，不改生产代码/判据/边界/adopt/基线）。

8 条代表谱：OER 与环氧化各 0.7/0.8/1.0/1.2 V。
四组模型（全部经生产 circuit_builder.build_circuit + fit_engine.fit_one，只读）：
  A 基准  = 上次 fit_results.json 里该谱的 chosen（弧外扩散结构，原样对照）
  B 单弧×扩散（弧外）：R+(R|Q)+W / +Ws / +Wo
  C 双弧+弧外W：R+(R|Q)+(R|Q)+W
  D 重叠挑战（扩散并入弧，τ 与弧 τ 可同区间）：
       D1 R+((R|Q)|Ws)+W   扩散并联在弧两端（频率重叠）
       D2 R+(R|(Q+Ws))     扩散与 CPE 串联进弧内
       D3 R+((R|Q)|Wo)     阻挡式扩散并入弧

输出：独立 JSON/CSV；相对 A 基准 R1/τ1 变化%；5 判断点报告。
"""
from __future__ import annotations
import sys, json, math, time, platform, hashlib
from pathlib import Path
_HERE = Path(__file__).resolve().parent
sys.path.insert(0, _HERE)
sys.path.insert(0, r"D:\bmdrt_fit\LS拟合绿色版\app\panel")
sys.path.insert(0, r"D:\bmdrt_fit\LS拟合绿色版\app")
sys.path.insert(0, r"D:\bmdrt_fit\tools\moo3_full")   # common

import numpy as np
import common as C
import circuit_builder as cb
import fit_engine as fe

OUT = C.OUT.parent / "moo3_diff_sensitivity"
FIG = OUT / "figures"
OUT.mkdir(parents=True, exist_ok=True)
FIG.mkdir(parents=True, exist_ok=True)

SEED = 20261214
N_STARTS = 12

# 基线（上次真实拟合的 chosen，作为 A 组；R1/τ1 相对变化的分母）
BASE_JSON = C.OUT / "fit_results.json"

# 候选拓扑定义：组 -> {tag: spec}
CANDIDATES = {
    "B": {
        "B_W":  "R + (R|Q) + W",
        "B_Ws": "R + (R|Q) + Ws",
        "B_Wo": "R + (R|Q) + Wo",
    },
    "C": {
        "C_2arc_W": "R + (R|Q) + (R|Q) + W",
    },
    "D": {
        "D1_arcpar_Ws_W": "R + ((R|Q)|Ws) + W",
        "D2_Qseries_Ws": "R + (R|(Q+Ws))",
        "D3_arcpar_Wo":  "R + ((R|Q)|Wo)",
    },
}

WANT = {("OER", 0.7), ("OER", 0.8), ("OER", 1.0), ("OER", 1.2),
        ("环氧化", 0.7), ("环氧化", 0.8), ("环氧化", 1.0), ("环氧化", 1.2)}


def clean(o):
    import math as _m
    if isinstance(o, dict): return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)): return [clean(v) for v in o]
    if isinstance(o, np.ndarray): return clean(o.tolist())
    if isinstance(o, np.bool_): return bool(o)
    if isinstance(o, np.integer): return int(o)
    if isinstance(o, (np.floating, float)):
        x = float(o); return x if _m.isfinite(x) else None
    return o


def tau_arc(params, idx=1):
    """ZARC 弧时间常数 τ=(R·Q)^(1/n)。idx=1 第一弧，2 第二弧。"""
    r = params.get(f"R{idx}"); q = params.get(f"Q{idx}"); n = params.get(f"n{idx}")
    if r is None or q is None or n is None or n <= 0: return None
    try:
        v = (r * q) ** (1.0 / n)
        return float(v) if math.isfinite(v) else None
    except Exception:
        return None


def tau_diff(params):
    """扩散特征时间：Ws=taud/taus(记 taus); Wo=taud; W 无。"""
    for k in ("taus1", "taud1", "taus", "taud"):
        if params.get(k) is not None:
            return float(params[k])
    return None  # W 半无限无特征时间


def band_resid(f, z, model, p):
    """分频段复阻抗相对残差（低/中/高，按 log f 三分）。"""
    try:
        zm = model["z"](2 * np.pi * np.asarray(f, float), np.array(p, float))
        rel = np.abs(zm - z) / np.abs(z)
        order = np.argsort(f)
        f_s, rel_s = np.asarray(f)[order], rel[order]
        n = len(f_s); b = n // 3
        return dict(low=float(np.mean(rel_s[:b])), mid=float(np.mean(rel_s[b:2*b])),
                    high=float(np.mean(rel_s[2*b:])), all=float(np.mean(rel)))
    except Exception as e:
        return dict(error=str(e)[:120])


def register_candidates():
    reg = {}
    for grp, d in CANDIDATES.items():
        for tag, spec in d.items():
            key = f"DIFF_{tag}"
            if key not in fe.MODELS:
                fe.MODELS[key] = cb.build_circuit(spec, f"{grp}组 {tag}: {spec}")
                fe.MODELS[key]["group"] = grp
            reg[tag] = key
    return reg


def fit_spec(d, model_key):
    """用 fit_one 跑一条谱的一个模型；返回精简结果。"""
    w = 2 * np.pi * d["f"]
    z = d["z"]
    t = time.time()
    r = fe.fit_one(w, z, model_key, n_starts=N_STARTS, seed=SEED, diag=True)
    m = fe.MODELS[model_key]
    p = r.get("p")
    pd = m["unpack"](p) if p is not None else {}
    params = {k: float(v) for k, v in pd.items() if isinstance(v, (int, float, np.floating))}
    lo, hi = (m["bounds"](w, z) if callable(m["bounds"]) else m["bounds"])
    # 参数贴边：相对边界距离 <1%
    at_bound = {}
    for i, nm in enumerate(m["param_names"]):
        if p is None: break
        rng = hi[i] - lo[i]
        frac = (p[i] - lo[i]) / rng if rng > 0 else 0.0
        at_bound[nm] = bool(frac < 0.01 or frac > 0.99)
    all_starts = r.get("all_starts_p")
    costs = r.get("all_starts_cost")
    # 多起点一致性：各起点 cost 的相对极差（越小越一致）
    consist = None
    if costs is not None and len(costs) > 1:
        cs = np.asarray(costs, float)
        cs = cs[np.isfinite(cs)]
        if len(cs) > 1 and abs(cs.mean()) > 1e-15:
            consist = float((cs.max() - cs.min()) / abs(cs.mean()))
    opt = r.get("opt") or {}
    multi = dict(n_starts=int(N_STARTS),
                 n_success=(len(all_starts) if all_starts is not None else None),
                 converged=bool(opt.get("converged", False)),
                 success=bool(opt.get("success", False)),
                 cost_spread_rel=consist,
                 frac_best=clean(r.get("frac_best")))
    band = band_resid(d["f"], z, m, p) if p is not None else {}
    # rwp/rwp_w 与 fit_spectrum 同口径：生产 _resid_quality(zm, z)
    rwp = rwp_w = acf = None
    if r.get("zmodel") is not None:
        rwp, rwp_w, acf = fe._resid_quality(r["zmodel"], z)
    return dict(
        model=model_key, spec=m.get("spec"), group=m.get("group"),
        nparam=m["nparam"], params=params,
        rwp_w=clean(rwp_w), rwp=clean(rwp), acf=clean(acf),
        bic=clean(r.get("bic")), rss_w=clean(r.get("rss_w")),
        rmse_w=clean(r.get("rmse_w")),
        rel_se=clean(r.get("rel_se")), max_corr=clean(r.get("max_corr")),
        cond_number=clean(r.get("cond_number")),
        at_bound=at_bound, multi=multi, band=clean(band),
        identifiable=clean(r.get("identifiable")), ci_outside=clean(r.get("ci_outside")),
        opt=clean(opt), elapsed_s=round(time.time() - t, 2),
        tau1=tau_arc(params, 1), tau2=tau_arc(params, 2), tau_diff=tau_diff(params),
    )


def main(only=None):
    reg = register_candidates()
    specs = [d for d in C.all_spectra() if (d["cond"], d["pot"]) in WANT]
    # key by (cond, pot)
    spec_by = {(d["cond"], d["pot"]): d for d in specs}
    base_data = json.loads(BASE_JSON.read_text(encoding="utf-8"))
    base_by = {(f["cond"], f["pot"]): f for f in base_data}

    meta = dict(generated="2026-12-14",
                note="独立敏感性验证；生产代码/判据/边界/adopt/基线均未改；只跑8条代表谱，未扩展14条",
                seed=SEED, n_starts=N_STARTS,
                engine="LS green fit_one + circuit_builder.build_circuit（生产只读API）",
                diffusion_defs=dict(W="sigma/sqrt(jw) 无特征频率",
                                    Ws="Rws*tanh(sqrt(jw*tau))/sqrt(jw*tau)",
                                    Wo="Rw*coth(sqrt(jw*tau))/sqrt(jw*tau)"),
                python=platform.python_version(), numpy=np.__version__,
                input_sha256={d["name"]: d["sha256"] for d in specs})
    (OUT / "run_meta.json").write_text(json.dumps(clean(meta), ensure_ascii=False, indent=2), encoding="utf-8")

    results = []
    keys = list(WANT)
    if only:  # 单谱试跑：只跑一条谱
        keys = [only]
    for ki, key in enumerate(keys, 1):
        d = spec_by[key]
        b = base_by[key]
        cand = {}
        # A 基准：用生产模型名（V-K*），原样
        base_key = b["chosen"]
        if base_key not in fe.MODELS:
            fe.MODELS[base_key] = cb.build_circuit(
                "R + (R|Q) + W", "fallback base")  # 理论上不会发生
        cand["A_base"] = fit_spec(d, base_key)
        cand["A_base"]["base_model_name"] = base_key
        for tag, mkey in reg.items():
            cand[tag] = fit_spec(d, mkey)
            print(f"[{ki}/{len(keys)}] {d['name']} {tag} rwp={cand[tag]['rwp_w']} {cand[tag]['elapsed_s']}s", flush=True)
        results.append(dict(name=d["name"], cond=d["cond"], pot=d["pot"],
                            sha256=d["sha256"], candidates=cand))
        (OUT / "sensitivity_results.json").write_text(
            json.dumps(clean(results), ensure_ascii=False, indent=2), encoding="utf-8")
    print("DONE", len(results), "spectra")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=None, help="single spectrum name for smoke test")
    a = ap.parse_args()
    if a.only:
        main(only=(("OER", 0.7) if "OER" in a.only else ("环氧化", 0.7)))
    else:
        main()

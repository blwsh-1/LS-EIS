# -*- coding: utf-8 -*-
"""弧内 vs 弧外扩散位置的严格一对一配对比较（同样8条代表谱，不改生产代码）。

每种扩散类型固定弧数与参数个数，唯一变量=扩散位置：
  out  : R + (R|Q) + Wx       扩散串联在弧后（当前弧外基准）
  pall : R + ((R|Q)|Wx)       扩散并联跨接整个弧两端
  Qser : R + (R|(Q+Wx))       扩散与CPE串联后与R并联（Gerischer类）
  Rser : R + ((R+Wx)|Q)       扩散与R串联后与Q并联
W 组 n=5；Ws/Wo 组 n=6。参数集在组内完全相同。

口径提醒：pall/Qser/Rser 里 τ1=(R1·Q1)^(1/n1) 不再是标准 ZARC 时间常数，
只作形式对照，报告标注"非物理 τ"。
"""
from __future__ import annotations
import sys, json, time, platform
from pathlib import Path
_HERE = Path(__file__).resolve().parent
sys.path.insert(0, _HERE)
sys.path.insert(0, r"D:\bmdrt_fit\LS拟合绿色版\app\panel")
sys.path.insert(0, r"D:\bmdrt_fit\LS拟合绿色版\app")
sys.path.insert(0, r"D:\bmdrt_fit\tools\moo3_full")

import numpy as np
import common as C
import circuit_builder as cb
import fit_engine as fe
from sensitivity import fit_spec, clean, WANT

OUT = C.OUT.parent / "moo3_diff_sensitivity"
OUT.mkdir(parents=True, exist_ok=True)

SEED = 20261214
N_STARTS = 12

PAIRS = {
    "W_out":   "R + (R|Q) + W",
    "W_pall":  "R + ((R|Q)|W)",
    "W_Qser":  "R + (R|(Q+W))",
    "W_Rser":  "R + ((R+W)|Q)",
    "Ws_out":  "R + (R|Q) + Ws",
    "Ws_pall": "R + ((R|Q)|Ws)",
    "Ws_Qser": "R + (R|(Q+Ws))",
    "Ws_Rser": "R + ((R+Ws)|Q)",
    "Wo_out":  "R + (R|Q) + Wo",
    "Wo_pall": "R + ((R|Q)|Wo)",
    "Wo_Qser": "R + (R|(Q+Wo))",
    "Wo_Rser": "R + ((R+Wo)|Q)",
}
POS_LABEL = dict(out="弧外(串联弧后)", pall="弧内·并联跨弧", Qser="弧内·串CPE", Rser="弧内·串R")


def register():
    names = {}
    for tag, spec in PAIRS.items():
        key = f"ARC_{tag}"
        if key not in fe.MODELS:
            fe.MODELS[key] = cb.build_circuit(spec, f"{tag}: {spec}")
            fe.MODELS[key]["group"] = "arcpos"
        names[tag] = key
    return names


def main():
    names = register()
    specs = [d for d in C.all_spectra() if (d["cond"], d["pot"]) in WANT]
    meta = dict(generated="2026-12-14",
                note="弧内vs弧外严格配对：同扩散类型、同参数个数、唯一变量=扩散位置；8条代表谱；未改生产代码/判据/边界/adopt/基线；未扩展14条",
                seed=SEED, n_starts=N_STARTS,
                positions=POS_LABEL,
                tau_caveat="pall/Qser/Rser 拓扑里 τ1=(R1·Q1)^(1/n1) 仅作形式对照，非标准ZARC物理时间常数",
                engine="LS green build_circuit + fit_one（只读生产API）",
                python=platform.python_version(), numpy=np.__version__,
                input_sha256={d["name"]: d["sha256"] for d in specs})
    (OUT / "arcpos_run_meta.json").write_text(json.dumps(clean(meta), ensure_ascii=False, indent=2), encoding="utf-8")

    results = []
    for i, d in enumerate(specs, 1):
        cands = {}
        for tag, key in names.items():
            c = fit_spec(d, key)
            c["tag"] = tag
            c["position"] = POS_LABEL[tag.split("_")[1]]
            cands[tag] = c
            print(f"[{i}/{len(specs)}] {d['name']} {tag} rwp={c['rwp_w']} {c['elapsed_s']}s", flush=True)
        results.append(dict(name=d["name"], cond=d["cond"], pot=d["pot"],
                            sha256=d["sha256"], candidates=cands))
        (OUT / "arcpos_results.json").write_text(json.dumps(clean(results), ensure_ascii=False, indent=2), encoding="utf-8")
    print("DONE", len(results))


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""阶段6-7：读全部真实运行结果，生成任务书要求的交付物。

产出：
  MOo3_14_spectra_data_audit.md
  MOo3_14_spectra_quality_report.md
  MOo3_14_spectra_fit_comparison.csv
  MOo3_14_spectra_DRT_comparison.csv
  MOo3_14_spectra_potential_trends.md
  MOo3_14_spectra_OER_epoxidation_comparison.md
"""
from __future__ import annotations
import sys, json, csv, math
from pathlib import Path
_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
import common as C

OUT = C.OUT
def loadj(name, default=None):
    p = OUT / name
    if not p.exists(): return default
    return json.loads(p.read_text(encoding="utf-8"))


def fnum(x, d=3):
    if x is None: return "n/a"
    try:
        if not math.isfinite(float(x)): return "n/a"
    except (TypeError, ValueError):
        return str(x)
    return f"{float(x):.{d}f}"


def fit_comparison_csv(fits, drts, labels):
    drt_by = {d["name"]: d for d in drts}
    lab_by = labels or {}
    cols = ["spectrum", "cond", "potential_V", "quality_grade", "sha256",
            "chosen_model", "chosen_reason", "rwp_w_percent", "bic",
            "Rs_hf_ohm", "Rpol_ohm", "f_peak_Hz", "n_models", "elapsed_s",
            "drt_n_peaks", "drt_n_supported", "drt_lambda", "drt_rp_ohm",
            "drt_peak_taus_s", "drt_peak_fracs"]
    p = OUT / "MOo3_14_spectra_fit_comparison.csv"
    with p.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh); w.writerow(cols)
        for f in sorted(fits, key=lambda x: (x["cond"], x["pot"])):
            cp = f.get("chosen_params") or {}
            fp = f["fits"].get(f["chosen"], {})
            dr = drt_by.get(f["name"], {})
            peaks = dr.get("peaks", [])
            w.writerow([f["name"], f["cond"], f["pot"],
                        (lab_by.get(f["name"]) or {}).get("grade", ""), f["sha256"][:12],
                        f["chosen"], f["dec"].get("reason", ""),
                        fnum(fp.get("rwp_w"), 3), fnum(fp.get("bic"), 2),
                        fnum(f["Rs_hf"], 3), fnum(f["Rpol"], 3), fnum(f["f_peak"], 4),
                        f["n_models"], f["elapsed_s"],
                        dr.get("n_peaks"), dr.get("n_supported"), fnum(dr.get("lambda_"), 5),
                        fnum(dr.get("rp"), 2),
                        " | ".join(fnum(pk.get("tau"), 3) for pk in peaks),
                        " | ".join(fnum(pk.get("frac_rp"), 3) for pk in peaks),
                        ])
    return p


def drt_comparison_csv(drts):
    cols = ["spectrum", "cond", "potential_V", "lambda", "rp_ohm", "rmse",
            "rel_rmse", "n_peaks", "n_supported", "peak_no", "tau_s", "f_Hz",
            "R_ohm", "frac_rp", "height", "lambda_sensitivity", "window_edge",
            "supported", "basin_lo", "basin_hi"]
    p = OUT / "MOo3_14_spectra_DRT_comparison.csv"
    with p.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh); w.writerow(cols)
        for d in sorted(drts, key=lambda x: (x["cond"], x["pot"])):
            peaks = d["peaks"]
            if not peaks:
                w.writerow([d["name"], d["cond"], d["pot"], fnum(d["lambda_"], 5),
                            fnum(d["rp"], 2), fnum(d["rmse"], 4), fnum(d["relative_rmse"], 4),
                            0, d["n_supported"], "", "", "", "", "", "", "", "", "", "", ""])
            for i, pk in enumerate(peaks, 1):
                w.writerow([d["name"], d["cond"], d["pot"], fnum(d["lambda_"], 5),
                            fnum(d["rp"], 2), fnum(d["rmse"], 4), fnum(d["relative_rmse"], 4),
                            d["n_peaks"], d["n_supported"], i,
                            fnum(pk.get("tau"), 4), fnum(pk.get("f"), 4),
                            fnum(pk.get("resistance"), 2), fnum(pk.get("frac_rp"), 4),
                            fnum(pk.get("height"), 2), pk.get("lambda_sensitivity", ""),
                            pk.get("window_edge"), pk.get("supported"),
                            fnum(pk.get("basin_lo"), 6), fnum(pk.get("basin_hi"), 3)])
    return p


def main():
    audit = loadj("audit_rows.json", [])
    labels = loadj("quality_labels.json", {}) or {}
    grid = loadj("grid_info.json", {}) or {}
    fits = loadj("fit_results.json", [])
    drts = loadj("drt_results.json", [])
    meta = loadj("run_meta.json", {}) or {}
    sa = loadj("state_admittance_prior.json", {}) or {}

    fit_comparison_csv(fits, drts, labels)
    drt_comparison_csv(drts)
    print("csv written")
    print("fits", len(fits), "drts", len(drts))


if __name__ == "__main__":
    main()

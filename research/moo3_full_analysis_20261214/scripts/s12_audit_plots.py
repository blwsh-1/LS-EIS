# -*- coding: utf-8 -*-
"""阶段1-2：原始数据审计 + 原始谱质量审查出图。只读，不拟合。"""
from __future__ import annotations
import sys, json, hashlib
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np
import common as C

OUT = C.OUT
FIG = C.FIG
OUT.mkdir(parents=True, exist_ok=True)
FIG.mkdir(parents=True, exist_ok=True)


def audit(specs):
    rows = []
    grids = {}
    for d in specs:
        f, z = d["f"], d["z"]
        # 表格自洽
        zmod_err = float(np.max(np.abs(np.abs(z) - d["zmod"])))
        nph_calc = -np.degrees(np.arctan2(z.imag, z.real))
        phase_err = float(np.max(np.abs(nph_calc - d["nph"])))
        dup = int(len(f) - len(np.unique(f)))
        nonfinite = int((~np.isfinite(z.real)).sum() + (~np.isfinite(z.imag)).sum())
        ind_finite = int((~np.isfinite(d["time"])).sum())
        # 完整性用原始表顺序（加载后 f 已升序，raw_f 才是仪器原始顺序）
        freq_desc = bool(np.all(np.diff(d["raw_f"]) < 0))
        n_induct = int(np.sum(z.imag > 0))
        arc = float(d["nzim"].max())
        i_pk = int(np.argmax(d["nzim"]))
        f_peak = float(f[i_pk])
        peak_edge = bool(f_peak <= f.min() * 1.001)
        tail_frac = float(abs(z.imag[-1]) / d["nzim"].max())
        tail_abs = float(abs(z.imag[-1]) / z.real[-1])
        tail_up = bool(d["nzim"][-1] >= d["nzim"][-2] >= d["nzim"][-3])
        # 频率网格指纹（排序后）
        grid_key = tuple(np.round(f, 6).tolist())
        grids.setdefault(grid_key, []).append(d["name"])
        rows.append(dict(
            name=d["name"], cond=d["cond"], pot=d["pot"], file=d["file"],
            sha256=d["sha256"], N=int(f.size), f_min=float(f.min()), f_max=float(f.max()),
            freq_desc=freq_desc, dup_freq=dup, nonfinite=nonfinite, index_nonfinite=ind_finite,
            zmod_err=zmod_err, phase_err=phase_err, n_induct=n_induct,
            Rs_hf=float(np.median(z.real[-3:])), arc_height=arc,
            f_peak=f_peak, peak_edge=peak_edge, tail_frac=tail_frac,
            tail_absratio=tail_abs, tail_rising=tail_up,
        ))
    same_grid = len(grids) == 1
    grid_info = [dict(grid_size=len(k), members=v) for k, v in grids.items()]
    return rows, same_grid, grid_info


def quality_labels(rows):
    out = {}
    for r in rows:
        tags, reasons = [], []
        if r["nonfinite"] or r["dup_freq"] or not r["freq_desc"]:
            tags.append("数据完整性问题")
        if r["zmod_err"] > 1e-6 or r["phase_err"] > 0.01:
            tags.append("表格自洽性问题")
        if r["n_induct"] > 0:
            tags.append("含感抗点")
        if r["peak_edge"]:
            tags.append("弧顶贴0.1Hz窗边界")
        if r["tail_frac"] > 0.5:
            tags.append("弧尾未闭合/时间常数超窗")
        if r["tail_rising"]:
            tags.append("低频弧尾仍在上升")
        if r["pot"] in (1.2, 1.3) and r["cond"] == "OER":
            pass
        # 质量分级（只作分析记录，不接入生产判据/自动噪声标签）
        if tags and any(t in ("数据完整性问题", "表格自洽性问题", "含感抗点") for t in tags):
            grade = "C-不可用于定量"
        elif r["peak_edge"] or r["tail_frac"] > 0.5:
            grade = "B-可定性/低频不可辨识"
        else:
            grade = "A-可定量"
        out[r["name"]] = dict(grade=grade, tags=tags,
                              reason="；".join(tags) if tags else "完整性/自洽/弧尾均正常")
    return out


def make_plots(specs, labels):
    plt = C.style()
    by_cond = {}
    for d in specs:
        by_cond.setdefault(d["cond"], []).append(d)
    for v in by_cond.values():
        v.sort(key=lambda x: x["pot"])

    # 1) 单谱 Nyquist（14 张小图，一张总览）
    fig, axes = plt.subplots(2, 7, figsize=(20, 6.2))
    for ax, d in zip(axes.ravel(), specs):
        z = d["z"]
        ax.plot(z.real, -z.imag, "-", color=C.COND_COLOR[d["cond"]], lw=1.2, ms=2)
        ax.set_title(f"{d['cond']} {d['pot']:g}V", fontsize=9)
        ax.set_xlabel("Z' (Ω)", fontsize=8); ax.set_ylabel("-Z'' (Ω)", fontsize=8)
        ax.tick_params(labelsize=7); ax.grid(alpha=.3)
    fig.suptitle("14 条谱 Nyquist 图（单谱）", fontsize=13)
    fig.tight_layout(); fig.savefig(FIG / "01_nyquist_14.png"); plt.close(fig)

    # 2) 单谱 Bode 模值
    fig, axes = plt.subplots(2, 7, figsize=(20, 6.2), sharex=True)
    for ax, d in zip(axes.ravel(), specs):
        ax.loglog(d["f"], d["zmod"], "-", color=C.COND_COLOR[d["cond"]], lw=1.2)
        ax.set_title(f"{d['cond']} {d['pot']:g}V", fontsize=9)
        ax.set_xlabel("f (Hz)", fontsize=8); ax.set_ylabel("|Z| (Ω)", fontsize=8)
        ax.tick_params(labelsize=7); ax.grid(alpha=.3, which="both")
    fig.suptitle("14 条谱 Bode 阻抗模值", fontsize=13)
    fig.tight_layout(); fig.savefig(FIG / "02_bode_mod_14.png"); plt.close(fig)

    # 3) 单谱 Bode 相位（真相位 = -表中 -Phase）
    fig, axes = plt.subplots(2, 7, figsize=(20, 6.2), sharex=True)
    for ax, d in zip(axes.ravel(), specs):
        phase = -d["nph"]
        ax.semilogx(d["f"], phase, "-", color=C.COND_COLOR[d["cond"]], lw=1.2)
        ax.set_title(f"{d['cond']} {d['pot']:g}V", fontsize=9)
        ax.set_xlabel("f (Hz)", fontsize=8); ax.set_ylabel("Phase (°)", fontsize=8)
        ax.tick_params(labelsize=7); ax.grid(alpha=.3)
    fig.suptitle("14 条谱 Bode 相位（负值=容性）", fontsize=13)
    fig.tight_layout(); fig.savefig(FIG / "03_bode_phase_14.png"); plt.close(fig)

    # 4) 分阶段叠加（Nyquist + Bode）
    cmap = plt.cm.viridis
    for cond, ds in by_cond.items():
        fig, ax = plt.subplots(figsize=(6.5, 5.5))
        for i, d in enumerate(ds):
            ax.plot(d["z"].real, -d["z"].imag, "-o", ms=2.5, lw=1.2,
                    color=cmap(i / max(len(ds) - 1, 1)), label=f"{d['pot']:g} V")
        ax.set_xlabel("Z' (Ω)"); ax.set_ylabel("-Z'' (Ω)")
        ax.set_title(f"{cond} 阶段 0.7→1.3 V 连续升压 Nyquist 叠加")
        ax.legend(fontsize=8); ax.grid(alpha=.3)
        fig.tight_layout()
        fig.savefig(FIG / f"04_{cond}_overlay_nyquist.png"); plt.close(fig)

        fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(6.5, 7), sharex=True)
        for i, d in enumerate(ds):
            c = cmap(i / max(len(ds) - 1, 1))
            ax1.loglog(d["f"], d["zmod"], "-o", ms=2.5, lw=1.2, color=c, label=f"{d['pot']:g} V")
            ax2.semilogx(d["f"], -d["nph"], "-o", ms=2.5, lw=1.2, color=c)
        ax1.set_ylabel("|Z| (Ω)"); ax2.set_ylabel("Phase (°)"); ax2.set_xlabel("f (Hz)")
        ax1.set_title(f"{cond} 阶段 Bode 叠加"); ax1.legend(fontsize=8)
        ax1.grid(alpha=.3, which="both"); ax2.grid(alpha=.3)
        fig.tight_layout()
        fig.savefig(FIG / f"05_{cond}_overlay_bode.png"); plt.close(fig)

    # 5) 同电位阶段间对比（7 张）
    pots = sorted({d["pot"] for d in specs})
    fig, axes = plt.subplots(2, 4, figsize=(17, 8))
    for ax, p in zip(axes.ravel(), pots):
        for cond in ("OER", "环氧化"):
            ds = [d for d in by_cond.get(cond, []) if abs(d["pot"] - p) < 1e-9]
            if not ds:
                continue
            d = ds[0]
            ax.plot(d["z"].real, -d["z"].imag, "-o", ms=2.5, lw=1.3,
                    color=C.COND_COLOR[cond], label=cond)
        ax.set_title(f"{p:g} V 两阶段对比", fontsize=10)
        ax.set_xlabel("Z' (Ω)", fontsize=8); ax.set_ylabel("-Z'' (Ω)", fontsize=8)
        ax.tick_params(labelsize=7); ax.grid(alpha=.3); ax.legend(fontsize=7)
    axes.ravel()[-1].axis("off")
    fig.suptitle("同电位 OER vs 环氧化 Nyquist 对比（同一电极连续阶段）", fontsize=13)
    fig.tight_layout(); fig.savefig(FIG / "06_stage_compare_by_potential.png"); plt.close(fig)

    # 6) 高频 / 低频局部放大
    fig, (axh, axl) = plt.subplots(1, 2, figsize=(13, 5))
    for cond in ("OER", "环氧化"):
        for d in by_cond.get(cond, []):
            z = d["z"]
            axh.plot(z.real[:8], -z.imag[:8], "-o", ms=3, color=C.COND_COLOR[cond],
                     alpha=.7, label=cond if d["pot"] == by_cond[cond][0]["pot"] else None)
            axl.plot(z.real[-12:], -z.imag[-12:], "-o", ms=3, color=C.COND_COLOR[cond],
                     alpha=.7)
    axh.set_title("高频端放大（前 8 点）"); axh.set_xlabel("Z' (Ω)"); axh.set_ylabel("-Z'' (Ω)")
    axl.set_title("低频端放大（后 12 点）"); axl.set_xlabel("Z' (Ω)"); axl.set_ylabel("-Z'' (Ω)")
    axh.grid(alpha=.3); axl.grid(alpha=.3); axh.legend()
    fig.tight_layout(); fig.savefig(FIG / "07_high_low_freq_zoom.png"); plt.close(fig)


def main():
    specs = C.all_spectra()
    rows, same_grid, grid_info = audit(specs)
    labels = quality_labels(rows)
    (OUT / "audit_rows.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "quality_labels.json").write_text(json.dumps(labels, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "grid_info.json").write_text(json.dumps(dict(same_grid=same_grid, grids=grid_info), ensure_ascii=False, indent=2), encoding="utf-8")
    make_plots(specs, labels)
    print("audited", len(rows), "same_grid", same_grid)
    print("freq range:", min(r["f_min"] for r in rows), "-", max(r["f_max"] for r in rows))
    print("grades:", {g: sum(1 for r in rows if labels[r["name"]]["grade"] == g) for g in set(labels[r["name"]]["grade"] for r in rows)})


if __name__ == "__main__":
    main()

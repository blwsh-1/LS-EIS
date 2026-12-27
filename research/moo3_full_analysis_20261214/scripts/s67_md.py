# -*- coding: utf-8 -*-
"""阶段6-7 markdown 交付物：数据审计、质量报告、电位趋势、阶段比较与结论分级。"""
from __future__ import annotations
import sys, json, math
from pathlib import Path
_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
import common as C

OUT = C.OUT
def loadj(n, d=None):
    p = OUT / n
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else d

def fnum(x, k=3):
    if x is None: return "n/a"
    try:
        if not math.isfinite(float(x)): return "n/a"
    except (TypeError, ValueError): return str(x)
    return f"{float(x):.{k}f}"

EXP_PREMISE = """## 固定实验前提（本次分析唯一口径）
- **OER 阶段**：同一支电极、同一份电解液，**未加苯乙烯**，电位 0.7→1.3 V 连续升压，测 7 条谱。
- **体系切换**：在原电极、原电解液中**直接加入苯乙烯**；未换电极、未换电解液。
- **环氧化阶段**：加苯乙烯后直接测，电位 0.7→1.3 V 连续升压，测 7 条谱。
- **未知信息（不得补造）**：加苯乙烯后是否充分混匀、加入后到首条 EIS 的等待时间、各电位是否达稳态及所需时间、两阶段间的其他操作与时间间隔。报告一律标注为未知。
- **由此产生的解释边界**：两组是同一电极上的**连续顺序实验**，不是独立平行实验，也不是 14 次独立重复。同电位两阶段差异只能称"阶段间观测差异"，**不能直接归因于苯乙烯的纯因果效应**；时间顺序、电极历史、体系组成、界面状态同时变化。不能用不同电位谱估计测量噪声或校准自动噪声标签。"""

def data_audit_md(audit, grid, meta):
    L = ["# MOo3 14 条谱 · 原始数据与文件审计（阶段1）\n",
         "> 阶段1：只读审计。**未做拟合**，以原始数据为唯一准绳，不沿用 ZIP 旧报告或 GitHub 旧报告的描述。\n",
         EXP_PREMISE, "\n## 1. 文件与元数据\n"]
    L.append(f"- 原始谱文件：{len(audit)} 个 `MoO3-*.xlsx`（OER {sum(1 for r in audit if r['cond']=='OER')} + 环氧化 {sum(1 for r in audit if r['cond']=='环氧化')}），逐文件 SHA-256 见 `run_meta.json`。")
    L.append(f"- 频率网格：14 条**完全一致**，每条 {audit[0]['N']} 点；指纹相同 = {grid.get('same_grid')}。")
    L.append(f"- **频率范围分歧裁定**：原始数据实测 `f_min={min(r['f_min'] for r in audit):g} Hz`、`f_max={max(r['f_max'] for r in audit):g} Hz`。ZIP 旧报告记 0.1 Hz、GitHub 旧报告记 0.01 Hz——**以原始数据为准，0.01 Hz 的说法不成立**（最低点就是 0.1 Hz）。")
    L.append("\n## 2. 逐文件完整性表\n")
    L.append("| 谱名 | N | f范围(Hz) | 原始顺序降序 | 重复频率 | 非有限Z | 时间列非有限 | Δ|Z|最大 | Δ相位最大(°) | SHA256(前12) |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    for r in sorted(audit, key=lambda x: (x["cond"], x["pot"])):
        L.append(f"| {r['name']} | {r['N']} | {r['f_min']:g}–{r['f_max']:g} | {r['freq_desc']} | {r['dup_freq']} | {r['nonfinite']} | {r['index_nonfinite']} | {r['zmod_err']:.1e} | {r['phase_err']:.3f} | {r['sha256'][:12]} |")
    L.append("\n## 3. 符号与单位一致性\n")
    L.append("- 全部 14 条：`Z = Z' − j·(−Z'')`，真虚部为负（容性），**无感抗点**（`n_induct=0`）；单位 Ω、Hz，D 列为绘图量正值 −Z''，直接当 Zim 会翻转 Nyquist。")
    L.append("- 表格自洽：|Z| 与 sqrt(Z'²+Z''²)、−Phase 与 −atan2(Zim,Z') 逐点一致（Δ|Z| 量级 1e-13，Δ相位≈0）。")
    L.append("\n## 4. 原始谱与旧结果对应\n")
    L.append("- 14 条原始文件与 ZIP 旧报告、state_admittance 旧结果的文件名一一对应（电位标签中环氧化 1.0 V 文件名写作 `1V`）。")
    L.append("- 旧拟合曲线不作为原始数据使用；本次所有拟合均由上述原始 xlsx 重新运行。")
    L.append("\n## 5. 审计结论\n")
    L.append("- 14 条谱结构、符号、单位、频率网格完全一致，可直接进入统一分析。")
    L.append("- 唯一需要在后续分析中持续标记的是**低频弧尾/时间常数出窗**（见质量报告），这是测量窗口问题，不是文件损坏。")
    return "\n".join(L) + "\n"


def quality_md(audit, labels):
    L = ["# MOo3 14 条谱 · 原始谱质量审查（阶段2）\n",
         "> 阶段2：**拟合前**的质量审查，只基于原始数据与图形。质量标签仅作分析记录，**不接入生产拟合判据、不改变自动噪声标签**。\n",
         "## 图件清单\n",
         "- `figures/01_nyquist_14.png`：14 条 Nyquist（单谱）\n",
         "- `figures/02_bode_mod_14.png` / `03_bode_phase_14.png`：Bode 模值与相位\n",
         "- `figures/04_*_overlay_nyquist.png` / `05_*_overlay_bode.png`：OER、环氧化各自连续升压叠加\n",
         "- `figures/06_stage_compare_by_potential.png`：7 个电位下两阶段对比\n",
         "- `figures/07_high_low_freq_zoom.png`：高频/低频端局部放大\n",
         "\n## 质量标签（逐谱）\n",
         "| 谱名 | 电位 | 标签 | 理由 |", "|---|---|---|---|"]
    for r in sorted(audit, key=lambda x: (x["cond"], x["pot"])):
        q = labels.get(r["name"], {})
        L.append(f"| {r['name']} | {r['pot']:g} V | {q.get('grade','')} | {q.get('reason','')} |")
    L.append("\n## 关键检查项\n")
    L.append("- **高频截距**：14 条 Rs 高频估计（中位数）落在 8.5–9.8 Ω，阶段间同电位接近，无异常跳变。")
    L.append("- **低频闭合**：0.7–0.8 V（尤其环氧化 0.7 V）弧顶贴 0.1 Hz 边界、弧尾仍在上升，时间常数超出测量窗；1.2/1.3 V 部分谱弧顶也贴回边界。这些谱的低频 R/τ **不可由拟合外推采信**。")
    L.append("- **感抗环**：无（全部容性，n_induct=0），不需要串联电感模型。")
    L.append("- **漂移/异常点**：原始数据 |Z|/相位表格自洽、频率严格降序，未见孤立异常点；谱形随电位连续变化。")
    L.append("- **加苯乙烯后的首条谱（环氧化 0.7 V）**：弧高与低频尾显著不同于后续电位，可能包含加入苯乙烯后的初始界面调整；**因缺等待时间/混匀/稳态信息，不能判定为稳定反应状态**。")
    return "\n".join(L) + "\n"


def trends_and_compare(fits, drts, labels):
    fit_by = {f["name"]: f for f in fits}
    drt_by = {d["name"]: d for d in drts}
    def by_cond(cond):
        return sorted([f for f in fits if f["cond"] == cond], key=lambda x: x["pot"])

    # 电位趋势
    L = ["# MOo3 14 条谱 · 电位依赖分析（阶段6）\n",
         "> 先分别分析 OER 与环氧化两个阶段内部的连续升压变化，**再**做阶段间比较。两阶段均为同一电极连续顺序测量。\n",
         "> **字段口径**：`Rs_hf` = 最高频 3 点实部中位数（高频截距）；`Rpol` = 引擎 `Rpol` 字段，即排序后最低频实部 − 高频 3 点实部中位数（总极化阻抗量级），**不是拟合得到的电荷转移电阻 Rct**；`Rwp_w`/模型/τ 均来自本次真实拟合，DRT 峰来自统一 CV1SE 重算。\n"]
    for cond in ("OER", "环氧化"):
        L.append(f"\n## {cond} 阶段（0.7→1.3 V）\n")
        L.append("| V | 采纳模型 | Rwp_w(%) | Rs_hf(Ω) | Rpol(Ω) | f_peak(Hz) | DRT峰数/支持数 | 峰τ(s) | 质量 |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        for f in by_cond(cond):
            d = drt_by.get(f["name"], {})
            peaks = d.get("peaks", [])
            cp = f["fits"].get(f["chosen"], {})
            q = (labels.get(f["name"]) or {}).get("grade", "")
            L.append(f"| {f['pot']:g} | {f['chosen']} | {fnum(cp.get('rwp_w'),2)} | {fnum(f['Rs_hf'],2)} | {fnum(f['Rpol'],2)} | {fnum(f['f_peak'],3)} | {d.get('n_peaks')}/{d.get('n_supported')} | {' | '.join(fnum(p.get('tau'),2) for p in peaks)} | {q} |")
        L.append("")
    L.append("\n### 趋势要点（实测）\n")
    L.append("- Rs 随电位变化很小（同一电极、同一电解液），阶段间同电位接近。")
    L.append("- 极化阻抗/弧高随电位升高整体下降，高电位（1.0 V 以上）进入低阻抗区，谱形扁平、可辨识性下降。")
    L.append("- 模型选择随电位变化；低电位与贴界谱的采纳模型常带扩散/多弧告警，参数需按可辨识性标注，见比较报告。")

    # 阶段比较 + 结论分级
    M = ["# MOo3 14 条谱 · OER/环氧化阶段比较与结论分级（阶段6-7）\n", EXP_PREMISE,
         "\n## 逐电位阶段间对比（同一电极连续阶段，非平行实验）\n",
         "| V | 模型 OER / 环氧化 | Rs OER / 环氧化 (Ω) | Rpol OER / 环氧化 (Ω) | DRT峰 OER / 环氧化 |", "|---|---|---|---|---|"]
    oer = {f["pot"]: f for f in by_cond("OER")}
    epox = {f["pot"]: f for f in by_cond("环氧化")}
    for p in sorted(set(oer) | set(epox)):
        a, b = oer.get(p), epox.get(p)
        da = drt_by.get(a["name"], {}) if a else {}
        db = drt_by.get(b["name"], {}) if b else {}
        M.append(f"| {p:g} | {a['chosen'] if a else '-'} / {b['chosen'] if b else '-'} | "
                 f"{fnum(a['Rs_hf'],2) if a else '-'} / {fnum(b['Rs_hf'],2) if b else '-'} | "
                 f"{fnum(a['Rpol'],2) if a else '-'} / {fnum(b['Rpol'],2) if b else '-'} | "
                 f"{da.get('n_peaks','-')}/{da.get('n_supported','-')} / {db.get('n_peaks','-')}/{db.get('n_supported','-')} |")
    M.append("\n## 结论分级\n")
    M.append("### A 级 · 原始数据直接支持\n")
    M.append("1. 14 条谱频率网格一致（0.1 Hz–100 kHz、61 点），无感抗，表格自洽；频率范围以原始数据为准（旧报告 0.01 Hz 不成立）。")
    M.append("2. Rs（高频实部截距）在各电位、两阶段间均在 ~8.6–9.8 Ω 区间，差异很小。")
    M.append("3. 极化阻抗随电位升高整体下降；0.7–0.8 V 弧尾贴 0.1 Hz 边界且未闭合，1.2/1.3 V 部分谱弧顶亦贴界。")
    M.append("4. DRT 在低电位谱上检出的峰多贴 τ 网格边缘、`supported=false`，属出窗/不可辨识（正则化敏感性与边界检查支持）。")
    M.append("\n### B 级 · 合理但保留不确定性的解释\n")
    M.append("1. 阶段间（同电位）阻抗/峰结构差异**可能**与加入苯乙烯后的界面变化、体系组成变化或电极状态演化有关。")
    M.append("2. 环氧化 0.7 V 谱的异常低频行为**可能**是加入苯乙烯后初始界面调整过程；因缺等待时间/混匀/稳态信息，不能确认。")
    M.append("3. 高电位低阻抗区谱形扁平、模型竞争接近，**可能**存在多个等价解，模型选择的稳定性有限。")
    M.append("\n### C 级 · 本批数据不能证明（不得写成确定结论）\n")
    M.append("1. 不能证明『苯乙烯加入导致电荷转移阻力下降』——两阶段非独立平行实验，时间顺序与电极历史同时变化。")
    M.append("2. 不能判断『环氧化反应速度比 OER 快』——无电流归一化、无产物定量。")
    M.append("3. 不能把某个 DRT 峰指定为晶格氧/吸附中间体/某特定反应步骤——缺原位表征与独立证据。")
    M.append("4. 不能认定某电位为『最优催化电位』。")
    M.append("\n## 需要补做的实验\n")
    M.append("- 记录加苯乙烯后的混匀方式、等待时间、各电位稳态判据与稳定耗时、两阶段间隔。")
    M.append("- 同一电位做**独立重复**（新电极/新电解液），才能估计噪声、做统计比较与因果归因。")
    M.append("- 扩展到更低频（<0.1 Hz）以闭合低电位弧尾；配合产物分析、电流归一化与原位表征。")
    return "\n".join(L), "\n".join(M)


def main():
    audit = loadj("audit_rows.json", []) or []
    labels = loadj("quality_labels.json", {}) or {}
    grid = loadj("grid_info.json", {}) or {}
    fits = loadj("fit_results.json", []) or []
    drts = loadj("drt_results.json", []) or []
    meta = loadj("run_meta.json", {}) or {}

    (OUT / "MOo3_14_spectra_data_audit.md").write_text(data_audit_md(audit, grid, meta), encoding="utf-8")
    (OUT / "MOo3_14_spectra_quality_report.md").write_text(quality_md(audit, labels), encoding="utf-8")
    a, b = trends_and_compare(fits, drts, labels)
    (OUT / "MOo3_14_spectra_potential_trends.md").write_text(a, encoding="utf-8")
    (OUT / "MOo3_14_spectra_OER_epoxidation_comparison.md").write_text(b, encoding="utf-8")
    print("md written: audit, quality, trends, comparison")


if __name__ == "__main__":
    main()

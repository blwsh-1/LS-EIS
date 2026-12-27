# -*- coding: utf-8 -*-
"""阶段4：复核已有 state_admittance 16 模型结果（旧运行，仅作候选）。
不改生产代码，不把旧结果冒充本次拟合。"""
from __future__ import annotations
import sys, json, math
from pathlib import Path
_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
import common as C
OUT = C.OUT

def fnum(x, k=3):
    if x is None: return "n/a"
    try:
        if not math.isfinite(float(x)): return "n/a"
    except (TypeError, ValueError): return str(x)
    return f"{float(x):.{k}f}"

def main():
    d = json.loads((OUT / "state_admittance_prior.json").read_text(encoding="utf-8"))["data"]
    L = ["# 状态导纳模型结果复核（阶段4，旧结果仅作候选）\n",
         "> 数据来源：`state_admittance/reports/moo3_full_compare.json`，生成于 2026-12-09，**旧运行**，12 起点/seed=7。",
         "> 本次未重新运行状态导纳模型；下表只做复核标注，**不与本次 LS 传统电路结果混合排名**。\n",
         "## 复核原则\n",
         "- 拟合好（低 Rwp）≠ 参数可信 ≠ 机理正确；分列看拟合质量与物理合理性。\n",
         "- L2 出现 Rp<0：不得解释为真实电阻，标记为数值分支。\n",
         "- Ln3 等 13 参数模型：参数分歧但阻抗相近时，标记参数不可唯一辨识。\n",
         "- 模型能拟合阻抗，不等于内部参数有唯一物理意义。\n",
         "\n## 逐谱关键复核表（7 核心模型）\n",
         "| 谱名 | L0 Rwp% | L1c Rwp% | L2 Rwp% | L2 Rp(Ω) | L2 类别 | Ln2 Rwp% | Ln3 Rwp% | 最优模型(16) | 负Rp告警 |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for name in sorted(d, key=lambda x: (("OER" not in x), x)):
        t = d[name]["table"]
        best = min(t, key=lambda k: t[k]["rwp"])
        l2 = t.get("L2", {})
        neg = "⚠ Rp<0" if (l2.get("Rp") is not None and l2["Rp"] < 0) else ""
        L.append(f"| {name} | {fnum(t.get('L0',{}).get('rwp'),2)} | {fnum(t.get('L1c',{}).get('rwp'),2)} | "
                 f"{fnum(l2.get('rwp'),2)} | {fnum(l2.get('Rp'),2)} | {l2.get('book_class','')} | "
                 f"{fnum(t.get('Ln2',{}).get('rwp'),2)} | {fnum(t.get('Ln3',{}).get('rwp'),2)} | "
                 f"{best} ({fnum(t[best]['rwp'],2)}%) | {neg} |")
    L.append("\n## 复核结论\n")
    L.append("1. 低电位谱（0.7–0.8 V）L2 的 Rp 多次出现负值，属数值分支，不能当真实极化电阻；Ln3 拟合更优但参数多、缺乏独立物理约束，不作机理证据。")
    L.append("2. 部分谱上 Ln3/L2 的 Rwp 低于传统单弧模型，但这是旧运行、独立模型族，与本次 LS 结果不可直接按 Rwp 混排。")
    L.append("3. 旧报告曾称『DRT 与 L2 时间常数比例接近』——本次 DRT 已用统一 CV1SE 重算，峰位以新 DRT 为准；比例接近不足以证明 L2 绝对 τ 更可靠，需正则化敏感性与可辨识性独立判断（见 DRT 比较表）。")
    (OUT / "MOo3_14_spectra_state_admittance_review.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("state admittance review written,", len(d), "spectra")

if __name__ == "__main__":
    main()

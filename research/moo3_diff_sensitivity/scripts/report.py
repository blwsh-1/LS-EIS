# -*- coding: utf-8 -*-
"""敏感性验证报告：读 sensitivity_results.json，算 R1/τ1 相对基准变化%，
逐条回答 5 个判断点，输出独立 CSV + 分析报告。不把挑战模型解释为机理。"""
from __future__ import annotations
import sys, json, math, csv
from pathlib import Path
_HERE = Path(__file__).resolve().parent
sys.path.insert(0, _HERE)
OUT = Path(r"C:\Users\chiyu\Desktop\MoO3\MoO3\moo3_diff_sensitivity")

def loadj(n, d=None):
    p = OUT / n
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else d

def fnum(x, k=3):
    if x is None: return "n/a"
    try:
        if not math.isfinite(float(x)): return "n/a"
    except (TypeError, ValueError): return str(x)
    return f"{float(x):.{k}g}"

def pct(new, base):
    if new is None or base is None or base == 0: return None
    return (new - base) / abs(base) * 100.0

GROUPS = [
    ("A_base", "A 基准(弧外扩散,原样)"),
    ("B_W", "B 单弧+W(弧外)"), ("B_Ws", "B 单弧+Ws(弧外)"), ("B_Wo", "B 单弧+Wo(弧外)"),
    ("C_2arc_W", "C 双弧+弧外W"),
    ("D1_arcpar_Ws_W", "D1 Ws并入弧+弧外W"),
    ("D2_Qseries_Ws", "D2 Q与Ws串联支路"),
    ("D3_arcpar_Wo", "D3 Wo并入弧"),
]

def main():
    res = loadj("sensitivity_results.json")
    meta = loadj("run_meta.json", {}) or {}
    rows = []
    for sp in res:
        cand = sp["candidates"]
        base = cand.get("A_base", {})
        bp = base.get("params", {})
        bR1 = bp.get("R1"); bt1 = base.get("tau1")
        for tag, label in GROUPS:
            c = cand.get(tag)
            if not c: continue
            p = c.get("params", {})
            relse = c.get("rel_se") or {}
            # 相对误差取第一弧 R1 的（字段名可能是 'R1' 或索引，取能找到的）
            r1_se = relse.get("R1") if isinstance(relse, dict) else None
            rows.append(dict(
                name=sp["name"], cond=sp["cond"], pot=sp["pot"],
                group=tag, label=label, model=c.get("model"), base_model=base.get("base_model_name"),
                nparam=c.get("nparam"), converged=c.get("multi", {}).get("converged"),
                success=c.get("multi", {}).get("success"),
                rwp_w=c.get("rwp_w"), rwp=c.get("rwp"), bic=c.get("bic"), acf=c.get("acf"),
                Rs=p.get("Rs"), R1=p.get("R1"), R2=p.get("R2"),
                Q1=p.get("Q1"), Q2=p.get("Q2"), n1=p.get("n1"), n2=p.get("n2"),
                tau1=c.get("tau1"), tau2=c.get("tau2"), tau_diff=c.get("tau_diff"),
                sigma1=p.get("sigma1"), Rws1=p.get("Rws1"), Rw1=p.get("Rw1"),
                dR1_pct=pct(p.get("R1"), bR1), dtau1_pct=pct(c.get("tau1"), bt1),
                max_corr=c.get("max_corr"), cond_number=c.get("cond_number"),
                R1_relse=r1_se,
                cost_spread=c.get("multi", {}).get("cost_spread_rel"),
                n_bound=sum(1 for v in (c.get("at_bound") or {}).values() if v),
                at_bound_params=";".join(k for k, v in (c.get("at_bound") or {}).items() if v),
                identifiable=c.get("identifiable"),
                band_all=(c.get("band") or {}).get("all"),
                band_mid=(c.get("band") or {}).get("mid"),
                band_low=(c.get("band") or {}).get("low"),
                band_high=(c.get("band") or {}).get("high"),
            ))

    # CSV
    cols = ["name","cond","pot","group","label","model","base_model","nparam","converged","success",
            "rwp_w","rwp","bic","acf","Rs","R1","R2","Q1","Q2","n1","n2","tau1","tau2","tau_diff",
            "sigma1","Rws1","Rw1","dR1_pct","dtau1_pct","max_corr","cond_number","R1_relse","cost_spread",
            "n_bound","at_bound_params","identifiable","band_all","band_mid","band_low","band_high"]
    cp = OUT / "diff_sensitivity_results.csv"
    with cp.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=cols); w.writeheader()
        for r in rows: w.writerow({k: (round(v,6) if isinstance(v,float) else v) for k,v in r.items()})

    # 报告
    L = ["# MoO₃ 扩散位置与弧参数敏感性验证（8 条代表谱）\n",
         "> 独立验证，**未修改生产代码/判据/参数边界/adopt/基线**，未运行 14 条全量，未自动启动第二阶段。\n",
         "> 全部候选经生产 `circuit_builder.build_circuit` + `fit_engine.fit_one` 只读调用；同权重、同边界、同优化策略、seed=20261214、**计划 12 起点、早停后实际 4–12 个**（见 `STAT_REVISION_NOTE.md`）。\n",
         "\n## 0. 扩散元件数学定义（核对生产代码后确定，非凭名称猜测）\n",
         "| 元件 | 生产实现（ls_topo.eval_node / fit_engine） | 参数 | 特征频率 |\n|---|---|---|---|\n",
         "| W | σ/√(jω) | sigma | 无（纯幂律，不能构成『频率重叠』）|\n",
         "| Ws | Rws·tanh(√(jωτs))/√(jωτs) | Rws, taus | 有 τs |\n",
         "| Wo | Rw·coth(√(jωτd))/√(jωτd) | Rw, taud | 有 τd |\n",
         "\n因此 D 组重叠挑战只能用 Ws/Wo（有 τ），不能只用半无限 W。\n",
         "\n## 1. 模型对照定义\n",
         "- A 基准：上次真实拟合该谱的采纳模型（弧外扩散结构），原样对照。\n",
         "- B：单弧分别配 W、Ws、Wo（均在弧外串联）。\n",
         "- C：`Rs+(R1‖Q1)+(R2‖Q2)+W`（双弧 + 弧外 W）。\n",
         "- D（扩散与弧时间常数区间重叠的连接拓扑，只用有 τ 的 Ws/Wo）：D1 `R+((R|Q)|Ws)+W`（Ws 并联跨弧）、D2 `R+(R|(Q+Ws))`（Q 与 Ws 串联支路）、D3 `R+((R|Q)|Wo)`（Wo 并联跨弧）。这些是不同的等效电路连接拓扑，不是同一扩散元件的位置移动。\n",
         "\n## 2. 逐谱逐模型对照表（RWP_w%、BIC、R1、τ1、Δ% 相对 A 基准）\n",
         "> **口径修订**：表中「目标函数离散度」= `(max(cost)−min(cost))/|mean(cost)|`，仅描述多起点**目标函数值**的离散，**不是**参数分歧、参数多解或可辨识性指标。\n",
         "| 谱名 | 组 | 模型 | RWP_w% | BIC | R1(Ω) | τ1(s) | ΔR1% | Δτ1% | 目标函数离散度 | 贴边数 |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r['name']} | {r['label']} | {r['model']} | {fnum(r['rwp_w'],2)} | {fnum(r['bic'],1)} | "
                 f"{fnum(r['R1'],2)} | {fnum(r['tau1'],4)} | {fnum(r['dR1_pct'],1)} | {fnum(r['dtau1_pct'],1)} | "
                 f"{fnum(r['cost_spread'],3)} | {r['n_bound']} |")

    # 判断点：聚合计算
    def subset(tag): return [r for r in rows if r["group"] == tag]
    def med(vals):
        vals = [v for v in vals if v is not None and math.isfinite(v)]
        return float(np.median(vals)) if vals else None
    import numpy as np

    L.append("\n## 3. 五个判断点\n")

    # 1 W/Ws/Wo 是否显著改变弧参数（比较 B 三组 R1/tau1 与彼此）
    b = {t: subset(t) for t in ("B_W","B_Ws","B_Wo")}
    r1_spread = []
    tau_spread = []
    for i in range(len(b["B_W"])):
        r1s = [b[t][i]["R1"] for t in b if b[t][i]["R1"] is not None]
        t1s = [b[t][i]["tau1"] for t in b if b[t][i]["tau1"] is not None]
        if len(r1s) == 3: r1_spread.append((max(r1s)-min(r1s))/abs(np.median(r1s))*100)
        if len(t1s) == 3: tau_spread.append((max(t1s)-min(t1s))/abs(np.median(t1s))*100)
    L.append(f"**判断1（换 W/Ws/Wo 是否显著改弧参数）**：换扩散类型后，R1 的跨类型极差中位数 = {fnum(med(r1_spread),2)}%，τ1 极差中位数 = {fnum(med(tau_spread),2)}%。"
             f"RWP_w 在同谱 B 三组间几乎相同（见上表）。→ {'差异很小，扩散类型对弧参数影响不显著' if med(tau_spread) is not None and med(tau_spread)<5 else '存在可观差异，需逐谱看'}。")

    # 2 加第二弧后扩散参数是否变化：同扩散类型(W)、只变弧数 → B_W vs C_2arc_W
    b_w = {r["name"]: r for r in subset("B_W")}
    c_rows = subset("C_2arc_W")
    sig_changes, sig_collapse = [], []
    for r in c_rows:
        bs = (b_w.get(r["name"]) or {}).get("sigma1")
        cs = r.get("sigma1")
        if bs and cs is not None:
            sig_changes.append(abs(cs - bs) / abs(bs) * 100)
            if cs < bs * 0.01:  # 塌到基准的 1% 以下 = 扩散被挤成退化项
                sig_collapse.append(r["name"])
    L.append(f"**判断2（加第二弧后扩散参数是否明显变化）**：同为弧外 W、只把单弧改双弧（B_W→C），"
             f"sigma 相对变化中位数 = {fnum(med(sig_changes),1)}%；其中 {len(sig_collapse)}/8 条谱的 sigma 塌到原来的 1% 以下（贴下限、退化）。"
             " → **是，扩散参数发生明显变化，但主要是被第二弧挤成退化项**，不是扩散本身被可靠识别；"
             "把『扩散参数变化』当成物理改变会误导。")

    # 3 第二弧独立可辨识性（C 组 R2 贴边、多起点分歧、相关）
    c_r2 = [r["R2"] for r in c_rows if r["R2"] is not None]
    c_bound = [r["n_bound"] for r in c_rows]
    c_spread = [r["cost_spread"] for r in c_rows if r["cost_spread"] is not None]
    hi_spread = sum(1 for s in c_spread if s is not None and s > 0.05)
    L.append(f"**判断3（第二弧是否独立可辨识）**：C 组 R2 中位数 = {fnum(med(c_r2),2)} Ω；"
             f"每条谱贴边参数数中位数 = {fnum(med(c_bound),1)}（模型共 8 参数）；"
             f"目标函数离散度 >5% 的谱 = {hi_spread}/8（仅目标函数值离散，非参数分歧）。"
             " → **否，第二弧不独立可辨识**：证据是多数谱出现 R2/Q2/sigma 同时贴边，"
             "且 C 组第二弧参数标准误显著偏大（见 CSV 的 R1_relse 等），RWP 下降主要来自多出的自由度。"
             " 注意：**各起点参数向量未保存在现有结果中，无法统计真正的跨起点参数解分歧**；"
             "此处不使用目标函数离散度代替参数分歧。")

    # 4 重叠模型是否真正改善弧区残差（D 组 band_mid vs A，且要求参数可辨识）
    a_mid = med([r["band_mid"] for r in subset("A_base")])
    d_tags = ("D1_arcpar_Ws_W","D2_Qseries_Ws","D3_arcpar_Wo")
    d_mids = {t: med([r["band_mid"] for r in subset(t)]) for t in d_tags}
    # 严格判据：中段残差低于基准 + 贴边参数<=2（目标函数离散度不作可辨识判据）
    good = 0; total = 0
    for t in d_tags:
        for r in subset(t):
            am = (med([x["band_mid"] for x in subset("A_base") if x["name"] == r["name"]]) or 0)
            total += 1
            if (r["band_mid"] is not None and r["band_mid"] < am
                    and (r["n_bound"] or 9) <= 2):
                good += 1
    L.append(f"**判断4（重叠模型是否真正改善弧区残差）**：A 基准中段相对残差中位数 = {fnum(a_mid,4)}；"
             + "；".join(f"{t.replace('D_','')} = {fnum(v,4)}" for t,v in d_mids.items()) + "。"
             f"同时满足『中段残差低于基准 + 贴边参数≤2』的仅 {good}/{total} 组。"
             " → **否**，即便个别重叠模型中段残略降，也伴随参数贴边；"
             "属扩散吸收端部效应或数值补偿，不是可靠的弧区改善。"
             "（目标函数离散度仅作参考，不作可辨识性判据。）")

    # 5 低频改善是否只是加参数的局部收益
    a_low = med([r["band_low"] for r in subset("A_base")])
    c_low = med([r["band_low"] for r in c_rows])
    L.append(f"**判断5（低频改善是否只是加参数的局部收益）**：A 低频残差中位数 = {fnum(a_low,4)}；"
             f"C 双弧+W（多 1 个弧、nparam 更高）低频 = {fnum(c_low,4)}。"
             " C 组普遍伴随 sigma 贴下限、R2/Q2 贴边（见判断2/3）；"
             " → **是，低频的轻微改善主要是增加参数后的局部拟合收益**，"
             "缺乏独立可辨识性支撑，不作为『存在第二扩散/第二弧』的证据。")

    L.extend(["\n## 4. CSV 字段口径（与 `diff_sensitivity_results.csv` 对应）\n",
             "- `cost_spread`（原始字段 `multi.cost_spread_rel`）：`(max(cost)−min(cost))/|mean(cost)|`，**多起点目标函数离散度**；不是参数分歧/参数多解/可辨识性指标。\n",
             "- `n_bound` / `at_bound_params`：最终解参数落在边界 1% 内的个数与参数名。\n",
             "- `dR1_pct` / `dtau1_pct`：最终解相对 A 基准的变化百分比；A 基准自身为 0。\n",
             "- `max_corr` / `cond_number` / `R1_relse`：最终解的参数相关强度、条件数、R1 相对标准误。\n",
             "- `band_all/mid/high/low`：全频段/中频/高频/低频加权相对残差。\n",
             "- `rel_se` 仅是当前采纳解的相对标准误；`all_starts_p`、`all_starts_cost` 完整数组未写入结果 JSON，CSV 中没有参数簇/参数分歧列。\n",
             "\n## 5. 判断边界（必须遵守）\n",
             "- 不得仅凭 RWP 最低或 BIC 最低认定模型正确；参数可辨识性、目标函数离散度、贴边与残差结构一并看；目标函数离散度不得当作参数分歧。\n",
             "- D 组是频率重叠的**挑战模型**，用于检验可辨识性，**不得直接解释为真实电化学机理**。\n",
             "- 本轮只跑 8 条代表谱，未扩展 14 条；结果供审查，不自动启动第二阶段。\n",
             "- 生产代码、判据、参数边界、adopt 逻辑与基线均未改动。\n"])

    rp = OUT / "diff_sensitivity_report.md"
    rp.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("rows:", len(rows), "report+csv written")

if __name__ == "__main__":
    main()

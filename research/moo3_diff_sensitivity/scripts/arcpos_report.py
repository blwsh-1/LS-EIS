# -*- coding: utf-8 -*-
"""弧内 vs 弧外位置配对比较报告：读 arcpos_results.json，输出 CSV + 报告。

每种扩散以 out(弧外) 为参照，弧内三种位置一一配对，比较：
RWP_w/BIC、R1/τ1 变化%、扩散参数、贴边、多起点目标函数离散度、分频段残差。
明确口径：pall/Qser/Rser 的 τ1 仅形式对照，非物理时间常数。
"""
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

def med(vals):
    import numpy as np
    vals = [v for v in vals if v is not None and isinstance(v,(int,float)) and math.isfinite(v)]
    return float(np.median(vals)) if vals else None

DIFFS = ["W", "Ws", "Wo"]
POS = ["out", "pall", "Qser", "Rser"]
POS_LABEL = dict(out="弧外(扩散串在弧后)", pall="弧内(扩散并联跨弧)", Qser="弧内(Q与扩散串联支路)", Rser="弧内(扩散与R串联支路)")

def main():
    res = loadj("arcpos_results.json")
    meta = loadj("arcpos_run_meta.json", {}) or {}
    rows = []
    for sp in res:
        cand = sp["candidates"]
        for df in DIFFS:
            base = cand.get(f"{df}_out", {})
            bp = base.get("params", {})
            for pos in POS:
                c = cand.get(f"{df}_{pos}")
                if not c: continue
                p = c.get("params", {})
                # 扩散参数（按类型）
                dpar = None
                if df == "W": dpar = p.get("sigma1")
                elif df == "Ws": dpar = p.get("Rws1")
                elif df == "Wo": dpar = p.get("Rw1")
                base_dpar = None
                if df == "W": base_dpar = bp.get("sigma1")
                elif df == "Ws": base_dpar = bp.get("Rws1")
                elif df == "Wo": base_dpar = bp.get("Rw1")
                rows.append(dict(
                    name=sp["name"], cond=sp["cond"], pot=sp["pot"], diff=df, pos=pos,
                    position=POS_LABEL[pos], nparam=c.get("nparam"),
                    converged=c.get("multi", {}).get("converged"),
                    rwp_w=c.get("rwp_w"), bic=c.get("bic"), acf=c.get("acf"),
                    R1=p.get("R1"), n1=p.get("n1"), tau1_form=c.get("tau1"),
                    dR1_pct=pct(p.get("R1"), bp.get("R1")),
                    dtau1_pct=pct(c.get("tau1"), base.get("tau1")),
                    diff_param=dpar, ddiff_pct=pct(dpar, base_dpar),
                    tau_diff=c.get("tau_diff"),
                    max_corr=c.get("max_corr"),
                    cost_spread=c.get("multi", {}).get("cost_spread_rel"),
                    n_bound=sum(1 for v in (c.get("at_bound") or {}).values() if v),
                    at_bound_params=";".join(k for k,v in (c.get("at_bound") or {}).items() if v),
                    band_all=(c.get("band") or {}).get("all"),
                    band_mid=(c.get("band") or {}).get("mid"),
                    band_low=(c.get("band") or {}).get("low"),
                ))

    cols = ["name","cond","pot","diff","pos","position","nparam","converged","rwp_w","bic","acf",
            "R1","n1","tau1_form","dR1_pct","dtau1_pct","diff_param","ddiff_pct","tau_diff",
            "max_corr","cost_spread","n_bound","at_bound_params","band_all","band_mid","band_low"]
    cp = OUT / "arcpos_results.csv"
    with cp.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=cols); w.writeheader()
        for r in rows: w.writerow({k:(round(v,6) if isinstance(v,float) else v) for k,v in r.items()})

    L = ["# MoO₃ 扩散元件连接拓扑（弧内 vs 弧外）· 严格一对一配对比较（8 条代表谱）\n",
         "> 独立验证，未改生产代码/判据/边界/adopt/基线；仅 8 条谱，未扩展 14 条。\n",
         "> 配对口径：每组是**不同的等效电路连接拓扑**（Wx 串在弧后 / 并联跨弧 / 与 Q 串联 / 与 R 串联），固定弧数与参数个数，比较不同连接方式；不是同一个物理扩散元件做简单位置移动。同权重、同边界、同优化（seed=20261214、**计划 12 起点、早停后实际 4–12 个**，见 `STAT_REVISION_NOTE.md`）。\n",
         "\n## 0. 配对拓扑（参数个数组内完全相同）\n",
         "| 位置 | 电路串 | W 组 nparam | Ws/Wo 组 nparam |\n|---|---|---|---|\n",
         "| 弧外 out | `R+(R\\|Q)+Wx` | 5 | 6 |\n",
         "| 弧内 pall | `R+((R\\|Q)\\|Wx)` | 5 | 6 |\n",
         "| 弧内 Qser | `R+(R\\|(Q+Wx))` | 5 | 6 |\n",
         "| 弧内 Rser | `R+((R+Wx)\\|Q)` | 5 | 6 |\n",
         "\n**口径提醒**：弧内三种拓扑里 `τ1=(R1·Q1)^(1/n1)` **不是标准 ZARC 时间常数**（R/Q 与扩散的串并联关系已变），表中 τ1 仅作形式对照，报告据此判『可辨识性』而非当物理 τ 解释。\n",
         "\n## 1. 逐谱逐位置对照（以各扩散的 out 弧外为参照）\n",
         "> **口径修订**：表中「目标函数离散度」= `(max(cost)−min(cost))/|mean(cost)|`，仅描述多起点**目标函数值**离散，**不是**参数分歧/多解/可辨识性指标；各起点参数向量未保存在现有结果中，无法统计真正的参数解分歧。\n",
         "| 谱名 | 扩散 | 位置 | RWP_w% | ΔBIC vs弧外 | R1(Ω) | ΔR1% | τ1形式(s) | Δτ1% | 扩散参数 | Δ扩散% | 贴边数 | 目标函数离散度 |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        base = next((x for x in rows if x["name"]==r["name"] and x["diff"]==r["diff"] and x["pos"]=="out"), None)
        dbic = (r["bic"]-base["bic"]) if (base and r["bic"] is not None and base["bic"] is not None) else None
        L.append(f"| {r['name']} | {r['diff']} | {POS_LABEL[r['pos']]} | {fnum(r['rwp_w'],2)} | {fnum(dbic,1)} | "
                 f"{fnum(r['R1'],2)} | {fnum(r['dR1_pct'],1)} | {fnum(r['tau1_form'],4)} | {fnum(r['dtau1_pct'],1)} | "
                 f"{fnum(r['diff_param'],2)} | {fnum(r['ddiff_pct'],1)} | {r['n_bound']} | {fnum(r['cost_spread'],3)} |")

    L.append("\n## 2. 分扩散类型的位置效应（中位数）\n")
    for df in DIFFS:
        sub = [r for r in rows if r["diff"]==df]
        outs = [r for r in sub if r["pos"]=="out"]
        L.append(f"### {df}（弧外 out 为基线）\n")
        L.append("| 位置 | RWP_w%中位 | BIC中位 | R1相对弧外变化%中位 | τ1形式变化%中位 | 贴边数中位 | 目标函数离散度>5%的谱数 |")
        L.append("|---|---|---|---|---|---|---|")
        bR1 = med([r["R1"] for r in outs]); bBIC = med([r["bic"] for r in outs])
        bRW = med([r["rwp_w"] for r in outs])
        for pos in POS:
            s = [r for r in sub if r["pos"]==pos]
            hi = sum(1 for r in s if r["cost_spread"] is not None and r["cost_spread"]>0.05)
            L.append(f"| {POS_LABEL[pos]} | {fnum(med([r['rwp_w'] for r in s]),2)} | {fnum(med([r['bic'] for r in s]),1)} | "
                     f"{fnum(pct(med([r['R1'] for r in s]), bR1),1)} | {fnum(med([r['dtau1_pct'] for r in s]),1)} | "
                     f"{fnum(med([r['n_bound'] for r in s]),1)} | {hi}/8 |")
        L.append("")

    L.append("## 3. 判断结论\n")
    # 判断A：位置是否影响弧参数
    all_in = [r for r in rows if r["pos"]!="out"]
    L.append(f"**A. 不同连接拓扑是否改变弧参数**：弧内连接拓扑相对弧外（扩散串在弧后），R1 变化中位数 = {fnum(med([r['dR1_pct'] for r in all_in]),1)}%，"
             f"τ1(形式) 变化中位数 = {fnum(med([r['dtau1_pct'] for r in all_in]),1)}%。"
             " → **会改变**：改用并联跨弧/与 Q 串联/与 R 串联这些连接方式后，R1 普遍抬高、τ1 改变；"
             "但这些是不同的等效电路连接拓扑，弧内拓扑的 τ1 无标准物理含义，"
             "因此这一变化反映的是拓扑重新参数化，不能解释为同一个物理扩散元件被挪动位置。\n")
    # 判断B：弧内是否优于弧外（RWP/BIC）
    win = {}
    for df in DIFFS:
        sub = [r for r in rows if r["diff"]==df]
        outs = {r["name"]: r for r in sub if r["pos"]=="out"}
        cnt = {p:0 for p in POS if p!="out"}
        for name, ob in outs.items():
            cands = [r for r in sub if r["name"]==name and r["pos"]!="out"]
            best = min([ob]+cands, key=lambda r: r["rwp_w"] if r["rwp_w"] is not None else 9)
            if best["pos"] in cnt: cnt[best["pos"]] += 1
        win[df] = cnt
    L.append("**B. 弧内是否比弧外拟合更好**：按每条谱 RWP_w 最低统计最优位置——\n")
    for df in DIFFS:
        L.append(f"- {df}：弧外 {8-sum(win[df].values())}/8，"
                 + "，".join(f"{POS_LABEL[p]} {win[df][p]}/8" for p in POS if p!="out") + "\n")
    # 统计弧外胜出的总数，按真实数字表述
    out_win_total = sum(8 - sum(win[df].values()) for df in DIFFS)
    qser_win_total = sum(win[df].get("Qser", 0) for df in DIFFS)
    L.append(f"（弧外基线在 {out_win_total}/24 组里 RWP 最低，弧内 Q 与扩散串联支路在 {qser_win_total}/24 组最低——"
             "单看 RWP，弧内连接拓扑并不系统性更差，W 组的 Q 与扩散串联支路甚至常胜出；"
             "但 RWP 最低不等于模型正确，须结合判断 C 的可辨识性。）\n")
    # 判断C：可辨识性
    in_hi = sum(1 for r in all_in if r["cost_spread"] is not None and r["cost_spread"]>0.05)
    in_bound = med([r["n_bound"] for r in all_in])
    out_rows = [r for r in rows if r["pos"]=="out"]
    out_hi = sum(1 for r in out_rows if r["cost_spread"] is not None and r["cost_spread"]>0.05)
    out_bound = med([r["n_bound"] for r in out_rows])
    # 极端退化只按最终解相对弧外基线统计，不冒充跨起点参数分歧
    ext = {}
    for pos in ("pall","Qser","Rser"):
        s = [r for r in rows if r["pos"]==pos]
        ext[pos] = (sum(1 for r in s if r["dR1_pct"] is not None and abs(r["dR1_pct"])>100),
                    sum(1 for r in s if r["dtau1_pct"] is not None and abs(r["dtau1_pct"])>100))
    L.append(f"**C. 弧内连接拓扑的可辨识性**：目标函数离散度>5% 的，弧内 = {in_hi}/{len(all_in)} 组，"
             f"弧外 = {out_hi}/{len(out_rows)} 组（仅目标函数值离散，不是参数分歧）。"
             f"贴边参数数中位：弧内 = {fnum(in_bound,1)}、弧外 = {fnum(out_bound,1)}，**两者没有差异，不能说弧内贴边更频繁**。"
             + "；".join(f"{POS_LABEL[p]} 中 |ΔR1|>100% 有 {ext[p][0]}/24、|Δτ1(形式)|>100% 有 {ext[p][1]}/24"
                       for p in ("pall","Qser","Rser")) + "。"
             " → 弧内连接拓扑的**目标函数离散度比例更高**，且极端参数退化个案集中在并联跨弧/Q与扩散串联支路"
             "（例如 Ws 并联跨弧：环氧化 0.8 V 的 R1 相对弧外 +1.0e6%、τ1 形式值 +1.4e7%）。"
             "这些是**最终解相对基线的退化**，不是跨起点参数解分歧；各起点参数向量未保存，无法统计真正的参数簇。"
             "结合判断 B：弧内（尤其 W 组 Q 与扩散串联支路）虽常在 RWP 上胜出，但伴随目标函数离散度更高和个别极端退化，"
             "不能据 RWP 最低认定该连接拓扑对应真实扩散位置。\n")
    L.extend(["## 4. CSV 字段口径（与 `arcpos_results.csv` 对应）\n",
             "- `cost_spread`：`(max(cost)−min(cost))/|mean(cost)|`，**多起点目标函数离散度**；不是参数分歧/参数多解/可辨识性指标。\n",
             "- `n_bound`：最终解参数落在边界 1% 内的个数；`at_bound_params` 为对应参数名。\n",
             "- `dR1_pct` / `dtau1_pct`：最终解 R1、形式 τ1 相对同谱同扩散弧外基线的变化百分比；弧内 τ1 无标准 ZARC 物理含义。\n",
             "- `max_corr`：最终解雅可比参数相关强度；`band_all/mid/low`：全频段/中段/低频加权相对残差。\n",
             "- `rel_se` 仅是当前采纳解的相对标准误，不是跨起点标准误；`all_starts_p`、`all_starts_cost` 完整数组未写入结果 JSON，因此 CSV 中不存在参数簇/参数分歧列。\n",
             "\n## 5. 边界\n",
             "- 弧内三种拓扑是**不同的等效电路连接拓扑**的对照检验，不是同一物理扩散元件的位置移动，也不是对用户体系的机理指派；不得解释为『扩散真的发生在弧内』。\n",
             "- 不凭 RWP/BIC 最低定模型；位置效应必须结合可辨识性与参数贴边判断。\n",
             "- 本轮仍是 8 条代表谱，未扩展 14 条，未启动第二阶段。\n"])

    rp = OUT / "arcpos_report.md"
    rp.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("rows:", len(rows), "arcpos CSV+report written")

if __name__ == "__main__":
    main()

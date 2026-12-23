# Stage D5 跟进：5 条 `indistinguishable` 候选的定向复核（2026-12-23）

- 性质：只读定向复核，不改生产判决、阈值与候选池；为 D6 之前的小验证。
- 触发：D5 Shadow 中 `indistinguishable`（生产 chosen 相对「严格更简可采纳候选」的 ΔBIC 在 (−6, 6) 内）共 5 条记录 / 5 条唯一谱，全部为生产 `B` 态。
- 方法：对 5 条重跑一次生产 `models=['AUTO']`，读取 chosen 与其 `best_simpler` 的 BIC、Rwp、残差自相关 acf、rel_se 最大值、多起点 frac_best、条件数及告警；脚本 `research/tools/staged_d5_indist_probe.py`，数据 `research/synth_bank/staged_d5_indist_probe.json`（5 条，5 workers，37.3 s）。

## 1. 总表

| 谱 | 态 | 生产 chosen (k) | 更简 rival (k) | ΔBIC(chosen−rival) | Rwp chosen / rival | ΔRwp% | acf chosen / rival | rel_se_max chosen / rival | frac_best chosen / rival | D5 Shadow |
|---|---|---|---|---|---|---|---|---|---|---|
| S128_p3branch_v7 | B | P-arcLpar (6) | P-arcRL1 (5) | -1.943 | 1.3664 / 1.4047 | -2.727 | 0.3169 / 0.2797 | 0.4906 / 0.0453 | 1.0 / 1.0 | P-arcRL1 |
| S131_pads_v0 | B | P-arcLpar (6) | V-K1-ZARC-W (5) | -5.878 | 0.7438 / 0.7919 | -6.074 | 0.4675 / 0.3971 | 0.2622 / 0.1635 | 0.25 / 1.0 | P-arcLpar |
| G09_p41 | B | P-arcRL-mix (9) | P-2arc-LR (9) | -2.334 | 0.3698 / 0.3734 | -0.964 | 0.3651 / 0.3615 | 0.0736 / 0.1219 | 0.25 / 0.75 | P-2arc-LR |
| G14_p28_3 | B | P-arcRL-mix (9) | P-3branch (9) | -0.362 | 0.3998 / 0.4004 | -0.15 | 0.2353 / 0.2343 | 0.1674 / 0.1654 | 0.25 / 0.25 | P-3branch |
| G15_p06 | B | N-nested2-R (7) | N-nested1-Ws (6) | 4.329 | 0.4712 / 0.4721 | -0.191 | 0.3497 / 0.351 | 0.3166 / 0.1719 | 0.75 / 0.75 | N-nested1-Ws |

> 注：ΔBIC = BIC(chosen) − BIC(rival)，负值表示 chosen 更优；ΔRwp% = chosen/rival − 1，负值表示 chosen Rwp 更低；frac_best 为多起点最优解占比（1.0 表示所有起点收敛到同一解）。

## 2. 逐条观察

- **S128_p3branch_v7**（P-arcLpar vs P-arcRL1）：chosen 多 1 个参数（6 vs 5）且 BIC 只优 1.94（在 6 内），Rwp 低 2.73%；代价是 `R2` 标准误 ±49%（rel_se 0.491）、条件数 461，而 rival 5 参、rel_se 4.5%、条件数 47、acf 更低（0.280 vs 0.317）。**Shadow 严格降维到 P-arcRL1**：更稳更简，Rwp/BIC 仅略退；符合「新增结构证据不足」的边界画像。
- **S131_pads_v0**（P-arcLpar vs V-K1-ZARC-W）：chosen BIC 优 5.88（紧贴 6 门槛）、Rwp 低 6.07%，但多起点一致率仅 25%、`R2` 标准误 ±26%、acf 0.468（rival 0.397，残差形状更差）。补充：该谱可采纳 BIC 最优实为 `N-nested1-Ws`（−836.92，比 chosen 低 2.73），与 chosen 同在 tie（2 个）内；但简约键把「无扩散」排在「Ws 扩散」之前，Shadow 最终仍选 P-arcLpar。本条是**阈值敏感样本**（ΔBIC=−5.88，距 −6 仅 0.12）。
- **G09_p41**（P-arcRL-mix vs P-2arc-LR）：chosen BIC 优 2.33、Rwp 低 0.96%，acf 几乎相同（0.365 vs 0.362）；但 chosen 多起点一致率 25%，rival 75%。同参数（9）同负载，Shadow 视为同级换族。
- **G14_p28_3**（P-arcRL-mix vs P-3branch）：chosen BIC 优 0.36、Rwp 低 0.15%，两者几乎等价；chosen 多起点 25% 且 rival 也有 25% 与强相关告警（R3↔R2 ρ=0.9996）。同级竞争，无胜者。
- **G15_p06**（N-nested2-R vs N-nested1-Ws）：**唯一 rival 在 BIC 上反而更好**（低 4.33）且少 1 参（6 vs 7）、Rwp 仅高 0.19%、acf 相同、rel_se 17% vs 32%；但生产 `_simp` 的字典序里「有无 diffusion 字段」排在参数量/BIC 之前（`N-nested2-R` 的 `diffusion=None` 被当作「更简」），于是选了 7 参的 N-nested2-R。**Shadow 严格降维到 N-nested1-Ws**。这是 `_simp` 启发式与 BIC/可辨识性不一致的一个具体样本。

## 3. 结论与边界

1. 5 条全部为生产 `B` 态、生产判决不变；其中 **2 条严格降维**（S128、G15）与 D5 主报告一致，**3 条为同复杂度竞争/换族**（S131、G09、G14）。
2. 这 5 条不是「模型选错」的证据，而是「复杂度证据与可辨识性/稳定性证据不一致」的观察点：S128（SE 49%）、G15（BIC 反被 rival 超越）、S131（多起点 25% + acf 差 + 阈值敏感）、G09/G14（多起点一致率 25% vs 75%，BIC 差 < 2.4）。
3. 若未来把「新增结构准入」从 Shadow 升为规则，至少需补两条证据门槛：**多起点一致率/frac_best** 与 **残差 acf 改善**；仅看 ΔBIC<6 或 `_simp` 字典序会在 G15 这类样本上给出与 BIC 相反的偏好。本轮**不修改生产**。
4. 阈值敏感性：S131 的 ΔBIC=−5.878 紧贴 6；用严格阈值（如 4 或 2）会改变分类，结论应随门槛声明使用，不能把 5 条当作稳定类别。
5. 与 D4 的关系：这 5 条均为合成/缺口谱；真实 22 / MoO3 14 的 `indistinguishable` 为 0，但真实谱的窗口/可辨识性问题（D4）仍需独立处理，复杂度层不能替代。

## 4. 复现

```bash
python research/tools/staged_d5_indist_probe.py --workers 5
```


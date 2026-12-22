# 逐谱回归数据分析（第二组）

本文件回答两类问题：

1. 四条被点名的合成谱 `S066 / S118 / S137 / S024` 在 P9 下为什么变了（或没变）；
2. 真实 22 条谱的模型迁移情况（判决是否漂移、花了多少算力）。

配套数据：同目录 `route_auto_synth140_p9.json`、`route_auto_real22_p9.json`、`route_auto_synth140.json`、`route_auto_real22.json`，以及 `delivery_metrics.json`。

## 1. 四条点名合成谱

| 谱 | 脚本内标签 | 基线 chosen/state/rwp | P9 chosen/state/rwp | P9 首轮 state/rwp | P9 decide_why | 变化原因 |
|---|---|---|---|---|---|---|
| S066 | S066_arcRL_v5 | N-nested2-R / A / 1.4508 | N-nested2-R / A / 1.4508 | A / 1.5637 | rwp | 扩池但未早停（比值 1.635 > 1.50），见 §1.5 |
| S118 | S118_p40_v7 | P-arcRL-mix / A / 0.4212 | V-K2-ZARC / A / 0.5792 | A / 0.5792 | stop | 见 §1.1 |
| S137 | S137_pads_v6 | V-K1-ZARC-W / B / 0.8705 | V-K1-ZARC / A / 0.9272 | A / 0.9272 | stop | 见 §1.1 |
| S024 | S024_K3_v3 | N-nested2-R / A / 1.4181 | V-K2-ZARC / A / 1.4909 | A / 1.4909 | stop | 见 §1.1 |

### 1.1 S118_p40_v7

- 基线：`P-arcRL-mix` A **0.4212**，扩池（首轮 rwp 超 `0.95·noise` → 旧乘子）。
- P9：`V-K2-ZARC` A **0.5792**，首轮 `V-K2-ZARC` 已 A 且 `0.5792 ≤ 1.40×0.425=0.595`，判 `stop`，不扩池。
- 噪声：`noise_est_local`=0.425，旧 `noise_d2`=0.581；阈值 `max(1.40·0.425, 0.5)=0.595`。
- 残差结构：acf 0.328 / bmr_loc 1.65 / trend 0.278 / run 0.115 / maxpt 1.197 → `veto=[]`（不触发否决）。
- 判决与基线不同（`P-arcRL-mix` → `V-K2-ZARC`），状态 A→A；`rwp` 0.5792 ≤ 0.609（1.50 校准线）。这是 **K_MULT 0.95→1.40 的直接结果**，在后续 1.50/0.65/2.5/0.30/0.28 校准之前就已存在，**不是新校准引入**。
- oracle 最优为 `P-ads` B，但该模型不在首轮池、P9 判 stop 未看到；这属于 §1.3 列的“早收敛/漏检”风险，验收已接受为容差内。

### 1.2 S137_pads_v6

- 基线：`V-K1-ZARC-W` B **0.8705**，扩池。
- P9：`V-K1-ZARC` A **0.9272**，首轮 `V-K1-ZARC` A 且 `0.9272 ≤ 1.40×0.771=1.079`，判 `stop`；残差 acf 0.527 / bmr 1.4 / trend 0.157 / run 0.082 → `veto=[]`。
- 判决不同（`V-K1-ZARC` vs `V-K1-ZARC-W`），状态 A vs B（**A 优于 B，不是降级**）；`0.9272 ≤ 0.9705`（1.50 线）。同样由 K_MULT 0.95→1.40 导致。oracle 最优 `V-K1-ZARC-W` A（在池内但 P9 未扩到）。

### 1.3 S024_K3_v3

- 基线：`N-nested2-R` A **1.4181**，扩池。
- P9：`V-K2-ZARC` A **1.4909**，`1.4909 ≤ 1.40×1.546=2.164`，判 `stop`；acf 0.313 / bmr 0.99（<floor 1.0，形状不否决）/ trend 0.12 / run 0.066 → `veto=[]`。
- 判决不同（`V-K2-ZARC` vs `N-nested2-R`），状态 A vs A；`1.4909 ≤ 1.559`（1.50 线）。同样由 K_MULT 0.95→1.40 导致。oracle `P-arcRL` B。

**三者共同点**：都是“首轮 V-K1/K2-ZARC 已 A 且 rwp 在 `1.40·noise` 内 → stop”；旧 `fingerprint_v3` 乘子 0.95 会扩池，P9 的 1.40 不扩。这是 `K_MULT 0.95→1.40` 的直接结果，**不是 1.50/0.65/2.5/0.30/0.28 等后续校准引入**。三条都满足 `rwp ≤ 1.50·noise`，即就算把 K_MULT 调回 1.50 也仍然不会扩池。

### 1.5 S066_arcRL_v5（全量明细见 04_supplementary/S066_batch1_batch2_detail.md）

- 基线：`N-nested2-R` A rwp=1.4508，扩池到 23，noise_d2=1.4100。
- P9：首轮池 `V-K1/K2/K3-ZARC` → `V-K2-ZARC` A 1.5637；`noise_est_local`=0.876，阈 `1.40·0.876=1.226`（且 >0.5），`need_escalate`=`rwp` → 扩池 23（16+7）。
- 批一：`P-3branch` B **1.4326**；`early_stop_check`=False（`Rwp 1.433% > 1.314%`，即 `1.50·noise=1.314`）。续跑批二 7 个。
- 批二 `N-nested2-R` A 1.4508 取代批一 `P-3branch` B 1.4326 成为最终 chosen（状态优先）；`equiv=[]`；早停未触发（`1.433 > 1.50·0.876=1.314`）。
- 与基线差：chosen `N-nested2-R` → `N-nested2-R`、rwp 1.4508 → 1.4508；基线是否早停：P9 早停=False。

## 2. 真实 22 条：模型迁移

详见 `04_supplementary/real22_model_selection_changes.md`（逐谱大表 + `decide_why`/批一/批二/耗时）。要点：

- **判决 22/22 与基线一致，状态 22/22 一致**；`Δrwp` 最大 0.0000；`early_stop=0`。
- 全部 22 条首轮 `decide_why` 为 `hard`(10) 或 `rwp`(12)，**都扩池**（基线也 22/22 扩池）。
- 状态分布 P9={"C": 10, "A": 8, "B": 4}，基线={"C": 10, "A": 8, "B": 4}。
- 算力：`actual_fits` 合计 520，`reuse_hits` 372，`cache_hits` 0；`selected_from` first 13 / batch1 8 / batch2 1。
- **真实谱不省时**：Σ 耗时 P9 1026.2 s、旧基线文件 897.5 s、同日回滚 A/B 1051.3 s。同日可比口径（P9 vs 回滚）为 -2.4%；旧基线文件是不同日期跑的，受机器负载影响不可直接比。原因：真实谱 22/22 全部扩池且 0 早停，P9 只是把 23 个模型拆成 16+7 两批跑，没有省下模型数。
- `2EMC1-*` 9 条 `auto_L` 追加 `-L`，`MoO3-*` 13 条不追加（判据 1+2 规则）。
- 回滚 A/B（`BMDRT_ROUTE_P9=0`）与 P9 同判 22/22，证明回滚开关可用。

## 3. 关联结论

- 140 合成：`actual 1498 / reuse 500 / skipped 99 / final_slots 1597 / 早停 51 of 72 扩池`；判决 vs 基线差异的全部明细见 `route_auto_synth140_p9.json` 与 `delivery_metrics.json`。
- 早停 51 条反事实重放（只换早停一个变量、补跑批二）：`chosen 变化 2 条（S097_p03_v6、S108_p39_v7）`、`state 变化 1 条（S097）`、`rwp 增益>5% 0 条`、`>10% 0 条`。
- 0 条早停样本在批二里存在更优的`可采纳`候选（逐条 `batch2` 列表已写 `p9_early_stop_verify.json`）；早停未漏掉任何 >5% 的改进。

_数据全部来自 `research/synth_bank/*.json`；本文件由 `research/tools/p9_delivery_docs.py` 生成。_

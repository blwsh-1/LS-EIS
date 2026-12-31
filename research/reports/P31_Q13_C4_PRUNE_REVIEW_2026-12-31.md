# Q13：C4 共线剪枝回看（2026-12-31）

## 1. 结论

- **C4 在 42 条谱上剪掉 957 个候选（22.8 条/谱），用「C4 关闭」的理想 oracle 逐条核对：其中 29 个本来可采纳（无硬门），但真正会改变结论的只有 1 条**——real22 `state_IV_35C02` 的 `X-RSER-K3-ZARC-W`：ΔBIC = −26.1（−920.60 → **−946.71**），状态仍为 C。
- 阈值 0.995 的边缘带并不普遍过严：转「0.9995」只释放 173 个候选（0.36/谱落在 sched 的 L1 池里），其中 9 个可采纳，仍只有上述 1 个改变结论。阈值改 0.999 反而救不了它（0.9991 ≥ 0.999），只释放出 7 个可采纳但都不更优的候选。
- **发现一处真实语义缺陷**：旧条件 `kk >= 2` 会把**同 K 或更低 K** 的模型一起剪掉（957 条里 53 条），例如 `V-K2-ZARC`（同 K 共线）剪掉同批的 `V-K2-ZARC-L`（电感变体），以及排在 ZARC 之后、`K=2` 但被 `K4` 触发的 `V-K2-RC`。42 条都不含电感，所以此前没暴露；对含 L 的谱存在误杀风险。
- **建议**：`PRUNE_CORR` 默认 0.995 → **0.9995**，并把剪枝条件修正为**严格更高 K（`kk > 触发 K`）**。实测 42 条：结论只有 `state_IV` 一条变好（ΔBIC −26.1，状态 C 不变），41 条逐位不变，共同模型拟合 0 差异；代价是 **+27 次拟合 / 42 条**（23 条谱各 +1～2 次），L1 耗时 **+1.1～1.8 s/谱**（+2.8%～6.8%）。
- 当前**尚未落默认**：代码只加了实验开关 `BMDRT_PRUNE_CORR` / `BMDRT_PRUNE_STRICT`（默认行为与旧版逐位一致），等确认后再改默认常量。

## 2. 现状 C4 规则（`app/panel/fit_pipeline.py`）

- 同一「扩散档」内，某个 `kk >= 2` 模型 `max_corr >= PRUNE_CORR(=0.995)` → 记 `skip_after[档] = (触发K, corr, 模型)`；
- 之后同档、`kk >= 2` 的模型被标 `skipped`（`skip_reason = 'C4 剪枝：<触发者> 的 max_corr=…≥… 已共线，Kx 不再单独拟合'`）；
- 分组键：X 族为 `(topology, diffusion)`；其余为全局 `diffusion` 字符串（`None / W / Wo / Ws / Winf …`，**不含拓扑和 L 标记**）；
- 触发条件是 `np.isfinite(mc) and mc >= PRUNE_CORR`，**不要求** `kk > 触发K`（消费侧只判 `kk >= 2`）。

## 3. 离线复核（三表基线，`research/tools/c4_prune_review.py`）

数据：`sched_eval_{moo3,real22,stress}.json`（R1 默认，C4 0.995）；理想对照取同表 `oracle`（C4 关、前瞻关），「policy 最优」取 `oracle_policy.best_admissible`。结果落 `research/synth_bank/c4_prune_review.json`。

| 数据集 | C4 剪枝数 | 其中 ideal 可采纳 | 可采纳里优于 policy 最优 | 非单调（被剪 K ≤ 触发 K） |
|---|---:|---:|---:|---:|
| moo3 (14) | 332 | 14 | 0 | 15 |
| real22 (22) | 483 | 13 | **1** | 30 |
| stress (6) | 142 | 2 | 0 | 8 |
| 合计 | **957** | **29** | **1** | **53** |

`max_corr` 分布（触发值）：`≥0.9999` 714（74.6%）、`[0.9995,0.9999)` 37、`[0.999,0.9995)` 19、`[0.995,0.999)` 154、`>1` 25（数值非物理，见 §6）。被剪族只有 V（355）与 X（602），无跨族触发。

**唯一损失**：`state_IV_35C02` 的 `X-RSER-K3-ZARC-W`——触发者 `X-RSER-K2-ZARC-W` 的 `max_corr=0.9991`（触发模型自身硬门失败：R2 标准误 ±2467%）；K3 在 ideal 中通过全部门（BIC −946.71、rwp_w 2.198），是 42 条里唯一被 C4 剪掉却更优的候选。

**语义缺陷示例（53 条非单调）**：

- `MoO3-OER-*` 等 14 条：`V-K2-ZARC`/`V-K2-ZARC-L` 触发后，排在序列末尾的 `V-K2-RC`（K=2）被剪；若触发者是 `V-K4-ZARC-L`，`K2-RC` 也被剪（`2 <= 4`）；
- real22 多条：`V-K2-ZARC` 触发后同 K 的 `V-K2-ZARC-L` 被剪、`V-K3-ZARC` 触发后 `V-K3-ZARC-L` 被剪；
- 以上在无 L 的 42 条上不产生误杀（这些模型即便放开也不更优）；但含感抗的谱上，`K2/K3 + L` 正是应被比较的候选，当前会先被剪掉。

## 4. 候选规则反事实（按 sched 实际 L1 池静态计数）

| 规则 | 池内释放数（42 条） | 释放中 ideal 可采纳 | 更优 |
|---|---:|---:|---:|
| 基线（0.995，`kk>=2`） | — | — | — |
| 仅阈值 → 0.999 | 7 | 7 | 0 |
| 仅阈值 → 0.9995 | 15 | 6 | 1（state_IV） |
| 仅 strict（0.995 + `kk>tK`） | 28 | 15 | 0 |
| **0.9995 + strict** | **38** | 16 | 1（state_IV） |

阈值 0.999 不合适：救不了 `0.9991` 的 state_IV，只多跑模型。0.9995 与 0.9999 在池内释放数相同的 15 个；取 0.9995。

## 5. 实测（42 条 sched + oracle_policy 重跑）

**实现**（默认不变，供实验）：
- `fit_pipeline._prune_corr()`：env `BMDRT_PRUNE_CORR` 覆盖 `PRUNE_CORR`（非法值/≤0 回默认）；
- `fit_pipeline._prune_strict()`：env `BMDRT_PRUNE_STRICT=1/true/yes/on` 时剪枝条件改为 `kk > 触发K`；
- `fit_pipeline._c4_skip_hit(kk, pkey, skip_after, strict)`：统一判定（默认仍 `kk>=2`）；`skip_reason` 里的阈值也随之改用生效值。
- 新增 `tests/test_c4_prune.py`（2 项）：env 解析/非法值、`_c4_skip_hit` 语义，以及桩端到端（0.9991 在默认下剪 K3、0.9995 下不剪；同 K `-L` 在 strict 下不被剪）。

**运行**：`sched` 与 `oracle_policy` 各自在 `BMDRT_PRUNE_CORR=0.9995 BMDRT_PRUNE_STRICT=1` 下重跑 42 条（表 `sched_eval_{moo3,real22,stress}_q13.json`，缓存开；无缓存计时表 `*_q13_uncached.json`；仅阈值变体 `*_q13a_uncached.json`）。

| 指标 | 基线（三表） | Q13（0.9995+strict） |
|---|---|---|
| 改判的 chosen | — | **1 条**：`state_IV_35C02` V-K2-ZARC-Wo −920.60 → **X-RSER-K3-ZARC-W −946.71**（state 均 C） |
| 其余 41 条 chosen/BIC/state | — | 逐位不变 |
| 共同模型拟合（bic/rwp/passed） | — | 0 差异（逐位一致） |
| 额外拟合 | — | **27 次 / 23 条谱**（仅阈值独立 +9 次 / 7 条）：`V-K3-ZARC-L` 10、`V-K2-RC` 6、`V-K2-ZARC-L` 6、X-K3/K4 4、`V-K3-ZARC` 1、`V-K4-ZARC-L` 1 |
| 质量门槛 | silent 0/0/0；recall 1.0/1.0/1.0；regret max 4.36/5.93/0.61；带内误杀 0/1/0 | **完全相同**（oracle_policy 也按新规则重跑；real22 的 `state_IV` policy best 同步变为 −946.71，`family_bias` V/X 微调 1.01/0.99） |
| 截断 | 0 | 0 |

**耗时（无缓存公平表，6 并发）**：

| | A moo3 基线 | 仅阈值 | 合并 | B real22 基线 | 仅阈值 | 合并 | D stress 基线 | 仅阈值 | 合并 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 均值 wall s | 55.7 | 57.7 | 57.7 | 46.8 | 48.1 | 49.1 | 59.4 | 62.3 | 64.1 |
| 对 prod 比 | 1.08× | 1.11× | 1.11× | 0.87× | 0.89× | 0.91× | 1.00× | 1.04× | 1.07× |
| L1 均值 s | 33.56 | 35.21 | 35.18 | 26.79 | 27.62 | 28.61 | 38.20 | 39.62 | 39.29 |
| L1 增量 | — | +1.65 | +1.62 | — | +0.83 | +1.82 | — | +1.42 | +1.09 |
| 实际拟合均值 | 20.1 | 20.2 | 20.5 | 20.6 | 20.8 | 21.3 | 20.2 | 20.3 | 21.0 |
| per-tag 中位 / p90 | 1.00 / 1.58 | 1.02 / 1.64 | 1.01 / 1.68 | 0.94 / 1.28 | 0.94 / 1.34 | 0.96 / 1.34 | 0.93 / 1.61 | 1.00 / 1.57 | 1.10 / 1.55 |

读法：A/D 的总 wall 抬升（+2.0/+4.7 s）里，相当一部分来自 **L0 波动**（L0 代码未改，同批次均值 A 22.1→22.5、B 20.0→20.5、D 21.2→24.8 s）；真正的代价看 L1 增量：合并 +1.1～1.8 s/谱，占 L1 的 2.9%～6.8%，绝对 +2%～4% 总分；仅阈值 +0.8～1.7 s/谱。严格按 R1 闸（≤1.1× 且绝对 ≤60 s）时：合并 A 1.11× 贴线、D 64.1 s 超 60（但同批 L0 偏高 3.6 s，仅阈值 D 62.3 s 也超）；B 稳定在 0.9×。属测量噪声可覆盖的量级，需在同机复测确认。

## 6. 附带发现（未改）

- `_diag_from_p` 的 `max_corr` 来自 `|R - I|`，当协方差出现负方差/非 PSD（数值病态）时 `|R|` 会 >1：957 条触发里有 25 条 `>1`（state_IV 的 K3 自己就是 2.176，告警里显示 `ρ=2.1763`）。这些确实是病态解，C4 剪掉它们合理；但显示上 `ρ>1` 不物理，后续可在诊断层把 `corr_top`/`max_corr` 截断到 `[0, 1]`（只影响告警文本与阈值比较，不影响判决）。
- `oracle_policy` 的口径随 C4 规则变化（它保留了 C4）；改默认时 `oracle_policy` 的 42 条也要同批重跑，否则 recall 会把「新放行但旧参考没有」的模型判成漏选（本次已重跑；未重跑时 real22 recall 会显示 0.95，重跑后 1.0）。

## 7. 文件与复现

| 文件 | 改动 / 用途 |
|---|---|
| `app/panel/fit_pipeline.py` | `_prune_corr()`/`_prune_strict()`/`_c4_skip_hit()`；消费侧与触发侧改用 `_prune_corr()`；默认 `PRUNE_CORR=0.995`、`kk>=2`（与旧版逐位一致） |
| `tests/test_c4_prune.py`（新，2 项） | env 解析 + 语义 + 桩端到端 |
| `tests/run_all.py` | 注册 `test_c4_prune.py` |
| `research/tools/c4_prune_review.py`（新） | 离线复核 957 条 C4 剪枝 + ideal 对照 + 规则释放计数 |
| `research/synth_bank/c4_prune_review.json` | 复核明细 |
| `research/synth_bank/sched_eval_{ds}_q13.json` | 0.9995+strict 的 sched + oracle_policy（42 条，缓存开） |
| `research/synth_bank/sched_eval_{ds}_q13_uncached.json` | 0.9995+strict 无缓存计时（42 条） |
| `research/synth_bank/sched_eval_{ds}_q13a_uncached.json` | 仅阈值 0.9995 无缓存计时（42 条） |
| `research/reports/P31_Q13_C4_PRUNE_REVIEW_2026-12-31.md` | 本报告 |

复现：

```
# 复核（只读三表基线）
runtime\\python.exe research\\tools\\c4_prune_review.py --json research\\synth_bank\\c4_prune_review.json

# 合并变体的 sched / oracle_policy（缓存开）
set BMDRT_SEED_MODE=model& set BMDRT_PRUNE_CORR=0.9995& set BMDRT_PRUNE_STRICT=1
runtime\\python.exe research\\tools\\sched_eval.py --dataset real22 --tasks sched --resume --out research\\synth_bank\\sched_eval_real22_q13.json
runtime\\python.exe research\\tools\\sched_eval.py --dataset real22 --tasks oracle_policy --resume --out research\\synth_bank\\sched_eval_real22_q13.json

# 无缓存计时（设 BMDRT_FIT_CACHE_DIR='' 并去掉 --resume）
```

测试：`runtime/python.exe tests/run_all.py`（core）＝ **191 通过，0 失败**（136.9 s，新增 2 项 C4 测试）。

## 8. 待拍板

1. 是否把 `PRUNE_CORR` 默认改为 0.9995 并把条件钉成 `kk > 触发K`（同时删掉/翻转 `BMDRT_PRUNE_STRICT` 默认）；
2. 若落默认，是否把 `BMDRT_PRUNE_CORR`/`BMDRT_PRUNE_STRICT` 保留为回滚开关（`BMDRT_PRUNE_CORR=0.995 BMDRT_PRUNE_STRICT=0` 即回到旧口径）；
3. 落默认后需重跑：三张主表 `sched_eval_*`（含 oracle_policy）并更新报告/规格门槛记录；`state_IV` 的 sched chosen 会从 V-K2-ZARC-Wo 变为 X-RSER-K3-ZARC-W。

## 9. 留出探针：合成谱 + 标准库真实谱（2026-12-31 晚）

按用户要求只挑一部分：`research/tools/c4_holdout_probe.py`，生产入口 `fit_spectrum(models=['AUTO'], auto=True)`（seed=model，无缓存），base（默认 0.995 + `kk>=2`）vs q13（0.9995 + strict）。

**选取（19 条）**：

- 合成 9 条（`synth_140_20261220.jsonl`）：`S051_K1L_v0`、`S053_K1L_v2`（串联 L）；`S061_arcRL_v0`、`S063_arcRL_v2`（弧内感性）；`S072_arc3RL_v1`（三弧感性）；`S012_K2_v1`、`S023_K3_v2`；`S103_p39_v2`（并联 RL）；`S084_nested1_v3`（嵌套）。
- 真实 10 条（`research/real_eis/standard`，5 个来源，均不在 22 条调参子集）：LCO 4 条（`state_I_25C01__first`、`state_III_25C02__last`、`state_IV_45C01__last`、`state_V_25C02__first`）；21700 3 条（`ID05`/`ID28`/`ID47`）；EDLC 1 条（`...pot_1V50...964`）；RECIRCULATE 1 条（`cell_01_cycle_370`）；生物阻抗 1 条（`ID0500`）。

**结果（`research/synth_bank/c4_holdout_probe.json`）**：

- 19/19 成功；**chosen / BIC / state 全部相同**（19 条 `bic_delta=0`），0 回归。
- q13 多拟合 5 个模型，**全是 `-L` 变体**（strict 释放的同 K L 变体）：
  - `V-K3-ZARC-L` ×3（21700 `ID05`/`ID28`/`ID47`，base 各 C4 剪 1 个）；
  - `V-K2-ZARC-L` ×2（`RECIRCULATE cell_01_cycle_370`、合成 `S051_K1L_v0`）。
  - 这些放开后都没改变结论（ID05 的 V-K3-ZARC-L 拟合后仍选 V-K1-ZARC-L）。
- 耗时均值 37.9 → 38.0 s/谱（+0.1 s）；补充：这 19 条的 AUTO 生产池里没有出现阈值 0.9995 的释放（没有 C4 触发值落在边缘带），即本探针验证的是 strict 的修复安全性。
- 合成真值回收（base 与 q13 相同）：K1L → V-K1-ZARC-L（A）；K2 → V-K2-ZARC（A）；K3 → V-K3-ZARC（A）；arcRL → P-arcRL（A）；arc3RL → P-3arcRL（A）；p39 → P-arcLpar（A）；nested1 → P-arcRL1（B）。

## 10. 最终判断（2026-12-31）

综合 42 条调度评估 + 19 条留出探针，**建议把两项都落默认**（保留 `BMDRT_PRUNE_CORR` / `BMDRT_PRUNE_STRICT` 作回滚）：

1. 剪枝条件从 `kk >= 2` 改为 **`kk > 触发K`**（strict）：修掉真实语义缺陷（同 K 的 `-L` 变体、排后面的低 K `RC` 被误剪）；留出探针里只多拟合 5 个 L 变体、0 改判、+0.1 s/谱，sched 评估 +0.7 次拟合/谱、L1 +1.1～1.8 s/谱。
2. `PRUNE_CORR` 0.995 → **0.9995**：42 条里唯一改判是 `state_IV` 的 chosen 从 −920.60 改善到 **−946.71**（state 仍 C），19 条留出无回归；0.999 无效（救不了 0.9991 的那条）。

代价检查：sched 无缓存总 wall 比 A 1.08→1.11×（超 1.1 线 0.01）、D 1.00→1.07×（64.1 s，超 60 s 主要来自 L0 同批波动 +3.6 s；B 0.87→0.91× 稳定）；L1 净增 +1.1～1.8 s/谱。若坚持 R1 时间闸不放松，可先落 strict（几乎零成本），把 0.9995 单独再议；否则建议一起落并同机复测时间。

# P37：Q14 C4 同机 3 轮配对复测（2027-01-01）

## 1. 方法

- 同机、同 workers=6、同缓存状态（`BMDRT_FIT_CACHE_DIR=''` 无磁盘缓存，逐任务 `fit_cache.reset()`）、
  `BMDRT_SEED_MODE=model`，`sched_eval.py --tasks prod,sched`（现行默认：C4 0.9995 + strict；
  sched = L0 全库 76 模型 → L1 晋级池）。
- 3 轮顺序执行 × 3 数据集（moo3 14 / real22 22 / stress 6 = 42 条），
  19:32 开始、共 44m21s；每轮独立输出 `sched_eval_{ds}_round{r}.json`。
- 汇总脚本 `research/tools/c4_timing_retest.py` → `research/synth_bank/c4_timing_retest_summary.json`。
- 时间闸口径（R1 规格）：**sched/prod 均值比 ≤1.1× 且 sched 均值 ≤60 s**。

## 2. 结果（3 轮）

| 数据集 | 轮次 prod 均值 s | 轮次 sched 均值 s | 轮次比值（均值比） | 3 轮中位 prod / sched | 中位比值 | 比值闸 ≤1.1 | 绝对闸 ≤60 s |
|---|---|---|---:|---:|---:|---|---|
| moo3 (A) | 50.4 / 48.9 / 50.0 | 54.2 / 54.7 / 56.4 | 1.076 / 1.120 / 1.127 | 50.0 / 54.7 | **1.120** | ❌（稳复现） | ✅（54.7） |
| real22 (B) | 48.4 / 50.6 / 50.4 | 45.5 / 48.1 / 47.9 | 0.941 / 0.951 / 0.950 | 50.4 / 47.9 | **0.950** | ✅ | ✅（47.9） |
| stress (D) | 61.1 / 61.1 / 60.8 | 58.6 / 61.1 / 60.7 | 0.959 / 1.001 / 1.000 | 61.1 / 60.7 | **1.000** | ✅ | ❌（60.7，超 0.7 s；prod 自身 61.1 也 >60） |

- 与 12-31 单轮基线完全一致（A 1.125、B 0.945、D 0.993），**3 轮离散很小（±0.03）**：
  **更正 P32 的「贴线属单次噪声」判断——A 的 1.12× 是稳定可复现的**；D 的 60.7 s 也稳定（且 prod 基线本身 61.1 s）。
- 逐谱配对比值（3 轮平均）：moo3 中位 **0.985**、p90 1.807；real22 中位 0.929、p90 1.319；
  stress 中位 0.914、p90 1.441。→ **多数谱 sched 不慢于 prod，A 的均值超标由 3 条离群谱贡献**。
- chosen 每轮一致：moo3 8/14、real22 14/22、stress 5/6（3 轮相同，确定性）。

## 3. 离群谱归因（moo3 3 条 >1.7×）

| 谱 | prod（chosen/state/bic, wall） | sched（L0+L1, total, chosen/state/bic） | 说明 |
|---|---|---|---|
| MoO3-OER-1.1V | P-3branch / C / −1095.50, 52.2 s（25 fits） | L0 23.6 + L1 87.0 = 110.6 s（L1 21 模型实跑 20） | sched 选 `X-QSER-K2-ZARC-Ws` **B / −1337.24**，**−241.7 BIC、C→B**（即 Q2 审计同一条干净胜出） |
| MoO3-环氧化-1.2V | P-3branch / B / −1115.14, 27.3 s | L0 23.3 + L1 23.9 = 47.3 s（21 实跑 21） | sched 选 `X-QSER-K2-ZARC-Ws` **B / −1121.80**，−6.7 BIC（同状态） |
| MoO3-环氧化-0.7V | X-QSER-K1-ZARC-W / C / −823.12, 45.7 s | L0 18.6 + L1 66.6 = 85.3 s（20 实跑 20） | 两路 chosen/BIC 逐位相同，**纯开销 +40 s** |

结论：3 条离群中 2 条是 sched 多跑 L1（池外 `X-QSER-K2-ZARC-Ws` 等）换到真实质量提升，
1 条是纯开销。**A 的 12% 超时不是 C4 剪枝变慢的代价，而是调度路线 L1 池更大、在少数谱上多评了池外模型。**

## 4. 裁决建议

- **严格按闸**：A 比值（1.12）不过；D 绝对值（60.7）不过（prod 自身 61.1 也过不了 60 s 线）；B 双过。
- **但只要 A 的 2 条离群同时是质量改善（C→B、−241.7 BIC），把 A 的均值超标当回退会误判**；
  C4 新默认本身的质量面（42 条主表 42/42 chosen/BIC 不变、唯一 state_IV −26.1 BIC）与 B 无回退是明确的。
- 建议：**保留 C4 0.9995 + strict 为默认，记录时间闸豁免**（A 1.12× 由 sched 侧离群谱解释、D 60.7 s 源于 prod 基线 61.1 s），
  若必须严格过闸，则只对「调度路线 L1 池」设上限（例如 L1 实跑 >20 模型时改为按 BIC/硬门截断），而不是回滚 C4。
  回滚 C4 会丢掉 real22 `EIS_state_IV_35C02__first` 的 −26.1 BIC 改判，收益/代价不对称。
- 待办（可选项）：单测「strict-only（0.995+strict）」是否在保持 A/B 时间的同时仍救回 state_IV（若需严格过闸时可用）。

## 5. 产物

- 原始：`research/synth_bank/sched_eval_{moo3,real22,stress}_round{1,2,3}.json`（9 个，无缓存，prod/sched）
- 汇总：`research/tools/c4_timing_retest.py` → `research/synth_bank/c4_timing_retest_summary.json`
- 基线对照：`research/synth_bank/sched_eval_{ds}_uncached.json`（12-31 单轮）

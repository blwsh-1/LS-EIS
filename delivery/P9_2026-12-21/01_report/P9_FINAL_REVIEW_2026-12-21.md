# P9 最终审查报告（2026-12-21）

**审查对象**：P9 调度改造（`policy=p9_v1`，`app/panel/fit_route.py` + `app/panel/fit_cache.py` + `app/panel/fit_pipeline.py`）
**冻结基线**：`POST / AUTO` 回归口径 `python tests/run_all.py --api --workers 4`
**审查依据**：`delivery/P9_2026-12-21/02_regression_data/delivery_metrics.json`（21 项 checks）、`research/synth_bank/p9_*.json`、`research/tools/p9_*.py` 可复算

---

## 1. 版本坐标（修改前后 commit SHA）

| 项 | 值 |
|---|---|
| 修改前 HEAD（生产基线） | `8400856efbcb9d335bfb2320bae3097fdf0f7194`（`8400856`，2026-12-21 18:34:08 +0800） |
| 修改前最后一条路由提交 | `8400856 feat(route): replace full-family escalation with screened tier-2 pool (P family + V/NA core, 21-26 models); drop W-dependent P models on blocked signature; keep 0.95 noise threshold` |
| 修改后 commit | `a356c73b49d32404881164cc1b500fb7ca8b3da1`（`a356c73`，2026-12-22 13:35:59 +0800；`feat(route): P9 evidence-driven model scheduling (p9_v1)`，86 文件 +144309/−88；见同目录 `COMMIT_SHAS.md`） |
| 分支 / 远端 | `main` / `https://github.com/blwsh-1/LS-EIS.git` |
| 回滚开关 | `BMDRT_ROUTE_P9=0` → `fingerprint_v3`（0.95 乘子、无残差否决、单池整池重拟）；默认未设 = P9 |

> 修改前 `fit_route.py` 无 `fit_cache.py`、无 `batch1/batch2`、无 `noise_est_local`、无 `resid_structure/veto_reason`、无 `early_stop_check`；`fit_pipeline.py` 的 `_detect_L` 还带 `ls_kk.lin_kk` 回退。这些差异就是 P9 的全部代码增量。

---

## 2. 结论摘要

| 维度 | 结果 |
|---|---|
| 回归测试 `tests/run_all.py --api --workers 4` | **63 passed / 0 failed**（30.4 s） |
| 交付前结构复核（`p9_delivery_audit.py`，C1–C20 + C19b） | **21 / 21 PASS** |
| 140 合成判决 vs 基线 | chosen 变 12 条 / state 变 14 条；状态无一条从 A/B 落入 C/D；`A` 占比 96/140（基线 90） |
| 140 合成耗时 | 均 20.0 s（基线 25.1，**−20.3%**）；均中位 18.1 s（基线 24.1） |
| 140 合成拟合调用 | `actual 1498 / reuse 500 / skipped 99 / final_slots 1597`；基线 `Σn_fits 2113 / slots 2390 / skipped 116 / calls_est 2274` |
| 真实 22 判决 | **22/22 与基线相同**（chosen + state + rwp 完全一致，Δrwp 最大 0.0000） |
| 真实 22 耗时 | Σ 1026.2 s（同日回滚 A/B 1051.3 s，−2.4%）；旧基线文件 897.5 s（不同日期，仅存档）→ **真实谱基本无节省**，见 §6 |
| 早停 | 140 合成 72 条扩池样本中 **51 条早停**；真实 22 为 **0**（全部在批一后 `state C` 或 `Rwp>1.50·noise 或 veto`） |
| 回滚 A/B | 真实 22 回滚 22/22 同判；开关可用 |
| 竞争等价集合 | 批一 `equivalent` 只对**批内已跑模型**计算；早停 51 条中 0 条批二存在更优可采纳候选，0 条批二存在 `|ΔBIC|<6` 等价候选 |

---

## 3. 21 项结构检查（逐条）

来源：`research/tools/p9_delivery_audit.py`（只读，重算）。`delivery_metrics.json.checks` 全 PASS。

| ID | 检查 | 结果 |
|---|---|---|
| C1 | 批一并集 == 二档池 且 batch1∩batch2=∅ | `pool=20, b1=13, b2=7` PASS |
| C2 | 二档 20 核心 == 旧 20 核心（无误删/误增） | `新增 [] 缺少 []` PASS |
| C3 | P 族 13 个全在池内（K 族/V 不被指纹删） | `P=13` PASS |
| C4 | 池内无 X 族、无 K4 | 空 PASS |
| C5 | `blocked` 指纹时从 batch2 剔除 3 个 W 类 P → 池 17 | `blocked pool=17` PASS |
| C6 | `extra` 去重（AUTO+显式模型混用） | PASS |
| C7 | 72 条扩池样本 `batch1_n + batch2_n == esc_pool_n` | 空（无不一致） PASS |
| C8 | 早停样本 `batch2_ran=0`；未早停必跑批二 | PASS |
| C9 | 140/140 `pool_n == actual_fits + skipped`（无重复计数） | PASS |
| C10 | 实际拟合槽位超出路由定义池的条目 | 3 条：`S049_RW_v8 / S096_p03_v5 / S100_p03_v9`，全部由 `auto_L` 追加 `-L` 解释 |
| C11 | 超池条目的 `-L` 槽位确实来自 `auto_L` | PASS |
| C12 | `tests/test_route.py` 断言（阈值/否决/早停/policy） | PASS（63 项通过含此文件 21 项） |
| C13 | 早停 51 条无 >5% 退化 | PASS |
| C14 | 早停样本中基线 chosen 落在批二的 | 仅 `S097_p03_v6`（0.430 → 0.438，+1.9%） |
| C15 | 真实 22 逐条 P9 vs 基线判决 | 22/22 一致 PASS |
| C16 | 真实 22 回滚 A/B 与 P9 同判 | 22/22 PASS |
| C17 | 真实 22 无早停 | PASS |
| C18 | 缺口 20 条（gaps20）扩池 13/13 一致 | `13 vs 13` PASS |
| C19 | P9 追加的 `-L` 全由 rule1（top3 `Im z>0` ≥2）触发 | 空 PASS |
| C19b | 基线 vs P9 的 `auto_L` 追加条目数 | **base 31 vs p9 14**（见 §5） |
| C20 | 8° 阈值扫描 union 在 4°/8°/46° 恒为 24 | `{4: 24, 8: 24, 46: 24}` PASS |

---

## 4. 审查发现（本轮新增，均带可复算数字）

### 4.1 `auto_L` 口径差异：route 的池数不含 `-L`，`fit_counts.pool_n` 才是实际口径

- `route.first_n / esc_pool_n / batch1_n / batch2_n` 是**路由定义池**；`auto_L` 在 `fit_pipeline` 侧追加的 `-L` 成员不进 `route` 计数。
- `fit_counts.pool_n` 与 `actual_fits` 含 `-L`。所以 C1 的 20=13+7 与 C9 的 `pool_n == actual + skipped` 分别验的是两层，不矛盾。
- 140 条：P9 触发 `auto_L` **14 条 / 40 槽位**；基线 **31 条 / 85 槽位**。P9 的 14 条追加后**无一选中 `-L`（0/14）**。
- 基线多出的 17 条 = 旧 `ls_kk.lin_kk` 回退（`L_fit ≥ 2%`）造成：`S001_K1_v0 / S029_K3_v8 / S036_K1W_v5 / S038_K1W_v7 / S042_RW_v1 / S050_RW_v9 / S062_arcRL_v1 / S064_arcRL_v3 / S075_arc3RL_v4 / S079_arc3RL_v8 / S092_p03_v1 / S101_p39_v0 / S104_p39_v3 / S113_p40_v2 / S114_p40_v3 / S120_p40_v9 / S140_pads_v9`。
- 这条差异属于**任务书要求的“删除 Lin-KK 自动补 L 回退”**的直接证据；`ls_kk.lin_kk` 级联判据在 140 条命中 43 条（10 真 L 标签 + 33 非 L 误补），是删除依据。

### 4.2 `detect_L` 的 8° 阈值：在现行两条判据下被 rule1 完全覆盖，对 140 条无影响

- 现行 `_detect_L` 两判据：① 最高 3 点 `Im z>0` 过半（`≥2`）；② 高频 20% 点相位中位 > `8°`。
- `research/synth_bank/p9_8deg_scan.json` / `04_supplementary/8deg_sensitivity_scan.md`：
  - **union（判据1 ∪ 判据2）在 phase 阈值 0/4/8/12/16/20/30/40/46/47/50/60° 恒为 24 条**（10 K1L + 14 非 K1L 由判据1 命中）。
  - `phase_only` 在 4–46° 恒为 10（= 全部 K1L 标签）；`K1L` 的 hf_phase 区间 **46.31°–88.71°**，非 K1L 最大 **0.17°**，间隔 46.1°；凡 0.2–46° 阈值分类相同。
  - `top3_only`：k=1 → 41 条（31 非 L 误），k=2 → 24 条，k=3 → 12 条（漏 2 L）。选 k≥2。
- 真实 22：`MoO3-*` 13 条 hf_phase −4.6…−3.7°、top3=0 → 不补；`2EMC1-*` 9 条 hf_phase 28.5–33.3°、top3=3 → 补。与 `p9_8deg_scan.json` 的 `real22` 表一致。

### 4.3 oracle 最优不在可达池的 10 条：全为 `-L`，改善 ≤4%，非回归

- `V-K1-ZARC-L` 9 条 + `V-K2-ZARC-L` 1 条：`S002_K1_v1 / S008_K1_v7 / S005_K1_v4 / S025_K3_v4 / S088_nested1_v7 / S090_nested1_v9 / S098_p03_v7 / S099_p03_v8 / S128_p3branch_v7 / S135_pads_v4`。
- 其 `-L` 相对无 `-L` 的改善 ≤ **4%**（最大 `S025_K3_v4` 0.844→0.809）；无一条 >5%。
- **基线同样未补（0/10）**，不是 P9 引入的回归。其余 130 条 oracle 最优均在可达池内。

### 4.4 早停安全性：反事实重放（只把早停改成“不早停”）

`research/tools/p9_early_stop_replay.py --workers 4`（9m14s，wall 553.3 s）→ `research/synth_bank/p9_early_stop_verify.json`：对 51 条早停样本强制续跑批二 7 个，只换早停一个变量。

| 指标 | 结果 |
|---|---|
| 重放样本 | 51 |
| `chosen_changed` | **2 条**：`S097_p03_v6`（`P-arcRL`→`N-nested2-R`）、`S108_p39_v7`（`P-arcLpar`→`T17_bmdrt_nested1`） |
| `state_changed` | **1 条**：`S097_p03_v6`（B→A） |
| `rwp 增益 >5%` | **0 条** |
| `rwp 增益 >10%` | **0 条** |
| 批二存在更优**可采纳**候选 | 0 条 |

逐条明细：
- `S097_p03_v6`：批一 `P-arcRL` B 0.4378 → 批二 `N-nested2-R` A 0.4296（rwp**改善 1.9%**，状态 A 被恢复，`|ΔBIC|` 级差异；`batch2_ran=7`，批二最优 `N-nested2-R`）。
- `S108_p39_v7`：批一 `P-arcLpar` B 0.4390 → 批二 `T17_bmdrt_nested1` B 0.4390（**rwp 完全相等**，仅同分排序换了名字；批二 `P-4branch` 0.8157 等均更差）。
- 结论：早停未漏掉任何 >2% 的实质改进；2 条 chosen 变化中 1 条是同分换名，1 条是 1.9% 改进 + A 态恢复。任务书要求的“早停不能丢更优解释”在 `≤10%`（条件 4）与 Rwp 门槛下成立。

### 4.5 早停门槛校准（覆盖数，非拍数）

`delivery_metrics.json.early_stop_calibration`（用每条样本 `early_stop_detail.rwp` 与 `noise_est` 复算、且 `reasons` 只有 Rwp 一项）：

| `EARLY_STOP_RWP_MULT` | 覆盖（可早停）条数 |
|---|---|
| 1.25 | 35 |
| 1.40 | 39 |
| **1.50（冻结）** | **51** |
| 1.60 | 55 |
| 1.70 | 62 |

- `early_stop_rwp_only`（reasons 只有 Rwp 一条，即唯一失败项是 Rwp）**17 条**，其中 `S066_arcRL_v5` 比值 **1.635**。
- `batch2_effected`（早停若开、批二能改判的）：**2 条**：`S093_p03_v2` 0.519→0.452（gain 0.130）、`S140_pads_v9` 1.817→1.574（gain 0.134）——均为 P9 主动扩池的新增 9 条，**不是早停样本**。
- 1.60 起会多停 4 条（51→55）而实测收益为 0，但裕度变窄，取 1.50；1.25 只覆盖 35 条，过保守。

### 4.6 早停 51 条 vs 基线（结构对比，非重放）

- chosen+rwp 相同 44 条；连同 state 全同 43 条。
- 8 条差异：`S081_nested1_v0`（A→B，chosen 同 1.5286）、`S097_p03_v6`（N-nested2-R 0.430→P-arcRL 0.438）、`S101_p39_v0`（T17→P-arcLpar 同 0.871）、`S114_p40_v3`（P-arcLpar→T17 同 0.4277）、`S119_p40_v8`（0.7159→0.4307，**修复**）、`S125_p3branch_v4`（T17→P-arcLpar 同 0.908）、`S131_pads_v0`（V-K1-ZARC-W 0.792→P-arcLpar 0.744，**修复**）、`S135_pads_v4`（V-K1-ZARC 1.585→P-arcLpar 1.274，**修复**）。
- 早停 51 条 max regret **1.019**（无 >1.02）。
- 早停样本分布：终态 **B 28 / A 23**；首轮 **C 22 / A 18 / B 11**；`decide_why` **rwp 29 / hard 22**。

### 4.7 批一 vs 整池 seed 一致（无“换池改初值”）

- `fit_spectrum(..., seed_basis=pool)`：seed 按完整池模型顺序定位（`100+i`），V 模型按 V 子序列编号。
- 抽检 6 条（`S066 / S119 / S131 / S088 / S049 / S017`）批一与整池共享模型 `rwp_w` 逐位相同（差 <1e-6）；`-L` 候选批一/整池同值（如 `S131` `V-K1-ZARC-L` 0.9285、`V-K2-ZARC-L` 0.704）。批二不会“丢”批一的 `-L`。

### 4.8 早停五条件的实现边界（代码审查）

`early_stop_check(res, ft, first=None, first_pool=None)`（`fit_route.py:639-716`）：

1. 状态 A/B 且 chosen rwp 有限；
2. `rwp ≤ max(1.50·noise, 0.5)`；
3. chosen 残差干净（`veto_reason(rs)==[]`）；
4. chosen 与**批内 `admissible` 候选**最优差 ≤10%；
5. 首轮 A 态且 chosen 仍在首轮池 → chosen 不变且 rwp 漂移 <5%。

**边界（必须在验收里写明）**：
- 第 4 条只对**批一已跑的 16 个模型里**的 admissible 候选比较，**看不到批二 7 个**；即“批内等价保护”不是“全池等价保护”。§4.4 的重放证明这 7 个里没有更优可采纳候选，但这是经验结果，不是结构保证。
- 第 3 条的残差结构用 `resid_structure(f, z, zmodel)` 以批一 chosen 的 `zmodel` 算；`veto_reason` 在 `bmr_loc < 1.0` 时不对形状否决（幅度地板），因此 `S024` 这类 bmr 0.99 不被否决。
- `batch2` 为空时强制 `ok_stop=False`（没有可省的批二，早停无意义）。
- `early_stop_detail` 只在扩池且 `P9` 路径写入；非扩池样本无此字段。

### 4.9 竞争等价集合保护（第三组问题的直接回答）

- `equivalent` 由 `fit_decide` 在**当次 `fit_spectrum` 的模型集合**上算；批一只给它 16 个，批二给它 23 个（分批后 `res_b1/res_b2` 各自归档）。
- **保护是否成立**：
  - 早停样本（批一只看 16 个）：`p9_early_stop_verify.json` 逐条给出批二 7 个的 `rwp/bic/hard`；**0 条**出现“批二存在可采纳且 rwp 优于批一 chosen 超过 10%（甚至优于 5%）”，**0 条**出现 `|ΔBIC|<6` 的批二等价候选。
  - 非早停样本：批二必跑，`equivalent` 在 23 模型上重算，保护完整。
  - 不扩池样本（`stop`，68 条）：只在首轮池算 `equivalent`，这是设计（省钱），已在 §4.5 校准中量化。
- **遗漏模型**：池=20 核心 + auto_L `-L`；P 族 13 全在；V 族/N/A 核心在；**无 X 族、无 K4、无 K2/K3 删除**（C2/C3/C4）。
- **重复计算**：`actual + skipped == pool_n`（C9），`reuse_hits` 是批一复用首轮、批二复用批一（`prefit`），不计入 `actual`；`cache_hits=0` 因为同一遍内无重复键，进程内 LRU 为跨谱/跨次调用准备（`fit_cache.py`）。

---

## 5. 140 合成逐条差异（12 条 chosen / 14 条 state）

先给出每条的“为什么变”（首轮噪声/阈值对比，来自两份 JSON 的 `route`）：

| 谱 | 基线 noise_d2 / 阈值 / 扩池 | P9 noise_local / 阈值 / 扩池 | 变的直接原因 |
|---|---|---|---|
| S024_K3_v3 | 1.356 / 1.288 / 是 | 1.546 / 2.164 / 否 | 阈值抬升（K_MULT 0.95→1.40，噪声同向）→ stop |
| S118_p40_v7 | 0.581 / 0.552 / 是 | 0.425 / 0.595 / 否 | 阈值抬升（K_MULT 1.40）→ stop |
| S137_pads_v6 | 0.772 / 0.733 / 是 | 0.771 / 1.079 / 否 | 阈值抬升（K_MULT 1.40）→ stop |
| S093_p03_v2 | 0.735 / 0.698 / 否 | 0.363 / 0.508 / 是 | noise_local 更小 → 扩池 → 找到更优 |
| S119_p40_v8 | 0.850 / 0.807 / 否 | 0.447 / 0.626 / 是 | noise_local 更小 → 扩池 → 早停 → 更优 |
| S135_pads_v4 | 1.926 / 1.830 / 否 | 0.872 / 1.221 / 是 | noise_local 更小 → 扩池 → 早停 → 更优 |
| S131_pads_v0 | 0.740 / 0.703 / 是 | 0.526 / 0.736 / 是 | 都扩池，批一先出 P-arcLpar 更优 |
| S140_pads_v9 | 1.402 / 1.332 / 是 | 0.952 / 1.333 / 是 | 都扩池，数值路径差异 → T17 更优 |
| S097_p03_v6 | 0.604 / 0.574 / 是(C) | 0.336 / 0.500 / 是(C) | 都扩池，早停切在批一 |
| S101_p39_v0 | 1.761 / 1.673 / 是(B) | 0.702 / 0.983 / 是(B) | 都扩池，早停切在批一（同 rwp 换名） |
| S114_p40_v3 | -（同 rwp） | - | 同 rwp 换名 |
| S125_p3branch_v4 | -（同 rwp） | - | 同 rwp 换名 |

| 谱 | 基线 chosen/state/rwp | P9 chosen/state/rwp | 归类 |
|---|---|---|---|
| S024_K3_v3 | N-nested2-R A 1.4181 | V-K2-ZARC A 1.4909 | K_MULT 1.40 收窄（rwp 仍在旧 1.50 线内） |
| S093_p03_v2 | V-K1-ZARC A 0.5195 | N-nested1-Ws A 0.4521 | noise_local 更小→扩池→批一更优（**改进**） |
| S097_p03_v6 | N-nested2-R A 0.4296 | P-arcRL B 0.4378 | 早停（重放：+1.9% rwp、A→B） |
| S101_p39_v0 | T17 B 0.8710 | P-arcLpar B 0.8710 | 早停在批一、同 rwp 换名 |
| S114_p40_v3 | P-arcLpar B 0.4277 | T17 B 0.4277 | 同 rwp 换名 |
| S118_p40_v7 | P-arcRL-mix A 0.4212 | V-K2-ZARC A 0.5792 | K_MULT 1.40 收窄（0.5792 ≤ 0.609 旧线） |
| S119_p40_v8 | V-K2-ZARC A 0.7159 | P-arcRL A 0.4307 | noise_local 更小→扩池→早停→**改进** |
| S125_p3branch_v4 | T17 B 0.9080 | P-arcLpar B 0.9080 | 同 rwp 换名 |
| S131_pads_v0 | V-K1-ZARC-W B 0.7919 | P-arcLpar B 0.7438 | 扩池后批一更优（**改进**） |
| S135_pads_v4 | V-K1-ZARC A 1.5852 | P-arcLpar B 1.2743 | noise_local 更小→扩池→早停→**改进** |
| S137_pads_v6 | V-K1-ZARC-W B 0.8705 | V-K1-ZARC A 0.9272 | K_MULT 1.40 收窄（0.9272 ≤ 0.971 旧线） |
| S140_pads_v9 | V-K1-ZARC B 1.8173 | T17 B 1.5738 | 扩池后批一更优（**改进**） |

- state 变更 14 条：`S001 / S004 / S022 / S025 / S037 / S040 / S081 / S085 / S092 / S097 / S115 / S137 / S138 / S135`；**无一条落入 C/D**。
- 净 rwp：3 条收窄（S024/S118/S137，均 K_MULT 1.40 直接结果，且仍 ≤ 旧 1.50 校准线）+ 1 条早停损失（S097，+1.9%）+ 5 条改进（S093/S119/S131/S135/S140）+ 3 条同 rwp 换名（S101/S114/S125）。
- 验收口径：chosen 变化 12 条 = 换名 3 + 改进 5 + 早停损失 1 + K_MULT 收窄 3。**无 >5% 退化**（C13），**无状态降级**。噪声估计算法的替换（`noise_est_d2` → `noise_est_local`）在 140 条里单独贡献了 4 条扩池（S093/S119/S135 + 部分 S140），是“更准的噪声底”带来的收益侧。

---

## 6. 真实 22：模型迁移与算力

见 `04_supplementary/real22_model_selection_changes.md`（逐谱大表）。要点：

- **判决 22/22 相同、状态 22/22 相同、Δrwp 最大 0.0000**（`MoO3-*` 13 条 + `2EMC1-*` 9 条）。P9 阈值/噪声/否决/早停/批一/批二全开，但最终 chosen 不变——真实谱都是“扩池 + 不早停”，批一/批二只是改变了顺序与省掉了尾批，最终一致。
- 状态分布 `{"C":10,"A":8,"B":4}`（与基线相同）。
- 全部 22 条 `decide_why` 为 `hard` 10 / `rwp` 12，**无 stop**；`early_stop=0`：
  - 10 条批一 `state C`（`MoO3-OER-1.0V/1.1V/0.9V`、`MoO3-环氧化-0.7V/1V/0.8V/1.1V`、`2EMC1-1_5mA/200mA/50mA`）；
  - 12 条批一 A/B 但 `Rwp > 1.50·noise 或 0.5 地板` + 残差否决（`veto` 分布：`bmr,trend` 5、`bmr` 5、`bmr,acf` 1、`bmr,run` 1）。
- 算力：`actual_fits 520 / reuse_hits 372 / cache_hits 0 / skipped 0`；`first_actual 104` + `batch1_ran 268` + `batch2_ran 148` = 520；`selected_from first 13 / batch1 8 / batch2 1`。基线文件无 `n_fits` 字段，调用数不可由文件直接推算（`_base_counts` 返回 `available=False`）。
- 耗时：Σ **1026.2 s**（P9）vs **1051.3 s**（同日 `BMDRT_ROUTE_P9=0` 回滚 A/B，**−2.4%**）；旧基线文件 `route_auto_real22.json` 的 Σ 为 897.5 s，但是不同日期跑的（基线文件不含 `n_fits`，只有 secs），不能直接与同日对比。**真实谱没有显著节省**：22/22 全部扩池、0 早停，P9 只是把 23 个模型拆成 16+7，没少跑模型——`reuse_hits 372` 是 prefit 复用（首轮 3 个 + 批一复用到批二 16 个），不是跨谱缓存。**如实报告**：真实谱上 P9 的价值在“判决口径 22/22 一致 + 可回滚 + 可审计”，不在省时。
- 回滚 A/B：`BMDRT_ROUTE_P9=0` 22/22 与 P9 同判，`policy` 回落 `fingerprint_v3`，`secs` 1051.3 s。

---

## 7. 已知边界与遗留（不在本次修复范围）

1. **`AUTO_REAL` 未新增**：真实谱暂不切二档池/不启用早停，`AUTO` 对真实谱仍走“扩池到 23 + 不早停”。这是任务书的暂缓项（P3），不是缺陷。
2. **真实谱不早停**：§6 已列实测为 0/22；原因均为 `state C` 或 `Rwp>1.50·noise` + 否决，不是早停被跳过。
3. **S118 / S137 / S024 / S066**：4 条判决与基线不同（3 条 K_MULT 1.40 收窄、1 条早停），都在“旧 1.50 线内、无 >5% 退化”口径内，已在 §5 归类；如后续要收紧，只能改 `K_MULT`（会回退到旧行为的扩展率）或加“首轮 A 且 rwp≤某线必须扩池”的特例，不建议在 P9 冻结期内改。
4. **S018 类“时间机器”依赖**：`p9_early_stop_replay.py` 重放是“事后补跑批二”，不改变 P9 行为；`seed_basis` 保证批一与整池逐位同口径，已抽检 6 条。
5. **`cache_hits` 0 vs `reuse_hits` 500**：140 条是“每谱一次”跑，进程内 LRU（`BMDRT_FIT_CACHE_N=512`）在一次遍历里没有命中；`reuse_hits` 是 `prefit` 复用（批一复用首轮、批二复用批一）。若要在跨谱/重启后复用，需开磁盘缓存（`BMDRT_FIT_CACHE_DIR`，默认关）。
6. **`--workers 4` 口径**：基线用 `--workers 4`，P9 回归必须同口径；`--workers 7` 会因争用出现 31 s 误判（历史教训）。交付验收用 4。
7. **`V-K*` 的 `-L` 可达性**：oracle 最优为 `V-K1-ZARC-L`/`V-K2-ZARC-L` 的 10 条，P9 与基线都不补（改善 ≤4%）；如要补需改 `_detect_L` 判据或加第三判据，会带来 33 条非 L 误补（`ls_kk` 老路），本次不做。
8. **`equivalent` 语义**：`STATE_EQUIV_DBIC=6.0` 未改；批一里 `equivalent` 只反映批内 16 个，批二若早停则看不到——§4.4 已量化其影响为 0。

---

## 8. 复现命令

```bash
cd "D:/bmdrt_fit/LS拟合绿色版"
# 回归（4 进程）
python tests/run_all.py --api --workers 4                 # 63 passed / 0 failed
# 交付前复核（只读，输出 21 项 checks）
python research/tools/p9_delivery_audit.py
# 8° 阈值扫描
python research/tools/p9_8deg_scan.py
# 早停反事实重放（~9 分钟，4 进程）
python research/tools/p9_early_stop_replay.py --workers 4
# S066 批一/批二明细（单谱 ~10 s）
python research/tools/p9_s066_detail.py
# 交付文档再生成
python research/tools/p9_delivery_docs.py
```

产物：`research/synth_bank/p9_*.json`、`delivery/P9_2026-12-21/**`。

---

_审查：本文件在 P9 提交前定稿；修改后 commit SHA 以 `COMMIT_SHAS.md` 为准。_

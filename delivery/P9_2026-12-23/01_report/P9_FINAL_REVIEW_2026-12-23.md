# P9 最终审查报告（2026-12-23，Stage C 冻结）

## 1. 版本坐标（修改前后 commit SHA）

| 阶段 | commit | 日期 | 说明 |
|---|---|---|---|
| 修改前 | `8400856efbcb9d335bfb2320bae3097fdf0f7194` | 2026-12-21 18:34 | `fingerprint_v3`：0.95 乘子、无残差否决、二档整池重拟 |
| P9 冻结 | `a356c73b49d32404881164cc1b500fb7ca8b3da1` | 2026-12-22 13:35 | `p9_v1` 模型调度系统（旧交付 `P9_2026-12-21/`） |
| Stage A | `8964b5bbc50a7327a296046be89ad65a4001c256` | 2026-12-22 17:11 | 缓存键绝对尺度 + 模型/环境签名 + 完整回滚 |
| Stage B | `d66d6c49979fe7a68be7eec4839aff205c962ffb` | 2026-12-23 00:28 | 哨兵进批一、计算早停 vs 搜索完成、首轮 `seed_basis` 统一 |
| P3 | `e456eb78b0f91872009c3289fee3c5bab87eda52` | 2026-12-23 03:21 | 指纹软证据（8° 冻结）+ 80 条扩充真实谱 |
| **Stage C（本交付）** | 见 `COMMIT_SHAS.md` 回填 | 2026-12-23 | 归档重生成 + 101 刷新 + LF/MANIFEST + 文档与 SHA 对齐 |

**生产代码确认**：`git diff --stat e456eb7 -- app tests` 为空 —— Stage C 未改动任何生产代码或测试。

## 2. 结论摘要

- 测试：`tests/run_all.py --api` → **74 passed / 0 failed（181.4 s）**；结构复核 `p9_delivery_audit.py` → **21 / 21 PASS**。
- 140 合成：chosen 变 11、state 变 13；A97/B43、vfail 0/vfail_strict 0；早停 51/72；`actual 1651 / reuse 563 / skipped 99 / pool_n 1750`；早停反事实重放 51 条仅 1 条等值换名、0 损失。
- 缺口 20：chosen 变 2、state/rwp 0 差；早停 14/14；`G04_p44a` 由 `P-par2-W` 哨兵消灭 −4.55% 早停损失。
- 真实 22：chosen/state/rwp 与基线 **0 差异**、0 早停、22/22 `full_pool`；同日回滚 A/B 判决 22/22 一致；耗时 P9 71.6 s vs 回滚 66.6 s（+7.5%，非省时）。
- 101 基线刷新：文献 9 条不可恢复（不伪造），当前权威基线 92 条；旧池 30 与旧 `baseline` 74/92 一致、与 `gatefix` 86/92 一致；全池 75 相对旧池 30 的 2.58× 耗时由 36 个 X 家族模型（候选数 4861 vs 2109）解释，非代码回归。
- 交付一致性：历史快照 `delivery/P9_2026-12-21/` **未动**；本目录全部文本 LF，MANIFEST 记录原始字节 sha1（不含自身）。

## 3. 21 项结构检查（`p9_delivery_audit.py`，逐条）

| ID | 检查项 | 结果 | 实测细节 |
|---|---|---|---|
| C1 | `escalation_batches`: batch1 ∪ batch2 == pool 且互斥 | PASS | pool=20 b1=16 b2=4 |
| C2 | 二档池与旧 20 核心完全一致 | PASS | 新增 [] 缺少 [] |
| C3 | P 族 13 个全部在二档池内 | PASS | P=13 |
| C4 | 二档池不含 X 族 / K4 | PASS | — |
| C5 | blocked 时只剔除 3 个 W 类 P 模型 | PASS | blocked pool=17（b1 14 / b2 3） |
| C6 | extra 去重且不属于模型库的条目被过滤 | PASS | — |
| C7 | 140 条：`batch1_n + batch2_n == esc_pool_n` | PASS | 0 违规 |
| C8 | 早停样本 `batch2_ran == 0`；未早停且扩池 `batch2_ran > 0` | PASS | 0 违规 |
| C9 | 140 条：最终池规模 == 实际拟合 + 剪枝跳过 | PASS | 1651 + 99 = 1750 |
| C10 | 不存在 `actual_fits` 超池的重复拟合（auto_L 追加除外） | PASS | 3 条：`S049/S096/S100`（由 C11 解释） |
| C11 | 超池样本全部由 auto_L 追加 -L 解释 | PASS | 0 违规 |
| C12 | 早停门槛参数冻结（1.50 / 0.10 / 1.40） | PASS | 由 `tests/test_route.py` 断言 |
| C13 | 早停 51 条相对基线无 >5% 退化 | PASS | 0 条 |
| C14 | 早停样本中基线 chosen 落在批二 0 条（哨兵进批一） | PASS | 0 条 |
| C15 | 真实 22：state/chosen/rwp 与基线逐条一致 | PASS | 0 条 |
| C16 | 真实 22：回滚 A/B 判决与 P9 一致（22/22） | PASS | — |
| C17 | 真实 22：无早停（Rwp 远高于噪声） | PASS | — |
| C18 | 缺口 20：基线扩池集合 ⊆ P9 扩池集合（14 vs 13，仅新增 G08_p25） | PASS | added=['G08_p25'] lost=[] |
| C19 | P9 追加 -L 全部由 rule1 触发（无 Lin-KK-only） | PASS | 0 条 |
| C19b | 基线追加 -L 多于 P9（旧 Lin-KK 回退） | PASS | base 31 vs p9 14 |
| C20 | 8° 阈值 0–46° 区间内 union 不变（被 rule1 覆盖） | PASS | {4:24, 8:24, 46:24} |

## 4. 审查发现（均带可复算数字）

### 4.1 `auto_L` 口径差异：route 池数不含 `-L`

`esc_pool_n/batch1_n/batch2_n` 是路由定义集合，不含 `fit_pipeline` 在拟合层追加的 `-L`；`fit_counts.pool_n` 与 `actual_fits` 才是含 `-L` 的实际口径。140 条中 P9 有 14 条追加（+40 槽位），基线 31 条（+85 槽位）；C10/C11 显示 3 条 `actual_fits` 超池样本（`S049/S096/S100`）全部由 `-L` 解释，无重复拟合。

### 4.2 8° 阈值与 P3 软证据

6/8/10/12° 在合成 140（10 正/130 负）、真实 22、扩充真实 80 及全量 255 条真实谱上，有效首轮候选逐条 0 变化；判据 2（相位）从未单独命中，3E 全部 138 条靠符号判据（最高 3 点 Im>0 过半）。反事实：去掉符号判据后，80 条中选中 `-L` 的 55 条有 44/55 退化 >20%（3E 中位 3.26×、最差 23.15×）。因此 8° 冻结、符号判据不可删；P3 仅落地为 `flags['soft']['series_L']` 四级与文案，零行为变更。

### 4.3 oracle 最优不在可达池的 10 条

全部为 `-L` 模型（`V-K1-ZARC-L` 9 + `V-K2-ZARC-L` 1），`hf_phase` −0.6°…0.2°，两判据均不触发；`-L` 相对无 `-L` 改善 ≤4%（最大 S025 0.844→0.809），基线同样 0/10 补 `-L`。属已声明的候选生成边界，非回归。

### 4.4 早停安全性：两套反事实重放（65 条）

口径与生产一致（首轮/批一 `seed_basis=pool`、`prefit` 复用、3 哨兵在批一），只把「批一后早停」换成「继续跑到整池」。结果：140 51 条仅 `S108_p39_v7` 等值换名（`P-arcLpar` ↔ `T17`，0.439 B，rwp 增益 0）；缺口 20 14 条全 0 变化；**rwp 损失 >5% 的 0 条**。关键修复：`S097_p03_v6` 哨兵进批一后 −1.9% 损失消除；`G04_p44a` 补 `P-par2-W` 后 −4.55% 损失消除。

### 4.5 早停门槛校准（覆盖数，非拍数）

见 `P9_ACCEPTANCE_2026-12-23.md` §2.4：1.25→35、1.40→39、**1.50→51**、1.60→55、1.70→62；所有门槛下被停样本批二改善 >5% 的均为 0 条。S066 的批一比值 1.635 > 1.50，故仍走批二（`full_pool / complete=True`）。

### 4.6 竞争等价集合保护：能不能正确实现？

`equivalent` 由 `fit_decide` 在**当次拟合的模型集**上算，早停时只覆盖批一（19–23 个），**不是全池等价保护**。Stage B 用三道防线闭合这个缺口：① `_competition_report` 显式报告批内最优、劣化 `gain`、竞争集合与未跑哨兵；② 第 6 条要求 3 个必要竞争哨兵全部已运行且未 skipped；③ `search_scope/search_complete/unrun_models` 如实声明「计算早停 ≠ 搜索完成」。因此结构上不宣称虚假的全池搜索完成，经验上 65 条重放 0 损失。

### 4.7 seed 一致性与首轮统一

`fit_spectrum(..., seed_basis=pool)` 让首轮、批一与整池共用同一 seed 基准（Stage B 修复 Stage A 发现的首轮错位）。副作用：缺口 20 有 4 条首轮数值变（G08/G09/G14/G17），最终 chosen 仅 G08 换名（rwp 同 0.3999）；140 与真实 22 首轮 0 差异。

### 4.8 101 基线刷新：区分「代码改动」与「扩池」

旧 `bench_101_baseline.json`（101 条）的 9 条文献谱源码/数据已不可恢复，故新刷新为 92 条并明确标注 `literature_9.status='unrecoverable'`。旧池 30（同 `1a6fc0b` 池）与旧 `baseline` chosen 74/92 一致、rwp 差 17；与 `gatefix` chosen 86/92 一致、rwp 差 6 → 差异来自 `a356c73` 起的 P3 模型层与判决层改动。全池 75 另有 17 条选择 X 家族模型，导致与旧池 30 共 28 条 chosen 差（17 X + 11 非 X）。两条真实谱退化 >5%（`2EMC1-1_0500mA` 1.465×、`2EMC1-1_0350mA` 1.203×，均 C 态）作为已知边界登记。详见 `04_supplementary/bench_101_refresh_report.md`。

### 4.9 耗时口径与真实谱不省时

140 合成 P9 28.7 s vs 基线 25.1 s（+3.6 s）：哨兵进批一使早停样本多跑 3 哨兵（actual 1651 vs Stage A 1498），同时机器负载有波动；真实 22 同日回滚 A/B 为 P9 71.6 s vs 回滚 66.6 s（+7.5%），因真实谱 0 早停、批二必跑。101 刷新两池耗时比 2.58× 来自候选数 4861 vs 2109（36 个 X 模型），均非代码回归。跨机时/跨时段的墙钟值不可直接比较。

## 5. 140 合成逐条差异

chosen 变 11 条（实质改善 4：`S119/S093/S135/S140`；等价换名 5：`S101/S114/S125/S131/S137`；噪声收窄边界 3：`S024/S118/S137`，其中 S137 同时属等价换名），state 变 13 条（11 条仅状态变而 rwp 逐位相同，2 条与 chosen 同变）。逐条数值见 `P9_ACCEPTANCE_2026-12-23.md` §2.6 与 `02_regression_data/per_spectrum_analysis.md`。

重点样本：

| 样本 | 基线 | P9 | early | scope / complete / stopped_by |
|---|---|---|---|---|
| `S066_arcRL_v5` | `P-3branch B` | `N-nested2-R A 1.4508` | False | `full_pool / True / conditions`（comp.best `P-3branch` 1.4326，gain 0.0127） |
| `S097_p03_v6` | `P-arcRL B 0.4378` | `N-nested2-R A 0.4296` | True | `batch1_only / False / none` |
| `S108_p39_v7` | `P-arcLpar B 0.439` | `P-arcLpar B 0.439` | True | `batch1_only / False / none`（重放整池换名 `T17` 同值） |
| `S131_pads_v0`（blocked） | `V-K1-ZARC-W B 0.7919` | `P-arcLpar B 0.7438` | True | `batch1_only / False / none`（b1n=20 / b2n=3） |

## 6. 真实 22：模型迁移与算力

22/22 判决与基线逐条一致（chosen/state/rwp 全同），0 早停、22/22 `full_pool`；`selected_from` first 13 / batch1 9；`stopped_by` state 10 / conditions 12；`competition_ok` 22/22 True、`unrun_sentinels` 全空；`actual 520 / reuse 438 / b1ran 334 / b2ran 82 / first 104`。唯一 `selected_from` 变化：`MoO3-环氧化-0.7V` 的 `P-par2-W`（C 4.1047）由 batch2 → batch1。逐谱迁移见 `04_supplementary/real22_model_selection_changes.md`。

## 7. 已知边界与遗留（未改冻结阈值）

1. **`AUTO_REAL` 暂缓**，真实谱不早停；80 条扩充真实谱 0/80 早停，需独立研究残差结构/参数稳定性口径。
2. **`unrun_models` 保守写法**：早停路径写 `list(b2)`，未扣除首轮已跑的 `P-RW`（多列不算隐瞒），与 `full_pool` 口径略有差异。
3. **orphan 10 条 `-L ≤4%`**：`detect_L` 两判据不补，属已声明边界。
4. **`P-3branch` 参数可辨识性**：独立研究课题，本轮未动；`seed_basis` 统一后缺口 20 的 4 条首轮敏感性已如实登记。
5. **两条真实谱退化登记**：101 全池 75 相对旧 `baseline` 的 `2EMC1-1_0500mA` 1.465×、`2EMC1-1_0350mA` 1.203×（均 C 态），未改 `fit_decide`。
6. **批二模型在极端电路下的潜在风险**：`N-nested1-Wo`、`P-4branch` 在 140/20/22 中无干净胜出，留批二；自谱 0.5999/0.5993 提示极端电路下可能被早停漏掉（140 里这两类首轮均 C 走整池，故未触发），列为观察项。
7. **未改**：`K_MULT/VETO_*/EARLY_STOP_RWP_MULT/EARLY_STOP_GAP/STATE_EQUIV_DBIC/PRUNE_CORR`、`fit_decide` 判决层、`AUTO_REAL`。

## 8. 复现命令

见 `README.md` 与 `P9_ACCEPTANCE_2026-12-23.md` §7；交付快照复现：

```bash
python research/tools/p9_delivery_audit.py
python research/tools/p9_stagec_pack.py            # 复制快照 + LF + MANIFEST
python research/tools/p9_delivery_docs.py
python research/tools/p9_export_code.py
```

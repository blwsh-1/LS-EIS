# P42：第二阶段收尾 Q4（指纹降级为排序先验）与 Q15（调度器 shadow 观察与闸门）（2027-01-02）

## 0. 结论速览

- **生产默认全部保持不变**：`BMDRT_SCHED` 默认仍为 `off`（Q15 明确“shadow 先行，不默认 on”）；调度器指纹默认仍为 `bonus_union`（Q4 新增的 `SCHED_FP_PRIOR=order_only` 仅作可选实验开关，默认不改）；P41 的 `adopt` 规则、Q5 早停、Q6 扩池均不受影响。
- **Q4 指纹扩维审计：合规**。`route_models` 仍是原有 `arc / warb / series_L / loop / lf_ind / blocked / nested` 规则；P3 的 `flags['soft']['series_L']` 只写软证据标签不扩候选；Q6 扩的是二档常量池 `b2_core` 而非指纹新维度，`V-K4-ZARC-L` 也未加 L 指纹门控。
- **Q4 核心量化答案：专家要求“默认快路径 + 显式完整模式，不直接一刀切”被实测完全证实**：
  - **干净未扩池合成谱**（47 条中 `P` 首轮即停的 22 条，全部 `search_scope='first_only'`）：快路径 `prod` 无缓存均 **5.36 s（中位 4.05 s，只拟合均 3.73 个模型）**；全池 L0 调度 `S` / 纯排序 `SO` 无缓存均 **44.72 / 42.80 s**（L0 单项均 ~21.2 s + L1 ~22 s）——**全 L0 一刀切在干净谱上要慢约 8 倍**。当前快路径比专家当时引用的 2.9 s 略高（Q5 结构覆盖早停与 Q8/Q6 后的实测值），但“快路径 3–6 s vs L0 ~21 s”的量级差距完全成立。
  - **扩池合成谱与真实谱**（需要更深搜索的谱）：情况完全反过来——
    - 合成扩池 25 条：`prod` 无缓存均 **59.89 s**，调度 `S` **48.15 s**、`SO` **45.60 s**（调度**快 20%–24%**）；
    - 真实 42 条：`prod` 无缓存均 **71.08 s**，调度 `S` **54.01 s**（P40 基线）、`SO` **55.59 s**（本次新测）（调度**快约 22%–24%**），且 `S` 与 `SO` 的 L0 均覆盖 **76/76**、0 超时截断，silent 全 0、recall 40/40、regret 上限全等。
- **指纹在调度器内是否该保留晋级加分/保送**：
  - `S`（默认：`fp_bonus=5` 加分 + 首轮落选池并入 L1）与 `SO`（纯排序：指纹只影响 L0 顺序/预算先后）在**真实 42 条 chosen 42/42 完全一致**，质量指标全等，而 `SO` 的 L1 池平均更小（19.17 vs 21.36，少 10%）。
  - 在**合成 47 条**上两者 chosen 也 **46/47 一致**，唯一分歧 `S016_K2_v5`（真值 K2）：`V-K2-ZARC` 在 L0 粗拟合中未晋级进 `SO` 的 L1 池，`S` 靠指纹首轮保送把它拉进 L1 并以 BIC −1375.62 正确选中（`SO` 选 `V-K2-ZARC-W` BIC −1371.93，strict 未中但 `oracle_tol` 仍过）。说明**当 L0 粗拟合漏掉真值模型的晋级时，指纹首轮保送起到一点正向兜底作用**（47 条里 1 条）。
- **`AUTO` vs `AUTO_FULL_SEARCH` 差异可解释（验收项达成）**：在覆盖基准全部 9 条 P 分歧谱 + 8 条对照的 17 条子集上，调度 `S` 与 `FULL_SEARCH` chosen **17/17 一致**，`SO` **16/17**，快路径 `P` **9/17**（子集刻意富集分歧，非随机抽样）。`P` 的 8 条分歧全部归因到 3 个机制（见 §3.3）：6 条声明池外模型、1 条早停未跑但等价平局（ΔBIC 0.03）、1 条 FULL 自身的 L1 晋级边界（其 chosen 未晋级 F 的 L1，反比 P 所选差 24.3 BIC）。**重要边界澄清：`AUTO_FULL_SEARCH` 的“L1 无 cap”不等于 76 模型全做 L1 精拟合，它仍只拟合 L0 晋级后的集合。**
- **Q4 共存设计定案（见 §4）**：维持「默认首轮/二档快路径 + 显式完整/调度模式」双速结构；长期准入演进方向为「首轮快路径未达标需要深搜时，由全池 L0 调度接管准入，指纹退为 L0 顺序/预算先验」，不再同时长期维护两套互相竞争的准入规则；L1 晋级层面指纹保底是否保留可在切换评审时用本基准决定（数据倾向：保留 `order_only` 为纯先验定义，或保留极小首轮保底作安全绳，两者真实等价）。
- **Q15 真实流量现状与 shadow 运行验证**：
  - 三个本地面板工作区（`data/workspace` 7 条、`p4_service_home/workspace` 4 条、`app/panel/workspace` 1 条）合计 12 条存档，**带 `route.shadow_sched` 的 0 条**。Q17 要求的“线上自然新增 ≥50–100 条多样真实谱”尚未积累，**不拿离线回放冒充线上自然流量**。
  - 完成了生产入口 `BMDRT_SCHED=shadow` 的端到端验证：**24/24 条无磁盘缓存背靠背 `off` vs `shadow` 的生产 `chosen/state/winner/dbic/逐模型 BIC/ranking` 100% 相同**；结果经真实 `panel_store.put` 写入内容寻址 blob + schema 4 索引后，`shadow_scoreboard` **库函数与子进程 CLI 汇总完全一致**，索引去重正确（扫描 107 条、无重复计数）、逐行字段零不符。
  - **107 条多来源去重真实谱回放**（8 个物理来源体系）作为 shadow 基线（非线上自然新增）。
- **Q15 发现并修复一处线上/离线口径缺陷**：`fit_route` 调 `fit_spectrum_sched` 原先未传 `l0_budget_s`，线上 `shadow`/`on` 走了 `fit_sched` 的 25–80 s 默认 L0 墙钟闸，而离线主表 `sched_eval` 用的是 `l0_budget_s=300.0`。回放实测因此产生 **7/107（6.5%）L0 超时截断**（单条最多 48/76 模型 L0 未评估），而离线主表 0 截断——线上若切 `on` 会拿到比主表评估更差的覆盖。已修复为 `sched_l0_budget_s()` 默认 **300 s**（`BMDRT_SCHED_L0_BUDGET_S` 可覆盖），并记录 `l0_budget_s` 到 `sched` 与 `shadow_sched` 摘要。重跑 7 条受影响谱后：**L0 截断 7→0，107 条 L0 未评估数合计为 0**（`BMDRT_SCHED=off` 默认路径零改动）。
- **切 `on` 闸门结论：维持默认 `off`**。107 条回放最终记分板：`same_chosen` **80/107（74.8%）**，chosen 变化 27；BIC 变好 **18** / 变差 **9** / 打平 **71** / 无 BIC 可比 **9**（9 条 RECIRCULATE 模组谱双方 chosen 均为 None）；`|ΔBIC|>6` 有 **19** 条，且是**双向大幅摆动**（最大改善 **−2405.0**，最大恶化 **+373.0**）；状态档改善 14、**降级 1**；`need_review` 标记 **28 条（26.2%）**。根因诊断显示既有调度大显神威的样本，也有 **L0→L1 晋级漏掉 prod 更优盆地**（漏 373/264 BIC）的结构性风险——证据不足以切默认 `on`，按 Q17 继续观察线上新增流量。
- **测试**：核心全套 **223 通过 / 0 失败**（157.8 s，含新增 5 项测试）。

---

## 1. Q4：指纹角色现状与 `SCHED_FP_PRIOR` 开关

### 1.1 指纹在两套搜索里分别管什么

- **生产快路径 `AUTO`（P9，`policy=p9_v1`）**：`route_models` 的 `sel` 直接决定首轮拟合池；`escalation_batches` 决定声明二档池（本轮实测均 ~31 个规范模型，全集 U0 为 **76** 个，另有 32 个等价别名不在 U0 内）；未命中首轮且不触发扩池的模型在该次请求中不拟合（`search_scope='first_only'`，`search_complete=False`）。
- **调度器（`fit_sched.py`）**：L0 已对全部 U0=76 个模型做粗拟合（`l0_order` 里 `sel` 排前面，即指纹只影响谁先拿到 L0 预算），但指纹还参与两处超出「排序/预算分配」的环节：
  1. `promote` 的 `_score` 给 `sel` 内模型减 `SCHED_FP_BONUS=5.0` BIC（影响 `within_slack` 带、族/cell 排序与 `cap` 截断）；
  2. `promote` 末尾把 `sel` 首轮池**无条件并入 L1 `pool`**（即使 L0 晋级落选也保送 L1 深度拟合）。

### 1.2 新增可选开关 `SCHED_FP_PRIOR`

在 `app/panel/fit_sched.py` 新增：
- `fp_prior_mode()`：env `SCHED_FP_PRIOR` ∈ `'bonus_union'`（默认，旧行为）/ `'order_only'`（非法值回默认）；
- `params()` 记录 `fp_prior`，当 `order_only` 时 `fp_bonus=0.0`；
- `promote` 在 `order_only` 下：**不给 `fp_bonus` 加分、不把落选 `sel` 并入 `pool`、空榜兜底也不拿指纹池兜底**（交外层中性 `['V-K1-ZARC']` 兜底）；`l0_order` 完全不动（指纹仍决定 L0 评估顺序与预算先后）。
- `fit_spectrum_sched` 的 `res['sched']['params']` 增加 `fp_prior`，另记 `l0_budget_s` 供追溯。

测试：`tests/test_q4_fp_prior.py` 3 项（env/参数、晋级对比与边界、端到端 `l1_pool` 保送差异对照）。

## 2. Q4 基准方法与数据集

脚本：`research/tools/q4_fp_sched_bench.py`（采集）、`q4_fp_sched_analyze.py`（汇总归因）；
数据：`research/synth_bank/q4_fp_sched_bench.json`、`q4_fp_sched_summary.json`。

- **统一无缓存条件**：`BMDRT_FIT_CACHE_DIR=''`（关磁盘缓存）+ 每条路径前 `fc.reset()`（清内存缓存）；`BMDRT_SEED_MODE='model'`；单进程 BLAS 线程=1；**6 个 worker**（与 P40 无缓存表相同并发）。调度路径 `S`/`SO` 统一传 `l0_budget_s=300.0`（与官方 `sched_eval` 一致）。
- **真实 42 条**：moo3(14) + real22(22) + stress(6)。`P`/`S` 无缓存结果引用 P40 同机无缓存表（P41 已验证 42/42 chosen/fits 不变；另核对 P40 无缓存 `S` chosen 与当前主表缓存 `S` **42/42 一致**），本轮新跑 `SO` 全部 42 条。
  - **计时漂移自检**：`SO` 与 P40 `S` 的 L0 代码与起点完全一致，实测两者 L0 耗时配对中位比 **1.03**（均值比 1.07），说明两次运行机器负载漂移很小，墙钟对比可用。
- **合成 47 条**：`synth_140_20261220.jsonl` 每 3 取 1（规格 §10.1 组 C 固定抽样 `rows[::3]`，47 条）。同一 worker 内依次跑 `P`（prod AUTO）、`S`（默认调度）、`SO`（order_only 调度），每条路径独立 `fc.reset()`，各自计时。
- **`AUTO_FULL_SEARCH`（F）17 条预先声明子集**：真实 4 条 `P` 与 `S`/`SO` 分歧谱（即真实 42 全部 4 条 P 分歧）+ 4 条一致对照；合成 5 条 `P` 分歧谱（即合成 47 全部 5 条 P/S/SO 分歧）+ 4 条干净首轮对照。共 17 条，**穷尽覆盖 89 条基准上所有 P 与调度的 chosen 分歧**（9 条）加 8 条对照。17/17 `search_stages.status = complete`。

## 3. Q4 实测结果

### 3.1 真实 42 条：无缓存墙钟、覆盖率与质量（表内均值单位秒）

| 组别 | n | `P` 均墙钟 | `S` 均墙钟（L0+L1） | `SO` 均墙钟（L0+L1） | `S/P` 比值 | `SO/P` 比值 | L1 池均数 `S` / `SO` |
|---|---:|---:|---:|---:|---:|---:|---:|
| moo3 | 14 | 66.72 | 58.06（21.52+36.54） | 63.21（23.52+39.67） | 0.87 | 0.95 | 21.00 / 19.57 |
| real22 | 22 | 70.90 | 48.94（19.59+29.34） | 48.67（20.15+28.52） | 0.69 | 0.69 | 21.64 / 18.86 |
| stress | 6 | 81.88 | 63.18（20.45+42.72） | 63.15（21.88+41.26） | 0.77 | 0.77 | 21.17 / 19.33 |
| **合计** | **42** | **71.08** | **54.01（20.36+33.65）** | **55.59（21.52+34.05）** | **0.76** | **0.78** | **21.36 / 19.17** |

质量与一致性（真实 42）：
- **chosen 一致**：`S` vs `SO` **42/42**（去掉指纹晋级加分/保送对真实 42 最终 chosen 零影响）；`P` vs `S` 与 `P` vs `SO` 均为 **38/42（90.5%）**。
- **质量指标**（官方 `se.metrics_for` 口径，oracle 参考取 `oracle_policy`）：`S` 与 `SO` 的 `silent_miss` 合计均 **0**、可采纳 recall 均 **14/14、20/20、6/6（共 40/40 有定义样本 100%）**、`regret_bic` 最大均 **4.36 / 5.93 / 0.61**（完全一致）。
- **L0 覆盖与截断**：`SO` 在 42 条上 `cov_evaluated` 均 **76/76**，`l0_trunc` **0**；状态分布 `P`（无缓存 P40 口径，2 条 prod 状态在 P41 后已更新，当前 prod A/B/C 以主表为准）不影响上述 BIC/chosen 指标；`S`/`SO` 状态档无 A/B→C/D 差异导致的召回变化（recall 全等）。

### 3.2 合成 47 条：干净谱慢 8 倍、扩池谱快 20–24%

| 子集 | n | 指标 | `P`（prod 快路径） | `S`（调度默认） | `SO`（纯排序） |
|---|---:|---|---|---|---|
| **干净未扩池**（均 `first_only`） | 22 | 均墙钟 / 中位墙钟 | **5.36 / 4.05 s** | 44.72 / 40.90 s | **42.80 / 39.71 s** |
| | | L0 均 / L1 均耗时 | — | 21.45 / 23.27 s | 21.17 / 21.62 s |
| | | 声明池 / 实际评估模型数 | **30.86 / 3.73** | 76 / 76（L1 池 20.82） | 76 / 76（L1 池 19.09） |
| | | strict / named | 16 / 16 | 16 / 16 | 15 / 15 |
| | | `oracle_tol`（valid） | 22/22（22/22） | 22/22（22/22） | 22/22（22/22） |
| | | 状态 A / B（C/D=0） | **A22** / B0 | A6 / **B16** | A6 / **B16** |
| **扩池**（`P` escalated） | 25 | 均墙钟 / 中位墙钟 | 59.89 / 60.37 s | **48.15 / 51.25 s** | **45.60 / 46.56 s** |
| | | 声明池 / 实际评估模型数 | 31.08 / 27.12 | 76 / 76（L1 池 21.24） | 76 / 76（L1 池 19.44） |
| | | strict / named | 14 / 13 | 14 / 13 | 14 / 13 |
| | | `oracle_tol`（valid） | 25/25（20/20） | 25/25（20/20） | 25/25（20/20） |
| | | 状态 A / B | A12 / B13 | A12 / B13 | A12 / B13 |
| **全部** | 47 | 均墙钟 / 中位 | **34.37 / 29.40 s** | 46.54 / 43.53 s | 44.29 / 40.30 s |
| | | strict / named / oracle_tol | **30 / 29 / 47**（满分47） | **30 / 29 / 47** | 29 / 28 / **47** |
| | | 状态 A / B（C/D=0） | A34 / B13 | A18 / B29 | A18 / B29 |

覆盖与判读要点：
1. 调度 `S`/`SO` 在 47 条合成谱上 **L0 全部 76/76 覆盖、`not_evaluated=0`、L0 超时截断 0**（默认 `l0_budget_s=300` 下充裕）；而 `P` 平均只声明 ~31/76 个候选、干净谱只精拟合 ~3.73 个。
2. **B 态多是“真把等价对手算出来了”而非质量变差**：`P` 在 22 条干净谱上只拟合 ~3.7 个模型，容易在 ΔBIC<6 内没有第二个可用候选而给 A；调度 L1 拟合 ~20 个候选，更常找到近优等价对手判 B。两者 `chosen` 的 `strict` 命中率打平（16/22）、`oracle_tol` 均 22/22。
3. **`S` vs `SO` 唯一分歧 `S016_K2_v5`**：`V-K2-ZARC`（BIC −1375.62）未进入 `SO` 的 L1 池（`SO` 的 L1 池 20 个里没有它，差集分析 `S_l1_only_in_S=['V-K1-ZARC','V-K2-ZARC','V-K3-ZARC']` 正是首轮指纹并集补进来的 3 个模型），`S` 因指纹并集额外拟合到它而选中真值 K2；`SO` 选 `V-K2-ZARC-W`（BIC −1371.93，双方状态均 B，`oracle_tol` 均通过）。合成 47 其余 46 条 `S` 与 `SO` chosen 完全一致。

### 3.3 `AUTO` vs `AUTO_FULL_SEARCH` chosen 差异归因（17 条子集）

17 条子集耗时均值：`F` **57.65 s**、`P` 39.99 s（子集含困难谱）、`SO` 53.09 s；17/17 `search_stages.status='complete'`。
与 `F` 的 chosen 一致数：`S` **17/17**、`SO` **16/17**、`P` **9/17**（子集富集了全部 9 条 P 分歧）。

`P` 与 `F` 不同的 8 条逐条归因：

| 谱 | `P` chosen (BIC) | `F` chosen (BIC) | 归因码与机制 |
|---|---|---|---|
| `MoO3-OER-0.8V` | `N-nested2-R` (−1053.87) | `V-K2-ZARC-Wo` (−1053.23) | **`outside_declared_pool`**：`V-K2-ZARC-Wo` 不在 AUTO 声明池（29 个）内，P 从未声明；F 经 L0 覆盖找到（BIC 差 +0.63，C 内等价改善） |
| `...0V30_65C_4k4_963` | `N-nested1-Wo` (−414.66) | `V-K1-ZARC-Wo` (−414.05) | **`outside_declared_pool`**：不在 31 个声明池内；BIC 差 +0.61 |
| `EIS_state_III_45C02__first` | `V-K1-ZARC-W` (−449.60) | `V-K1-RC` (−443.68) | **`outside_declared_pool`**：`V-K1-RC` 不在声明池内（RC 仅可能经降维插入，候选池未声明）；F BIC 比 P 差 5.92 |
| `stress:EDLC-0.30V` | `N-nested1-Wo` (−414.66) | `V-K1-ZARC-Wo` (−414.05) | **`outside_declared_pool`**：与上一 EDLC 谱同源（不同来源重复曲线），不在声明池内 |
| `synth:S022_K3_v1`（真值 K3） | `T16_bmdrt_nested2` (−1096.83) | `V-K2-ZARC-Ws` (−1100.18) | **`outside_declared_pool`**：`V-K2-ZARC-Ws` 不在 31 个声明池内；F 找到 BIC 好 3.35 的模型 |
| `synth:S118_p40_v7`（p40 无库真值） | `V-K2-ZARC` (−1307.84) | `V-K2-ZARC-Ws` (−1373.44) | **`outside_declared_pool`**：Ws 变体不在 31 个声明池内；F 找到 BIC 好 **65.6** 的模型 |
| `synth:S115_p40_v4` | `V-K2-ZARC` (−712.88) | `V-K1-ZARC-Ws` (−712.85) | **`not_run_early_stop_in_base`**：`Ws` 在声明池内，但 P 只跑了 3 个模型首轮达标即停；**两侧 chosen 的 BIC 只差 0.034**（远小于等价带 6），属等价平局非质量损失 |
| `synth:S121_p3branch_v0` | `P-arcLpar` (−925.32) | `P-arcRL1` (−900.99) | **`base_ch_not_in_F_L1`**：`P-arcLpar` 在 P 内 BIC −925.32 比 F 的 chosen **好 24.3**，但它未晋级进 FULL 的 L1 池（FULL 的 L1“无 cap”指不截断已晋级集合，不是 76 全跑 L1），F 因此没见过这个更优解 |

结论：
- 快路径 `P` 与彻底模式的分歧，**主因就是指纹声明池准入把模型挡在门外（8 条中 6 条）**，调度器 L0 全遍历正是用来消除这类准入漏损的（`S` 在这 17 条上 17/17 对齐 `F`）。
- 同时 FULL_SEARCH 本身也有一条因 **L0→L1 晋级漏掉 `P-arcLpar`** 而错过更优 BIC 解——与 Q15 在 shadow 中看到的「L1 晋级漏优盆地」是同一类现象（见 §5.4），再次说明 L0 之后的晋级规则是下一阶段科学可信度的关键观察点。

## 4. Q4 共存设计方案（指纹降级为排序先验的落地路线）

本轮**不改生产默认 AUTO 路由**，而是给出经实测支撑的共存架构与分阶段切换条件，并交付了可调实验开关：

1. **双速入口长期保留（符合专家“默认快路径 + 显式完整模式，不直接一刀切”）**：
   - **默认快路径**：`models=['AUTO']`（`BMDRT_SCHED=off`）保留指纹首轮短名单 + Q5 早停，保住干净/简单谱 4–5 s 的快速响应；`AUTO_FULL_SEARCH`（Q7）与 `AUTO_SCHED`（全池 L0 调度）作为显式完整/调度模式入口长期可用，不再试图用一个模式同时兼顾 0.4 s 干净谱与 100+ s 复杂谱。
2. **指纹定位收敛**：
   - 在**快路径**里，指纹负责「首轮候选 + 是否扩池」的初筛准入（这是它唯一能比 L0 省 8 倍时间的场景）；
   - 在**调度/深搜路径**里，由全池 L0 接管候选准入，指纹只负责 **L0 评估顺序与预算分配**（`l0_order` 已有此行为）——即长期方向是「调度接管深搜准入、不再维护两套深搜准入池」。
3. **建议的过渡形态（供下一阶段/切 `on` 评审实验，不在本轮上线）**：
   - 「**首轮快路径 → 扩池移交全池 L0 调度**」的混合路线：未触发 `need_escalate` 的干净谱直接按 Q5 早停返回（保住 5.36 s 优势）；一旦触发扩池，不再限制在 ~31 个声明池内扩，而是移交全池 L0（76/76）→ 晋级 L1。合成扩池谱上这有望把扩池分支从 ~60 s 降到 ~46–48 s 且覆盖从 ~31 扩到 76。
4. **指纹在晋级层是否保留小保底（`bonus_union` vs `order_only`）的取舍**：
   - 数据上两者在真实 42 条 100% 等价，`order_only` 还少拟合 ~2.2 个 L1 模型/谱；
   - 在合成上 `bonus_union` 靠首轮保送多救回 1 条 `S016` 真值 K2。因此若未来把调度作为深搜准入主线，**默认建议保留 `order_only` 的纯排序语义定义清晰性，或只保留“首轮池保底 1 席”的极小安全绳而非 5 BIC 加分**（本阶段不实施新规则，留切换评审用 A/B 决定）；`SCHED_FP_PRIOR=order_only` 已可随时开启用于对照。
5. **L2（补起点/邻域）边界**：Q15 指出“L2 先做定向补起点再评估完整 DE”。本轮核实 `fit_sched.py` 当前只有 L0→L1（规格 §8 的 L2 一直未实现）。本阶段**不引入未验证的 L2 与完整 DE**；把 Q15 发现的「L0 晋级漏优盆地」案例（`P-2arc-Win`/`P-2arc-LR` 漏 373/264 BIC）作为后续实现 L2 定向补起点/邻域补查时的首批靶标反例（先定向补起点与邻域 L0 探针，用边际收益/时间评估后再决定是否上 DE）。

## 5. Q15：调度器真实 shadow 观察、落盘闭环与闸门

### 5.1 线上真实存档现状与影子入口接线确认

- 扫描本机三个面板工作区（只读，未改动）：`data/workspace`（7 条）、`p4_service_home/workspace`（4 条）、`app/panel/workspace`（1 条），`shadow_scoreboard.run` 均报 `n_shadow_rows=0`（当前生产 `BMDRT_SCHED=off`，尚未在真实流量上积累 shadow 记录）。
- 代码链路核实：`panel_fitjob` 调 `fit_engine.fit_spectrum(models=['AUTO'])` → `fit_pipeline` 转 `fit_route.fit_spectrum_auto`（`shadow` 模式在此包装）→ `panel_fitjob` 把 `route`（含 `shadow_sched`）与 `coverage` 写入结果 → `panel_state`/`panel_store` 以内容寻址 blob（`workspace/results/<hash>.json`）+ schema 4 索引（`state.json` 存 `_ref`）落盘 → `shadow_scoreboard` 读 `results/*.json` 与旧内联记录并自动跳过无 `fits` 的索引行（不重复计数）。链路设计是通的。

### 5.2 本轮完成的端到端验证（生产入口 + 真实 blob 落盘 + CLI）

脚本：`research/tools/q15_shadow_replay.py`；产物：`q15_shadow_sample.json`、`q15_shadow_replay_rows.json`、`q15_shadow_scoreboard_result.json`、`q15_shadow_scoreboard_cli.json`、独立回放工作区 `research/synth_bank/q15_shadow_replay_ws/`（不触碰任何用户工作区）。

- **样本**：分层抽样 + `real_fullpool_audit` 指纹去重（固定种子 20270102）共 **107 条唯一真实谱**，来自 **8 个物理来源/材料体系**：`zenodo_15422339`（21700 电池）14、`zenodo_15528138`（RECIRCULATE 模组）9、`zenodo_15795175`（电池老化 ID 系列）28、`zenodo_24564758`（INRIM 超容）4、`zenodo_3633835`（EIS_state 电池）25、MoO3 OER/环氧化 14、2EMC 电流系列 9、P4 用户上传工作区 4 条（分来源计数因 manifest 补充去重按标签归并如上，合计 107）。其中前 24 条交错覆盖 24 个细分来源组。
- **生产不变量（验收“shadow 观察不改生产 chosen”）**：前 24 条在 `BMDRT_FIT_CACHE_DIR=''`（无磁盘缓存）下背靠背跑 `off` 与 `shadow`（各自 `fc.reset()` 清内存缓存），**24/24 的生产 `chosen`、`state`、`winner`、`dbic`、逐模型 BIC 映射与 `ranking` 顺序全部完全相同**（`all_prod_same=True`）。除生产 `route` 多出的 `shadow_sched` 字段外，生产逻辑零改动。
- **落盘→记分板闭环**：107 条按 `panel_fitjob` 的字段结构构造（含完整 `route.shadow_sched`），用真实 `panel_store.put` 写内容寻址 blob，`state.json` 只写 schema 4 索引行。结果：
  - 库函数 `shadow_scoreboard.run(workspace=...)` 与官方 CLI 子进程（`shadow_scoreboard.py --workspace ... --json ...`）**汇总完全一致**（`cli_matches_lib=True`）；
  - 扫描记录数 `records_scanned = 107`（blob 107 + 索引 107 但索引无 `fits` 被正确跳过，无翻倍），读取行数 `n = 107`（`dedup_state_index_ok=True`、`lib_n_matches_saved=True`）；
  - 逐行 `prod/shadow` 的 `chosen/state/bic_delta` 与原运行字段核对 **0 不符**（`field_mismatches=[]`）。

### 5.3 发现并修复的线上/离线 L0 预算口径不一致

首轮 107 条回放时，`n_truncated = 7`（6.5%），7 条的 L0 耗时全卡在 **25.2–31.3 s**，`coverage.claim` 出现 `未评估 X 个（超时×X），本次调度被截断`（如 `ID1341` 48 个模型 L0 超时未评估）。

根因：`fit_route._sched_call_kwargs` 不传 `l0_budget_s`，`fit_spectrum_sched` 默认 `l0_budget_s=None` → 走 `fit_sched._time_budget(n_pts)` 的 25–80 s 预算闸；而官方离线主表 `sched_eval._worker` 与 Q4 基准都传 `l0_budget_s=300.0`（几乎不截断）。**若不修，线上开 shadow/on 的覆盖口径会比主表差，观察结论失真。**

修复（已落地）：
- `fit_route.sched_l0_budget_s()` + 常量 `SCHED_L0_BUDGET_S_DEFAULT = 300.0`：`fit_route` 在 `shadow`、`on`、`AUTO_SHADOW` 令牌三条分支调用 `fit_spectrum_sched` 时均显式传 `l0_budget_s`（env `BMDRT_SCHED_L0_BUDGET_S` 可覆盖，≤0 回退原生默认预算）。`BMDRT_SCHED` 默认仍为 `off`，`off` 路径完全不经过这里。
- `fit_sched.res['sched']['l0_budget_s']` 与 `fit_route.sched_summary()['l0_budget_s']` 记录实际预算便于审计。

复验：只重跑那 7 条曾截断谱（其余 100 条原运行未触发预算截断、L0 已完整跑完），断言它们的 prod `chosen` 与 BIC 前后完全一致；复验后全样本 **`n_truncated = 0`**、107 条 L0 未评估数合计 **0**（L0 76/76 全部覆盖）。测试 `tests/test_q15_shadow_budget.py` 2 项锁定默认 300 s、env 覆盖与三种入口转发行为（含 `on` 的进度透传、shadow 不透传进度）。

### 5.4 修复后 107 条真实谱 shadow 记分板基线（存量分层回放口径）

`shadow_scoreboard` 汇总（`q15_shadow_scoreboard_result.json`）：
- 样本 `n=107`，影子运行错误 **`n_error=0`**，L0 截断 **`n_truncated=0`**；
- `same_chosen = 80`（**74.8%**），`changed = 27`（25.2%）；同 chosen 的 80 条 BIC 全部一致（差异 0 条）；
- BIC 方向：变好 **18**、变差 **9**、打平 **71**、无法比较 **9**（9 条 RECIRCULATE 模组谱两侧 `chosen` 均为 `None`）；
- `|ΔBIC|>6`：**19 条**；最大改善 **−2405.01 BIC**，最大恶化 **+372.98 BIC**；
- 状态档（A/B 同档）：改善 **14**，降级 **1**；
- `need_review` 标记 **28 条**（判据为 chosen 不同 / 状态降级 / `|ΔBIC|>6` / 截断的并集，是复核入口而非错误计数；其中包含 BIC 大幅变好的条目）；
- 耗时参考（注意口径混合：前 24 条全量无缓存，其余磁盘缓存开启导致影子 L1 大量复用 prod 缓存）：回放墙钟均 101.8 s/谱（单条记录的总耗时含旧 L0 预算下 7 条的重跑）；`l0_elapsed_s` 均值 22.7 s、`l1_elapsed_s` 均值 12.0 s（缓存复用拉低 L1，不可当无缓存基准用，无缓存调度耗时以 §3.1 Q4 基准为准）。

按 8 个物理来源分解（同一 `shadow_row` 口径）：

| 物理来源组 | n | same_chosen | BIC 变好 / 变差 / 打平 / 未知 | 状态升 / 降 | need_review |
|---|---:|---:|---|---:|---:|
| `zenodo_15422339`（21700 电池） | 14 | **14/14（100%）** | 0 / 0 / 14 / 0 | 2 / 0 | 0 |
| `zenodo_15528138`（RECIRCULATE 模组） | 9 | **9/9（100%）** | 0 / 0 / 0 / 9 | 0 / 0 | 0 |
| `zenodo_15795175`（老化电池 ID 系列） | 28 | **15/28（53.6%）** | 9 / 4 / 15 / 0 | 2 / 0 | 13 |
| `zenodo_24564758`（INRIM 超容） | 4 | 1/4（25%） | 1 / 2 / 1 / 0 | 0 / 0 | 3 |
| `zenodo_3633835`（EIS_state 电池） | 25 | **19/25（76%）** | 4 / 2 / 19 / 0 | 6 / 1 | 7 |
| MoO3（OER/环氧化） | 14 | 13/14（92.9%） | 0 / 1 / 13 / 0 | 4 / 0 | 1 |
| 2EMC（电流系列） | 9 | **9/9（100%）** | 0 / 0 / 9 / 0 | 0 / 0 | 0 |
| P4 上传工作区 | 4 | 0/4（0%） | 4 / 0 / 0 / 0 | 0 / 0 | 4 |
| **合计** | **107** | **80/107（74.8%）** | **18 / 9 / 71 / 9** | **14 / 1** | **28** |

**洞察**：调度的 chosen 分歧高度集中在 `zenodo_15795175`（一致率 53.6%）、P4（0/4，4 条 BIC 全变好）与 EDLC/超容类谱上；在常规 K1/ZARC-L 主导的 21700 单体、2EMC 与 RECIRCULATE 模组谱上 chosen 100% 一致（其中 RECIRCULATE 9 条双方都无解，一致是无解一致而非拟合成功）。用单一总体一致率会掩盖这种来源间差异，后续线上观察必须按来源/体系分层看记分板。

### 5.5 关键分歧根因（抽典型逐条实跑查证）

1. **唯一状态降级 `real22:...EIS_state_VII_25C07__first`（prod A → shadow C，`same_chosen=True`）**：
   - 两侧 chosen 都是 `N-nested2-Qb`，BIC 同为 −613.8863（小数点后 10 位一致）、rwp 同为 9.1555%；
   - 差异来自 **`adopt` 中段侧翼参考池只看本路径已拟合模型**：`sched` 的 L1 池拟合集合与 prod 拟合集合不同，在 `sched` 的 L1 子集里 `V-K3-ZARC-L`（rwp 8.524，mid 0.827 vs chosen mid 1.667，2.02×）满足了 P41 的参考条件并触发 `mid` 门（`adopt gate='mid'`，全谱比仅 1.07）。
   - 含义：**`same_chosen=True` 不代表 `state` 必然一致**；`shadow_scoreboard` 用 `state_dir` 独立监控降级是必要的，且切 `on` 评审时要明确这种“因拟合子集不同引起的 adopt 参考差异”如何定性。
2. **最大两条 BIC 恶化（`ID0059` +372.98、`ID0350` +263.90，均为 A→A）——L0→L1 晋级漏优盆地**：
   - `ID0059` 上 prod 的 chosen `P-2arc-Win` BIC = **−6714.15**、`P_hard=[]`（全过门 A 态），却没进 shadow 的 `l1_pool`（`inL1=False`）；shadow 在它已拟合的 L1 模型里选了 `P-arcRL1`（−6341.17，该模型在 prod 中 BIC 完全相同，说明 L1 拟合本身没问题）。
   - `ID0350` 同构：prod `P-2arc-LR` BIC **−6376.20**、`P_hard=[]`，也未进 L1 池；shadow 只能选池内最好的 `P-arcRL1`（−6112.30）。
   - 根因：**L0 粗拟合（tol 1e-3、nfev 80、3–8 起点）未把 P 族这两个多盆地模型的优质解暴露出来，而 `promote` 的 family/cell/slack/topN/rescue 保底仍把它们漏在 L1 门外**。这正是 Q15 指出“L2 先做定向补起点”要解决的靶标场景，也是切 `on` 前必须收敛的首要技术问题。
3. **大改善案例的两类来源**：
   - **覆盖型（prod 未拟合该模型）**：如 `ID1108`（−2405.01，prod `N-nested2-R` → `V-K2-ZARC-L`）、`ID1166`（−1539.16）、`ID1224`（−1328.28）——shadow 选中的模型在 prod 的 `fits` 中根本不存在（声明池外/早停未跑），调度 L0 覆盖找到了更低 BIC 的拟合。
   - **盆地型（同模型在 L1 换盆地过门）**：如 `holdout ID0500`（−846.12）：`V-K2-ZARC-W` 在 prod 中 BIC −6788.19 但硬门 `Rs 标准误 ±107%`、`R1 标准误 ±70%` 被硬剔；在调度 L1 中它以 BIC −6764.20 落入另一盆地且 `S_hard=[]` 全过门，成为可采纳解当选（prod 则选了 BIC 只有 −5918 的 `N-nested1-Ws`）。这提示**同一模型的不同局部盆地可辨识性截然不同**，起点/盆地多样性价值很大。

### 5.6 Q15 闸门裁决与线上 shadow 操作方式

- **裁决**：`BMDRT_SCHED` 默认维持 **`off`**，不切 `shadow`、更不切 `on`。
  理由：① 符合专家 Q15「shadow 先行，不默认 on」；② Q17 要求线上自然新增 ≥50–100 条多样真实谱观察，当前线上存档为 0 条带影子，本轮回放只是存量回放基线；③ 回放仍见双向大 BIC 波动（−2405 / +373）、1 条 A→C 与 L1 晋级漏优盆地实证，证据未收敛。
- **想在线上做 shadow 观察的正确打开方式（不改代码）**：
  - 全局开影子：启动面板前设环境变量 `BMDRT_SCHED=shadow`（只影响纯 `['AUTO']` 请求的包装逻辑；生产 AUTO 照常跑并保存，再追加跑影子，只写 `route.shadow_sched`；L0 预算默认 300 s 对齐主表）；
  - 仅对部分批次/实验开影子而不设全局环境变量：请求令牌用 `models=['AUTO_SHADOW']`（Q7 已支持，`env=off` 下同样只写 `shadow_sched` 不改判决，与 `BMDRT_SCHED` 解耦）；
  - 查看记分板：
    `runtime/python.exe research/tools/shadow_scoreboard.py --workspace <工作区目录> --json <输出.json>`（或直接跑不带 `--workspace` 读默认面板工作区；重点看 `n_state_regress`、`bic_worse` / `big_delta_tags`、`n_truncated`、`need_review_n`）。
- **运维成本提示**：当前 `shadow` 是**同步串行追加**在 prod AUTO 完成之后（不透传前端进度回调，进度条不倒退，但最终返回要等影子跑完）。24 条无磁盘缓存背靠背实测：纯 prod 均 **58.09 s**，shadow 模式总耗时（prod+影子）均 **84.50 s**——即开启 shadow 后用户单谱平均多等约 **26.4 s（+45%）**。若担心交互体验，后续可改为后台异步影子作业（本轮未改调度执行结构）。

## 6. 第二阶段状态盘点（不夸大完成度）

- 已闭环：Q5 早停重写（P38）、Q7 `AUTO_FULL_SEARCH`/`AUTO_SHADOW`（P38）、Q14 C4 同机 3 轮复测（P37）、Q6 二档证据扩池（P40）、本轮 **Q4 指纹排序先验方案与实测共存设计**（P42）与 **Q15 真实谱 shadow 基线、L0 预算口径修复、落盘记分板闭环与 default-off 闸门裁决**（P42）。验收点「全池 L0 与快路径耗时/覆盖率数据落地」「AUTO 与 FULL_SEARCH chosen 差异可解释」「shadow 观察不改生产 chosen」本轮均已落地。
- 仍保留未闭环项（如实标注，未在本轮扩范围实施）：
  - **K2 内部共线剪 K3 的候选级剪枝合理性专题**（Q14 延伸交付项，P37 只完成了 C4 计时复测）；
  - **Q17 线上自然新增 ≥50–100 条真实谱的 shadow 观察期**（需真实使用持续积累；当前本地用户工作区只有 12 条历史存档）；
  - 调度器 **L2 定向补起点**（含 Q15 发现的 P 族晋级漏优盆地反例）尚未实现，完整 DE 按 Q15 明确延后。

## 7. 代码、测试与文件清单

| 类型 | 文件 | 说明 |
|---|---|---|
| 代码（新增开关/默认不变） | `app/panel/fit_sched.py` | `fp_prior_mode()`、`params()['fp_prior']` 与 `order_only` 下 `fp_bonus=0`；`promote` 支持纯排序模式；`res['sched']` 记录 `fp_prior` 与 `l0_budget_s` |
| 代码（Q15 预算口径修复） | `app/panel/fit_route.py` | `SCHED_L0_BUDGET_S_DEFAULT=300.0`、`sched_l0_budget_s()`；`shadow`/`on`/`AUTO_SHADOW` 调 `fit_spectrum_sched` 默认传对齐预算（env `BMDRT_SCHED_L0_BUDGET_S` 可改）；`sched_summary` 增记 `l0_budget_s` |
| 新增测试 | `tests/test_q4_fp_prior.py`（3 项）、`tests/test_q15_shadow_budget.py`（2 项）、`tests/run_all.py` | 已注册 core；核心全套 **223 通过 / 0 失败**（157.8 s） |
| 基准/回放工具与数据 | `research/tools/q4_fp_sched_bench.py`、`q4_fp_sched_analyze.py`、`q15_shadow_replay.py`；`q4_fp_sched_bench.json`、`q4_fp_sched_summary.json`、`q15_shadow_sample.json`、`q15_shadow_replay_rows.json`、`q15_shadow_scoreboard_result.json`、`q15_shadow_scoreboard_cli.json` | 独立回放工作区 `research/synth_bank/q15_shadow_replay_ws/` 可按官方 CLI 复查 |

回滚汇总：
- `SCHED_FP_PRIOR` 不设即 `bonus_union`（现状）；
- `BMDRT_SCHED` 不设即 `off`（现状）；
- `BMDRT_SCHED_L0_BUDGET_S=0` 可恢复 `fit_spectrum_sched` 内部原生 25–80 s 预算闸（仅影响 shadow/on 影子预算，不影响 prod off）。

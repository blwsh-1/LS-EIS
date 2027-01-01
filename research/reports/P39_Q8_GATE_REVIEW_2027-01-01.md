# P39：Q8 `review_required` 硬门定向复核与三态诊断（2027-01-01）

## 1. 实现内容

### 1.1 复核范围与触发（`fit_decide.py`，纯函数）

- 策略常量 `GATE_REVIEW_POLICY = 'gate_review_v1'`；阈值全部纳入 `rule_fingerprint()`：
  - `GATE_REVIEW_DBIC_MIN = 6.0`（候选 BIC 比 BIC 最优可采纳模型好 ≥6）；
  - `GATE_REVIEW_RWP_GAIN_MIN = 0.03`（或候选加权 Rwp 比 BIC 最优可采纳模型相对低 ≥3%）；
  - `GATE_REVIEW_MAX_MODELS = 2`（单次 `fit_spectrum` 调用最多复核 2 个，按 BIC 升序）；
  - `GATE_REVIEW_MAX_PER_SPECTRUM = 3`（单谱跨全部批次累计最多复核 3 个）；
  - 起点预算 `max(GATE_REVIEW_MIN_STARTS=16, 2*原起点数)`，封顶 `GATE_REVIEW_MAX_STARTS=32`。
- **可复核硬门**（仅 3 类与起点预算/盆地/局部可辨识相关）：
  `多起点不稳`、`优化未收敛`、`R* 标准误 ±…%`。
- **不复核的结构性/物理硬门**：Q/CPE/R/Rs 贴界、Rs 偏差、τ 间距重合退化、弧尾外推、
  扩散顶替（usurp）、C4/前瞻剪枝跳过等。只要候选 `hard` 里含任一非可复核项，直接不进入
  复核（记入 `skipped_nonreviewable`）。**任何硬门阈值都不放宽。**
- 参考基准取 **BIC 最小的过硬门候选 `best_adm`**（不用带简约优先的 `chosen` 当参考，
  避免把仅与 chosen 同带但不如 best_adm 的模型也拉来复核）。无可采纳候选时按 BIC
  顺序对可复核候选做 `no_admissible` 复核。
- 已在 `fits[m]['gate_review']` 留有记录的模型不重复复核；`prefit` 深拷贝会把记录
  带到下一批，因此跨批次天然去重。

### 1.2 复核执行（`fit_pipeline._run_gate_review`）

- 位置：`fit_pipeline.fit_spectrum` 在 `_de_check_top` 与首次 `decide()` 之后运行
  （仅 `auto=True` 且开关开启；手动指定模型 `auto=False` 不跑）。
  AUTO 首轮/批一/批二、调度 L1、手动池都走这一入口，自动覆盖。
- 方式：`fit_one_cached(w, z, m, n_starts=n_rev, seed=model_seed(m)+200000,
  diag=True, p0_extra=[原最优 p])`——用全新 seed 加起点探索，同时把原最优解作为精修
  初值；完整 L1 预算（不降 tol / max_nfev，不走 C4/前瞻跳过）。
- 判定：用 `candidate_gate`（ctx 与 `decide` 同口径）对复核解重算全部硬门：
  - `outcome='rescued'`：仅当**全部**硬门通过且 BIC 有限，才替换 `fits[m]`
    （标 `gate_reviewed=True`）并重新跑一次权威 `decide()`；`chosen` / `state`
    （经 `_attach_state`）/ `adopt` / `equivalent` 自动按新池重算。
  - `outcome='still_rejected'`：**不替换原拟合**，保留原 chosen 与原剔除结论，只把复核
    证据写进 `fits[m]['gate_review']`。
  - 异常记 `outcome='error'`，不影响原判决。
- 回滚：`BMDRT_GATE_REVIEW=0`（或 false/no/off）完全关闭，不写任何 `gate_review` 字段。
  默认开启。

### 1.3 三态输出（`dec['gate_review']`）

每次 `auto=True` 拟合都输出：

| 字段 | 含义 |
|---|---|
| `best_fit` | 全池 BIC 最优拟合（不论硬门）：`{model, bic, rwp_w, hard}` |
| `best_admissible` | 通过全部硬门的候选中 BIC 最低者（`{model, bic, rwp_w, hard=[]}`，可为 None）；最终 `chosen` 另列于 `chosen`（因 ΔBIC<6 简约优先可与 best_admissible 不同） |
| `review_candidate` | 首个复核对象模型名（无复核则 None），另附 `review_candidates` 全列表 |
| `candidates` | 逐候选复核档案：`outcome`（rescued / still_rejected / error）、`triggers`、`before`/`after`（bic/rwp_w/hard/rel_se/frac_best）、`n_starts`（实跑）与 `n_starts_planned`、`cache_hit`、`wall_s` |
| `n_reviewed` / `n_rescued` / `rescued_models` / `wall_s` | 汇总计数与本次复核耗时 |

并在 `dec['gates'][m]['review']` 写入该候选的复核结论（供候选卡片/导出直接读取），
`dec['reason']` 在有复核时附简短中文说明。

## 2. 测试与回归

- 新增 `tests/test_gate_review.py`（6 项，注册进 `tests/run_all.py` core）：
  可复核硬门分类、BIC/Rwp 触发阈值与参考选择、无 admissible 分支与去重、
  rescue 替换并重跑 decide、still_rejected 保留原解且跨批次不重复调用拟合、
  env 开关回滚与三态字段齐全、整谱累计 3 个预算上限。
- **核心全套 `tests/run_all.py`：212 通过 / 0 失败（154.1 s）**（Q5 后为 206）。

## 3. 合成 140 结果

产物：`research/synth_bank/route_auto_synth140_20270101_q8.json`
（`route_prod_eval.py --synth --workers 7`，0 error，wall 163.2 s——大量命中磁盘缓存）。

| 指标 | Q5 基线（同版指标脚本） | Q8 默认开 | 备注 |
|---|---:|---:|---|
| strict / 等价拓扑 | 83/140（59.3%） | **85/140（60.7%）** | 见下方归因说明 |
| strict_named | 80 | 82 | 同上 |
| 同族 | 110（78.6%） | **111（79.3%）** | |
| oracle_best_topology | 87（valid 87/122） | **89（valid 89/122）** | |
| oracle_tol | 139/140（valid 121/122） | **140/140（100%，valid 122/122 = 100%）** | 最后 1 条漏容差 S076 被救回 |
| 可辨识真值 strict（94 条分母） | 73/94（77.7%） | **75/94（79.8%）** | |
| 状态 A/B/C/D | 99 / 41 / 0 / 0 | 97 / 43 / 0 / 0 | C/D 仍为 0 |

**严格归因（避免把缓存冷热差异算成 Q8 功劳）**：两批之间 chosen/state 不同的共 3 条，
随后用 `gate_review_probe.py` 对它们在固定缓存下做 ON/OFF 紧邻配对：

1. **`S076_arc3RL_v5`（Q8 真实贡献，chosen 改变）**：
   - OFF：`P-arcRL` A（rwp 0.6072，BIC −1291.54）；当时 `P-3arcRL` 原拟合 BIC −1337.16、
     rwp 0.4747，硬门 `R1 标准误 ±57%` 被剔。
   - 复核：R1 SE **57% → 3.05%**，所有硬门通过，`after` BIC **−1341.94**、rwp **0.4655**。
   - ON：chosen `P-3arcRL` **A**（rwp 0.4655），同时贡献 1 条 strict 与 oracle 最优拓扑命中；
     Q5 全 140 条中唯一未达 oracle 容差的就是 S076（0.6072 vs oracle 0.4655），救回后
     **oracle 容差达 140/140（有效集 122/122）100%**。
2. **`S069_arcRL_v8`（Q8 真实贡献，chosen 不变、state A→B）**：
   - 复核救出 `P-3arcRL`（原 R1 SE ±258%、R3 SE ±151% → 复核后 R1 5.1%、R3 1.8%，
     全硬门过，rwp 1.1773 → **1.1442** 优于 P-arcRL 的 1.2157，但 BIC −741.52 比
     P-arcRL −744.80 差 3.28，在 ΔBIC<6 带内）。简约优先仍选 `P-arcRL`，但因多了一个
     竞争候选，状态从 A 变为 **B（不可区分）**——符合“竞争带如实表达歧义”的口径。
3. **`S068_arcRL_v7`（非 Q8 贡献）**：Q5 批为 `V-K3-ZARC A`，Q8 批为 `P-arcRL B`；
   但固定缓存下 OFF 与 ON 紧邻连跑两次都得到 `P-arcRL B`（`n_rescued=0`、chosen/state
   与 OFF 完全一致）。差异来自底层拟合在磁盘缓存冷/热路径下的既有复用差异，**不是 Q8 改动**。
   因此严格说 Q8 对 synth140 的净效果：**chosen 改好 1 条（S076）、因竞争候选增加 A→B 1 条
   （S069）、0 条质量变差**；表观的 strict +2 里另 1 条是缓存路径变化带来的（同样 A→B）。

## 4. 真实谱 36 条 ON/OFF 配对（real22 22 + MoO3 14）

产物：`research/synth_bank/gate_review_probe_real36.json`
（`research/tools/gate_review_probe.py --dataset real --tag real36 --workers 7`，7m11s）。

| 指标 | 数值 |
|---|---:|
| 触发过复核的谱 | **16/36**（44.4%） |
| 复核候选总数（整谱 cap=3 落地前的记录） | 31 |
| outcome 分布 | **still_rejected 30 / rescued 1** |
| chosen 变化（ON vs OFF） | **1/36**（另 35 条逐位不变） |
| state 变化（ON vs OFF） | **0/36** |
| chosen BIC 变差的谱 | **0/36** |
| 复核总真实计算耗时（0 缓存命中） | 103.5 s |
| 平均每谱摊销复核耗时 / 触发谱均耗时 | **2.88 s/谱** / 6.47 s/触发谱 |

- **唯一 rescue**：`EIS_state_IX_35C01__first` 的 `N-nested2-R`——原拟合 BIC **−811.44**
  （优于原 chosen `T16_bmdrt_nested2` 的 −801.87 达 9.6），原硬门是
  `多起点不稳（最优起点占比 0.40）`。复核 16 起点后落在**同一最优解**（BIC −811.444 不变），
  但 `frac_best` 从 **0.40 → 0.625**（≥0.5）通过可复现硬门 → 重新被采纳为 chosen
  （BIC 改善 9.6，state 仍 C，C 的其它残差/采纳原因未变）。
- **关键科学验证：30 个 `still_rejected` 加唯一 rescue，共 31/31 个复核候选都收敛回
  `|BIC_after − BIC_before| < 0.01` 的同一极小值**。真实数据上**没有一个是靠加起点把
  SE 门槛“洗过去”的**（大量 SE 超限候选只跑 4 个起点就因全落同盆地提前停止，R1 SE 仍
  ±60%~±25000%）；复核的作用是把“可能只是起点不够”与“该解本身就不可辨识/不可复现”
  区分开，用证据坐实原硬门判决。
- 注：记录里的 `n_starts` 多为 4 是 `fit_one` 提前停止（前 4 起点一致且残差达标即停）后的
  **实跑**起点数，计划起点为 16–20；新版已同时记录 `n_starts_planned` 与 `n_starts`。

## 5. 复现与回滚

- 复现测试：`runtime\python.exe tests\run_all.py`（core 含 `test_gate_review.py`）。
- 复核探针：`runtime\python.exe research\tools\gate_review_probe.py --dataset real --tag real36`。
- 回滚默认行为：`set BMDRT_GATE_REVIEW=0`（进程内即时生效，无需重启其它配置）。

# B-3.2.5 第一批执行器定点修订报告

基线：`844104c`（初审「有条件通过，暂不批准执行」）
本轮范围：只改执行器 `tools/run_b325_batch1.py`，新增针对性测试与本报告。
**未启动拟合，未运行 `--execute`，未运行 101 条全量回归，未修改生产代码、矩阵 JSON、冻结阈值或判据。**

---

## 1. 参数恢复增加 C 误差（必修 1）

原 `evaluate_axes()` 只产出 `R_rel / tau_rel / n_abs`，`tol_C_percent`
虽在矩阵和设计说明中登记，却没有进入 `par_ok`，属于「写了阈值但没执行」。

修订：

- 新增 `c_error_of(truth_arc, fit_arc)`：仅当**两侧都有显式 C**（RC↔RC）时计算
  `C_rel = |C_fit − C_true| / |C_true|`；ZARC 侧无 C 元件，或真值/拟合两侧
  类型不同，记 `C_applicable=False` 并写明 `C_reason`，不拿 τ/R 反推值冒充显式 C。
- 每个 `param_error[arcN]` 现在包含 `C_rel / C_applicable / C_reason`。
- `par_ok` 判定加入 `C_rel <= tol_C_percent/100`。

**负对照（测试 01）**：R 误差 2.9%（门 3%）、τ 误差 4.9%（门 5%）均通过，
但 C 误差 8.03% > 5% → `par_ok=False`、`verdict=FAIL`。证明 C 门槛确实单独生效。
**正向对照（测试 02）**：R −1%、C +1% → `par_ok=True`、`verdict=PASS`，避免一刀切误杀。

---

## 2. 修复 `omitted` 掩盖参数失败（必修 2）

原逻辑是「有省略就 `par_ok='omitted'`，完全跳过已匹配弧的误差检查」，
于是保留弧 R 偏 30% 也可能拿到 `ACCEPTED_SIMPLIFICATION`。

修订后的顺序：

1. 全部成功匹配的弧先按 R / τ / C（适用时）/ n（适用时）逐项过门；
2. 任一已匹配弧超限 → `par_ok=False`；
3. 仅当「存在省略弧」且「所有已匹配弧均通过」→ `par_ok='omitted'`；
4. 一条都没匹配上却声称简化成功 → `False`（熔断兜底）；
5. `omitted_truth_arcs` 原样保留，省略弧永不记为恢复成功。

**负对照（测试 03）**：两真值弧、chosen 只保留一条且 R 偏 50%，
`omitted_truth_arcs` 长度 1，但 `par_ok=False`、`verdict=FAIL`。
**正向对照（测试 04）**：同样有省略，保留弧 R/τ/C 全准 →
`par_ok='omitted'`、`verdict=ACCEPTED_SIMPLIFICATION`。

---

## 3. `tau_sep_min_dec` 核验与补检查（必修 3）

生产实现逐行核对（`D:\bmdrt_fit\panel\fit_engine.py`，只读）：

- `_tau_list()` @1478-1482：`ids = R\d+ 且 Q{i}/n{i} 同时存在`，τ=(R·Q)^(1/n)；
- `decide()` @2077-2081：
  `tau_sep = max(log10(max(taus)/min(taus)), 0)`（仅 len≥2 且 min>0，否则 NaN）；
  `len(taus)>=2 and isfinite(tau_sep) and tau_sep < 0.5` → 追加 hard gate；
- @2106-2107 把 `tau_sep` 与 `hard` 一起放进 `dec['gates'][model]`。

结论：**生产 hard gate 已执行 0.5 dec 阈值**，但适用条件有限（混合拓扑的
`_tau_list` 按索引配对会拼出跨弧伪 τ；纯 RC 无 Q/n → NaN → 门不生效）。
冻结矩阵 `tau_sep_min_dec=0.5` 与生产值一致，`tau_sep_when_nan=record_only`。

执行器新增 `tau_sep_check()`：

- 用**生产同款 `_tau_list`** 在 chosen 参数上复算 `tau_sep`；
- 读取 `dec['gates'][chosen]['hard']` 中的 τ 门，确认执行器确实读到了生产判决；
- 用矩阵冻结的 `tau_sep_min_dec` 独立复算，`executor_gate_triggered` 与生产门
  不一致时追加 hard（fail-closed）；
- NaN 或单弧：`applicability='not_applicable'`、`handling=record_only`，不补门，
  也**不**把它当成已通过；其他 hard 门照常生效；
- 落盘 `notes.tau_sep` 含 `tau_ids / threshold / production_hard_gate /
  executor_gate_triggered / consistent`，并注明跨弧伪 τ 风险只记录不修复。

**测试 05**：tau_sep=0.2 dec，生产 hard 存在 → 执行器读取到、复算一致、`id_ok=False`。
**测试 06**：纯 RC → `tau_sep=NaN`、record_only、`id_ok=True`；再注入一个非 τ hard
门后 `id_ok=False`，证明 NaN 不会吞掉其他门。

---

## 4. `effective_path` 不再固定为 None（必修 4）

新增 `effective_path_of(dec)`，**只从决策载荷中的证据判定，不从 chosen 名称反推**：

| 证据 | 记录路径 | `determinate` |
|---|---|---|
| `dec.gates['zarc_rc_reduction']` 存在 | `hook_zarc_to_rc_reduction` | True |
| `reason` 含 `ZARC→RC 降维` 且同时含 `n>0.97` 与 `ΔBIC=` | `inline_bic_reduction` | True |
| `reason` 含降维但缺区分证据 | `zarc_to_rc_reduction_unspecified` | False |
| 无任何降维标记（即使 chosen 是 RC） | `no_reduction_evidence` | False |

落盘位置：`metrics.notes.effective_path` 与 `metrics.notes.effective_path_detail`
（含证据原文、不可判定原因）。**测试 07** 覆盖三种路径，特别验证裸 `V-K1-RC`
不会被反推成内联降维。

---

## 5. 针对性测试结果

命令：`python tools/test_b325_batch1_acceptance.py`

| # | 测试 | 结果 |
|---|---|---|
| 01 | C 超限负对照（R/τ 过、C 8.03%>5%） | PASS，`par_ok=False`、`FAIL` |
| 02 | C 在限内正向对照 | PASS，`par_ok=True`、`PASS` |
| 03 | 有省略 + 保留弧 R +50% 负对照 | PASS，`par_ok=False`、`FAIL` |
| 04 | 有省略 + 保留弧全准正向对照 | PASS，`par_ok='omitted'`、`ACCEPTED_SIMPLIFICATION` |
| 05 | tau_sep=0.2 dec 有限硬门 | PASS，生产门被读取、复算一致、`id_ok=False` |
| 06 | tau_sep=NaN record_only + 非 τ 门仍生效 | PASS |
| 07 | effective_path 按证据判定、不按模型名反推 | PASS |
| 08 | 矩阵 17 例 / 预检契约未变 | PASS |

合计 **8/8 通过**，测试全程未调用 `fit_spectrum()`。

默认预检复跑：

```
preflight: PASS cases=17  fit_calls=0
T4ab: sha1_equal=True array_equal=True same_object=True
T4 negative control: equal_to_shared=False
```

17 例观测哈希、T4 数组复用及其负对照与上一提交一致。

---

## 6. 未改动清单

- 生产代码 `D:\bmdrt_fit\panel\*`：只读核对，零修改；
- `B325_test_matrix_batch1.json`：17 例、真值参数、候选池、`rwp_max`、
  `tol_R/tau/C/n`、`rel_se/tau_sep/frac_best`、四轴与 `verdict_policy` 全部未动；
- `make_b325_matrix_batch1.py`：未动；
- 未执行 `--execute`，未运行 101 条全量回归。

**下一步：等待人工复审；批准后才可启动 17 条真实拟合。**

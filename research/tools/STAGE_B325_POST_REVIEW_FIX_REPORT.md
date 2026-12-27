# B-3.2.5 第一批复核后定点修订报告

基线：`854e381`（第一批「有条件通过」，不批准第二批）
本轮范围：只修评价器与补审计证据。
**未重跑 17 条拟合，未进入第二批，未运行 101 条全量回归；未修改生产代码、矩阵、冻结阈值或判据。**

---

## 1. n 误差评价方向不对称（已修）

原 `evaluate_axes()` 对 ZARC 真值→RC 拟合直接把 `n_abs` 置 `None`，静默跳过 n 检查。
这会在 ZARC→RC 简化方向上漏掉「真值 n 远离 1 却被判参数恢复通过」的情况。

修订后的分支（三条方向都显式记录 `n_rule`）：

| 真值 → 拟合 | 规则 | `n_abs` |
|---|---|---|
| RC → ZARC | 拟合 n 与理想值 1 比较（保留原逻辑） | `abs(fit_n − ideal)` |
| ZARC → ZARC | 拟合 n 与真值 n 比较（保留原逻辑） | `abs(fit_n − truth_n)` |
| **ZARC → RC** | **真值 n 与理想值 1 比较（新增）** | `abs(truth_n − ideal)` |

新增分支使用矩阵中已冻结的 `par_rules.n_ideal_value` 与 `tol_n_abs`，
**没有改矩阵字段、没有新设阈值**。若 ZARC 真值本身缺 n，则记
`n_rule='not_applicable: ZARC 真值缺少 n，无法评价简化方向'`，不静默视为通过。
每条 `param_error[arcN]` 现在都有 `n_rule` 字段，可审计实际采用的规则。

---

## 2. 双向负对照测试（已补）

在 `tools/test_b325_batch1_acceptance.py` 新增 4 项，全部使用手工假判决载荷，
**不调用真实拟合**：

| # | 场景 | 期望 | 结果 |
|---|---|---|---|
| 11 | RC 真值 → ZARC 拟合，n=0.99（≤0.02） | `n_abs=0.01`，`par_ok=True` | PASS |
| 12 | RC 真值 → ZARC 拟合，n=0.90（>0.02） | `n_abs=0.10`，`par_ok=False`、`FAIL` | PASS |
| 13 | ZARC 真值 → RC 拟合，真值 n=0.99 | `n_abs=0.01`，规则含 `truth ZARC -> fit RC`，`par_ok=True` | PASS |
| 14 | ZARC 真值 → RC 拟合，真值 n=0.90 | `n_abs=0.10`，不因拟合无 n 而跳过，`par_ok=False`、`FAIL` | PASS |

合计：验收测试 **14/14 通过**，调用审计测试 **6/6 通过**，
默认预检仍 `PASS cases=17 fit_calls=0`，T4ab 数组复用与负对照不变。

---

## 3. 执行来源审计（事后补充，明确标注）

新增 `source_audit()`：之后每次 `--execute` 在结果 JSON 的 `source_audit` 字段
记录执行开始时实际加载的模块与仓库状态：

- `fe_file`：实际加载的 `fit_engine.__file__`；
- `fe_sha256`：该文件的 SHA256；
- `git_head`：执行仓库 HEAD；
- `git_status_porcelain`：工作区状态；
- `captured_at` 与 `note`：记录时刻及语义说明。

**第一批执行时没有记录这些字段，无法恢复当时状态，因此没有伪造。**
本轮用 `python tools/run_b325_batch1.py --source-audit` 生成独立事后补充文件
`tools/B325_batch1_source_audit_posthoc.json`，其 `note` 明确写为
「事后补充：第一批 17 条拟合已完成，无法恢复执行当时状态……不得伪称为执行当时记录」。
该文件当前记录：

| 字段 | 值 |
|---|---|
| `fe_file` | `D:\bmdrt_fit\panel\fit_engine.py` |
| `fe_sha256` | `c9d0a5855de56c4c9ae2a28ab1add0d15176943bf797e935289d115ba80edcc6` |
| `git_head` | `854e381fe54cbbac2a977d0281fe0cf41773b7a7` |
| `git_status_porcelain` | 生成时 3 个 `tools/` 文件为本轮待提交修改 |
| `captured_at` | 生成时刻（事后） |

新增测试 06 验证上述字段完整（`fit_engine.py` 路径、64 位 SHA256、40 位 HEAD、
工作区状态字符串与 note）。

---

## 4. 报告措辞澄清与结果保留

`STAGE_B325_REPORT_BATCH1.md` §4 已补明：
执行器复制 `snap` 后传 `snap.real` / `snap.imag`；`same_object=True` 只证明缓存中的
复数观测对象相同，**不表示两次 `fit_spectrum()` 收到同一个 Python 数组对象**；
两次数值样本一致已足以支持比较。

保留且不改动：

- `tools/B325_batch1_results.json`：SHA1 仍为
  `c0d32156a32d43766f14fa70659572732e8987ae`（本轮未触碰）；
- `tools/B325_batch1_results_run1_arcbug.json`：首轮缺陷证据原样保留。

---

## 5. 结论与边界

第一批 17 条真实拟合结果继续有效，17/17 PASS 的统计不变；
本轮修的是**评价器在下一批简化方向上的漏检风险**，并补了来源审计能力。
`effective_path` 在本批仍全部 `no_reduction_evidence / determinate=False`，
**ZARC→RC 简化与拒识/回退仍未被验证**。

未重跑拟合，未进入第二批，未改生产代码、矩阵、阈值或判据，未跑 101 条回归。
等待复核；本轮不视为第二批批准。

---

## 6. 最终边界补强：ZARC 真值缺 n + RC 拟合 fail-closed

复核指出最后一个缺口：`ZARC 真值 → RC 拟合` 且真值缺 n 时，虽然 `n_rule` 标为
`not_applicable`，但 `_arc_passes()` 对 `n_abs=None` 一律放行，仍可能 `par_ok=True`。

本轮修复：

- 新增 `n_fail_closed` 字段，仅在该分支且真值 n 缺失时置 True；
- `_arc_passes()` 增加 `not v.get('n_fail_closed', False)`：
  该弧即使 R/τ 全准也判失败，`par_ok=False`；
- `n_abs` 保持 `None`（不伪造误差数值），`n_rule` 明确写
  `not_applicable: ZARC 真值缺少 n，无法评价简化方向`；
- RC↔RC 等本来不需要 n 的情况不设该标志，行为不变（测试 02 仍 PASS）。

新增测试 15（假判决载荷、无真实拟合）：ZARC 真值缺 n、RC 拟合 R/τ 完全正确，
断言 `n_fail_closed=True`、规则含缺失原因、`par_ok=False`、`verdict=FAIL`，
结果为 PASS。

合计：验收测试 **15/15 通过**，调用审计测试 **6/6 通过**，
默认预检仍 `PASS cases=17 fit_calls=0`。第一批结果 JSON 未改动
（SHA1 仍 `c0d32156a32d43766f14fa70659572732e8987ae`），
未重跑 17 条拟合，未进入第二批，未跑 101 条全量回归。

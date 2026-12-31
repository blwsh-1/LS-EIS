# P34：指标拆分 + 真值分层标签 + universe 一致性（2027-01-01 夜间静默项）

本批均为纯离线/结构脚本，不拟合、不跑测试集。

## 1. Q1 三指标拆分（`research/tools/synth140_hit_metrics.py`）

在当前 2026-12-31 AUTO 结果（`route_auto_synth140_20261231.json`）上：

| 指标 | 值 |
|---|---:|
| strict / equivalent_topology（结构等价类命中） | **83/140（59.3%）**，可命中上限 130 |
| strict_named（规范库名精确命中） | 80/140（57.1%）；差的 3 条 = p39 选 `T17_bmdrt_nested1`（等价别名） |
| oracle_best_topology（= oracle 最优模型的等价类） | 88/140（62.9%）；有效 oracle 88/122 |
| oracle_tol（容差内，任意拓扑） | 139/140（99.3%）；有效 121/122（99.2%） |
| oracle 容差内但拓扑不同 | 51 条 |
| 同族 | 109/140（77.9%） |

新增输出字段：`strict`（保留原键）、`strict_named`、`equivalent_topology`、
`oracle_best_topology`、`oracle_tol_diff_topology`、`labels`（按真值标签分组）、
`per_circuit.strict_named`、`rows[*]`（named/equiv/oracle_best_topology/label）。
旧字段（`family/oracle_tol/oracle_tol_valid/states/by_family/per_circuit`）保持向后兼容。

## 2. Q3 真值分层标签（`research/tools/synth_truth_labels.py` → `synth_truth_labels.json`）

规则（优先级从高到低）：`no_library_model > gate_rejected_truth > boundary_truth >
window_limited_truth > topology_ambiguous_truth > identifiable_truth`。

| 标签 | 条数 | 说明 |
|---|---:|---|
| `identifiable_truth` | 94 | 可辨识真值（主 strict 分母） |
| `gate_rejected_truth` | 26 | 库内等价真值模型被硬门剔除（K3 4、nested1 6、p03 2、p3branch 8、pads 5、arc3RL 1；取 `x_integrated_eval.json` fits） |
| `topology_ambiguous_truth` | 10 | p39：universe 内 `P-arcLpar` 与 `T17_bmdrt_nested1` 结构等价（参数化不同） |
| `no_library_model` | 10 | p40（唯一真库缺口，不进主 strict 分母） |
| `boundary_truth` / `window_limited_truth` | 0 | 取 `synth_truth_bounds_audit.json` 新口径（Track1 后无贴界） |

主 strict（可辨识真值 94 条）：**73/94（77.7%）**（named 同为 73）；说明把真值本身
门控/库缺口/别名歧义分开后，可辨识部分的拓扑恢复率约 78%。

## 3. Q12/Q13 结构审计 + universe 一致性

- `research/tools/equiv_audit.py` / `equiv_audit.json` / `P33`（见前）；
- 新增 `research/tools/universe_consistency.py` → `universe_consistency.json`：
  `universe_id=univ_v0:48ac155fb054`、76 规范模型、0 error；
  唯一告警：universe 内未折叠重复 `['P-arcLpar','T17_bmdrt_nested1']`（需按别名方案处理）；
  非别名且不在 universe 的族属模型 0 个。
- 别名/参数映射方案：`docs/等价关系与别名方案_2027-01-01.md`。

## 4. 夜间未做（留给白天，避免拟合噪声）

- Q2 真实 64 条全池审计（需要大量拟合）；
- Q5/Q7 早停与全池 L0 耗时实测（需要拟合）；
- Q14 C4 同机配对复测（需要拟合）；
- 任何修改默认 `equivalent_of` / 候选池折叠的代码（需回归测试后再落）。

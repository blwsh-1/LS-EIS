# T8-d 生产钩子只读接口审计报告

基线：`6eb8eab` → 本轮修订。
范围：**只读**核实 `D:\bmdrt_fit\panel\` 中的生产代码，不修改任何生产文件。
方法：`inspect.signature` / `inspect.getsourcelines` 与逐行源码阅读。
本审计不调用钩子、不调用 `fit_spectrum()`、不构造人工候选。

---

## 1. 真实函数签名与位置

```python
try_zarc_to_rc_reduction(
    chosen_model: str,
    fits: Dict[str, Any],
    f: numpy.ndarray,
    z: numpy.ndarray,
) -> Optional[Dict[str, Any]]
```

- 文件：`D:\bmdrt_fit\panel\zarc_rc_reduction_integration.py`
- 起始行：**537**（`inspect.getsourcelines` 与源码一致）

矩阵 `criteria.hook_interface_audit.signature/source` 记录同一结果。
调用契约必须是 `try_zarc_to_rc_reduction(probe_chosen_model, fits, f, z)`；
不能用位置/关键字变体替代，也不能传入手工 `fits`。

---

## 2. 函数读取的 `fits` 字段与必要结构

| 位置 | 读取内容 |
|---|---|
| :589-591 | `baseline_raw = fits.get(chosen_model)`，不存在则 `return None` |
| :593 | `baseline_raw.get('params', {})` |
| :594-597 | `fe._k_of(chosen_model)`，K 无效则 `return None` |
| :599 | `match_arcs_by_characteristics(params, K)`，无弧则 `return None` |
| :603-611 | 从每条弧的 `n` 判断 `n>0.99`，无命中则 `return None` |
| :617-621 | 构造 `FitResult`：`rss=baseline_raw.get('rss_w', inf)`、`bic=baseline_raw.get('bic', inf)`、`converged=True`、`success=True` |
| :658-667 | 用 `baseline_fit` 与 `omega=2πf`、阻抗 `z` 评估候选拓扑 |

必要结构：`fits[chosen_model]` 至少要有 `params`、`rss_w`、`bic`；
`params` 的键须是生产模型 `param_names`（如 `V-K1-ZARC` 的
`Rs/R1/Q1/n1`），否则无法匹配弧。

---

## 3. `fit_spectrum` 是否保留 `V-K1-ZARC` 拟合结果

**保留。**

- `fit_spectrum()` 在 `fit_engine.py:2877` 初始化 `fits = {}`；
- :2907-2969 按候选池 `seq` 逐模型写入 `fits[m] = fit_one(...)`；
  `V-K1-ZARC` 是第二批 T8-d 候选池 `P_RC` 中的成员，因此有条目；
- 即便被 C4/BIC 前瞻剪枝，:2914-2934 仍写入带 `skipped=True` 的占位条目；
- :3051 返回 `dict(f=..., z=..., fits=fits, dec=dec, ...)`，完整 `fits` 对外可见。

---

## 4. CPE 硬门排除后是否仍可供直接探针读取

**仍可读取。**

- `decide()` 在 `fit_engine.py:2002` 对 `n` 越界的候选只执行
  `hard.append('CPE 指数贴界')`；
- :2106-2107 把 hard/warn 写入 `diag[m]`，**没有删除 `fits[m]`**；
- :2120-2121 用 `ok = [m for m in order if not diag[m]['hard'] ...]` 决定谁可胜出，
  只是从选择集合 `ok` 中排除；
- 内联降维 :2197-2224 与钩子调用 :2228-2232 修改的是 `chosen/reason/diag`，
  同样不删除 `fits` 条目。

因此 T8-d 在 `fit_spectrum()` 返回后，直接用
`fits['V-K1-ZARC']` 作为钩子输入是可行的；这与「`decide` 链路是否走到钩子」
是两个独立问题。

---

## 5. 返回值、接受/拒绝条件与写回字段

### 返回 None

`chosen_model` 为 None；非 `V-K*` 且含 ZARC；有 diffusion/with_L；
`fits` 无该模型；K 无效；无法匹配弧；无 `n>0.99` 弧（:579-611）。

### 拒绝（返回 dict，`accepted=False`）

| 位置 | 原因 |
|---|---|
| :632-651 | 没有合格弧可降维 |
| :671-691 | 没有拓扑通过判决 |
| :751-772 | 最终拓扑重拟合失败/不收敛/RWP 无效，完整回退原始 ZARC |

### 接受证据链

- `check_arc_eligibility()`（`per_arc_decision_v2.py:58-90`）：
  逐弧严格 `n>0.99`（有限值）；
- `evaluate_reduction()`（同文件 :288-306）：
  `rss_loss > 0.01` 直接拒；`ΔBIC < -6` 强支持接受；
  `-6 ≤ ΔBIC ≤ 6` 以简约性接受；`ΔBIC > 6` 拒绝；
- 钩子 :718-747：对目标拓扑 `fe.fit_one(n_starts=8, seed=0)` 真实重拟合，
  检查收敛与 RWP 有效性。

### 接受返回键（:787-802）

`accepted`、`original_model`、`target_model`、`arcs_to_reduce`、
`original_params`、`target_params`、`original_bic`、`target_bic`、
`original_rss`、`target_rss`、`decision`、`conversion_diagnostics`、
`decision_version`、`all_eval_results`。

### 可能写回

- :741-743：只有当目标模型**不在** `fits`、最终拟合收敛且 RWP 有效时，
  才写 `fits[target_model_final] = final_raw`；模型名冲突时拒绝覆盖；
- 正常 `decide` 包装层（:2234-2248）还会写 `diag['zarc_rc_reduction']`
  并修改 `chosen/reason`；直接探针不会经过该包装层。

因此 T8-d 执行器必须在调用**前后**对比
`chosen/reason/gates/fits keys/zmodel/params/bic/rss_w`，记录 `side_effects`，
并确认 baseline 未被覆盖。

---

## 6. 候选可用性与 INPUT_INSUFFICIENT

**CPE 硬门排除不等于输入不足。** 该门只写 `diag[model].hard`、只从 `ok` 列表排除，
不删除 `fits['V-K1-ZARC']`。只要真实 `fits` 中该条目存在、非 `skipped` 占位，
且 `params / rss_w / bic` 完整有效，就允许直接探针。

只有在以下情况才记 `INPUT_INSUFFICIENT`：

- `fits` 中没有 `probe_chosen_model='V-K1-ZARC'`；
- 该条目是 C4/BIC 前瞻剪枝后的 `skipped=True` 占位；
- `params/rss_w/bic` 缺失或非有限。

记录方式：

```
hook_probe_status = 'INPUT_INSUFFICIENT'
verdict = 'INDETERMINATE'
path_ok = False
```

同时记录缺失字段与 `fits.keys()`。**不得**构造人工候选、不得用模拟 fits 调用钩子、
不得据此声称钩子接受或拒绝。该记录与七状态判决中的 `INDETERMINATE` 定义一致。

---

## 7. 直接调用钩子 vs decide 包装层的副作用边界

- **直接调用钩子**：只审计 `fits` 是否写回 `target_model`，以及原始 baseline
  (`params / bic / rss_w`) 是否保持不变。钩子唯一写回点是
  `fits[target_model_final] = final_raw`（:741-743，仅目标不在 fits 且最终拟合有效时）。
- **decide 包装层**（:2234-2248）：写 `diag['zarc_rc_reduction']` 并修改
  `chosen / reason`。这属于包装层状态。
- T8-d 若未调用包装层，**不得**把 `chosen/reason/gates` 的任何变化冒充钩子副作用；
  这些字段只作为「未调用包装层」的对照记录。

---

## 8. 边界声明

- 本审计证明的是**接口可读性与调用契约**，不是 `decide` 链路可达性；
- `chain_reachability_claim=False` 继续有效；
- 未修改生产代码、未调用真实拟合、未构造候选、未运行 101 条回归。

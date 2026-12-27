# B-3.2.5 第一批执行器调用审计修订报告

基线：`6293618`（复审「有条件通过，暂不批准执行」，仅剩调用计数审计问题）
本轮范围：只改 `tools/run_b325_batch1.py`，新增 `tools/test_b325_fit_call_audit.py` 与本报告。
**未启动拟合，未使用 `--execute`，未运行 101 条全量回归；生产代码、矩阵、冻结阈值与判据零改动。**

---

## 1. 问题回顾

原 `run_execute()` 末尾：

```python
results['n_fit_calls'] = sum(1 for r in results['cases'] if 'fit' in r)
```

统计的是「成功保存 fit 结果」的案例数。若某例已经进入 `fit_spectrum()` 并返回，
但随后 `evaluate_axes()` 或结果整理抛异常，该例会落入 `error` 分支，
`n_fit_calls` 就不计入它 —— 执行报告会**低报实际拟合调用次数**。

---

## 2. 修订内容

### 2.1 唯一调用点可注入

新增：

```python
def call_fit_spectrum(f, zre, zim, **kwargs):
    return fe.fit_spectrum(f, zre, zim, **kwargs)
```

默认仍调用生产引擎；测试替换此函数即可模拟「正常返回 / 调用抛异常」，
**不需要真实拟合**。

### 2.2 逐案例调用审计（与结果整理解耦）

每例在进入拟合前初始化：

```python
call_audit = dict(started=False, completed=False, raised=False,
                  evaluation_error=False)
pre, sha_before, fit_reason = None, None, None
```

- 调用**之前**：`started=True`；
- 调用正常返回：**之后** `completed=True`；
- 调用本身抛异常：`raised=True`，然后照常抛给外层；
- 拟合已返回，但后续哈希复核 / `evaluate_axes()` / 结果整理抛异常：
  `evaluation_error=True`；
- 无论成功或失败，`fit_call_audit` 都会写进该案例记录；
- 失败记录额外保留 `prefit`、`sha1_before_fit`、`fit_reason` 与异常栈，
  即使评价阶段失败，已发生的调用也有完整证据。

### 2.3 统计口径

新增 `_call_audit_counts()`，最终落盘四个字段：

| 字段 | 含义 |
|---|---|
| `n_fit_calls_started` | 实际进入拟合调用的次数 |
| `n_fit_calls_completed` | 拟合正常返回的次数 |
| `n_fit_calls_raised` | 拟合本身抛异常的次数 |
| `n_cases_with_evaluation_error` | 拟合已返回、但后续评价/整理失败的次数 |

`n_fit_calls` 保留为 `started` 的兼容别名，不再由 `'fit' in r` 推断。

### 2.4 `effective_path` 证据保留

`metrics.notes` 新增 `effective_path_determinate`；
`effective_path_detail.evidence` 始终保留生产 `reason` 原文或降维诊断原文。
无法识别的路径仍记 `determinate=False`，**不强行归类**。
真实执行报告必须同时保留 `effective_path.determinate` 与原始 `reason`，
此要求已写入测试 05 的断言。

---

## 3. 测试结果

### 3.1 新增调用审计测试（5/5 通过）

命令：`python tools/test_b325_fit_call_audit.py`

| # | 场景（全部用假拟合，无真实调用） | 断言 | 结果 |
|---|---|---|---|
| 01 | 17 条全部正常返回 | started=17 completed=17 raised=0 eval_error=0 | PASS |
| 02 | 第 3 条拟合本身抛异常 | started=17 completed=16 raised=1 eval_error=0；错误记录含 `raised=True` 与 `sha1_before_fit` | PASS |
| 03 | 第 2 条拟合返回后 `evaluate_axes()` 抛异常 | started=17 completed=17 raised=0 eval_error=1；错误记录含 `completed=True`、`evaluation_error=True`、`fit_reason` | PASS |
| 04 | 默认预检契约 | `fit_calls=0`、17 例、T4ab 数组复用与负对照保持 | PASS |
| 05 | 结果中路径证据留存 | 每例都有 `effective_path_determinate`、原始 `reason`、`determinate` | PASS |

### 3.2 上一轮测试回归（8/8 通过）

命令：`python tools/test_b325_batch1_acceptance.py` → `Ran 8 tests ... OK`
C 阈值、`omitted`、τ 间距、路径证据等既有验收逻辑未被本轮改动影响。

### 3.3 默认预检

```
preflight: PASS cases=17  fit_calls=0
T4ab: sha1_equal=True array_equal=True same_object=True
T4 negative control: equal_to_shared=False
```

---

## 4. 复审意见中已记录的限制（不夸大为端到端）

- 验收测试 05（上一轮文件）用手工构造的 `dec['gates']`，证明的是执行器对给定
  判决载荷的处理逻辑；**不是真实 `decide()` 的端到端验证**。
- `effective_path` 的内联识别依赖 `reason` 中含 `'>0.97'` 与 `'ΔBIC='`；
  若生产格式变化会退回 `zarc_to_rc_reduction_unspecified`，不会误报路径，
  但可识别率下降。真实执行报告须保留 `determinate` 与原始 `reason`，不得强行归类。
- 上述两点属于真实执行阶段的观察项，不通过扩张预检测试解决。

---

## 5. 未改动清单

- `D:\bmdrt_fit\panel\*` 生产代码：只读，零修改；
- `B325_test_matrix_batch1.json`：17 例、真值、候选池、`rwp_max`、
  `tol_R/τ/C/n`、`rel_se/tau_sep/frac_best`、四轴与 `verdict_policy` 全未动；
- `make_b325_matrix_batch1.py`：未动；
- 未执行 `--execute`，未运行 101 条全量回归。

**下一步：等待最终批准；批准后才启动第一批 17 条真实拟合。**

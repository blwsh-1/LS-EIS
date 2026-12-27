# MoO₃ 扩散位置敏感性验证：统计口径修订说明

**基线**：GitHub commit `966b193`（`moo3_diff_sensitivity/`）。
**本轮范围**：仅定点审查与报告/字段口径修订。**未重新拟合、未扩展 14 条、未启动第二阶段、未修改生产代码/判据/参数边界/adopt 逻辑/基线、未覆盖原始拟合结果。**

---

## 1. `cost_spread_rel` 的定义修订

原始计算式（生产脚本 `sensitivity.py:141-145`）：

```python
cost_spread_rel = (max(cost) - min(cost)) / abs(mean(cost))
```

- **正确名称**：多起点**目标函数离散度**。
- **禁止名称**：参数分歧、参数多解、可辨识性指标、参数一致性指标。
- 它只描述各起点 `cost` 数值的离散程度；不同的参数向量可以给出几乎相同的 cost，相同的参数解也可以因实现差异给出略有差异的 cost，因此该量**不能推断参数层面发生了什么**。
- 字段对应：JSON `multi.cost_spread_rel` → CSV `cost_spread`；原数值与公式保留，仅修改名称与解释。
- 相关字段 `multi.frac_best` 同样需要限定：按生产代码注释（`fit_engine.py:879-880`），早停启用后它是「**已跑起点**里落在最优 1% 内的比例」，分母不是计划的 12 个起点，也不是参数簇比例。

## 2. 真正的参数解分歧：现有结果无法恢复，不伪造

`fit_engine.fit_one` 在运行时**确实返回** `all_starts_p`（各起点解码后的物理参数向量）与 `all_starts_cost`（各起点 cost）。本轮脚本在 `sensitivity.py:137-148` 读取了这两个数组，但只保留了：

- `n_success = len(all_starts_p)`（起点个数），
- 由 `all_starts_cost` 计算出的 `cost_spread_rel` 与 `frac_best`。

**两个完整数组都没有写入结果 JSON。** 对 `sensitivity_results.json`（64 个候选）和 `arcpos_results.json`（96 个候选）做递归键扫描，`all_starts_p` 与 `all_starts_cost` 命中数均为 **0**。

因此：

- 无法从现有结果统计各参数跨起点的相对极差；
- 无法识别不同起点是否收敛到不同参数簇；
- 无法同时报告「簇 + 每个起点的 cost」；
- 不能用 `cost_spread_rel` 或最终解相对基线的 `ΔR1% / Δτ1%` 代替上述统计。

本轮不补造这些指标。若以后要做，需要**重新运行拟合并保存完整数组**，再按如下口径统计（本轮未执行）：

1. 每个参数用边界跨度 `hi − lo`（或参数尺度）归一化，不用接近零的 `|p|` 作分母；
2. 统计每个参数跨成功起点的相对极差 `(max−min)/(hi−lo)`；
3. 在归一化参数空间做向量距离聚类，报告簇数、每簇成员与对应 cost；
4. 把「簇内/簇间差异」与「最终采纳解的贴边、标准误、相关性」分开报告。

## 3. 起点数量口径与 12→4 的原因

### 3.1 四个数量的定义与实际值

| 数量 | 字段/来源 | 含义 | `sensitivity_results.json` | `arcpos_results.json` |
|---|---|---|---|---|
| 计划起点数 `n_starts_planned` | `multi.n_starts` / `opt.n_starts_planned` | 调用 `fit_one(n_starts=12)` 时设定的上限 | 全部 12（64/64 行） | 全部 12（96/96 行） |
| 实际起点数 `n_starts_actual` | `opt.n_starts` = `len(all_starts_p)` | 早停后真实跑过的起点数 | 12:19、4:39、8:3、6:1、7:1、9:1 | 12:55、4:34、8:3、5:2、7:1、9:1 |
| 成功起点数 `n_success` | `multi.n_success` | `all_starts_p` 中成功返回的解数 | 与上表逐行完全相同 | 与上表逐行完全相同 |
| 最终有效参数解数量 | `params` 中有限参数向量 | 每个候选最终采纳的参数向量 | 64/64 个候选各有 1 个（5/5、6/6、7/7、8/8 参数均有限） | 96/96 个候选各有 1 个（5/5 或 6/6 参数均有限） |

要点：**12 是上限，不是保证跑满的个数**；本轮所有实际跑过的起点都成功返回，没有失败起点被丢弃；「最终有效参数解数量」是每个候选 1 个采纳解，**不是 4 个或 12 个跨起点参数解**——跨起点参数向量并未保存。

### 3.2 为什么大量案例是「计划 12、实际 4」

生产代码 `LS拟合绿色版/app/panel/fit_engine.py:1256-1263` 的早停条件：

```python
if len(costs) >= max(EARLY_MIN_STARTS, 2):
    others = min(c for c in costs if c > best.cost) \
        if any(c > best.cost for c in costs) else None
    if (others is not None
            and best.cost <= (1.0 + EARLY_STOP_TOL) * others
            and _rwp_of_cost(best.cost, _wsum2) < EARLY_STOP_RWP):
        break
```

常量（`fit_engine.py:881-888`）：`EARLY_STOP_TOL = 0.02`、`EARLY_MIN_STARTS = 4`、`EARLY_STOP_RWP = 0.03`。

即：**至少跑 4 个起点后，若当前最优 cost 与次优 cost 相差不超过 2%，且残差门槛满足，就停止后续起点**——因为剩余起点大概率重复同一盆地。生产代码注释（`fit_engine.py:905`）明确指出，对实测 EIS 形状 `_rwp_of_cost` 通常远小于 0.03，因此第二道残差门在实际运行中基本不生效，早停实质上由「最优与次优相差 ≤2%」触发。

这解释了 `sensitivity_results.json` 中 39/64、`arcpos_results.json` 中 34/96 的 (12, 4) 组合。**本轮只解释原因，没有修改优化器、起点数或早停判据。**

## 4. 拓扑表述修订

| 旧表述 | 修订后表述 | 理由 |
|---|---|---|
| 弧内/弧外是「同一扩散元件的位置移动」 | 「不同的等效电路连接拓扑」：`R+(R‖Q)+Wx` / `R+((R‖Q)‖Wx)` / `R+(R‖(Q+Wx))` / `R+((R+Wx)‖Q)` | 串并联关系改变后，元件组合的整体阻抗函数改变，不是同一物理元件平移 |
| 「Gerischer 类」 | 「Q 与扩散串联支路」 | 本轮没有给出严格数学等价证明，不用机理名称代替拓扑描述 |
| 弧内拓扑的 τ1 当物理时间常数 | 仅作 `τ1=(R1·Q1)^(1/n1)` **形式对照** | R/Q 与扩散的串并联关系已变，不再是标准 ZARC 时间常数 |
| 「弧内贴边更频繁」 | 删除 | 实际统计：弧内/弧外贴边参数数中位数均为 5；不能按中位数说更频繁 |
| `cost_spread>5%` 当作「多起点分歧」 | 「目标函数离散度 >5%」 | 见第 1、2 节 |

可保留的证据表述：弧内拓扑的目标函数离散度 >5% 比例更高（38/72 vs 弧外 6/24），且极端参数退化个案集中在并联跨弧/Q 与扩散串联支路（例如 Ws 并联跨弧、环氧化 0.8 V：R1 相对弧外 +1.0e6%、形式 τ1 +1.4e7%）。这些是**最终解相对基线的退化幅度**，不是跨起点参数簇证据。

## 5. 重新生成的统计报告（不重拟合）

| 文件 | 修订内容 |
|---|---|
| `diff_sensitivity_report.md` | 表头加目标函数离散度定义；判断 3/4 不再把 `cost_spread` 当参数分歧或可辨识性判据；D2 改为「Q 与 Ws 串联支路」；D 组改为不同连接拓扑；新增 CSV 字段口径 |
| `diff_sensitivity_results.csv` | 由修订脚本重生成；原始 `cost_spread` 数值保留，解释见报告第 4 节 |
| `arcpos_report.md` | 标题与配对口径改为「连接拓扑」；位置标签改为「Q 与扩散串联支路」；判断 C 按实际贴边/离散度/退化数字重写；新增 CSV 字段口径 |
| `arcpos_results.csv` | 由修订脚本重生成；原始拟合数值不变 |
| `STAT_REVISION_NOTE.md` | 本说明 |
| `README.md` | 与最新口径对齐 |

关键重算数字（均来自现有 JSON，未重新拟合）：

- `cost_spread_rel > 5%`：第一批 33/64、第二批 44/96 —— **仅目标函数离散度比例**。
- 贴边参数数中位数：两批均为 5；弧内与弧外无差异。
- `rel_se`、`max_corr`：两批 64/64、96/96 行全部有当前采纳解的记录；不是跨起点统计。
- 可恢复的分频段残差：`band_all / band_mid / band_high / band_low`（第一批）、`band_all / band_mid / band_low`（第二批），原始值保留在 CSV 与 JSON。
- 第一批五个判断点结论不变：R1 跨扩散类型极差中位 1.6%、τ1 2.7%；加第二弧 sigma 变化中位 90%、4/8 塌到 1% 以下；同时满足中段残差下降且贴边≤2 的 0/24。
- 第二批结论按修订口径：弧外 6/24 组 RWP 最低、Q 与扩散串联支路 10/24 组最低；单看 RWP 弧内不差，但不能据此认定扩散真实位置。

原始拟合产物**未被覆盖**，SHA-256：

```text
sensitivity_results.json 9d3dada58b2f469d27ab70bd881401b35695d9dbd7ac86082320199f2233fa5b
arcpos_results.json      cb12fcaacab22e3b0e3d74a5e453d9053b18f3c311e820f5eca016cf6f33c924
run.log                  f330f4f8b0cd9cdcbed2dc2bbf2b422bb57123844b697c3f3586c757ba6cf877
arcpos_run.log           ede9bba551bf753dc2dee82b2e5f6820e8e22cee1d48eb74d824ba31d4dafbcc
```

## 6. 仍不成立 / 未执行的事项

- 无法统计真正的跨起点参数解分歧（数据未保存，本轮不伪造）。
- 未重新拟合、未扩展到 14 条、未启动第二阶段。
- 未改动生产代码、判据、边界、adopt 逻辑和基线。
- 本说明只修订统计口径与报告措辞，不改变任何已生成的拟合数值。

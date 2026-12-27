# B-3.2.4 正式验收清单（冻结版，F/C/R/U 四分类）

> **冻结记录**
>
> | 项 | 内容 |
> |---|---|
> | 阶段 | B-3.2.4 拒识 / 回退 / 异常处理验证 |
> | 冻结状态 | **已验收冻结** |
> | 冻结基线 | commit `cad237e`（`main`，已推送 `LS-EIS`） |
> | 人工复核 | `a4022d6` → `d62db33` → `0abc5cc` → `cad237e` 逐轮复核，最后一轮「通过」 |
> | 判定结果 | 33 用例：F-PASS **26** / F-FAIL **0** / F-PENDING **0**；C 5、R 1、U 1 |
> | 生产代码 | 全程未改动（无阈值/判据/默认参数变更） |
> | 证据产物 | `test_b324_l1_units.py` / `B324_L1_unit_results.json`、`test_b324_l2_e2e.py` / `B324_L2_e2e_results.json`、`STAGE_B324_REPORT.md` |
>
> 冻结后若需变更本阶段任一 F 项判据，须新开阶段并重新走证据补全 → 复核流程，不得在本清单上就地修改。

> 依据：`tools/STAGE_B324_EVIDENCE_MATRIX.md`（commit 74dcee5）+ 人工审核确认的 5 个决策点。
> 性质：**冻结行为验证**，不是借验证之名修订生产设计。
>
> 执行约束（本阶段硬约束）：
> - 不修改生产代码、冻结阈值、判据、默认参数。
> - 不统一 B4 两处兜底逻辑。
> - 不修改 adopt 返回结构。
> - 不修复 NaN 排序。
> - 不要求 decide 完全只读 fits。
> - 不运行 101 条全量回归。
> - 不因测试结果不理想而放宽判据。
> - 若发现需要改生产代码的问题，立即停止相关修复，保留证据并报告，等人工决定。
>
> 四分类：
> - **F（冻结行为）**：已有实现明确规定，测试必须符合当前行为；不符 = 验收失败。
> - **C（特征行为）**：当前代码如此表现，测试只记录，不评价设计优劣。
> - **R（风险项）**：发现潜在问题，报告但本阶段不修复。
> - **U（未定义）**：现有代码/调用链不足以确定唯一预期，不擅自补规格。

---

## L1：决策函数单元级

### 1.1 `decide()`（fit_engine.py:1915-2417）

| 项 | 内容 | 类 | 验收方式 |
|---|---|---|---|
| A1 | `frac_best<0.5` 仅对 custom=False 进 hard；custom=True 只 warn；`frac_best` 缺失默认 1.0 | F | 构造两种候选断言 hard/warn 归属 |
| A2 | `rel_se['R*']>0.5` 进 hard，`>0.2` warn；非 `R` 开头或非有限跳过 | F | 断言 hard 文本含「标准误」 |
| A3 | 所有 CPE 指数参数（`_cpe_index_name`）不在 (0.32,0.98) 进 hard；无 n 参数跳过 | F | 逐一/含 n_b 断言 |
| A4 | `q_bound=True` 进 hard | F | 断言 hard |
| A5 | `arc_at_lo` 非空进 hard | F | 断言 hard |
| A6 | `len(taus)>=2` 且 `tau_sep<0.5` dec 进 hard；单位 log10 | F | 断言 hard 文本含 dec |
| A7 | `abs(rs_dev)>25` hard，`>10` warn；`rs_hf` 默认 median(z.real[-3:]) | F | 断言 hard/warn |
| A8 | 未闭合 + 未允许外推 + 慢峰 `<f_lo/2` 进 hard | F | 断言 hard |
| A9 | 全候选 hard → `chosen=None`，reason 列出 winner 被剔原因，不塞假 fallback | F | 断言 chosen is None |

补充硬门（同层，纳入 F）：`skipped`、未收敛 `opt.converged is False`、扩散顶替 `_usurp`。

### 1.2 `adopt_gate()`（fit_engine.py:1792-1881）

| 项 | 内容 | 类 | 验收方式 |
|---|---|---|---|
| B1 | `cur > max(1.5*best, best+0.8)` → `gate='rwp'`；`cur == max(...)` 不触发（走 `<=`） | F | 边界：等于不触发、略超触发 |
| B2 | 中段侧翼 `mid_ratio>=1.8 且 mid_gap>=0.5 且 rw<=cur 且 cur-rw>=0.3` → `gate='mid'` | F | 构造 band 断言 gate='mid' |
| B3 | 未触发门槛 → 返回 None。**None 二义：既含「可采纳」也含「输入不足」** | U（返回 None 属 F） | 记录 chosen 是否存在、有限 rwp 是否存在、None 的具体来源；**不得断言 None=可采纳** |

### 1.3 `_fallback_for()`（fit_engine.py:756-765）

| 项 | 内容 | 类 | 验收方式 |
|---|---|---|---|
| C1 | 含 `M3_arc_W` → 返回 `M3_arc_W` | F | 断言 |
| C2 | 全 n/a 族 → `T15_bmdrt_adr` 或池首 | F | 断言 |
| C3 | 无 `M3_arc_W` → `min((K or 99, len(name)))` | F | 断言排序规则（非主观复杂度） |
| C4 | decide 内 fallback 不在 fits → 回落 `FALLBACK` | F | 断言 |

### 1.4 `_adopt_of()`（server.py:985-1030）

| 项 | 内容 | 类 | 验收方式 |
|---|---|---|---|
| B4 | decide 不兜底（全未收敛→adopt_pool 空→None）；`_adopt_of` 兜底回全池 | F（两处分别验证，不要求一致） | 直接调用生产 `server._adopt_of`，分别断言，记录差异为已知差异 |
| D4a | 空 rec / `chosen=='NONE'` / 空 fits → 返回 None，不抛 | F | 直接调用生产 `server._adopt_of` 断言 |

### 1.5 状态完整性（C5）

| 项 | 内容 | 类 | 验收方式 |
|---|---|---|---|
| C5 | 允许 ZARC→RC 降维的预期写回 `fits[target]=final_raw`；检查写回键/值正确、无无关候选被覆盖、拒识/异常/回退路径无非预期写入、baseline 关键状态不被污染 | F | 断言写回范围与内容 |

**C5 证据有效性前置条件（本轮补充）**：fits 中必须存在**至少一个真实无关候选**（自带独立 params/bic/model/zmodel），否则「无无关候选被覆盖」为空集合断言、恒真无区分力，**不得据此判 F-PASS**。同时对新增降维候选须校验 RC 参数契约（`['C1','R1','Rs']` ⊆ 数值键）、值全有限、BIC 有限、model 名一致。无关候选的 `zmodel` 除**对象身份不变**（`is`）外，还须与降维前的**独立数组快照**逐元素一致——`is` 单独不足以排除 NumPy 数组的原地写入。

---

## L2：真实调用链场景级

| 项 | 内容 | 类 | 验收方式 |
|---|---|---|---|
| D1a | `decide({})` 抛 IndexError（无空判） | C/R | 记录异常类型与位置，**不要求异常成为理想行为** |
| D1b | 全 BIC 非有限 → `ok` 空 → `chosen=None` | F | 断言 chosen is None |
| D1c | NaN 参与 `order` 排序无保护 | R | 特征测试：有限/NaN/Inf 混合，改变插入顺序记录 order/chosen/reason，不预设 NaN 排名 |
| D2a | fit_one 抛异常 → `fit_spectrum` 调度层填 `bic=inf,rwp_w=inf,error=...`，其余继续 | F（调度层） | 断言占位与继续 |
| D2b | 剪枝跳过 → `skipped=True` 占位 | F | 断言 |
| D3 | 全候选失败 → `chosen=None` | F | 断言 |
| D4b | 空候选池 / NONE 分支 | F | 断言不抛、返回 None |

### E1–E4 端到端（只记录，不预设业务结论）

| 项 | 场景 | 类 | 验收方式 |
|---|---|---|---|
| E1 | 干净双弧 τ≈10, 60dB | C | 记录 chosen/reason/adopt/**gates/ranking/完整参数/zmodel 状态/baseline**；不断言 chosen=V-K2-ZARC 或 verdict='采纳' |
| E2 | 低 τ 比 1.5 双弧 | C | 同上；不断言 adopt 非 None 或参数退化被标注 |
| E3 | 单弧谱喂默认 V 池 | C | 同上；不断言 K2 必被拦 |
| E4 | 30dB 高噪 | C | 同上；不断言拒识 |

**E 组通过标准**：真实拟合引擎完成调用、decide 实际执行、返回结构符合当前接口、`chosen/reason/adopt/gates/ranking` 及每候选 `params/zmodel` 状态、`baseline(Rs_hf/Rpol/f_peak)` 被完整记录、无异常；若异常则如实判定该场景未通过并记录异常层。

### D4a 与 D4b 的边界（已核对，非重复）

| 项 | 层 | 输入 | 覆盖 |
|---|---|---|---|
| D4a | L1 单元 | 裸 rec 夹具（None / NONE / 空 fits） | `_adopt_of` 三个早退分支 |
| D4b | L2 调用链 | 真实 fit_spectrum 产出的 rec + 其 NONE / 空池变体 | 真实 rec 上的 `_adopt_of` 行为 |

两者都**直接调用生产 `server._adopt_of`**（非镜像）。D4a 验证输入早退，D4b 额外验证真实拟合产物进入该函数的行为。保留为两个独立 F 项，不合并。

### 状态完整性（L2）

记录每场景：模型拓扑、参数、RSS/BIC、拟合阻抗状态、fits 写回范围、baseline 完整性（关键状态不被污染）。

---

## 结果判定口径

- **F-PASS**：实际执行断言并通过。
- **F-FAIL**：实际执行断言失败，保留证据，不擅自改代码。
- **F-PENDING**：属 F 类但尚无有效验收证据（仅记录未断言），**不得计入 PASS**。
- **C 类**：只记录实际值，不判通过/失败。
- **R 类**：记录风险现象，报告，本阶段不修复。
- **U 类**：记录实际返回行为，不补规格、不判对错。

## 与证据矩阵的映射

- A1–A9、B1–B2、C1–C4、D1b、D2a/D2b、D3、D4a/D4b：F
- B3（adopt=None 语义）：U（返回 None 本身属 F）
- B4：F（两处分别验证）
- C5：F（允许预期写回）
- D1a（空 fits IndexError）：C/R
- D1c（NaN 排序）：R
- E1–E4：C（场景观察）

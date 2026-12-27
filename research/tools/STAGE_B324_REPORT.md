# B-3.2.4 验收报告：拒识 / 回退 / 异常处理验证（修订版）

> 依据：`STAGE_B324_ACCEPTANCE_CHECKLIST.md`（F/C/R/U 冻结版）。
> 性质：冻结行为验证。**未修改任何生产代码、阈值、判据、默认参数。**
> 判定口径：F-PASS 实际断言通过 / F-FAIL 实际断言失败 / F-PENDING 无有效证据（不计 PASS）/ C 记录 / R 风险 / U 未定义。

---

## 1. 执行摘要（修订后）

| 层 | 用例 | F-PASS | F-FAIL | F-PENDING | C | R | U |
|---|---|---|---|---|---|---|---|
| L1 单元级 | 24 | 21 | **0** | **0** | 1 | 1 | 1 |
| L2 端到端 | 9 | 5 | **0** | **0** | 4 | 0 | 0 |
| 合计 | 33 | **26** | **0** | **0** | 5 | 1 | 1 |

**F-PASS 26 项，F-FAIL 0，F-PENDING 0。** 所有标 F 的条目均有真实断言支撑。

### d62db33 轮（相对 a4022d6）修订的 6 处

| # | 问题 | 修订 |
|---|---|---|
| 1 | C4 断言逻辑漏洞（`or chosen==M3` 使正常选模即通过） | 重设计夹具，用 verdict 分支可辨识性证明 fallback 常量回退真的执行 |
| 2 | D2b 只 RECORD 无断言 | 加断言：至少 1 个剪枝候选、skipped=True、skip_reason 非空、占位结构（bic/rwp_w=inf, params dict, zmodel=None） |
| 3 | C5 只记录不断言 | 加断言：accepted=True、target 正确、新增键=预期、参数有效、BIC 有限、baseline 未变、无无关候选被覆盖 |
| 4 | B4/D4a 用镜像函数 | 安装 matplotlib 使 `server` 可安全导入，改为**真实调用 `server._adopt_of`** |
| 5 | E1–E4 报告称记录 gates/参数/阻抗但实际缺 | `e_record` 补记 `gates`、完整 `params`、`zmodel` 状态、`baseline` |
| 6 | D4b 未执行 | 新增 L2 调用链 D4b（真实 rec + NONE + 空池，直调 `server._adopt_of`） |

### 本修订轮（相对 d62db33）修订的 2 处

| # | 问题 | 修订 |
|---|---|---|
| 1 | **C5 空集合漏洞**：fits 中唯一候选就是待降维的 `V-K1-ZARC`，`unrelated_before` 为空集，`all(...)` 恒真——「无无关候选被覆盖」是空断言 | 放入**真实无关候选 `V-K2-ZARC`**（自带 params/bic/model/zmodel），断言降维后其 params 逐键相等、bic/model 相等、zmodel **对象同一**；并对新增 `V-K1-RC` 校验 RC 参数契约（`['C1','R1','Rs']` ⊂ 数值键）、值全有限、BIC 有限、model 名正确；再加**负对照**（把快照 bic 人为 +1 后比较必须为「已变」）证明该断言有区分力 |
| 2 | **E1–E4 记录口径**：报告未声明 E1–E4 是重跑数据，且对写回范围/baseline 完整性的措辞超出实际记录 | §3.1 增加「数据来源声明」，明确 E1–E4 为 d62db33 重跑结果、原始结果不可恢复；明确 `params` 为筛选数值键；明确 E 组**未逐场景断言**写回范围与 baseline 完整性；§6 如实标注 a4022d6 重跑超出约定 |

> **本修订轮未重跑 E1–E4**，仅重跑 C5 并合并其记录到 JSON；其余记录保持 d62db33 状态。

### 最新修订轮（相对 0abc5cc）修订的 1 处

| # | 问题 | 修订 |
|---|---|---|
| 1 | **C5 的 `is` 只证明对象未被替换，检测不到 NumPy 数组的原地写入** | 降维前对 `V-K2-ZARC` 的 `zmodel` 做**独立深拷贝快照**（`np.array(..., copy=True)`）；降维后**同时**断言 ①`zmodel` 对象身份不变（`is`）、②数组内容与快照逐元素完全一致（形状相同 + `np.array_equal`）；两项并入 `unrelated_intact`。另新增**数组路径负对照** `ctrl_array_detects`（扰动快照副本一个元素后同一比较必须判「已变」），证明内容比对有区分力 |

> **本轮仅重跑 C5 单项**，未重跑 E1–E4，未跑 101 条全量回归；L1 结果沿用上一轮可复现值（21 F-PASS），统计口径不变：33 用例 / F-PASS 26 / F-FAIL 0 / F-PENDING 0 / C 5 / R 1 / U 1。

---

## 2. L1 决策函数单元级

测试：`test_b324_l1_units.py`；结果：`B324_L1_unit_results.json`（24 项）。

### 2.1 拒识硬门（decide）—— F-PASS 9

| 项 | 内容 | 结果 |
|---|---|---|
| A1 | `frac_best<0.5`：custom=False→hard；custom=True→仅 warn | PASS ×2 |
| A2 | `rel_se[R*]>0.5`→hard；0.2–0.5→warn | PASS ×2 |
| A3 | CPE n=0.99 贴界→hard | PASS |
| A4 | `q_bound=True`→hard | PASS |
| A5 | `arc_at_lo` 非空→hard | PASS |
| A6 | `tau_sep<0.5` dec→hard | PASS |
| A7 | `abs(rs_dev)>25%`→hard | PASS |
| A8 | 未闭合+慢峰<f_lo/2→hard | PASS |
| A9 | 全候选 hard→`chosen=None`+reason | PASS |

### 2.2 采纳门槛（adopt_gate）—— F-PASS 3 / U 1

| 项 | 内容 | 结果 |
|---|---|---|
| B1 | `cur>max(1.5×best,best+0.8)`→gate='rwp'；边界 `cur==max(...)` 不触发 | PASS ×2 |
| B2 | 中段侧翼（ratio≥1.8 且 gap≥0.5 且 cur-rw≥0.3）→gate='mid' | PASS |
| B3 | adopt=None 二义 | U RECORD |

B3 记录：`within=None, not_in_pool=None, chosen_None=None`——三来源**都返回 None**，证实无法区分「可采纳」与「无法判定」。按决策点 1 不改返回结构，**不把 None 当作可采纳证明**。

### 2.3 回退（_fallback_for / decide）—— F-PASS 4

| 项 | 内容 | 结果 |
|---|---|---|
| C1 | 含 `M3_arc_W`→返回 `M3_arc_W` | PASS |
| C2 | 全 n/a 族→T15 或池首 | PASS |
| C3 | 无 M3→`min((K or 99, len(name)))` | PASS |
| C4 | fallback 不在 fits→回落 FALLBACK（分支可辨识） | PASS |

**C4 修订说明**：旧断言含 `or chosen==M3_arc_W`，正常选模即可通过。新夹具：M1（BIC 优）+ M3（BIC 劣），传 `fallback='NONEXISTENT'`。断言 `chosen==M1` **且** `M3 verdict=='回退'`——只有 fallback 常量回退到 M3 才会这样。对照：传 `fallback='M1'` 时 M3 verdict 为「基本无支持」，证明断言有区分力。

### 2.4 _adopt_of 与异常 —— F-PASS 3 / C 1 / R 1

| 项 | 内容 | 结果 |
|---|---|---|
| B4 | decide 不兜底→None；`_adopt_of` 兜底回全池→gate='rwp' | PASS（**直调 server._adopt_of**） |
| D4a | 空 rec / NONE / 空 fits→None 不抛 | PASS（**直调 server._adopt_of**） |
| D1b | 全 BIC 非有限→`chosen=None` | PASS |
| D1a | `decide({})`→IndexError | C RECORD |
| D1c | NaN 参与 order 排序 | R RECORD |

B4 记录：`decide_adopt=None`；`server._adopt_of={'ok':False,'model':'M3_arc_W','rwp_w':5.0,'best':1.0,'ratio':5.0,'gate':'rwp'}`——两处差异如实记录，不统一。
D1a 记录：`IndexError: list index out of range`。
D1c 记录：改插入顺序后 order 变、但有限-BIC 最小者 chosen 稳定；NaN 排序无保护，本阶段不修复。

> 说明：本轮已 `pip install matplotlib` 到当前解释器，`server.py` 可安全导入（`if __name__` 保护，不启服务），B4/D4a **不再使用镜像**，直接调用生产 `server._adopt_of`。

---

## 3. L2 真实调用链场景级

测试：`test_b324_l2_e2e.py`；结果：`B324_L2_e2e_results.json`（9 项）。

| 项 | 内容 | 类 | 结果 |
|---|---|---|---|
| D2a | fit_one 抛异常→填 inf 占位，其余继续 | F | PASS |
| D2b | 剪枝/前瞻跳过→skipped 占位（结构断言） | F | PASS |
| D3 | 全候选失败→chosen=None | F | PASS |
| C5 | ZARC→RC 降维写回范围（断言） | F | PASS |
| D4b | server._adopt_of 真实 rec / NONE / 空池 | F | PASS |
| E1–E4 | 端到端场景 | C | RECORD ×4 |

- **D2a**：`bad.bic=inf, bad.error='RuntimeError: injected fit failure'`，另一候选 `bic=-1540.85` 正常完成。
- **D2b**：`V-K3/K4-ZARC` 被 C4 剪枝，断言 `skipped=True`、`skip_reason` 非空、`bic/rwp_w=inf`、`params` dict、`zmodel=None` 全部满足。
- **D3**：全候选注入异常→`chosen=None`。
- **C5**：`accepted=True, target=V-K1-RC, added=['V-K1-RC'], baseline_intact=True, unrelated_present=True, unrelated_intact=True, zm_identity=True, zm_equal=True, zm_shape=[80], ctrl_detects=True, ctrl_array_detects=True, added_valid=True`。
  - **空集合漏洞修复**：fits 中放入**真实无关候选 V-K2-ZARC**（原为唯一候选，`unrelated_before` 为空集致断言恒真），断言其 params 逐键相等、bic/model 相等。
  - **数组原地写入盲区修复**：`is` 只证明对象未被替换，检测不到对 NumPy 数组的原地写。故降维前对 `zmodel` 做独立深拷贝快照（`np.array(..., copy=True)`），降维后**同时**要求 `zm_identity`（对象同一）与 `zm_equal`（形状相同 + `np.array_equal` 逐元素一致），两项并入 `unrelated_intact`。
  - **双负对照**：`ctrl_detects`（快照 `bic` 人为 +1 → 标量比较必须判「已变」）、`ctrl_array_detects`（快照副本扰动一个元素 → 数组比较必须判「已变」）。两者为 True 才说明断言不是恒真。
  - 新增 `V-K1-RC` 校验参数键符合 RC 契约（`['C1','R1','Rs']`）、值全有限、BIC 有限、model 名正确。
- **D4b**：真实 fit_spectrum 产出的 rec 直调 `server._adopt_of`；`NONE`/空池均返回 None，`real_rec_adopt=None`。

### 3.1 E 组端到端记录（只记录，不判业务结论）

> **数据来源声明（重要）**：当前 `B324_L2_e2e_results.json` 中的 E1–E4 记录，是 **d62db33 轮次重新执行拟合**产生的数据，**不是** a4022d6 原始 E 组结果的「补字段版本」。同矩阵参数、同 seed 不改变这一事实：它们是重跑结果。本轮（C5 修复轮）**未再重跑 E1–E4**，沿用 d62db33 的重跑数据。原始 a4022d6 的 E 组结果对象未被保留，其细粒度字段（gates/params/zmodel 快照）**不可恢复**。

`e_record` 实际落盘字段（与 JSON 严格一致）：
`chosen / reason / adopt / ranking / gates(hard,warn) / fits 每候选{bic, rwp_w, params(仅数值键), zmodel 状态{n,finite,abs_min,abs_max}, skipped, skip_reason} / baseline{Rs_hf,Rpol,f_peak} / n_points`。

- **params 为筛选后的数值键**（`pnum`），非原始参数字典原样；元信息键（如 `unconverged`/`spec`）不入 E 组记录。
- **fits 写回范围**：E 组场景**未逐场景断言**写回范围；该完整性由 C5 专项验证，E 组不重复。
- **baseline 完整性**：E 组只记录 `Rs_hf/Rpol/f_peak` 数值，**未做逐场景 baseline 污染检查**；该检查属 C5。

| 项 | 场景 | chosen | adopt | 关键记录 |
|---|---|---|---|---|
| E1 | 干净双弧 τ≈10, 60dB | `V-K2-ZARC` | None | 采纳；K3 因 R2 贴下界剔除 |
| E2 | 低 τ 比 1.5, 60dB | `V-K1-ZARC` | None | K2 被剔（R 标准误 ±96%/±407%，τ 间距 0.26 dec） |
| E3 | 单弧喂 K1+K2 池 | `V-K1-ZARC` | None | K2 因 R2 贴下界 + 标准误 ±15609% 剔除 |
| E4 | 30dB 高噪双弧 | `None` | None | 全候选被剔（Rs 偏差 -64%/-62.6%） |

E 组通过标准（结构完整性、调用链、字段落盘）满足：真实引擎完成调用、decide 实际执行、返回结构完整、上述列明字段均落盘、无异常。**未对业务结论作断言；未声称已验证未记录的写回范围或 baseline 完整性。**

---

## 4. 按分类汇总

- **F-PASS（26）**：A1–A9、B1–B2、B4、C1–C4、D1b、D2a、D2b、D3、C5、D4a、D4b。
- **C（5）**：D1a（`decide({})`→IndexError）、E1–E4（场景观察）。
- **R（1）**：D1c（NaN 排序无保护）。
- **U（1）**：B3（`adopt=None` 二义性）。

## 5. 已知差异（按决策点 2 保留，不统一）

| 差异 | decide | _adopt_of |
|---|---|---|
| 全未收敛时 adopt 池 | 不兜底（池空→None） | 兜底回全池（→可触发 gate） |

B4 已分别验证，不要求一致。

## 6. 执行约束核对

- [x] 未修改生产代码 / 阈值 / 判据 / 默认参数
- [x] 未统一 B4 两处兜底
- [x] 未修改 adopt 返回结构
- [x] 未修复 NaN 排序
- [x] 未要求 decide 完全只读 fits（C5 允许预期写回）
- [x] 未运行 101 条全量回归（33 个针对性用例）
- [x] 未擅自修复发现的生产逻辑问题
- [x] 未因结果放宽任何判据
- [x] 未发现需改生产代码的问题

> **E 组执行范围（据实说明）**：a4022d6 轮曾为补记 gates/参数/阻抗字段**重跑了 E1–E4 拟合**（同矩阵参数、同 seed）。该重跑**超出**了当时「不重跑 E1–E4」的约定，此处如实标注：JSON 中的 E1–E4 是重跑数据，非原始结果的补字段。后续两轮（C5 空集合修复轮、C5 数组快照修复轮）**均未再重跑 E1–E4**，只重跑 C5 单项并把该条记录合并回 JSON，其余 8 条记录保持 d62db33 状态。

> **最新一轮改动范围（据实说明）**：仅改 `test_b324_l2_e2e.py` 的 `test_C5_reduction_writeback()` 一个函数（加数组快照、内容比对、数组路径负对照），并同步更新 `B324_L2_e2e_results.json` 的 C5 一条记录与本报告 C5 描述。**未改动其他测试、未改动生产代码**，未重跑 L1、未重跑 E1–E4、未跑 101 条全量回归。

## 7. 结论

**B-3.2.4 已验收冻结**（基线 commit `cad237e`，人工复核「通过」）。

冻结行为验证结果：**F-PASS 26，F-FAIL 0，F-PENDING 0**。C/R/U 项如实记录。拒识硬门、采纳门槛、回退（含 C4 分支可辨识）、异常隔离、降维写回范围（含 zmodel 对象身份与数组内容双断言）、`_adopt_of` 真实调用均通过；`adopt=None` 二义性与 NaN 排序作为 U/R 记录，本阶段不修复。未改动生产代码。

冻结后如需变更任一 F 项判据，须新开阶段重走「证据补全 → 复核」流程，不在本报告上就地修改。

产物：
- `STAGE_B324_ACCEPTANCE_CHECKLIST.md`（冻结清单，含 D4a/D4b 边界、C5 证据前置条件、冻结记录）
- `test_b324_l1_units.py` / `B324_L1_unit_results.json`
- `test_b324_l2_e2e.py` / `B324_L2_e2e_results.json`
- 本报告

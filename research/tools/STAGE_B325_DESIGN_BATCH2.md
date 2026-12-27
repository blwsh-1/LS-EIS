# B-3.2.5 第二批（T6–T9）判决路径验证设计与输入矩阵

状态：**设计冻结版已提交，未执行任何拟合；等待审查与明确批准。**
基线：`d9390ab`（第一批已冻结于 `300353b`）。
本轮新增/修订：`make_b325_matrix_batch2.py`、`B325_test_matrix_batch2.json`、
`B325_batch2_preflight.json`、本文档。**没有第二批 `--execute` 入口**，本轮无法误启动拟合。

---

## 1. 总体目标：Decision Path Validation

第一批回答的是「不同拓扑的谱能不能被拟合、参数能不能恢复」。
第二批回答的是更关键的生产判决层问题：

1. 什么情况下生产算法把 ZARC 降为 RC？
2. 什么情况下应该拒绝降维？
3. τ 间距、弧强弱和 n 值分别如何影响判决？
4. 降维后参数恢复是否仍满足冻结标准？
5. 钩子降维路径能否在真实调用链中执行？
6. 候选模型无法可靠区分时，算法能否正确拒识或回退？

因此第二批不再以「13 条成功率」为目标；T6-c、T8-b、T8-c 本身就是挑战或预期拒绝案例。
目标不是漂亮的 13/13，而是一份能说明**何时识别、何时简化、何时拒绝、为何拒绝**的证据。

### 1.1 五个评价轴

| 轴 | 回答的问题 |
|---|---|
| `fit_ok` | 拟合质量是否合格？ |
| `par_ok` | 保留参数是否满足冻结容差？ |
| `id_ok` | 是否正确识别拓扑或合理简化？ |
| `dec_ok` | 生产判决是否符合预登记预期？ |
| **`path_ok`** | **实际执行路径是否与预登记路径一致？** |

**降维成功 ≠ 参数恢复成功 ≠ 模型识别成功。** T8-a 即使走过内联路径，
仍可能因 n 容差冲突而 `par_ok=False`；必须分轴如实记录。

---

## 2. 生产路径核对（只读源码）

| 机制 | 生产位置 | 精确条件 | 正常 `decide` 链路可达性 |
|---|---|---|---|
| τ 重合硬门 | `fit_engine.py:2077-2081` | `_tau_list` 得到 ≥2 个 τ，有限且 `<0.5 dec` | 可达；单弧/纯 RC 无 Q/n → NaN → `record_only` |
| CPE 指数硬门 | `fit_engine.py:2002` | `0.32 < n < 0.98` | `n>0.98` 的 ZARC 在选模前被剔除 |
| 内联 BIC 降维 | `fit_engine.py:2197-2224` | `all(n>0.97)`、`V-K{K}-RC` 在池内、`bic_rc−bic_zarc<6` | **仅 `n∈(0.97,0.98)` 可达** |
| 钩子预筛 | `zarc_rc_reduction_integration.py:603-611` | 弧 `n>0.99` | 预筛可满足，但 `n>0.98` 已被 CPE 硬门踢出 `chosen` → **链路不可达** |
| 全候选失败 | `fit_engine.py:2120-2136` | `ok=[]` → `chosen=None`，reason「无候选通过可用门」 | 第三批 T11 覆盖 |

边界值单独处理：本批只取区间内部点 0.975 / 0.985 / 0.995 与区间外 0.95 / 0.965，
不把 `n=0.97 / 0.98 / 0.99` 当区间内部证据。
`_tau_list` 用 `R{i}+Q{i}+n{i}` 索引配对；混合拓扑会拼出跨弧伪 τ，
本批 τ 门用例 T6 只用同构 ZARC+ZARC，避开该已知风险（R2 只记录不修）。

---

## 3. 用例矩阵（13 例，不新增）

| 例 | 真值 | 关键参数 | 期望 chosen | 预登记路径 / 目的 |
|---|---|---|---|---|
| T6-a | 双 ZARC | τ=10/20 ms，0.301 dec | K1 或 K2 但 `id_ok=False` | τ 门下：不应分别解释近邻弧 |
| T6-b | 双 ZARC | τ=10/35.5 ms，0.550 dec | `V-K2-ZARC` | τ 门上：两弧可分辨 |
| **T6-c** | 双 ZARC | τ 近邻 0.301 dec，R=100/300、n=0.90/0.80 | **不预设** | **`identifiability_hard_gate_challenge`：应触发 τ 硬门；同时判定这是真实不可辨识还是过度拒识** |
| T7-a | 强弱 ZARC | R=10 vs 200，60 dB | K1 或 K2 | 弱弧省略必须 `par_ok=omitted` |
| T7-b | 混合 RC+弱 ZARC | R=200 RC / R=10 ZARC | 混合或 K1-RC | 混合池下省略弧不得冒充成功 |
| T7-c | 同 T7-a，40 dB | 噪声抬高 | K1 或 K2 | 省略不得掩盖保留弧失败 |
| T8-a | 单 ZARC | n=0.975 | `V-K1-RC` | `inline_bic_reduction`：只可达内联窗口 |
| T8-b | 单 ZARC | n=0.985 | `V-K1-RC` | `hard_gate_no_reduction`：CPE 拦截，非降维 |
| T8-c | 单 ZARC | n=0.995 | `V-K1-RC` | `hook_unreachable_via_decide` |
| **T8-d** | 同 T8-c | `entry=hook_direct` | 不设 chosen 期望 | **钩子层真实 fits 探针，见 §5.3** |
| T9-a | 单 ZARC | n=0.95 | `V-K1-ZARC` | 低于内联窗口，不得降维 |
| T9-b | 单 ZARC | n=0.965 | `V-K1-ZARC` | 下沿外，不因「接近」误降维 |
| T9-c | 双 ZARC | n=0.975 / 0.85 | `V-K2-ZARC` | `all(n>0.97)` 不满足，不得整模型降维 |

T8-a/b/c/d 共用 seed 3301、Rs=10、R=200、τ=20 ms，只有 n 不同；预检确认
`paired_group=n_window` 的 `noise_draw_sha1` 完全相同。
RWP 阈值沿用第一批 `rwp_budget()`，范围 0.5256%–5.4479%；R/τ/C/n 容差、
`rel_se/tau_sep/frac_best` 门与四轴框架全部不变。

### 3.1 T6-c 的处理原则

T6-c 是**过度拒识挑战**：它应触发 τ 硬门，但 R/n 明显不同。
执行后必须分别报告：硬门是否触发、双弧候选是否被拒、其他候选是否胜出、
真值参数是否可恢复、是否出现明显过度拒识。
**不预设算法必须正确识别两弧**，也不把硬门触发本身写成「验证通过」。

### 3.2 T7 弱弧字段

T7-a/b/c 的弱弧占比均约 `10/210 ≈ 4.76%`。每例必须额外记录：

- `weak_arc_detected`
- `weak_arc_omitted`
- `omission_justified`

`omission_justified` 不能只看最终模型是不是 K1，必须结合：
弱弧真值贡献、参数恢复、残差变化、BIC 与候选池竞争。
若弱弧省略但保留弧参数明显偏移，记「有损简化」，不得算正确简化。

---

## 4. n 评价规则与判据冲突（登记，不调阈值）

### 4.1 四向 n 规则（沿用第一批冻结评价器）

| 真值 → 拟合 | 规则 |
|---|---|
| RC → ZARC | 拟合 n 对理想值 1 |
| ZARC → ZARC | 拟合 n 对真值 n |
| **ZARC → RC** | **真值 n 对理想值 1** |
| **ZARC 真值缺 n → RC** | **fail-closed，`n_abs=None` 不得视为通过** |

**唯一权威来源：`criteria.n_evaluation_rules`。** 矩阵已登记
`n_evaluation_authority='criteria.n_evaluation_rules'`；旧 `criteria.par_rules`
里的 `n_vs_ideal_when` 只作 legacy 不完整描述，已用 `par_rules_note` 标明
「不得用于第二批 n 评价」，避免两个来源冲突。`tol_n_abs=0.02`、
`n_ideal_value=1.0` 保持不变；第一批冻结结果和评价器判据未改。

### 4.2 结构性冲突

内联降维可达窗口 `n∈(0.97,0.98)`，而冻结 `tol_n_abs=0.02` 要求
`n≥0.98` 才允许 ZARC→RC 参数恢复通过，两者没有交集。
因此 T8-a 可以同时出现：

```
dec_ok=True   path_ok=True   par_ok=False   verdict=FAIL
```

这是生产简化策略与参数恢复容差之间的**明确冲突证据**。
本批不修改 `tol_n_abs`、不放宽内联窗口、不把 n 差异藏进 omitted 逻辑。
T8-b（n=0.985）是 RC 直接选择且参数轴可通过的对照。

---

## 5. 判决路径证据与状态

### 5.1 路径审计字段

每例至少记录：

| 字段 | 作用 |
|---|---|
| `chosen_before_adopt` / `chosen_after_adopt` | 降维前后模型 |
| `effective_path` / `effective_path.determinate` | 实际路径及能否确定 |
| `reason_raw` | 原始判决原因，不截断 |
| `gates_raw` | 完整逐候选 hard/warn |
| `rejected_model` | 实际被硬门排除的 candidate model |
| `rejected_gate_raw` | `gates[rejected_model].hard` 的原始文本，不覆盖 |
| `rejected_gate_type` | 由原文映射的规范类型：`tau_sep_hard` / `cpe_hard_gate` / `other` |
| `adopt_result` | 接受 / 拒绝 / 未触发 |
| `inline_bic_delta` | 内联 BIC 差 |
| `cpe_gate_pass` | CPE 硬门是否通过 |
| `tau_gate_checked` / `tau_gate_hard` | τ 门是否检查、是否通过 |

绝不由最终 `chosen` 名称反推路径；无法识别记 `determinate=False`。

**`rejected_gate_type` 证据映射**：必须先保存 `rejected_gate_raw`，再由原文映射：

| 规范类型 | 生产来源 | 源码原文表达式 | 原文示例 | 映射关键词 |
|---|---|---|---|---|
| `tau_sep_hard` | `fit_engine.py:2081` | `hard.append(f'多弧 τ 间距 {tau_sep:.2f} dec 重合退化')` | `多弧 τ 间距 0.30 dec 重合退化` | `τ 间距` + `重合退化` |
| `cpe_hard_gate` | `fit_engine.py:2003` | `hard.append('CPE 指数贴界')` | `CPE 指数贴界` | `CPE 指数贴界` |

其他原文只记 `other`，不强行归类。映射函数为
`make_b325_matrix_batch2.gate_type_from_raw(raw)`，只接受原文一个参数；
`EXPECTED_REJECTION` 前置条件是
`expected_rejection_evidence_ok(raw, rejected_model, gates)` 为 True，
即原文必须确实属于 `gates[rejected_model].hard`。
不得按案例编号、`expected_gate_type` 或 chosen 反填，不得覆盖生产原始诊断。

### 5.2 参数与拓扑审计

每条弧记录：真值类型、拟合类型、R/τ/C（适用时）/n 误差、是否省略、
是否属于不可评价参数、`par_ok` 的具体原因。
沿用 §4.1 四向 n 规则与 fail-closed 保护。

### 5.3 T8-d 钩子探针契约

`entry=hook_direct`，矩阵 `criteria.hook_probe_contract` 已冻结：

1. 先正常调用 `fit_spectrum()`，保存完整 `fits` 与 baseline；
2. 只从**真实 `fits`** 中选择 `probe_chosen_model='V-K1-ZARC'`；
3. 若真实 fits 中候选不存在，或只剩 skipped 占位、必要字段缺失/非有限，
   明确报告 `INPUT_INSUFFICIENT`；**CPE 硬门筛除但条目完整有效时允许探针**；
   **不得伪造候选**；
4. 直接调用 `try_zarc_to_rc_reduction(probe_chosen_model, fits, f, z)`；
5. 对比调用前后 `chosen/reason/gates/fits/zmodel/params/bic/rss_w`；
6. 输出 `pre_screen_hit / accepted / target_model / decision_reason /
   baseline_intact / side_effects`。

`chain_reachability_claim=False`：钩子探针是钩子层证据，
**不构成 `decide` 链路可达的证据**，统计时必须与 T8-c 分开。

#### 5.3.1 生产钩子只读接口审计（本轮核实）

| 项 | 核实结论 |
|---|---|
| 真实签名 | `try_zarc_to_rc_reduction(chosen_model: str, fits: Dict[str, Any], f: np.ndarray, z: np.ndarray) -> Optional[Dict]` |
| 源码位置 | `zarc_rc_reduction_integration.py:537`（`inspect.signature` 与源码行号双向确认） |
| 读取的 fits 字段 | `fits[chosen_model]`，再取 `params / rss_w / bic`（:589-621） |
| `fit_spectrum` 是否保留 `V-K1-ZARC` | **是**：:2877 建 `fits`，:2968 逐候选写入；:3051 返回完整 `fits` |
| 硬门排除后是否可读 | **是**：CPE 门 @:2002 只写 `diag[m].hard`，@:2120 从 `ok` 列表排除，不删 `fits`；直接探针仍可读取该候选 |
| 返回 None 条件 | chosen 为 None / 非 V-K*ZARC / diffusion 或 L / 无 baseline / K 无效 / 无弧 / 无 `n>0.99` |
| 拒绝条件 | 无合格弧 @632；无拓扑通过 @671；最终重拟合失败/不收敛/RWP 无效 @751 |
| 接受条件 | `n>0.99` @58-90；`rss_loss≤0.01` @293；`ΔBIC<-6` 强支持、`[-6,6]` 简约接受、`>6` 拒绝 @297-306；最终 `fit_one` 收敛且 RWP 有效 @718-747 |
| 可能写回 | 仅目标模型不在 `fits` 且最终拟合有效时 `fits[target_model]=final_raw` @741-743；decide 包装层另写 `diag.zarc_rc_reduction` 并改 chosen/reason @2234-2248 |
| 返回键 | `accepted / original_model / target_model / arcs_to_reduce / original_params / target_params / original_bic / target_bic / original_rss / target_rss / decision / conversion_diagnostics / decision_version / all_eval_results` |
| 候选可用性 | **CPE 硬门排除不等于 INPUT_INSUFFICIENT**：硬门只写 `diag.hard`，`fits['V-K1-ZARC']` 仍存在；只要该条目含完整 `params/rss_w/bic` 且非 skipped 占位，允许直接探针 |
| INPUT_INSUFFICIENT | 仅当候选不存在、被 C4/BIC 剪枝后只剩 skipped 占位、或必要字段缺失/非有限；记 `hook_probe_status=INPUT_INSUFFICIENT` + `verdict=INDETERMINATE` + `path_ok=False`，不得伪造候选或调用钩子 |
| 副作用边界 | 直接钩子只审计 `fits` 是否写回 `target_model` 与原始 baseline 是否保持；`chosen/reason/gates` 属 `decide` 包装层状态，未调用包装层时不得冒充钩子副作用 |

详细逐条证据见 `STAGE_B325_BATCH2_HOOK_AUDIT.md`。

### 5.4 七状态判决（矩阵唯一最终规则）

矩阵 `criteria.verdict_policy` 已统一为七状态；旧三状态移入
`verdict_policy_legacy_v3` 并标为 LEGACY，不得用于第二批最终判决。

| 状态 | 含义 |
|---|---|
| `PASS` | `fit_ok ∧ par_ok is True ∧ id_ok ∧ dec_ok ∧ path_ok` |
| `ACCEPTED_SIMPLIFICATION` | `fit_ok ∧ par_ok=="omitted" ∧ id_ok ∧ dec_ok ∧ path_ok` |
| `EXPECTED_REJECTION` | 预登记硬门拒绝被实际触发，且 reason/gates 有证据；不要求 fit/par 通过 |
| `UNEXPECTED_REJECTION` | 发生拒绝但不在预登记预期内，或拒绝理由与登记路径不一致 |
| `UNEXPECTED_REDUCTION` | 有明确降维证据，且本例预登记不得降维；证据不足不得记此状态 |
| `FIT_FAILURE` | `fit_spectrum` 调用异常或结果不可用；与「算法正确拒识」严格区分 |
| `INDETERMINATE` | 证据不足（含 T8-d `INPUT_INSUFFICIENT`、`determinate=False` 且无其他证据） |

`path_ok` 是第五轴并参与最终状态：除 `EXPECTED_REJECTION`、`FIT_FAILURE`、
`INDETERMINATE` 外，其余状态均要求 `path_ok=True`；只能由 reason/gates/adopt
证据判定，不得由 chosen 名称反推。

**拒绝证据对象**：必须记录实际被硬门排除的 `rejected_model` 与
`rejected_gate_type`，检查 **`gates[rejected_model].hard`**，而不是只检查最终
`chosen`；reason 仅作交叉确认，不得由 chosen 名称推断硬门或降维。
矩阵已登记 `expected_rejected_model` / `expected_gate_type`
（T6-a/c：`V-K2-ZARC` + `tau_sep_hard`；T8-b/c：`V-K1-ZARC` + `cpe_hard_gate`）。
`rejected_gate_type` 只能从 `rejected_gate_raw` 映射（见 §5.1），不得由预期反填。
实际模型与硬门类型都匹配且证据完整 → `EXPECTED_REJECTION`（`path_ok=True`）；
出现硬门但对象或类型不匹配 → `UNEXPECTED_REJECTION`。

**状态优先级（自上而下首个命中，唯一输出）**：

```
FIT_FAILURE
→ EXPECTED_REJECTION
→ UNEXPECTED_REJECTION
→ UNEXPECTED_REDUCTION
→ INDETERMINATE
→ PASS
→ ACCEPTED_SIMPLIFICATION
```

`UNEXPECTED_REDUCTION` vs `INDETERMINATE`：有明确降维证据且本例不允许降维 →
前者；证据不足以确认是否发生降维 → 后者，两者不同时成立。
`EXPECTED_REJECTION` 优先于 `UNEXPECTED_REDUCTION`，因为预期硬门已构成完整路径证据。
`FIT_FAILURE` vs `INDETERMINATE`：前者是调用失败/无可用拟合结果，后者是拟合存在
但路径或字段证据不足（含 hook `INPUT_INSUFFICIENT`）。

不设统一成功率；分别统计：路径判据正确率、拟合质量通过率、参数恢复通过率、
物理拓扑识别率、合理简化率、错误拒识率、非预期降维率。
测试失败不得自动触发阈值调整；先归因于真实不可辨识、候选池不足、拟合失败、
判决实现错误或冻结判据不适合该物理场景，再决定是否另立修订任务。

---

## 6. 预检结果（本轮实际运行，无拟合）

```
cases=13  problems=0
mode=PREFLIGHT_ONLY_NO_FIT_CALLED  fit_calls=0  passed=True
matrix_sha1=5c0c4a49507035a4163747d1ee8e5c2b27e2195d
independent_forward_all_pass=True
paired_groups=['n_window']
source_audit.fe_sha256=c9d0a5855de56c4c9ae2a28ab1add0d15176943bf797e935289d115ba80edcc6
source_audit.git_head=d9390ab289d8cba53504ea445c4fb2e40e7df1cd
```

预检只做：参数映射、独立物理正演 + 1% 扰动负对照、观测指纹、配对噪声抽样、
候选池合法性、T6-c/T7/T8/T8-d 设计不变量、来源审计。
**没有调用 `fit_spectrum()`、`decide()` 或降维钩子。**

---

## 7. 执行门禁与冻结记录

1. 本轮为**第二批设计冻结版**：13 例矩阵、四向 n 规则、钩子契约与五轴评价已固定；
2. 审查通过后，才编写第二批执行器（含 `hook_direct` 分支与路径证据落盘）；
3. 执行器默认仍须 `fit_calls=0`，显式批准后才启动 13 次调用；
4. 不修改生产代码、矩阵阈值或第一批冻结结果；
5. 不运行 101 条全量回归。

**当前未获执行批准，不启动任何真实拟合。**

---

## 8. 最终复核修订记录（相对 `6eb8eab`）

| # | 复核项 | 修订 |
|---|---|---|
| 1 | 七状态未统一 | `criteria.verdict_policy` 改为七状态并写明 `path_ok` 参与规则、EXPECTED/UNEXPECTED_REJECTION 与 FIT_FAILURE/INDETERMINATE 区分；旧三状态移入 `verdict_policy_legacy_v3` 标为 LEGACY |
| 2 | n 规则双来源 | `n_evaluation_authority='criteria.n_evaluation_rules'`；`par_rules_note` 标旧规则 incomplete/legacy；四向规则与 `tol_n_abs=0.02`、`n_ideal_value=1.0` 全部保留 |
| 3 | T8-d 接口未核验 | 只读核实签名、源码位置、fits 字段、硬门后可读性、返回/拒绝/写回与 INPUT_INSUFFICIENT；结论写入 `criteria.hook_interface_audit` 与 `STAGE_B325_BATCH2_HOOK_AUDIT.md` |

13 例输入、实验参数、冻结阈值与第一批结果均未改；未执行拟合、未新增
`--execute` 入口、未运行 101 条全量回归、未改生产代码。

---

## 9. 最终细节修订记录（相对 `ebb19d6`）

| # | 问题 | 修订 |
|---|---|---|
| 1 | `EXPECTED_REJECTION` 检查 `gates[chosen].hard` 可能查错对象 | 改为记录 `rejected_model` / `rejected_gate_type`，检查 `gates[rejected_model].hard`；与预登记 `expected_rejected_model` / `expected_gate_type` 双向匹配；路径符合时 `path_ok=True`；不从 chosen 名称推断 |
| 2 | `UNEXPECTED_REDUCTION` 与 `INDETERMINATE` 重叠 | 明确「有明确降维证据且不允许降维」vs「证据不足」；写入七状态优先级，自上而下首个命中唯一输出 |
| 3 | T8-d 把 CPE 硬门排除误当输入不足 | 明确硬门不删 fits；只要真实条目含 `params/rss_w/bic` 且非 skipped 占位即可直接探针；仅候选缺失/剪枝占位/字段缺失才 `INPUT_INSUFFICIENT`；区分直接钩子副作用与 decide 包装层状态 |

13 例输入、阈值、第一批结果与生产代码未动；预检仍为 13 cases / `fit_calls=0`；
等待最终审查，不自行启动第二批拟合。

---

## 10. 最终冻结前一致性修订（相对 `76cd0a6`）

| # | 遗留问题 | 修订 |
|---|---|---|
| 1 | §5.3 仍写「已被硬门筛除→输入不足」 | 统一为：CPE 硬门排除但真实 `fits` 条目完整/有效/非 skipped → 允许直接探针；仅候选不存在、skipped 占位、字段缺失/非有限 → `INPUT_INSUFFICIENT`。生成器与矩阵同步，重生成不会恢复旧规则 |
| 2 | `states.UNEXPECTED_REDUCTION` 仍含「路径证据不足」 | 改为「有明确降维证据且本例不允许降维」；无法确认 → `INDETERMINATE`。13 例矩阵、生成器、设计文档三处一致 |
| 3 | `rejected_gate_type` 缺证据映射 | 执行器必须保留 `rejected_model / rejected_gate_raw / rejected_gate_type`；先有 `gates[rejected_model].hard` 原文，再按「τ 间距+重合退化」→`tau_sep_hard`、「CPE 指数贴界」→`cpe_hard_gate` 映射；其他记 `other`；不得按编号或预期反填，不覆盖生产诊断 |

13 例输入、冻结阈值、第一批结果与生产代码未改；未执行拟合、未新增
`--execute`、未运行 101 条回归。等待最终审查。

---

## 11. 硬门原文映射证据闭环（相对 `9df71ab`）

- 从生产源码逐行提取两类硬门原文：`fit_engine.py:2081` 的
  `多弧 τ 间距 … dec 重合退化` 与 `:2003` 的 `CPE 指数贴界`；
  记录源文件、行号、表达式、原文示例和映射关键词，并写入矩阵
  `criteria.verdict_policy.gate_type_evidence_mapping.rules`。
- 新增纯函数 `gate_type_from_raw(raw)`：只按原文关键词映射为
  `tau_sep_hard` / `cpe_hard_gate` / `other`；函数签名只有 `raw`，
  从接口上禁止传入 `case_id / expected_gate_type / chosen`。
- 新增 `expected_rejection_evidence_ok(raw, rejected_model, gates)`：
  只有原文确实属于 `gates[rejected_model].hard` 才允许判 `EXPECTED_REJECTION`。
- 设计不变量测试增加 3 项（总 12/12）：τ/CPE/未知/空原文映射、
  原始 hard 证据前置条件、不得反填。
- 13 例输入、阈值、第一批结果与生产代码未改；预检仍
  `13 cases / fit_calls=0 / problems=0`。等待最终冻结审查。

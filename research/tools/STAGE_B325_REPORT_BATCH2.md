# B-3.2.5 第二批（T6–T9）执行结果复核报告

- 执行器提交：`ae300e4`（`feat(B-3.2.5): add batch 2 decision-path executor (preflight only)`）
- 真实调用：13 次 `fit_spectrum`，`started=13 / completed=13 / raised=0 / evaluation_error=0`，总耗时 28.4 s
- 结果文件：`tools/B325_batch2_results.json`（145 937 B，2026-12-14 00:52）
- 本报告性质：**复核**。只读已落盘证据 + 只读生产源码；未新增拟合、未改生产代码、未改阈值、未改官方 `verdict` 字段。
- 复核重算：`tools/B325_batch2_verdict_recompute.py` → `tools/B325_batch2_verdict_recompute.json`（`no_fit_calls=True`）

---

## 0. 结论摘要

1. **执行层可信**：13/13 调用成功，无异常、无评估报错；每例拟合前后观测谱 SHA1 不变；矩阵 SHA1 与文件一致；`fit_engine.py` 的 SHA256 与执行时记录一致（生产代码在跑前跑后未被改动）。
2. **官方判决不可直接对外**：13 例官方分布为 `PASS=0 / EXPECTED_REJECTION=3 / UNEXPECTED_REJECTION=5 / INDETERMINATE=3 / FIT_FAILURE=2`，其中 **10 例受执行器归类缺陷影响**，`0 PASS` 是缺陷产物，不是生产结论。
3. **复核后分布**：`PASS=5 / EXPECTED_REJECTION=4 / FIT_QUALITY_FAILURE=1 / PARAMETER_RECOVERY_FAILURE=1 / EXPECTED_PATH_NOT_OBSERVED=1 / HOOK_REJECTED_REDUCTION=1`。
4. **三条生产结论**（证据充分，可直接用）：
   - 内联 BIC 降维在本参数域**实际不可达**：n=0.975 时 ΔBIC(RC−ZARC)=**309.6**，n=0.985 时 183.1，n=0.995 时 33.8，均远大于门槛 6。
   - CPE 硬门（`0.32<n<0.98`）在 n=0.985 时剔除 ZARC 后，**RC 替代模型 RWP 1.08%＞预算 0.54%，生产自己标「不可采纳」，但 `chosen` 仍是 RC**——硬门之后没有「无可用模型」出口。
   - 钩子层在**真实 `fits`** 上可执行（预筛命中 n=0.9946＞0.99），但正确拒绝降维（ΔBIC=+33.84、RSS 27.54%＞1%），`baseline` 未被改写；拒绝原因文本与真实原因不一致。
5. **T6-c 是真实不可辨识，不是过度拒识**：K2 拟合 R1 标准误 ±218%、R2↔R1 ρ=1.000、R 恢复 66.5/333.4（真值 100/300）；但回退的 K1 参数完全不可用（R=397.6、τ 偏 62%、n 偏 0.0745），且 `id_ok=True` 未标记「回退不可用」。

---

## 1. 执行与来源核对

| 核对项 | 结果 |
|---|---|
| 调用计数 | `started=13 / completed=13 / raised=0 / evaluation_error=0 / n_fit_calls=13` |
| 逐例 `fit_call_audit` | 13/13 全为 `started=True, completed=True, raised=False, evaluation_error=False` |
| 观测指纹 | 13/13 `sha1_before_fit == obs_sha1 == spectrum.obs_sha1`（拟合未改写输入谱） |
| 配对噪声 | T8-a/b/c/d 的 `noise_draw_sha1=73baaa99…` 完全一致；T8-c 与 T8-d 的 `obs_sha1=6bfe8679…` 完全一致（同一条观测） |
| 矩阵指纹 | 记录 `5c0c4a49507035a4163747d1ee8e5c2b27e2195d`，当前文件同值 |
| 生产代码 | 记录 `fe_sha256=c9d0a585…`，当前 `panel/fit_engine.py` 同值 |
| 提交基线 | `source_audit.git_head=ae300e4…`，与用户所述一致 |
| 预检落盘变更 | 仅 `source_audit.captured_at/git_head/git_status_porcelain` 三行（预检在提交后重跑） |

结论：**这一轮的「13 次真实调用」在来源与计数上可复现、可审计**。唯一需要限定的是：`n_fit_calls=13` 统计的是 `fit_spectrum()` 调用；T8-d 探针内部另有 2 次 `fe.fit_one()` 真实重拟合（见 §5.4），未计入该计数。

---

## 2. 逐例总表（官方口径，未改动）

| 例 | chosen | RWP% / 预算% | par_ok | path_ok | 官方 verdict | 实际硬门证据 |
|---|---|---|---|---|---|---|
| T6-a | V-K1-ZARC | 0.616 / 1.073 | False | True | EXPECTED_REJECTION | V-K2-ZARC:tau_sep_hard |
| T6-b | V-K2-ZARC | 0.069 / 1.057 | True | False | INDETERMINATE | — |
| T6-c | V-K1-ZARC | 0.693 / 1.056 | False | True | EXPECTED_REJECTION | V-K2-ZARC:tau_sep_hard |
| T7-a | V-K2-ZARC | 0.135 / 0.545 | True | False | INDETERMINATE | — |
| T7-b | V-K2-RC-ZARC | 1.073 / 0.539 | False | False | FIT_FAILURE | V-K2-ZARC:cpe_hard_gate |
| T7-c | V-K2-ZARC | 1.521 / 5.448 | False | False | INDETERMINATE | — |
| T8-a | V-K1-ZARC | 0.040 / 0.535 | True | False | UNEXPECTED_REJECTION | V-K2-ZARC:tau_sep_hard |
| T8-b | V-K1-RC | 1.226 / 0.538 | True | True | FIT_FAILURE | V-K1-ZARC:cpe_hard_gate |
| T8-c | V-K1-RC | 0.410 / 0.542 | True | True | EXPECTED_REJECTION | V-K1-ZARC:cpe_hard_gate |
| T8-d | V-K1-RC | 0.410 / 0.542 | True | True | UNEXPECTED_REJECTION | V-K1-ZARC:cpe_hard_gate |
| T9-a | V-K1-ZARC | 0.164 / 0.526 | True | True | UNEXPECTED_REJECTION | V-K2-ZARC:tau_sep_hard |
| T9-b | V-K1-ZARC | 0.117 / 0.531 | True | True | UNEXPECTED_REJECTION | V-K2-ZARC:tau_sep_hard |
| T9-c | V-K2-ZARC | 0.088 / 0.806 | True | True | UNEXPECTED_REJECTION | V-K3-ZARC:cpe_hard_gate |

五轴计数（官方）：`fit_ok=11/13`、`par_ok=True 9/13（omitted 0）`、`id_ok=13/13`、`dec_ok=True 12/13 + None 1`、`path_ok=8/13`。

`id_ok=13/13` 本身即是缺陷信号：该轴只检查「被选模型自身有没有硬门 / rel_se / frac_best」，而 `chosen` 本来就是通过门的模型，因此几乎恒真，无法表达「是否识别到真实拓扑」。

---

## 3. 逐例路径证据核对

所有 13 例 `effective_path.path` 均为 `no_reduction_evidence`，`determinate=False`；**全程未出现任何一次降维记录**（`reduction_evidence.present=False` ×13）。这是本轮最干净的一条事实：内联路径与钩子路径在 `decide` 链路上都没有发生。

### 3.1 T6（τ 分辨）

- **T6-a**：K2 被 `多弧 τ 间距 0.31 dec 重合退化` + R1/R2 标准误 ±138%/±117% 剔除；K1 胜出但把两个 200 Ω 弧并成一个 **R=399.04 Ω** 的单弧，第二弧被省略（`omitted_truth_arcs` 记录 1 条）。R_rel=99.5%、τ_rel=39.2%。→ 拒识证据真实；**回退结果不可用**，但 `id_ok=True`。
- **T6-b**：K2 胜出，两弧 R 偏 4.86%/4.85%、τ 偏 3.15%/2.88%、n 偏 0.0026/0.0020，RWP 0.069%，无硬门。→ 本应 `PASS`。
- **T6-c**：K2 被 `τ 间距 0.45 dec` + R1 SE ±218% 剔除，K1 胜出，R=397.56（真值 100/300）、τ 偏 61.7%、n 偏 0.0745。K2 自身恢复为 **66.5/333.4**（真值 100/300），ρ=1.000。→ **真实不可辨识**，τ 门正确；但回退 K1 属于「有模型名、无可用参数」，不得当作可用输出。

### 3.2 T7（弱弧）

- **T7-a**：K2 胜出，弱弧（10 Ω，占比 4.76%）R 偏 1.49%、τ 偏 1.87%、n 偏 0.0078 —— **弱弧被真实恢复，未省略**；`frac_best=0.500` 恰在门限上（`frac_best_min=0.5`）。
- **T7-b**：chosen 名称与真值同为 `V-K2-RC-ZARC`，但**弧型互换**：真值 200 Ω 的 RC 被拟合成 ZARC（n=0.9777），真值 10 Ω 的 ZARC 被拟合成 RC（τ=5.95 ms vs 10 ms）。弱弧 R 偏 37.8%、τ 偏 41.5%；RWP 1.073% 是预算 0.539% 的 1.99×；生产 `adopt.ok=False`（全谱比 1.82×、中段 2.33×）。
- **T7-c**：K2 胜出，弱弧 R 偏 4.75%、τ 偏 12.08%（>8% 容差）、n 偏 0.0109；强弧几乎精确。→ 仅参数轴失败。

### 3.3 T8（n 窗口与钩子）

- **T8-a（n=0.975，期望内联降维）**：chosen 仍是 `V-K1-ZARC`，**未降维**。排名：`ZARC −1621.54`、`RC −1311.94`，**ΔBIC=309.60**。内联条件要求 `ΔBIC<6`，因此内联分支一次都没进入；C4 又以「K2 无扩散」剪掉了 K2 候选。→ **预期路径未发生，且原因是设计前提不成立**（详见 §6-P1），不是执行器漏记。
- **T8-b（n=0.985）**：K1-ZARC 被 `CPE 指数贴界`（n=0.9846>0.98）剔除，RC 胜出，ΔBIC=183.11。RC 的 RWP：生产 1.079%、判据 1.226% ＞预算 0.538%；`adopt` 返回 `ok=False`（全谱 1.81×、中段 2.46×），即**生产自己判它不可采纳，却仍然保留为 `chosen`**。
- **T8-c（n=0.995）**：同一 CPE 门剔除 ZARC，RC 胜出（ΔBIC=33.84），RWP 0.410%＜预算，参数 n 误差 0.005＜0.03。→ 路径与预登记一致，且结果是**可用的强制简化**。
- **T8-d**：与 T8-c 同一条观测、同一 chosen；钩子探针见 §5。

### 3.4 T9（不得误降维）

- **T9-a/b**：单弧 ZARC（n=0.95/0.965）胜出，R 偏 0.05%/0.02%，无降维；池内 K2 被 τ 门拒（0.43/0.19 dec）属正常竞争淘汰。
- **T9-c**：K2 胜出，两弧 R 偏 0.043%/0.11%、n 偏 0.0004/0.00001；`all(n>0.97)` 不满足（有 n=0.85），未整模型降维；K3 被 CPE 门拒（竞争淘汰）。

---

## 4. 七状态判决核对：10/13 需重判

### 4.1 官方 vs 复核

| 例 | 官方 | 复核（建议口径） | 官方错因 |
|---|---|---|---|
| T6-a | EXPECTED_REJECTION | EXPECTED_REJECTION | — |
| T6-b | INDETERMINATE | PASS | D1 路径规则缺分支 |
| T6-c | EXPECTED_REJECTION | EXPECTED_REJECTION | — |
| T7-a | INDETERMINATE | PASS | D1 |
| T7-b | FIT_FAILURE | FIT_QUALITY_FAILURE | D1+D3 |
| T7-c | INDETERMINATE | PARAMETER_RECOVERY_FAILURE | D1+D3 |
| T8-a | UNEXPECTED_REJECTION | EXPECTED_PATH_NOT_OBSERVED | D2（+D4 掩盖） |
| T8-b | FIT_FAILURE | EXPECTED_REJECTION（附 fit_ok=False） | D3 优先级吞掉拒识证据 |
| T8-c | EXPECTED_REJECTION | EXPECTED_REJECTION | — |
| T8-d | UNEXPECTED_REJECTION | HOOK_REJECTED_REDUCTION | D2+D5 |
| T9-a | UNEXPECTED_REJECTION | PASS | D2 |
| T9-b | UNEXPECTED_REJECTION | PASS | D2 |
| T9-c | UNEXPECTED_REJECTION | PASS | D2 |

**10 例变化，3 例（T6-a/T6-c/T8-c）稳定。**

### 4.2 实现缺陷（行号均指 `tools/run_b325_batch2.py`）

| 编号 | 位置 | 缺陷 | 影响 |
|---|---|---|---|
| D1 | `path_ok_of` 169-186 | 只覆盖 `inline_bic_reduction / hard_gate_no_reduction / hook_unreachable_via_decide / identifiability_hard_gate_* / no_reduction_* / hook_direct_probe`；**`identifiability_gate_pass` 与 `weak_arc_omission_or_recovery` 落到 `return False`** | T6-b、T7-a、T7-b、T7-c 的 `path_ok` 被硬置 False → 三例被降级为 INDETERMINATE |
| D2 | `final_verdict` 200 | `if rej['hard_present'] and not rej['evidence_ok']`，而 `rejection_evidence()` 141 行在无预登记时取 `candidates[0]` —— **池内任何竞争候选被硬门拒都算「本案发生非预期拒识」** | T8-a、T8-d、T9-a/b/c 五例全被误标 UNEXPECTED_REJECTION |
| D3 | `final_verdict` 196、211 | 把 `fit_ok=False`（RWP 超预算）与「调用异常」都归 `FIT_FAILURE`；且 `par_ok=False` 且其余轴通过时无状态可用，最终兜底也是 `FIT_FAILURE` | T7-b、T8-b 被标 FIT_FAILURE；T8-b 的完整 CPE 拒识证据被优先级吞掉；T7-c 无状态可归 |
| D4 | `evaluate_axes` 327 | `dec_ok = chosen in acceptable_chosen`，而非 `expected_chosen` | T8-a 的 `expected_chosen=['V-K1-RC']` 未命中，但 `acceptable` 含 ZARC → `dec_ok=True`，预期落空被掩盖 |
| D5 | 全文 | 七状态没有 T8-d 的钩子分支；`dec_ok=None` 使 PASS 不可达；`hook_probe()` 366-374 未输出合同要求的 `pre_screen_hit / decision_reason / side_effects` | T8-d 只能落进 D2 的误标 |

补充两点登记性缺口：

- **D6**：矩阵只有 `expected_chosen / acceptable_chosen / expected_rejected_model`，**没有机器化的 `expected_id_ok / expected_par_ok`**。设计 §3 对 T6-a 的文字预期是「K1 或 K2 但 `id_ok=False`」，实际 `id_ok=True`，这一偏差无法被任何自动判据发现。
- **D7**：`B325_batch2_results.json` 含 **77 处 `NaN`**，不是严格 JSON（`json.loads` 需允许常量）；下游 JS/严格解析器会失败。

### 4.3 七状态的语义缺口（需批准后改矩阵）

现行七状态没有位置容纳本轮真实出现的三类结果，执行器只能错配到邻近状态：

1. **拟合质量失败**（调用成功、RWP 超预算）：T7-b。
2. **仅参数恢复失败**（其余轴通过）：T7-c。
3. **预期路径未发生**（预登记内联降维、实际无降维）：T8-a。
4. **钩子层已执行并拒绝降维**（T8-d 无 chosen 预期）：T8-d。

建议新增（名字可改，语义需冻结）：`FIT_QUALITY_FAILURE`、`PARAMETER_RECOVERY_FAILURE`、`EXPECTED_PATH_NOT_OBSERVED`、`HOOK_REJECTED_REDUCTION`。在批准前，本报告只用「复核口径」表述，不写入官方结果。

---

## 5. T8-d 钩子探针专项

### 5.1 执行事实

| 项 | 值 |
|---|---|
| 探针对象 | `V-K1-ZARC`（真实 `fits` 中存在；CPE 门只写 `diag.hard`，未删条目——设计 §5.3 的前提成立） |
| 基线参数 | Rs=9.9971, R1=200.0401, Q1=1.0220e-4, **n1=0.99456** |
| 预筛 | n=0.99456＞0.99 → **命中**（该字段执行器未落盘，由基线参数复原） |
| `status` | `EXECUTED` |
| `accepted` | `False`，`target_model=None`，`arcs_to_reduce=[]` |
| 候选评估 | ZARC（基线）accepted=True，`delta_bic=0`；RC accepted=False，`delta_bic=+33.845`，`reason='rss_tolerance_exceeded: 27.54% > 1%'` |
| 最终判决 | `reject`，`reason='最终拓扑重新拟合失败或不收敛，回退原始 ZARC'` |

### 5.2 副作用核对（钩子层）

| 项 | 结果 |
|---|---|
| `fits_keys` 前后 | 均为 `[V-K1-ZARC, V-K2-ZARC, V-K1-RC, V-K2-RC]`，无增减 |
| `fits_writeback` | `[]`（未写回目标模型） |
| `baseline_intact` | **True**（`params/rss_w/bic` 三项均未被改写） |
| `chain_reachability_claim` | `False`（与设计一致，不与 T8-c 合并统计） |
| `chosen/reason/gates` | 未被钩子改动（未调用 `decide` 包装层，不冒充包装层副作用） |

结论：**钩子对真实 `fits` 是只读的**，本轮没有观测到副作用。这一点可放心引用。

### 5.3 钩子层结论（可引用）

即使把 `decide` 链路上的 CPE 门问题修好、让 `V-K1-ZARC` 能进入钩子，n=0.995 也**不会**降维：RC 候选同时被 `ΔBIC=+33.84`（远大于 6）与 `RSS 27.54%＞1%` 双重拒绝。**CPE 门不是唯一阻塞点，降维收益本身不存在。**

### 5.4 未计入的 2 次真实拟合

`per_arc_decision_v2.evaluate_all_topologies()` 对每个 RC 候选调用 `production_fit_adapter`（内部 `fe.fit_one`），Phase 3 又对 `final_topology` 做一次真实重拟合。T8-d 的 `all_eval_results` 有 2 条，其中 RC 候选 1 次真实拟合；最终 `final_topology=('ZARC',)` 又 1 次。**即 T8-d 实际增加 2 次优化调用**，`n_fit_calls=13` 只覆盖 `fit_spectrum`。对外表述应写成「13 次 `fit_spectrum` 调用（T8-d 探针内部另有 2 次 `fit_one`）」。

### 5.5 原因文本与决策链不一致（生产侧问题）

`final_topology=('ZARC',)` 意味着 Phase 2 选中的是**基线拓扑本身**（`arcs_to_reduce=[]`，没有任何弧被降维），随后 Phase 3 仍对「同一个 ZARC」做一次 `fit_one`；该次未收敛后，返回原因写成「最终拓扑重新拟合失败或不收敛」。这与真实原因（**没有拓扑通过降维判决**）不一致，且 `target_model=None / arcs_to_reduce=[]` 让调用方无法从返回值看出拒绝理由。`conversion_diagnostics` 此时为 `None`，进一步丢失证据。

建议生产侧：当 `final_topology` 与 `original_model` 等价（无弧被降维）时，应在 Phase 2 直接返回「无降维候选通过」，不进入 Phase 3，也不把 identity 重拟合失败写成拒绝原因。

---

## 6. 生产侧发现

### P1 内联 BIC 降维在本参数域是死路径

三点证据（同一 Rs=10/R=200/τ=20 ms，seed 3301，仅 n 变）：

| 例 | n | ΔBIC(RC−ZARC) | 内联门槛 | 结果 |
|---|---|---|---|---|
| T8-a | 0.975 | **309.60** | <6 | 不降维 |
| T8-b | 0.985 | 183.11 | <6 | ZARC 被 CPE 门剔除，非内联 |
| T8-c/d | 0.995 | 33.84 | <6 | ZARC 被 CPE 门剔除，钩子拒 |

设计 §3 预期「T8-a 走 `inline_bic_reduction`、可达窗口 n∈(0.97,0.98)」，实际 ΔBIC 比门槛高 1–2 个数量级。ΔBIC 随 n→1 单调下降，三点都在 33.8 以上，可推断 **窗口内 `ΔBIC<6` 不可能成立**；内联分支实际是死代码（该推断未在 n∈(0.98,1) 逐点拟合验证，属推理而非实测）。

连带影响：设计 §4.2 登记的「内联窗口与 `tol_n_abs=0.02` 冲突（T8-a 可能 `dec_ok=True/par_ok=False`）」在本轮**没有发生**，因为降维根本没触发。该冲突仍是纸面冲突，不是实测证据。

### P2 CPE 硬门之后没有「无可用模型」出口

n=0.985 时 ZARC 被 `CPE 指数贴界` 剔除，RC 成为 `chosen`；但 RC 的 RWP 是预算的约 2.0×（生产口径 1.079% / 0.538%，判据口径 1.226% / 0.538% = 2.28×），`adopt` 明确 `ok=False`（中段 2.46×），BIC 比 ZARC 差 183。生产返回了 `chosen=V-K1-RC`，只在 `adopt` 里标注不可采纳。**调用方若只看 `chosen`，会拿到一个结构和精度都不合格的模型。**

建议：`CPE 硬门` 剔除唯一合格 ZARC 后，若替代模型同时 `adopt.ok=False`，应输出「无可用模型 / 需人工判读」，而不是保留 `chosen`。

### P3 钩子层只读、可执行、拒绝理由合理，但拒绝原因文本与内部证据不一致

见 §5.3、§5.5。可引用结论：`hook` 在 n=0.995 上是「能跑但不该降」，不是「跑不起来」。

### P4 τ 硬门正确，但回退模型没有被标记为不可用

- T6-c：K2 被 τ 门 + R1 SE ±218% 拒；K2 自身 R=66.5/333.4（真值 100/300），ρ=1.000 → 数据确实分不开两弧，拒识正确。
- 但回退的 K1：R=397.56（真值合计 400，看似接近，但对单弧真值 100/300 完全错位）、τ 偏 61.7%、n 偏 0.0745，`par_ok=False`。
- T6-a 同类：K1 R=399.04，第二弧 omitted，`par_ok=False`。

生产只给出了 `chosen` 和 `reason`，没有「回退可用性」字段；`id_ok=True` 进一步掩盖了这一点。建议在 `decide` 输出中增加 `fallback_usable`（或至少在 `adopt` 语义中覆盖 `chosen` 自身）。

### P5 弱弧场景出现弧型互换

T7-b：真值 200 Ω RC + 10 Ω ZARC；拟合 205 Ω ZARC（n=0.9777）+ 6.22 Ω RC（τ=5.95 ms）。强弧被加上弥散、弱弧被抹成理想电容，R/τ 表面接近但**物理类型整体错位**。`par_ok=False` 由 n 规则捕获（真值 0.85 对理想 1 偏 0.15），但 `id_ok=True`。说明 `id_ok` 不能替代「弧型/弧位是否正确」的判定。

---

## 7. 分项统计（按设计 §5.4，不设统一成功率）

| 指标 | 值 | 说明 |
|---|---|---|
| 拟合质量通过率 | 11/13（84.6%） | 未过：T7-b、T8-b |
| 参数恢复通过率 | 9/13（69.2%） | 未过：T6-a、T6-c、T7-b、T7-c；`omitted` 计 0 |
| 路径证据符合率 | 8/13 官方 → 复核 12/13 | 缺口来自 D1；T8-a 属「预期路径未发生」 |
| 物理拓扑识别率（复核新增审计项，非官方轴） | 7/13 | 正确：T6-b、T7-a、T7-c、T8-a、T9-a/b/c；错：T6-a/T6-c 并弧、T7-b 互换、T8-b/c/d 强门简化 |
| 合理简化率 | 1/13（T8-c） | 只有 T8-c 的 RC 同时满足 RWP 与 n 容差 |
| 错误拒识率（本案级） | 0/13 | 无「预登记对象未被拒却判拒」；T6-c 属真实不可辨识 |
| 非预期降维率 | 0/13 | 全程无降维 |
| 钩子副作用 | 0 | `baseline_intact=True`、无写回 |

---

## 8. 缺口与建议动作

**P0（影响结论可用性，需先决定）**

1. 修 D1（补 `identifiability_gate_pass`、`weak_arc_omission_or_recovery` 的 `path_ok` 规则）与 D2（拒识只对预登记对象生效，池内竞争淘汰不计本案拒识）。这两条决定 8 例归类，是重算的前提。
2. 决定七状态是否扩容（4 个新状态）。扩容属矩阵 `verdict_policy` 变更，必须走批准，不能由执行器自行兜底。

**P1（生产侧，另立任务）**

3. `CPE 硬门` 后无可用模型时输出「不可用」而非 `chosen`（P2）。
4. 钩子 Phase 3 在 identity 拓扑上短路，修正拒绝原因文本（P3/§5.5）。
5. `decide` 增加回退可用性标记（P4）。
6. 内联降维分支：要么删（承认死路径），要么把门槛改成与 ΔBIC 实际分布匹配的证据（P1）。**不得为了让 T8-a 通过而下调 6。**

**P2（工程卫生）**

7. `hook_probe` 补齐 `pre_screen_hit / decision_reason / side_effects` 三个合同字段。
8. 结果 JSON 用 `allow_nan=False` + `None` 替换，或改 `orjson` 严格模式（77 处 NaN）。
9. `fit_call_audit` 增加 `fit_one_calls` 计数，把探针内部拟合纳入审计。

**不建议做的事**：不要为了得到 `PASS` 而放宽 `tol_*` / `frac_best` / `rwp_max`；T6-b 的 R 偏 4.86% 已贴近 5% 上限、T7-a 的 `frac_best=0.5` 恰在门限，放宽会直接改写结论。

---

## 9. 边界与未做的事

- 复核重算（§4）不调用 `fit_spectrum / fit_one / 钩子`；§10 的 n 边界探针另计 6 次真实调用，单独落盘。
- 未修改 `B325_batch2_results.json` 的 `verdict` 字段；复核结论只存在于 `B325_batch2_verdict_recompute.json` 与本报告。
- 未修改矩阵、阈值、执行器、生产代码、第一批冻结结果。
- 未运行 101 条全量回归。
- 未提交（等待对 §8 P0 的决定）。

---

## 10. 附录：n 边界探针（CPE 上界判据的前置证据）

脚本 `tools/B325_n_boundary_probe.py`，结果 `tools/B325_n_boundary_probe.json`，6 次真实 `fit_spectrum`。
固定条件同 T8-a/b/c（mid 网格 0.1–1e5 / 80 点、Rs=10、R=200、τ=20 ms、seed=3301、60 dB、同候选池与调用参数），只有 n 变；6 点共用同一噪声抽样。

| 真值 n | 拟合 n | `rel_se(n)` | ΔBIC(RC−ZARC) | RC 的 RWP/预算 | chosen | 判决合理性 |
|---|---|---|---|---|---|---|
| 0.980 | 0.97955 | 0.00084 | **+250.8** | 1.633 / 0.537 | ZARC | 合理 |
| 0.985 | 0.98455 | 0.00084 | **+183.1** | 1.226 / 0.538 | RC | **不合理**：RC 超预算 2.3× |
| 0.990 | 0.98956 | 0.00084 | **+107.4** | 0.818 / 0.540 | RC | **不合理**：RC 超预算 1.5× |
| 0.995 | 0.99456 | 0.00083 | **+33.8** | 0.410 / 0.542 | RC | **不合理**：BIC 差 33.8 |
| 0.998 | 0.99756 | 0.00083 | **+3.5** | 0.164 / 0.543 | RC | 合理：可简化 |
| 1.000 | 0.99956 | 0.00083 | **−4.8** | 0.012 / 0.544 | RC | 合理：RC 本身最优 |

### 10.1 三条结论

1. **`rel_se(n)` 不能当门判据**。六个点在 0.00083±0.000005，几乎不随 n 变化，连 n=0.99956（贴上界）也只报 ±0.08%。也就是说：在这个信噪比与相位跨度下，n 到 1 附近仍然可分辨；用 SE 做门等于「永不设门」，不能替代数值门。**上一轮口头建议中的「按 `rel_se` 判」据此撤回。**
2. **正确的判据是嵌套模型检验**。ΔBIC 在 0.995→0.998 之间从 +33.8 落到 +3.5，穿过门槛 6 的位置约在 **n≈0.9978**；n=1.0 时 RC 的 BIC 反超 4.8。这说明「该不该降成 RC」是可用证据回答的，不需要按 n 的数值硬砍。
3. **现有 0.98 门把 0.98–0.998 整段（ΔBIC 251→6）判死**，而该段里 ZARC 是显著更优模型；RC 在 0.985/0.99 甚至过不了 RWP 预算。这正是 T8-b、T8-c、101 基线 C56 的病根，也解释了「硬门后无可用模型」。

### 10.2 对判据的修正建议（相对 §6-P1）

| 原建议 | 修正后 |
|---|---|
| n≥0.98 由 `hard` 降 `warn` | 保留（方向不变） |
| 用 `rel_se(n)>θ` 判不可辨识 | **撤回**：SE 在该区间恒为 0.0008，无判别力 |
| — | 改为：ZARC 与 RC 同池竞争，降维采纳用 `ΔBIC<6` 且 `RC RWP≤预算`（钩子已有逻辑） |
| 若必须留数值兜底门 | 取 **0.998**（不是 0.99 / 0.995），并注明门槛随 SNR 移动 |

n 的上界 `n≈1` 只保留为**报告标记**（`n_at_upper`），不参与剔除：n=1.0 时 BIC 自己就会选 RC。

**边界**：本探针只做 60 dB。ΔBIC 的 crossing 随噪声底移动（BIC 惩罚项固定，残差项随 SNR 变），所以「0.998」不能当跨条件的常数——跨 SNR 的稳定性尚未验证，属于下一步（40 dB 对照，同样 6 次调用）的事。

---

*复核依据：`B325_batch2_results.json`（ae300e4 执行）、`B325_test_matrix_batch2.json`（sha1 5c0c4a49…）、`panel/fit_engine.py`（sha256 c9d0a585…）、`panel/zarc_rc_reduction_integration.py`、`panel/per_arc_decision_v2.py`、`tools/run_b325_batch2.py`。*

## 11. 判据修改与回归（B-3.2.6 第一步，已执行）

### 11.1 40 dB 对照（`B325_n_boundary_probe_40dB.json`，6 次调用）

| 真值 n | 拟合 n | `rel_se(n)` | ΔBIC(RC−ZARC) | chosen |
|---|---|---|---|---|
| 0.980 | 0.9754 | 0.0084 | **+3.7** | RC |
| 0.985 | 0.9805 | 0.0084 | **+0.5** | RC |
| 0.990 | 0.9855 | 0.0084 | **−2.0** | RC |
| 0.995 | 0.9906 | 0.0084 | **−3.8** | RC |
| 0.998 | 0.9936 | 0.0083 | **−4.5** | RC |
| 1.000 | 0.9956 | 0.0083 | **−4.8** | RC |

40 dB 下全段 ΔBIC ≤3.7（0.99 起为负），ZARC 的额外参数在整条带上都不被数据需要，简化为 RC 正确；60 dB 下同一判据要到 n≈0.9978 才同意简化。**结论：crossing 随 SNR 移动，固定数值门不可移植；ΔBIC 检验本身就随 SNR 自适应。** 另注：40 dB 时 ZARC 的 n 系统性偏低约 0.004–0.006（如真值 0.98 拟成 0.9754）。

### 11.2 改动（唯一一处，主路径）

`panel/fit_engine.py` 的 `decide()` 候选体检：

- **旧**：`ns` 中任一 `n<=0.32 或 n>=0.98` → `hard.append('CPE 指数贴界')`，直接移出 `ok`。
- **新**：`n<=0.32 或 n>1.0`（越过拟合上界）仍判硬界；`n>=0.98` 只写 `warn`，降维与否交给 `decide` 末尾已有的钩子（`ΔBIC<6` 且 `RSS≤1%`）判定。
- 未改 `_decide_classic`（legacy 分支，生产无调用点）；未改下界 0.32；未改任何阈值、矩阵、执行器。

### 11.3 回归：第一批 17 例

`B325_gatefix_regression.py` → `B325_batch1_gatefix_regression.json`：**17/17 chosen 与四轴全部与冻结基线一致，diff=[]**。

### 11.4 第二批按新基线重跑（旧结果留档为 `B325_batch2_results_pre_gatefix.json`）

| 例 | 旧 chosen | 新 chosen | 旧 RWP% | 新 RWP% |
|---|---|---|---|---|
| T7-b | V-K2-RC-ZARC | **V-K2-ZARC** | 1.073 | **0.059** |
| T8-b | V-K1-RC | **V-K1-ZARC** | 1.226 | **0.039** |
| T8-c | V-K1-RC | **V-K1-ZARC** | 0.410 | **0.038** |
| T8-d | V-K1-RC | **V-K1-ZARC** | 0.410 | **0.038** |

轴计数：`fit_ok 11→13`、`par_ok 9→10`、`id_ok 13→13`、`dec_ok 12→11`、`path_ok 8→6`。

- T8-b/c/d 的 ZARC 现在保留，RWP 从 1.23%/0.41% 降到 0.039%，CPE 门造成的「无可用模型」消失。
- T8-d 的钩子仍在真实 `fits` 上执行并拒绝降维（`accepted=False`、`baseline_intact=True`、无写回）——门放开后钩子成为唯一裁决点，行为符合设计。

### 11.5 新暴露的一个生产问题（T7-b）

放开后 T7-b 由 `V-K2-RC-ZARC`（RWP 1.073%）变为 `V-K2-ZARC`（RWP 0.059%，18× 更优），参数恢复为 arc1 R/τ 误差 0.02%/0.03%、arc2 0.48%/0.44%，**物理上正确**。但它以 `n1=1.0000` 表达本该是 RC 的强弧：

- 说明 `RC+ZARC` 混合参数化在同一数据上只能到 1.073%，而 `ZARC+ZARC`（n1=1.0 等价）能到 0.059% —— **混合拓扑的多起点更容易落进差盆地**，这是独立的优化器问题；
- `n1=1.0` 贴上界、`95% CI 越界：n1`，等于多报一个冗余参数；钩子的降维未生效（`adopt=None`，未见降维记录），说明「n=1 的等价弧应降为 RC」这条 parsimony 规则在真实链路上仍没跑通。

**这一条应单独立项**，不与 CPE 门混在一起改。

### 11.6 判决标签仍然不可用

重跑后 verdict 分布仍为 `PASS 1 / INDETERMINATE 4 / EXPECTED_REJECTION 2 / UNEXPECTED_REJECTION 6`，原因有两层：

1. 执行器缺陷 D1–D5（§4.2）未修；
2. **多个 `path_expectation` 已因本次改动而失效**：T8-b 登记的是「CPE 硬门、不降维」，现在门不再触发；T8-c 登记的是「钩子经 decide 不可达」，现在可达并正确拒绝；T7-b 的 `acceptable_chosen` 不含 `V-K2-ZARC`。

因此第二批**不能按新基线重判**，必须作为新批次重新登记预期后再跑。旧结果与旧复核报告一并留档。

### 11.7 101 全量的处置与替代证据（未跑完）

- 已按新判据启动，运行 5 分 12 秒后按用户要求终止（夜间风扇噪声）。脚本只在结束时写文件，**未产生半成品**；`reports/bench_101_gatefix.json` 不存在，`bench_101_baseline.json` 未动。
- 替代证据（24 条真实谱的逐候选 `verdict`，`reports/_ls_final.json`）：

| 层级 | 数量 |
|---|---|
| 至少一个候选被贴界剔除 | **22 / 24** |
| BIC 最优候选被贴界剔除 | **9 / 24** |
| 贴界是唯一硬门理由 | **2 / 24** |

  被门改成 RC 的合成例：26 条 RC/ZARC 谱里真值 n≥0.98 共 14 条，基线中仅 **C56**（`rwp_w=1.083%`）；n=1.0 的 C57/C58/C65 选 RC 正确；另有 4 条擦边（拟合 n=0.9788–0.9799，门高 0.001 即误伤）。

- `2EMC1-1_0670mA` / `_0750mA` 两条真实谱的 BIC 最优仅因贴界被剔，当前 `chosen=None`，winner RWP 13.1%/17.5%；拆门后它们会变成「返回一个 RWP 13% 的 ZARC、`adopt=False`」。曾据此认为「必须先补 P2 质量出口」——**核对后该结论不成立**：
  - `server.py:809` 把 `chosen=None` 映射为 `'NONE'`；`_fit_model` 在 `adopt.ok=False` 时改画 winner（`server.py:1565-1580`）；导出带 `adoptable` 列且 `fit_model` 同口径（`export_data.py:340-362`）；前端打红标并给出 ratio。
  - 即 `NONE`=「无候选过门」、`adopt=False`=「有候选但不合格」，两套契约都已存在、互不替代。拆门只是把那 2 条从「无模型」变成「红标的模型」，信息量增加。
  - **因此拆门不需要先加质量地板**；遗留的只是把这两个状态的含义写进文档，避免以后被混用（原 §8-P1 第 3 条据此降级为文档项）。
- 完整翻转清单（chosen 变更数、`rwp_w` 分布）仍缺，需白天补跑 101；但「要不要改」的依据已足够。

---

## 12. 附录：两条「无结果」真实谱的归因（数据 / 判据 / 代码）

对象：`2EMC1-1_0670mA`、`2EMC1-1_0750mA`（24 条真实谱中 `chosen=None` 的两条）。

| 检查项 | 结果 |
|---|---|
| 原始文件 vs state.json | 一致（f=1.5219 Hz → 0.02798−0.002085j，两处同值）→ **无导入缩放错误** |
| 阻抗量级 | 全谱 `|Z|` 中位数 **0.0265 / 0.0259 Ω**；整组 `2EMC1-1_*`（5–750 mA/cm²，10 条）为 0.026–0.031 Ω，其余 14 条真实谱为 14–28 Ω |
| 噪声 | 局部二次拟合残差 σ ≈ **0.0023 / 0.0026 Ω** → 相对噪声 8.5% / 10% |
| 纯噪声应有的 RWP | **12.6% / 14.9%**（100·sqrt(mean(2σ²/|Z|²))) |
| 实际拟合 RWP | **13.1% / 17.5%**（winner `V-K1-ZARC-L`） |
| 高频相位 | 逐点乱跳（+10.6° → −4.3° → +13.1°），无单调结构 |

**归因：**

1. **拟合代码无责**。实际 RWP 与「纯噪声应有的 RWP」只差 0.5 / 2.6 个百分点，说明残差已经是噪声，模型把可用的信号提取完了。
2. **数据是主因**。这组是高电流密度谱（670/750 mA/cm²），阻抗塌到 0.03 Ω，噪声 2 mΩ → 信噪比约 15:1，相位本身不可信；同组 8 条（5–500 mA/cm²）RWP 也在 6.6–10.6%，整组都是噪声受限。
3. **判据是放大器，不是根因**。RWP 是相对量（分母 `|Z|`），`|Z|`→0.03 Ω 时 2 mΩ 噪声就变成 7–13%；而结果里不提供噪声底，`adopt` 又只与池内最优比（同组 7.5% 判「可采纳」、8.1% 判「不可采纳」），读者无法区分「模型差」与「数据到顶」。
4. **CPE 门只是最后一根稻草**：它把唯一过数值门的 ZARC 也踢掉，于是「到顶但可用」变成「无结果」。

**建议（不改阈值）：**

- ~~每条谱输出 `noise_rwp_estimate` 与 `median|Z|`；当 `rwp_w / noise_rwp < 1.3` 时标「已到噪声底」~~ → **该建议已撤回，见 12.1。**
- 信噪比不足（相对噪声 > 30% 或 `|Z|_median < 20σ`）时，理由写「数据信噪比不足」，不罗列 22 条 CPE/标准误理由；
- 统计口径：这 10 条低 `|Z|` 谱单列，不与 14 条 Ω 级谱混算通过率。

### 12.1 更正（2026-12-14，审核后实测）

上文三处结论需限定条件，其中第 1 条在 101 池下**不成立**：

| 位置 | 原文 | 实测更正 |
|---|---|---|
| 表中噪声 | `σ ≈ 0.0023 / 0.0026`（std） | 同一残差序列，**robust σ 只有 0.00018 / 0.00042**，std/robust = **12.9× / 6.2×** → 残差**重尾**，不是均匀高斯 |
| 表中纯噪声 RWP | 12.6% / 14.9%（`2σ²`，单用 `σ_re`） | 实虚部分别估（`σ_re²+σ_im²`）后为 **11.4% / 10.2%**；`σ_im/σ_re` 中位 0.79，等方差假设不成立 |
| 上图 RWP | 13.1% / 17.5%（含 L 的原始池） | 101 池为 **30.568% / 33.257%**（chosen `V-K1-ZARC`），**同一谱差 2.3 倍** |
| 归因 1「拟合到顶」 | 残差已经是噪声 | 仅在**原始池**成立（13.1 / 11.4 = 1.15）；**101 池下 ratio = 2.68 / 3.26，属 `ok` / `above_noise_floor`**，不能说"到顶" |

残差的真实形态：`0670mA` 的中位残差 **0.00012 Ω**、99 分位 **0.0089 Ω**（差 74 倍），`0750mA` 同类。即**多数点拟合良好、少数点严重偏离**，RMS 被后者主导。准确的表述是「局部离群点主导 RWP」，而非「整条谱噪声到顶」。

结论仍然成立的部分：**拟合代码无责**（无导入缩放错误、残差已无可提取的系统结构）、**`|Z|` 量级问题真实存在**（0.026 Ω vs 14–28 Ω）。撤回的是「到噪声底」这一定性，以及基于它的自动分档建议——后者已实测不通过，详见 `STAGE_B326_DATA_QUALITY_LABEL_PROPOSAL.md` §9。

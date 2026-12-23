# Stage D 收尾报告：D1 语义收紧 + D2 Ws 池位 + D3 哨兵重跑（2026-12-23）

- 前置基线：Stage C 冻结 `aaf6baf`（生产代码 `e456eb7`）；D1–D3 初版 `12ffe7f`
- 本次范围：按任务书 **第一部分 D1–D3 收尾**（未启动 AUTO_REAL、未做复杂度选择、未改 Stage C 快照）
- 冻结声明：`delivery/P9_2026-12-23/` 全部文件与 `MANIFEST.json` 未改动；`chosen / state / Rwp / 硬门 / BIC` 零改动
- 运行环境：本机 Python 3.13.14 / numpy 2.5.5 / scipy 1.18.1；消融/回归统一 `OMP/OPENBLAS/MKL=1`

---

## 1. D1 收尾：诊断语义收紧（`fit_decide.py`）

### 1.1 改动

`_diagnostics()` 拆开「候选级外推风险」与「数据窗结论」，字段如下（全部只读、非互斥）：

| 字段 | 语义 | 判定依据 |
|---|---|---|
| `window_risk_candidate_seen` | 至少一个候选因「弧尾外推」被硬门剔除 | 所有候选 `gates.hard` 含「弧尾外推」（无 gates 时看 reason） |
| `tail_extrapolation_rejected` | 其中存在排序值（BIC/指标）优于 chosen 的被剔候选 | ranking 对比（沿用 D1 实现） |
| `window_insufficient` | **仅当存在独立频段/DRT 证据**时为 True | ① 外部注入 `dec['window_evidence']['insufficient']`；或 ② 传参 `f/z` 时由 `window_evidence_from_data()` 判定：按频率升序后 `-Im Z` 的全局极大值落在最低频点 `f_min`（弧尾未闭合、慢过程未分辨） |
| `window_evidence_source` | 独立证据来源（`band` / `drt` / `band+drt` / 外部值）；无独立证据时 None | 有证据且 `insufficient=True` 才写 |
| `parameter_nonidentifiable` | 参数标准误/贴界/强相关/多起点不稳 | 沿用 D1 |
| `fit_quality_insufficient` | 未收敛 / Rs 偏差等 | 沿用 D1 |
| `model_mismatch_suspected` | 上述原因（含风险标记）均不能解释的 C 态 | 排除 win/risk/tail/param/fitq |
| `window_note` | 仅 `window_insufficient=True` 时给出限制与补测建议 | 建议常需测至约 0.003 Hz 或更低，**不把 0.01 Hz 写成充分条件**；不含退化候选的极端 f_c |

新增 `window_evidence_from_data(f, z)`（只读，不参与拟合/判决/缓存键）：

```json
{"insufficient": true, "source": "band", "f_min": 0.1, "f_max": 100000,
 "n": 61, "f_peak_hz": 0.1, "tail_open_ratio": 1.0,
 "criterion": "peak_at_f_min"}
```

调用链：`fit_pipeline._attach_state(dec, …, f=f, z=z)` → `result_state(dec, f=f, z=z)` → `_diagnostics(dec, state, f=f, z=z)`（LS 主路径与 bayes/bmdrt_auto 四处调用点均已传 f/z）。无数据/无证据时（旧结果、导出补算）`window_insufficient=False`，不会把候选级风险冒充数据窗不足。

### 1.2 验证

- `tests/test_result_state.py`：更新 2 项 + 新增 `test_window_evidence_from_data`，全量 **77 通过 / 0 失败（88.1 s）**（`research/reports/_staged_d1fix_tests.log`）
- 语义用例：仅候选弧尾外推 → `window_risk_candidate_seen=True, window_insufficient=False`；注入 `window_evidence={'source':'drt','insufficient':True}` 或传 `f/z`（峰在 f_min）→ `window_insufficient=True, window_evidence_source='band'/'drt'`；独立检查阴性 → 即使有风险仍 False、`window_note=None`
- 环氧化-0.7V（AUTO，`P-par2-W` C 4.1047%）实际输出：
  `window_insufficient=true, window_risk_candidate_seen=true, window_evidence_source=band, tail_extrapolation_rejected=true, parameter_nonidentifiable=true, fit_quality_insufficient=false, model_mismatch_suspected=false`
- MoO3 14 条纯数据频段证据（band）：`window_insufficient=True` 6/14（OER-0.7/0.8/1.3、环氧化-0.7/1.2/1.3）；其余 8 条 False（即使其中多条 DRT 窗外 Rp 占 30–40%，说明 band 判据偏保守；DRT 证据应通过 `window_evidence` 外部注入，留待 AUTO_REAL 接线）

---

## 2. D2 收尾：V-K1-ZARC-Ws 池位（batch1 vs batch2）与 seed 漂移

### 2.1 先说结论

1. **Ws 放 batch1 优于 batch2（仅差 1 条）**：synth140 上 `ws_b1` 比 `ws_b2` 多修 1 条（S131_pads_v0：b1 选 `V-K1-ZARC-Ws` B 0.7383 vs b2 早停未跑 Ws、`P-arcLpar` B 0.7438）；real22 两者逐条一致（真实谱无早停，两批都会跑）。
2. **但在当前 `seed_basis=pool` 机制下，把 Ws 加入任何池都会造成 seed 索引漂移**，且不是只有 V 模型受影响：实测对典型池（`b1+b2+首轮`，23 模型）追加 `V-K1-ZARC-Ws` 后，**19 个非 V 模型（全部 P/N/T 模型）的 seed 统一 +1**（104→105 … 122→123），V 模型不变；因为 `_seed_of` 按 `sorted(seed_basis, _order)` 的整池序列给非 V 模型编号，前面多了一个 V 成员就整体后移。
3. **漂移的后果可观测**（vs Stage C 基线，`ws_b1`）：synth140 chosen 变 8、state 变 4；其中只有 1 条是 Ws 真正胜出（S131），其余为等 Rwp 拓扑互换/状态 B→A 翻转（S068/S101/S102/S110/S122/S135/S140）与 2 条 Rwp 变差（S030 1.3878→1.5661、S093 0.4521→0.4648）；S110 更从「扩池后 T17 B」变成「首轮 P-3branch A、不再扩池」（`search_scope` first_only vs batch1_only）。这些不能归因于 Ws 覆盖收益。
4. **决策**：**本轮不把 Ws 写入生产池**（也不改 `batch1/batch2`）；Ws 保留为下一版 Stage D 候选，但**前置任务是 seed 稳定性**（稳定模型→seed 映射，保证加模型不改既有模型数值；或明确接受重跑基线）。`V-K2-ZARC-W` 仍只作条件候选。

### 2.2 干净对照（修正脚本进程内补丁串扰后重跑）

脚本：`research/tools/staged_d3_ws_pool_pos.py`（每个任务恢复 pristine `fit_route` 状态；输出 `research/synth_bank/staged_d3_ws_pool_pos.json`，324 任务，wall 1322.5 s，8 workers）
做法：只追加 `V-K1-ZARC-Ws` 到池尾（`pool_prefix_unchanged` 140/140、22/22；`ws_appended_tail` 140/140、22/22），比较放进 batch1（ws_b1）与 batch2（ws_b2）。

| 语料 | 对照 | chosen 差 | state 差 | 说明 |
|---|---|---|---|---|
| synth140 | ws_b1 vs ws_b2 | **1** | 0 | S131：b1 `V-K1-ZARC-Ws` B 0.7383 vs b2 `P-arcLpar` B 0.7438（b2 早停未跑 Ws） |
| real22 | ws_b1 vs ws_b2 | 0 | 0 | 真实谱 0 早停，两批都跑 Ws |
| synth140 | ws_b1 vs Stage C 基线 | 8 | 4 | 仅 S131 由 Ws 胜出；其他 7 条为 seed 漂移（`P/N` seed +1） |
| real22 | ws_b1 vs Stage C 基线 | 1 | 1 | `MoO3-环氧化-1V`：P-arcLpar C 3.3475 → V-K1-ZARC-Ws **A 3.2067**（Ws 真实改善） |

`ws_b1` 中 Ws 被运行 71/140，成为 chosen 仅 1 次（S131）；`ws_b2` 运行 21/140（批一早停的 50 条未跑），成为 chosen 0 次。real22 Ws 22/22 运行，chosen 1 次。

### 2.3 为什么之前的 D2「clean」结论要加限定

`staged_d2_v_coverage.py` 的 `core`（两模型入批一）单变体下补丁链幂等，AD 过门率/是否被选（V-K1-ZARC-Ws 过门 38/140、7/22、42/80 等）仍然有效；但「chosen 变化 12 条」混入了同样的 seed 漂移（两模型入池使非 V 模型 seed 位移 2），不能全部算作覆盖收益。本轮 2.1/2.2 的对照已把 batch1 vs batch2 分离出干净的池位差。

---

## 3. D3 收尾：哨兵消融重跑（修正进程内补丁串扰）

### 3.1 勘误

`12ffe7f` 的 `staged_d3_sentinel_ab.py` 在复用的 worker 进程里跨任务泄漏 monkeypatch（`SENTINEL_MODELS` 与 `escalation_batches` 闭包链叠加），`none`/`cond` 两方案互相串扰。已修复（每任务恢复 pristine 模块状态）并重跑全部 232 任务，wall 1714.8 s（8 workers，输出 `research/synth_bank/staged_d3_sentinel_ab.json` 覆盖旧文件）。**此前报告的 D3 百分比/明细作废**。

### 3.2 重跑结果（对照 Stage C 冻结基线）

| 语料（条数） | 方案 | chosen 变 | state 变 | Rwp 差 | >5% 变差 | >5% 变好 | actual_fits | 基线拟合数 |
|---|---|---|---|---|---|---|---|---|
| real22（22） | none | 3 | 0 | 3 | 1 | 1 | 454 | 520 |
| real22（22） | cond | 3 | 0 | 3 | 1 | 1 | 454 | 520 |
| ext80（80） | none | 14 | 14 | 11 | 4 | 6 | 1740 | 1980 |
| ext80（80） | cond | 14 | 14 | 11 | 4 | 6 | 1740 | 1980 |
| moo3_14（14） | none | 3 | 0 | 3 | 1 | 1 | 274 | 316 |
| moo3_14（14） | cond | 3 | 0 | 3 | 1 | 1 | 274 | 316 |

（`cond` 方案的 `active_sentinels` 在 116/116 条上均为空元组，与 `none` 一样退化——真实谱上指纹级触发标志 0 次命中。）

- real22：`MoO3-环氧化-0.7V` 4.1047→5.1027（C，P-par2-W→T15）；`MoO3-OER-1.2V` 1.3316→1.2489（B，更优，但同属池变化/漂移；说明去哨兵并非单向变差）；`MoO3-环氧化-1.2V` P-3branch→P-2arc-LR。
- ext80 变差 4 条：`3E-2_HER_exp3_0100mA` 0.9383→2.7997、`3E-3_HER_exp1_0100mA` 0.6454→0.7179、`3E-3_HER_exp3_0300mA` 1.6826→3.5839、`3E-3_full_electrolysis_cell_exp2_0005mA` 2.8257→5.8750；`state` 变 14 条（含 A↔B、A↔C）。
- 消融同样改变池成员→非 V 模型 seed 位移，因此「变好/变差」都含漂移成分；但可以确定：**删除三个哨兵既不是免费省时，也不是单向变差，且真实谱上指纹标志无法承担触发源**。

### 3.3 决策

- **保留三个哨兵**（`N-nested2-R`、`P-2arc-Win`、`P-par2-W`）原样，不动 `SENTINEL_MODELS`、不改现有指纹条件触发；
- 真实谱的残差/KK/DRT 触发方案留到 AUTO_REAL 独立实验（本阶段不启动）。

---

## 4. 回归验证

- 全量测试：`python tests/run_all.py --api` → **77 passed / 0 failed（88.1 s）**（`research/reports/_staged_d1fix_tests.log`）
- `BMDRT_ROUTE_P9=0` 回滚字段集与 P9 `search_scope/search_complete/unrun_models`：由 `tests/test_route.py`（含 `test_p3_rollback_no_soft_flag_and_detect_l_single_source`、`test_early_stop_check_rules`、`test_early_stop_sentinel_blocks_search_claim` 等）覆盖通过；另手测一条合成谱回滚：`policy=fingerprint_v3`，`route` 键仍为旧 12 个（`token/flags/first_pool/first_n/why/noise_est/threshold/first_state/first_rwp/escalated/esc_reason`），无 `diagnostics`/`search_scope`；`dec['diagnostics']` 为通用只读字段（8 键）
- **Stage C 归档逐条一致**（当前代码全量重跑，`route_prod_eval.py` / `route_real_eval.py` 写临时输出，不覆盖归档）：
  - synth140：140/140，chosen/state/Rwp/P9 边界字段 **0 差异**
  - gaps20：20/20，**0 差异**
  - real22：22/22，**0 差异**
  - 核验记录：`research/reports/staged_d1_regress_verify.json`（`diffs` 均为空数组）；重跑日志 `research/reports/_regress.log`
  - 环境注意：7 workers + `OMP/OPENBLAS/MKL=1`（不设单线程时 8 workers 会触发 OpenBLAS 内存分配失败，与数值无关）
- `delivery/P9_2026-12-23/` 与 `MANIFEST.json`：`git diff --stat HEAD -- delivery/P9_2026-12-23` 为空、`git status delivery/` 无改动（Stage C 快照未动）

---

## 5. 本轮变更文件

- 代码：`app/panel/fit_decide.py`（`window_evidence_from_data` + `_diagnostics` 语义收紧 + `result_state(dec, f, z)`）、`app/panel/fit_pipeline.py`（`_attach_state` 透传 f/z，四处调用点）
- 测试：`tests/test_result_state.py`（+`test_window_evidence_from_data`，更新 2 项）
- 实验脚本：`research/tools/staged_d3_ws_pool_pos.py`（新）、`research/tools/staged_d3_sentinel_ab.py`（修进程内补丁串扰）、`research/tools/staged_d1_regress_verify.py`（新）
- 数据：`research/synth_bank/staged_d3_ws_pool_pos.json`、`research/synth_bank/staged_d3_sentinel_ab.json`（重跑覆盖）
- 报告：本文件；`STAGE_D1_D3_2026-12-23.md` 顶部加勘误横幅

## 6. 遗留 / 下一步（未做，按任务书顺序）

1. **seed 稳定性前置任务**：当前 `seed_basis=pool` 下加/减任一模型都会改变排序在其后的模型 seed（本次为 19 个非 V 模型 +1）。在把 `V-K1-ZARC-Ws`（batch2 优先，batch1 可多救 S131 1 条）或任何池变更合入生产前，需要稳定模型→seed 映射（或接受一次全量重基线）。
2. D4 MoO3 14 条边界报告（见 `research/reports/MOO3_D4_WINDOW_BOUNDARY_2026-12-23.md`）
3. AUTO_REAL 分轨（暂缓，等待 seed 稳定与 D4/复杂度证据）；真实谱早停研究更后。


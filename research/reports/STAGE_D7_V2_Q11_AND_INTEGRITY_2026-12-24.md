# Stage D7 v2：阶段 0（完整性修正）+ 阶段 1（Q11 采纳诊断）结果（2026-12-24）

状态：**只读 Shadow 诊断；不改生产 `adopt_gate`/chosen/state，不改 1.8，不改 Stage C 快照。**
所有改动在本地分支 `d7-v2-shadow`（未提交、未推送），基础 commit `dd4f464`。

- 代码：`app/panel/fit_d7_v2.py`、`app/panel/fit_auto_real.py`（注释）、`tests/test_d7_v2.py`
- 数据：`research/synth_bank/staged_d7_v2_{real45,gaps20,synth140}_r3.json`（r3，最终一致口径）
  与 `staged_d7_v2_q11_summary.json`（汇总）；原 r1 结果保留未覆盖。
- 脚本：`staged_d7_v2_q11_report.py`（Q11 汇总）
- 阶段 2 profile 见同目录 `STAGE_D7_V2_L_PROFILE_2026-12-24.md`。

## 1. 阶段 0：完整性修正

| 项 | 改动 | 说明 |
|---|---|---|
| ratio 舍入 | 新增 `best_L_vs_best_nonL_ratio_raw`，判决用原始值；展示仍 4 位 | 原实现 1.79996 与 1.80004 都显示 1.8，判决会误判；已有边界测试（1.79996 回退、1.80004 不回退） |
| `search_complete=None` | `l_advantage_valid` 要求 `search_complete is True`（`None` 记 `search_complete_unknown`） | 原 `sc is not False` 使 `None` 被当成完整 |
| `pool_models` | 未显式声明池时记 `pool_unknown`，`valid=False` | 防止退化成 `fits.keys()` 被当作全池 |
| 拟合结果有效性 | `_complete` 检查 `skipped / error / p=None / opt.converged=False / params.unconverged / 非正 rwp_w` | 不再把“字典里有键”当成参与比较；每条不完整原因写入 `incomplete_detail` |
| L 模型覆盖 | 新增全 `MODELS` 遍历测试，精确比对 27 个含 L 模型 | 9 个 P-L（`with_L=None`）+ T06/T13 + 16 个 V-L（4 K × {base, W, Wo, Ws}） |
| sensitivity | 新增 `l_sensitivity_detail`（全频、高频 top20%、加权、高频 Fisher 占比），保留 `l_sensitivity` 原标量 | 响应 reviewer 关于中位数稀释的批评 |

**与 reviewer 不同的一点核对结论**：reviewer 认为 `fit_auto_real.py` 的 route 没有写入
`pool_models/search_complete/unrun_models/skipped_models`。实际它们由
`route.update(boundary)` 写入（`fit_auto_real.py:551`；`boundary=build_search_boundary`
在 `:504` 计算，`:350–364` 返回 `pool_models/executed_models/skipped_models/unrun_models/search_complete`）。
因此真实漏洞只是 `sc=None` 与拟合有效性，已修；并在 `route.update(boundary)` 处加显式注释。

验证：

- `tests/run_all.py --api`：**110 通过 / 0 失败**（原 102；新增 8 项测试，另含覆盖测试）。
- 开关零差异（分进程运行，`BMDRT_D7_V2=0` vs `1`）：`AUTO` 与 `AUTO_REAL` 的 `dec`
  （去掉 `route` 后）JSON **完全一致**；`route['d7_v2']` 关时无、开时有。
  （同进程连跑两次会有数值缓存差异，与开关无关。）

## 2. 阶段 1：Q11 诊断字段（不改判决）

`d7_v2.adoption_diagnostics`：

- `best_admissible`（可采纳集合中 `rwp_w` 最小者，非 BIC 第一）与 `best_admissible_rwp_w`
- `best_overall`（全池 `rwp_w` 最小者，含被剔）、`best_overall_excluded`、`excluded_reason`
- `gap_to_best_excluded`（`chosen/excluded` 的 rwp 比与差值）
- `adopt_gate_result`（原口径）、`adopt_gate_among_admissible`（**只在可采纳集合内比较**是否仍过 adopt_gate）
- `excluded_reason_class`：`boundary_degenerate`（贴下界/贴界/退化）、`identifiability`（标准误/不可辨识/多起点/共线/相关）、`window_extrapolation`（外推）、`fit_quality`、`other`
- `c_subreason`（主类）与 `c_subreason_all`：`C_excluded_competitor_better` / `C_identifiability_limited` / `C_fit_insufficient`
- 另在 `selection_by_exclusion` 中新增 `excluded_candidates`（全部硬门被剔候选 + 原因，按 rwp 升序前 10）。

## 3. 205 条回放（r3）结果

| 语料 | n | `l_advantage_valid` | actions（none / keep_L / keep_L_downgraded / rollback） | v2 C 数 | C 主类分布 | 与 r1 差异 |
|---|---:|---:|---|---:|---|---|
| real45 | 45 | 25 | 24 / 14 / 1 / 6 | 26 | 20 excluded_better / 5 ident_limited / 1 fit_insuff | chosen 0、state 0 |
| gaps20 | 20 | 9（r1 为 10） | 11 / 3 / 3 / 3 | 0 | — | 0 |
| synth140 | 140 | 65（r1 为 66） | 81 / 22 / 25 / 12（r1 回退 13） | 1 | 1 excluded_better | **S136_pads_v5** 不再回退 |

- 生产字段对比：`chosen`/`state` 在三个语料中相对 r1 **全部 0 变化**（D7 v2 本就不写生产字段）。
- `S136_pads_v5`：r1 回退到 `V-K2-ZARC`；r3 因非 L 候选 `T17_bmdrt_nested1` **未收敛**
  （`nonL_incomplete`）判比较无效 → `keep_L_downgraded`（保留 `P-arcLpar`）。
  synth 真值命中仍为 `chosen_before=31 → chosen_v2=28`（L 21→18），S136 不影响命中数。

### C 子类 × 被排除原因交叉表（按 v2 后 `v2_fit_state`）

real45 的 26 条 C：

| C 子类 | 被排除原因分级 | 条数 |
|---|---|---:|
| C_excluded_competitor_better | boundary_degenerate | 14 |
| C_excluded_competitor_better | identifiability | 4 |
| C_excluded_competitor_better | window_extrapolation | 2 |
| C_identifiability_limited | identifiability | 5 |
| C_fit_insufficient | identifiability（chosen 硬门） | 1 |

- **20 条 `C_excluded_competitor_better` 中，18 条只在可采纳候选内比较就能过 `adopt_gate`**
  （`adopt_gate_among_admissible.ok=True`）；只有 2 条仍会失败：
  - `MoO3-OER-0.9V`（详见下）
  - `z3633835:EIS_state_I_25C08__first`（v2 回退到 V-K2-ZARC 后）
- 另有 6 条 C 的原 `adopt_gate` 是 **`gate='mid'`**（中段残差被侧翼碾压）触发，而不是全谱
  rwp 比值触发：2EMC1-1_50mA、2EMC1-1_200mA、state_III_25C 等（表中 C_identifiability_limited
  与 1 条 C_fit_insufficient）。这类 C 的“排除候选更好”解释并不成立——它们全谱差距只有
  1.05–1.09×，卡在 `mid`。

### 必查两条（回答 reviewer 的 4 个问题）

**① MoO3-OER-0.9V**（原 chosen `P-2arc-LR` → v2 回退 `N-nested2-R`，v2_fit_state=C）

- 当前 C 原因：表面是“被排除候选更好”（`best_overall_excluded=P-3arcRL`，rwp 0.356%，
  gap 比 5.56×），其硬门为 **`Rs 贴下界（某弧退化成纯电阻抢走 Rs）`** →
  `excluded_reason_class=boundary_degenerate`。**这个 0.356% 是弧退化/抢走 Rs 换来的，不是可信结构。**
- **去掉被排除候选后**：`adopt_gate_among_admissible` 仍 `ok=False`，但触发原因是
  `gate='mid'`：可采纳内最佳是另一个含 L 模型 `P-2arc-LR`（rwp 1.201%，中频残差 0.476），
  `N-nested2-R` 中频残差 1.223（mid_ratio 2.57）→ 全谱比 1.65×、中段差 2.57×。
  所以这条**不是单纯被排除候选拖累**：在非 L 可采纳候选内部，它相对最优（含 L 的 P-2arc-LR）
  仍有明显差距，结构不充分。
- 结论：该谱不能确认 `N-nested2-R` 结构；C 合理，但原因应写成“非 L 候选内部拟合不足
  （相对 P-2arc-LR 差 1.65×、中段 2.57×）”，而不是“P-3arcRL 被误杀”。

**② MoO3-环氧化-0.7V**（chosen `T15_bmdrt_adr`，未回退，C）

- 当前 C 原因：`adopt_gate`（rwp）失败：chosen 5.10% vs 池最优 `P-3arcRL` 2.14%（2.38×）；
  `P-3arcRL` 硬门为 `R1 标准误 ±60%（不可辨识）` + `弧尾外推（0.0315 Hz < 0.05 Hz）`
  → `excluded_reason_class=identifiability`。
- 去掉被排除候选后：`adopt_gate_among_admissible.ok=True`（可采纳内最佳 `N-nested1-Ws`
  rwp 5.0996%，与 chosen 相当）。
- 结论：典型“**被排除候选更好但不可辨识**”导致的 C。不能据此说 `T15` 错，也不能说 `P-3arcRL`
  对；表达为“合法候选彼此难分（5.10% vs 5.10%），但有不可辨识的模型拟合明显更好（2.14%），
  结构结论未确认”是准确的。这与 `selection_by_exclusion` 一致（其 reported 已是 C）。

### 关键观察

real45 的 26 条 C 里，**18 条属于“只在和全池（含被剔）比时过不了门槛”**；其中 14 条的
“更优被排候选”本身是边界退化拟合（如 `z15795175:ID0001` 的被排 `P-arcRL-mix` rwp 0.114%，
是 chosen 的 1/12.9）。也就是说，当前 C 中有相当一部分是在和“数值退化、低 Rwp 的假最优”比。
但**把这部分 C 直接改成 A/B 也不对**（例如 0.8/1.1 V 等本身窗口、残差仍有问题）——建议只在
证据层增加展示，不改 `fit_state`：

- 对这类 C 显示“可采纳候选内部拟合自洽，但全池存在更优（含被排）解”；
- 同时注明更优解是“退化边界”还是“真实候选不可辨识”——两者含义完全不同。

## 4. 验收核对

- 测试：`tests/run_all.py --api` 110 通过。
- 原始 205 条结果（`staged_d7_v2_*.json` 与 summary）保留未覆盖；新结果 `_r3.json` + 本报告可追溯。
- 默认关闭零差异：已验证（见 §1）。
- 未修改 Stage C 快照；未修改 `adopt_gate`、未修改生产 chosen/state；1.8 未动。
- 未推送、未激活生产；未与 `convert.py` 改动混合（`convert.py` 未动）。

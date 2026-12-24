# 阶段 A 报告：D7 v2 取消自动回退与分轴状态封顶

日期：2026-12-24  
分支：`d7-v2-shadow`（仅本地提交，未推送；生产默认开关 `BMDRT_D7_V2` 仍为关闭）  
前序检查点：`514034f D7.3: checkpoint initial cross-topology validation`  
前序 Q11/profile 检查点：`9abd294 D7 v2: add Q11 adoption diagnostics and L profile analysis`

## 1. 本阶段目标与拍板依据

按 reviewer 最终拍板，D7 v2 从“自动回退 chosen 的路由政策”改为“只读证据层 + 政策偏好分离”：

1. `chosen` **恒等于**原始 AUTO / AUTO_REAL 的 chosen；删除 `v2_chosen` 及 `rollback_nonL` 对推荐模型的替换，`l_rollback` / `l_rollback_unverified` 恒为 `False`。
2. 1.8 规则改名 `conservative_simplicity_preference`（`CONSERVATIVE_SIMPLICITY_RATIO = 1.8`，数值不改），只作布尔政策提示，不触发模型替换。旧常量名 `THRESHOLD` 仅作兼容别名保留。
3. 新增 `preferred_simpler_model`（D7.3 唯一作用点）与 `competition_set`；`available_simpler_alternative` 专门承载纯政策展示的非 L 替代模型。
4. Q11 `adopt_gate` 完全不动；`fit_state`（原始 `dec['state']`）不被覆盖；`reported_state` 取各轴封顶中最严者，D7.3 只压不升 A。

## 2. `preferred_simpler_model` 判定表（`fit_d7_v2.preferred_simpler_decision`）

仅当 `structure_unverified_L=True`（含 L、无独立感抗证据）时进入：

| D7.3 verdict | `preferred_simpler_model` | `policy_fallback` 标记 | 说明 |
|---|---|---|---|
| `L_consistent` | `None` | `False` | L 跨拓扑一致占优，阻止简约推荐 |
| `L_cv_only`（2026-12-24 reviewer 复审后更新） | `None` | `False` | CV 倾向 L 但跨训练扰动证据不足，不推荐替代；最佳非 L 只记于 `available_simpler_alternative` |
| `nonL_consistent` | `best_nonL_admissible` | `False` | 有稳健证据的非 L 替代才填入推荐位 |
| `inconclusive`（含未提供 verdict 的默认） | `None` | `True` | 不冒充非 L 胜出；纯政策替代只放 `available_simpler_alternative` |
| `optimization_unstable` / `fold_non_discriminative` / 其他冲突类 | `None` | `False` | 不确定或不可区分不给推荐 |

非 `structure_unverified_L` 时 `preferred_simpler_model` 为 `None`，`reason='not_structure_unverified_L'`。

## 3. 分轴状态封顶（`reported_state`）

- `STATE_RANK = {'A':0, 'B':1, 'C':2, 'D':3}`，封顶用 `max(..., key=rank)`（修过初稿误用 `min` 的方向错误）。
- `q11_ceiling`：`structure_unverified_L` 或 `selection_by_exclusion` 为真时上限 `B`，否则为 `fit_state`。
- `identifiability_ceiling`：`L_at_bound` 或 L 的 `rel_se_max > 1.0`（严重不可辨识）时上限 `C`。
- `d73_ceiling`：恒为 `base_state`（即使外部传入 `L_consistent` 也不升 A）。
- `state_reasons`：完整记录证据标记，且**仅记录真正把 `reported_state` 压到 `fit_state` 之下的封顶项**（`q11_ceiling_B` / `ident_ceiling_C`）。修复前存在一个小缺口：非 L 模型仅因 `selection_by_exclusion` 被压到 B 时 reason 里没写 `q11_ceiling_B`；已修复代码与测试，并用同一确定性规则同步了回放 JSON 中的该字段（只改 `d7_v2.state_reasons` 字符串列表，不触碰拟合或生产字段）。

## 4. 生产不变性验证

### 4.1 严格开关对比（同进程独立环境变量 `BMDRT_D7_V2=0/1`，谱：`MoO3-OER-0.8V`）

- `AUTO` 与 `AUTO_REAL` 的 `dec`（除 `route` 内 shadow 键外）、`chosen`、所有 `fits` 的参数 / `rwp_w` / `bic`、AUTO `route` 完全一致。
- `AUTO_REAL` 的 `route` 仅 `fit_secs`（34.51 vs 37.2）与 `shadow_secs`（0.38 vs 0.39）两个耗时字段不同。
- 开关关闭时 `route` 无 `d7_v2` 键；开启时 `d7_v2` 挂在 `route` 下且只读。

### 4.2 测试

`python tests/run_all.py --api`：**112 通过，0 失败**（其中 `test_d7_v2` 20 项，覆盖 27 个含 L 模型参数名正则识别、`preferred_simpler_decision` 全 verdict 分支、`dec` 输入不被修改、`reported_state` 不被 `L_consistent` 升级、`competition_set` 被排除模型 `admissible=False`、默认开关关闭等）。

### 4.3 205 条 AUTO_REAL 全池无早停回放

运行脚本：`research/tools/staged_d7_v2_shadow.py`（`BMDRT_D7_V2=1`，模型 `AUTO_REAL`，全池 `search_complete` 无早停）。  
结果文件（新文件，不覆盖 r1/r3）：

- `research/synth_bank/staged_d7_v2_real45_stageA.json`（45 条，errors 0，wall 633.8 s）
- `research/synth_bank/staged_d7_v2_gaps20_stageA.json`（20 条，errors 0，wall 331.5 s）
- `research/synth_bank/staged_d7_v2_synth140_stageA.json`（140 条，errors 0，wall 1703.2 s）
- 汇总脚本与产物：`research/tools/staged_d7_v2_stageA_summary.py` → `staged_d7_v2_stageA_summary.json`

生产字段（`chosen`、`state`、`rwp_w_chosen`、`bic_chosen`、`admissible`）逐条对比：

| 语料 | 条数 | 与 r1 生产字段差异 | 与 r3 生产字段差异 | `v2_chosen` 键出现次数 | `chosen_model != chosen` | `l_rollback=True` |
|---|---:|---:|---:|---:|---:|---:|
| real45 | 45 | 0 | 0 | 0 | 0 | 0 |
| gaps20 | 20 | 0 | 0 | 0 | 0 | 0 |
| synth140 | 140 | 0 | 0 | 0 | 0 | 0 |
| **合计** | **205** | **0** | **0** | **0** | **0** | **0** |

## 5. 回放核心结果

### 5.1 与旧版（r1，带回退）行为对照

- 旧版 r1 共回退 **22 条**（real45 6、gaps20 3、synth140 13）。阶段 A 这 22 条**全部保留原始 chosen**。
  - 例如 `MoO3-OER-0.9V` 保持 `P-2arc-LR`（不再换成 D7.3 冷启动 CV 中五折预测都输给 L 的 `N-nested2-R`）；`MoO3-OER-0.8V` 保持 `P-arcRL-mix`。
  - `S073`、`S076` 保持 `P-3arcRL`（即使首批 D7.3 对它们给出 `L_consistent`，也只体现在 `preferred_simpler_model` 阻止推荐上，不回退 chosen）。
  - `S069` 保持 `P-arcRL`。
- `action` 分布：`keep_original` 全库 155 条；`keep_original_unverified_L` 50 条（real45 7、gaps20 6、synth140 37）。
- `conservative_simplicity_preference=True`（纯政策提示，不改模型）：共 **21 条**（real45 6、gaps20 3、synth140 12）。

### 5.2 `reported_state` 与 `fit_state`

| 语料 | `fit_state` 分布 (A/B/C/D) | `reported_state` 分布 (A/B/C/D) | 相对 `fit_state` 被封顶数（转移明细） |
|---|---|---|---:|
| real45 | 15 / 5 / 25 / 0 | 13 / 7 / 25 / 0 | 2（A→B 2） |
| gaps20 | 7 / 13 / 0 / 0 | 5 / 14 / 1 / 0 | 3（A→B 2、B→C 1） |
| synth140 | 64 / 76 / 0 / 0 | 36 / 102 / 2 / 0 | 29（A→B 27、B→C 1、A→C 1） |
| **合计** | **86 / 94 / 25 / 0** | **54 / 123 / 28 / 0** | **34（A→B 31、B→C 2、A→C 1）** |

注：压到 C 的 3 条（gaps20 1 条 B→C、synth `S007_K1_v6` B→C 与 `S029_K3_v8` A→C）均由严重 L 不可辨识（`L_at_bound` 或 L 的 `rel_se_max > 1.0`）触发 `ident_ceiling_C`。逐条名单与 `state_reasons` 见 `staged_d7_v2_stageA_summary.json` 的 `downgrades`。

### 5.3 简约推荐字段与 `competition_set`

- 本次回放未把外部 D7.3 verdict 注入 `build_report`（hook 内默认 `d73_verdict=None`），因此 `preferred_simpler_model` **205/205 全部为 `None`**，`preferred_simpler_info.reason='d73_inconclusive_no_recommendation'`。
- `policy_fallback=True` 仅出现在 `inconclusive` **且** `conservative_simplicity_preference=True` 时（即纯 1.8 政策本身也倾向非 L）：共 **21 条**（real45 6、gaps20 3、synth140 12）。像 S063（ratio≈21.8）这种虽 `structure_unverified_L` 但 L 优势远超 1.8 的谱，`policy_fallback` 为 `False`（提交 `35f3943` 后补的 `cons_pref` 门控修正，已确定性同步到回放 JSON 该标志位）。
- 纯政策展示模型 `available_simpler_alternative` 在 205/205 条中非空（供 UI 或后续展示层按需取用，不与 `preferred_simpler_model` 混同）。
- `competition_set` 每条平均约 2.8 个模型，角色合并去重（`chosen` / `best_nonL_admissible` / `paired_nonL_model` / `best_excluded_model`），被硬门排除的模型显式带 `admissible=False`、`is_excluded=True` 与 `hard_gates` 列表。
- `paired_nonL_model`（严格去尾部 `-L` 对应）非空 24 条（real45 14、synth140 10），P 族全部为空。

### 5.4 synth140 真值指标（拓扑规范式集合 `tset` 口径）

| 指标 | 生产 chosen（阶段 A 不变） | 旧 r1 v2 回退后 |
|---|---:|---:|
| chosen 真值命中（总 140） | **31** | 28 |
| 其中真值含 L（50 条） | **21** | 18 |
| 其中真值不含 L（90 条） | **10** | 10 |
| 真值命中且状态为 A/B（按 `reported_state`） | **31** | 28 |

阶段 A 保住了被旧回退规则误杀的 3 条真 L 谱（S069、S073、S076），`reported_state` 封顶也只压等级不丢模型；同时未为追求表面命中率而对任何非 L 谱做模型替换。

## 6. 边界与后续

- 阶段 A 仅改 Shadow 层；`BMDRT_D7_V2` 默认关闭，未推远端，未改 1.8 数值，未改 `adopt_gate`。
- D7.3 verdict 到 `preferred_simpler_model` 的接入目前通过 `build_report(..., d73_verdict=...)` 参数与单测验证，尚未写进生产 hook 自动调用（符合“D7.3 只读研究、不自动启用”的约束）。阶段 B 跑完后可在只读脚本中把每条 pair 的 verdict 映射进去做组合展示。
- 未做事项保持不变：`convert.py` 49 条重导（未授权）、`zenodo_16736781` 入标准集、Stage C 快照刷新、阶段 C 独立合成集盲测（须等阶段 B 冻结后才开始）。

# Stage D7 v2 Shadow 设计与验证任务书（含 L 模型降级 + 证据化）

- 日期：2026-12-24
- 状态：**D7.2-A/B + 阶段0完整性修正 + 阶段1 Q11 诊断 + 阶段2 L profile 已完成；默认关闭（`BMDRT_D7_V2=1`），不改生产。结果见 RESULT、Q11_AND_INTEGRITY、L_PROFILE 三份 2026-12-24 报告。**
- 依据：`STAGE_D7_FEATURE_GATE_2026-12-23.md`、`STAGE_D6_AUTO_REAL_IMPL_2026-12-23.md`、外部评审两轮意见。
- 代码：`app/panel/fit_d7_v2.py`（新增，纯函数）、`app/panel/fit_auto_real.py`（开关打开时只读追加 `route['d7_v2']`）、`tests/test_d7_v2.py`。

---

## 1. 原则（先钉死）

1. **三拆**：拟合必要性（含 L 是否显著改善观测数据）/ L 是否可辨识（当前窗口与噪声能否约束 L）/ 是否值得采纳（数据是否支持把 L 写进最终电路）。三者答案可以不同。
2. **真实电路含 L ≠ 当前数据足以识别 L**。合成谱可用真值评价恢复率；真实谱不能因拟合更好就宣称恢复了隐藏结构。
3. **两轴，不压成一个阈值**：
   - 回退轴：无独立感抗证据且 `best_L_vs_best_nonL_ratio < 1.8` → 回退最佳非 L（且比较必须有效、非 L 过拟合质量门）；
   - 证据轴：可辨识性/结构未验证/竞争被排除只影响**证据等级**，不改写 `fit_state`。
4. **不破坏 Stage C 兼容**：A/B/C/D 原始语义不动；新增 `evidence_ceiling` / `reported_state` 表达 D7 限制。
5. **1.8× 只是本轮 Shadow 操作点**，不是物理规律；正式阈值须在独立合成 split/新 seed 上校准。

## 2. 已确认的代码事实（影响设计）

| 项 | 事实 | 影响 |
|---|---|---|
| BIC 样本数 | `fit_core.py:624` `n = 2*len(z)`（61 复点 → n=122） | 讨论 ΔBIC 统一用 n=122；n=122 下 BIC 更松，1.09× 已 ΔBIC≈−10.8，不能用 `ΔBIC≤−6` 替代 1.8× |
| `with_L` | 9 个 P-L + T06/T13 的 `with_L=None`，L 只在 `param_names` | 统一 `model_has_inductor()` 按 `L\d*` 参数名判定；不依赖 `with_L` |
| `frac_best` | 分母是实际跑过的精修起点（受 `EARLY_MIN_STARTS=4` 提前停止影响），非计划预算 | G09 的 0.25 可能是 1/4；只能诊断，不能单独决定回退 |
| `_diag_from_p` | 输出 `rel_se/ci95/corr_top/max_corr/cond_number/q_bound/arc_at_lo/identifiable`；完整协方差未持久化 | Shadow 只保存 L 相关协方差/相关系数即可；`ci95` 是局部 Jacobian 对称近似，不是 profile |
| early-stop | synth140 51/140 `early_stop`、119/140 有 unrun；gaps20 14/20 early_stop、20/20 有 unrun；D7 门关 L-chosen 的 40 条 synth+gaps 里 35 条 early_stop 且 unrun 含非 L | **v2 Shadow 必须全池无早停（AUTO_REAL）**，否则 `best_nonL` 不干净，`l_advantage_valid=False` |
| 四态 | A 唯一可采纳 / B 多候选等价 / C 不可采纳 / D 无结果 | 不重定义；新增 `fit_state` 与 `evidence_ceiling` 双层 |
| real45 | `staged_d6_slowtau_shadow` 0 early_stop；但 `convert.py` 列偏移使 2 条模组谱当前是错数据 | 修 `convert.py` 后需重跑 real45 基线；`16736781` 非原始谱，不入标准集 |

## 3. 判定规则（Shadow 操作版）

记：
- `chosen`：原生产 `dec['chosen']`；
- `hasL = model_has_inductor(chosen)`；
- `ind_ev = fit_route.inductive_evidence(ft)`；
- `ratio = rwp_w(best_nonL) / rwp_w(best_L)`，候选均取 `admissible` 且收敛；
- `valid`：best_L / best_nonL 存在、L 与非 L 候选均完整运行（无 unrun/skipped）、`search_complete=True`、`early_stop=False`。

| 条件 | action | v2_chosen | 证据标记 | evidence_ceiling |
|---|---|---|---|---|
| chosen 含 L，`ind_ev=False`，`valid` 且 `ratio<1.8`，非 L 回退存在 | `rollback_nonL` | 非 L 最优（ΔBIC<6 内简约优先） | `structure_unverified_L`, `l_rollback`, `l_rollback_unverified` | A 封顶 B |
| chosen 含 L，`ind_ev=False`，`ratio≥1.8` 或比较无效 | `keep_L_downgraded` | 保持 L | `structure_unverified_L`（+无效原因） | A 封顶 B |
| chosen 含 L，`ind_ev=True` | `keep_L` | 保持 L | 无结构未验证标记 | 按 fit_state |
| chosen 非 L，winner 被硬门剔除且 best_admissible≠winner | `none` + 标记 | 不变 | `selection_by_exclusion` | A 封顶 B |
| 其他 | `none` | 不变 | — | 按 fit_state |

补充：
- 可辨识性弱（`frac_best<0.5` / `multi_start_unstable` / `near_opt_multi` / `strong_corr` / `rel_se_L_max>0.5` / `rel_se_Qn_max>0.5`）只加 `l_identifiability_weak` 与封顶，**不触发回退**。
- `paired_L_ablation_ratio` 只在有严格去 L 对应模型（V-K*-L → V-K*）时计算，P-L 大多为 `null`，不阻塞主规则。
- 回退后 `v2_fit_state` 估计：用全池（L 仍在池内）的 `adopt_gate` + 非 L 等价判断；OER-0.8 这类 ratio 1.5–1.8 的回退可能因全池最优仍是 L 而落到 C，这是诚实结果。

## 4. 字段清单（`route['d7_v2']`）

- 识别：`has_inductor`、`inductor_parameter_names`、`inductor_count`、`inductor_location`
- 优势：`best_L_model`、`best_L_rwp_w`、`best_nonL_model`、`best_nonL_rwp_w`、`best_L_vs_best_nonL_ratio`、`paired_L_ablation_ratio`、`l_candidate_count`、`nonl_candidate_count`、`l_candidates_complete`、`nonl_candidates_complete`、`l_advantage_valid`、`invalid_reasons`
- 可辨识性：`rel_se_L_max`、`rel_se_R_max`、`rel_se_Qn_max`、`rel_se_all_max`、`frac_best_observed`、`n_starts_run`、`n_starts_planned`、`early_stopped`、`multi_start_unstable`、`near_opt_multi`、`strong_corr`、`q_bound`、`L_at_bound`、`L_corr_top`、`l_sensitivity`、`basin_repeatability`（待专项）、`near_opt_cluster_count`（待专项）
- 竞争：`selection_by_exclusion`、`best_fit_model`、`best_admissible_model`、`admissible_model_count`、`excluded_best_model_reason`
- 状态：`fit_state`、`v2_fit_state`、`evidence_ceiling`、`reported_state`、`state_subreason`、`evidence_flags`
- Bode：`bode{n_pos_im, pos_im_frac, hf_phase_deg, lf_phase_deg, max_phase_deg, min_phase_deg, ...}`；逐关键候选 `phase_resid{all, low, mid, high, gt_1k}`

## 5. 验收口径

1. **开关关 0 差异**：`BMDRT_D7_V2` 未设时，Stage C 182（AUTO）与 AUTO_REAL 45 的 chosen/state/rwp/route 字段逐位不变；不覆盖 Stage C 快照/归档。
2. **真值命中分三层**：`truth_hit_chosen`（主）、`truth_hit_accepted_effective`（chosen 命中且 reported_state ∈ {A,B}）、`truth_hit_admissible`（诊断）。不把状态降级误算成结构退化。
3. **双向错误**：L 真值误回退率、非 L 真值误保留率、L/非 L chosen 命中率、真实谱 L 回退数、状态封顶数、selection_by_exclusion 数。
4. **专项**：G09/G10/S063/S075/S080 + MoO3 五条，关早停/加起点重跑、L 轮廓、留出频段预测；不铺到全部 205。
5. **独立合成集**：split 或新 seed 做 1.8 阈值扫描，报告误保留/误回退；不拿 G09/G10/S063 调阈值。
6. **回归**：`tests/run_all.py --api` 全过。

## 6. 执行阶段

| 阶段 | 内容 | 改生产？ |
|---|---|---|
| D7.2-A | 统一 L 识别、字段、比较有效性、双层状态、Bode 证据 | 否（已落地） |
| D7.2-B | 全池无早停（AUTO_REAL）Shadow 回放 205 条 | 否（已完成） |
| D7.2-C | G09/G10/S063/S075/S080 + MoO3 五条专项验证 | 否 |
| D7.2-D | 独立合成 split/新 seed 阈值扫描 | 否 |
| D7.2-E | selection_by_exclusion 汇总、K3/K4-RC Shadow 模型 | 否 |
| D7.2-F | 全语料回归、审查；通过后才讨论是否激活 | 否 |

## 7. 明确不做

- 不启用 D7 v1 硬剔除门；不改 A/B/C/D 原始语义。
- 不改全局 `rel_se_R>0.5` 硬门；不把 Q/n 高 rel_se 纳入全局硬门。
- 不用 `frac_best<0.5` 单独决定回退；不把 1.8× 写成物理规律。
- 不将 K3/K4-RC 加入正式核心池；不在补测前升级 QSER-W；不改 Stage C 快照。

---

## 附：2026-12-24 阶段 A 拍板后的口径更新（覆盖上文 1.8 自动回退与 v2_fit_state 设计）

- 本文早期版本中“ratio < 1.8 回退 chosen / v2_chosen / v2_fit_state”的草案已被 reviewer 与 D7.3 首批结果否决，不再实现。
- 现行权威口径见 `STAGE_D7_V2_STAGE_A_NOROLLBACK_2026-12-24.md`：
  - `chosen` 恒为原始 AUTO chosen；1.8 改名 `conservative_simplicity_preference` 仅作政策提示（数值仍为 1.8）。
  - D7.3 只作用于 `preferred_simpler_model`；`reported_state` 由 Q11/可辨识性/D7.3 三轴取最严封顶且不升 A；`adopt_gate` 不变。
  - 阶段 A 代码与 205 条回放已完成，112 项测试全过，生产字段与 r1/r3 0 差异。
- 下一阶段：阶段 B（D7.3 A/B/C 分组 + 共同参考模型重拟合 bootstrap B=300），冻结后再做阶段 C。

# Stage D5：复杂度受控的拓扑选择（Shadow 模式评估报告）

- 日期：2026-12-23
- 性质：**只读 Shadow 分析**。不修改生产 `chosen / state / rwp / 硬门 / BIC`，不改 Stage C 冻结快照（`delivery/P9_2026-12-23/`），不启动 AUTO_REAL。
- 目的：补齐「复杂电路为什么能胜出」这一层证据：① 全模型复杂度元数据；② 严格/极限/拓扑降阶与等价参数化关系表；③ 新增结构的可辨识性与 BIC 准入；④ Shadow 模式下「最简充分模型」推荐，观察它与生产 `chosen` 的差异。
- 代码：`app/panel/fit_complexity.py`（新模块，生产路径未引用）；测试：`tests/test_complexity.py`（7 项，已加入 core 套件）。
- 数据：`research/synth_bank/staged_d5_complexity_shadow.json`（196 条逐谱记录）、`staged_d5_complexity_shadow_summary.json`（聚合）、`staged_d5_complexity_tables.json`（108 模型元数据 + 归约表）。
- 表：`research/reports/staged_d5_tables.md`。

---

## 1. 模型库复杂度元数据（108 个模型）

`fit_complexity.tables()` 为 `fit_models.MODELS` 的全部 108 个模型生成结构化描述：
`nparam / family / n_arcs / diffusion(+locus) / n_L / ideal_c / nested_layers / branches / special / structural_load`，
并定义简约键 `(nparam, structural_load, n_arcs, diff_rank, n_L, nested_layers, name)`，其中
`structural_load = n_arcs + [有扩散] + n_L`。

| 项目 | 统计 |
|---|---|
| 模型总数 | 108（V=34、X=36、T=18、N=5、P=12、M=3；按模型名前缀计，`T15_bmdrt_adr` 计 T，与 `FAMILY_MODELS['P']` 含 T15 的映射不同） |
| 参数量 | 1–16 参；5 参 14 个、6 参 17 个、9 参 18 个、12 参 10 个、15 参 9 个 |
| 特殊结构 | 理想 C 弧（`V-K*-RC`、`T02/T14`、`P-4branch`、`P-par2-W`）、嵌套梯形（`N-nested*`、`T16–T18`、`P-ads/arcRL-mix/arcLpar`）、感抗支路（`-L`、`R+L`、`L∥R`、`R_ad/tau_ad`） |

元数据修正记录（本轮发现）：`T15–T18` 的 `R_ad/tau_ad` 是 RL 支路、`P-ads` 内含 `(R+L)` 支路，最初漏计为 `n_L=0`，已修正为 `n_L=1`；否则会把同一网络的不同参数化误判成「降维」。

## 2. 结构归约关系表

共 **198** 条归约（复杂模型 → 更简模型），按证据强度分四类：

| 类型 | 条数 | 含义 | 例 |
|---|---|---|---|
| `strict` | 45 | 固定参数到边界精确得到子模型 | `-L→0`（`V-K2-ZARC-W-L → V-K2-ZARC-W`）；`σ→0`（`V-K1-ZARC-Ws → V-K1-ZARC`）；`T06→T03`、`T10→T08` |
| `limit` | 42 | 尾型极限（尾长 ∞/0 退化） | `-Ws → -W`、`-Wo → -W`；`X-PALL-K2-ZARC-Ws → X-PALL-K2-ZARC-W` |
| `boundary` | 2 | CPE 指数到 n=1 的边界特化 | `V-K1-ZARC → V-K1-RC`、`V-K2-ZARC → V-K2-RC` |
| `topological` | 109 | 去掉一档弧/一层/一支路（**非严格参数子集**，只作拓扑降阶参考） | `V-K2-ZARC-W → V-K1-ZARC-W`；`X-*-K2-* → X-*-K1-*`；`P-3arcRL → P-arcRL`；`T09→T08→T03` |

**等价参数化识别（重要）**：`T17_bmdrt_nested1`（`R+(Qw|(R+RL))`，参数 `R_ad, tau_ad`）与
`P-arcLpar`（`R+(Q|(R+(L|R)))`，参数 `R1, L1, R2`）是**同一网络**的不同参数化：
S101 实测两模型 `max|ΔZ|≈3.6e-9`、`Rwp=0.87099780` 完全一致、`ΔBIC=0.000`，且参数一一对应
（`tau_ad=0.002515 ≈ L1/R2=0.2112/83.996`）。两者在修正后的简约键下**完全同键**，
因此它们之间的互换归为 `complexity_equivalent_alt`，**不计入降维**。

## 3. Shadow 规则（不改生产）

对每条谱在生产 `models=['AUTO']` 拟合结果之上（`fits`、`gates`、可采纳集合）计算：

1. **可采纳集合**：无 `gates.hard` 且 BIC 有限（与生产同一门槛，生产 `dec['admissible']`）。
2. **近优集合**：可采纳且 `BIC − best_BIC < 6`（与 `STATE_EQUIV_DBIC` 同门槛）。
3. **Shadow 推荐**：近优集合内按简约键取最简者。
4. **降维分级**：
   - `strict_simpler`：参数更少，或同参数但 `structural_load` 更低；
   - `complexity_equivalent_alt`：同参数同负载（含等价参数化、同复杂度的拓扑互换）；
   - `prod_none`：生产 `chosen` 为空。
5. **新增结构准入证据**（针对生产 `chosen`，相对「严格更简（简约键更小）的可采纳模型」中 BIC 最优者）：
   - `supported`：`ΔBIC = BIC(chosen) − BIC(best_simpler) ≤ −6`（复杂结构有实质 BIC 支持）；
   - `indistinguishable`：`−6 < ΔBIC < 6`（更简模型在统计上不可区分，复杂结构缺必要性）；
   - `only_admissible`：没有更简的可采纳模型（无法做复杂度判断）；
   - `contradicted`：`ΔBIC ≥ 6`（本轮 0 条）。
6. **可辨识性标记**（来自 `fits.rel_se / gates.warn / ci_outside / q_bound`）：
   - `severe`：`rel_se > 100%`、参数强相关、近优多解、多起点不稳；
   - `caution`：`rel_se > 50%`、条件数告警、CI 越界、参数贴界。

**诚实性声明**：ΔBIC 只说明「在 BIC 意义下更简模型是否够用」，不是物理拓扑的证据；简约键是**全序约定**（含尾型/感抗/嵌套的次序），不是偏序，`supported` 仅表示相对该序下所有严格更简可采纳候选 BIC 更优 ≥6；`admissible` 由生产硬门决定；`C` 态表示 `chosen` 未过采纳门（如 Rwp 相对最优倍数超门槛），与复杂度证据不是同一维度；可辨识性是统计判据，不证明机理。

## 4. 评估范围与运行

| 语料 | n | 说明 |
|---|---|---|
| `synth140` | 140 | `synth_140_20261220.jsonl` 全部合成谱 |
| `gaps20` | 20 | `gap_circuits_probe` 去重缺口谱 |
| `real22` | 22 | 13 MoO3 + 9 2EMC1-1 真实谱 |
| `moo3_14` | 14 | MoO3 OER 0.7–1.3V + 环氧化 0.7–1.3V（含 real22 未含的 OER-0.7V） |

- 共 **196 条**，全量生产 AUTO（8 workers，单线程 BLAS），wall **866.4 s**，errors **0**。
- 每条记录保存 `admissible_info`（可采纳候选的 nparam/负载/各结构字段/BIC 到 3 位小数）。
  元数据修正后（`T15–T18/P-ads` 感抗计数与降维分级），所有派生 Shadow 字段用 `admissible_info` 后处理重算并回写，**未重拟合**；近优门槛 `ΔBIC=6` 附近无边界样本（|差值−6|<0.01 的条数为 0）。
- **口径说明（去重）**：`moo3_14` 的 14 条中有 13 条同时属于 `real22`（仅 `MoO3-OER-0.7V` 额外），因此 196 条记录对应 **183 条唯一谱**；13 条重叠记录在两侧的 chosen/state/rwp/shadow/evidence 逐字段一致（0 差异）。下文表格按 196 条记录统计；去重后关键计数：strict 2、alt 13、supported 131、indistinguishable 5、only_admissible 47、severe 40、caution 31。

## 5. Shadow 总结果

| 语料 | n | 生产状态 A/B/C/D | 近优 tie>1 | 可采纳均值 | shadow_changed | 严格降维 | 同复杂度换族 | 准入证据 supported / indistinguishable / only | severe | caution |
|---|---|---|---|---|---|---|---|---|---|---|
| synth140 | 140 | 97/43/0/0 | 43 | 6.2 | 9（6.4%） | 1 | 8 | 99 / 2 / 39 | 25 | 18 |
| gaps20 | 20 | 10/10/0/0 | 10 | 8.0 | 5（25.0%） | 1 | 4 | 11 / 3 / 6 | 8 | 6 |
| real22 | 22 | 8/4/10/0 | 6 | 8.9 | 1（4.5%） | **0** | 1 | 20 / 0 / 2 | 7 | 7 |
| moo3_14 | 14 | 2/4/8/0 | 6 | 9.6 | 1（7.1%） | **0** | 1 | 13 / 0 / 1 | 5 | 3 |

- **严格降维只有 2/196 记录（1.0%；去重后同为 2/183）**：两者都在 `state=B` 的近优集合内，Rwp 代价 ≤2.81%，无一条恶化 >5%。详见 §6。
- **同复杂度换族 14 条记录（去重 13 条）**：其中 10 条是 `T17_bmdrt_nested1 ↔ P-arcLpar` 等价参数化（`ΔBIC=0.0`，8 条 synth + 2 条 gaps），另 4 条记录（去重 3 条：`G09_p41`、`G14_p28_3`、`MoO3-环氧化-1.2V`，后者在 real22 与 moo3_14 各计一次）是同参数同负载的不同拓扑（`ΔBIC(Shadow−chosen)` 0.36–4.27，Rwp 差 ≤1.76%）。按定义不算「更简」；修正前因 T17 漏计感抗，这 10 条曾被误算为「严格降维」，已纠正。
- **生产 `chosen` 相对更简可采纳候选的准入**：合成/缺口以 `supported` 为主（99/140、11/20），其余多为 `only_admissible`（39/140、6/20，主要是 `V-K1-ZARC`、`P-RW` 等本身已是极小模型）；真实 22 为 20 supported + 2 only；MoO3 14 为 13 supported + 1 only。

## 6. 严格降维逐条（仅 2 条）

| 语料 | 谱 | 生产 chosen | 态 | k | Shadow | k | Rwp | Shadow Rwp | ΔRwp% | ΔBIC(chosen−simpler) | 说明 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| synth140 | S128_p3branch_v7 | P-arcLpar | B | 6 | P-arcRL1 | 5 | 1.3664 | 1.4047 | +2.81 | −1.94 | 少 1 参；ΔBIC 仅 1.94，仍在近优集合；Rwp 略升但 <5% |
| gaps20 | G15_p06 | N-nested2-R | B | 7 | N-nested1-Ws | 6 | 0.4712 | 0.4721 | +0.20 | +4.33 | 少 1 参；更简模型 BIC 反而低 4.33（仍在 6 内），且 chosen 有参数强相关告警 |

两条均为 `B` 态近优集合内的边界样本；不构成对生产选择的一般性纠错，只说明在这些样本上「更简、误差略高」的模型未被排除。

## 7. 同复杂度换族（`complexity_equivalent_alt`）逐条摘要

- **等价参数化 10 条**：`T17_bmdrt_nested1`（生产 chosen）↔ `P-arcLpar`（Shadow）：`ΔBIC=0.0`，8 条 synth（S102/S105/S106/S107/S109/S110/S114/S140）+ 2 条 gaps（G07/G18）。复查 S101 已确认两模型阻抗曲线一致（`max|ΔZ|≈3.6e-9`、Rwp 相同到 1e-12）。**不是简化，只是同网络改名**。
- **同参数同负载的拓扑互换 4 条**：
  - `G09_p41`：`P-arcRL-mix → P-2arc-LR`（k 均 9），ΔBIC=+2.33，Rwp 0.3698→0.3734（+0.97%）；
  - `G14_p28_3`：`P-arcRL-mix → P-3branch`（k 均 9），ΔBIC=+0.36，Rwp 0.3998→0.4004（+0.16%）；
  - `real22` 与 `moo3_14` 同一条：`MoO3-环氧化-1.2V`：`P-3branch → P-2arc-LR`（k 均 9），ΔBIC=+4.27，Rwp 1.2267→1.2483（+1.76%）。
  - 均为 B 态近优集合内的同级竞争，不是「降维」。

## 8. 新增结构准入与可辨识性

**证据 × 状态（196 条记录汇总；13 条 MoO3 同时出现在 real22 与 moo3_14，按记录计）**：

| 准入证据 | A | B | C | 合计 |
|---|---|---|---|---|
| `supported`（ΔBIC ≤ −6） | 84 | 42 | 17 | 143 |
| `indistinguishable`（−6<ΔBIC<6） | 0 | 5 | 0 | 5 |
| `only_admissible`（无更简可采纳） | 33 | 14 | 1 | 48 |
| `contradicted` | 0 | 0 | 0 | 0 |

生产状态合计 A117 / B61 / C18 = 196（含 13 条重复的 MoO3 记录）。

- `indistinguishable` 5 条全部在 B 态：synth `S128_p3branch_v7`（P-arcLpar）、`S131_pads_v0`（P-arcLpar，`multi_start_unstable`）；gaps `G09_p41`、`G14_p28_3`（P-arcRL-mix，均 `multi_start_unstable`）、`G15_p06`（N-nested2-R，强相关+CI 越界）。它们同时是「复杂结构在 BIC 上未与更简可采纳模型拉开差距」的样本，可作为下一轮「新增结构准入」的候选观察点；本轮仅登记，不改生产。
- 196 条记录中有 **45 条**生产 `chosen` 带 severe 可辨识性告警（synth 25、gaps 8、real22 7、moo3_14 5；按记录计，去重 40 条），其中 **39 条落在 `supported` 组**（按记录计，去重 34 条）：BIC 支持 ≠ 参数可辨识；`supported` 只说明「比更简模型在 BIC 上明显更好」，不能单独作为采纳依据。另有 34 条记录仅 `caution` 告警（去重 31）。
- 真实语料方面：real22 20/22、moo3_14 13/14 的 chosen 相对更简可采纳模型 `supported`；这与 D4 的结论并存——在 MoO3 环氧化-0.7V 等谱上，chosen（如 `P-par2-W`）虽在 BIC 上优于更简候选，但仍因窗口不足/参数不可辨识判 C（`window_insufficient=True`、`severe` 告警）。**复杂度受控选择不能替代频段/窗口诊断**。
- 真实 22 条中 2 条 `only_admissible`（`P-RW`、`V-K1-ZARC-W`）：没有更简可采纳候选，复杂度判断无参照；其中 `P-RW` 的选择在 D4 类窗口问题下也应结合 KK/DRT 复核。

## 9. 结论

1. 在「同生产硬门、BIC 近优集合（<6）+ 简约键」的 Shadow 口径下，**生产 chosen 在 196 条中已是近似的复杂度最小充分模型**：严格降维仅 2/196，且无一条 Rwp 恶化 >5%；真实 22 与 MoO3 14 上严格降维为 0。
2. 表面上大量的「P/T 家系互换」是 **T17 与 P-arcLpar 等价参数化** 的假信号；复杂度元数据与归约表必须区分「等价参数化 / 同复杂度互换 / 真正降维」三类，否则会错误地主张降维收益。
3. 真正值得后续「准入收紧」观察的只有 5 条 `indistinguishable`（且全部为 B 态、均伴有参数/多起点告警）；本轮按 Shadow 原则只记录，不改生产 `chosen` 与门槛。
4. 复杂度选择与窗口/可辨识性诊断是正交的两层：前者约束「复杂结构是否有 BIC 证据」，后者约束「数据能否支持任何参数结论」。两者需并行而非互相替代。
5. 对 Stage D 路线：D5 的 Shadow 结果支持暂不修改生产；如需推进「新增结构准入」为硬门槛，建议先在 `indistinguishable` 的 5 条与真实 C 态组上做定向验证，并先解决 `seed_basis=pool` 的 seed 漂移（D2 发现）以免改池引起排序重排。

## 10. 边界与未做

- 不改 `app/panel/fit_decide.py` / `fit_route.py` / `fit_pipeline.py`；不启动 AUTO_REAL；不改变哨兵与候选池；不将 `V-K1-ZARC-Ws` / `V-K2-ZARC-W` 入池。
- 可采纳集合继承生产硬门；没有对硬门本身做敏感性；`admissible_info` 的 BIC 存 3 位小数，但近优 6.0 边界无邻近样本；真实 `bic` 与归档更精确值可能存在 <1e-3 舍入差。
- 可辨识性 `severe/caution` 由 `fits` 的 `rel_se/max_corr/q_bound/ci_outside` 与 `gates.warn` 文本派生，是统计判据，不证明物理机理。
- `P-arcLpar ↔ T17` 等价性经单谱数值核对（S101），未对 108 模型做全对阻抗等价性穷举；归约表只列命名结构层面的关系。
- 5 条 `indistinguishable` 记录的定向复核见 `research/reports/STAGE_D5_INDIST_PROBE_2026-12-23.md`（同为只读，不改生产）。

## 11. 复现

```bash
# 单元测试（含新增 7 项复杂度元数据/Shadow 测试；core+api 全量 84 通过）
python tests/run_all.py

# Shadow 评估（196 条，8 workers，约 866 s；结果写 research/synth_bank/staged_d5_complexity_shadow.json）
python research/tools/staged_d5_complexity_shadow.py --workers 8 --fresh

# 元数据修正后的后处理重算 + 汇总表（不重拟合）
python research/tools/staged_d5_shadow_analyze.py
```

产物：
- 模块与测试：`app/panel/fit_complexity.py`、`tests/test_complexity.py`、`tests/run_all.py`（+1 套件项）
- 脚本：`research/tools/staged_d5_complexity_shadow.py`、`research/tools/staged_d5_shadow_analyze.py`
- 数据：`research/synth_bank/staged_d5_complexity_shadow.json`、`staged_d5_complexity_shadow_summary.json`、`staged_d5_complexity_tables.json`
- 表：`research/reports/staged_d5_tables.md`

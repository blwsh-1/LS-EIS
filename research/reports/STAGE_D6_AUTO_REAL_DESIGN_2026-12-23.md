# Stage D6：AUTO_REAL 真实谱分轨设计（含 frac_best 与残差 acf 证据层）

- 日期：2026-12-23
- 状态：**设计稿 + 真实谱只读标定**；未改生产代码、未启动 AUTO_REAL、未改 Stage C 快照与 P9 基线。
- 依据：D1–D3 收尾（`718fffa`）、D4 MoO3 边界报告（`e3afce1`）、D5 复杂度 Shadow（`bd480e4`）、D5 5 条 `indistinguishable` 复核（`93026b0`）。
- 标定脚本 / 数据：`research/tools/staged_d6_design_probe.py` / `research/synth_bank/staged_d6_design_probe.json`。

---

## 1. 定位与不变量

**定位**：保留统一 AUTO 入口，但内部不再用同一套调度策略处理合成谱与真实谱。

| 维度 | AUTO_SYNTH（= 现有 `p9_v1`，冻结） | AUTO_REAL（本设计） |
|---|---|---|
| 目标 | 少拟合（降本） | 诚实覆盖竞争拓扑、显式可辨识性与搜索边界 |
| 指纹 | 排除与排序 | 只做首轮排序/提示（真实谱上 `arc=False`、`confidence=low` 常见，D1–D3 实测） |
| 候选池 | P9 首轮 + 二档 20（16+4） | v1 沿用同一池；v2 才评估 Ws/K2-W 扩展 |
| 哨兵 | 批一 3 个必跑（早停保护） | 3 个必跑（D3：删除无哨兵 ext80 有 14 条状态变化、4 条 >5% 退化，最高 ~3×）；指纹条件触发 116/116 未触发，不可用 |
| 早停 | 六条件（`early_stop_check`） | **D6 不启用早停**（真实 22/80/14 早停 0；早停研究属 D7） |
| 输出 | `search_scope/search_complete/unrun_models` | 同上 + 数据质量/窗口/DRT 提示 + `frac_best`/`acf` 证据层 |

**硬不变量（D6 实现时必须满足）**
1. `models=['AUTO']` 的现有行为与 Stage C 归档（synth140 / gaps20 / real22）保持逐条一致（0 差异）；AUTO_REAL 以**显式新入口**（研究期 `models=['AUTO_REAL']` 或等效显式标记）提供，默认不启用。
2. 不改 `fit_decide.py` 的既有硬门、BIC、四态与 `_simp`；`BMDRT_ROUTE_P9=0` 回滚路径不受影响。
3. KK/DRT/窗口只作**数据质量与搜索提示**，不作为拓扑硬分类器；DRT 窗外质量不得直接否决复杂模型。
4. `equivalent` 只表示批内等价；`search_complete=True` 只在池内所有模型都实际执行后写入；`executed_models / unrun_models / equivalent_models` 三个集合语义分离且准确。
5. 不引用 C 态参数；不把窗口风险写成已验证的物理过程；不把本设计当作「AUTO 打印快了/电路变少」的优化。

## 2. 数据质量前置层（advisory，不做硬门）

对每条真实谱在拟合前/后产出只读 `data_quality`：

| 层 | 接口 | 记录字段 | 判读规则（只写入 flags/原因，不自动拒谱） |
|---|---|---|---|
| Lin-KK | `app/ls_kk.kk_check(f, z)` | `status`、`mu`、`rms_mid/rms_low`（%）、`phase_sys` | `kk_ok` / `kk_warn` / `kk_fail`；`mu<0.1` 记过拟合提示；`phase_sys` 记相位系统残差提示 |
| 频段窗口 | f 数组 + `-Im Z` | `f_min/f_max/n_points`、`f_peak`、`f_peak_at_min`、`tau_max=1/(2π f_min)` | `window_open = f_peak_at_min`（弧尾贴最低频未闭合）；`window_insufficient` 沿用 D1 口径（需要独立数据证据） |
| DRT 提示 | `drt_gaussian.analyze_peaks(f, z, lambda_method='cv1se')` | `n_peaks`、`n_supported`、`outside_rp_frac`、主峰 `dom_tau/dom_f/dom_frac` | 仅作提示：`drt_window_loss = outside_rp_frac ≥ 0.30`（阈值待实现时校准，与 D4 表格同源）；不作为候选剔除条件 |

**为什么只是 advisory**：D4 已证明 MoO3 14 条 KK 全 ok，但低频残差均大于中段、相位系统 13/14；KK 通过 ≠ 窗口足够。DRT 窗内/窗外比例依赖 λ 与正则化，且不能把窗外质量当成真实物理过程。

## 3. 候选池与调度（v1 → v2 分阶段）

### 3.1 AUTO_REAL v1（先做，不改候选池）

- 沿用 P9 当前候选池构造（首轮指纹池 + 二档 20 = 13 核心 + 3 哨兵 + 4 低优先级）；**无早停**，总是跑完池内所有模型；`search_scope='full_pool'`，`search_complete=True`，`unrun_models=[]`。
- 保留 3 个哨兵（`N-nested2-R`、`P-2arc-Win`、`P-par2-W`）必跑；不引入「指纹条件触发」（D3：116/116 未触发）。
- 真实谱在 P9 下本来就是 0 早停、全池，因此 v1 的拟合判决预计与 P9 逐条一致；v1 的增量是 **数据质量前置、证据层（§4）与准确搜索边界**。
- 首轮/扩池沿用 `seed_basis=pool` + `prefit` 复用；但记下 D2 的已知问题：往池中加模型会使非 V 模型 seed 下标 +1（S110 等 8 条 chosen 变）。因此 v2 扩池前必须先做 **模型身份→seed 稳定映射**（前置任务，不在 D6 v1 内暗中修改）。

### 3.2 v2（评估后才做，不随 D6 v1 上线）

- `V-K1-ZARC-Ws`：D2 显示跨样本有效（140 过门 38、22 真实 7、80 扩充 42；修好 `MoO3-环氧化-1V` C 3.3475% → A 3.2067%），按先前决定先放 **batch2**，保留 batch1 顺序；需先完成 seed 稳定映射并单独做验收，不覆盖 Stage C 基线。
- `V-K2-ZARC-W`：仅条件候选/条件触发，不进必跑核心。
- 任何池变动均另建 Stage D 新基线，不覆盖 Stage C 的 140/20/22 归档。

## 4. 证据层：`frac_best` 与残差 `acf`（本设计的核心新增）

### 4.1 定义与阈值（全部对齐生产既有口径，不新造魔法数）

| 指标 | 生产来源 | 定义 | 分级阈值 |
|---|---|---|---|
| `frac_best` | `fit_core` 输出的 `fits[m]['frac_best']` | 实际已跑精修起点中，落在最优 1% 内的比例（真实谱整池跑完，分母稳定） | **stable ≥ 0.8**（与 `fit_decide` 经典 `stab_ok` 的 0.8 一致）；**weak 0.5–<0.8**；**unstable < 0.5**（生产对 NA 族在此硬剔，对 custom 拓扑只作告警——D6 不改这个行为） |
| `acf` | `fit_decide._resid_quality` / `fit_route.resid_structure` | 复残差实部、虚部分别滞后 1–5 的 |自相关| 最大值，二者取大（0–1） | **clean ≤ 0.65**（= P9 `VETO_ACF`）；**borderline 0.65–0.85**；**structured > 0.85**（= 既有 `_acf_note` 阈值） |
| 幅度地板 | `fit_route.resid_structure` 的 `bmr_loc` | 残差 log f 三分位带最大 RMS / 噪声估计 | `bmr_loc ≥ 1.0`（= `VETO_BMR_FLOOR`）才把 acf 当结构证据；低于 1.0 只作形状提示 |

> 说明：生产里 `acf` 还只是候选表标注/否决条件，不是硬剔除；`frac_best<0.5` 对 custom 族也仅告警。D6 证据层继承这些边界，**不升级为新的硬门**。

### 4.2 证据数据结构（拟写入 `route['evidence']`）

```json
"evidence": {
  "policy": "d6_real_evidence_v0",
  "thresholds": {"frac_best_stable": 0.8, "frac_best_unstable": 0.5,
                 "acf_clean": 0.65, "acf_structured": 0.85, "bmr_floor": 1.0,
                 "acf_improve_min": 0.05},
  "chosen": {
    "model": "P-arcLpar",
    "frac_best": 0.25, "frac_best_class": "unstable", "multi_start_stable": false,
    "acf": 0.4675, "acf_class": "clean", "bmr_loc": 2.1,
    "residual_structured": false, "rel_se_max": 0.2622,
    "evidence_flags": ["multi_start_unstable"]
  },
  "candidates": { "<model>": { ...同结构... } },
  "evidence_conflict": true,
  "conflict_reasons": ["chosen_multi_start_unstable"],
  "near_tie_rivals": ["<rival model>"],
  "complexity_admission": { "evidence": "indistinguishable", "delta_bic_vs_simpler": -5.878 }
}
```

### 4.3 在 AUTO_REAL 中的用途（D6 v1 = 只输出证据，不改判决）

1. **逐候选证据标注**：对每个可采纳候选（含 chosen 与近优 rival）写 `frac_best/frac_best_class`、`acf/acf_class/bmr_loc`、`residual_structured`、`multi_start_stable`。
2. **与复杂度准入联动（Shadow）**：D5 的 `admission` 已按 ΔBIC 分级；D6 把两条证据加进去，新增标记（仍不改 chosen）：
   - `multi_start_unstable`：`chosen frac_best < 0.8`（或 `< 0.5` 单列 `unstable`）；
   - `residual_structured`：`acf > 0.85 and (bmr_loc ≥ 1.0 or bmr_loc is None)`；
   - `extra_structure_evidence_conflict`：在 `indistinguishable`（更简可采纳 rival 的 ΔBIC 在 (−6, 6)）或同级竞争中，chosen 带上述标记，或更简 rival 的 `frac_best ≥ 0.8` 且 `acf` 比 chosen 低 ≥ 0.05 而 chosen 无 BIC 强支持（ΔBIC > −6）。
   - D5 复核实例：`S131_pads_v0`（chosen frac_best 0.25、acf 0.4675 vs rival 0.3971、ΔBIC −5.88）；`G09_p41`（chosen frac 0.25 vs rival 0.75，ΔBIC −2.33）；`G15_p06`（rival BIC 反优 4.33 且少 1 参）；`S128`（chosen `R2` SE ±49%，rival 4.5%）。
3. **与窗口/DRT 联动（只报告）**：`residual_structured` 且 `window_insufficient` 或 `drt_window_loss` → 报告「残差系统形状可能来自窗外过程或模型失配，不能仅凭 Rwp 下结论」；不自动剔除、不改状态。
4. **搜索边界报告**：`executed_models`（实际执行）/ `unrun_models`（本轮 D6 恒为空数组）/ `equivalent_models`（批内等价，注明批内）；`search_scope='full_pool'`、`search_complete=True` 只在全部池内模型执行后写入。补上 D1 遗留：早期路径 `unrun_models` 把首轮已跑的 `P-RW` 列入的保守写法，在 D6 统一为三集合互斥准确。
5. **D6 明确不做**：不用 frac_best/acf 当早停条件或硬剔除门；不改 `fit_decide` 的 `_simp`（D5 已暴露 `_simp` 字典序在 `G15_p06` 上让 7 参无扩散模型压过 6 参 Ws 的样本，留给后续单独评审）；不据 acf 宣称模型正确。

## 5. 真实谱标定（只读，2026-12-23）

数据：`real22` 22 条 + `MoO3-OER-0.7V`（`real22` 未含）= **23 条唯一真实谱**；`models=['AUTO']`（p9_v1）；8 workers，wall 188.8 s，errors 0。状态分布 A8 / B4 / C11，与归档一致。

### 5.1 frac_best 与 acf 分布

| 指标 | 分级 | 条数 |
|---|---|---|
| `frac_best` | stable ≥0.8 / weak 0.5–0.8 / unstable <0.5 | **17 / 3 / 3**（<0.8 共 6 条：A1、B2、C3） |
| `acf` | clean ≤0.65 / borderline 0.65–0.85 / structured >0.85 | **13 / 7 / 3**（中位 0.611；>0.65 共 10 条） |
| `bmr_loc` | 全部 ≥ 1.0 | 范围 9.1–186.0（中位 35.7） |
| 组合 | `frac_best<0.8` 且 `acf>0.85` | 2 条（`MoO3-OER-1.0V` 0.5/0.9125；`MoO3-环氧化-1V` 0.143/0.8978） |

- 3 条 `acf>0.85` 全部为 **C 态**（`MoO3-OER-1.0V`、`MoO3-环氧化-1.1V`、`MoO3-环氧化-1V`）；`acf` 与糟糕状态同向，可作为「残差形状不支持引用参数」的辅助证据。
- 但 `frac_best<0.8` 并非只在 B/C：`MoO3-OER-0.8V` 为 **A 态且 frac_best=0.5**（weak）。**这证明 frac_best 不能升级为硬门**（否则会误杀一个 A 态），只能作证据标注/竞争偏好；生产目前对 custom 族也只告警、不硬剔，与此一致。
- `frac_best<0.8` 的 6 条：`MoO3-OER-0.8V` A 0.5；`MoO3-OER-0.9V` C 0.25；`MoO3-OER-1.0V` C 0.5；`MoO3-环氧化-0.9V` B 0.75；`MoO3-环氧化-1.2V` B 0.25；`MoO3-环氧化-1V` C 0.143。

### 5.2 KK / 窗口 / DRT 提示分布

| 指标 | 结果 |
|---|---|
| KK `status` | ok 16 / warn 7；相位系统残差 15/23；`mu<0.1` 6 条 |
| `f_peak_at_min`（弧尾贴 `f_min`） | 9/23 |
| DRT `n_supported` | 0 个 5 条、1 个 17 条、2 个 1 条 |
| DRT `outside_rp_frac ≥ 0.30` / `≥ 0.50` | 11 / 5 条；最大 1.0（`MoO3-OER-0.7V`）、0.94（`MoO3-环氧化-0.7V`） |

> 与 D4 的 MoO3 14 条结果一致（kk 全 ok、epox-0.7 窗外 94%、OER-0.7 100%）。这支持把窗口/DRT 作为提示与证据背景，而非硬门槛。

## 6. AUTO_REAL 输出字段（拟）

在现有 `route`（P9 字段）基础上新增：

- `mode: 'AUTO_REAL'`、`policy: 'p9_v1+d6_real_v0'`、`early_stop: false`；
- `data_quality: {kk: {...}, window: {...}, drt: {...}}`；
- `flags`: 若干只读提示（`kk_warn/kk_fail`、`phase_systematic`、`window_open`、`drt_window_loss`、`multi_start_unstable`、`residual_structured`、`evidence_conflict`）；
- `evidence`: 见 §4.2；
- `search_boundary`: `{search_scope, search_complete, executed_models, unrun_models, equivalent_models, equivalent_scope:'batch'}`；
- 保留 D1 的 `diagnostics`（`window_insufficient / window_risk_candidate_seen / window_evidence_source / parameter_nonidentifiable ...`）。

## 7. 实施步骤与验收标准（下一轮实现，不在本次设计稿内改代码）

**步骤**
1. 新增独立分支/模块实现 AUTO_REAL（研究期入口 `models=['AUTO_REAL']`；不触碰 `AUTO` 路径）；冻结构建测试：`models=['AUTO']` 在 synth140/gaps20/real22 与 Stage C 归档逐条 0 差异。
2. 接入数据质量前置（KK/窗口/DRT 提示）与 `evidence` 计算（复用 `fits[m]['frac_best']`、`acf`、`resid_structure.bmr_loc`；不增加额外拟合）。
3. 统一搜索边界三集合（`executed/unrun/equivalent`）与 `search_complete` 语义；真实谱 AUTO_REAL 不早停。
4. 在 real22 + moo3_14 + ext80 + synth140 上出 shadow 报告：`frac_best_class`/`acf_class`/`evidence_conflict` 分布，与 p9_v1 的 chosen/state/rwp 逐条比对（v1 预期 0 差异，因为不改判决）。
5. 评审后再决定：(a) 是否把 `evidence_conflict` 作为提示展示；(b) 是否在后续版本把 frac_best/acf 用于近优 tie-break；(c) v2 池扩展（Ws）与 seed 稳定映射。

**验收标准**
- [ ] 生产 `AUTO` 与 Stage C 归档 0 差异；`tests/run_all.py --api` 全过并新增 AUTO_REAL 字段/证据层测试。
- [ ] AUTO_REAL 23/23 真实谱运行无错；每条 `route['evidence']` 含 chosen + 全部可采纳候选的 frac_best/acf 字段；`thresholds` 与 §4.1 一致。
- [ ] `executed_models ∪ unrun_models = pool`，两集合不交；`search_complete=True ⇔ unrun_models==[]`。
- [ ] 证据层标记与标定表一致（如 A 态 `MoO3-OER-0.8V` 不得因 frac_best=0.5 被硬拒或被改判）。
- [ ] 报告中明确：KK/DRT/advisory 不证明拓扑；`evidence_conflict` 只是调查信号。

## 8. 风险与未决

1. **frac_best 的分母受提前停止影响**（`fit_core` 注释已指出）：AUTO_REAL 不早停，分母稳定；但若未来引入早停需重新标定。
2. **acf 受噪声与残差带幅值影响**：已用 `bmr_loc ≥ 1.0` 幅度地板，但真实谱 `bmr_loc` 全部 ≫1（9–186），地板在本批不起筛选作用，仅防未来低噪合成/低幅样本误报。
3. **阈值迁移性**：`frac_best≥0.8`、`acf≤0.65/0.85` 来自合成+真实首轮校准，在 ext80（2E/3E/AZ31）与更低频补测数据上需复核。
4. **seed 稳定映射**：D2 发现往池中加模型导致 19 个非 V 模型 seed +1，是 Ws 入池的前置阻断项，D6 v1 不触及。
5. **KK/DRT 运行开销**：本次标定每谱 KK+DRT 额外耗时未单独计时（拟合占绝大部分）；实现时需测量并设置可选开关/缓存。
6. **D7 早停研究**：frac_best/acf 能否成为真实谱早停证据需单独做消融；不得因追求早停率牺牲竞争覆盖（D3 已显示删哨兵有 >5% 退化）。

## 9. 复现

```bash
# D6 设计标定（23 条真实谱；约 189 s，8 workers）
python research/tools/staged_d6_design_probe.py --workers 8 --fresh
```

产物：`research/synth_bank/staged_d6_design_probe.json`。

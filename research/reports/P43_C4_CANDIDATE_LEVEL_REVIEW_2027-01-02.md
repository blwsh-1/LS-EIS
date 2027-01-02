# P43：Q14 后续 ——「K2 共线剪 K3」合理性审查与候选级剪枝评估（2027-01-02）

## 0. 结论摘要

- **审查问题（Q14 待办）**：现行 C4 是「模型级触发剪枝」——同一扩散桶内某 `K≥2` 模型
  `max_corr ≥ PRUNE_CORR` 时，跳过该桶更高 K 的候选（如 K2 共线 → K3/K4 不再拟合）。
  需要审查「K2 内部共线剪 K3」是否合理，并评估「候选级剪枝」能否替代。
- **方法**：210 条谱（主表 42 + 额外真实 19 + holdout 合成 9 + synth140）逐条跑两遍生产入口：
  默认（C4 0.9995 + strict + 前瞻） vs 反事实（关闭 C4 与 BIC 前瞻）。
  被 C4 跳过的每个候选在反事实里拿到**它自己**的 `max_corr`、硬门、BIC 与是否当选。
- **结论**：
  1. **真实谱上「K2 共线 ⇒ K3/K4 共线」经验成立**：61 条真实谱共 38 次 C4 跳过，
     被跳过候选自身 `max_corr ≥ 0.9995` 有 **34/38（89.5%）**；其中 **K2 触发的 24 次
     24/24 自身也共线**（主表 16/16、额外真实 8/8）。候选级规则在真实谱上只放行 4/38。
  2. **合成/高噪声谱上不成立**：149 条合成谱 87 次跳过，仅 42 次（48.3%）候选自身共线；
     K2 触发的 86 次仅 41 次（47.7%）自身共线。说明「更高 K 只会更共线」不是数学定理，
     只是真实谱上的强经验规律。
  3. **候选级放行没有质量收益**：全 210 条 49 个被放行候选 **0 个过硬门、0 个成为 chosen、
     0 个改变 chosen/BIC**。唯一 chosen 差异是 `S068_arcRL_v7`，该谱没有任何 C4 跳过，
     属已知的缓存路径/路线差异（Q8 也记录过 S068 波动），不归因 C4。
     另有 2 条 moo3 谱因放行的硬门失败模型进入参考池，状态反而变差（A→B、B→C）。
  4. **全池对照（主表 oracle_policy 776 次 C4 剪枝）**：理想 oracle 中仅 4 个被剪候选可采纳
     （全是 RECIRCULATE 的 X-PALL 且 `ideal_bic=None`），**0 个优于 policy 最优**；
     触发者自身 749/776 未过硬门——触发多来自病态解，但被剪候选多数自身仍共线。
  5. **裁决：不替换**。保持模型级触发 C4（`0.9995 + strict`）为默认；候选级剪枝/探针在
     当前语料上只有额外拟合与状态降档，没有 decision 收益。记录边界（见 §5），不改阈值、
     不改桶、不新增默认路径。代码/测试/回滚开关均无需变化（仅补一条注释）。

## 1. 现行 C4 规则（`app/panel/fit_pipeline.py`）

- 触发：任一已拟合模型 `kk ≥ 2` 且 `max_corr ≥ PRUNE_CORR(=0.9995)` → 记
  `skip_after[桶] = (触发K, max_corr, 触发模型)`。
- 消费：同桶后续候选 `kk > 触发K`（strict）直接 `skipped`，不拟合。
- 桶键：X 族 `(topology, diffusion)`；**其余模型仅 `diffusion` 字符串**
  （`None / W / Ws / Wo …`，不含拓扑/弧型/L 标志）。
- 非 X 的 `None` 桶里混了 28 个模型（V-K1..4 ZARC、V-K1/K2 RC、V-K1..4 ZARC-L 以及
  P/T/N 族无 K 名模型；后者无 `-K数字` 不会被剪）。因此在 `None` 桶里存在跨结构剪枝：
  如 `V-K3-ZARC` 触发 → `V-K4-ZARC-L` 被剪，`V-K2-ZARC` 触发 → `V-K3-ZARC-L` 被剪。
- 本次审查的两种「候选级」理解：
  - **(A) 逐候选按自身证据判**：候选若被拟合，其自身 `max_corr` 也 ≥0.9995 才应剪；
    等价于关闭预剪枝、让已有硬门（`max_corr≥0.99`）逐候选生效。
  - **(B) 桶按结构收窄**：只让真正的同结构更高 K 候选继承触发。

## 2. 方法（`research/tools/c4_candidate_audit.py`）

- 语料 210 条：
  - `main42`：主表 moo3 14 + real22 22 + stress 6；
  - `extra_real`：2EMC + holdout 真实谱 19 条（去重后）；
  - `holdout_synth`：holdout 中 9 条合成谱；
  - `synth140`：合成 140 条。
- 每条谱同一 worker、同一磁盘缓存下依次：
  1. 默认：`fit_spectrum(models=['AUTO'], auto=True)`；
  2. 反事实：`BMDRT_PRUNE_CORR=1e9`（关 C4）+ monkeypatch `fit_pipeline._lookahead_stop`
     返回 `(None, '')`（关 BIC 前瞻），同参重跑。
- 解析默认 `fits[m]['skipped']/skip_reason`（仅 `C4 剪枝：…` 计入），对比反事实 `fits[m]`
  的 `max_corr`、`gates.hard`（空=过硬门）、`bic` 与 chosen/state。
- 复现：

```
runtime\python.exe research\tools\c4_candidate_audit.py --corpus main42   --workers 6
runtime\python.exe research\tools\c4_candidate_audit.py --corpus extra_real --workers 6
runtime\python.exe research\tools\c4_candidate_audit.py --corpus synth140  --workers 6
runtime\python.exe research\tools\c4_candidate_audit.py --summary
runtime\python.exe research\tools\c4_candidate_audit.py --fullpool
```

产物：`c4_candidate_audit.json`（210 条逐谱）、`c4_candidate_audit_summary.json`、
`c4_fullpool_skip_structure.json`。

## 3. 结果：被剪候选自己的 max_corr

| 语料 | 谱数 | C4 跳过 | 自身共线(≥0.9995) | 自身不共线 | K2 触发 | K2 自身共线 | K2 放行 | 候选级放行 | 放行过门 | 放行成为 chosen |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| main42 | 42 | 27 | 24 (88.9%) | 3 | 16 | **16 (100%)** | 0 | 3 | 0 | 0 |
| extra_real | 19 | 11 | 10 (90.9%) | 1 | 8 | **8 (100%)** | 0 | 1 | 0 | 0 |
| holdout_synth | 9 | 7 | 1 | 6 | 7 | 1 | 6 | 6 | 0 | 0 |
| synth140 | 140 | 80 | 41 (51.3%) | 39 | 79 | 40 | 39 | 39 | 0 | 0 |
| **合计** | **210** | **125** | **76 (60.8%)** | **49** | **110** | **65 (59.1%)** | **45** | **49** | **0** | **0** |

- **真实谱（main42+extra_real，61 条）**：38 次跳过，34 次自身共线（89.5%）；K2 触发 24 次，
  **24/24 自身共线**；候选级只放行 4 个（全是 `V-K4-ZARC-L`，`max_corr` 0.9983/0.9983/0.9991/0.9987）。
- **合成分组（149 条）**：87 次跳过，42 次自身共线（48.3%）；K2 触发 86 次，41 次自身共线。
  集中在高噪声 K1/K2/K1L 谱（K2 自身病态共线、但 K3 重拟合后并不共线）。
- **放行的 49 个候选**：`V-K3-ZARC` 30、`V-K3-ZARC-L` 11、`V-K4-ZARC-L` 8；自身
  `max_corr` 范围 0.9708–0.99942。**全部未过硬门**（常见：R 贴下界/退化成短路、
  Q 贴界、CPE 指数贴界、R 标准误从 80% 到 8043% 不等），没有一个进入 chosen 或改变 BIC。
- 49 个放行里有 4 个（main42 3 + extra_real 1）`off_bic` 数值上低于默认 chosen（都是
  V-K4-ZARC-L，例如 `MoO3-OER-1.1V` 上 −1486.47 vs chosen −1337.24），但硬门全面失败，
  不可采纳；这是「低 BIC 的病理过拟合」，不是质量损失。

## 4. 全池（42 条主表 oracle_policy）的 776 次 C4 剪枝

| 指标 | 数值 |
|---|---:|
| C4 跳过总数 | 776 |
| 其中 K2 触发 | 662（同结构 620 / 同族跨结构 42） |
| 其中 K3 触发 | 114（同结构 107 / 同族跨结构 7） |
| 触发模型自身未过硬门 | 749 / 776（96.5%） |
| 理想 oracle 中被剪候选可采纳 | 4（全部 RECIRCULATE X-PALL，`ideal_bic=None`） |
| 理想 oracle 中被剪候选优于 policy 最优 | **0** |
| 跨结构剪枝（跨 L 变体等） | 49（其中 ideal 可采纳 0） |
| 落在 sched L1 池内的跳过 | 38（跨结构 19） |

即：全池层面 C4 在现行 `0.9995 + strict` 下没有可观测的质量损失；绝大多数触发来自
自身硬门失败的病态拟合（如 K2 的 R 标准误几百%），但被剪的更高 K 候选在真实谱上仍
多数自身共线。

## 5. 候选级剪枝评估

### 5.1 按自身 max_corr 放行（候选级替代模型级）

- 需要先知道被剪候选自己的 `max_corr` → 只有拟合（或探针）后才知道：
  - 「全拟合法」等价于关闭 C4 预剪枝：210 条需多拟合 125 个候选（0.60 拟合/谱）；
    42 条主表 27 个额外拟合参考 P31 实测 **L1 +1.1–1.8 s/谱（总墙钟 +2%–4%）**。
  - 「1 起点探针法」还要为每个被剪候选付探针代价，再对 49 个放行者全拟合；
    在真实谱放行率仅 4/38 的情况下，几乎没有可省回的收益。
- 质量：**49/49 放行候选硬门失败、0 个成为 chosen、0 个改变 chosen/BIC**；
  反而有 2 条 moo3 谱的状态因参考池变化变差：
  - `MoO3-OER-1.1V`：默认 A → 反事实 B；chosen/BIC 逐位相同。被放行的 `V-K4-ZARC-L`
    （硬门失败但 Rwp 0.243%）进入「全池最优」参考，使 X 族 chosen 的 Rwp 从 1.4× 内
    变为 2.03×，触发 x_state_cap → B。
  - `MoO3-环氧化-1.1V`：默认 B → 反事实 C；chosen/BIC 相同。被放行的 `V-K4-ZARC-L`
    （硬门失败、mid 0.574 vs chosen 1.08）成为 `adopt_gate` 的 mid 侧翼证据（ΔBIC 远小于 6），
    mid 门不通过 → C。
  这说明候选级放行会把「硬门失败但低 BIC/好中段」的病理解带进参考池，带来状态降档，
  并没有换来任何更优选择。
- 另一种可能「要求触发者自身先过硬门才允许剪枝」不可取：主表 27 次触发全部自身未过硬门，
  该改法等于完全关闭 C4（27 个全放行），0 收益且要付全部额外拟合。

### 5.2 桶按结构收窄（候选级结构约束）

- 125 次剪枝里跨结构 65 次（同结构 60 次）：跨结构 65 次中 44 次自身仍共线、21 次不共线。
  若收窄为同结构，会放行 65 个候选（0.31 拟合/谱），其中 21 个不共线；但放行候选
  （以及 44 个仍共线的）均无过硬门记录，0 收益。
- 结论：理论上「同结构才继承触发」更干净，但当前数据下不值得改动默认；记录为已知边界，
  若未来模型库/谱来源分布变化导致跨结构剪枝误伤真实候选，再优先收窄非 X 桶键。

### 5.3 S068 异常说明

默认 vs 反事实唯一 chosen 差异是 `synth:S068_arcRL_v7`（默认 V-K3-ZARC/A 3 拟合 ← 反事实
P-arcRL/B 20 拟合）。该谱**没有任何 C4 跳过**（`c4_skips=[]`），差异来自默认首轮早停 vs
反事实进入二档扩池（首轮状态判定差异；S068 在 Q8 时也出现过缓存路径依赖的波动）。
按本审查口径，它与 C4 无关，已从 C4 归因中剔除（210 条里 209 条 chosen 一致，且全部
chosen 变化中 0 条来自被 C4 剪掉的候选）。

## 6. 裁决与后续

- **维持默认**：C4 模型级触发剪枝（`PRUNE_CORR=0.9995`、strict）不变；不引入候选级剪枝/
  探针路径、不按触发者可采纳性加门、不收紧桶键。现有回滚开关 `BMDRT_PRUNE_CORR` /
  `BMDRT_PRUNE_STRICT` 不变。
- **边界记录**：「K2 共线剪 K3」不是可辨识性定理，只是真实谱上的强经验规律
  （真实 24/24；合成高噪声仅 ~48%）；但它被剪掉的候选在合成侧也全部硬门失败，
  因此作为「性能剪枝」是安全的。若未来出现「放行候选过硬门或改变 chosen」的反例，
  按 `c4_candidate_audit.py` 流程复评并优先考虑同结构桶或候选级探针。
- 本次不改生产代码逻辑（仅在 `fit_pipeline.py` C4 注释补审查结论与报告索引）。

## 7. 文件

| 文件 | 用途 |
|---|---|
| `research/tools/c4_candidate_audit.py` | 210 条双跑采集 + 分组汇总 + 全池结构统计 |
| `research/synth_bank/c4_candidate_audit.json` | 210 条逐谱审计数据 |
| `research/synth_bank/c4_candidate_audit_summary.json` | 分组汇总与 49 个放行候选明细 |
| `research/synth_bank/c4_fullpool_skip_structure.json` | 主表 oracle_policy 776 次剪枝结构 |
| `research/reports/P43_C4_CANDIDATE_LEVEL_REVIEW_2027-01-02.md` | 本报告 |

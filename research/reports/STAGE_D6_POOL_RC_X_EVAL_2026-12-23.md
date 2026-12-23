# Stage D6 池设计评估：真实谱是否剔除 RC / 是否加入弧内扩散 X 族（含「弧内扩散 → 补测」想法评价）

- 日期：2026-12-23
- 状态：**只读评估**；未改生产代码、判据、Stage C 快照与 D5/D6 设计；仅新增研究脚本/数据/报告。
- 语料：**23 条唯一真实谱** = `real22`（13 MoO3 + 9 条 2EMC1-1）× 1 + `MoO3-OER-0.7V`。基线 `models=['AUTO']`（p9_v1）逐条与 D5 归档核对 **0 差异**（`baseline_d5_mismatch=[]`）。
- 数据/脚本：
  - 评估：`research/tools/staged_d6_pool_rc_x_eval.py` → `research/synth_bank/staged_d6_pool_rc_x_eval.json`
  - 汇总：`research/tools/staged_d6_pool_rc_x_analyze.py` → `..._summary.json`、`research/reports/staged_d6_pool_rc_x_tables.md`
  - 合并池确认：`research/tools/staged_d6_pool_rc_x_union.py`、`..._union_analyze.py` → `..._union.json`、`..._union_summary.json`、`staged_d6_pool_rc_x_union_tables.md`

口径：ΔBIC = BIC(候选) − BIC(基线 chosen)，≤−6 视为有支持、>0 更差；Rwp 为 `rwp_w%`（越低越好）；可辨识性沿用 D5 `fit_complexity._identifiability`（severe：rel_se>100% 或强相关/近优多解/多起点不稳；caution：rel_se>50%/病态/CI越界/Q贴界）。

## 1. 结论摘要

1. **RC 理想弧（`V-K1-RC`/`V-K2-RC`）：真实谱要剔除。**
   - 23/23 谱中 RC **从未进入 BIC 前 3**（最好名次第 4，ΔBIC 最小 +135.8，中位 +453.5；ΔBIC<6 为 0/23）。
   - 仅在 `MoO3-环氧化-0.7V` 被 V18 选为 `V-K1-RC`：**C 态、Rwp 34.39%**，原因是更优候选被硬门/弧尾判据剔除后「只剩它过数值门」；去掉 RC 后该谱 chosen 变 `None`（仍 C 态），其余 22 条 chosen/state/Rwp **完全不变**。
   - V 池去 RC：单核总耗时 352.3→318.3 s（**−9.65%**）。
   - **AUTO p9_v1 池本来就不含 RC**（23/23 池内 0 条 RC；也无 RC 被降维钩子插入）。
   - 注意边界：`2EMC1-1_670mA/750mA` 的 chosen `V-K1-ZARC-L` 拟合到 `n1=1.0000`（CPE 指数贴 1 上限），生产只告警、仍 A 态；这是 ZARC 的「近理想 C 极限」，不是 V-K*RC 模型（且 RC 无 `-L` 变体），不能把「所有 n≈1 或理想 C」一刀切禁掉。

2. **弧内扩散 X 族（36 个）：不建议整族加入 AUTO/AUTO_REAL v1 真实池；可作为定向 Shadow 候选。**
   - X-only：828 次拟合中 347 被剪枝、106 过数值门；过门中 **75/106（70.8%）被判 severe 不可辨识**。
   - 「过门 + 非 severe + ΔBIC≤−6」仅 **5 条谱/5 个候选**，全部是 `X-QSER-K1/K2-ZARC-W/Ws`、全部在 MoO3；9 条 2EMC 全部无收益（缺串联 L，X 比基线差 ΔBIC +5.5～+323；其中 5mA +5.5，其余 +143～+323）。
   - 合并池确认（14 条 MoO3，AUTO 23 模型 + X 36 = 59 模型）：**6/14 chosen 变 X、3/14 状态升级**（OER-1.2 B→A、环氧化-1.2 B→A、环氧化-1V C→A）、0 恶化为 A 态外的降级；但：
     - OER-1.2 / 环氧化-1.2 的 A 态由 `X-QSER-K2-ZARC-Ws` 驱动，均 **frac_best=0.50（D6 证据层 `multi_start_unstable`）**、rel_se 0.43–0.44、DRT 窗外 37–39%；
     - 环氧化-1V 的 C→A 由 `X-RSER-K1-ZARC-Ws` 驱动，**它与池中已有 `N-nested1-Ws` 是同一电路**、拟合 BIC/Rwp 逐位相同（−904.12 / 3.090%），只是 NA 版被「多起点不稳」硬门剔除而 X 版 `custom=True` 未套同一硬门 → **属重复模型+门口径差，不是新拓扑证据**（且 frac_best=0.10、severe）；
     - OER-0.7 的 Rwp −32.2% 仍 C 态（adopt gate 仍按全池最优比值 1.7× 不可采纳）；环氧化-0.7 / 环氧化-0.8 改选 X 后仍 C 态且 severe（多起点/强相关）。
   - 成本：单核核秒 X-only 1324.1 s vs AUTO 1571.9 s（**+84%**）；合并池 2009.3 vs 1103.7 s（**1.82×**）。
   - 重复风险：`X-RSER-K1-ZARC-{W,Ws,Wo}` ≡ `N-nested1-{W,Ws,Wo}`（同为 `R+(Q‖(R+Wx))`；`x_family`/`na_family` 注释也写明「扩散串在弧内就是 nested1 的 diffusion」）。若加入必须先做同构去重。

3. **对「弧内扩散跑出『带扩散尾的结果』来支持补测/把扩散尾放在弧内」的想法：拟合上跑得出，但作为物理定位或替代补测的证据不成立。**
   - 可信 X 命中 5 条中 **4 条 DRT 窗外占比 ≥30%**（1.0 / 0.375 / 0.394 / 0.395），2 条 `-Im Z` 峰贴 f_min；只有 `MoO3-环氧化-0.8V` 是干净窗口（DRT 0.0）且可信（rel_se 0.031、fb 1.0、ΔBIC −20.8、Rwp −8.2%），但该谱在合并池仍为 C 态。
   - 最极端的「大胜」大多 severe：环氧化-1.1 `X-QSER-K2-Ws` ΔBIC −166.5、Rwp 1.97→0.92（−53%），但 frac_best=0.25、近优多解/多起点不稳（severe）；OER-1.1 最优 X ΔBIC −290（severe）；环氧化-0.7 最优 X −137（severe）。窗口最差的 OER-0.7（DRT 100% 窗外、峰贴 f_min）恰是最大非严重 X 增益（−80.4）。
   - X 特殊弧的 τ_form 已在生产告警中声明「仅形式对照，非物理 ZARC 时间常数」；2026-12-14 的 8 条 MoO3 弧内/弧外严格配对也显示：弧内拓扑会使 R1 中位 +10%、形式 τ 改变，目标函数离散度 >5% 为 38/72（弧外 6/24），且存在极端退化；单看 RWP 最低不能认定扩散在弧内。
   - D4 截断实验已证明：删最低 2 个点即可把环氧化-0.7 V 族从 `V-K1-RC 34.39%` 翻成 `V-K1-ZARC-Wo 3.79%`、AUTO 从 C 变 A，且跨截断 Rwp 不可比。任何「扩散尾在弧内」的拟合收益，在低频尾未闭合/窗外占比高的谱上无法与窗口截断伪影区分。
   - 正确路径：先按 D4 §5 做低频补测（环氧化-0.7 目标 ≈0.003 Hz；OER-0.7 ≈0.006 Hz；0.01 Hz 仅 2.7× 低于 f_c 不够；不补零/不外推），再在**窗口充分**的数据上预注册比较 X（QSER K1/K2 × W/Ws）与现有 N-nested1/V/P 模型：要求 ΔBIC≤−6、非 severe、frac_best≥0.8、acf 干净、无强相关/近优多解、DRT 支持峰，**且 X 优势在加宽窗口后仍存在**；若加宽后优势消失，则说明此前是窗口伪影。

## 2. RC 证据明细

- 池：V18 = `FAMILY_MODELS['V']`（16 个 ZARC 族 + V-K1-RC/V-K2-RC）；V16 = 去两条 RC。
- 23 条真实谱：V18 vs V16 仅 1 条有 chosen 变化（`MoO3-环氧化-0.7V`：`V-K1-RC[C,34.39%]` → `None[C]`），0 条 state 变化、0 条 Rwp 变化；V16 中无 RC 被降维钩子插入。
- `V-K1-RC` 在 23 条中：唯一 chosen 1 条；admissible（硬门空）出现 14 条（全在 MoO3），但 BIC 远劣；2EMC 上 RC 因 Rs/参数门或 BIC 更差未过门。
- RC 的共性：弧内无扩散、无 -L；对真实谱「弧+扩散+感抗」结构不匹配；在 `环氧化-0.7V` 这类低频尾未闭合谱上只作为 C 态保底，在 2EMC 感抗谱上也没有 `-L` 版本可参选。
- 生产现状：AUTO p9_v1 首轮/二档池 23/23 不含 RC；`BMDRT_ROUTE_P9=0` 回滚路径同样未主动加 RC。`fit_decide` 内联 / `zarc_rc_reduction_integration` 两条 ZARC→RC 降维在大样本阈值（n>0.97/0.99 + ΔBIC）下存在理论可能，但本轮 23 条真实谱未触发（无 RC 被插入 `fits`；2EMC 670/750mA 只是告警「n=1.0000 接近理想电容，降维待 ΔBIC/RWP 证据判定」，结果仍 `V-K1-ZARC-L` A 态）。
- 建议（研究结论，不改冻结代码）：
  1) 真实谱/真实分支（V 真实专用池、AUTO、未来 AUTO_REAL）**明确排除 `V-K1-RC`/`V-K2-RC`**；默认 V 池若保留 RC（P7 为合成真 RC 谱保留），应在真实路径显式过滤并加测试断言。
  2) 若未来真要在真实谱支持「理想 C + 串联 L」形式，应单独评估是否注册 `V-K1-RC-L` 等，而不是把无 L 的 RC 留在池中当保底。
  3) 按 P7 建议收紧真实分支的 ZARC→RC 降维：需附带 Rwp 上限、多起点一致性、RSS 容差，不能仅凭 n>0.97/0.99 + ΔBIC 微差。

## 3. X（弧内扩散）证据明细

### 3.1 X-only（36 模型，23 条真实谱）

- 828 个模型-谱拟合：347 skipped（C4 剪枝/前瞻），481 实际有拟合；106 过数值门（hard=[]）；过门中 severe 75、非 severe 31（QSER 13/45、RSER 14/32、PALL 4/29）。
- 22/23 谱有 ≥1 个可采纳 X；但「可采纳 + 非 severe」覆盖 14 条（全为 MoO3 14 条）；2EMC 9 条全部无可采纳非 severe X（无 L，X 的 Best ΔBIC 比基线差 +143～+323；5mA +5.5 且 severe）。
- 单模型「最佳可采纳 X」分布：PALL-K1-W 5、PALL-K1-Wo 1、QSER-K2-Ws 3、QSER-K2-W 2、QSER-K1-W 2、QSER-K1-Wo 1、RSER-K1-W 6、RSER-K2-W 1、RSER-K1-Ws 1。其中 RSER-K1 即 `N-nested1-*` 重复电路。
- 全部候选级 severe 典型：`X-QSER-K3-*`（K3 多扩散）在 MoO3 多条给出最大 BIC 降幅但 rel_se 常达 1e1–1e2、frac_best 0.14–0.25，全部 severe。

### 3.2 可信命中（过门 + 非 severe + ΔBIC≤−6，5 条）

| 谱 | 基线 chosen/state/Rwp | 候选 X | ΔBIC | Rwp% (基线→X) | rel_se_max | frac_best | 窗口提示（D6） | 合并池结果 |
|---|---|---|---|---|---|---|---|---|
| MoO3-OER-0.7V | V-K1-ZARC-W / C / 2.97 | X-QSER-K2-ZARC-W | −80.44 | 2.97→2.02 (−32.2%) | 0.438 | 1.00 | DRT 窗外 1.00、峰贴 f_min | X chosen，**仍 C**（Rwp 1.7× 全池最优） |
| MoO3-OER-1.2V | V-K2-ZARC / B / 1.33 | X-QSER-K2-ZARC-Ws | −14.24 | 1.33→1.21 (−9.3%) | 0.441 | 0.50 | DRT 0.375 | **B→A**（flag multi_start） |
| MoO3-环氧化-0.8V | V-K1-ZARC-W / C / 2.12 | X-QSER-K1-ZARC-W | −20.76 | 2.12→1.95 (−8.2%) | 0.031 | 1.00 | DRT 0.0、峰不贴边（最干净） | 合并池改选 X-QSER-K1-Wo（severe, ρ=0.995），**仍 C** |
| MoO3-环氧化-1.2V | P-3branch / B / 1.23 | X-QSER-K2-ZARC-Ws | −6.66 | 1.23→1.19 (−2.7%) | 0.429 | 0.50 | DRT 0.394、峰贴 f_min | **B→A**（flag multi_start） |
| MoO3-环氧化-1V | P-arcLpar / C / 3.35 | X-QSER-K1-ZARC-W | −8.63 | 3.35→3.30 (−1.6%) | 0.148 | 1.00 | DRT 0.395 | 合并池改选 X-RSER-K1-Ws（dup+severe），**C→A**（见 §3.3） |

### 3.3 合并池确认（14 条 MoO3；AUTO 23 模型 + X 36 = 59；seed_basis=原池）

- 基线模型漂移：合并池内原 AUTO 模型相对归档 **max|ΔBIC|=0.0**（起点未漂移，差异只来自 X 加入）。
- `chosen` 改变 6/14：除上表 5 条外，另 `MoO3-环氧化-0.7V` P-par2-W[C]→X-PALL-K1-Wo[C]（Rwp 4.10→3.58，−12.9%，但 severe：多起点不稳 fb=0.10，仍 C）。
- `state` 改变 3/14（均升级）：OER-1.2 B→A、环氧化-1.2 B→A、环氧化-1V C→A；0 条恶化。
- 3 个升级的 D6 证据层视角：
  - OER-1.2 / 环氧化-1.2：`frac_best=0.50` → `multi_start_unstable`；rel_se_max 0.43–0.44（未到 severe 但 >0.4）；窗口 DRT 窗外 37–39%。可称「有希望的改进」，不宜当确证。
  - 环氧化-1V：`X-RSER-K1-Ws` 与池内 `N-nested1-Ws` 同电路，拟合 BIC −904.12、Rwp 3.090%、relse 0.482、fb 0.10 完全相同；唯一差别是 NA 版带硬门「多起点不稳（最优起点占比 0.10）」被剔，X 版 `custom=True` 不带该硬门而放行 → **C→A 是重复模型/门口径不对称造成的，不是新拓扑或物理证据**；同时 D6 证据层会给它 `multi_start_unstable + residual_structured`。
  - 环氧化-0.7、环氧化-0.8 改选 X 后 state 仍 C，且新 chosen 均 severe（环氧化-0.8：Rw1↔taud1 ρ=0.9953）。
- 耗时：14 条 MoO3 单核核秒 1103.7 → 2009.3 s（**1.82×**）；合并池 59 模型 vs 23。

### 3.4 建议

- **不进 AUTO_REAL v1 默认池**：v1 保持原池（无 RC、无 X），先把 D6 的数据质量/证据层/搜索边界三集合落地。
- **若要追 QSER 假设**：从 X 中只取 `X-QSER-K1-ZARC-W`、`X-QSER-K1-ZARC-Ws`、`X-QSER-K2-ZARC-Ws`（最多加 `K2-W`）做真实谱定向 Shadow（不接管 chosen），固定 D5 准入 + D6 证据层判读；必须先在低频补测后的窗口充分谱上验证，且不得把 `X-RSER-K1-*` 当新候选重复计数（与 `N-nested1-*` 同电路）。
- **维护一致性**：仅当需要扩 X 到默认池时，先做：① 同构去重（RSER-K1≡N-nested1）；② seed 稳定映射（D2 前置）；③ 统一 custom 与 NA 的硬门口径（否则重复模型可绕开多起点不稳硬门）；④ 补齐 `unrun/equivalent/search_complete` 语义。

## 4. 对「弧内扩散跑出带扩散尾的结果、用于补测在弧内」的客观评价

**能跑出来的是什么**：X 族（尤其 QSER/RSER）能把含低频尾的数据拟合到更低 Rwp/BIC，曲线自然可呈「弧+扩散尾」形态；合并池里 6/14 MoO3 改选 X、Rwp 最多降 32%。这只是**等效电路的拟合描述**，不是「扩散物理位置在弧内」的证据。

**为什么不能据此把扩散尾判为在弧内或替代补测**：
1. **窗口混杂**：可信 X 命中 5 条里 4 条 DRT 窗外 ≥30%（1.0/0.375/0.394/0.395），2 条峰贴 f_min；唯一干净窗口的环氧化-0.8 在合并池仍 C 态。真正大幅非严重增益集中在窗口最差的 OER-0.7（DRT 100% 窗外）；而窗口最差的典型环氧化-0.7 上，非严重 X 不胜出（最佳门通过 X ΔBIC +2.1、Rwp 4.39 vs 4.10），BIC 大胜的 X 全部 severe。→ 目前 X 的「好」与窗口不足强相关、与可辨识性负相关。
2. **拓扑/参数化歧义**：`X-RSER-K1` 就是池内已有的 `N-nested1-W/Ws/Wo`（同一电路）；PALL/QSER 改变 R1/τ 形式含义，X 特殊弧 τ 非标准 ZARC τ；8 条 MoO3 配对研究（`moo3_diff_sensitivity`）已显示弧内拓扑 R1 中位 +10%、目标函数离散度更高、极端退化，单凭 Rwp 最低不能定位。
3. **截断敏感**：D4 已证删 2 个低频点即可把环氧化-0.7 的 V 族从 `V-K1-RC 34.39%` 翻成 `V-K1-ZARC-Wo 3.79%`、AUTO 从 C 变 A；跨截断 Rwp 不可比。低频尾未闭合时，X 拟合吸收的可能是截断边界，而不是真实内扩散。
4. **补测逻辑反过来**：补测的目的应是**加宽低频窗口**到覆盖慢过程/扩散特征（D4 建议：环氧化-0.7 目标 ≈0.003 Hz；OER-0.7 ≈0.006 Hz；0.01 Hz 仅 2.7× 低于 f_c 不够；不补零、不外推）。只补「弧内中频」不能解决低频尾/窗口问题，也无法区分「扩散在弧内」与「弧外扩散尾被截断」的等效混淆。

**可执行的验证方案（若坚持这个想法）**：
- 先补测（优先 环氧化-0.7，其次 OER-0.7 等，按 D4 §5 优先级），记录时间漂移/稳态；
- 预注册对比：相同窗口下，`X-QSER-K1/K2-W/Ws`（+必要时 PALL） vs 现有 `N-nested1-*`/V/P；判据：ΔBIC≤−6 且非 severe、frac_best≥0.8、acf≤0.85、无强相关/近优多解、DRT 有窗内支持峰；
- 关键检验：**同一条谱的截断版 vs 延长版**分别拟合，看 X 的 ΔBIC/Rwp 优势是否随窗口加宽保留。若优势只在截断版存在、延长后被 N-nested1/标准模型追平 → 属窗口伪影；若延长后仍胜出且参数可辨识、多起点稳定 → 才能说「在窗口充分数据上，弧内扩散拓扑在等效电路层面更优」，仍不等于证明物理机理/扩散真的在弧内。

## 5. 边界

- 本次仅 23 条真实谱（未含 ext80 等扩展语料）、只读；X-only 与 AUTO 分别拟合后合并分析为反事实，合并池确认仅覆盖 14 条 MoO3（2EMC 因 X 无 L 且全谱 ΔBIC 更差，未做合并池）。
- `severe`/`caution`/门槛均为统计/生产判据，不能证明物理机理；Rwp/BIC 最低不等于模型正确；跨截断 Rwp 不可比。
- 未修改任何生产文件、阈值、Stage C 归档与 D5/D6 交付；本报告与数据仅为后续 D6/AUTO_REAL 池设计提供依据。

## 6. 复现

```bash
python research/tools/staged_d6_pool_rc_x_eval.py --workers 8 --fresh      # 23 谱 × 4 组（AUTO/V18/V16/X），约 8 min
python research/tools/staged_d6_pool_rc_x_analyze.py                       # summary + 表
python research/tools/staged_d6_pool_rc_x_union.py --workers 8             # 14 MoO3 合并池确认，约 5 min
python research/tools/staged_d6_pool_rc_x_union_analyze.py                 # union summary + 表
```

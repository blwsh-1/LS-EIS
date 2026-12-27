# 指纹路由第二轮：全量 140 条验证 + 漏洞审计（2026-12-21）

目标：在 140 条合成谱（14 电路 ×10）上验证「无拟合指纹 → 候选短名单 → 拟合证据/扩池」
能否替代手动选族、减少要跑的候选模型数与族数，并逐项检查上一轮规则与评估里的漏洞。

**未改生产代码、模型库与真实数据。** 新增脚本：
`research/tools/oracle_fit_all.py`（全量 140 × UNION14 并集拟合，多进程）、
`research/tools/routing_v2.py`（稳健特征 + 规则 + proxy 评估）、
`research/tools/route_fit_verify.py`（路由池真实重拟合）、
`research/tools/routing_v2_audit.py`（合并审计）。
数据：`research/synth_bank/{oracle_fits_140,fingerprints_140_v2,routing_eval_140_v2,route_pool_fits_140,routing_v2_audit}.json`。

---

## 1. 全量评估设计（修掉上一轮 4 个评估口径漏洞）

上一轮（18 条子集）有三处会把结果算好看：

1. `sel_adm = [...] or sel`：规则池里**没有任何可采纳候选**时，旧代码仍拿非可采纳
   模型的 rwp 算 regret，坏池被判成 OK。
2. 召回只看「rwp ≤ oracle×1.1」：oracle 自己 8.78% / 11.22% 的谱（p39）也算通过。
3. 规则建议了并集里没有的模型时被静默过滤，池大小少算。
4. proxy 用 union 全池拟合的子集 rwp 代替「路由池重拟合」；而拟合对池组成/seed敏感
   （非 V 模型 seed = `100+池内序号`）。

本轮做法：
- oracle = UNION14 并集池里**过数值硬门**的候选中 BIC 最优者的 `rwp_w`；
  并拆出 `oracle_ok`（`oracle ≤ max(0.8, 2×真实噪声%)`）作为「有效样本」。
- proxy 只取池内**可采纳**候选；池内无可用候选记 `rwp_pool=None`（失败），不回落。
- 记录请求池 `n_pool` 与并集内实际可评 `n_pool_eval` 两列。
- 另外真实跑一遍 `fit_spectrum(models=路由池)`（140 条，7 进程 104.5 s）核对。

UNION14：V-K1/K2/K3-ZARC、V-K1-ZARC-W、V-K1/K2-ZARC-L、P-RW、P-arcRL、P-3arcRL、
P-3branch、P-ads、T16_bmdrt_nested2、N-nested1-Wo、N-nested1-Ws。

## 2. 漏洞检查清单

| # | 漏洞 | 证据/修复 |
|---|---|---|
| 1 | **串联感抗判据被 3 点噪声误触发**：旧 `ind_top ≥ 0.67` 只看最高 3 点 Im>0 占比；高频端 Im≈0，噪声正负号随机 | 140 条里旧规则在**非感抗电路误触发 14 条**（K1 1、RW 1、nested1 3、p03 5、p3branch 3、pads 1）；S131 pads_v0 被带入 -L 候选正是它。v2 改用高频 20% 点（≥4 点）相位中位数 `hf_phase > 8°`：**K1L 10/10、其余 14 电路 0/10**（最小正 46.3° vs 最大负约 0°；余量极大） |
| 2 | 旧评估 `or sel` 回落把不可采纳池记 OK | v2 无可用候选记失败；140 条里暴露 4 条 `no_adm`（S007 K1_v6、S065 arcRL_v4、S072 arc3RL_v1、S114 p40_v3） |
| 3 | 旧 `pool_ok` 把 oracle 本身极差的谱算通过 | 140 条里 18 条 oracle 自身未到噪声底（p39/p3branch 为主；rwp 0.98%–39.2%），单列 `poor_oracle`，召回只在 122 条有效样本上算 |
| 4 | proxy 子集近似 ≠ 真实路由池拟合 | 140 条实测：proxy_ok/actual_ok = 107 TT / 32 FF / 0 TF / **1 FT**；rwp 差 >10% 仅 3 条（S023 K3_v2 1.354→0.4235、S110 p39_v9 39.17→7.999、S112 p40_v1 3.958→2.857）。本模型集上 proxy 基本可信；但保留真实重拟合脚本，不能推广到任意池 |
| 5 | 扩池阈值 (`rwp > max(1.25·noise_est, 0.55)`) 未校核 | 见 §4：43/140 触发，有效覆盖率 0.959；但 `noise_est` 普遍高估 1.2–1.8×，16 条不必要触发、5 条漏触发；且 **state=A 不等于质量达标**（有效样本 A 态 90 条里 8 条未达 oracle，S063 arcRL_v2 A 态 rwp 10.3% vs oracle 0.40%） |
| 6 | 混合池 `auto_L` 盲区（上一轮发现） | v2 在 `hf_phase>8` 时**显式加入** V-K*-L，不依赖 `auto_L` 的 `all(m in VK_NO_L)` 条件；但评估并集 UNION14 没有 V-K3-ZARC-L，生产路由池需补上 K3-L（及 K4-L） |
| 7 | **门禁不对称：V 族 Q 窗口 bounds vs P 族静态 bounds** | 140 条里 V-K1 有 1/10、V-K3 有 7/10 的 oracle 不是 V-K（V-K3 拟合偶被“Q 贴界（对数空间）”等硬门剔），被 P-3arcRL/P-3branch 等超参代理顶替；p40/p3branch/pads 的 oracle 大量是 P 族。说明两件事：① 按 BIC oracle 看名字会误以为「库缺口」，实际多为 1.0–1.3× 的代理；② 生产上若 V 族被门禁而 P 族可过，需确认这是期望行为还是门禁口径不一致 |
| 8 | 新模型 `NEW-2arc-endLR` 池内拟合不稳（上一轮发现） | 见 §5：`_l_init` 只适合串联 L，对 `(L\|R)` 并联支路给出 1e-9（真值 0.0955）；同模型不同 seed 100→0.347%、101→2.548%、103→2.577%；改为 L 初值 = R/ω_mid 后 seed 100/101 均 0.347% 且 <1 s。已写进 `new_models_regress.py` 临时注册（未入生产） |

另：`_register_vk` 的 Q 下界 `tau_lo**0.3/r_max` 理论应为 `tau_lo/r_max`（上一轮记）
本轮未改生产，仍列为边界实验。

## 3. 指纹 v2 规则（`routing_v2.suggest_models`）

- **基座 V**：可见弧 → `V-K1/K2/K3-ZARC`（重叠三弧只有 1–2 个可见峰，峰计数不可靠，
  三弧候选常驻）；无峰 → 仅 K1。
- **Warburg 尾**（log|Z| 斜率 −0.62..−0.15 且相位 −58..−8°，或 Nyquist 尾斜率 0.65–1.45
  且相位 −30..−5°）→ `V-K1-ZARC-W`、`P-RW`。
- **串联感抗** `hf_phase > 8°` → `V-K1/K2-ZARC-L`（生产补 K3-L）。
- **有界 Im>0 回环**：`loop_amp > max(0.02, 3·noise_est/100)` 且（≥2 点或幅 ≥0.05）→
  `P-arcRL`、`P-3arcRL`。
- **低频感抗**：最低 25% 点 Im>0 占比 ≥0.7 且中位幅 > `max(0.01, 2·ne/100)` →
  `P-3branch`、`P-ads`、`P-arcRL`、`P-3arcRL`。
- **阻塞/电容性尾**（相位 <−72° 或斜率 <−0.82）→ `N-nested1-Wo`、`N-nested1-Ws`。
- **多峰且 |Z| 跨数量级** → `T16_bmdrt_nested2`。

## 4. 结果（140 条，真实路由池拟合）

### 4.1 首轮

| 指标 | 全部 140 | 有效 oracle 122 | 说明 |
|---|---|---|---|
| 实际召回（actual_ok） | 0.771 | **0.779** | 池内可采纳且 ≤ max(oracle×1.1, oracle+0.1) |
| proxy 召回 | 0.764 | 0.770 | 与真实拟合一致（1 条 FT） |
| regret 均值 / 中位 / 最大 | 2.07 / 1.00 / 25.7 | 2.18 / 1.00 / 25.7 | 大 regret 集中在 arc3RL/arcRL/p39 |
| 平均候选数（请求 / 并集内可评） | 3.66 / 2.89 | 3.51 / 2.77 | 对照 UNION14 = 14 |
| 平均族数 | **1.35** | 1.32 | 族分布：V 94、P+V 34、NA+V 9、NA+P+V 3（UNION14 覆盖 3 族） |
| 单谱实际耗时 | **4.8 s** | 3.2 s | UNION14 全池 29.5 s/谱（7 进程同机口径），约 6× |
| 状态分布（实际） | A 93 / B 24 / C 23 | — | D=0 |

分电路（实际召回只算有效样本）：

| 电路 | 有效 n | 达标 | 均池 | 均族 | 均耗时 s | 主要漏因 |
|---|---|---|---|---|---|---|
| K1 | 10 | 9 | 3.0 | 1.0 | 5.5 | 1 条 V-K1 被 Q 门剔 → oracle P-3arcRL |
| K2 | 10 | 10 | 3.1 | 1.1 | 4.1 | — |
| K3 | 10 | 9 | 3.1 | 1.1 | 2.1 | 1 条 K3 拟合没找到最优（S023） |
| K1W | 10 | 9 | 4.0 | 1.9 | 2.2 | 1 条弱 W（S032 v1） |
| RW | 10 | 10 | 3.0 | 2.0 | 0.6 | — |
| K1L | 10 | 10 | 5.2 | 1.2 | 2.8 | — |
| arcRL | 10 | 5 | 4.1 | 1.7 | 5.6 | fc>fp 看不见回环，5 条无 loop 标志 |
| arc3RL | 9 | 0 | 3.3 | 1.3 | 2.2 | 三弧+RL 基本无回环；需 P 族 |
| nested1 | 10 | 10 | 3.0 | 1.0 | 1.9 | — |
| p03 | 10 | 9 | 3.4 | 1.2 | 4.3 | 1 条嵌套代理 |
| p39 | 2 | 1 | 4.7 | 1.6 | 18.3 | union14 本身表达不了（8 条 poor oracle） |
| p40 | 8 | 4 | 3.3 | 1.2 | 3.8 | P-ads/P-arcRL 未进池（低频感抗漏 0/10） |
| p3branch | 3 | 1 | 4.6 | 1.4 | 10.6 | 同 p39/p40；低频感抗只触发 4/10 |
| pads | 10 | 8 | 3.4 | 1.2 | 2.8 | W 尾弱时漏（S133 等） |

> 结论：指纹能稳定识别「串联 L / 强回环 / 可辨析的 W 尾 / 阻塞尾」；对弧内 RL（fc>fp）、
> 多支路畸变、弱 W 尾**没有稳定的无拟合特征**（各电路特征分布重叠严重），必须靠拟合后扩池。

### 4.2 二级扩池

| 触发策略 | 触发数/140 | 有效覆盖 | 全量覆盖 | 平均池数 | 多余触发 |
|---|---|---|---|---|---|
| `rwp > max(1.25·ne, 0.55)`（旧阈值，实际） | 43 | 0.959 | 0.964 | 6.80 | 16 |
| `state != 'A'` | 47 | 0.934 | 0.929 | 7.09 | 25 |
| `state ∈ {C,D}` | 23 | 0.893 | 0.879 | 5.26 | 8 |
| **`state != 'A' or rwp > 阈值`** | 57 | **0.975** | **0.979** | 7.86 | 28 |
| `state ∈ {C,D} or rwp > 阈值` | 43 | 0.959 | 0.964 | 6.80 | 16 |

建议扩池条件：`state != 'A'`（四态里 A 之外意味着有等价候选/无采纳/异常）**或**
`rwp > max(1.25·noise_est, 0.55)`；代价是约 41% 光谱多跑一次全并集，但首轮本身只有 4.8 s。
状态 A/B/C 与是否达标（有效样本）：A 90 条 fail 8、B 18 条 fail 5、C 14 条 fail 14 →
**不能只看状态，也要看绝对残差**。

### 4.3 替代方案：首轮直接带 4 个 P 核心模型

用 oracle fits 做的 proxy 对照（尚未真实重拟合）：在 v2 池上对所有光谱常驻
`P-3arcRL/P-arcRL/P-3branch/P-ads`（+4 模型），有效召回 **0.984**、regret 均值 1.00/最大 1.09、
平均池 6.6、族数恒为 V+P(2)。代价是每条谱都要跑 P 族大参数模型（耗时明显高于 4.8 s），
适合「宁可多跑也不愿扩池」的设置；生产可先做「v2 + 扩池」，把这一档作为可选。

## 5. 新模型回归（`new_models_regress.py`）

5 个候选新模型仍只在**进程内临时注册**（P 族），不写生产：
`NEW-arcRL1 R+(Q|(R+L))`、`NEW-2arc-endLR R+(Q|R)+(Q|R)+(L|R)`、
`NEW-arcRL-mix R+(Q|((R|(R+L))+(Q|R)))`、`NEW-2arc-Win R+(Q|(R+W))+(Q|(R+W))`、
`NEW-par2-W R+((C|R)|(C|R))+(C|R)+W`。

### 5.1 已修初值漏洞：`(L|R)` 并联支路的 L 初值

`ls_topo._l_init` 用「高频段 Im>0 处的 median(Im/ω)」估 L——那对**串联 L**成立，
对末端并联 `(L|R)` 则因 R 分流把 L 低估约 4 个数量级（G09 真值 L=0.0955，初值给 1e-9）。
实测同一 G09 谱、同一模型 `NEW-2arc-endLR`、`n_starts=6`：

| 起点 | seed 100 | seed 101 | seed 103 | 备注 |
|---|---|---|---|---|
| 原 init (L≈1e-9) | 0.347% | **2.548%** | **2.577%** | 结果取决于随机起点是否撞进好盆地 |
| 改 init (L=R₃/ω_mid) | 0.347%（0.8 s） | 0.347%（0.9 s） | — | 两个 seed 均稳定到真解，耗时降约 15× |

→ 若新模型入 P 族，注册时应对 `(L|R)` 支路包一层初值（`research/tools/new_models_regress.py`
的 `_register_new` 已演示）；否则池内多起点预算被其余候选摊薄后，会出现“单模型能拟合、
放池里拟合不到”的假缺口。

### 5.2 20 条缺口谱（UNION14+NEW = 19 模型池）

目标 5 条（左：旧缺口探针 V+NA+P(33)；右：UNION14+NEW(19)）：

| 谱 | 旧 chosen / state / rwp | 新 chosen / state / rwp |
|---|---|---|
| G04 P44a | N-nested2-Qb A 0.4811 | **NEW-par2-W A 0.4319** |
| G08 P25 | P-4branch **C 2.0642** | **NEW-arcRL1 A 0.3999** |
| G09 P41 | P-arcRL A 2.2867 | **NEW-arcRL-mix B 0.3698**（`NEW-2arc-endLR` 现也到 0.3734，初值修复生效） |
| G10 P45a | V-K3-ZARC-W A 0.6308 | P-3arcRL A 0.6322（NEW 中最好 0.8863，仍未纠正；best 仍被 SE 门剔） |
| G11 P45d | N-nested2-Qb A 0.6609 | **NEW-2arc-Win A 0.4101** |

20 条中与旧 33 池相比 11 条 chosen 变化；除 4 条目标改善外，G07 p40 0.3861→0.3764（A）、
G18/G20 同 rwp 换 NEW-arcRL-mix 为 A/B、G01/G15 在噪声底换代理。**G06 p39 变差
（T17 0.4486 A → NEW-arcRL1 C 6.4133）是评估池差异造成的**：UNION14 里没有 T17，
而旧 33 池的 chosen 正是 T17；不是新模型把结果带坏，但说明「跨不同候选宇宙比较
chosen」会被 universe 差异混淆（同 §2 漏洞 4/7）。

### 5.3 真实谱子集 A/B（11 条 × 2 池）

因 33/38 模型池在真实谱上单条达 ~80 s，本轮取 11 条子集：
13 条 MoO3 中的 6 条 OER(0.8–1.3V) + 2 条环氧化(0.7V,1V) + 2EMC1-1 三条电流(5/50/100 mA)，
在同一加载口径下对比「V 核心 5 + P 族 7 = 12 模型」vs「+NEW 5 = 17 模型」
（`new_models_real_subset.json`）。结果 6/11 条 changed，且 rwp 全部**持平或下降**、
无一条变差：

| 真实谱 | old chosen / state / rwp | new chosen / state / rwp |
|---|---|---|
| MoO3-OER-0.8V | V-K1-ZARC C 3.2422 | NEW-arcRL-mix **A 1.018** |
| MoO3-OER-0.9V | P-ads C 1.4598 | NEW-2arc-endLR C 1.2007 |
| MoO3-OER-1.1V | P-3arcRL A 0.4246 | P-3arcRL A 0.3925 |
| MoO3-OER-1.2V | V-K2-ZARC B 1.3316 | P-3branch B 1.2486 |
| MoO3-OER-1.3V | P-4branch C 9.1996 | NEW-par2-W C 3.917 |
| MoO3-环氧化-0.7V | P-4branch C 18.3845 | NEW-par2-W C 4.1047 |

其余 5 条（OER-1.0V、环氧化-1V、2EMC 三条）chosen/state/rwp 逐位不变。
**解读需谨慎**：该 A/B 的旧池只是 12 个核心模型，不是生产全池；真实谱被 NEW 模型选中
（甚至 rwp 从 18%→4%）说明这些拓扑对 MoO3 真实谱也可能有用，但**不等于机理成立**
（同 P 族既定口径：选中只代表数据可由该拓扑描述）；上线前仍应在 V+NA+P(33) / ALL(69)
全池与完整 24 条真实谱上复验。

### 5.4 101 基线与 24 条真实谱的复现障碍（记录）

旧 101 基准的加载脚本 `bench_run.py`（原在 `C:/Users/chiyu/AppData/Local/Temp` 与
`D:/bmdrt_fit/panel`）已不在工作区；`D:/bmdrt_fit/reports/benchmark_manifest.json` 里：
合成 68 条的 CSV 仍在，但 literature 9 条由旧 `lit_lib/fit_engine` 参数现场生成、
real 24 条对应的旧 `ls_fit/workspace/state.json` 目前只剩 15 条（差 9 条 2EMC/clean）。
因此「5 新模型 × 101 基线」无法原样重跑；本轮用 140 合成 + 20 缺口 + 11 真实子集替代，
完整 101/24 回归需要找回原 loader/state 或在交付后重采一份锁定集。

## 6. 结论与下一步

1. **v2 指纹路由可行但只适合做「首轮短名单 + 扩池兜底」**：平均 3.66 模型 / 1.35 族、
   单谱 4.8 s（UNION14 为 29.5 s），有效样本首轮 0.779；配 `state!=A 或 残差` 扩池后
   有效覆盖 0.975。省族数的收益主要来自「纯 V 池覆盖 94/140（67%）」。
2. **旧漏洞已逐项量化**：3 点 L 判据误报（14 条）、`or sel` 假 OK、oracle 差样本、
   proxy vs 实际、扩池阈值、A 态≠质量、门禁不对称、新模型并联 L 初值。
3. **局限**：本轮规则/阈值是在同一 140 条上调整的（非独立留出）；UNION14 是 14 个手选
   模型，18/140 条 oracle 自身不达标且 V/P 门禁不对称。上线前需要：
   - 用 33/69 生产池（或加 NEW 的 38 池）重做 oracle，并在锁定留出集（新采样电路/参数）复验；
   - 在面板接路由时显式带 `-L`（含 K3/K4）、记录扩池次数到 `reason`，不改 `decide` 阈值；
   - 评估把 5 个新模型正式补入 P 族的回归（见 §5 与 `NEW_MODELS_AB` 后续）；
   - 单独评估 `_register_vk` Q 下界与 V/P 门禁口径。

## 复现

```bat
python research\tools\oracle_fit_all.py --workers 7
python research\tools\routing_v2.py --features --eval
python research\tools\route_fit_verify.py --workers 7
python research\tools\routing_v2_audit.py
```

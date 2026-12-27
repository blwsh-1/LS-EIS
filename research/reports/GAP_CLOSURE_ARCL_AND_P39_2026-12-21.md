# 缺口闭合：P 弧内 L 的结构化起点 + P39 弧内 L∥R 模型（2026-12-21）

本轮针对 AUTO 路由剩余两个真实缺口：① arc3RL/arcRL 这类**弧内感性支路**即便
进到候选池，P-arcRL/P-3arcRL 拟合也随池内 seed 抖动、大量落到坏盆地；
② PPT P39 电路 `R+(Q|(R+(L|R)))` 库内无同构模型，140 条合成集 p39 的 10 条里
8 条 oracle 只有 11%–39% 的 V-K1-RC 顶替。两者均已修/补，并逐项核了漏洞。

## 1. 根因：弧内 L 的初值与起点顺序（漏洞）

`P-3arcRL R+(Q|R)+(Q|R)+(Q|(R+L))`、`P-arcRL R+(Q|R)+(Q|(R+L))` 的 L 位于
`(Q|(R+L))` 支路内：`_l_init` 按高频 Im Z/ω 估串联 L，被同节点 Q 分流后
初值落到 ~1e-9；`fit_one` 的随机扰动 `base*exp(σ)` 仍从 ~0 出发，8 个起点
里能否逃出坏盆地完全看 seed（oracle 的池内 seed 与生产 38 池 seed 不同 ⇒
同一 140 条合成谱上 `arc3RL` oracle 10 条可选 0.39–0.86%，AUTO 实际 0/9 达标）。
实测（S079_arc3RL_v8，真值 L=0.0368 H）：
- 旧路径 P-3arcRL 单模型：seed100/131 → 0.907–0.908%，seed120 → 0.389%；
- 早停：4 个起点时就因 rwp<3% 判「已找到」提前停（S080 关早停 1.967→0.361%）；
- DRT 峰表本身很准（S079 峰 R/τ 对真弧误差 ~10–40%），但按 τ **升序**
  赋给 R1..R3 时把 L 挂到了慢弧，12 个 DRT 起点全落 0.91% 坏盆地。

### 修复（`fit_decide._drt_p_layout` / `_drt_p0_p` + `fit_pipeline` 接入）

1. 只匹配布局 `[Rs, Q1,n1,R1, …, QK,nK,RK, L1]`（P-arcRL / P-3arcRL /
   P-arcRL1；P-arcLpar 的 L 在中间不匹配，走 `_l_init_par`），不碰 V/N/X 族；
2. DRT 峰按 R 取前 K、不足用中频占位弧；按 **τ 降序**赋给弧 1..K（L 所在
   弧放最后，即最高频弧）；
3. 沿 L 给 4 个对数尺度起点 `1e-3 / 1e-2 / 5e-2 / 0.2 H`（n 初值 0.85 交给优化器）；
4. `fit_spectrum` 仅在池内含 V-K* 或该布局模型时算一次 DRT 峰；起点预算：
   结构化起点不享受「有初值就减 4」，给满 `_auto_starts`（前 4 个一致时早停
   照常生效，不一致时还有 base/随机兜底），避免结构化假设失效时连兜底都没了。

### 修复效果（20 条 arcRL/arc3RL 谱，单模型）

| 谱 | 修复前（生产 38 池 seed） | 修复后单模型 |
|---|---|---|
| S079 arc3RL_v8 | V-K3-ZARC-W 1.019%（oracle 0.430） | **P-3arcRL 0.430% A**（2.3 s） |
| S073 arc3RL_v2 | 0.61%（seed 坏盆地 0.541） | **0.428% A**（0.3 s） |
| S080 arc3RL_v9 | proxy 0.43（真拟合 1.967） | **0.361%** |
| S062 arcRL_v1 | — | **0.410% A**（DRT 仅 1 峰→占位弧后） |
| S064 arcRL_v3 | — | **1.112%**（与真值初始化一致） |

## 2. 补模型：P39 弧内并联 L∥R（`P-arcLpar`）

- 入库 `app/panel/lit_lib.py`：`('P-arcLpar', 'R+(Q|(R+(L|R)))', '弧内并联 L∥R：单弧 + 支路内 L∥R', 'PPT 第39页 / 缺口 P39')`
  → P 族 12→13、ALL 74→75、`/api/models` 108→109（AUTO 伪模型仍在）；
  `_l_init_par` 自动覆盖其 `(L|R)` 初值。
- 单模型在 p39 合成谱 **10/10 到噪声底**（0.37–0.87% vs 噪声 0.3–0.6%，
  L 真值恢复 0.1–3%，每条约 0.1 s）。
- 生产 AUTO 在 p39 全部 10 条上：**10/10 噪声底**（chosen P-arcLpar 7 条、
  T17 3 条等价 B 态；A3/B7/C0），均耗时 94.9 s（p39 首轮 3 个 V 候选无回环
  指纹 → 10/10 扩池 39 模型，属困难谱极端档）。对比修复前 8/10 条只能拿
  11–39% 的 V-K1-RC 顶替。
- PPT 转写覆盖率：`check_circuit_bank --write` 后 **31/47**（原 30/47）；
  剩余 16 条缺口（P40/P06/P19/P28×3/P33/P44b/P48C/P48D/P50e/P51g/P18b/P32/
  P39?已补/P17 教学示意）在 20 条缺口探针中多数已到噪声底（结构代理），暂不盲补。

## 3. 回归结果（生产 `fit_spectrum(models=['AUTO'])`）

- **20 条缺口谱**（`route_auto_gaps20.json`，重跑）：20/20 不劣于旧 33 池基线
  （G08 2.064→0.400、G09 2.287→0.370、G10 0.631→0.383、G11 0.661→0.410、
  G04 0.481→0.432），扩池 13/20，均耗时 **60.5 s**（上一版 64.4 s，结构化起点
  让 P 模型更快收敛）。
- **合成分层子集 47 条**（每 3 取 1，`route_auto_synth140_every3.json`，重跑）：
  有效样本召回 **0.976**（上一版 0.952；v2 首轮 0.779），全量 0.979，
  regret 均值 1.17/中位 1.00，状态 A30/B16/C1，首轮 3.79 模型/1.40 族，
  未扩池 20 条均 4.7 s、扩池 27 条均 83.3 s、总均 **49.9 s**（上一版 52.4 s）；
  **arc3RL 3/3 达标**（上一版 0/3）；唯一有效漏例是 S103_p39_v2（p39 缺口），
  已由 §2 的 `P-arcLpar` 闭合（p39 10/10）。
- 注：47 条子集的 JSON 生成于 `P-arcLpar` 入库前；p39 的 3 条在子集里已计为
  proxy 失效（oracle 差样本），其生产结果以 `route_auto_synth140_p39.json` 为准。

## 4. 漏洞检查（本轮新查）

1. **拟合对池内 seed 敏感**：`fit_one` 对非 V 模型 `seed=100+池内序号`，P 模型
   坐标随池组成改变；同一模型在同一谱上可差 2–5×。结构化起点让 P 弧内 RL
   在 4 个固定初值上就收敛，不再依赖撞种子（剩余 base/随机起点只在结构化
   起点不一致时才跑）。
2. **早停锁死坏盆地**：`EARLY_STOP_RWP=3%` 对 P 族 0.5–1% 的坏盆地不设防；
   未改全局早停（会影响 V 族基线/快照），而是用「多结构化起点 + 保留兜底
   随机起点」绕开；P-3branch 的同类起点未加，见下。
3. **p3branch 的「缺口」不是模型缺失而是门禁**：P-3branch 在 p3branch 谱上
   拟合 rwp 0.38–0.90%（接近噪声），但参数强相关（R1↔R2 ρ=0.996–0.9996）
   → rel_se 62–1198% 被 SE 硬门剔除 → `chosen=None`、state C、winner=P-3branch；
   评估里 oracle 因无可用候选回落到 11–39% 的 V-K1-RC，再被 `oracle_ok`
   判成 poor oracle 排除。这是**可辨识性与门禁口径问题**（不计入本轮改动，
   需单独评审：是保持「不可辨识参数不可采纳」还是允许 C 态显示 winner 并
   在报告里明确参数不可引用）。
4. `_drt_p0_p` 只认严格布局；对 V-K*（R,Q,n 顺序）、其它 P 模型（多支路/
   非 Q,n,R 顺序）返回 None，不影响既有路径；`P-arcLpar` 布局不匹配 → 走
   原 `_l_init_par` + 随机起点，实测 0.1 s 到噪声底。
5. 新增 `P-arcLpar` 后扩池池 38→39 模型；全池/评测耗时只增 P39 模型一条，
   对非 p39 谱影响可忽略（G06_p39 仍是 p39 那类）。

## 5. 测试与快照

- `tests/test_route.py` 增 2 项：
  `test_p_arc_l_drt_structured_starts`（布局识别 + S079 同款合成谱 0.63 s 到
  rwp<1%、n_struct≥4）、`test_p39_parallel_l_model`（P-arcLpar 入库与单模型
  到噪声底）；`tests/run_all.py --api`：**52 通过 0 失败**。
- `node tests/e2e_ui.js`：**PASSED**。
- `tests/snapshot_20261221.json` 已刷新（与上一版差异仅 P 12→13、ALL 74→75、
  `/api/models` 108→109；其余 42 项逐位一致）。

## 6. 复现

```bat
python tests\run_all.py --api
node tests\e2e_ui.js
python research\tools\route_prod_eval.py --gaps --workers 7
python research\tools\route_prod_eval.py --synth --every 3 --workers 7
python research\tools\route_prod_eval.py --synth --circuit p39 --workers 7
python research\tools\check_circuit_bank.py --write
```

## 7. 遗留

- `p3branch` 门禁/可辨识性口径（见 §4.3）：P-3branch rwp 到噪声底但
  R1/R2 强相关；是否要给该类拓扑加参数约束/更稳初值，或调整「C 态 winner
  展示」口径，需单独立项并回归 45+ 测试与真实谱。
- 硬谱扩池仍偏慢（两遍拟合；p39 均 95 s），后续可把首轮结果并入扩池续跑。
- 其余 PPT 缺口（P40/P06/P28/P48/P50/P51 等）多为结构代理，未盲补；若后续
  出现残差显著劣化再按本轮流程验证补模型。
- `_register_vk` Q 下界实验、24 条真实谱全池 vs AUTO、101 基线重采、交付包刷新。

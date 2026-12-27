# X-QSER 正式接入 AUTO 二档池 + 合成谱 V 族/AUTO 命中率对照

- 日期：2026-12-27
- 范围：`X-QSER-K1-ZARC-W` / `X-QSER-K2-ZARC-W` 正式进入默认 AUTO 池（batch2）
- 验证：133 单测通过；205 条全量快照；AUTO_REAL 45 复核；synth140 V-only 对照

## 1. 代码接入

| 文件 | 改动 |
|---|---|
| `app/panel/fit_route.py` | 新增 `X_POOL_MODELS = ('X-QSER-K1-ZARC-W','X-QSER-K2-ZARC-W')`；`escalation_batches` 的 `b2_core` 加入这两条（**只进 batch2**，不进批一早停窗口；pool 20→22，S066 类首轮+全池 23→25） |
| `app/panel/fit_pipeline.py` | `seed_basis` 编号：先按**不含 X** 的池给 V/P/N/T 编号（与接入前逐位相同），X 再按含 X 的完整池位置取 seed（与 P0 shadow 口径一致）→ 既有模型 seed 不漂移 |
| `app/panel/fit_auto_real.py` | 池内已有 X 时 `run_qser_w_shadow` 直接停用（`shadow_merged_into_pool=True`，不重复拟合）；AUTO_REAL 主判决直接含 X |
| `tests/test_route.py` | 池/批二计数与 `unrun_models` 基线更新（b2 3→5，含 X 两条） |
| `tests/test_x_state_guard.py` | 新增 2 项：X 只在 batch2；含/不含 X 同 `seed_basis` 下既有模型 rwp 逐位一致 |

`python tests/run_all.py`：**133 通过，0 失败**（132.9s，含并发时测得）。
回滚：`BMDRT_ROUTE_P9=0` 的旧池路径不含 X（保持旧行为），X 为 P9 后正式行为。

## 2. 205 条全量回归（AUTO，`x_integrated_eval.json` vs `track2_eval.json`）

数据：`research/synth_bank/x_integrated_eval.json` / `x_integrated_diff.json`
（205 条 0 error、墙钟 1071s）。

- **chosen 改变 4 条**（全部 MoO3 实谱，与 P0 shadow 确认一致）：

| 谱 | 旧 | 新 | Rwp% | ΔBIC |
|---|---|---|---|---|
| MoO3-OER-0.7V | V-K1-ZARC-W C | X-QSER-K2-ZARC-W C | 2.974→2.016 | −80.4 |
| MoO3-环氧化-0.7V | T15_bmdrt_adr C | X-QSER-K1-ZARC-W C | 5.103→4.392 | −41.4 |
| MoO3-环氧化-0.8V | V-K1-ZARC-W C | X-QSER-K1-ZARC-W C | 2.120→1.947 | −20.8 |
| MoO3-环氧化-1V | P-arcLpar C | X-QSER-K1-ZARC-W B | 3.348→3.295 | −8.6 |

- **state 改变 2 条**：MoO3-环氧化-1V C→B（X 封顶：采纳裕量 1.49×>1.4、n1=1.0000+CI 越界）；
  S116_p40_v5 A→B（chosen 仍 P-arcRL，X 在等价带内 ΔBIC=4.12）。
- **其余 201 条 chosen/state 不变**，未变行 Rwp 逐位一致（`same_rwp_max_abs_diff=0.0`）；
  admissible 变化 51 条**全部为新增 X**，无移除（seed 稳定）；
  X 共在 4 条当选（3 条 C、1 条 B），无 C→A/新增 A；C/D 无退化。
- 早停样本仍早停（X 在批二不跑），`unrun_models` 多出 X 两条属如实声明边界。

## 3. AUTO_REAL 45 复核

- 新结果存档 `research/synth_bank/auto_real_gate_recheck_xint_20261227.json`；
  tracked 基线 `auto_real_gate_recheck.json` 已恢复旧档（sha 59c613…）。
- 与接入前 AUTO_REAL（`auto_real_gate_recheck_track2_20261227.json`）比：
  chosen/state 仅 4 条 MoO3 变化（同上 4 条，epox-1V C→B，其余 3 条仍 C）；
- AUTO vs AUTO_REAL 在 real45 上 chosen/state 差异 **0**；AUTO_REAL 影子通道已停用（X 在主池内）。

## 4. 合成 140 条：V 族 vs AUTO 命中率

定义（`research/tools/synth140_hit_metrics.py`，oracle 取 `routing_eval_140_v2.json` UNION14）：
- **strict 拓扑**：chosen ∈ 真值电路的库内同拓扑/等价类（p40 库内无对应，可命中上限 130/140）；
- **oracle 容差**：chosen `rwp_w ≤ max(1.1×oracle, oracle+0.1)`；valid = oracle_ok（122 条）；
- **family**：chosen 与真值同族（V/N/P，T16→N、T17→P）；**state** A/B/C/D。
- V 族运行：`models=['V']`（默认 18 模型，auto_L 按需补 -L，含 ZARC→RC 降维），
  数据 `v_family_synth140_eval.json`（140 条 0 error，墙钟 538s）；AUTO 为接入 X 后的
  `x_integrated_eval.json`（synth140 段）。

| 指标（140 条） | V 族-only | AUTO（含 X） |
|---|---|---|
| strict 拓扑命中 | **44/140（31.4%）** | **85/140（60.7%）** |
| strict（可命中 130 条中） | 44/130（33.8%） | 85/130（65.4%） |
| 真值 V（K1/K2/K3/K1W/K1L，50 条）strict | **44/50（88.0%）** | **46/50（92.0%）** |
| 真值 N（nested1/p03，20 条）strict | 0/20 | 1/20 |
| 真值 P（70 条；p40 10 条不可命中）strict | 0/70 | 38/70 |
| oracle 容差（有 rwp 的 139 条） | 98/139（70.5%） | **139/140（99.3%）** |
| oracle 容差（valid 122 条） | 83/121（68.6%） | **121/122（99.2%）** |
| 同族（V/N/P） | 50/140（35.7%） | 111/140（79.3%） |
| 状态 A / B / C / D | 39 / 89 / 12 / 0 | **98 / 42 / 0 / 0** |

真值分族（oracle 容差）：V 族 V 50/50、N 19/20、P 29/70；
AUTO V 50/50、N 20/20、P 69/70（唯一未达 S117_p40_v6，0.9888% vs oracle 0.8455%）。

逐电路 strict（V 族 → AUTO）：K1 10→10、K2 9→10、K3 5→6、K1W 10→10、K1L 10→10、
RW 0→10、arcRL 0→9、arc3RL 0→8、nested1 0→0、p03 0→1、p39 0→10、p3branch 0→1、
pads 0→0、p40 0→0。

### 解读

1. **V 族单独跑只解决 V 真值**：5 个 V 电路 strict 44/50（K2/K3 各丢 1/5 条，被
   V-K1-Ws / V-K2 代理）；对 N/P 真值 strict=0（V 没有嵌套/W 纯扩散/L 支路），
   但 oracle 容差仍能到 70.5%（很多 N/P 谱被 V 以低 Rwp 近似）。
2. **AUTO 的主要增益来自 P/N 层**：P 真值 oracle 容差 29→69/70、N 19→20/20；
   V 真值 strict 44→46（多修 K2 1 条、K3 1 条）。AUTO 仍有 55 条 strict 未命中，
   其中 45 条在 oracle 容差内（等价/替代/弱可辨识），10 条是 p40（库内无对应拓扑）。
3. **X 接入不改变 synth140 命中率**（strict 85/140、oracle 容差 139/140 不变；
   仅 S116 A→B），增益集中在 4 条 MoO3 实谱；现阶段不应期待 X 提高合成基准分数。
4. 仍不可区分/弱项：K3 4 条（嵌套代理/简化）、nested1 0/10、p3branch 1/10（被
   P-arcLpar 等价替代）、pads 0/10；p40 10 条纯库缺口。

## 5. 产物

- 代码：`fit_route.py`、`fit_pipeline.py`、`fit_auto_real.py`、`tests/test_route.py`、`tests/test_x_state_guard.py`
- 数据：`x_integrated_eval.json`、`x_integrated_diff.json`、`v_family_synth140_eval.json`、
  `auto_real_gate_recheck_xint_20261227.json`
- 工具：`research/tools/v_family_synth140_eval.py`、`synth140_hit_metrics.py`

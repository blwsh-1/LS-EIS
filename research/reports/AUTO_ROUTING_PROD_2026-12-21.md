# 指纹路由接入生产（AUTO 族）+ 漏洞修复与回归（2026-12-21）

本轮把前两轮离线验证的「指纹 → 候选短名单 → 拟合证据裁决 → 证据不足扩池」
正式接入面板与 `fit_spectrum`，并修掉上一轮审计确认的 2 个生产漏洞、补入 5 个
P 族缺口模型。**真实 `data/` 未动**；模型库/判决阈值未改。

## 1. 生产改动清单

| 文件 | 改动 |
|---|---|
| `app/panel/fit_route.py`（新） | 指纹特征（无量纲：高频 20% 点相位、有界 Im>0 回环带、低频 Im>0 占比/幅值、Warburg 尾斜率/相位/Nyquist 斜率、−Im 峰数、\|Z\| 动态范围）+ 规则候选 + `need_escalate` + `fit_spectrum_auto`（首轮短名单 → 必要时扩池一次，路由过程写 `dec['route']` 与 `reason`） |
| `app/panel/fit_pipeline.py` | ① `fit_spectrum` 入口识别 `'AUTO'` 令牌转 `fit_spectrum_auto`；② **修混合池 `auto_L` 盲区**：旧 `all(m in VK_NO_L for m in base)` 只在清一色 V-K* 时触发，勾了 P/NA/ALL 或路由混合短名单后 `detect_L` 永不运行；改为「池内只要有 V-K* 无 L 成员且没有任何带 L 模型」即允许补 |
| `app/ls_topo.py` | **修 `(L\|R)` 并联支路 L 初值**：原 `_l_init` 按高频 Im/ω 估串联 L，对 L∥R（R 分流）低估约 4 个数量级；`assign_params.walk` 改为带父节点上下文，直接并联节点含兄弟 `R` 时走 `_l_init_par`（L≈R/ω_mid，R≈ptp(Re Z)/2） |
| `app/panel/lit_lib.py` | P_CONFIGS 补入 5 个缺口拓扑：`P-arcRL1 R+(Q\|(R+L))`、`P-2arc-LR R+(Q\|R)+(Q\|R)+(L\|R)`、`P-arcRL-mix R+(Q\|((R\|(R+L))+(Q\|R)))`、`P-2arc-Win R+(Q\|(R+W))+(Q\|(R+W))`、`P-par2-W R+((C\|R)\|(C\|R))+(C\|R)+W`；P 族 7→12，ALL 69→74 |
| `app/panel/fit_models.py` | `FAMILY_MODELS['AUTO']=['AUTO']`、`FAMILY_VISIBLE`/`FAMILY_LABELS` 增 AUTO、`unsampled_families(['AUTO'])→['X']`（路由不采 X） |
| `app/panel/panel_routes.py` | `/api/models` 增 AUTO 伪模型项（让前端可勾选）；`models` 响应 102→108 项 |
| `app/panel/panel_fitjob.py` | 结果落盘带 `route`（首轮候选、flags、扩池原因、esc_pool_n）；`reason` 记录路由过程 |
| `app/panel/panel.js` | 族勾选增「指纹路由」AUTO 选项与说明；P 族计数 7→12、ALL 69→74；模型 tag 增 `[自动]` |
| `app/panel/export_data.py` | `REPORT_NOTES` 增第 6 条（指纹路由口径：只决定候选、不改判决阈值、X 不参与、扩池写进 reason/route） |
| `tests/test_route.py`（新） | 8 项：串联 L 特征（正/负）、Warburg 尾、回环带、扩池策略、AUTO 冒烟（真实拟合）、强制扩池分支、混合池 `auto_L` 补 -L、并联 L 初值拓扑感知 |
| `README.md` | 功能与目录同步（P 12 个、AUTO 指纹路由、`fit_route.py`） |

用法：面板族勾选里勾「指纹路由」；脚本 `fit_spectrum(..., models=['AUTO'])`。
路由只决定候选，最终 `chosen`/四态/门禁仍由 `decide` 原逻辑裁决。

## 2. 漏洞修复验证

1. **并联 L 初值**（G09/P41 谱 `R+(Q|R)+(Q|R)+(L|R)`，真值 L=0.0955 H）：
   - 修复前 init 给 `1e-9`，同模型不同 seed：0.347% / 2.548% / 2.577%；
   - 修复后 init `0.1746`（=R₃_init/ω_mid），seed 100/101/103 全为 **0.3468%**，
     单模型 0.4–1.5 s；P-2arc-LR 入生产池后 G09 由 2.2867% → **0.3698%**。
2. **混合池 `auto_L` 盲区**：`models=['V-K1-ZARC','P-RW']` 对含串联 L 的谱
   `auto_L=True` 且自动补出 `V-K1-ZARC-L` 并选中（0.98%），修前永远不补。
3. **扩池阈值校准**（140 条审计数据重算）：
   - 原 `max(1.25·noise_est, 0.55)`：触发 52/140、有效覆盖 0.975；
   - 二阶差分噪声估计对合成谱中位高估 **1.61×**（真 0.3%/1% → 估 0.5%/1.6%）；
     改为 `max(0.95·noise_est, 0.5)` 且**只按 C/D 或 Rwp 超阈值**触发：
     审计触发 78/140、有效覆盖 **0.992**；
   - 曾试过「B 态且 Rwp>0.7×阈值」附加规则，floor=0.5 时 0.7×阈值=0.35% 会把
     K1 噪声底谱（0.35%）拉去跑全池（0.3 s→53 s），已删除；删除后缺口 14→13、
     合成子集 29→27 次扩池，命中结果不变。

## 3. AUTO 路由生产评估（`research/tools/route_prod_eval.py`）

### 3.1 20 条缺口谱（对比旧 33 池基线 `gap_probe_20261220.json`）

结果文件 `research/synth_bank/route_auto_gaps20.json`。**20/20 不劣于旧基线**
（4 条改善为结构修正 + 1 条 G10 由 0.631 降到 0.383）：

| 谱 | 旧 33 池 chosen / state / Rwp% | AUTO chosen / state / Rwp% |
|---|---|---|
| G08 P25 | P-4branch C 2.0642 | **P-3branch A 0.3999** |
| G09 P41 | P-arcRL A 2.2867 | **P-arcRL-mix B 0.3698**（新模型+初值修复） |
| G10 P45a | V-K3-ZARC-W A 0.6308 | **T17 A 0.3831** |
| G11 P45d | N-nested2-Qb A 0.6609 | **P-2arc-Win A 0.4101**（新模型） |
| G04 P44a | N-nested2-Qb A 0.4811 | **P-par2-W A 0.4319**（新模型） |

其余 15 条 chosen 相同或等价；G15/G14 在阈值校准前曾略退化（0.73/0.60 vs
0.47/0.40），校准后已回到 N-nested2-R 0.4712 / P-3branch 0.4004。
扩池 13/20，平均耗时约 **64 s/谱**（旧 33 池基线 37 s/谱：路由在困难谱上跑
「首轮+38 池」两遍，且 5 个新 P 模型参数多、无 DRT 起跑，偏慢）。

### 3.2 合成谱分层子集（每 3 条取 1，47 条 ×14 电路）

结果文件 `research/synth_bank/route_auto_synth140_every3.json`；oracle 用
`routing_eval_140_v2.json` 的 UNION14 oracle（`oracle_ok` 有效样本 42/47）。

| 指标 | 数值 |
|---|---|
| 有效样本召回（rwp ≤ max(oracle×1.1, oracle+0.1)） | **0.952**（对比 v2 首轮 0.779） |
| 全量召回 | 0.957 |
| regret（有效样本）均值 / 中位 / 最大 | 1.04 / 1.00 / 2.37 |
| 首轮平均候选 / 平均族数 | 3.79 / **1.40**（V 27、P 15、NA 5 为最终 chosen 族分布） |
| 状态分布 | A 31 / B 16 / C 0 / D 0 |
| 扩池触发 | 27/47（57%），平均总耗时 52.4 s；未扩池 18 条均值 4.5 s，扩池均值 92 s |

> 注：该子集评估跑在「B 态附加规则」版本上；删去该规则后只少 2 次扩池
> （S001/S100，chosen/rwp 完全不变），召回不变，均值耗时 58.5→约 52.4 s。
> 分电路：K1/K2/K3/K1L/K1W/RW/arcRL/nested1/p03/p40/p3branch/pads 有效样本全达；
> 2 条漏例都在 **arc3RL**（首轮/扩池后仍由 V-K3-ZARC-W、P-arcRL 以 0.61–1.02%
> 顶替 oracle P-3arcRL 0.43–0.47%，属弱回环 + 微弱选，待后续）。

### 3.3 耗时与「少跑族」的真实收益

- 未触发扩池的谱（本子集约 43%，含 K1L/K2 等）：单谱 3–7 s，只跑 V 单族；
- 触发扩池的谱（困难谱）：等价于 V+NA+P 全池重拟，平均 92 s/谱，比手动全池多
  一遍首轮（约 5–20 s）。**结论：AUTO 省的是人工选族与简单谱的族数/耗时，
  不是困难谱的总时间。**

## 4. 漏洞检查记录（本轮新查）

1. **`library_duplicates.json` 的 9 组「重复」需分级**：其中 5 组是旧模板
   （T03–T06/M1/M3/M4/T13），已不在 ALL/MIX；T02_RC 也不在 ALL/MIX。真正
   同拓扑共存的只有 ALL 里 2 组：`N-nested1-W ≈ X-RSER-K1-ZARC-W`、
   `N-nested1-Wo ≈ X-RSER-K1-ZARC-Wo`（V+NA+P 不含 X，不受影响）。其余
   T17⊃V-K1-ZARC、T16⊃N-nested2-R 是**超集可退化**关系（T17/T16 多一个
   R∥L 支路，τ→∞/R→0 时退化），不是重复；本轮不改池。
2. **`_detect_L` 回退（Lin-KK 的 2% 判据）在 140 条上对非感抗谱误触发 15/140**
   （K1 1、K3 1、K1W 2、RW 2、arcRL 2、arc3RL 2、p39 2、p40 3、p3branch 1、
   pads 1；K1L 10/10 由「最高 3 点 Im>0 过半」命中，其 Lrel 中位 1.0，非 L
   谱最大 0.10）。当前后果只是多补几个 `V-K*-L` 候选（BIC 裁决），未改判决；
   是否把回退阈值从 2% 提到更高需真实弱感抗谱验证，**暂不改**。
3. **扩池池 = V+NA+P 38 模型** 含 T17 与 V-K1-ZARC 超集共存、5 个新 P 重模型，
   是困难谱耗时上升的主因；属「宁可多跑不漏」的既定取舍。
4. **`_register_vk` Q 下界 `tau_lo**0.3/r_max`** 仍待边界实验（未改生产）。

## 5. 测试与快照

- `tests/run_all.py --api`：**50 通过 0 失败**（含新增 `test_route.py` 8 项；
  `test_result_state`、`test_rs_gate`、`test_state_safety` 等全过）。
- `node tests/e2e_ui.js`：**PASSED**（含结果四态徽标检查）。
- `tests/snapshot_api.py`：新快照 `tests/snapshot_20261221.json` 与旧
  `snapshot_20261220_v2.json` 的差异**只有 2 处预期变更**：
  `.models.body.families` 7→8（新增 AUTO）、`.models.body.models` 102→108
  （+5 新 P + AUTO 伪模型）；其余 42 项逐位一致。

## 6. 复现

```bat
python tests\run_all.py --api
node tests\e2e_ui.js
python research\tools\route_prod_eval.py --gaps --workers 7
python research\tools\route_prod_eval.py --synth --every 3 --workers 7
python tests\snapshot_api.py --out tests\snapshot_20261221.json
```

## 7. 遗留 / 下一步

- 扩池耗时治理：两遍拟合可改为「首轮结果并入 38 池再补跑缺的模型」（需
  把 fit_spectrum 候选循环拆成可续跑，且保证 seed/剪枝语义不漂移）。
- 弱回环 arc3RL/arcRL（fc>fp 无回环指纹）仍无稳健无拟合特征，靠扩池后
  P-3arcRL 仍输给代理 0.61–1.02%；可研究 Im<0 共振/相位峰特征或调整候选。
- 真实 24 条全池 vs AUTO 复验、101 基线重采、`_register_vk` Q 下界实验。
- 交付包刷新：附件 2 测试清单仍 34 项（现 50 项含 API/路由）；项目书待填项。

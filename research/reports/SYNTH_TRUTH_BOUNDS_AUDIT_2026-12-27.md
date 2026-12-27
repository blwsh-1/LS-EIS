# Track 0：合成谱真值-边界可行性审计（synth_140）

- 日期：2026-12-27
- 范围：`research/synth_bank/synth_140_20261220.jsonl`（14 电路 × 10 = 140 条，冻结不改）
- 脚本：`research/tools/synth_truth_bounds_audit.py`
- 输出：`research/synth_bank/synth_truth_bounds_audit.json`
- 路由基线：`research/synth_bank/route_auto_synth140_p9.json`（当前 AUTO 口径复核一致）

## 1. 做什么

把每条谱的**真值参数**逐项对照其对应库模型的**实际 bounds**（`fit_models.MODELS`
在给定 f/z 下的 `bounds(w, z)`），同时评估两种 Q 下界口径：

- `old`（生产现行）：`Q_lo = tau_lo**0.3 / r_max`（`_register_vk._bounds`）；
- `new`（Track 1 待改）：`Q_lo = tau_lo / r_max`（n=1 端最小包络，与 RC 同口径）。

判定口径与 `fit_decide` 一致：参数越界记 `out`；Q 在 log 区间中位置 `<2%`
或 `>98%` 记 `q_near`（对应 `q_bound=True` 的“Q 贴界（对数空间）”硬门，即
**即使真值本身也会被判贴界**）。

电路→库模型映射（p40 无库内对应拓扑，10 条不参与边界审计）：

| 合成电路 | 库模型 | 合成电路 | 库模型 |
|---|---|---|---|
| K1/K2/K3 | V-K1/V-K2/V-K3-ZARC | RW | P-RW |
| K1W | V-K1-ZARC-W | arcRL / arc3RL | P-arcRL / P-3arcRL |
| K1L | V-K1-ZARC-L | p39 / p3branch / pads | P-arcLpar / P-3branch / P-ads |
| nested1 / p03 | N-nested2-R | p40 | 无（跳过） |

## 2. 结果：140 条里只有 2 条真值越界/贴边，且都是 V 族 Q 下界

| id | 电路 | 库模型 | old（现行下界） | new（修正下界） |
|---|---|---|---|---|
| S007_K1_v6 | K1 | V-K1-ZARC | Q1=4.558e-6，距下界 4.12e-6 仅 1.11×；log 位置 0.008 → 判 `q_bound` | 通过（无越界/无贴边） |
| S029_K3_v8 | K3 | V-K3-ZARC | Q3=1.718e-6 **小于**下界 2.152e-6（0.799×）→ 越界 | 通过 |

- `out`（越界）：old 1 行（S029），new 0 行；
- `q_near`（贴边）：old 1 行（S007），new 0 行；
- 其余 128 条进入审计的行（含全部 P/N 真值、K2/K1W/K1L 等）在两种口径下都通过。
- 结论：**S007、S029 不是路由算法错，而是真值落在 V 族人工 Q 下界上/外**；
  P 族用的是静态 Q 下界 1e-12，不受此限制，所以在这两条上占了便宜。修正 Q
  下界（Track 1）后，这两条的真值模型均可正常通过边界检查。

## 3. 干净子集口径（现有 AUTO 路线）

以“真值在现行 bounds 下越界或 Q 贴边”为剔除条件，共剔除 2 条
（S007_K1_v6、S029_K3_v8）：

| 口径 | 样本数 | V 真值被判到 P 族 | 明细 |
|---|---|---|---|
| 全量 V 真值（K1/K2/K3/K1W/K1L） | 50 | **3**（6.0%） | S007→P-arcRL1、S029→P-3arcRL、S030→P-2arc-LR |
| 干净子集 V 真值 | 48 | **1**（2.1%） | 仅 S030_K3_v9 |
| 全量 V 等价族（+nested1） | 60 | 4（6.7%） | 上列 + S084_nested1_v3→P-arcRL1 |
| 干净子集 V 等价族 | 58 | 2（3.4%） | S030、S084 |

说明：干净子集只是**统计口径**，不修改冻结语料；修复 Track 1 后预期全量与干净
子集一致（3→1 条，剩 S030 属弱可辨识替代）。

## 4. 生成器已加拒绝采样（向后兼容）

`research/tools/synth_bank.py` 增加：

- `_truth_bounds_ok(spec, md, p, fmin, fmax)`：仅对 V 族 5 个 spec 检查真值 Q
  是否满足 `3×Q_lo <= Q <= 0.3×Q_hi`（`Q_lo = tau_lo/r_max` 修正口径、
  `Q_hi = min(100, tau_hi/r_min)`）；
- 生成循环内最多重抽 `_Q_REJECT_MAX=100` 次（每次重新采样参数，rng 继续推进）；
- 新增 `--out` / `--seed` 参数（默认仍为原路径/原种子）。

已用 `--out` 临时文件烟测：140 条生成正常、0 次拒绝（因修正下界足够宽松）；
随后删除临时文件，原 `synth_140_20261220.jsonl` 未被改动（其 sha 不变）。

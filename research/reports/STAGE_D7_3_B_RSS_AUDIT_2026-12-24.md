# 阶段 B bootstrap 重拟合质量（RSS）审计报告

日期：2026-12-24  
分支：`d7-v2-shadow`（仅本地研究；`BMDRT_D7_V2` 默认关闭；不改拟合器、硬门、`adopt_gate`、生产 `chosen`/`state`）  
范围：对应 reviewer 顺序 ③（重拟合质量审计）与 ⑥（预算/块长证据）；只审计阶段 B 已发布 bootstrap（`staged_d7_3_b.json`）的 B=300 重拟合轨迹，**不改变阶段 B 任何裁决**，阶段 C 仍未开始。

## 0. 结论摘要

1. **阶段 B 发布的 bootstrap 结果逐位可复现，此前审计对不上是两个审计脚本 bug，不是模型/浮点问题**：
   - 种子 bug：审计脚本把 `job_idx` 写成 `b_idx*CHUNKS + ci_i`，使块内 chunk 1–3 种子比原脚本多漂 +100/+200/+300；原脚本 `job_idx = len(boot_jobs)` 在块内固定，`seed = 20261224 + job_idx*100 + ci_i`。修正后 S069 b4 单块重放 CI 与发布值差 **0.0**。
   - 聚合 bug：审计 `_agg_summary` 只看 `diff_mean_se` 非空，把“未收敛但返回了参数”的 replicate 也算进 pooled；原脚本是“任一模型未收敛即整对剔除”。修正后全量 **18/18 pair×块 的最大 CI 偏差 ≤ 8.7e-19（即逐位相等）**。
   - 分析脚本从 6 位有效数字落盘的 `_replicates.json` 读回复算，残余 `ci_diff` 1e-9–6.7e-4 均为落盘舍入量级（相对 ~5e-7）。
2. **RSS 审计主体结论（B=300、b=4 主块长）**：
   - bootstrap 重拟合的**参考模型侧**（折点估计训练 RSS 较小者；6 条首批谱共 24 折中 23 折为 L，仅 OER-0.9 fold2 为 N）在扰动数据上 `rss_boot_refit / rss_point_est_on_boot` 中位 0.72–0.88、<0.95 占比 81–98%，`rss_ratio>1.0001`（重拟合反而比 p0 差）最高仅 0.33%；非参考侧中位 0.76–0.96、<0.95 占比 48–94%。即局部 3 起点 LS 在绝大多数 replicate 改善了训练 RSS，**参考模型重拟合质量合格**。
   - 但**非参考模型侧**在 z_boot 上的训练表现与观测数据差异明显：多数折点估计在观测训练集上比参考模型差 2%–1140%（`nonref_base_excess` 0.02–11.38），而重拟合后在 z_boot 上的超额中位数反而为负（−0.02 至 −0.23），即 bootstrap 训练残差下非参考模型用局部 LS 能拟合到比参考模型固定预测更低 / 接近的训练 RSS；且非参考解大量处于参数边界（若干块 `at_bound` 接近 1.0）、参数偏移 `max_y_shift` 中位数从 0.14 到 1.7e4（环氧化块）。
   - 这说明**训练扰动 bootstrap 的“模型差异”混入了重拟合局部最优与边界退化的影响**，不能单独当作模型跨拓扑泛化的决定性证据；与 §5 的 CV 结论一致（bootstrap 均值分位区间所有 18 个 pair×块均跨 0、`boot_dir=uncertain`）。
3. **过滤“重拟合可疑”replicate 后结论不变**：C1/C2（超额阈值）、C8（极端测试误差 >100%）、C9（数值组合）各规则下 `prob_L_better` 方向与主结论均不翻转（0.02–0.48 区间）；环氧化块 C8 标掉 22.1% 极端测试 replicate 后上界从 158.3 收窄到 0.125（仍跨 0），说明其重尾确由少数边界/退化重拟合驱动，但方向仍未支持任何一方。
4. **对阶段 B 总体结论无影响**：6 条主 verdict 仍为 4 inconclusive、1 `L_cv_only`（`preferred_simpler_model=None`）、1 `optimization_unstable`；0 `L_consistent`、0 `nonL_consistent`。
5. **建议带入冻结前正式重跑（K=8 新几何）**：(a) 在 `_bootstrap_chunk` 输出中固化 `rss_boot_refit / rss_point_est_on_boot / rss_genmodel_on_boot / excess_over_gen / at_bound` 审计字段与剔除口径；(b) bootstrap CI 仍以“均/中位数区间不跨 0 + 重尾规则”为准，报告里必须同时给出 RSS 审计摘要；(c) 重拟合预算/起点数在本轮未改（仍 3 起点、max_nfev≤200）；是否加大预算与 K=8、B、块长一并由 reviewer 拍板。**本报告不自行冻结 K、δ、B 或阈值。**

## 1. 审计方法与口径

脚本：`research/tools/staged_d7_3_bootstrap_rss_audit.py`（主审计，计算全部 replicate 并落盘）  
分析：`research/tools/staged_d7_3_rss_audit_analyze.py`（规则敏感性与逐折汇总）  
产物：`research/synth_bank/staged_d7_3_b_rss_audit.json`、`staged_d7_3_b_rss_audit_replicates.json`、`staged_d7_3_b_rss_audit_analysis.json`、日志 `_rss_audit_v2b.log` / `_rss_analyze_v2.log`。

审计复用阶段 B 的严格相同代码路径：折划分（guard 0.3 dec、K=4、embargo 4 点/侧 main）、折点估计 `staged_d7_3_b_foldcache.json`（缓存 `p`）、3 起点局部 LS（`p0` 与 ±固定步长，`max_nfev=min(200,max(80,25·nparam))`，xtol/ftol/gtol=1e-6）、共同参考模型 `ref_m`=观测训练加权 RSS 更小者、同一份 `z_boot = zref_tr + r_resid[idx]`（去复均值）分别拟合 L 与非 L。

每个 replicate 每模型新增记录：
- `rss_boot_refit`：重拟合参数在 z_boot 上的加权训练 RSS；
- `rss_point_est_on_boot`：折点估计 `p0` 在同一 z_boot 上的训练 RSS；
- `rss_ratio = rss_boot_refit / rss_point_est_on_boot`（起点含 p0，局部下降应 ≤1）；
- `rss_genmodel_on_boot`：参考模型点估计 `p_ref` 在 z_boot 上的训练 RSS（生成机制基线）；
- `excess_over_gen = (rss_boot_refit − rss_genmodel_on_boot) / rss_genmodel_on_boot`；
- `at_bound_flag`（归一化参数域距边界 <1e-4 的参数数 >0）、`max_y_shift`（与 p0 在变换坐标最大坐标差）、`test_wrms_pct`、`converged/status/nfev`。

过滤规则敏感性（filter 作用在 pooled replicate 级，任一可靠折触发即标记；输出剔除后 CI/方向）：
- C1：非参考模型 `excess_over_gen > 0.5`；
- C2：非参考模型 `excess_over_gen > 0.2`；
- C8：任一模型测试 `wrms > 100%`；
- C9：C1 或 `rss_ratio>1.0001` 或 C8 的数值组合。

## 2. 复现性核验（先收口）

### 2.1 两个审计 bug 与修正

| bug | 位置 | 错误写法 | 正确写法 |
|---|---|---|---|
| chunk 种子漂移 | `staged_d7_3_bootstrap_rss_audit.py` 任务构造 | `job_idx = b_idx*CHUNKS + ci_i; seed = 20261224 + job_idx*100 + ci_i`（ci>0 时种子 +100·ci） | `job_idx = b_idx*CHUNKS; seed = 20261224 + job_idx*100 + ci_i`（与原脚本 `job_idx=len(boot_jobs)` 块内固定一致） |
| pooled 纳入未收敛解 | `_agg_summary` | 仅 `diff_mean_se` 非空即保留 | 须可靠折上 L 与非 L 均 `converged` 且 `not failed`，否则该 replicate 置空（等价原 `badL or badN → continue`） |

另修复 `staged_d7_3_rss_audit_analyze.py`：发布摘要字段名 `median_ci`（误写 `mci`）与打印时 None 格式化崩溃。

### 2.2 核验结果

- 单块定点：S069 b4 用修正种子重放（300 replicate，64 s）：新 CI `[-0.00512589633568068, 1.1170635399519027]` 与发布值最大绝对差 **0.0**，中位数、`median_ci`、`prob_L_better` 也逐位一致。
- 全量重跑（72 chunk，1384 s，种子修正）：首轮验证中 15/18 块 CI 差为 0 或 <1e-5，剩余 3 块（OER-0.8 b2/b4/b8、环氧化 b2/b4/b8、S076 b2）偏差来自聚合 bug（未收敛解入池）而非样本不同。逐 chunk 反查（`_probe_chunk_equal2.py`）确认：除“原脚本丢弃未收敛 replicate、审计记录了其数值”外，所有 replicate 完全一致。
- 修复 `_agg_summary` 后用 chunk 缓存重建审计 JSON（4.0 s）：**18/18 pair×块 的 baseline CI 与发布 CI 最大偏差 ≤ 8.7e-19**；有效 replicate 数与原运行一致（S076 b2 299/300、OER-0.8 b2 299 b4 298 b8 294、环氧化 b2 275 b4 280 b8 276，其余 300/300）。
- 另一确认：`_probe_chunk_equal.py` 单 chunk 比较原 `_bootstrap_chunk` 与审计 `_run_chunk` 300/300 逐位一致；`_det_check.py` 同 chunk 两次独立进程复跑 0 差异。**不存在运行间非确定性**；此前 `_probe_seed.py` 的“种子偏移”假设已被取代（该临时脚本种子公式有误，不采用其结论）。

> 说明：`_replicates.json` 以 6 位有效数字压缩落盘，`_analysis.json` 中 `verify_exact_ci_diff_vs_stageB` 的 1e-9–6.7e-4 差异来自这一舍入（相对 ~5e-7），不是重放偏差；逐位核验以 `_rss_audit.json`/`_rss_audit_v2b.log` 的 `verify max abs CI diff ... = 0.0` 为准。

## 3. 折点估计基线与 bootstrap 重拟合表现（主块长 b=4）

`nonref_base_excess` = 折点估计在观测训练集上非参考模型相对参考模型的加权 RSS 超额（每谱 4 折范围）；`nonref eg q50/q95` 与 `ref eg q50/q95` = bootstrap 有效 replicate 上的 `excess_over_gen` 分布；`at_bound` = 有参数位于域边界 1e-4 内的 replicate 占比。

| 谱（L vs 最强非 L） | 有效 rep | 折点非参考基线超额范围 | 非参考 eg q50 / q95 | 参考侧 eg q50 / q95 | at_bound 占比（L 侧 / N 侧） | 非参考 max_y_shift q50 / q95 |
|---|---:|---:|---:|---:|---:|---:|
| S069 P-arcRL vs P-2arc-Win | 300/300 | 0.021–3.101 | −0.127 / +0.327 | −0.170 / −0.025 | 64% / 100% | 5.5 / 29.2 |
| S073 P-3arcRL vs V-K3-ZARC | 300/300 | 0.027–0.451 | −0.114 / −0.005 | −0.122 / −0.021 | 84% / 44% | 0.28 / 0.78 |
| S076 P-3arcRL vs V-K3-ZARC | 300/300 | 0.059–1.180 | −0.015 / +0.641 | −0.115 / −0.027 | 99% / 31% | 0.14 / 1.20 |
| OER-0.8 P-arcRL-mix vs N-nested2-R | 298/300 | 0.611–2.926 | −0.158 / −0.023 | −0.282 / −0.035 | 94% / 75% | 5.9 / 11.8 |
| OER-0.9 P-2arc-LR vs N-nested2-R | 300/300 | 0.019–2.460 | −0.234 / −0.033 | −0.272 / −0.062 | 95% / 68% | 2.9 / 9.7 |
| 环氧化-0.7 P-3arcRL vs N-nested1-Ws | 280/300 | 3.794–11.383 | −0.045 / +0.005 | −0.208 / −0.013 | 88% / 17% | 1.7e4 / 1.0e7 |

注：`at_bound_frac_*_side`（分析 JSON）是“该侧平均贴界率>0.5”的 0/1 指示，不是比例；本表贴界率取 `staged_d7_3_b_rss_audit.json.spectra[tag][4].train_side_stats.{L,N}.all.frac_near_bound`。贴界判定为“任一参数归一化域距边界 <1e-4”，因 CPE 指数/电阻参数常态贴界，该指标几乎必然偏高，**只作描述不作过滤**。

**判读**：
- 折点估计上，非参考模型比参考模型差 2%–1140% 不等；但 bootstrap 重拟合后，非参考模型在 z_boot 上的训练 RSS 相对参考模型基线的超额中位数多数为负（−0.015 至 −0.234），即**重拟合把非参考模型的训练表现拉回甚至超过参考模型**；`rss_ratio` 中位数 0.72–0.96、`rss_ratio<0.95` 占比 48–98%（`rss_ratio>1.0001` ≤0.33%）→ 局部 LS 普遍改善自身训练 RSS，但非参考侧在 z_boot 上显著改变了模型在训练数据上的相对位置（可能是在噪声重采样中吸收了残差结构或转入不同参数盆地）。
- `max_y_shift` 巨大的块（OER-0.8/0.9、环氧化）和 `at_bound` 高的块，说明 3 起点局部 LS 在边界/平坦方向常落到远离点估计的区域；这是“训练扰动下模型可替代性”的数据层面表现，不能直接读作“模型具备跨拓扑预测能力”。

## 4. 过滤规则敏感性（b=4）

主结论行（C0=不过滤）与四条过滤后（仅展示 `prob_L_better` 与 95% 均值分位 CI；`flag` 为被标记 replicate 占比）：

| 谱 | C0 全量 `probL` / CI | C1 超额>0.5 | C2 超额>0.2 | C8 测试>100% | C9 数值组合 |
|---|---|---|---|---|---|
| S069 | 0.253 / [−0.0051, 1.1171] | flag 13.3%, pL 0.262, CI 同 | flag 30.3%, pL 0.234, [−0.0050, 1.0843] | flag 25.0%, pL 0.338, [−0.0057, 0.2120] | flag 34.7%, pL 0.347, [−0.0054, 0.2172] |
| S073 | 0.380 / [−0.0008, 0.0126] | 0% | 0.3% | 0% | 0% |
| S076 | 0.217 / [−0.0004, 0.0074] | flag 30.7%, pL 0.202, [−0.0004, 0.0075] | flag 75.0%, pL 0.200, [−0.0003, 0.0063] | flag 0.3%, pL 0.217 | flag 32.0%, pL 0.201, [−0.0004, 0.0072] |
| OER-0.8 | 0.480 / [−0.1626, 0.1858] | 0% | 0% | flag 6.4%, pL 0.484, [−0.1180, 0.1314] | flag 7.1%, pL 0.480, [−0.1100, 0.1316] |
| OER-0.9 | 0.350 / [−0.0234, 0.0354] | 0% | 0% | flag 0.3%, pL 0.348 | flag 1.7%, pL 0.353, [−0.0218, 0.0342] |
| 环氧化 | 0.300 / [−0.1613, 158.26] | 0% | 0% | flag 22.1%, pL 0.358, [−0.1295, 0.1249] | flag 22.1%, pL 0.358, [−0.1295, 0.1249] |

- 所有过滤规则下方向量级（`prob_L_better` 0.20–0.48；CI 全部跨 0）均不翻转结论，排除“结论由少数退化重拟合主导”的担心。
- 环氧化：C8 剔除 22.1% 的极端测试误差 replicate 后上界从 158.3 降到 0.125——该谱重尾来自少数病态 replicate，其主 verdict 本就因 `optimization_unstable` 不作决断。
- C5–C7（at_bound、shift>0.5、rss_ratio>1.0001）在部分块标记率接近 100%，说明**不能把“贴界/大偏移/rss_ratio”当过滤判据**（会把几乎所有 replicate 删掉），只适合作审计描述字段。

## 5. 对阶段 B 裁决与下一步的影响

- 阶段 B 主 verdict 与 `preferred_simpler_model` 结果不变（此前已按 reviewer 拍板冻结：`L_cv_only → None`）；本轮没有修改 `fit_d7_v2.py`、`fit_auto_real.py`、任何阈值、硬门或生产输出。
- 重拟合 bootstrap 在本框架下回答的是“固定测试块下训练残差扰动对两模型比较的影响”，其重尾来自模型在边界/平坦方向的局部重拟合不确定，而不是种子或复现问题；**训练扰动区间不应被当作强证据**，与阶段 B 报告 §5.3/§5.4 的定性一致。
- 给冻结前正式重跑（与 K=8 几何、B、块长一并拍板）的具体建议：
  1. 在 `_bootstrap_chunk` 任务输出中加 `rss_boot_refit / rss_point_est_on_boot / excess_over_gen / at_bound_flag / max_y_shift` 五个审计字段，并把未收敛剔除口径写死在聚合函数里（本报告已给出参考实现）。
  2. 正式报告的主结论继续只引用 CV 折胜场 + OOF 配对块 bootstrap；重拟合 bootstrap 作为辅助敏感性并强制附带 RSS 审计摘要与 `ref_uncovered/at_bound` 描述。
  3. 若要把训练扰动 bootstrap 升为裁决级证据，需先拍板重拟合预算（如 3 起点 → 更多起点/或从两模型共同盆地出发）并在独立合成集（阶段 C）验证其覆盖率；否则维持“证据等级=辅助”。
  4. 文档措辞：阶段 B 报告“两次独立运行 0 差异”应限定为“同机器、同代码与线程设置下的确定性可复现（修正审计脚本种子/聚合后逐位核验，18/18 块 CI 最大差 ≤8.7e-19）”。

## 6. 产物与复现

- 主审计（修正后重跑，72 chunk 全量 1384 s；再次运行会命中 `_rss_audit_chunk_cache_v2.pkl` 缓存 ~4 s）：  
  `python research/tools/staged_d7_3_bootstrap_rss_audit.py` → `_rss_audit_v2b.log` 应显示 18/18 块 verify 最大 CI 差 ≤8.7e-19。
- 规则分析：`python research/tools/staged_d7_3_rss_audit_analyze.py` → `staged_d7_3_b_rss_audit_analysis.json`。
- 旧错误种子/未修聚合产物已备份为 `*_v1_buggyseed.json`（仅留档，不用于结论）；临时诊断脚本 `_probe_seed.py`（种子公式有误，仅存档）、`_verify_seed_fix.py`、`_probe_chunk_equal.py`、`_probe_chunk_equal2.py`、`_probe_chunk_equal2_out.json`、`_det_check.py` 均在 `research/tools/`/`research/synth_bank/` 下，不入库。
- 审计 JSON 字段：`meta.verify_max_abs_ci_diff_vs_stageB` 为逐块 CI 最大绝对差字典；`spectra[tag][blk].aggregate.baseline` 为完整 pooled 统计；`spectra[tag][blk].train_side_stats.{L,N}.{all,ref,nonref}` 为训练侧分位数与超阈值比例。

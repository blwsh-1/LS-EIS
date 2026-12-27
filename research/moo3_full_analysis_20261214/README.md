# MoO₃ 14 条 EIS 谱 · 基于真实实验顺序的统一审查与重新分析

本次是完整重新分析（阶段1–7）：数据审计 → 谱质量审查 → 等效电路重拟合 → 状态导纳复核 → DRT 统一重算 → 电位依赖 → 阶段比较与结论分级。
**拟合与 DRT 均为本次真实运行**（非旧结果）。与上一批 `moo3_eis_review/`（只做只读审查、未拟合）不同，本目录含完整拟合结果。

## 固定实验前提（解释的唯一口径）
- OER：同一支电极、同一份电解液、**未加苯乙烯**，0.7→1.3 V 连续升压 7 条。
- 切换：在原电极/原电解液中**直接加苯乙烯**，不换电极、不换电解液。
- 环氧化：加苯乙烯后直接测，0.7→1.3 V 连续升压 7 条。
- **未知**：是否混匀、加入后等待时间、各电位是否稳态、两阶段间隔 —— 均不得补造。
- 两组是**同一电极上的连续顺序实验**，不是独立平行实验，也不是 14 次独立重复；同电位差异只能称"阶段间观测差异"，**不能归因于苯乙烯的纯因果效应**。

## 交付物
| 文件 | 内容 |
|---|---|
| `MOo3_14_spectra_data_audit.md` | 阶段1：文件/元数据/完整性审计；频率范围裁定 |
| `MOo3_14_spectra_quality_report.md` | 阶段2：谱质量标签与理由（拟合前） |
| `MOo3_14_spectra_fit_comparison.csv` | 阶段3：14 条 LS 拟合模型/参数/门判据汇总 |
| `MOo3_14_spectra_state_admittance_review.md` | 阶段4：16 状态导纳模型复核（旧结果，仅候选） |
| `MOo3_14_spectra_DRT_comparison.csv` | 阶段5：统一 DRT 峰表（位置/强度/面积/λ敏感性/边界） |
| `MOo3_14_spectra_potential_trends.md` | 阶段6：OER、环氧化各自电位依赖 |
| `MOo3_14_spectra_OER_epoxidation_comparison.md` | 阶段6-7：阶段比较 + A/B/C 结论分级 |
| `figures/` | Nyquist、Bode 模/相位、阶段叠加、逐电位对比、高低频放大 |
| `raw/` | **14 条谱的原始 xlsx**（OER 7 + 环氧化 7；与 `run_meta.json` 中 `input_sha256` 逐文件一致，脚本的输入源即此目录） |
| `fit_results.json` / `drt_results.json` | 本次真实运行的完整结果（含每模型参数、门判据、峰明细） |
| `audit_rows.json` / `quality_labels.json` / `grid_info.json` | 审计中间结果 |
| `run_meta.json` | 运行环境、seed、模型池、DRT 设置、输入文件 SHA-256 |
| `fit_run.log` | 真实运行日志（14 条拟合+DRT 耗时与采纳模型） |
| `state_admittance_prior.json` | 旧状态导纳结果（标注为旧运行，非本次） |
| `scripts/` | 可复现脚本（common / s12 / s345 / s4 / s67） |

## 关键实测结论（详见报告）
- 频率范围以原始数据为准：**0.1 Hz–100 kHz、61 点**（旧报告 0.01 Hz 不成立）；14 条频率网格一致、无感抗、表格自洽。
- 高频截距 Rs 在 8.6–9.8 Ω；低电位弧尾贴 0.1 Hz 边界、时间常数超窗，低频 R/τ 不可外推采信。
- DRT（统一 CV1SE）低电位峰多贴 τ 边缘、`supported=false`；高电位多峰但多数不可靠。
- 结论按 A 直接观测 / B 合理解释 / C 不能证明 三级给出；**不能**由本批数据证明苯乙烯因果效应或反应快慢。

## 复现
运行环境：`D:/dmdrt/env` 的 Python 3.10（numpy 2.2.6 / scipy 1.15.3 / matplotlib 3.10.9）。
拟合引擎：`LS拟合绿色版/app/panel/fit_engine.py`（只读调用，未改动生产代码/判据）。
seed=20261214，n_starts=12，模型池=`V`，虚部口径 `zim_sign=-1`；DRT 用 pyDRTtools Gaussian-RBF + CV1SE（cv_k=3）。
按 `scripts/` 中 s12 → s345 → s4 → s67 顺序运行；输入文件 SHA-256 见 `run_meta.json`。

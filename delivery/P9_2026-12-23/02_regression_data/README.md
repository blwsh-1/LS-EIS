# 第二组：逐谱回归数据（Stage C 重生成）

用途：独立分析 `S066 / S118 / S137 / S024` 四条合成谱、以及真实 22 条谱在 P9 下的模型迁移。
本目录 P9 侧 4 个 JSON 于 2026-12-23 用最终代码（`e456eb7`）重生成到旧文件名，与 Stage B 的 `*_stageb.json` 逐条 chosen/state/rwp **零差异**；基线侧文件不动。

## 文件

| 文件 | 说明 | 条数 |
|---|---|---|
| `route_auto_synth140_p9.json` | 140 合成，P9（`policy=p9_v1`，Stage C 重生成） | 140 |
| `route_auto_synth140.json` | 140 合成，**原始基线**（`policy=fingerprint_v3`，commit `8400856` 之前的行为） | 140 |
| `route_auto_real22_p9.json` | 真实 22 条，P9（Stage C 重生成） | 22 |
| `route_auto_real22.json` | 真实 22 条，**原始基线** | 22 |
| `route_auto_real22_p9_rollback_ab.json` | 真实 22 条，同日回滚 A/B（`BMDRT_ROUTE_P9=0`，应与基线逐条同判） | 22 |
| `route_auto_gaps20_p9.json` / `route_auto_gaps20.json` | 缺口 20 条，P9（Stage C 重生成）/ 基线 | 20 |
| `delivery_metrics.json` | 交付前复核的汇总 + 21 项 checks + 早停校准表 | - |
| `per_spectrum_analysis.md` | **逐谱分析正文**（S066/S118/S137/S024 + 真实 22 迁移 + 回滚对比） | - |

## 单条记录的字段（`route` 子对象）

`route` 字段因路径不同分三档：**未扩池 28 键**、**扩池 40 键**（Stage B/P3 全量）、**回滚 16 键**。共有字段与含义：

| 字段 | 含义 |
|---|---|
| `policy` | `p9_v1`（P9）/ `fingerprint_v3`（基线/回滚） |
| `flags` / `confidence` | 指纹标志与置信度；P3 起 `flags['soft']['series_L']` 记软证据等级，`confidence.dims.series_L` 细分 high/mid（纯元数据） |
| `first_pool` / `first_n` / `why` | 首轮候选列表 / 个数 / 规则理由（P3 起含软证据等级与「8° 非物理判据」说明） |
| `noise_est` / `noise_d2` | `noise_est_local`（5 点局域二次+杠杆校正）/ 旧 `noise_est_d2`（仅诊断） |
| `noise_est_est` | `local_quad_leverage` / `d2_sqrt6` |
| `threshold` / `k_mult` | `max(K_MULT·noise, 0.5)` / 实际乘子 |
| `decide_why` | `stop` / `rwp` / `hard` / `veto`（决策表第几条） |
| `veto` | 残差否决命中的项（`acf/bmr/trend/run`） |
| `resid_struct` | `acf / band{low,mid,high} / band_max_ratio / bmr_loc / bmr_d2 / trend / run / maxpt` |
| `first_state` / `first_rwp` | 首轮 chosen 的状态与加权 rwp |
| `escalated` / `esc_reason` | 是否扩池 / 原因列表 |
| `esc_pool_n / batch1_n / batch2_n` | 二档池 20（=16+4）或 17（blocked 时 14+3）；**不含** `auto_L` 追加的 `-L`；仅扩池记录有 |
| `batch1_ran / batch1_cache / batch2_ran / batch2_cache` | 批一/批二实际新拟合数 / 命中缓存数（仅扩池记录有） |
| `early_stop` / `early_stop_reasons` | 是否在批一后早停 / 未通过的六条件原因 |
| `early_stop_detail` | `{state, rwp, thr, veto, reasons, competition{best,best_model,gain,competitors,unrun_sentinels}, competition_ok, unrun_sentinels, stopped_by}` |
| `competition` | 顶层别名（等价 `early_stop_detail.competition`） |
| `stopped_by` | `none` / `competition` / `conditions` / `state`（顶层别名） |
| `search_scope` / `search_complete` / `unrun_models` | `first_only` / `batch1_only` / `full_pool`；是否搜索完成；未跑的二档模型 |
| `selected_from` / `final_selected` | `first` / `batch1` / `batch2` / 最终 chosen |
| `actual_fits` / `reuse_hits` / `cache_hits` | 实际拟合数 / prefit 复用数 / 缓存命中数 |
| `esc_chosen` / `esc_state` | 扩池后最终 chosen / 状态 |

顶层还有 `chosen / state / rwp_w_chosen / admissible / equivalent / n_admissible / n_equivalent / secs / fits / reason`，与基线同名同义（真实 22 归档还含 `fits` 逐模型明细，供迁移表复算）。

## 读数注意（四个易踩的坑）

1. **`esc_pool_n` 是路由定义池（20 或 17），不含 `auto_L` 的 `-L`**；要数实际槽位看 `fit_counts.pool_n` 或 `actual_fits + skipped`。140 条里 P9 有 14 条触发 `auto_L`（+40 槽位），基线 31 条（+85 槽位）。
2. **`rwp_w_chosen` 与 `rwp_w`**：`rwp_w_chosen` 是顶层 chosen 的加权 rwp；`fits[m].rwp_w` 是该模型的。`rwp_w_chosen` 用于所有“退化/改进”比较（单位 %）。
3. **`equivalent` 的作用域**：由 `fit_decide` 在当次 `fit_spectrum` 传入的模型集上算。早停时只覆盖批一 16 个（+并入首轮），**不是全池等价**；是否搜索完成请看 `search_complete`，两套反事实重放在 `04_supplementary/p9_early_stop_verify*.json`。
4. **`unrun_models` 口径**：早停路径写 `list(b2)`（批二名单），未扣除首轮已跑（如 `P-RW` 常已在首轮池），属保守声明；`full_pool` 路径则是「池内未跑」。两者细节差异见 `01_report/P9_FINAL_REVIEW_2026-12-23.md`。

## 复现

```bash
cd "D:/bmdrt_fit/LS拟合绿色版"
python research/tools/p9_delivery_audit.py        # 重算 delivery_metrics.json（只读，21/21）
python research/tools/p9_delivery_docs.py         # 重生成 per_spectrum_analysis.md / S066 / real22 迁移表
```

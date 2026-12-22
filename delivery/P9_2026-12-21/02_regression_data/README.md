# 第二组：逐谱回归数据

用途：独立分析 `S066 / S118 / S137 / S024` 四条合成谱、以及真实 22 条谱在 P9 下的模型迁移。

## 文件

| 文件 | 说明 | 条数 | 大小 |
|---|---|---|---|
| `route_auto_synth140_p9.json` | 140 合成，P9（`policy=p9_v1`） | 140 | 382 KB |
| `route_auto_synth140.json` | 140 合成，**原始基线**（`policy=fingerprint_v3`，commit `8400856` 之前的行为） | 140 | 143 KB |
| `route_auto_real22_p9.json` | 真实 22 条，P9 | 22 | 183 KB |
| `route_auto_real22.json` | 真实 22 条，**原始基线** | 22 | 145 KB |
| `route_auto_real22_p9_rollback_ab.json` | 真实 22 条，同日回滚 A/B（`BMDRT_ROUTE_P9=0`，应与基线逐条同判） | 22 | 166 KB |
| `route_auto_gaps20_p9.json` / `route_auto_gaps20.json` | 缺口 20 条，P9 / 基线（补充） | 20 | 58 KB / 22 KB |
| `delivery_metrics.json` | 交付前复核的汇总 + 21 项 checks + 早停校准表 | - | 15 KB |
| `per_spectrum_analysis.md` | **逐谱分析正文**（S066/S118/S137/S024 + 真实 22 迁移 + 早停重放结论） | - | 6 KB |

## 单条记录的字段（`route` 子对象）

P9 版本比基线多出的字段（全部来自 `app/panel/fit_route.py` 的 `route` dict）：

| 字段 | 含义 |
|---|---|
| `policy` | `p9_v1`（P9）/ `fingerprint_v3`（基线/回滚） |
| `noise_est` / `noise_d2` | `noise_est_local`（5 点局域二次+杠杆校正）/ 旧 `noise_est_d2`（仅诊断） |
| `noise_est_est` | `local_quad_leverage` / `d2_sqrt6` |
| `threshold` / `k_mult` | `max(K_MULT·noise, 0.5)` / 实际乘子 |
| `decide_why` | `stop` / `rwp` / `hard` / `veto`（决策表第几条） |
| `veto` | 残差否决命中的项（`acf/bmr/trend/run`） |
| `resid_struct` | `acf / band{low,mid,high} / band_max_ratio / bmr_loc / bmr_d2 / trend / run / maxpt` |
| `first_state` / `first_rwp` | 首轮 chosen 的状态与加权 rwp |
| `escalated` / `esc_reason` | 是否扩池 / 原因列表 |
| `esc_pool_n / batch1_n / batch2_n` | 二档池 20（=13+7）或 17（blocked 时 14+3）；**不含** `auto_L` 追加的 `-L` |
| `batch1_ran / batch1_cache / batch2_ran / batch2_cache` | 批一/批二实际新拟合数 / 命中缓存数 |
| `early_stop` / `early_stop_reasons` | 是否在批一后早停 / 未通过的五条件原因 |
| `early_stop_detail` | `{state, rwp, thr, veto, reasons}` |
| `selected_from` | `first` / `batch1` / `batch2` |
| `final_selected` | 最终 chosen |
| `actual_fits` / `reuse_hits` / `cache_hits` | 实际拟合数 / prefit 复用数 / 缓存命中数 |
| `esc_chosen` / `esc_state` | 回滚口径的扩池后 chosen/state |

顶层还有 `chosen / state / rwp_w_chosen / admissible / equivalent / n_admissible / n_equivalent / secs / fits / reason`，与基线同名同义。

## 读数注意（三个易踩的坑）

1. **`esc_pool_n` 是路由定义池（20 或 17），不含 `auto_L` 的 `-L`**；要数实际槽位看 `fit_counts.pool_n` 或 `actual_fits + skipped`。140 条里 P9 有 14 条触发 `auto_L`（+40 槽位），基线 31 条（+85 槽位）。
2. **`rwp_w_chosen` 与 `rwp_w`**：`rwp_w_chosen` 是顶层 chosen 的加权 rwp；`fits[m].rwp_w` 是该模型的。`rwp_w_chosen` 用于所有“退化/改进”比较（单位 %）。
3. **`equivalent` 的作用域**：由 `fit_decide` 在当次 `fit_spectrum` 传入的模型集上算。批一只给 16 个、批二给 23 个（分批后各自归档）。早停样本的 `equivalent` 因此只是“批内等价”，不是全池等价；`04_supplementary/p9_early_stop_verify.json` 的 `batch2` 列表给出批二 7 个的逐条结果，可复算这一边界。

## 复现

```bash
cd "D:/bmdrt_fit/LS拟合绿色版"
python research/tools/p9_delivery_audit.py        # 重算 delivery_metrics.json（只读）
python research/tools/p9_delivery_docs.py         # 重生成 per_spectrum_analysis.md / S066 / real22 迁移表
```

原始 JSON 的产出脚本：`research/tools/p9_*.py`（`p9_route_bench.py` 等，见 `research/tools/` 目录）。

# S066_arcRL_v5：批一 / 批二 完整结果

样本：`S066_arcRL_v5`；描述：弧内感性支路（两弧）；电路 `arcRL`；噪声 1.0%；点数 61；l_mode `arcRL`

- 指纹（extract_features）：`{"n": 61, "decades": 5.0, "noise_est": 0.876, "noise_d2": 1.41, "hf_phase": -18.1, "top3_im_pos": 0, "lf_phase": -4.0, "lf_im_frac": 0.0, "lf_im_med": -0.0667, "loop_amp": 0.0, "loop_pts": 0, "loop_band": null, "n_peaks": 1, "peak_u": [0.433], "tail_slope_logZ": -0.028, "tail_nyq_slope": -1.162, "zmin_over_zmax": 0.051}`
- 路由理由：`可见弧（峰 1）→ V-K1/K2/K3-ZARC 基座`；flags：`{"arc": true}`
- 首轮池（first_pool）：V-K1-ZARC / V-K2-ZARC / V-K3-ZARC；首轮结果：chosen=`V-K2-ZARC` state=A rwp=1.5637
- need_escalate：esc=True why=`['Rwp 1.564% > 1.226%']` meta=`{"state": "A", "rwp": 1.5637, "thr": 1.226, "k": 1.4, "noise": 0.876, "why": "rwp", "veto": [], "resid": {"acf": 0.562, "band": {"low": 1.533, "mid": 1.327, "high": 1.797}, "band_max_ratio": 2.05, "bmr_loc": 2.05, "bmr_d2": 1.27, "trend": 0.241, "run": 0.098, "maxpt": 3.83}}`
- 扩池：pool 23 个 = batch1 19 + batch2 4（pool_sizes={"pool": 23, "b1": 19, "b2": 4}）
- 早停判定：ok=False fail=`["Rwp 1.451% > 1.314%"]` meta=`{"state": "A", "rwp": 1.4508, "thr": 1.314, "veto": [], "resid": {"acf": 0.554, "band": {"low": 1.486, "mid": 1.19, "high": 1.639}, "band_max_ratio": 1.87, "bmr_loc": 1.87, "bmr_d2": 1.16, "trend": 0.048, "run": 0.098, "maxpt": 3.564}, "competition": {"best": 1.4326, "best_model": "P-3branch", "gain": 0.0127, "competitors": [["P-3branch", 1.4326, -1077.27], ["T16_bmdrt_nested2", 1.4508, -1074.19], ["P-arcRL", 1.4672, -1076.26], ["P-2arc-Win", 1.5387, -1059.84], ["V-K2-ZARC", 1.5637, -1065.52]], "unrun_sentinels": []}, "competition_ok": true, "unrun_sentinels": [], "stopped_by": "conditions"}`

## 1. 批一（19 个模型，整批跑完）

批一结果：chosen=`N-nested2-R` state=A rwp=1.4508；admissible 14 个；equivalent 0 个；fit_counts=`{"actual": 16, "cache": 0, "reuse": 3, "skipped": 0, "secs": 14.57, "pool_n": 19}`

| # | 模型 | rwp_w | BIC | hard | prefit(复用) |
|---|---|---|---|---|---|
| 1 | P-3arcRL | 1.4082 | -1071.86 | R3 贴下界（该弧退化成短路，参数不被数据需要）; R3 标准误 ±20554%（该电阻不可辨识） | - |
| 2 | V-K3-ZARC | 1.4195 | -1074.71 | Q 贴界（对数空间）; R1 标准误 ±120%（该电阻不可辨识）; R2 标准误 ±124%（该电阻不可辨识） | Y |
| 3 | P-arcRL-mix | 1.4316 | -1077.44 | R1 标准误 ±83%（该电阻不可辨识）; R2 标准误 ±71%（该电阻不可辨识） | - |
| 4 | P-3branch | 1.4326 | -1077.27 | - | - |
| 5 | P-ads | 1.4468 | -1074.87 | R3 标准误 ±157%（该电阻不可辨识） | - |
| 6 | N-nested2-R | 1.4508 | -1083.80 | - | - |
| 7 | T16_bmdrt_nested2 | 1.4508 | -1074.19 | - | - |
| 8 | P-arcRL | 1.4672 | -1076.26 | - | - |
| 9 | P-2arc-LR | 1.5178 | -1063.17 | Rs 贴下界（某弧退化成纯电阻抢走 Rs） | - |
| 10 | P-2arc-Win | 1.5387 | -1059.84 | - | - |
| 11 | V-K2-ZARC | 1.5637 | -1065.52 | - | Y |
| 12 | N-nested1-Ws | 2.6701 | -939.77 | - | - |
| 13 | P-arcLpar | 2.9242 | -917.58 | - | - |
| 14 | P-arcRL1 | 2.9242 | -922.39 | - | - |
| 15 | N-nested1-W | 4.2285 | -832.39 | - | - |
| 16 | V-K1-ZARC-W | 4.2470 | -831.33 | - | - |
| 17 | V-K1-ZARC | 4.2812 | -834.18 | - | Y |
| 18 | T17_bmdrt_nested1 | 4.2812 | -824.57 | - | - |
| 19 | P-par2-W | 7.0892 | -691.90 | - | - |

批一可采纳（admissible）按 rwp 升序：

| # | 模型 | 说明 |
|---|---|---|
| 1 | N-nested2-R |  |
| 2 | P-3branch |  |
| 3 | P-arcRL |  |
| 4 | T16_bmdrt_nested2 |  |
| 5 | V-K2-ZARC |  |
| 6 | P-2arc-Win |  |
| 7 | N-nested1-Ws |  |
| 8 | P-arcRL1 |  |
| 9 | P-arcLpar |  |
| 10 | V-K1-ZARC |  |
| 11 | N-nested1-W |  |
| 12 | V-K1-ZARC-W |  |
| 13 | T17_bmdrt_nested1 |  |
| 14 | P-par2-W |  |

## 2. 批二（4 个新增模型）

批二结果：chosen=`N-nested2-R` state=A rwp=1.4508；admissible 17 个；equivalent 0 个；fit_counts=`{"actual": 4, "cache": 0, "reuse": 19, "skipped": 0, "secs": 4.31, "pool_n": 23}`

| # | 模型 | rwp_w | BIC | hard | 相对批一 chosen 的 rwp 比 |
|---|---|---|---|---|---|
| 1 | N-nested1-Wo | 4.2285 | -827.59 | Rwo 标准误 ±20757%（该电阻不可辨识） | 2.915 |
| 2 | T15_bmdrt_adr | 4.2812 | -824.57 | - | 2.951 |
| 3 | P-4branch | 8.0522 | -656.02 | - | 5.550 |
| 4 | P-RW | 62.1995 | -190.81 | - | 42.872 |

批二后最终：chosen=`N-nested2-R` state=A rwp=1.4508；admissible 17 个；equivalent []

## 3. 逐条结论

1. 首轮 `V-K1-ZARC / V-K2-ZARC / V-K3-ZARC` 只跑 3 个（`seed_basis=pool` 与批一/整池同口径），`V-K2-ZARC` 出 A 态 rwp=1.5637，但 `need_escalate` 判 `['Rwp 1.564% > 1.226%']`（rwp 超 `1.40·noise`），进入批一。
2. 批一 19 个（核心 13 + 哨兵 3 个 `N-nested2-R/P-2arc-Win/P-par2-W` + 首轮 3 个复用 prefit），最好 `N-nested2-R` A rwp=1.4508；批一 rwp 最优可采纳为 `P-3branch` 1.4326（competition.best）。
3. `early_stop_check` 返回 False，`stopped_by=conditions`，原因 `["Rwp 1.451% > 1.314%"]`（批一 chosen rwp=1.4508，未达 `1.50·noise` 早停线 1.3140；competition.gain=0.0127）；故续跑批二 4 个。
4. 批二 4 个低优先级模型（`P-4branch` / `T15_bmdrt_adr` / `P-RW` / `N-nested1-Wo`）全部未胜过批一（逐模型 rwp 见 §2 表）；`N-nested2-R` 已由哨兵身份进入批一（rwp=1.4508），最终 chosen 与批一一致 = `N-nested2-R` A。
5. 最终 chosen=`N-nested2-R` state=A rwp=1.4508；`equivalent` 最终为空（`[]`），无竞争等价集合；`search_scope/full_pool`、`search_complete=True`（整池跑完）、`unrun_models=[]`。

_生成：research/tools/p9_s066_detail.py（Stage B 口径：seed_basis=pool、sentinels=池内哨兵、批次 19+4）→ p9_s066_detail.json → 本文件（p9_delivery_docs.py）。_

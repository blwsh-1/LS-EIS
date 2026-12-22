# S066_arcRL_v5：批一 / 批二 完整结果

样本：`S066_arcRL_v5`；描述：弧内感性支路（两弧）；电路 `arcRL`；噪声 1.0%；点数 61；l_mode `arcRL`

- 指纹（extract_features）：`{"n": 61, "decades": 5.0, "noise_est": 0.876, "noise_d2": 1.41, "hf_phase": -18.1, "lf_phase": -4.0, "lf_im_frac": 0.0, "lf_im_med": -0.0667, "loop_amp": 0.0, "loop_pts": 0, "loop_band": null, "n_peaks": 1, "peak_u": [0.433], "tail_slope_logZ": -0.028, "tail_nyq_slope": -1.162, "zmin_over_zmax": 0.051}`
- 路由理由：`可见弧（峰 1）→ V-K1/K2/K3-ZARC 基座`；flags：`{"arc": true}`
- 首轮池（first_pool）：V-K1-ZARC / V-K2-ZARC / V-K3-ZARC；首轮结果：chosen=`V-K2-ZARC` state=A rwp=1.5637
- need_escalate：esc=True why=`['Rwp 1.564% > 1.226%']` meta=`{"state": "A", "rwp": 1.5637, "thr": 1.226, "k": 1.4, "noise": 0.876, "why": "rwp", "veto": [], "resid": {"acf": 0.562, "band": {"low": 1.533, "mid": 1.327, "high": 1.797}, "band_max_ratio": 2.05, "bmr_loc": 2.05, "bmr_d2": 1.27, "trend": 0.241, "run": 0.098, "maxpt": 3.83}}`
- 扩池：pool 23 个 = batch1 16 + batch2 7（pool_sizes={"pool": 23, "b1": 16, "b2": 7}）
- 早停判定：ok=False fail=`["Rwp 1.433% > 1.314%"]` meta=`{"state": "B", "rwp": 1.4326, "thr": 1.314, "veto": [], "resid": {"acf": 0.553, "band": {"low": 1.485, "mid": 1.213, "high": 1.572}, "band_max_ratio": 1.79, "bmr_loc": 1.79, "bmr_d2": 1.11, "trend": 0.088, "run": 0.098, "maxpt": 3.32}}`

## 1. 批一（16 个模型，整批跑完）

批一结果：chosen=`P-3branch` state=B rwp=1.4326；admissible 11 个；equivalent 2 个；fit_counts=`{"actual": 13, "cache": 0, "reuse": 3, "skipped": 0, "secs": 6.69, "pool_n": 16}`

| # | 模型 | rwp_w | BIC | hard | prefit(复用) |
|---|---|---|---|---|---|
| 1 | P-3arcRL | 1.4082 | -1071.86 | R3 贴下界（该弧退化成短路，参数不被数据需要）; R3 标准误 ±20554%（该电阻不可辨识） | - |
| 2 | V-K3-ZARC | 1.4195 | -1074.71 | Q 贴界（对数空间）; R1 标准误 ±120%（该电阻不可辨识）; R2 标准误 ±124%（该电阻不可辨识） | Y |
| 3 | P-arcRL-mix | 1.4316 | -1077.44 | R1 标准误 ±83%（该电阻不可辨识）; R2 标准误 ±71%（该电阻不可辨识） | - |
| 4 | P-3branch | 1.4326 | -1077.27 | - | - |
| 5 | P-ads | 1.4468 | -1074.87 | R3 标准误 ±157%（该电阻不可辨识） | - |
| 6 | T16_bmdrt_nested2 | 1.4508 | -1074.19 | - | - |
| 7 | P-arcRL | 1.4672 | -1076.26 | - | - |
| 8 | P-2arc-LR | 1.5178 | -1063.17 | Rs 贴下界（某弧退化成纯电阻抢走 Rs） | - |
| 9 | V-K2-ZARC | 1.5637 | -1065.52 | - | Y |
| 10 | N-nested1-Ws | 2.6701 | -939.77 | - | - |
| 11 | P-arcLpar | 2.9242 | -917.58 | - | - |
| 12 | P-arcRL1 | 2.9242 | -922.39 | - | - |
| 13 | N-nested1-W | 4.2285 | -832.39 | - | - |
| 14 | V-K1-ZARC-W | 4.2470 | -831.33 | - | - |
| 15 | V-K1-ZARC | 4.2812 | -834.18 | - | Y |
| 16 | T17_bmdrt_nested1 | 4.2812 | -824.57 | - | - |

批一可采纳（admissible）按 rwp 升序：

| # | 模型 | 说明 |
|---|---|---|
| 1 | P-3branch |  |
| 2 | P-arcRL |  |
| 3 | T16_bmdrt_nested2 |  |
| 4 | V-K2-ZARC |  |
| 5 | N-nested1-Ws |  |
| 6 | P-arcRL1 |  |
| 7 | P-arcLpar |  |
| 8 | V-K1-ZARC |  |
| 9 | N-nested1-W |  |
| 10 | V-K1-ZARC-W |  |
| 11 | T17_bmdrt_nested1 |  |

## 2. 批二（7 个新增模型）

批二结果：chosen=`N-nested2-R` state=A rwp=1.4508；admissible 17 个；equivalent 0 个；fit_counts=`{"actual": 7, "cache": 0, "reuse": 16, "skipped": 0, "secs": 2.81, "pool_n": 23}`

| # | 模型 | rwp_w | BIC | hard | 相对批一 chosen 的 rwp 比 |
|---|---|---|---|---|---|
| 1 | N-nested2-R | 1.4508 | -1083.80 | - | 1.013 |
| 2 | P-2arc-Win | 1.5387 | -1059.84 | - | 1.074 |
| 3 | N-nested1-Wo | 4.2285 | -827.59 | Rwo 标准误 ±20757%（该电阻不可辨识） | 2.952 |
| 4 | T15_bmdrt_adr | 4.2812 | -824.57 | - | 2.988 |
| 5 | P-par2-W | 7.0892 | -691.90 | - | 4.948 |
| 6 | P-4branch | 8.0522 | -656.02 | - | 5.621 |
| 7 | P-RW | 62.1995 | -190.81 | - | 43.416 |

批二后最终：chosen=`N-nested2-R` state=A rwp=1.4508；admissible 17 个；equivalent []

## 3. 逐条结论

1. 首轮 `V-K1-ZARC / V-K2-ZARC / V-K3-ZARC` 只跑 3 个，`V-K2-ZARC` 出 A 态 rwp=1.5637，但 `need_escalate` 判 `['Rwp 1.564% > 1.226%']`（rwp 超 `1.40·noise`），进入批一。
2. 批一 16 个（含首轮 3 个复用 prefit），最好 `P-3branch` B rwp=1.4326。
3. `early_stop_check` 返回 False，原因 `["Rwp 1.433% > 1.314%"]`（批一最好 rwp=1.4326，未达 `1.50·noise` 早停线 1.3140）；故续跑批二 7 个。
4. 批二 `N-nested2-R` 出 A 态 rwp=1.4508，按状态优先（A 优于 B）成为最终 chosen，取代批一 `P-3branch` B 1.4326；批一自身的 rwp 最优仍是 `P-3branch` 1.4326。
5. 最终 chosen=`N-nested2-R` state=A rwp=1.4508；`equivalent` 最终为空（`[]`），无竞争等价集合，判决唯一。

_生成：research/tools/p9_s066_detail.py → p9_s066_detail.json → 本文件（p9_delivery_docs.py）。_

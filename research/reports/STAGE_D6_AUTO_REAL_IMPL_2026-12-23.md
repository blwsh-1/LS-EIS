# Stage D6 实施：AUTO_REAL（D6 v0）+ QSER-W shadow + 新 real_eis 子集抽查

- 日期：2026-12-23
- 状态：**已实现、已回归、已出 shadow 评估**；AUTO（p9_v1）冻结未动，Stage C 快照 `delivery/P9_2026-12-23/` 未动。
- 依据：`STAGE_D6_AUTO_REAL_DESIGN_2026-12-23.md` §1–§7；`STAGE_D6_POOL_RC_X_EVAL_2026-12-23.md`、`STAGE_D6_W_ONLY_ARC_EVAL_2026-12-23.md`（QSER-W 两条最小集结论）。
- 新数据：`research/real_eis/`（1740 条，5 个 Zenodo 源，2026-12-23 入库）。

---

## 1. 交付物与不变量

**新增 / 修改**

| 文件 | 作用 |
|---|---|
| `app/panel/fit_auto_real.py` | 新模块：`AUTO_REAL` 独立入口（`models=['AUTO_REAL']`）；P9 候选池、**无早停全池**；`data_quality`（KK/窗口/DRT，advisory）；`evidence`（frac_best/acf/bmr_loc/冲突）；`search_boundary` 三集合；`shadow`（QSER-W 两条仅记录） |
| `app/panel/fit_pipeline.py` | `fit_spectrum` 入口分派：`AUTO_REAL` → `fit_auto_real`；`AUTO` 仍走 `fit_route.fit_spectrum_auto`（路径未改） |
| `tests/test_auto_real.py` + `tests/run_all.py` | 7 个测试（分级、证据结构/冲突、边界集合、分派、快速集成），加入 core 套件 |
| `research/tools/real_eis_subset.py` | 新 real_eis 代表性子集（22 条）与加载器 |
| `research/tools/staged_d6_auto_real_shadow.py` / `..._analyze.py` | AUTO vs AUTO_REAL shadow 评估与汇总/表格 |
| 数据产物 | `research/synth_bank/staged_d6_auto_real_shadow.json`、`..._summary.json`；`research/reports/staged_d6_auto_real_shadow_tables.md` |

**不变量核对**

1. `models=['AUTO']` 在 Stage C 三组（synth140 / gaps20 / real22 = 182 条）与归档 **逐条 0 差异**（chosen/state/rwp_w 及 `route.search_scope/search_complete/early_stop`）。
2. 未改 `fit_decide.py` 硬门/BIC/四态/`_simp`；`BMDRT_ROUTE_P9=0` 回滚路径未动。
3. KK/DRT/窗口只写只读提示（`route['data_quality']` 与 `route['flags']`），不拒谱、不改判决、不作为拓扑分类器。
4. `executed_models / skipped_models / unrun_models` 互斥，三者并集 = `pool_models`；`search_complete ⇔ unrun_models==[]`；`equivalent_models` 仅批内等价（`equivalent_scope='batch'`）。
5. `AUTO_REAL` 的 chosen/state/rwp 仍由原 `decide` 产出；QSER-W 只在 `route['shadow']`，不接管 chosen/state/evidence。
6. 不引用 C 态参数作物理结论；窗口风险不写成已验证物理过程。

## 2. AUTO_REAL 输出字段（实际实现）

在 P9 `route` 字段基础上新增：

- `mode='AUTO_REAL'`、`token='AUTO_REAL'`、`policy='p9_v1+d6_real_v0'`、`early_stop=False`、`early_stop_reasons=['AUTO_REAL 不启用早停（D6 v0）']`、`esc_policy='screened_full'`、`selected_from`（first/batch1/batch2）。
- `data_quality`：`window{f_min,f_max,n_points,f_peak,f_peak_at_min,tau_max,window_open}`、`kk{status,mu,M,rms_mid/rms_low/rms_high,phase_sys,reason}`、`drt{n_peaks,n_supported,outside_rp_frac,dom_tau/dom_f/dom_frac/dom_edge,window_tau,drt_window_loss}`；异常写 `error` 不阻断。
- `evidence`（`policy='d6_real_evidence_v0'`）：
  - `thresholds` = {frac_best_stable 0.8, frac_best_unstable 0.5, acf_clean 0.65, acf_structured 0.85, bmr_floor 1.0, acf_improve_min 0.05}；
  - `chosen` 与 `candidates`（chosen + 全部可采纳候选）：`frac_best/frac_best_class/multi_start_stable/acf/acf_class/bmr_loc/residual_structured/rel_se_max/evidence_flags`（`multi_start_unstable`、`residual_structured`、`identifiability_severe`）；
  - `evidence_conflict`、`conflict_reasons`、`extra_structure_evidence_conflict`、`near_tie_rivals`、`complexity_admission`（`fit_complexity.admission` 摘要）、`chosen_model`。
- `search_boundary`（并与顶层字段同步）：`pool_models / executed_models / skipped_models / unrun_models / equivalent_models / equivalent_scope='batch' / search_scope='full_pool' / search_complete`。
- `shadow`（`policy='d6_qser_w_shadow_v0'`）：`models=['X-QSER-K1-ZARC-W','X-QSER-K2-ZARC-W']`、逐模型 `bic/rwp_w/frac_best/acf/rel_se_max/admissible/delta_bic_vs_main/hard/n_warn`、`shadow_chosen/shadow_state/shadow_rwp_w`、`would_change_chosen/would_change_state`、`main_*`；注明“仅影子运行，不接管”。
- `flags`：保留指纹 flags，追加 `kk_warn/kk_fail/phase_systematic/kk_mu_low/window_open/drt_window_loss/multi_start_unstable/residual_structured/evidence_conflict`。
- 保留 D1 `diagnostics`（`window_insufficient / window_risk_candidate_seen / parameter_nonidentifiable …`）。
- 耗时字段：`fit_secs / data_quality_secs / shadow_secs`。

说明：`skipped_models` 是 P9 既有的 C4/BIC 前瞻剪枝（不单独拟合）的候选，**不是** `unrun_models`——`search_complete` 仍按设计定义为 `unrun_models==[]`；两者分开列出，避免把“剪枝跳过”混成“未搜索”。

## 3. 验收结果

### 3.1 测试

`python tests/run_all.py --api` → **91 通过，0 失败（97.5 s）**（含新增 `test_auto_real` 7 项；原 84 项全部通过）。

新增测试覆盖：令牌识别与分级阈值；`candidate_evidence` 标记（含 `bmr_loc=None` 规则、强相关→`identifiability_severe`）；`build_evidence` 冲突与近优 rival（含 `doc` 例与 C 态无 chosen）；`build_search_boundary` 三集合互斥/并集/`search_complete`；`AUTO_REAL`/`AUTO` 分派互不串路（monkeypatch 验证）；小合成谱缩小池集成（`data_quality/evidence/shadow/边界` 字段齐全、主判决仍在主池内）。

### 3.2 Stage C 182 条 AUTO 0 差异

重跑 `models=['AUTO']`（6 workers，单线程 BLAS；gaps20 117 s + synth140 ~560 s + real22）后用 `staged_d1_regress_verify.py` 对比归档：

```
== synth140: archive 140, new 140, matched 140, diffs 0, missing 0
== gaps20  : archive 20,  new 20,  matched 20,  diffs 0, missing 0
== real22  : archive 22,  new 22,  matched 22,  diffs 0, missing 0
```

（说明：首次 8 workers 无 BLAS 线程限制时 `OpenBLAS: Memory allocation still failed` 导致 BrokenProcessPool；设置 `OMP/OPENBLAS/MKL/NUMEXPR/VECLIB_*=1` 后正常，与代码无关。）

### 3.3 AUTO_REAL shadow 评估（45 条：旧 23 + 新 22）

语料：`real22`(22) + `MoO3-OER-0.7V`(1) + `real_eis_new`(22)。命令：`python research/tools/staged_d6_auto_real_shadow.py --workers 6 --fresh`（15.0 min，0 errors），分析：`staged_d6_auto_real_shadow_analyze.py`。明细见 `staged_d6_auto_real_shadow_tables.md`。

| 项目 | 结果 |
|---|---|
| AUTO vs AUTO_REAL | chosen **45/45 相同**、state **45/45 相同**、max abs Δrwp_w = **0.0**、0 errors |
| 旧 23 条复现 D6 标定 | state A8/B4/C11；frac 17/3/3；acf 13/7/3；KK 16/7；phase 15；mu<0.1 6；window_open 9；drt_loss 11；nsup=0 5 —— **与设计稿 §5 逐项一致** |
| 搜索边界 | `search_complete` 45/45 True；`unrun` 0；`skipped` 合计 26；pool 21–26（均值 24.62）；`early_stop` 0/45 |
| 耗时 | AUTO 均值 53.29 s / 中位 52.54 s；AUTO_REAL 均值 52.97 s / 中位 49.86 s（比值 0.99，差异在单次运行噪声内）；其中 fit 51.47 s、**dq 0.28 s、shadow 1.22 s**，即增量 ≈ 1.5 s/谱（≈2.9%） |

**证据层（chosen，45 条）**：`frac_best_class` stable 35 / weak 4 / unstable 6；`acf_class` clean 13 / borderline 19 / structured 13；`evidence_conflict` 25/45（`chosen_identifiability_severe` 14、`chosen_multi_start_unstable` 10、`chosen_residual_structured` 13、`extra_structure_evidence_conflict` 1）；`near_tie_rivals` 非空 9；可采纳候选数 1–14（均值 8.07）。

**数据质量（45 条）**：KK ok 27 / warn 14 / fail 4；`phase_sys` 24；`mu<0.1` 15；`window_open` 26；`drt_window_loss` 22；`DRT outside≥0.50` 14；`n_supported=0` 10。

**QSER-W shadow**：90 次拟合中 40 个可采纳；**4 条会改选 chosen**（全部是旧 MoO3 谱，与 W-only 合并池结论一致）：

| 谱 | 主 chosen/state/rwp | shadow chosen/state/rwp | 说明 |
|---|---|---|---|
| `MoO3-OER-0.7V` | V-K1-ZARC-W / C / 2.974 | X-QSER-K2-ZARC-W / C / 2.016 | 仍 C；DRT outside=1.0 |
| `MoO3-环氧化-0.7V` | P-par2-W / C / 4.105 | X-QSER-K1-ZARC-W / C / 4.392 | 退化解 par2→5 参 X；Rwp +0.29 pp |
| `MoO3-环氧化-0.8V` | V-K1-ZARC-W / C / 2.120 | X-QSER-K1-ZARC-W / C / 1.947 | 仍 C；窗口干净 |
| `MoO3-环氧化-1V` | P-arcLpar / C / 3.348 | X-QSER-K1-ZARC-W / **A** / 3.295 | 唯一会改状态（C→A） |

新 22 条中 **0 条**会改 chosen / state（QSER-W 不改变新数据结论）。

## 4. 新真实谱 `research/real_eis` 抽查

### 4.1 盘点（standard 5 源 / 1740 条）

| 源 | 条数 | 对象 | 频段（Hz） | 点数 | 备注 |
|---|---|---|---|---|---|
| `zenodo_3633835` | 176 | LCO/graphite 扣电 state I–IX × 25/35/45 °C | 0.02–2.0e4 | 60 | 仅导出每个原始 txt 的 first/last（全量可用 `export_nature_all.py`） |
| `zenodo_15422339` | 54 | 54 只 21700 NMC811（SoC 30%） | 0.05–1.0e4 | 44 | 低阻（0.013–0.020 Ω），高频感抗尾 |
| `zenodo_24564758` | 4 | 10 F EDLC 超容 | 0.1–1.0e4 | 50–51 | 多孔电极阻抗 |
| `zenodo_15528138` | 49 | 16-cell 模组（Gamry） | 4–130（26 点） | 26 | **CSV 列偏移，见 §4.3** |
| `zenodo_15795175` | 1457 | 生物阻抗汇编（人/植物/肉/琼脂） | 1–6.3e6 | 9–256 | 域外，仅作压力样本 |

满足 `f_min ≤ 0.1 Hz 且 n ≥ 40` 的“常规 EIS”共 230 条（LCO 176 + 21700 54）。另有 `raw/zenodo_16736781`（4 个 txt + readme）**未转换**进 standard/manifest（SOURCES.json 无此源）。

### 4.2 代表性子集（22 条，`research/tools/real_eis_subset.py`）

LCO 10 + 21700 6 + EDLC 2 + 模组 2 + 生物 2。AUTO/AUTO_REAL 结果摘要（详见 tables）：

| 源 | 条数 | state | 主要 chosen | 观察 |
|---|---|---|---|---|
| `z3633835` LCO | 10 | C8 / A1 / B1 | V-K1-ZARC-W ×6、P-par2-W、N-nested2-R、P-arcRL、V-K1-ZARC | Rwp 2.80–26.25%；多数 window_open、DRT outside 0.41–0.75；证据冲突/不稳定较常见（如 `state_I_25C08__first` A 态但 fb 0.167、acf 0.866） |
| `z15422339` 21700 | 6 | A4 / C2 | **V-K1-ZARC-L ×6** | Rwp 3.39–3.56%；acf 0.847–0.853（borderline/structured）；全部 window_open、DRT outside 0、nsup=1；`auto_L` 正确补 L 吃掉高频感抗 |
| `z24564758` EDLC | 2 | C2 | N-nested1-Wo ×2 | Rwp 16.17 / 9.85%；KK warn；window_open；DRT outside 0.97/0.98、nsup=0 → 多孔电极模型覆盖不足 + 低频窗口不足，不宜据此判拓扑 |
| `z15528138` 模组 | 2 | （无效） | P-RW / A / Rwp 91% | **CSV 列偏移所致，见 §4.3**；修正后重跑一条为 `chosen=None, C` |
| `z15795175` 生物 | 2 | C2 | P-arcRL1 / P-RW | 域外压力样本：ID0001 fb 0.25/acf 0.97、DRT outside 0.436；ID1275 KK fail（μ=0.0001、中段残差 6.2% 系统性） |

新子集整体：state A7 / B1 / C14；frac stable 18 / weak 1 / unstable 3；acf borderline 12 / structured 10（**无 clean**）；`evidence_conflict` 14/22；KK ok 11 / warn 7 / fail 4；window_open 17/22；drt_loss 11/22。与旧 MoO3 相比，这批谱**窗口更差、残差更结构化**，但 AUTO_REAL 的证据层/数据质量层都已如实标出。

### 4.3 发现的两个数据问题

1. **`zenodo_15528138` 转换列偏移（影响该源全部 49 条）**  
   `research/real_eis/convert.py:193` `convert_15528138()` 在 `ln.split('\t')` 后取 `parts[2], parts[3], parts[4]`；Gamry DTA 的 `ZCURVE TABLE` 行有前导 tab，实际列为  
   `['', Pt, Time, Freq, Zreal, Zimag, ...]`。因此导出的 `f_Hz` 是 **Time**、`Z_re` 是 **Freq**、`Z_im` 是 **Zreal**（`Zimag` 丢失）。  
   证据：`RECIRCULATE_cell_01_2Arms_072_cycles.DTA` 行 `|25|128|0.1001603|0.0006944|-0.0001045|...` → 正确应为 f=0.10016 Hz、Zreal=0.0006944、Zimag=−0.0001045；标准 CSV 写成 `128, 0.1001603, 0.0006944`。  
   后果：错误的“谱”把 AUTO 判成 `P-RW / A / Rwp 91%`（Z 实部从 0.1 到 10078 Ω）；按正确列重读该谱（f 0.10–10078 Hz、Zre 0.00032–0.00069 Ω、Zim −1.0e-4–4.9e-3）重跑 `AUTO` → `chosen=None, C`。  
   建议修复：`parts[3], parts[4], parts[5]`（并把长度门槛从 5 提到 6），只重导该源 49 条即可；raw 未受影响。本报告未改用户数据与 `convert.py`。
2. **`raw/zenodo_16736781` 未转换**（4 个 `VZ1_*.txt` + readme，模组级 EIS/SOH 数据），未进 `standard/` 与 `manifest.json`；如需要可补转换器后再纳入。

## 5. 结论与下一步

- **D6 v1（AUTO_REAL）已可交付**：AUTO 0 差异、45 条 shadow 逐条一致、证据/数据质量/边界字段齐全、增量耗时 ≈1.5 s/谱；QSER-W 影子不接管判决（只 4 条旧 MoO3 谱会改选、1 条 C→A），与 W-only 评估一致。
- 新 real_eis：LCO/21700 两源可直接作为真实谱扩展验证集（230 条常规 EIS）；EDLC 提示模型覆盖缺口（多孔/传输线，Ws/Wo）；模组源需先修列偏移；生物源仅压力样本。
- 待用户决定：
  1. 是否修 `convert.py` 的 `15528138` 列偏移并重导（我可以改并重跑该源 49 条 + 更新 manifest）；
  2. 是否把 `raw/zenodo_16736781` 纳入转换；
  3. 是否把证据层 `evidence_conflict` 作为面板提示展示（当前只写 `route` 与 `dec['reason']` 尾部）；
  4. 是否在 v2 前先做 seed 稳定映射（Ws 入池前置），以及 QSER-W 是否从 shadow 升为可选池（需先补低频测）。
- 未做（按设计）：不改 `_simp`/硬门；不把 frac_best/acf 变硬门；D7 早停研究未启动；旧 23 条低速补测仍待测。

## 6. 复现

```bash
# 测试
python tests/run_all.py --api

# Stage C 182 条 AUTO 0 差异（先设 BLAS 单线程）
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  python research/tools/route_prod_eval.py --gaps  --workers 6 --out research/reports/_d6_regress_gaps20.json
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  python research/tools/route_prod_eval.py --synth --workers 6 --out research/reports/_d6_regress_synth140.json
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  python research/tools/route_real_eval.py --workers 6 --out research/reports/_d6_regress_real22.json
python research/tools/staged_d1_regress_verify.py \
  --synth research/reports/_d6_regress_synth140.json \
  --gaps  research/reports/_d6_regress_gaps20.json \
  --real  research/reports/_d6_regress_real22.json

# AUTO_REAL shadow（45 条，约 15 min / 6 workers）
python research/tools/staged_d6_auto_real_shadow.py --workers 6 --fresh
python research/tools/staged_d6_auto_real_shadow_analyze.py
```

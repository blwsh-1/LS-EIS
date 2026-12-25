# `zenodo_15528138` 列偏移修复与 49 条重导（2026-12-25）

**问题**：`research/real_eis/convert.py::convert_15528138()` 对 Gamry `.DTA` 的 `ZCURVE TABLE`
数据行按 `\t` 切分后取了 `parts[2],[3],[4]`；但数据行有前导 tab（`\t0\t5\t10078.13\t0.0004694\t0.0049807\t...`），
实际列是 `[0]=''、[1]=Pt、[2]=Time(s)、[3]=Freq(Hz)、[4]=Zreal、[5]=Zimag`。旧解析把 **Time 当 f、
Freq 当 Zre、Zreal 当 Zim**，导致该源 49 条谱全错（`f 5–128`、`Zre 0.1–10078`，AUTO 判出
`P-RW / A / Rwp 90.98%` 的假结果，见 `STAGE_D6_AUTO_REAL_IMPL_2026-12-23.md` §4.3）。

## 修复

`research/real_eis/convert.py::convert_15528138()`：
- 长度门槛 `len(parts) < 5` → `len(parts) < 6`；
- 取值 `parts[2],[3],[4]` → `parts[3],[4],[5]`（并加注释说明前导 tab 列序）。

重导脚本 `research/tools/reexport_15528138.py`：只调用 `convert_15528138()` 覆盖
`research/real_eis/standard/zenodo_15528138/*.csv`（49 个文件），然后把 `manifest.json` 中
`source == zenodo_15528138` 的 49 条整体替换（id 集合校验一致、总数仍 1740），并写入
`last_fix` 元数据；旧（错列）manifest 条目备份到
`research/synth_bank/real_eis_15528138_manifest_before_fix.json`。其它来源未改动。

## 重导后数据核对（49 条）

| 项 | 修复前（错列） | 修复后 |
|---|---|---|
| 点数 | 26 | **22–26**（个别文件 22 点） |
| 频率范围 | 4–163（其实是 Time 秒） | **0.0632–0.1002 Hz 到 998–10078 Hz** |
| Zre 范围 | 0.100–10078（其实是 Freq） | **约 0.0003–0.0009 Ω** |
| Zim 范围 | 0.0003–0.0007（其实是 Zreal） | **约 −1.4e-4 ~ +4.9e-3 Ω**（高频感性为正、低频容性为负，与 Gamry 原始符号一致，`im_sign_converted=False`） |
| manifest | 49 条 `f_min≈5, f_max≈128` | 49 条已替换，id 集合相同、`total_spectra=1740` 不变 |

示例（`RECIRCULATE_cell_01_2Arms_072_cycles`）：首行 `10078.13, 0.0004032, 0.0049175`，末行 `0.1001603, 0.0006944, -0.0001045`。
注：旧 D6 报告里“该源仅 4–163 Hz、26 点（中频窗口，低频缺失）”的说法来自错列解析；
真实数据覆盖 0.1 Hz–10 kHz，并非窄中频窗口。

## 重导后重跑（`real_eis_subset` 中的 2 条模组谱）

`research/synth_bank/real_eis_15528138_postfix_check.json`：

| 谱 | 修复前（12-23 shadow 基线） | 修复后 AUTO | 修复后 AUTO_REAL |
|---|---|---|---|
| `z15528138:RECIRCULATE_cell_01_2Arms_072_cycles` | P-RW / **A** / Rwp **90.984%** | **chosen=None / C** / admissible=[] | chosen=None / C / admissible=[] |
| `z15528138:RECIRCULATE_cell_01_970_CYCLES` | P-RW / **A** / Rwp **90.975%** | **chosen=None / C** / admissible=[] | chosen=None / C / admissible=[] |

- 两臂一致；`state_note` 均为“无候选通过可用门（共 26 条）：BIC 最优 T15_bmdrt_adr 被剔除：Q 贴界（对数空间）…”
  ——不再是 91% 的假拟合，而是“数据可解析但现有池无候选过门”（26 点、0.1 Hz–10 kHz、高频感性显著）。
- 耗时约 8–12 s/谱/臂。

## 对既有基线的提醒

`staged_d6_auto_real_shadow.json`（45 条）与 `staged_d7_v2_real45*` 中这两条谱的旧结果
（P-RW / A / 90.98%）是用错列数据跑出的，**需刷新/作废**；本轮只做了修复与 2 条谱验证，未重跑
45 条全量 shadow。`real_eis_subset.py` 顶部注释里“4–163 Hz、26 点”的描述也应更新为真实范围
（本次未改注释，留作后续清理）。

## 产物

- 代码：`research/real_eis/convert.py`（列索引修复）、`research/tools/reexport_15528138.py`
- 数据：`research/real_eis/standard/zenodo_15528138/*.csv`（49 条覆盖）、`research/real_eis/manifest.json`（49 条替换）
- 对照/验证：`research/synth_bank/real_eis_15528138_manifest_before_fix.json`、
  `research/synth_bank/real_eis_15528138_postfix_check.json`

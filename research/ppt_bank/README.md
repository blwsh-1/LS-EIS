# PPT 电路素材索引（research/ppt_bank）

来源：`D:/eis训练数据/电化学阻抗谱文献和ppt分享/` 三个 PPT（EIS 基础 17 页 /
复杂阻抗谱 52 页 / 阻抗谱进阶 15 页，共 84 页、185 个媒体引用、152 张去重图片）。
PPT 内没有可数字化数值，只有文献截图与手绘电路；本目录只做**索引 + 转写 + 覆盖核对**，
不修改源文件。

## 文件

| 文件 | 内容 |
|---|---|
| `slides_index.json/.md` | 逐页文字、章节、图片清单（`research/tools/extract_ppt_bank.py` 生成） |
| `image_index.csv` | 逐图尺寸、KB、SHA1、重复指向（按媒体引用 185 行） |
| `figure_index.csv` | 启发式分拣：`circuit / chart / text / photo / other` + 像素特征（`research/tools/classify_ppt_figures.py`） |
| `circuits_from_ppt.csv` | 电路转写表（人工读图 + `build_circuit` 编译校验）：`circuit_string` 使用本仓库语法 |
| `library_coverage.json` | 每条转写电路与当前 `MODELS` 的规范电路比对结果（`research/tools/check_circuit_bank.py --write`） |

## 当前进度（2026-12-21：库内同构 31/47）

> 2026-12-21 更新：补入 P-arcRL1/P-2arc-LR/P-arcRL-mix/P-2arc-Win/P-par2-W 后
> 缺口 20→12 条，再补 `P-arcLpar R+(Q|(R+(L|R)))`（P39）后 `check_circuit_bank --write`
> 报 **in_library=31/47**（剩余 16 条见 `library_coverage.json`，多为结构代理可达噪声底）。

## 当前进度（2026-12-20 第四轮）

- **已经转写并校验 47 条**（全部可被 `build_circuit` 编译、有限阻抗）：覆盖复杂谱
  PPT 的 p2/3/4/5/6/8/9/10/14/15/17/18/19/20/22/23/24/25/27/28/32/33/35/36/39/40/41/43/44/45/47/48/50/51。
- **库内已有同构 25 条**：P02/P24/P43/P47/P35/P05/P08/P08B/P09/P10/P14/P36/P18a/P18c/
  P22/P23/P45-100a/P45-100c/P45-102b/P50a → V-K1/K2/K3-ZARC/W、P-arcRL/P-3arcRL/P-3branch/
  P-ads/P-4branch/P-RW、V-K1-ZARC-L、T16/T18/T17/N-nested2-R、N-nested1-W、
  X-QSER-K1-ZARC-W、X-RSER-K2-ZARC-W、V-K1-RC/T02_RC 等。
- **归一化升级**：`check_circuit_bank._norm` 改为递归解析（任意层括号）→ 并联项
  排序、相邻串联 R 合并，使 bmdrt 记法（`Qw/RL`）可与展开式逐层对上。因此上一轮
  误报缺口的 **P03/P04/P27 实为库内同构**：P03→T16/N-nested2-R、P04→T18、
  P27→T16/N-nested2-R（RL 与主干 R 串联可合并）。
- **库内缺口 21 条**（另有 1 条教学示意不入库）。前轮 7 条：
  | id | 电路串 | 备注 |
  |---|---|---|
  | P39-parallel-L | `R+(Q|(R+(L|R)))` | 弧内 L∥R |
  | P40-parallel-LR-C | `R+(Q|(R+(R|L)+(C|R)))` | 弧内并联 RL + 并联 RC |
  | P18b-film-W-inner | `R+(Q|(R+W+(Q|R)))` | W 串在并联支路中间（库内只有尾部/弧内 W） |
  | P32-pit | `R|(R+(C|R))` | 钝化小孔腐蚀：Rf ∥ (R0+(Ca∥Ra))，无外串 Rs |
  | P33-valued | `R+(C|R)+(R|W)` | R4∥W 并联（非串联 W） |
  | P44a-parallel-arcs | `R+((C|R)|(C|R))+(C|R)+W` | 两弧互相并联 + 吸附弧 + W |
  | P44b-L-branch | `R+(((C|R)|(C|R))+(C|R))|(L|R)` | 主干弧网络与 L∥RL 支路并联 |
  | P17-par-demo | `R+C|R|C` | 教学示意：R∥C∥(R+C)，不入模型库 |

  第三轮（未转写页补录）新增 8 条：
  | id | 电路串 | 备注 |
  |---|---|---|
  | P25-arcRL-single | `R+(Q|(R+L))` | 单弧 + 弧内串联 L（P-arcRL 的最小形态） |
  | P41-2arc-LR | `R+(Q|R)+(Q|R)+(L|R)` | 末端 L∥R 并联支路 |
  | P45-102a | `R+(Q|((R|(R+L))+(Q|R)))` | 弧内 R∥(RL+L) + 内层弧 |
  | P45-102d | `R+(Q|(R+W))+(Q|(R+W))` | 两弧各自弧内 W（库内两弧都带 W 缺失） |
  | P28-1 / P28-4 | `R+(Q|(R+(Q|(R+(L|R)))))` | p28 图1/图4 同串（读图存疑：内层 L/R 并串联分辨率有限） |
  | P28-2 | `R+(Q|(R+(Q|(R+(Q|(R+(L|R)))))))` | 三层嵌套 + 末层 L∥R（存疑） |
  | P28-3 | `R+(Q|R)+(Q|(R+(Q|(R+(L|R)))))` | 单弧 + 两层嵌套 + L∥R（存疑） |

  第四轮（复核 p6/p19/p48/p50/p51 后新增 6 条缺口 + 1 条同构）：
  | id | 电路串 | 备注 |
  |---|---|---|
  | P06-RL-RC-nested | `R+(Q|((R|(R+L))+(C|R)))` | CPE ∥ [(Rct∥(RL+L)) + (Cf∥Rf)]，腐蚀/钝化膜 |
  | P19-multi-branch | `R+R+(Q|C|(R+(R|C)))` | Rs+Rc+[Qp ∥ Cc ∥ (Rp+(Rct∥Cd))] 多支路 |
  | P48C-2arc-RL | `R+(Q|R)+(Q|(R|(R+L)))` | 两弧串联，第二弧 CPE∥(R∥(R+L)) |
  | P48D-1arc-RL | `R+(Q|(R|(R+L)))` | 单弧版 CPE∥(R∥(R+L)) |
  | P50e-nested2-C | `R+(C|(R+(C|R)))` | 理想电容两层嵌套（T16 的 C 版；库内只有 Q 版） |
  | P51g-nested-C-L | `R+(C|(R+(C|(R+(C|R))|(R+L))))` | 电容嵌套 + 末层 L 串联支路（9 参） |
  | P50a-single-C-RC | `R+(C|R)` | **同构** T02_RC/V-K1-RC（单弧 RC） |

- **待复核页**（截图分辨率低或元件符号不明，未写入表）：p11 image33（多孔电极 R0/CPE1/CPE2/Rct1/RL/R_LDF/ZdL）、
  p16 image39（内嵌示意 + 传输线）、p34 image81（顶部圆圈 P 元件未知，暂无法判定）、
  p45 image100(b)/image102(c)（圆圈“O”元件符号未知，`build_circuit` 不识别；其余子图已转写）、
  p51 image112 的 (b)/(d) 含 L 的小电路与 p13/29/30/37/38 等。

- **缺口电路合成探针（20 条唯一缺口，`research/reports/GAP_CIRCUITS_PROBE_2026-12-20.md`）**：`research/tools/gap_circuits_probe.py` 对 20 条缺口各 1 条 0.3% 噪声谱用 V+NA+P（33 模型）拟合。**4 条残差显著劣化**：G08 P25（state C 2.06% vs best 0.40%，best 全被 SE 门剔）、G09 P41（全池 2.2%，无末端 L∥R 结构）、G10 P45a（0.63 vs 0.38）、G11 P45d（0.66 vs 0.49）；G04 P44a 结构错配（0.48 vs 0.43，best 被弧尾外推剔）。其余 15 条到噪声底但被单弧/嵌套代理。**临时注册 5 个候选模型 A/B**（`research/reports/NEW_MODELS_AB_2026-12-20.md`）：4/5 目标被修正（NEW-par2-W / NEW-arcRL1 / NEW-arcRL-mix / NEW-2arc-Win，rwp 0.37–0.43% state A），5 条阴性对照未被改写；副发现：混合池 `auto_L` 不触发（V+NA+P/ALL 无 -L，K1L 谱 32% state C），且拟合结果对池组成敏感、NEW-2arc-endLR 需改初值。
- **库内重复拓扑 9 组**（`library_duplicates.json`，规范串相同、名字不同，未删）：
  T02_RC≈V-K1-RC、T03_RQ≈M1_Rs_RctCPE、T04_RQ_W≈M3_arc_W、T05_RQ_Wo≈M4_arc_Wo、
  T06_RQ_L≈T13_L_RQ、T16≈N-nested2-R、T17≈V-K1-ZARC、N-nested1-W≈X-RSER-K1-ZARC-W、
  N-nested1-Wo≈X-RSER-K1-ZARC-Wo。多为 legacy 模板与 V/X 族并存；去重前需确认回归基准。
- 启发式分拣 185 行：chart 111 / text 35 / circuit 28 / photo 5 / other 6；
  分拣只是初筛，**以 `circuits_from_ppt.csv` 人工读图为准**。第三轮已把 23 个未转写页
  逐页看过：大部分是文献图里嵌的小电路（多为 Randles 变体，已与 V/X/N 族同构），
  补录 13 条；剩余少量低分辨率/未知元件的页列在上方“待复核页”。

## 使用

```bat
runtime\python.exe research\tools\check_circuit_bank.py --write    :: 校验 + 回写覆盖列
runtime\python.exe research\tools\classify_ppt_figures.py         :: 重新分拣图片
runtime\python.exe research\tools\synth_bank.py                    :: 用电路表生成合成集
```

`circuits_from_ppt.csv` 追加新行时只需填 `id / deck / slide / media / section /
circuit_string / description / source_note`，其余列由 `--write` 填。

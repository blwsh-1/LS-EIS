# P33：模型库结构等价审计（Q12/Q13，2027-01-01）

## 1. 结论

- 对 `MODELS` 全部 108 个模型（`universe` 76 个规范模型）按电路图结构归一
  （ARC/RC/CPE 展开、串联/并联结合律+交换律拍平、`Qw→Q` 同阻抗族、`RL→R∥L` 展开），
  共发现 **12 组结构同构重复**。
- **AUTO 声明的 76 模型 universe 内，唯一同时存在且未登记的重复是
  `T17_bmdrt_nested1 ≡ P-arcLpar`**（都 = `R+(Q|(R+(L|R)))`，6 参数）；
  但二者参数化与边界不同（T17 用 `R_ad/tau_ad`，P-arcLpar 用 `R1/L1/R2`；
  Rs 上界 1000 vs 1e7 等）——按评审 Q12 三层口径，属「结构等价 + 参数域需映射」，
  **不能直接当无条件重复删除**，应登记别名/参数转换；当前 AUTO 池会两者都拟合（浪费、重复计数）。
- 其余 11 组重复多为模板（T02–T11、M1/M3/M4）与生产 V 模型 / N-X 别名：
  - `T02_RC ≡ V-K1-RC`、`T03_RQ ≡ V-K1-ZARC`、`T04_RQ_W ≡ V-K1-ZARC-W`、
    `T05_RQ_Wo ≡ V-K1-ZARC-Wo`、`T08_2RQ ≡ V-K2-ZARC`、`T09_3RQ ≡ V-K3-ZARC`、
    `T10_2RQ_W ≡ V-K2-ZARC-W`、`T11_2RQ_Wo ≡ V-K2-ZARC-Wo`、
    `T06_RQ_L ≡ T13_L_RQ ≡ V-K1-ZARC-L`；这些模板不在 universe，仅作历史/题库。
  - `X-RSER-K1-ZARC-{W,Wo}` 与 `N-nested1-{W,Wo}` 已由 `equivalent_of` 登记
    （universe 中只保留 N 名）；注意其参数名不同（`sigma/Aw`）但同电路同参数数，
    边界为动态 callable，按 Q13 记为结构等价，参数域等价仍需运行时签名核对。
- **真值 14 电路对照（synth140）**：
  - 13/14 在库内有精确结构匹配；**唯一真库缺口是 `p40`**（10 条）。
  - **更正之前判断**：`nested1` 与 `p03` 都是 `R+(Q|(R+(Q|R)))`，**库内 `N-nested2-R`
    已是精确同构**（不是库缺口，不需要新增 `N-nested2-QR`）；它们 strict 未中的原因是
    `N-nested2-R` 在多数谱上被硬门（R1 SE ±195% 等）剔除或未胜过简单模型。
  - `pads` 精确匹配 `P-ads`（已在库），未中因早停未跑；
  - `p39` 精确匹配 `P-arcLpar/T17`（同构对）；`p3branch` 匹配 `P-3branch`。
- 术语/数据结构按 Q13 分离：本脚本只负责 `structural_equivalence`；
  `fit_competition`（ΔBIC<6 竞争带）与 `truth_equivalence`（synth140 EQUIV 表）
  另属各自模块，不混用一个判据。

## 2. 产物

- 脚本：`research/tools/equiv_audit.py`（纯结构解析，不拟合、不跑测试）
- 数据：`research/synth_bank/equiv_audit.json`（12 组同构明细、参数名/边界对照、
  14 真值电路规范串与库匹配结果）
- 本报告：`research/reports/P33_EQUIV_AUDIT_2027-01-01.md`

## 3. 后续动作（待白天/回归时做）

1. 给 `T17_bmdrt_nested1` 补 `equivalent_of='P-arcLpar'`（或反向选规范名）并处理参数域
   差异：决定是统一边界后折叠，还是保留别名 + 参数转换（需先评估对现有 chosen/seed 的影响，
   不能静默改默认池）；
2. universe 一致性检查加入本审计（新增模型自动跑结构同构 + 别名/参数域提醒）；
3. synth140 指标脚本按 Q1 补「strict / equivalent / oracle-admissible（最优拓扑 vs 容差内）」
   三指标拆分；先验是 EQUIV 表当前已与审计的 13/14 精确匹配一致（p40 空）。

复现：`runtime\\python.exe research\\tools\\equiv_audit.py`

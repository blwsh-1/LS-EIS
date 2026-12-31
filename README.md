# LS-EIS

电化学阻抗谱（EIS）等效电路批量拟合面板：**加权复数最小二乘引擎 + 浏览器界面**，绿色免安装形态。

双击 `LS拟合.bat` 启动，浏览器自动打开 `http://127.0.0.1:8766`（端口被占用时自动顺延，以日志为准）。

本仓库只含最小二乘引擎，**不含**贝叶斯 NUTS / bmdrt 全自动档，也不依赖 jax / numpyro / arviz。

## 功能

- **三族电路骨架**：V（串联 K 个 ZARC 弧 × 扩散档 W/Ws/Wo）、NA（n/a 梯形嵌套）、P（文献电路库 13 个：并列多支路、弧内感性支路、弧内并联 L∥R、无弧直扩散 R+W、缺口补入的弧内串联 RL / 末端 L∥R / 弧内 Warburg / 并联 RC；选中不等于机理证明）
- **指纹路由（AUTO）**：不手动选族；按 f/z 无量纲指纹给 1–2 族候选短名单，状态 C/D 或 Rwp 超 `max(0.95×噪声估计, 0.5%)` 时扩到二档筛选池（P 族 + 少量 V/NA 核心，约 17–25 个模型，按指纹剔除明显矛盾模型）重拟一次；仍 C/D 则保留状态，不自动跑全族（见 `app/panel/fit_route.py`）
- **任意电路串**：`R+(Q|(R+(Q|R))|(R+L))` 这类表达式可直接编译成参数化模型并拟合
- **多起点 + 早停**：多个初值并行，收敛到同一盆地即提前停止
- **BIC 选模 + 硬门**：可辨识性体检（参数标准误、条件数、CPE 指数贴界、弧尾外推），不可采纳时返回 BIC 最优但标记剔除原因
- **DRT / Lin-KK**：Gaussian-RBF 弛豫时间分布、线性 Kramers-Kronig 残差校验
- **可视化电路搭建器**：预设芯片、分支编号、撤销/重做、实时合法性检查、SVG 导出
- **导出**：Nyquist / Bode / 残差 / DRT / KK 图与逐点数据，CSV / xlsx / zip；会话快照 JSON 可保存与载入

## 目录

```
LS-EIS/
├── LS拟合.bat            绿色版启动入口（需要 runtime\ 嵌入式 Python）
├── LS拟合_debug.bat      同上，保留控制台便于排查
├── portable.flag         绿色版标记
├── requirements.txt
├── app/                  全部源码
│   ├── launcher.py           启动器：数据目录、旧数据迁移、起服务、开窗口
│   ├── spectrum_io.py        谱文件读写与格式识别
│   ├── ls_circuit.py         电路串编译
│   ├── ls_topo.py            拓扑树与求值
│   ├── ls_kk.py              Lin-KK 残差校验
│   ├── ls_diff.py            扩散元件（W / Ws / Wo）
│   └── panel/
│       ├── server.py             HTTP 服务入口与路由表
│       ├── panel_routes.py       HTTP 端点、快照与回收站
│       ├── panel_state.py        状态持久化/瘦身/启动恢复
│       ├── panel_store.py        结果载荷内容寻址存储（workspace/results/<hash>.json）
│       ├── panel_meta.py         结果元数据、候选与 adopt 判定
│       ├── panel_plot.py         出图与样式辅助
│       ├── panel_fitjob.py       上传解析与后台拟合任务
│       ├── panel_cache.py        按数据版本失效的出图/分析缓存
│       ├── fit_engine.py         拟合引擎兼容入口（原公开/私有名全部 re-export）
│       ├── fit_models.py         模型注册、族辅助与公共常量
│       ├── fit_core.py           数值配置、结果元数据与加权最小二乘
│       ├── fit_decide.py         残差诊断、采纳门与 BIC 排名
│       ├── fit_pipeline.py       拟合流水线与入口
│       ├── fit_route.py          指纹路由（AUTO 族：短名单 + 扩池）
│       ├── fit_cache.py          统一拟合缓存（内存 LRU + 默认开启的磁盘缓存）
│       ├── fit_coverage.py       覆盖合同：声明/评估/未评估 + claim（AUTO 结果带）
│       ├── model_registry.py     模型注册表：U0 声明全集/别名折叠/父子边与退化映射
│       ├── fit_sched.py          候选调度器：L0 全覆盖初筛 → 宽松晋级 → L1 生产拟合
│       ├── joint_fit.py          多谱联合分析：第一阶段共享拓扑/参数独立
│       ├── build_info.py         构建号（无 .git 时的版本兜底）
│       ├── circuit_builder.py    电路串 → 参数化模型
│       ├── circuit_draw.py       电路示意图（ZView 风格）
│       ├── na_family.py          n/a 族骨架注册
│       ├── x_family.py           x 族骨架注册
│       ├── per_arc_decision_v2.py 逐弧决策
│       ├── zarc_rc_reduction_integration.py  ZARC→R+CPE 归约
│       ├── register_mixed_models.py 跨族混合模型注册
│       ├── lit_lib.py            文献电路库
│       ├── drt_gaussian.py       DRT（Gaussian-RBF）
│       ├── export_data.py        批量导出
│       ├── figstyle.py           绘图样式
│       ├── panel.html            单页前端（结构）
│       ├── panel.css             面板样式
│       └── panel.js              面板脚本
└── packaging/            Inno Setup 打包脚本
    ├── ls_fit_installer.iss
    ├── ChineseSimplified.isl
    └── ls_fit.ico
```

## 运行

### 绿色版（推荐）

把本目录连同 `runtime\`（嵌入式 Python 3.10，不入库，约 284 MB）放在一起，双击 `LS拟合.bat`。

### 源码运行

需要 Python 3.10+：

```bash
pip install -r requirements.txt   # numpy / scipy / matplotlib
python app/launcher.py
```

可选依赖：

- `openpyxl` — 导出 xlsx
- `pywebview` — `launcher.py` 的原生窗口模式；不装则用 Edge/Chrome `--app` 窗口或默认浏览器

常用参数：`--port 8800` 指定端口，`--no-browser` 只起服务，`--default-browser` 走默认浏览器。

## 数据位置

绿色版与安装版统一把数据放在程序目录内，不写 `%LOCALAPPDATA%`：

```
data/workspace/   会话状态 state.json
data/results/     拟合结果
data/figures/     导出图片
data/logs/        panel.log
app/results/      会话快照 session_*.json
```

整个目录可拷走，谱和快照跟着走；删掉 `data\` 等于清空谱和结果。旧版写在
`%LOCALAPPDATA%\ls_fit` 的数据会在首次启动时自动复制一份过来（只拷不删）。

## 关闭

关浏览器窗口不会结束后台服务。请用面板里的关闭按钮（会触发 `/api/shutdown`），
或在任务管理器中结束对应的 `pythonw.exe` 进程后再重新启动。

## 打包

需要 Inno Setup 6 与 `runtime\` 嵌入式 Python：

```bash
ISCC.exe packaging\ls_fit_installer.iss
```

安装包只携带 `app\` 下的 `*.py`、`panel.html`、`panel.css`、`panel.js`（不含备份、缓存与运行数据），
图标 `packaging\ls_fit.ico` 已随仓库提供（`.gitattributes` 中标为 binary，不做换行转换）。

## 备注

`app/ls_kk.py` 作为库导入不依赖外部模块；直接当 CLI 跑（`python app/ls_kk.py x.csv`）
需要 `fit_store.load_spectrum_csv`，该模块不在本仓库。

## 说明

本仓库是 [bmdrt_fit](https://github.com/blwsh-1/bmdrt_fit)（MIT 许可）的最小二乘子集：
去掉了贝叶斯引擎与开发期的分析/报告产物，只保留可运行的面板程序与打包脚本。
需要贝叶斯 NUTS / bmdrt 全自动档请使用上游仓库。
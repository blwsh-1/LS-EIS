# LS-EIS

电化学阻抗谱（EIS）等效电路拟合面板：加权复数最小二乘引擎 + 浏览器界面。

绿色版（portable）形态，双击 `LS拟合.bat` 启动，浏览器自动打开 `http://127.0.0.1:8766`（端口占用时顺延，以日志为准）。

## 功能

- **三族电路骨架**：V（串联 K 个 ZARC 弧 × 扩散档）、NA（n/a 梯形嵌套）、P（并列多支路，支路内可再嵌套）
- **任意电路串**：`R+(Q|(R+(Q|R))|(R+L))` 这类表达式可直接编译成参数化模型并拟合
- **多起点 + 早停**：多个初值并行，收敛到同一盆地即提前停止
- **BIC 选模 + 硬门**：可辨识性体检（参数标准误、条件数、CPE 指数贴界、弧尾外推），不可采纳时返回 BIC 最优但标记剔除原因
- **DRT / Lin-KK**：Gaussian-RBF 弛豫时间分布、线性 Kramers-Kronig 残差校验
- **导出**：Bode / Nyquist / 残差 / DRT / KK 图，CSV / xlsx / zip

本仓库只含最小二乘引擎，不含贝叶斯 NUTS / bmdrt 全自动档。

## 目录

```
app/                     源码
  launcher.py              启动器（起服务、开窗口）
  spectrum_io.py           谱文件读写
  ls_circuit.py            电路串编译
  ls_topo.py               拓扑树与求值
  ls_kk.py                 Lin-KK 残差校验
  ls_diff.py               扩散元件（W / Ws / Wo）
  panel/
    server.py                HTTP 服务与 API
    fit_engine.py            拟合引擎（多起点 LS、BIC、硬门）
    circuit_builder.py       电路串 → 参数化模型
    circuit_draw.py          电路示意图
    na_family.py             n/a 族骨架注册
    lit_lib.py               文献电路库
    drt_gaussian.py          DRT
    export_data.py           批量导出
    figstyle.py              绘图样式
    panel.html               单页面板
packaging/               Inno Setup 打包脚本
data/                    会话数据（运行时生成，不入库）
runtime/                 嵌入式 Python 3.10（不入库，见下）
```

## 依赖

Python 3.10+。核心：

```
pip install -r requirements.txt
```

可选：

- `openpyxl` — 导出 xlsx
- `pywebview` — `launcher.py` 的应用窗口模式；不装则退回浏览器

`runtime/` 是打包用的嵌入式 Python（284 MB），不纳入仓库。本地运行直接用自己的 Python：

```bash
python app/launcher.py
```

## 打包

需要 Inno Setup 6：

```bash
ISCC.exe packaging\ls_fit_installer.iss
```

图标 `packaging/ls_fit.ico` 已随仓库提供（二进制，`.gitattributes` 里标了 `binary`，不做换行转换）。

## 数据位置

- 绿色版：`data/`（相对本目录）
- 安装版：`<安装目录>/data/`（与绿色版同一套，不再写 `%LOCALAPPDATA%\ls_fit`；
  旧版留在 `%LOCALAPPDATA%\ls_fit` 的数据由 `launcher.migrate_legacy()` 在首次启动时
  自动复制到 `data/` 与 `app/results/`，只拷不删）
- 会话快照：安装版 `<安装目录>/app/results/`（与旧版 `D:/EIS/LSFit/app/results` 同一位置），
  绿色版 `<绿色版目录>/data/app/results/`；由 launcher 通过 `BMDRT_FIT_RESULTS` 指定。

```
data/workspace/   会话状态
data/results/     拟合结果
data/figures/     导出图片
data/logs/        panel.log
app/results/      会话快照 session_*.json
```

整个目录可拷走；删掉 `data/` 等于清空谱和结果。

## 关闭

关浏览器窗口不会结束后台服务。请结束 `runtime\pythonw.exe` 进程（或任务管理器里对应的 Python 进程）后再启动。

## 备注

`app/ls_kk.py` 作为库导入不依赖外部模块；直接当 CLI 跑（`python app/ls_kk.py x.csv`）
需要 `fit_store.load_spectrum_csv`，该模块不在本仓库。

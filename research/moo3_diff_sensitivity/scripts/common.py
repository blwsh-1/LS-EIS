# -*- coding: utf-8 -*-
"""MoO3 14 条谱统一分析的共享工具：加载、元数据、哈希、绘图样式。

真实实验前提（固定，不得自行假设为独立平行实验）：
  OER 阶段：同一支电极、同一份电解液、未加苯乙烯，0.7→1.3 V 连续升压 7 条。
  体系切换：在原电极/原电解液中直接加苯乙烯，不换电极/电解液。
  环氧化阶段：加苯乙烯后直接测，0.7→1.3 V 连续升压 7 条。
  加苯乙烯后是否混匀/等待多久/是否稳态/两阶段间隔——均为未知，报告标注。
"""
from __future__ import annotations
import hashlib, re
from pathlib import Path
import numpy as np
import openpyxl

SRC = Path(r"C:\Users\chiyu\Desktop\MoO3\MoO3")
OUT = SRC / "moo3_full_analysis_20261214"
FIG = OUT / "figures"
GREEN_PANEL = r"D:\bmdrt_fit\LS拟合绿色版\app\panel"
ROOT = r"D:\bmdrt_fit"


def sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def parse_id(name: str):
    cond = "OER" if "OER" in name else ("环氧化" if "环氧化" in name else "?")
    m = re.search(r"(\d+(?:\.\d+)?)V", name)
    pot = float(m.group(1)) if m else float("nan")
    return cond, pot


def load(fp):
    """返回 dict：f, zre, nzim(表列 -Z''), z(=zre-1j*nzim), zmod, nph, time。"""
    wb = openpyxl.load_workbook(fp, data_only=True)
    ws = wb[wb.sheetnames[0]]
    rows = list(ws.iter_rows(values_only=True))
    hdr = rows[0]
    data = [r for r in rows[1:] if r[0] is not None]
    f = np.array([float(r[1]) for r in data])
    zre = np.array([float(r[2]) for r in data])
    nzim = np.array([float(r[3]) for r in data])
    zmod = np.array([float(r[4]) for r in data])
    nph = np.array([float(r[5]) for r in data])
    tim = np.array([float(r[6]) for r in data])
    z = zre - 1j * nzim
    o = np.argsort(f)
    return dict(name=Path(fp).stem, hdr=hdr, f=f[o], zre=zre[o], nzim=nzim[o],
                zmod=zmod[o], nph=nph[o], time=tim[o], z=z[o],
                raw_f=f, raw_zre=zre, raw_nzim=nzim)


def all_spectra():
    files = sorted(SRC.glob("MoO3-*.xlsx"))
    out = []
    for fp in files:
        d = load(fp)
        d["cond"], d["pot"] = parse_id(d["name"])
        d["file"] = str(fp)
        d["sha256"] = sha256(fp)
        out.append(d)
    return out


def style():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["figure.dpi"] = 110
    plt.rcParams["savefig.dpi"] = 130
    return plt


COND_COLOR = {"OER": "#1f77b4", "环氧化": "#d62728"}

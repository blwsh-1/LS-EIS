# -*- coding: utf-8 -*-
"""新真实谱（research/real_eis，2026-12-23 入库）的代表性子集与加载器。

全库 1740 条来自 5 个 Zenodo 来源（见 research/real_eis/SOURCES.json）：
  - zenodo_3633835  : LCO/graphite 扣式电池，state I–IX × 25/35/45 °C，0.02 Hz–20 kHz，60 点
  - zenodo_15422339 : 54 只 21700 NMC811（SoC 30%"），0.05 Hz–10 kHz，44 点
  - zenodo_24564758 : 10 F EDLC 超级电容，0.1 Hz–10 kHz，4 条
  - zenodo_15528138 : 16-cell 模组（Gamry），0.1 Hz–10 kHz、22–26 点（2026-12-25 修复列偏移后实测）
  - zenodo_15795175 : 生物阻抗汇编 1457 条（1 Hz–6.3 MHz），超出电池 EIS 域，仅作压力样本

子集（22 条）：电池谱 18 条（qick view 覆盖 state/温度/老化前后/单体离散）+ 超容 2 + 模组 2
（窗口不足样本）+ 生物阻抗 2（域外压力样本）。只读，不修改原数据。

数据口径：standard CSV 列 f_Hz, Z_re, Z_im，容性 Z_im < 0（与 state.json 一致），
调用方用 z = zre + 1j*zim（不是 -1j*zim）。
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REAL_EIS = ROOT / 'research' / 'real_eis'
STD = REAL_EIS / 'standard'

SRC_SHORT = {
    'zenodo_3633835': 'z3633835',
    'zenodo_15422339': 'z15422339',
    'zenodo_24564758': 'z24564758',
    'zenodo_15528138': 'z15528138',
    'zenodo_15795175': 'z15795175',
}

SUBSET = [
    # --- LCO/graphite 扣电（state × 温度 × 老化前后） ---
    ('zenodo_3633835', 'EIS_state_I_25C08__first', 'LCO state-I 25C first（已闭合弧，峰不在 fmin）'),
    ('zenodo_3633835', 'EIS_state_II_25C01__first', 'LCO state-II 25C first'),
    ('zenodo_3633835', 'EIS_state_III_25C01__first', 'LCO state-III 25C first（−Im 峰贴 fmin）'),
    ('zenodo_3633835', 'EIS_state_III_25C01__last', 'LCO state-III 25C last（老化后）'),
    ('zenodo_3633835', 'EIS_state_III_45C02__first', 'LCO state-III 45C first'),
    ('zenodo_3633835', 'EIS_state_IV_35C02__first', 'LCO state-IV 35C first'),
    ('zenodo_3633835', 'EIS_state_V_25C02__first', 'LCO state-V 25C first'),
    ('zenodo_3633835', 'EIS_state_VII_25C07__first', 'LCO state-VII 25C first（−Im 幅值大）'),
    ('zenodo_3633835', 'EIS_state_IX_35C01__first', 'LCO state-IX 35C first'),
    ('zenodo_3633835', 'EIS_state_VI_25C42__first', 'LCO state-VI 25C42 first（最长老化编号）'),
    # --- 54 只 21700 NMC811 单体（按编号分散抽样） ---
    ('zenodo_15422339', 'ID01', '21700 NMC811 #01'),
    ('zenodo_15422339', 'ID10', '21700 NMC811 #10'),
    ('zenodo_15422339', 'ID20', '21700 NMC811 #20'),
    ('zenodo_15422339', 'ID30', '21700 NMC811 #30'),
    ('zenodo_15422339', 'ID40', '21700 NMC811 #40'),
    ('zenodo_15422339', 'ID54', '21700 NMC811 #54'),
    # --- EDLC 超容 ---
    ('zenodo_24564758', '20260522_1520_INRIM_Brand1_10F_3_EIS_pot_0V30_65C_4k4_963',
     '10F EDLC 0.30 V'),
    ('zenodo_24564758', '20260522_1520_INRIM_Brand1_10F_3_EIS_pot_2V70_65C_4k4_965',
     '10F EDLC 2.70 V'),
    # --- 16-cell 模组（0.1 Hz–10 kHz，22–26 点） ---
    ('zenodo_15528138', 'RECIRCULATE_cell_01_2Arms_072_cycles',
     'RECIRCULATE 模组 cell01 072 cycles'),
    ('zenodo_15528138', 'RECIRCULATE_cell_01_970_CYCLES',
     'RECIRCULATE 模组 cell01 970 cycles'),
    # --- 域外压力样本（生物阻抗） ---
    ('zenodo_15795175', 'ID0001', '生物阻抗 ID0001（1.9e4–6.3e6 Hz）'),
    ('zenodo_15795175', 'ID1275', '生物阻抗 ID1275（5–1000 Hz）'),
]


def _read(path):
    f, zre, zim = [], [], []
    with open(path, encoding='utf-8') as fh:
        for row in csv.DictReader(fh):
            f.append(float(row['f_Hz']))
            zre.append(float(row['Z_re']))
            zim.append(float(row['Z_im']))
    return f, zre, zim


def tag_of(source, sid):
    return f"{SRC_SHORT.get(source, source)}:{sid}"


def load_subset():
    man = json.loads((REAL_EIS / 'manifest.json').read_text(encoding='utf-8'))
    idx = {s['id']: s for s in man['spectra']}
    out = []
    for source, sid, note in SUBSET:
        s = idx[sid]
        p = STD / s['path']
        f, zre, zim = _read(p)
        out.append(dict(tag=tag_of(source, sid), source=source, id=sid,
                        path=str(p.relative_to(ROOT)), note=note,
                        f=f, zre=zre, zim=zim,
                        n_points=len(f), f_min=min(f), f_max=max(f)))
    return out


if __name__ == '__main__':
    rows = load_subset()
    for r in rows:
        print('%-26s n=%3d f=[%.4g,%.4g]  %s'
              % (r['tag'], r['n_points'], r['f_min'], r['f_max'], r['note']))
    print('total', len(rows))

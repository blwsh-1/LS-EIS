"""将已下载的公开真实 EIS 数据统一为标准格式（供 LS-EIS 面板直接导入）。

输出约定：
- 列：f_Hz, Z_re, Z_im（频率降序，容性虚部 Z_im < 0，与面板默认一致）
- 原始文件全部保留在 raw/，不做任何修改；符号翻转只发生在 standard/ 中
- manifest.json 记录每条谱的来源、原始符号、点数、频率与阻抗范围

运行：python research/real_eis/convert.py
"""
from __future__ import annotations

import csv
import json
import zipfile
from pathlib import Path

import numpy as np
from scipy.io import loadmat

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw"
STD = ROOT / "standard"

SOURCES = {
    "zenodo_3633835": {
        "title": "EIS data (Identifying degradation patterns of lithium ion batteries from impedance spectroscopy using machine learning)",
        "doi": "10.5281/zenodo.3633835",
        "paper": "Zhang, Y., Tang, Q., Zhang, Y. et al. Nat. Commun. 11, 1706 (2020)",
        "license": "CC BY 4.0",
        "kind": "experimental",
        "sample": "Commercial LCO/graphite Li-ion cells, 25/35/45 C, states I-IX",
        "freq_range_hz": [0.02, 20004.45],
        "points_per_spectrum": 60,
        "original_im_sign": "positive capacitive (Z = R + jX convention)",
        "im_sign_converted": True,
        "note": "Each txt stacks 60-point spectra; first and last spectrum of every txt exported (full export via export_nature_all.py).",
    },
    "zenodo_15422339": {
        "title": "EIS data of 54 21700 cells",
        "doi": "10.5281/zenodo.15422339",
        "paper": "Keysight SL1007A Scienlab, 21700 NMC811 cells at SoC 30%, galvanostatic mode",
        "license": "CC BY 4.0",
        "kind": "experimental",
        "sample": "54 cylindrical 21700 NMC811 Li-ion cells, SoC 30%",
        "freq_range_hz": [0.01, 10000],
        "points_per_spectrum": None,
        "original_im_sign": "negative capacitive",
        "im_sign_converted": False,
        "note": "Original CSV columns Frequency_Hz, Real_Ohm, Imag_Ohm.",
    },
    "zenodo_15528138": {
        "title": "EIS data of cycled module from RECIRCULATE project",
        "doi": "10.5281/zenodo.15528138",
        "paper": "RECIRCULATE project, Gamry Reference 3000 galvanostatic EIS",
        "license": "CC BY 4.0",
        "kind": "experimental",
        "sample": "16-cell module, 0/300/600/700/970 cycles, 3.7 V, 20 C, 2 A rms",
        "freq_range_hz": [0.1, 10000],
        "points_per_spectrum": None,
        "original_im_sign": "negative capacitive",
        "im_sign_converted": False,
        "note": "Gamry .DTA ZCURVE TABLE parsed (Pt, Time, Freq, Zreal, Zimag, ...).",
    },
    "zenodo_24564758": {
        "title": "INRIM_Brand1_10F_3_65C_4k4_EDLC_single (MetSuperCap)",
        "doi": "10.5281/zenodo.24564758",
        "paper": "INRIM MetSuperCap project, EURAMET 23IND04",
        "license": "CC BY 4.0",
        "kind": "experimental",
        "sample": "10 F EDLC supercapacitor, 65 C, potentiostatic EIS at 0.30/1.50/1.50b/2.70 V, includes std(R)/std(X)",
        "freq_range_hz": [0.01, 10001],
        "points_per_spectrum": None,
        "original_im_sign": "positive capacitive (X/ohm column)",
        "im_sign_converted": True,
        "note": "4 EIS txt files; aux/preview/DC files excluded.",
    },
    "zenodo_15795175": {
        "title": "Single dispersion EIS measurements: a compilation",
        "doi": "10.5281/zenodo.15795175",
        "paper": "Compilation of bioimpedance measurements from Ayllon et al., DeLorenzo et al., Dell'Osa et al., Gonzalez Correa et al. et al.",
        "license": "CC BY 4.0",
        "kind": "experimental",
        "sample": "Human/vegetable/meat/animal/agar phantom, Solartron / Zurich HF2IS / ImpediMed / Xitron",
        "freq_range_hz": [1, 6283200],
        "points_per_spectrum": None,
        "original_im_sign": "negative capacitive",
        "im_sign_converted": False,
        "note": "MATLAB struct 'registros' (1457 records); eis matrix columns = [f, Re, Im, |Z|, phase].",
    },
}


def clean(f: np.ndarray, re: np.ndarray, im: np.ndarray, flip: bool):
    """清理、去重、排序；返回 (f, re, im) 或 None。"""
    a = np.column_stack([np.asarray(f, float), np.asarray(re, float), np.asarray(im, float)])
    a = a[np.isfinite(a).all(axis=1) & (a[:, 0] > 0)]
    if len(a) < 8:
        return None
    # 按频率降序（常规 EIS 扫描顺序），同频率取最后一个
    a = a[np.argsort(-a[:, 0])]
    _, idx = np.unique(a[:, 0], return_index=True)
    a = a[np.sort(idx)]
    if len(a) < 8:
        return None
    if flip:
        a[:, 2] = -a[:, 2]
    return a[:, 0], a[:, 1], a[:, 2]


def write_spectrum(rel: str, arr, src: str, origin: str, extra: dict | None = None,
                   base: Path | None = None) -> dict:
    f, re, im = arr
    p = (base or STD) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["f_Hz", "Z_re", "Z_im"])
        for x, y, z in zip(f, re, im):
            w.writerow([f"{x:.10g}", f"{y:.12g}", f"{z:.12g}"])
    rec = {
        "id": p.stem,
        "source": src,
        "origin_file": origin,
        "path": rel,
        "n_points": int(len(f)),
        "f_min_hz": float(f.min()),
        "f_max_hz": float(f.max()),
        "zre_range_ohm": [float(re.min()), float(re.max())],
        "zim_range_ohm": [float(im.min()), float(im.max())],
        "im_sign_converted": SOURCES[src]["im_sign_converted"],
    }
    if extra:
        rec.update(extra)
    return rec


def convert_15422339():
    recs = []
    d = RAW / "zenodo_15422339"
    for p in sorted(d.glob("ID*.csv")):
        with p.open(encoding="utf-8", newline="") as fh:
            rows = list(csv.reader(fh))
        head = rows[0]
        i_f = head.index("Frequency_Hz")
        i_re = head.index("Real_Ohm")
        i_im = head.index("Imag_Ohm")
        body = [r for r in rows[1:] if len(r) >= 3]
        a = clean([r[i_f] for r in body], [r[i_re] for r in body], [r[i_im] for r in body], False)
        if a:
            recs.append(write_spectrum(f"zenodo_15422339/{p.stem}.csv", a, "zenodo_15422339", p.name))
    return recs


def convert_24564758():
    recs = []
    d = RAW / "zenodo_24564758"
    for p in sorted(d.glob("*EIS*.txt")):
        if p.name.endswith("_aux.txt"):
            continue
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        data = []
        for ln in lines[1:]:
            parts = ln.replace(",", "\t").split()
            if len(parts) >= 3:
                try:
                    data.append([float(parts[0]), float(parts[1]), float(parts[2])])
                except ValueError:
                    pass
        a = np.array(data, float)
        if len(a) >= 8:
            out = clean(a[:, 0], a[:, 1], a[:, 2], True)
            if out:
                recs.append(write_spectrum(f"zenodo_24564758/{p.stem}.csv", out,
                                           "zenodo_24564758", p.name))
    return recs


def convert_15528138():
    recs = []
    d = RAW / "zenodo_15528138"
    for p in sorted((x for x in d.iterdir() if x.suffix.lower() == ".dta"), key=lambda x: x.name.lower()):
        lines = p.read_text(encoding="latin1").splitlines()
        start = None
        for i, ln in enumerate(lines):
            if ln.startswith("ZCURVE\tTABLE"):
                start = i + 3
                break
        if start is None:
            continue
        cols = []
        for ln in lines[start:]:
            if not ln.strip():
                break
            # Gamry DTA 的 ZCURVE 数据行有前导 tab：split("\t") 后
            # parts[0]=''、[1]=Pt、[2]=Time(s)、[3]=Freq(Hz)、[4]=Zreal、[5]=Zimag。
            # 旧版误取 [2],[3],[4]（Time/Freq/Zreal）→ f 实为秒、Zre 实为频率。
            parts = ln.split("\t")
            if len(parts) < 6:
                continue
            try:
                cols.append([float(parts[3]), float(parts[4]), float(parts[5])])
            except ValueError:
                continue
        a = np.array(cols, float)
        if len(a) >= 8:
            out = clean(a[:, 0], a[:, 1], a[:, 2], False)
            if out:
                recs.append(write_spectrum(f"zenodo_15528138/{p.stem}.csv", out,
                                           "zenodo_15528138", p.name))
    return recs


def convert_15795175():
    recs = []
    p = RAW / "zenodo_15795175" / "registros_EIS.mat"
    m = loadmat(str(p), squeeze_me=False)
    rows = m["registros"][0]
    device_map = {"0": "none", "1": "Solartron", "2": "Zurich HF2IS",
                  "3": "ImpediMed", "4": "Xitron"}
    sample_map = {"0": "none", "1": "human", "2": "vegetable", "3": "meat",
                  "4": "animal", "5": "AgarAgarPhantom"}
    for r in rows:
        def g(k):
            v = r[k]
            try:
                x = v[0, 0]
                return str(x[0]) if isinstance(x, np.ndarray) and x.size else str(x)
            except Exception:
                return "?"
        e = np.asarray(r["eis"], float)
        if e.ndim != 2 or e.shape[1] < 3:
            continue
        out = clean(e[:, 0], e[:, 1], e[:, 2], False)
        if out:
            sid = "ID" + g("id").zfill(4)
            recs.append(write_spectrum(f"zenodo_15795175/{sid}.csv", out,
                                       "zenodo_15795175", "registros_EIS.mat",
                                       {"record_id": g("id"), "device": device_map.get(g("device"), g("device")),
                                        "sample": sample_map.get(g("sample"), g("sample")),
                                        "origin": g("origin")}))
    return recs


def nature_spectra_from_zip(z: zipfile.ZipFile, name: str):
    """把单个 txt 切为 60 点/谱（通过高频复位校验）。"""
    raw = z.read(name).decode("utf-8", "replace")
    rows = []
    for ln in raw.splitlines():
        if not ln.strip():
            continue
        try:
            rows.append([float(x) for x in ln.split()])
        except ValueError:
            continue  # 跳过表头行（time/s cycle number freq/Hz Re(Z)/Ohm ...）
    a = np.array(rows, float)
    if a.ndim != 2 or a.shape[1] < 5 or len(a) < 60:
        return []
    f = a[:, 2]
    resets = np.where(f[1:] > f[:-1] * 2)[0] + 1
    step = int(np.median(np.diff(resets))) if len(resets) > 2 else 60
    bounds = [0] + resets.tolist() + [len(a)]
    out = []
    for i in range(len(bounds) - 1):
        s, e = bounds[i], bounds[i + 1]
        if 40 <= (e - s) <= 80 or (i == len(bounds) - 2 and e - s >= 30):
            out.append(a[s:e])
    if not out and len(a) % 60 == 0:
        out = [a[i:i + 60] for i in range(0, len(a), 60)]
    return out


def convert_3633835(max_per_file: int = 2):
    recs = []
    file_stats = []
    zp = RAW / "zenodo_3633835_EIS_data.zip"
    with zipfile.ZipFile(zp) as z:
        names = sorted(n for n in z.namelist() if n.startswith("EIS data/") and n.endswith(".txt"))
        for idx, name in enumerate(names):
            sp = nature_spectra_from_zip(z, name)
            file_stats.append({"origin_file": name, "n_spectra": len(sp)})
            if not sp:
                continue
            picks = [0, len(sp) - 1] if max_per_file == 2 else list(range(min(max_per_file, len(sp))))
            for k, j in enumerate(dict.fromkeys(picks)):
                a = sp[j]
                out = clean(a[:, 2], a[:, 3], a[:, 4], True)
                if out:
                    tag = "first" if j == 0 else ("last" if j == len(sp) - 1 else f"s{j}")
                    recs.append(write_spectrum(
                        f"zenodo_3633835/{Path(name).stem}__{tag}.csv", out,
                        "zenodo_3633835", name,
                        {"spectrum_index": j, "n_spectra_in_file": len(sp),
                         "cell_state": Path(name).stem}))
            if idx % 20 == 0:
                print("  nature", idx, "/", len(names), flush=True)
    return recs, file_stats


def main():
    STD.mkdir(parents=True, exist_ok=True)
    all_recs = []
    for fn in (convert_15422339, convert_24564758, convert_15528138, convert_15795175):
        r = fn()
        print(fn.__name__, len(r), flush=True)
        all_recs += r
    r, stats = convert_3633835(2)
    print("convert_3633835", len(r), flush=True)
    all_recs += r
    SOURCES["zenodo_3633835"]["n_source_txt_files"] = len(stats)
    SOURCES["zenodo_3633835"]["n_total_spectra_in_zip"] = sum(s["n_spectra"] for s in stats)
    (ROOT / "SOURCES.json").write_text(json.dumps(SOURCES, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest = {
        "convention": "f_Hz,Z_re,Z_im; capacitive Z_im < 0; frequency descending",
        "software": "LS-EIS (app/spectrum_io.py compatible)",
        "total_spectra": len(all_recs),
        "spectra": all_recs,
        "nature_source_files": stats,
    }
    (ROOT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print("TOTAL", len(all_recs), flush=True)
    for src in SOURCES:
        sub = [x for x in all_recs if x["source"] == src]
        pts = [x["n_points"] for x in sub]
        print(f"  {src}: {len(sub)} spectra, points {min(pts) if pts else 0}-{max(pts) if pts else 0}")


if __name__ == "__main__":
    main()

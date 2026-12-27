"""按需导出 Zenodo 3633835（Nature Commun. 2020）中全部约 19,600 条真实 EIS 谱。

默认导出到 research/real_eis/standard_full/zenodo_3633835/（不覆盖精选集 standard/）。
用法：
    python research/real_eis/export_nature_all.py
    python research/real_eis/export_nature_all.py --limit 500
"""
from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path

from convert import RAW, ROOT, SOURCES, clean, nature_spectra_from_zip, write_spectrum


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="最多导出的谱数（0=全部）")
    ap.add_argument("--out", default="standard_full/zenodo_3633835")
    args = ap.parse_args()

    out_dir = ROOT / args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    recs = []
    zp = RAW / "zenodo_3633835_EIS_data.zip"
    with zipfile.ZipFile(zp) as z:
        names = sorted(n for n in z.namelist() if n.startswith("EIS data/") and n.endswith(".txt"))
        for idx, name in enumerate(names):
            spectra = nature_spectra_from_zip(z, name)
            for j, a in enumerate(spectra):
                arr = clean(a[:, 2], a[:, 3], a[:, 4], True)
                if not arr:
                    continue
                rel = str(out_dir.relative_to(ROOT) / f"{Path(name).stem}__s{j:03d}.csv")
                recs.append(write_spectrum(rel, arr, "zenodo_3633835", name,
                                           {"spectrum_index": j, "n_spectra_in_file": len(spectra)},
                                           base=ROOT))
                if args.limit and len(recs) >= args.limit:
                    break
            if idx % 20 == 0:
                print("  file", idx, "/", len(names), "spectra", len(recs), flush=True)
            if args.limit and len(recs) >= args.limit:
                break
    (out_dir / "manifest.json").write_text(
        json.dumps({"source": SOURCES["zenodo_3633835"], "n_exported": len(recs),
                    "convention": "f_Hz,Z_re,Z_im; capacitive Z_im<0", "spectra": recs},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    print("exported", len(recs), "->", out_dir)


if __name__ == "__main__":
    main()

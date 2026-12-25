# -*- coding: utf-8 -*-
"""修复 convert.py 的 zenodo_15528138 列偏移后，只重导该源 49 条并更新 manifest。

- 不改其它来源的任何输出；
- 旧（错列）manifest 条目先存 research/synth_bank/real_eis_15528138_manifest_before_fix.json 供对照；
- 重新调用 convert.convert_15528138() 覆盖 research/real_eis/standard/zenodo_15528138/*.csv，
  然后把 manifest.json 中 source == zenodo_15528138 的条目整体替换为新记录。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REAL = ROOT / 'research' / 'real_eis'
MANIFEST = REAL / 'manifest.json'
BACKUP = ROOT / 'research' / 'synth_bank' / 'real_eis_15528138_manifest_before_fix.json'
SRC = 'zenodo_15528138'


def main():
    sys.path.insert(0, str(REAL))
    import convert
    doc = json.loads(MANIFEST.read_text(encoding='utf-8'))
    old = [x for x in doc['spectra'] if x.get('source') == SRC]
    if not BACKUP.exists():
        BACKUP.write_text(json.dumps(old, ensure_ascii=False, indent=1), encoding='utf-8')
    t0 = time.time()
    new = convert.convert_15528138()
    new_ids = {x['id'] for x in new}
    old_ids = {x['id'] for x in old}
    assert new_ids == old_ids, (len(new_ids), len(old_ids), sorted(old_ids - new_ids)[:3], sorted(new_ids - old_ids)[:3])
    assert len(new) == 49, len(new)
    spectra = []
    replaced = False
    for x in doc['spectra']:
        if x.get('source') == SRC:
            if not replaced:
                spectra.extend(new)
                replaced = True
        else:
            spectra.append(x)
    doc['spectra'] = spectra
    doc['total_spectra'] = len(spectra)
    doc['last_fix'] = dict(source=SRC, date=time.strftime('%Y-%m-%d %H:%M:%S'),
                           note='ZCURVE TABLE columns corrected: f=parts[3], Zre=parts[4], Zim=parts[5] (leading tab)')
    MANIFEST.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding='utf-8')
    # 汇总
    pts = [x['n_points'] for x in new]
    fmins = [x['f_min_hz'] for x in new]
    fmaxs = [x['f_max_hz'] for x in new]
    print('re-exported', len(new), 'secs', round(time.time() - t0, 1))
    print('n_points', min(pts), '-', max(pts), '| f_min', min(fmins), '-', max(fmins),
          '| f_max', min(fmaxs), '-', max(fmaxs))
    print('old f range (was Time):', min(x['f_min_hz'] for x in old), '-', max(x['f_max_hz'] for x in old))
    print('sample', new[0])


if __name__ == '__main__':
    main()

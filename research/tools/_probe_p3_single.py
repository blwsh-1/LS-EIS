import sys, json, time
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import numpy as np
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT/'research'/'tools'), str(ROOT/'app'/'panel'), str(ROOT/'app')]

def run(tag):
    import moo3_d4_boundary as mb, fit_models as fm, fit_core as fc
    s = mb.load_spectra()[tag]
    f = np.asarray(s['f'], float); z = np.asarray(s['zre'], float) - 1j*np.asarray(s['nzim'], float)
    w = 2*np.pi*f
    best = None
    for seed in (0, 1, 2):
        out = fc.fit_one(w, z, 'P-3arcRL', n_starts=40, seed=seed, diag=True)
        if best is None or out['rss_w'] < best['rss_w']:
            best = out
    pn = list(fm.MODELS['P-3arcRL']['param_names'])
    return dict(tag=tag, bic=float(best['bic']), rss_w=float(best['rss_w']),
                rwp=float(np.sqrt(best['rss_w']/float(np.sum(np.abs(z*fc._weights_for_z(z))**2)))*100),
                rel_se={k: float(v) for k, v in (best.get('rel_se') or {}).items()},
                params={k: float(v) for k, v in zip(pn, best['p'])},
                frac_best=best.get('frac_best'),
                rs_at_lo=bool(best.get('rs_at_lo')), arc_at_lo=best.get('arc_at_lo'),
                max_corr=best.get('max_corr'), cond_number=best.get('cond_number'))

if __name__ == '__main__':
    tags = ['MoO3-OER-%.1fV' % x for x in (0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.3)] + \
           ['MoO3-环氧化-0.7V', 'MoO3-环氧化-0.8V', 'MoO3-环氧化-0.9V', 'MoO3-环氧化-1V', 'MoO3-环氧化-1.1V', 'MoO3-环氧化-1.2V', 'MoO3-环氧化-1.3V']
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=7) as ex:
        rows = list(ex.map(run, tags))
    (ROOT/'research'/'synth_bank'/'_probe_p3_single.json').write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
    for r in rows:
        print(r['tag'], 'rwp=%.3f'%r['rwp'], 'bic=%.1f'%r['bic'], 'frac=%.2f'%r['frac_best'],
              'Rs=%.2f'%r['params']['Rs'], 'n=', [round(r['params'][k],3) for k in ('n1','n2','n3')],
              'relRs=%.2f'%r['rel_se'].get('Rs', float('nan')), 'rs_at_lo', r['rs_at_lo'])
    print('wall %.0f' % (time.time()-t0))

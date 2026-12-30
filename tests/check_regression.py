"""Fast offline regression check for tcwindprofile, run by deploy.sh.

Checks that:

  * run_full_wind_model() on four fixed cases gives the reference Rmax, R0,
    Pmin and profile peak (REFERENCE, from v2.2.0)
  * with apply_bias_adj=False it still gives the v2.1.3 numbers (REFERENCE_213)
  * the pressure profile is finite everywhere and never exceeds Penv
  * verbose=False prints nothing and verbose=True still prints
  * the CK22 Eq. 8 blend is continuous and increasing, and the 0.9*R34 cap works
  * invalid inputs raise ValueError and an overshooting profile warns

If you change the model ON PURPOSE, this check fails and prints the new
numbers: paste them into REFERENCE and say so in CHANGELOG.md.

Usage:  python3 tests/check_regression.py      (from the repo root or tests/)
"""
import contextlib
import io
import os
import sys
import warnings

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import numpy as np
from tcwindprofile import TCWindProfileWarning
from tcwindprofile.windprofile import generate_wind_profile
from tcwindprofile.windprofile_all import run_full_wind_model
from tcwindprofile.tc_rmax_estimatefromR34kt import predict_Rmax_from_R34kt

KT = 0.5144444
CASES = [
    dict(VmaxNHC_kt=100, Vtrans_kt=0,  R34kt_quadmean_nautmi=145, lat=20, Penv_mb=1008),
    dict(VmaxNHC_kt=100, Vtrans_kt=0,  R34kt_quadmean_nautmi=145, lat=20, Penv_mb=1008, Rmax_km=30),
    dict(VmaxNHC_kt=60,  Vtrans_kt=15, R34kt_quadmean_nautmi=90,  lat=35, Penv_mb=1012),
    dict(VmaxNHC_kt=140, Vtrans_kt=10, R34kt_quadmean_nautmi=120, lat=15, Penv_mb=1010, Rmax_km=15),
]

# (Rmax_km, R0_km, Pmin_mb, max of vv_ms)
REFERENCE = [                    # v2.2.0 default (CK22 Eq. 8 blended in over 40-80 km)
    (38.140297, 1144.45994,  948.507783, 51.390087),
    (30.0,      1179.394464, 948.507783, 51.44444),
    (56.479416, 727.757891,  988.036241, 26.618264),
    (15.0,      1294.274857, 928.583942, 69.192772),
]
REFERENCE_213 = [                # v2.1.3, = apply_bias_adj=False
    (38.140297, 1144.45994,  948.507783, 51.390087),
    (30.0,      1179.394464, 948.507783, 51.44444),
    (54.534369, 732.033228,  988.036241, 26.609031),
    (15.0,      1294.274857, 928.583942, 69.192772),
]
RTOL = 1e-5
failures = []


def run(case, verbose=False, **kw):
    buf = io.StringIO()
    with warnings.catch_warnings(), contextlib.redirect_stdout(buf):
        warnings.simplefilter('ignore')
        r = run_full_wind_model(**case, verbose=verbose, **kw)
    return r, buf.getvalue()


def compare(label, refs, **kw):
    got = []
    for i, (case, ref) in enumerate(zip(CASES, refs)):
        r, printed = run(case, **kw)
        vals = (float(r['Rmax_km']), float(r['R0_km']), float(r['Pmin_mb']), float(np.nanmax(r['vv_ms'])))
        got.append(tuple(round(v, 6) for v in vals))
        for name, v, v0 in zip(('Rmax_km', 'R0_km', 'Pmin_mb', 'max vv_ms'), vals, ref):
            if not np.isclose(v, v0, rtol=RTOL, atol=0):
                failures.append(f'{label} case {i}: {name} = {v:.6f}, reference {v0:.6f}')
        if printed.strip():
            failures.append(f'{label} case {i}: verbose=False printed:\n{printed}')
        pp = np.asarray(r['pp_mb'])
        if not np.all(np.isfinite(pp)):
            failures.append(f'{label} case {i}: pressure profile has non-finite values')
        elif np.nanmax(pp) > case['Penv_mb'] + 1e-6:
            failures.append(f'{label} case {i}: pressure exceeds Penv')
    return got


def expect_error(label, fn):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            fn()
        failures.append(f'{label}: no ValueError')
    except ValueError:
        pass


def main():
    got = compare('default', REFERENCE)
    compare('apply_bias_adj=False', REFERENCE_213, apply_bias_adj=False)

    _, printed = run(CASES[0], verbose=True)
    if not printed.strip():
        failures.append('verbose=True printed nothing')

    # Eq. 8 blend: continuous and increasing in R34kt; unchanged below 40 km
    r34 = np.linspace(50, 700, 600)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        adj = np.array([predict_Rmax_from_R34kt(60 * KT, x, 25) for x in r34])
        raw = np.array([predict_Rmax_from_R34kt(60 * KT, x, 25, apply_bias_adj=False) for x in r34])
    if not np.all(np.diff(adj) > 0):
        failures.append('bias-adjusted Rmax is not increasing with R34kt')
    if np.max(np.diff(adj)) > 5 * np.max(np.diff(raw)):
        failures.append('bias-adjusted Rmax jumps')
    if not np.allclose(adj[raw <= 40], raw[raw <= 40]):
        failures.append('bias adjustment changed Rmax below 40 km')
    # cap at 0.9*R34kt, with a warning
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        capped = predict_Rmax_from_R34kt(35 * KT, 900, 40)
    if not np.isclose(capped, 810) or not any(issubclass(x.category, TCWindProfileWarning) for x in w):
        failures.append(f'Rmax cap at 0.9*R34kt not applied/warned (got {capped:.1f} km)')

    # invalid inputs raise (all of these fail before the radius grid is built)
    expect_error('Vmaxmean = 33 kt', lambda: generate_wind_profile(33 * KT, 60, 150, 30))
    expect_error('Rmax = R34kt', lambda: generate_wind_profile(40 * KT, 300, 300, 30))
    expect_error('Raa < Rmax', lambda: generate_wind_profile(40 * KT, 276, 300, 30))
    expect_error('Mmax > M34kt', lambda: generate_wind_profile(100 * KT, 190, 200, 20))
    expect_error('run_full Vmaxmean < 34 kt', lambda: run_full_wind_model(35, 19, 100, 30, 1010))
    # overshoot outside Rmax warns (Irene 1999, 19 Oct 00Z)
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        generate_wind_profile(41.5 * KT, 43 * 1.852, 244 * 1.852, 41.5)
    if not any(issubclass(x.category, TCWindProfileWarning) for x in w):
        failures.append('no TCWindProfileWarning for a profile that rises outside Rmax')
    # ...and a normal storm does not warn about anything
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        run_full_wind_model(100, 0, 145, 20, 1008)
    if w:
        failures.append('warnings for a normal storm: ' + '; '.join(str(x.message)[:80] for x in w))

    if failures:
        print('FAILED:\n  ' + '\n  '.join(failures))
        print('\nIf the change is intended, the new default reference values are:')
        for g in got:
            print(f'    {g},')
        sys.exit(1)
    print(f'ok: {len(CASES)} cases match the reference (and v2.1.3 with apply_bias_adj=False); '
          'bias adjustment, cap, input checks and warnings behave')


if __name__ == '__main__':
    main()

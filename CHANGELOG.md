# Changelog

All notable changes to tcwindprofile will be documented in this file.
Entries before 2.1.3 were reconstructed from the git history and PyPI upload
dates on 2026-11-28.

## [Unreleased]

### Changed (repository)

- `tests.yml` tests Python 3.10 and 3.13. GitHub's ubuntu-latest (Ubuntu
  26.04) no longer provides 3.9, so the 3.9 job failed for the 2.2.0 push
  (the package itself passed on 3.13, and in a clean install from PyPI).
  It also uses actions/checkout@v7 and setup-python@v7 (Node 24), as
  tcviewer does, which ends the Node 20 deprecation warnings.

## [2.2.0] - 2026-12-30

Version 2.2.0: the default estimated Rmax changes for storms whose
unadjusted Rmax is above 40 km (see the first item).
`apply_bias_adj=False` reproduces 2.1.3.

### Changed

- **The CK22 Eq. 8 bias adjustment is now applied** when Rmax is estimated
  from R34kt. It was computed but never returned (since at least 2.1.2). It
  is blended in linearly, from no adjustment at an unadjusted Rmax of 40 km
  to the full `(Rmax - 9.02)/0.76` at 80 km. Switching it on at 60 km, as the
  old code comment suggested, would make Rmax jump from 60 to 67 km. The
  result is capped at 0.9 x R34kt, with a warning. New keyword
  `apply_bias_adj` (default True) on `predict_Rmax_from_R34kt` and
  `run_full_wind_model`. Examples: 50 -> 51.0 km, 80 -> 93.4 km,
  96 -> 114.4 km.
- matplotlib is imported only when plotting, so the model runs without it.
- scipy is no longer used (`numpy.interp` replaces `interp1d`, with
  identical results).

### Fixed

- `pip install tcwindprofile` now installs its dependencies (numpy,
  matplotlib). They were used but not declared, so a clean install failed on
  import.
- `generate_wind_profile` checks its inputs and raises `ValueError` instead
  of returning a meaningless profile, or crashing, when: Vmaxmean <= 34 kt
  (it returned a profile peaking above Vmaxmean); Rmax >= R34kt (crashed with
  "Maximum allowed size exceeded"); the angular momentum at Rmax is not below
  that at R34kt; or the inner-core segment would end inside Rmax (e.g. a
  40-kt storm with Rmax = 0.92 x R34kt peaked at 364 kt).
- A profile that rises above Vmaxmean outside Rmax (weak, large,
  high-latitude storms) now gives a `TCWindProfileWarning` that states the
  smallest Rmax for which the wind decreases outward. Output is unchanged.
- The pressure profile no longer ends in NaN. The radius vector can extend up
  to one grid step past R0, and pressure there was NaN; it is now Penv.
- `python_requires` is now `>=3.9` (was `>=3.6`). Earlier versions could not
  be imported on Python < 3.9 anyway: a `tuple[...]` return annotation in
  `pressure_profile.py` failed at import. That annotation is also fixed (the
  function returns only the pressure array).
- No more divide-by-zero RuntimeWarnings from `generate_wind_profile` at
  r = 0 (those values were never used).

### Added

- `tcwindprofile.__version__` and `tcwindprofile.TCWindProfileWarning`.
- README sections on usage and the valid input range, including that V(R34kt)
  is exactly 34 kt only when R34kt lies on the inner-core segment.
- `deploy.sh` + `deploy_tools.py`: one command to test, version, changelog,
  commit and push (see the header of `deploy.sh`); you publish the release.
  It ends by reminding you to update the package's two downstream users (the
  JavaScript port on the windfield pages and tcviewer.org's wind model).
- `tests/check_regression.py`: fixed cases against reference numbers (and
  against 2.1.3 with `apply_bias_adj=False`), plus the new checks. Run by
  `deploy.sh`.
- GitHub Actions `tests.yml`: runs the regression check on every push and
  pull request (Python 3.9 and 3.13), as for tcpyVPI. `publish.yml` now
  cleans old build files before building, also as for tcpyVPI.
- `CHANGELOG.md`, `.gitignore` and `.gitattributes`. Stray `.DS_Store`, `Icon` and
  `__pycache__` files are no longer tracked.

### Changed (repository)

- Colab notebook: updated for the 2.1.2 argument rename, with a note
  explaining it, and the published Tao et al. (2026) citation (written
  2026-03-06, not pushed until now). The "test individual components" cells
  are kept and use the new variable names; every cell runs on 2.2.0.

## [2.1.3] - 2026-09-21

### Changed

- Status messages are opt-in: `run_full_wind_model(..., verbose=False)` is the
  default, and the flag is passed to `predict_Rmax_from_R34kt`,
  `predict_Pmin_from_R34kt` and `pressure_profile_calcfromwindprofile`.
  Previously every call printed three "Returning ..." lines, which floods the
  output when looping over best-track points. Numerical output is identical to
  2.1.2. (PR #6, José Alfredo Ocegueda.)

## [2.1.2] - 2026-03-04

### Changed

- **Breaking:** the `run_full_wind_model` argument `R34kt_quad_max_nautmi`
  was renamed `R34kt_quadmean_nautmi` (PR #5). Old calls raise a TypeError.
- `plot=True` is no longer hardcoded in `windprofile_all.py` (PR #2, José
  Alfredo Ocegueda).

## [2.1.1] - 2025-12-18

- Colab notebook updated.

## [2.1.0] - 2025-12-18

### Added

- Optional `Rmax_km` input; if omitted, Rmax is estimated from R34kt as before.

## [2.0.0] - 2025-11-08 (2.0.1–2.0.3 the same day: comment and notebook edits)

### Changed

- New fully analytic wind profile model based on Tao et al. (2025, GRL), a
  close approximation to the previous version.

## [1.1.0] - 2025-06-03 (1.1.1: notebook intro text)

### Changed

- Eye profile is linear, and the transition smoother extends out to R0 to
  remove the kink at the transition radius.

## [1.0.0] - 2025-05-29 (1.0.1–1.0.3: plot annotation fixes)

- First official release. 0.1.x (May 2025) were development releases.

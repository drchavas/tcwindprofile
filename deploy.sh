#!/usr/bin/env bash
#
# deploy.sh - push changes to GitHub and, when the package itself changed,
# prepare a new version for you to release to PyPI. One command, one
# confirmation:
#
#   ./deploy.sh
#
# What it does:
#   1. Syncs with GitHub first (pulls a collaborator's commits if there are any)
#      and clears cloud-sync litter (Google Drive "Icon" files, stale locks).
#   2. Runs the regression test (tests/check_regression.py, ~2 s).
#   3. Decides whether this is a release: yes if anything under tcwindprofile/,
#      setup.py, pyproject.toml, README.md or LICENSE changed (what pip users
#      get); no for tests, notebooks and repo scripts, which are just pushed.
#   4. For a release, bumps the version in setup.py and
#      tcwindprofile/__init__.py (patch by default; --minor / --major), and
#      writes the CHANGELOG.md section: your notes under "## [Unreleased]" if
#      you wrote any, otherwise an entry generated from the changes.
#   5. Writes the commit message from the actual changes (deploy_tools.py):
#      functions added/removed/changed, argument changes, setup.py settings,
#      notebook cells, files added/removed.
#   6. Shows all of that, asks once, then commits and pushes to main.
#   7. Stops there. It never publishes to PyPI: for a release it prints a link
#      to the GitHub Release page with the tag, title and notes pre-filled.
#      Pressing "Publish release" there triggers
#      .github/workflows/publish.yml -> PyPI.
#
# Options:
#   --dry-run       show the plan and the commit message; change nothing
#   --minor         release X.(Y+1).0 instead of a patch release
#   --major         release (X+1).0.0
#   --release       release even if only non-package files changed
#   --no-release    push only, even if package files changed
#   --no-pypi-check keep the version in setup.py without asking PyPI (use only if
#                   you know it is not released yet)
#   --skip-tests    skip the regression test
#   --check         also build the wheel and run twine check before pushing
#   -m "subject"    replace the generated subject line (the body is still generated)
#   -y, --yes       don't ask for confirmation
#
set -euo pipefail

DRY_RUN=0; FULL=0; SKIP_TESTS=0; YES=0; SUBJECT=""; PLAN_ARGS=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --check|--full) FULL=1 ;;
    --skip-tests) SKIP_TESTS=1 ;;
    --major|--minor|--patch|--release|--no-release|--no-pypi-check) PLAN_ARGS="$PLAN_ARGS $1" ;;
    -y|--yes) YES=1 ;;
    -m) shift; SUBJECT="${1:-}" ;;
    -h|--help) sed -n '2,40p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown option: $1 (see ./deploy.sh --help)" >&2; exit 1 ;;
  esac
  shift
done

cd "$(dirname "${BASH_SOURCE[0]}")"

bold=$(tput bold 2>/dev/null || true)
red=$(tput setaf 1 2>/dev/null || true); grn=$(tput setaf 2 2>/dev/null || true)
ylw=$(tput setaf 3 2>/dev/null || true); rst=$(tput sgr0 2>/dev/null || true)
ok()   { echo "  ${grn}ok${rst}   $*"; }
warn() { echo "  ${ylw}warn${rst} $*"; }
die()  { echo "  ${red}FAIL${rst} $*" >&2; exit 1; }

# ---------------------------------------------------------------- stale lock
if [[ -f .git/index.lock ]] && ! pgrep -x git >/dev/null 2>&1; then
  warn "clearing stale .git/index.lock"
  [[ $DRY_RUN == 0 ]] && rm -f .git/index.lock
fi

# ---------------------------------------------------------------- sync litter
# Google Drive drops zero-byte "Icon\r" files everywhere, including .git, which
# breaks fetches. Only tiny files named Icon* are touched, never real objects.
LITTER=$(find .git -type f -name 'Icon*' -size -2k 2>/dev/null | wc -l | tr -d ' ')
if [[ "$LITTER" != "0" ]]; then
  warn "removing $LITTER stray cloud-sync file(s) from .git"
  [[ $DRY_RUN == 0 ]] && find .git -type f -name 'Icon*' -size -2k -delete 2>/dev/null
fi
CONFLICTS=$(find . -name '*conflicted copy*' -not -path './.git/*' 2>/dev/null | head -5)
if [[ -n "$CONFLICTS" ]]; then
  echo "$CONFLICTS" | sed 's/^/        /'
  die "Dropbox conflicted copies present - resolve or delete them first"
fi

# ---------------------------------------------------------------- sync with GitHub
BRANCH=$(git rev-parse --abbrev-ref HEAD)
[[ "$BRANCH" == "main" ]] || die "on branch '$BRANCH' - switch to main first (git checkout main)"
git fetch -q origin main || die "could not reach GitHub (git fetch failed)"
BEHIND=$(git rev-list --count HEAD..origin/main)
if [[ "$BEHIND" != "0" ]]; then
  echo "${bold}GitHub has $BEHIND commit(s) you don't have:${rst}"
  git log --format='        %h %an: %s' HEAD..origin/main
  if [[ $DRY_RUN == 1 ]]; then
    warn "a real run would pull these first"
  else
    git pull -q --rebase --autostash origin main || die "pull failed - resolve it, then run again"
    ok "pulled"
  fi
fi

if [[ -z "$(git status --porcelain)" ]]; then
  ok "nothing to push: working tree matches GitHub"
  exit 0
fi

# ---------------------------------------------------------------- plan
PLAN=$(python3 deploy_tools.py plan $PLAN_ARGS) || die "could not plan the release (see above)"
eval "$PLAN"            # RELEASE, OLD, NEW, PKG_FILES
if [[ $RELEASE == 1 ]]; then
  if [[ "$NEW" == "$OLD" ]]; then
    ok "release $NEW (setup.py already has an unreleased version - kept as is)"
  else
    ok "release $OLD -> ${bold}$NEW${rst}"
  fi
else
  ok "push only - no package files changed, so no new version (use --release to force one)"
fi

# ---------------------------------------------------------------- tests
if [[ $SKIP_TESTS == 1 ]]; then
  warn "tests skipped (--skip-tests)"
elif ! python3 -c "import numpy" >/dev/null 2>&1; then
  warn "tests skipped: $(command -v python3) cannot import numpy (pip install numpy)"
else
  LOG=$(mktemp)
  if PYTHONDONTWRITEBYTECODE=1 MPLBACKEND=Agg python3 -W ignore tests/check_regression.py >"$LOG" 2>&1; then
    ok "regression test passed"
  else
    tail -25 "$LOG"; rm -f "$LOG"; die "regression test failed - nothing was changed, committed or pushed"
  fi
  rm -f "$LOG"
fi

# ---------------------------------------------------------------- dry run
if [[ $DRY_RUN == 1 ]]; then
  echo; echo "${bold}Commit message would be:${rst}"
  python3 deploy_tools.py preview "$([[ $RELEASE == 1 ]] && echo "$NEW")" | sed 's/^/    | /'
  [[ $RELEASE == 1 ]] && echo "  (plus the version bump to $NEW and its CHANGELOG.md section)"
  echo; echo "${ylw}Dry run - nothing changed, committed or pushed.${rst}"; exit 0
fi

# ---------------------------------------------------------------- apply
BACKUP=$(mktemp -d)
cp setup.py "$BACKUP/"; cp tcwindprofile/__init__.py "$BACKUP/"; [[ -f CHANGELOG.md ]] && cp CHANGELOG.md "$BACKUP/"
restore() {
  cp "$BACKUP/setup.py" setup.py; cp "$BACKUP/__init__.py" tcwindprofile/__init__.py
  [[ -f "$BACKUP/CHANGELOG.md" ]] && cp "$BACKUP/CHANGELOG.md" CHANGELOG.md
  echo "  version and CHANGELOG.md changes undone"
}
MSG_FILE="$BACKUP/msg"; NOTES_FILE="$BACKUP/notes"
python3 deploy_tools.py apply "$([[ $RELEASE == 1 ]] && echo "$NEW")" "$MSG_FILE" "$NOTES_FILE" \
  || { restore; die "could not write the version/changelog/commit message"; }
if [[ -n "$SUBJECT" ]]; then
  { echo "$SUBJECT"; tail -n +2 "$MSG_FILE"; } > "$MSG_FILE.2" && mv "$MSG_FILE.2" "$MSG_FILE"
fi

if [[ $FULL == 1 ]]; then
  if python3 -c "import build, twine" >/dev/null 2>&1; then
    rm -rf dist build ./*.egg-info
    python3 -m build >"$BACKUP/build.log" 2>&1 || { tail -20 "$BACKUP/build.log"; restore; die "build failed"; }
    python3 -m twine check dist/* >/dev/null || { restore; die "twine check failed"; }
    ok "build + twine check passed ($(ls dist | tr '\n' ' '))"
    rm -rf dist build ./*.egg-info
  else
    warn "build/twine not installed - skipping the build check (pip install build twine)"
  fi
fi

echo; echo "${bold}Changes:${rst}"; git status --short | sed 's/^/    /'
echo; echo "${bold}Commit message:${rst}"; sed 's/^/    | /' "$MSG_FILE"
if [[ $RELEASE == 1 ]]; then
  echo; echo "${bold}Release notes for v$NEW (from CHANGELOG.md):${rst}"; sed 's/^/    | /' "$NOTES_FILE"
fi
echo
if [[ $YES == 0 ]]; then
  if [[ $RELEASE == 1 ]]; then PROMPT="Push version $NEW to GitHub? (PyPI is not touched) [y/N] "; else PROMPT="Push to GitHub? [y/N] "; fi
  read -r -p "$PROMPT" REPLY
  [[ "$REPLY" =~ ^[Yy]$ ]] || { restore; echo "Aborted - nothing committed or pushed."; exit 1; }
fi

# ---------------------------------------------------------------- commit + push
git add -A
git commit -q -F "$MSG_FILE" || { restore; git add -A; die "git commit failed - see the message above; nothing was pushed"; }
git push -q origin main || die "push failed - the commit is made locally; fix the problem and run: git push origin main"
ok "pushed $(git rev-parse --short HEAD) to main"

SLUG=$(git remote get-url origin | sed -E 's#.*github\.com[:/]##; s#\.git$##')
[[ $RELEASE == 1 ]] || { echo; echo "${grn}${bold}Done.${rst} Pushed to GitHub; PyPI unchanged."; exit 0; }

# ---------------------------------------------------------------- next step: you release
# The script stops here on purpose: PyPI is untouched until you publish the
# GitHub Release yourself. The link below pre-fills the tag, title and notes.
URL=$(NEW="$NEW" SLUG="$SLUG" NOTES="$NOTES_FILE" python3 -c '
import os, urllib.parse
v, slug = os.environ["NEW"], os.environ["SLUG"]
body = open(os.environ["NOTES"]).read()
print(f"https://github.com/{slug}/releases/new?" + urllib.parse.urlencode({"tag": "v"+v, "target": "main", "title": "v"+v, "body": body}))')
cat <<EOM

${grn}${bold}Pushed.${rst} Version $NEW is on GitHub; PyPI is untouched until you release it.

  1. Open (tag, title and notes are pre-filled from CHANGELOG.md):
     $URL
  2. Press "Publish release" -> runs .github/workflows/publish.yml -> PyPI
  3. Watch: https://github.com/$SLUG/actions
     Then:  https://pypi.org/project/tcwindprofile/$NEW/
  4. Once it is on PyPI, bring the two users up to date (they always follow the latest release):
     - JS port: Personal Website/www/extremewx/tc/windfield/tcwindprofile.js (+ parity check)
     - tcviewer: windmodel.py, then rebuild the impacts wind-model data
EOM

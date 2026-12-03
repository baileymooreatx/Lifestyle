#!/usr/bin/env bash
# Lint every Markdown file with PyMarkdown using the repository's tuned
# ruleset in .pymarkdown.
#
# Usage:
#   scripts/lint_markdown.sh          # scan all Markdown files
#   scripts/lint_markdown.sh --fix    # apply mechanical fixes, then scan
#
# On first run this creates .venv and installs requirements-dev.txt. Set
# PYTHON to choose the interpreter used to create the virtualenv, or
# PYMARKDOWN_VENV to use a different virtualenv directory.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

VENV="${PYMARKDOWN_VENV:-$REPO_ROOT/.venv}"
PYMARKDOWN="$VENV/bin/pymarkdown"
REQUIREMENTS="$REPO_ROOT/requirements-dev.txt"

usage() {
  cat <<'EOF'
Usage: scripts/lint_markdown.sh [--fix]

Lint every Markdown file in the repository with PyMarkdown, using the
ruleset in .pymarkdown.

  --fix   Apply PyMarkdown's mechanical fixes, then rescan.
  -h      Show this help.

On first run, creates .venv and installs requirements-dev.txt. Set
PYTHON to choose the interpreter used to create the virtualenv, or
PYMARKDOWN_VENV to use a different virtualenv directory.
EOF
}

have_python_311() {
  "$1" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' \
    >/dev/null 2>&1
}

install_linter() {
  local python
  for candidate in ${PYTHON:-} \
    python3.14 python3.13 python3.12 python3.11 \
    /usr/local/bin/python3.14 /usr/local/bin/python3.13 \
    /usr/local/bin/python3.12 /usr/local/bin/python3.11 \
    /opt/homebrew/bin/python3.14 /opt/homebrew/bin/python3.13 \
    /opt/homebrew/bin/python3.12 /opt/homebrew/bin/python3.11 \
    python3; do
    python="$(command -v "$candidate" 2>/dev/null)" || continue
    have_python_311 "$python" || continue
    printf 'Creating %s with %s...\n' "$VENV" "$python" >&2
    rm -rf "$VENV"
    if "$python" -m venv "$VENV" &&
      "$VENV/bin/python" -m pip install --quiet --disable-pip-version-check \
        -r "$REQUIREMENTS"; then
      return 0
    fi
  done
  return 1
}

fix=0
for arg in "$@"; do
  case "$arg" in
    --fix) fix=1 ;;
    -h | --help)
      usage
      exit 0
      ;;
    *)
      printf 'Unknown option: %s\n\n' "$arg" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [ ! -x "$PYMARKDOWN" ]; then
  if ! install_linter; then
    cat >&2 <<'EOF'
Could not install PyMarkdown. It requires Python 3.11 or newer.

Install a suitable interpreter (for example `brew install python@3.14`),
then rerun this script, or point it at one explicitly:

  PYTHON=/path/to/python3.14 scripts/lint_markdown.sh
EOF
    exit 2
  fi
fi

if [ "$fix" -eq 1 ]; then
  "$PYMARKDOWN" fix -r . || true
fi
exec "$PYMARKDOWN" scan -r .

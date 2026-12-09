#!/usr/bin/env bash
# Persist the SQLite state + reports on an orphan "state" branch between GitHub Actions runs.
#   scripts/state.sh pull          -> ./state checked out (created empty on first run)
#   scripts/state.sh push "label"  -> commit and push ./state if anything changed
set -euo pipefail
REMOTE="https://x-access-token:${GITHUB_TOKEN}@github.com/${GITHUB_REPOSITORY}.git"

case "${1:-}" in
  pull)
    if git ls-remote --exit-code --heads "$REMOTE" state >/dev/null 2>&1; then
      git clone -q --depth 1 --branch state "$REMOTE" state
    else
      mkdir -p state
      (cd state && git init -q -b state && git remote add origin "$REMOTE")
    fi
    ;;
  push)
    cd state
    git config user.name "trendengine-bot"
    git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
    git add -A
    if git diff --cached --quiet; then
      echo "no state changes"
      exit 0
    fi
    git commit -q -m "state: ${2:-update} $(date -u +%Y-%m-%dT%H:%MZ)"
    git push -q origin state
    ;;
  *)
    echo "usage: $0 pull|push [label]" >&2
    exit 2
    ;;
esac

#!/usr/bin/env bash
# Collects gauge data on the VPS, commits new rows, and pushes to GitHub
# at most once a day. Data is saved locally on every run regardless.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

VENV="${SL_GAUGE_VENV:-$ROOT/.venv}"
PYTHON="$VENV/bin/python"

PUSH_INTERVAL="${SL_GAUGE_PUSH_INTERVAL:-86400}" # seconds between pushes; 86400 = once/day
STATE_FILE="${SL_GAUGE_PUSH_STATE:-$HOME/.sl-irrigation-gauge-last-push}"

"$PYTHON" -I update_gauges.py

git add -A -- Gauge_Data

ahead=0
if git rev-parse --verify --quiet origin/main >/dev/null; then
  ahead="$(git rev-list --count origin/main..HEAD)"
fi

if git diff --cached --quiet && [ "$ahead" -eq 0 ]; then
  echo "no new data"
  exit 0
fi

now="$(date -u +%s)"
last="$(cat "$STATE_FILE" 2>/dev/null || echo 0)"
waiting=$((PUSH_INTERVAL - (now - last)))

if [ "$ahead" -eq 0 ] && [ "$waiting" -gt 0 ]; then
  echo "holding local changes: next push in $((waiting / 60)) min (once a day)"
  exit 0
fi

if ! git diff --cached --quiet; then
  rows="$(git diff --cached --numstat -- Gauge_Data | awk '{s += $1} END {print s + 0}')"
  git commit -m "data: $(date -u +%Y-%m-%dT%H:%MZ) (+${rows} rows)"
fi

remote="$(git remote get-url origin 2>/dev/null || true)"
case "$remote" in
  https://* | http://*)
    echo "push skipped: origin is '$remote' (configure a deploy-key SSH remote to enable)"
    ;;
  *)
    for attempt in 1 2 3; do
      if git push; then
        date -u +%s >"$STATE_FILE"
        exit 0
      fi
      echo "push failed (attempt $attempt); rebasing on origin"
      git pull --rebase --autostash
    done
    echo "push failed after 3 attempts" >&2
    exit 1
    ;;
esac

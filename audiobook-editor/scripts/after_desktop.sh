#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH="$PWD/src"
w=$1
pid=$2
q="$w/Onharckep"
while [[ ! -s "$q/Onharckep.song" ]]; do
  if ! kill -0 "$pid" 2>/dev/null; then
    [[ -s "$q/Onharckep.song" ]] || { echo "App exited before export"; exit 1; }
  fi
  sleep 10
done
pdf=("$w"/../*nharck*/*.pdf)
song=("$w"/../*nharck*/*jav/*jav.song)
.venv/bin/python -u scripts/desktop_feedback.py prepare "$q" "${pdf[0]}" "${song[0]}"
.venv-tf/bin/python -u scripts/train_portable.py "$q/feedback/index.json" "$w/Model-4" "$w/Model-3"
.venv/bin/python -u scripts/desktop_feedback.py evaluate "$q" "${pdf[0]}" "${song[0]}"
.venv/bin/python -u scripts/desktop_details.py "$q"
.venv/bin/python -u scripts/pause_audit.py "$q" "${song[0]}"

#!/bin/bash
# Arguments are absolute paths to the indexed data root, kor-3 and Hoseg.
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH="$PWD/src:$PWD/scripts"
root="${1:?indexed data root}/Idozites-$(date +%Y%m%d-%H%M%S)"
mkdir "$root"
echo "$root"
swiftc scripts/VersionMonitor.swift -o "$root/Monitor"
"$root/Monitor" "$root" &
status() {
    .venv/bin/python -c 'from timing_data import progress,Path,sys,read
root=Path(sys.argv[1])
percent=100 if sys.argv[2]=="Kész" else (read(root/"progress.json")["percent"] if (root/"progress.json").exists() else 0)
progress(root,percent,sys.argv[2],sys.argv[3])' "$root" "$1" "$2"
}
trap 'status "Megállt" "Részletek a round.log fájlban"' ERR
exec >>"$root/round.log" 2>&1
.venv/bin/python scripts/timing_data.py "$root" "$2" "$3"
.venv/bin/python scripts/complete_context.py "$root"
.venv-tf/bin/python scripts/train_timing.py "$root"
versions=(Model-3 Model-4 Model-5a Model-5b Model-5c Model-5d)
if [[ -f "$root/Model-5e/model.json" ]]; then versions+=(Model-5e); fi
.venv/bin/python scripts/check_timing.py "$root" "${versions[@]}"
.venv/bin/python scripts/timing_report.py "$root"
status "Kész" "Visszamérés elmentve · Visszameres.csv"

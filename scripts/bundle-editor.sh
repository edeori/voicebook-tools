#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../audiobook-editor"
dest="$1"
model="$2"
envdir="${UV_PROJECT_ENVIRONMENT:-.venv}"
base=$("$envdir/bin/python" -c 'import sys;print(sys.base_prefix)')
site=lib/python3.12/site-packages
mkdir -p "$dest/bin" "$dest/$site" "$dest/whisper"
cp -L "$base/bin/python3.12" "$dest/bin/python3.12"
rsync -a --delete --exclude site-packages --exclude __pycache__ "$base/lib/python3.12/" "$dest/lib/python3.12/"
rsync -a --delete --exclude '*.pth' --exclude '_editable*' --exclude '__pycache__' --exclude 'onnxruntime*' --exclude 'pytest*' "$envdir/$site/" "$dest/$site/"
rsync -a --delete --exclude __pycache__ src/audiobook_editor/ "$dest/$site/audiobook_editor/"
snapshot=$("$envdir/bin/python" ../scripts/whisper_snapshot.py)
for file in weights.npz config.json; do
  cp -fL "$snapshot/$file" "$dest/whisper/"
done
cp "$model" "$dest/model.json"
cp scripts/runtime.py "$dest/run.py"
"$dest/bin/python3.12" -IB "$dest/run.py" --help

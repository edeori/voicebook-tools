#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../audiobook-editor"
dest="$1"
model="$2"
base=$(.venv/bin/python -c 'import sys;print(sys.base_prefix)')
site=lib/python3.12/site-packages
mkdir -p "$dest/bin" "$dest/$site" "$dest/whisper"
cp -L "$base/bin/python3.12" "$dest/bin/python3.12"
rsync -a --exclude site-packages --exclude __pycache__ "$base/lib/python3.12/" "$dest/lib/python3.12/"
rsync -a --exclude '*.pth' --exclude '_editable*' --exclude '__pycache__' --exclude 'onnxruntime*' --exclude 'pytest*' ".venv/$site/" "$dest/$site/"
rsync -a --exclude __pycache__ src/audiobook_editor/ "$dest/$site/audiobook_editor/"
snapshot=${WHISPER_SNAPSHOT:-$(.venv/bin/python -c 'from huggingface_hub import snapshot_download;print(snapshot_download("mlx-community/whisper-large-v3-mlx",local_files_only=True))')}
for file in weights.npz config.json; do
  cp -L "$snapshot/$file" "$dest/whisper/"
done
cp "$model" "$dest/model.json"
cp scripts/runtime.py "$dest/run.py"
"$dest/bin/python3.12" -IB "$dest/run.py" --help

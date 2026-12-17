#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
model=${1:-"$PWD/models/Model-3/model.json"}
[[ "$model" = /* ]] || model="$PWD/$model"
test -r "$model" || { echo "Missing model: $model" >&2; exit 1; }
root="$PWD/dist/AutoCut"
image="$root/${IMAGE_FOLDER:-image}"
app="$image/Voicebook Tools.app"
resources="$app/Contents/Resources"
mkdir -p "$image"
swift build -c release
if [[ ! -e "$app" ]]; then
  ditto "dist/Voicebook Tools.app" "$app"
fi
cp .build/release/voicebook-tools "$app/Contents/MacOS/voicebook-tools"
engine="$resources/AutoCut"
export UV_PROJECT_ENVIRONMENT="$root/build-venv"
(cd audiobook-editor && uv sync --frozen --no-dev --python 3.12 --managed-python)
scripts/bundle-editor.sh "$engine" "$model"
default_name=Custom
for name in Model-3 Model-4 Model-5e; do
  cp "models/$name/model.json" "$engine/$name.json"
  if cmp -s "$engine/model.json" "$engine/$name.json"; then default_name="$name"; fi
done
echo "$default_name" >"$engine/default-model.txt"
rm -f "$image/Studio One Tempo/Hangoskonyv-Tempo.macropage"
"$engine/bin/python3.12" -IB -c 'from pathlib import Path
import sys
from audiobook_editor.macro_page import export_tempo_kit
export_tempo_kit(Path(sys.argv[1]))' "$image/Studio One Tempo"
ln -sfn /Applications "$image/Applications"
chmod -R u+w "$app"
xattr -cr "$app"
codesign --force --sign - "$app"
codesign --verify --strict "$app"
"$engine/bin/python3.12" -IB "$engine/run.py" auto-cut --help
hdiutil create -ov -volname 'Voicebook Tools' -srcfolder "$image" -format UDRO "$root/Voicebook-Tools-Offline.dmg"
hdiutil verify "$root/Voicebook-Tools-Offline.dmg"

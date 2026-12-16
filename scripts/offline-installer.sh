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
ln -sfn /Applications "$image/Applications"
chmod -R u+w "$app"
xattr -cr "$app"
codesign --force --sign - "$app"
codesign --verify --strict "$app"
"$engine/bin/python3.12" -IB "$engine/run.py" auto-cut --help
hdiutil create -ov -volname 'Voicebook Tools' -srcfolder "$image" -format UDRO "$root/Voicebook-Tools-Offline.dmg"
hdiutil verify "$root/Voicebook-Tools-Offline.dmg"

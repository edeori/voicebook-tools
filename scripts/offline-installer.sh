#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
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
if [[ ! -d "$root/engine" ]]; then
  scripts/bundle-editor.sh "$root/engine" "$1"
fi
engine="$resources/AutoCut"
mkdir -p "$engine"
rsync -a --delete "$root/engine/" "$engine/"
rsync -a --delete --exclude __pycache__ audiobook-editor/src/audiobook_editor/ "$engine/lib/python3.12/site-packages/audiobook_editor/"
cp audiobook-editor/scripts/runtime.py "$engine/run.py"
cp "$1" "$engine/model.json"
ln -sfn /Applications "$image/Applications"
chmod -R u+w "$app"
xattr -cr "$app"
codesign --force --sign - "$app"
codesign --verify --strict "$app"
"$engine/bin/python3.12" -IB "$engine/run.py" auto-cut --help
hdiutil create -ov -volname 'Voicebook Tools' -srcfolder "$image" -format UDRO "$root/Voicebook-Tools-Offline.dmg"
hdiutil verify "$root/Voicebook-Tools-Offline.dmg"

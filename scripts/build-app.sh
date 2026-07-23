#!/bin/zsh

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
APP_NAME="Voicebook Tools"
EXECUTABLE_NAME="voicebook-tools"
VERSION_FILE="$ROOT_DIR/VERSION"
BUILD_DIR="$ROOT_DIR/.build/arm64-apple-macosx/release"
DIST_DIR="$ROOT_DIR/dist"
APP_DIR="$DIST_DIR/$APP_NAME.app"
CONTENTS_DIR="$APP_DIR/Contents"
MACOS_DIR="$CONTENTS_DIR/MacOS"
RESOURCES_DIR="$CONTENTS_DIR/Resources"
FRAMEWORKS_DIR="$CONTENTS_DIR/Frameworks"
TOOLS_DIR="$RESOURCES_DIR/bin"
PLIST_PATH="$CONTENTS_DIR/Info.plist"
EXECUTABLE_PATH="$BUILD_DIR/$EXECUTABLE_NAME"
ICON_SOURCE="$ROOT_DIR/assets/app-icon-source.png"
ICONSET_DIR="$DIST_DIR/AppIcon.iconset"
ICON_ICNS="$RESOURCES_DIR/AppIcon.icns"
DOWNLOAD_ARCHIVE_DIR="$DIST_DIR/tool-downloads"
ENTITLEMENTS_PATH="$ROOT_DIR/scripts/entitlements.plist"

# Developer ID signing so the built app passes Gatekeeper without an "unidentified
# developer" warning. Override any of these via env vars if the identity/profile differs.
DEVELOPER_ID_IDENTITY="${DEVELOPER_ID_IDENTITY:-Developer ID Application: Márton Ferenczi (Y8272MS92K)}"
TEAM_ID="${TEAM_ID:-Y8272MS92K}"
NOTARY_PROFILE="${NOTARY_PROFILE:-voicebook-notary}"
SKIP_NOTARIZE="${SKIP_NOTARIZE:-0}"

if [[ ! -f "$VERSION_FILE" ]]; then
  echo "Version file not found at: $VERSION_FILE" >&2
  exit 1
fi

APP_VERSION="$(tr -d '[:space:]' < "$VERSION_FILE")"
APP_BUILD_VERSION="${APP_BUILD_VERSION:-1}"

download_static_tool() {
  local tool_name="$1"
  local download_arch="$2"
  local zip_path="$DOWNLOAD_ARCHIVE_DIR/$tool_name.zip"
  local extract_dir="$DOWNLOAD_ARCHIVE_DIR/$tool_name"
  local url="https://ffmpeg.martin-riedl.de/redirect/latest/macos/${download_arch}/release/${tool_name}.zip"

  rm -rf "$extract_dir"
  mkdir -p "$DOWNLOAD_ARCHIVE_DIR" "$extract_dir"

  echo "==> Downloading static $tool_name for $download_arch"
  curl -L --fail --silent --show-error "$url" -o "$zip_path"
  ditto -x -k "$zip_path" "$extract_dir"

  local binary_path
  binary_path="$(find "$extract_dir" -type f -name "$tool_name" -perm -111 | head -n 1)"
  if [[ -z "$binary_path" ]]; then
    echo "Could not find $tool_name in downloaded archive." >&2
    exit 1
  fi

  xattr -cr "$binary_path" || true
  codesign --force --options runtime --timestamp --sign "$DEVELOPER_ID_IDENTITY" "$binary_path"
  cp "$binary_path" "$TOOLS_DIR/$tool_name"
  chmod +x "$TOOLS_DIR/$tool_name"
}

build_icon() {
  if [[ ! -f "$ICON_SOURCE" ]]; then
    echo "Icon source not found at: $ICON_SOURCE" >&2
    exit 1
  fi

  rm -rf "$ICONSET_DIR"
  mkdir -p "$ICONSET_DIR"

  local sizes=(16 32 128 256 512)
  for size in "${sizes[@]}"; do
    sips -z "$size" "$size" "$ICON_SOURCE" --out "$ICONSET_DIR/icon_${size}x${size}.png" >/dev/null
    local retina_size=$((size * 2))
    sips -z "$retina_size" "$retina_size" "$ICON_SOURCE" --out "$ICONSET_DIR/icon_${size}x${size}@2x.png" >/dev/null
  done

  iconutil -c icns "$ICONSET_DIR" -o "$ICON_ICNS"
  rm -rf "$ICONSET_DIR"
}

echo "==> Building release binary"
cd "$ROOT_DIR"
swift build -c release

if [[ ! -x "$EXECUTABLE_PATH" ]]; then
  echo "Release executable not found at: $EXECUTABLE_PATH" >&2
  exit 1
fi

echo "==> Creating app bundle"
rm -rf "$APP_DIR"
mkdir -p "$MACOS_DIR" "$RESOURCES_DIR" "$FRAMEWORKS_DIR" "$TOOLS_DIR"

cp "$EXECUTABLE_PATH" "$MACOS_DIR/$EXECUTABLE_NAME"
build_icon

if [[ "$(uname -m)" == "arm64" ]]; then
  TOOL_ARCH="arm64"
else
  TOOL_ARCH="amd64"
fi

download_static_tool "ffmpeg" "$TOOL_ARCH"
download_static_tool "ffprobe" "$TOOL_ARCH"

cat > "$PLIST_PATH" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key>
    <string>en</string>
    <key>CFBundleDisplayName</key>
    <string>Voicebook Tools</string>
    <key>CFBundleExecutable</key>
    <string>voicebook-tools</string>
    <key>CFBundleIdentifier</key>
    <string>com.voicebook.tools</string>
    <key>CFBundleInfoDictionaryVersion</key>
    <string>6.0</string>
    <key>CFBundleIconFile</key>
    <string>AppIcon</string>
    <key>CFBundleName</key>
    <string>Voicebook Tools</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>${APP_VERSION}</string>
    <key>CFBundleVersion</key>
    <string>${APP_BUILD_VERSION}</string>
    <key>LSMinimumSystemVersion</key>
    <string>14.0</string>
    <key>NSHighResolutionCapable</key>
    <true/>
    <key>NSPrincipalClass</key>
    <string>NSApplication</string>
</dict>
</plist>
PLIST

echo "==> Codesigning app bundle with Developer ID"
codesign --force --deep --options runtime --timestamp \
  --entitlements "$ENTITLEMENTS_PATH" \
  --sign "$DEVELOPER_ID_IDENTITY" "$APP_DIR"

if [[ "$SKIP_NOTARIZE" == "1" ]]; then
  echo "==> Skipping notarization (SKIP_NOTARIZE=1)"
else
  NOTARIZE_ZIP="$DIST_DIR/$APP_NAME.zip"

  echo "==> Zipping app for notarization"
  rm -f "$NOTARIZE_ZIP"
  ditto -c -k --keepParent "$APP_DIR" "$NOTARIZE_ZIP"

  echo "==> Submitting to Apple notary service (profile: $NOTARY_PROFILE)"
  xcrun notarytool submit "$NOTARIZE_ZIP" --keychain-profile "$NOTARY_PROFILE" --wait

  echo "==> Stapling notarization ticket"
  xcrun stapler staple "$APP_DIR"

  rm -f "$NOTARIZE_ZIP"
fi

echo "==> Verifying Gatekeeper acceptance"
spctl --assess --type execute --verbose "$APP_DIR" || echo "spctl check failed — investigate before distributing."

echo "==> Build complete"
echo "App bundle: $APP_DIR"

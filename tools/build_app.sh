#!/usr/bin/env bash
# Builds ProteinQuiz.app from the Swift package and bundles the viewer and the content database.
#
#   tools/build_app.sh                    release build for this Mac (ad-hoc signed, local use)
#   UNIVERSAL=1 tools/build_app.sh        Apple silicon + Intel
#   SIGN_IDENTITY="Developer ID Application: Name (TEAMID)" tools/build_app.sh
#   BUNDLE_ID=dev.local.ProteinQuiz.test tools/build_app.sh   (test builds: another identifier)
#
# Result: output/app/ProteinQuiz.app; a previous build is moved to output/app/archive/, not deleted.
set -euo pipefail
cd "$(dirname "$0")/.."
APP_NAME="ProteinQuiz"
BUNDLE_ID="${BUNDLE_ID:-org.proteinquiz.ProteinQuiz}"
VERSION="${VERSION:-0.1.0}"
BUILD="${BUILD:-$(git rev-list --count HEAD 2>/dev/null || echo 1)}"
SIGN_IDENTITY="${SIGN_IDENTITY:--}"
TRIPLE_OS="apple-macosx15.0"
OUT_DIR="${OUT_DIR:-output/app}"
STAGE=".build/app-stage/${APP_NAME}.app"

for f in App/Resources/viewer/molstar/molstar.js output/content/proteinquiz_content.sqlite; do
    [[ -f "$f" ]] || { echo "missing $f (run tools/fetch_molstar.sh / the data pipeline first)" >&2; exit 1; }
done
mkdir -p "${OUT_DIR}"
if pgrep -f "$(cd "${OUT_DIR}" && pwd)/${APP_NAME}.app/Contents/MacOS/${APP_NAME}" >/dev/null 2>&1; then
    echo "ProteinQuiz is running from ${OUT_DIR}; quit it first." >&2; exit 1
fi

BS=()
if swift build --help 2>/dev/null | grep -q -- "--build-system"; then BS=(--build-system native); fi
build_arch() {
    swift build -c release ${BS[@]+"${BS[@]}"} --product "${APP_NAME}" --triple "$1-${TRIPLE_OS}" >&2
    swift build -c release ${BS[@]+"${BS[@]}"} --product "${APP_NAME}" --triple "$1-${TRIPLE_OS}" --show-bin-path
}

if [[ -d "${STAGE}" ]]; then   # left by an interrupted build: keep it, out of the way
    mkdir -p "${OUT_DIR}/archive"
    mv "${STAGE}" "${OUT_DIR}/archive/${APP_NAME}-incomplete-$(date +%Y%m%d-%H%M%S).app"
fi
mkdir -p "${STAGE}/Contents/MacOS" "${STAGE}/Contents/Resources"
if [[ "${UNIVERSAL:-0}" == "1" ]]; then
    A="$(build_arch arm64)"; X="$(build_arch x86_64)"
    [[ "$A" != "$X" ]] || { echo "both architectures built into one folder; refusing" >&2; exit 1; }
    lipo -create "$A/${APP_NAME}" "$X/${APP_NAME}" -output "${STAGE}/Contents/MacOS/${APP_NAME}"
else
    B="$(build_arch "$(uname -m)")"
    cp "$B/${APP_NAME}" "${STAGE}/Contents/MacOS/${APP_NAME}"
fi
sed -e "s/__BUNDLE_ID__/${BUNDLE_ID}/" -e "s/__VERSION__/${VERSION}/" -e "s/__BUILD__/${BUILD}/" \
    App/Info.plist > "${STAGE}/Contents/Info.plist"
mkdir -p "${STAGE}/Contents/Resources/viewer/molstar" "${STAGE}/Contents/Resources/content"
cp App/Resources/viewer/viewer.html App/Resources/viewer/viewer.js "${STAGE}/Contents/Resources/viewer/"
cp App/Resources/viewer/molstar/molstar.js App/Resources/viewer/molstar/molstar.css App/Resources/viewer/molstar/LICENSE \
   "${STAGE}/Contents/Resources/viewer/molstar/"
cp -R output/content/. "${STAGE}/Contents/Resources/content/"
# App icon: drawn by tools/make_icon.swift, converted to an .icns with all standard sizes
ICON_WORK=".build/AppIcon.iconset"
[[ -f App/AppIcon.png ]] || swift tools/make_icon.swift App/AppIcon.png
mkdir -p "${ICON_WORK}"
for sz in 16 32 128 256 512; do
    sips -z $sz $sz App/AppIcon.png --out "${ICON_WORK}/icon_${sz}x${sz}.png" >/dev/null
    sips -z $((sz*2)) $((sz*2)) App/AppIcon.png --out "${ICON_WORK}/icon_${sz}x${sz}@2x.png" >/dev/null
done
iconutil -c icns "${ICON_WORK}" -o "${STAGE}/Contents/Resources/AppIcon.icns"

codesign --force --deep --options runtime --timestamp=none --sign "${SIGN_IDENTITY}" "${STAGE}" 2>/dev/null \
  || codesign --force --deep --sign "${SIGN_IDENTITY}" "${STAGE}"
codesign --verify --deep --strict "${STAGE}"

if [[ -d "${OUT_DIR}/${APP_NAME}.app" ]]; then
    mkdir -p "${OUT_DIR}/archive"
    mv "${OUT_DIR}/${APP_NAME}.app" "${OUT_DIR}/archive/${APP_NAME}-$(date +%Y%m%d-%H%M%S).app"
fi
mv "${STAGE}" "${OUT_DIR}/${APP_NAME}.app"
echo "Built ${OUT_DIR}/${APP_NAME}.app (${BUNDLE_ID} ${VERSION} build ${BUILD})"
lipo -archs "${OUT_DIR}/${APP_NAME}.app/Contents/MacOS/${APP_NAME}"
vtool -show-build "${OUT_DIR}/${APP_NAME}.app/Contents/MacOS/${APP_NAME}" | grep -E 'minos|sdk'
du -sh "${OUT_DIR}/${APP_NAME}.app"

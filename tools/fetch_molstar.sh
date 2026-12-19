#!/usr/bin/env bash
# Fetches the pinned Mol* viewer bundle (MIT licence) into App/Resources/viewer/molstar/
# and refuses any file whose SHA-256 differs from the pinned value.
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION="5.14.0"
TGZ_SHA="cdbd61a535f6b6e75abc7f20f15ecb9c2f051568cb4f9aab22a4327f74f8914c"
JS_SHA="53792e6a36f2fa219bf16d860737ccbaac89a14a7faf5c343797024e74f34ac4"
CSS_SHA="22fbf73b75c11ef57687d08437c95dbfe8430ea895264f6da2b9b01e28bacc49"
DEST="App/Resources/viewer/molstar"
WORK="$(mktemp -d)"
curl -fsSL "https://registry.npmjs.org/molstar/-/molstar-${VERSION}.tgz" -o "${WORK}/molstar.tgz"
echo "${TGZ_SHA}  ${WORK}/molstar.tgz" | shasum -a 256 -c -
tar -xzf "${WORK}/molstar.tgz" -C "${WORK}" package/build/viewer/molstar.js package/build/viewer/molstar.css package/LICENSE
echo "${JS_SHA}  ${WORK}/package/build/viewer/molstar.js" | shasum -a 256 -c -
echo "${CSS_SHA}  ${WORK}/package/build/viewer/molstar.css" | shasum -a 256 -c -
mkdir -p "${DEST}"
cp "${WORK}/package/build/viewer/molstar.js" "${WORK}/package/build/viewer/molstar.css" "${WORK}/package/LICENSE" "${DEST}/"
echo "Mol* ${VERSION} installed in ${DEST}"

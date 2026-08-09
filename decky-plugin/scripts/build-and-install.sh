#!/usr/bin/env bash
# Builds the AudioBeam Decky plugin frontend and stages/installs a flat,
# Decky-loader-compatible plugin folder.
#
# decky-loader only scans the DIRECT children of ~/homebrew/plugins/ for a
# plugin.json - it does not recurse - so this script's #1 job is making sure
# plugin.json ends up directly inside .../plugins/AudioBeam/, never nested
# under an extra wrapper folder (e.g. a GitHub zip's "<repo>-main/" prefix).
set -euo pipefail

cd "$(dirname "$0")/.."

PLUGIN_NAME="AudioBeam"
STAGE_ROOT="dist-plugin"
STAGE_DIR="${STAGE_ROOT}/${PLUGIN_NAME}"
DECK_PLUGINS_DIR="/home/deck/homebrew/plugins"

echo "==> Installing frontend dependencies (pnpm install)"
pnpm install

echo "==> Building frontend (pnpm run build)"
pnpm run build

if [ ! -f "dist/index.js" ]; then
  echo "ERROR: dist/index.js was not produced by the build." >&2
  exit 1
fi

echo "==> Staging flat plugin folder at ${STAGE_DIR}"
rm -rf "${STAGE_ROOT}"
mkdir -p "${STAGE_DIR}/backend" "${STAGE_DIR}/dist"

cp plugin.json "${STAGE_DIR}/"
cp package.json "${STAGE_DIR}/"          # decky-loader reads this for `version` and ESM load type
cp main.py "${STAGE_DIR}/"
cp backend/*.py "${STAGE_DIR}/backend/"
cp dist/index.js "${STAGE_DIR}/dist/"

echo "==> Staged plugin contents:"
find "${STAGE_DIR}" -type f | sort

if [ -d "/home/deck" ]; then
  echo "==> Detected SteamOS (found /home/deck) - installing directly"
  TARGET="${DECK_PLUGINS_DIR}/${PLUGIN_NAME}"
  sudo mkdir -p "${DECK_PLUGINS_DIR}"
  sudo rm -rf "${TARGET}"
  sudo cp -r "${STAGE_DIR}" "${TARGET}"
  # decky-loader re-chowns plugin folders to root itself on load, but set
  # sane ownership/permissions up front regardless.
  sudo chown -R root:root "${TARGET}"
  sudo chmod -R 755 "${TARGET}"
  echo
  echo "==> Installed to ${TARGET}."
  echo "    Restart Decky Loader (or use its 'reload plugins' action) to pick it up."
else
  echo
  echo "==> Not running on SteamOS - staged build only, not installed anywhere."
  echo "    Copy the CONTENTS of '${STAGE_DIR}' (not the folder wrapping it) to the"
  echo "    Deck's ~/homebrew/plugins/${PLUGIN_NAME}/ directory, e.g.:"
  echo
  echo "      rsync -avz --delete '${STAGE_DIR}/' deck@<deck-ip>:${DECK_PLUGINS_DIR}/${PLUGIN_NAME}/"
  echo
  echo "    Then on the Deck:"
  echo "      sudo chown -R root:root ${DECK_PLUGINS_DIR}/${PLUGIN_NAME}"
  echo "      sudo chmod -R 755 ${DECK_PLUGINS_DIR}/${PLUGIN_NAME}"
  echo "    Then restart Decky Loader (or use its 'reload plugins' action)."
fi

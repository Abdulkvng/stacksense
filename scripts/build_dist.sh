#!/usr/bin/env sh
# Build the React app, copy it into the package, then build the wheel and sdist.
#
# Usage: scripts/build_dist.sh [output-dir]   (default: dist)
# Set SKIP_WEB_BUILD=1 to package the existing web/dist without rebuilding it.

set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PROJECT_ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)
PYTHON=${PYTHON:-$("$SCRIPT_DIR/resolve_python.sh")}
OUT_DIR=${1:-dist}
WEBAPP_DIR="$PROJECT_ROOT/stacksense/dashboard/webapp"

cd "$PROJECT_ROOT"

if [ "${SKIP_WEB_BUILD:-}" != "1" ]; then
    (cd web && npm ci && npm run build)
fi

if [ ! -f web/dist/index.html ]; then
    echo "Error: web/dist/index.html not found. Run: cd web && npm ci && npm run build" >&2
    exit 1
fi

rm -rf "$WEBAPP_DIR"
cp -R web/dist "$WEBAPP_DIR"

# setuptools reuses build/lib, which would carry old hashed assets into the wheel.
rm -rf build

"$PYTHON" -m build --outdir "$OUT_DIR"

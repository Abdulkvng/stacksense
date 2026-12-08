#!/usr/bin/env sh
# Build the wheel, install it into a fresh venv outside the repo, record one event,
# and check that the dashboard serves the React app and data from the installed package.
#
# Usage: scripts/check_install.sh
#   SKIP_WEB_BUILD=1  package the existing web/dist instead of rebuilding it
#   VENV_PYTHON       interpreter for the test venv (default: python3)
#   CHECK_PORT        dashboard port (default: 5088)

set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
VENV_PYTHON=${VENV_PYTHON:-python3}
PORT=${CHECK_PORT:-5088}
WORK=$(mktemp -d "${TMPDIR:-/tmp}/stacksense-install.XXXXXX")
SERVER_PID=""

cleanup() {
    if [ -n "$SERVER_PID" ]; then
        kill "$SERVER_PID" 2>/dev/null || true
    fi
}
trap cleanup EXIT

fail() {
    echo "FAIL: $*" >&2
    exit 1
}

echo "==> Building into $WORK/dist"
"$SCRIPT_DIR/build_dist.sh" "$WORK/dist"
WHEEL=$(ls "$WORK"/dist/stacksense-*.whl)
ls "$WORK"/dist/stacksense-*.tar.gz >/dev/null

echo "==> Checking wheel contents"
unzip -Z1 "$WHEEL" > "$WORK/wheel.txt"
for pattern in \
    'stacksense/dashboard/webapp/index.html' \
    'stacksense/dashboard/webapp/assets/index-.*\.js' \
    'stacksense/dashboard/webapp/assets/.*\.css' \
    'stacksense/dashboard/webapp/assets/.*\.woff2' \
    'stacksense/dashboard/templates/login.html' \
    'stacksense/dashboard/static/css/style.css'; do
    grep -q "^$pattern\$" "$WORK/wheel.txt" || fail "wheel is missing $pattern"
done

echo "==> Installing $(basename "$WHEEL")[dashboard] into a fresh venv"
"$VENV_PYTHON" -m venv "$WORK/venv"
"$WORK/venv/bin/python" -m pip install -q --upgrade pip
"$WORK/venv/bin/python" -m pip install -q "$WHEEL[dashboard]"
PATH="$WORK/venv/bin:$PATH"
export STACKSENSE_DB_URL="sqlite:///$WORK/stacksense.db"
# The React app must come from the installed package, not an override.
unset STACKSENSE_WEB_DIST

# Run from outside the repo so imports resolve to the installed package.
cd "$WORK"

python -c "import stacksense; from stacksense import StackSense; ss = StackSense(); print('import ok', stacksense.__file__)"

cat > quickstart.py <<'PY'
from types import SimpleNamespace

from stacksense import StackSense


class FakeCompletions:
    def create(self, **kwargs):
        usage = SimpleNamespace(prompt_tokens=12000, completion_tokens=3000, total_tokens=15000)
        return SimpleNamespace(model=kwargs["model"], usage=usage, choices=[])


class FakeOpenAI:
    def __init__(self):
        self.chat = SimpleNamespace(completions=FakeCompletions())


ss = StackSense()
client = ss.monitor(FakeOpenAI(), provider="openai")
client.chat.completions.create(model="gpt-4o-mini", messages=[{"role": "user", "content": "hi"}])
ss.flush()
print("events tracked:", ss.get_metrics()["total_calls"])
PY
python quickstart.py
python - "$WORK/stacksense.db" <<'PY'
import sqlite3
import sys

count = sqlite3.connect(sys.argv[1]).execute("select count(*) from events").fetchone()[0]
assert count >= 1, "no events in the database"
print("events in db:", count)
PY

stacksense --help >/dev/null
echo "stacksense --help ok"

echo "==> Starting dashboard on port $PORT"
stacksense dashboard --port "$PORT" --db-path "$WORK/stacksense.db" > "$WORK/server.log" 2>&1 &
SERVER_PID=$!
BASE="http://127.0.0.1:$PORT"
i=0
until curl -fs "$BASE/healthz" >/dev/null 2>&1; do
    i=$((i + 1))
    if [ "$i" -gt 60 ] || ! kill -0 "$SERVER_PID" 2>/dev/null; then
        cat "$WORK/server.log" >&2
        fail "dashboard did not start"
    fi
    sleep 0.5
done
echo "healthz: $(curl -fs "$BASE/healthz")"

curl -fs "$BASE/" > "$WORK/index.html" || fail "GET / failed"
# find_spec locates the package without importing it, so import-time log lines stay out of the path.
PACKAGED_INDEX=$(python -c "import importlib.util, pathlib; print(pathlib.Path(importlib.util.find_spec('stacksense').origin).parent / 'dashboard' / 'webapp' / 'index.html')")
cmp -s "$WORK/index.html" "$PACKAGED_INDEX" || fail "GET / did not return the packaged React app"
echo "GET / serves $PACKAGED_INDEX"
curl -fs "$BASE/login" | grep -q '<div id="root">' || fail "GET /login did not return the React app"
for asset in $(grep -oE '/assets/[^"]+' "$WORK/index.html"); do
    curl -fs -o /dev/null "$BASE$asset" || fail "GET $asset failed"
    echo "asset ok: $asset"
done
CSS=$(grep -oE '/assets/[^"]+\.css' "$WORK/index.html" | head -1)
FONT=$(curl -fs "$BASE$CSS" | grep -oE '/assets/[^)"]+\.woff2' | head -1)
[ -n "$FONT" ] || fail "no font referenced from $CSS"
curl -fs -o /dev/null "$BASE$FONT" || fail "GET $FONT failed"
echo "font ok: $FONT"

JAR="$WORK/cookies.txt"
curl -fs -c "$JAR" -o /dev/null "$BASE/local/login" || fail "local sign-in failed"
curl -fs -b "$JAR" "$BASE/api/metrics/summary" > "$WORK/summary.json" || fail "GET /api/metrics/summary failed"
python - "$WORK/summary.json" <<'PY'
import json
import sys

summary = json.load(open(sys.argv[1]))
print("summary:", {key: summary.get(key) for key in ("total_calls", "total_cost", "total_tokens")})
assert summary.get("total_calls", 0) >= 1, "summary has no calls"
PY

echo "PASS: installed package works ($WORK)"

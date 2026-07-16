#!/bin/bash
set -euo pipefail
IFS=$'\n\t'

ROOT_DIR=$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
TEST_ROOT=$(mktemp -d "${TMPDIR:-/tmp}/runcat-launchd-tests.XXXXXX")
trap 'rm -rf -- "$TEST_ROOT"' EXIT HUP INT TERM

fail() {
  echo "TEST ERROR: $1" >&2
  exit 1
}

TEMPLATE="$ROOT_DIR/launchd/com.mtkanedigikital.runcat-codex-usage.plist.template"
plutil -lint "$TEMPLATE" >/dev/null
grep -q '__PYTHON_BIN__' "$TEMPLATE" || fail "Python placeholder is missing"
grep -q '__REFRESH_SCRIPT__' "$TEMPLATE" || fail "refresh placeholder is missing"
grep -q '__CODEX_HOME__' "$TEMPLATE" || fail "CODEX_HOME placeholder is missing"
grep -q '__CODEX_BIN__' "$TEMPLATE" || fail "codex placeholder is missing"
if grep -q '/Users/' "$TEMPLATE"; then
  fail "template contains a user-specific path"
fi
if grep -Eq '<key>(KeepAlive|WorkingDirectory)</key>' "$TEMPLATE"; then
  fail "template contains forbidden launchd keys"
fi

FAKE_HOME="$TEST_ROOT/home with spaces"
FAKE_CODEX_HOME="$FAKE_HOME/.codex"
mkdir -m 700 -p -- "$FAKE_CODEX_HOME"
cat >"$FAKE_CODEX_HOME/hooks.json" <<'JSON'
{"hooks":{"Stop":[{"hooks":[{"type":"command","command":"~/.codex/runcat-hook.py","timeout":5}]}]}}
JSON
chmod 600 "$FAKE_CODEX_HOME/hooks.json"

TRUE_BIN=/usr/bin/true
[ -x "$TRUE_BIN" ] || TRUE_BIN=/bin/true
OUTPUT=$(HOME="$FAKE_HOME" CODEX_HOME="$FAKE_CODEX_HOME" \
  RUNCAT_CODEX_BIN="$TRUE_BIN" "$ROOT_DIR/scripts/install-launchd.sh" --dry-run)
printf '%s\n' "$OUTPUT" | grep -F 'generated plist passed plutil -lint' >/dev/null \
  || fail "dry-run did not validate generated plist"
[ ! -e "$FAKE_HOME/Library/LaunchAgents/com.mtkanedigikital.runcat-codex-usage.plist" ] \
  || fail "dry-run installed a plist"
[ ! -e "$FAKE_CODEX_HOME/runcat-refresh.py" ] || fail "dry-run installed refresh"

HOME="$FAKE_HOME" "$ROOT_DIR/scripts/uninstall-launchd.sh" --dry-run >/dev/null

echo "launchd script tests: OK"

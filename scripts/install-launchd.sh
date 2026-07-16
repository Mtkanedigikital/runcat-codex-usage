#!/bin/bash
set -euo pipefail
IFS=$'\n\t'

DRY_RUN=0
LABEL=com.mtkanedigikital.runcat-codex-usage
PYTHON_BIN=/usr/bin/python3
START_INTERVAL=600

usage() {
  echo "Usage: scripts/install-launchd.sh [--dry-run]" >&2
}

fail() {
  echo "ERROR: $1" >&2
  exit 1
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    -h|--help) usage; exit 0 ;;
    *) usage; fail "unsupported option" ;;
  esac
  shift
done

[ "$(id -u)" -ne 0 ] || fail "root execution is not allowed"

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
ROOT_DIR=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd -P)
CODEX_HOME=${CODEX_HOME:-"${HOME:?HOME is required}/.codex"}
CODEX_BIN=${RUNCAT_CODEX_BIN:-$(command -v codex || true)}
DOMAIN="gui/$(id -u)"
SERVICE_TARGET="$DOMAIN/$LABEL"
TEMPLATE="$ROOT_DIR/launchd/$LABEL.plist.template"
LAUNCH_AGENTS_DIR="$HOME/Library/LaunchAgents"
PLIST_TARGET="$LAUNCH_AGENTS_DIR/$LABEL.plist"
REFRESH_TARGET="$CODEX_HOME/runcat-refresh.py"
PLIST_TMP=""

cleanup() {
  [ -z "$PLIST_TMP" ] || rm -f -- "$PLIST_TMP" 2>/dev/null || true
}
trap cleanup EXIT HUP INT TERM

stat_uid() {
  stat -f '%u' "$1" 2>/dev/null || stat -c '%u' "$1"
}

stat_mode() {
  stat -f '%Lp' "$1" 2>/dev/null || stat -c '%a' "$1"
}

validate_owned_directory() {
  local path=$1
  local mode
  [ ! -L "$path" ] || fail "unsafe symbolic-link directory"
  [ -d "$path" ] || fail "required directory is missing"
  [ "$(stat_uid "$path")" = "$(id -u)" ] || fail "directory is not owned by the current user"
  mode=$(stat_mode "$path")
  [ $((8#$mode & 0022)) -eq 0 ] || fail "directory is writable by group or other users"
}

validate_regular_file() {
  local path=$1
  [ ! -L "$path" ] || fail "unsafe symbolic-link file"
  [ -f "$path" ] || fail "required regular file is missing"
  [ "$(stat_uid "$path")" = "$(id -u)" ] || fail "file is not owned by the current user"
}

validate_regular_file_if_present() {
  local path=$1
  if [ -e "$path" ] || [ -L "$path" ]; then
    validate_regular_file "$path"
  fi
}

render_plist() {
  local output=$1
  "$PYTHON_BIN" - "$TEMPLATE" "$output" "$PYTHON_BIN" "$REFRESH_TARGET" \
    "$CODEX_HOME" "$CODEX_BIN" <<'PY'
import plistlib
import sys

template, output, python_bin, refresh, codex_home, codex_bin = sys.argv[1:]
with open(template, "rb") as source:
    document = plistlib.load(source)
replacements = {
    "__PYTHON_BIN__": python_bin,
    "__REFRESH_SCRIPT__": refresh,
    "__CODEX_HOME__": codex_home,
    "__CODEX_BIN__": codex_bin,
}

def replace(value):
    if isinstance(value, str):
        return replacements.get(value, value)
    if isinstance(value, list):
        return [replace(item) for item in value]
    if isinstance(value, dict):
        return {key: replace(item) for key, item in value.items()}
    return value

document = replace(document)
if any(marker.encode() in plistlib.dumps(document) for marker in replacements):
    raise SystemExit(1)
with open(output, "wb") as destination:
    plistlib.dump(document, destination, sort_keys=False)
PY
  chmod 600 "$output"
  plutil -lint "$output" >/dev/null
}

wait_for_idle() {
  local count=0
  local state
  while [ "$count" -lt 120 ]; do
    state=$(/bin/launchctl print "$SERVICE_TARGET" 2>/dev/null \
      | awk -F'= ' '/state = / {gsub(/[[:space:]]/, "", $2); print $2; exit}')
    if [ "$state" != "running" ]; then
      return 0
    fi
    sleep 0.5
    count=$((count + 1))
  done
  return 1
}

wait_for_refresh() {
  local started_at=$1
  local count=0
  while [ "$count" -lt 120 ]; do
    if "$PYTHON_BIN" - "$CODEX_HOME/runcat-usage.json" "$started_at" <<'PY' >/dev/null 2>&1
import json
import sys

path, started = sys.argv[1], float(sys.argv[2])
try:
    with open(path, encoding="utf-8") as source:
        snapshot = json.load(source)
except (OSError, UnicodeError, json.JSONDecodeError):
    raise SystemExit(1)
observed = snapshot.get("observedAt")
if snapshot.get("dataQuality") != "app-server":
    raise SystemExit(1)
if isinstance(observed, bool) or not isinstance(observed, (int, float)) or observed < started:
    raise SystemExit(1)
PY
    then
      return 0
    fi
    sleep 0.5
    count=$((count + 1))
  done
  return 1
}

case "$CODEX_HOME" in
  /*) ;;
  *) fail "CODEX_HOME must be an absolute path" ;;
esac
case "$CODEX_BIN" in
  /*) ;;
  *) fail "codex executable was not found as an absolute path" ;;
esac
[ -x "$PYTHON_BIN" ] || fail "system Python is unavailable"
[ -x "$CODEX_BIN" ] || fail "codex executable is unavailable"
validate_regular_file "$TEMPLATE"

if [ "$DRY_RUN" -eq 1 ]; then
  "$ROOT_DIR/scripts/install.sh" --dry-run
  PLIST_TMP=$(mktemp "${TMPDIR:-/tmp}/runcat-launchd.XXXXXX.plist")
  render_plist "$PLIST_TMP"
  echo "DRY-RUN: generated plist passed plutil -lint"
  echo "DRY-RUN: would install $LABEL.plist"
  echo "DRY-RUN: would bootstrap and kickstart $LABEL"
  exit 0
fi

"$ROOT_DIR/scripts/install.sh"
"$ROOT_DIR/scripts/verify.sh"
validate_owned_directory "$CODEX_HOME"
validate_regular_file "$REFRESH_TARGET"

if [ ! -d "$LAUNCH_AGENTS_DIR" ]; then
  validate_owned_directory "$HOME/Library"
  mkdir -m 700 -- "$LAUNCH_AGENTS_DIR"
fi
validate_owned_directory "$LAUNCH_AGENTS_DIR"
validate_regular_file_if_present "$PLIST_TARGET"

PLIST_TMP=$(mktemp "$LAUNCH_AGENTS_DIR/.${LABEL}.install.XXXXXX")
render_plist "$PLIST_TMP"

if /bin/launchctl print "$SERVICE_TARGET" >/dev/null 2>&1; then
  /bin/launchctl bootout "$SERVICE_TARGET" || fail "existing LaunchAgent could not be stopped"
fi

if [ ! -f "$PLIST_TARGET" ] || ! cmp -s "$PLIST_TMP" "$PLIST_TARGET"; then
  mv -f -- "$PLIST_TMP" "$PLIST_TARGET"
  PLIST_TMP=""
else
  rm -f -- "$PLIST_TMP"
  PLIST_TMP=""
fi
chmod 600 "$PLIST_TARGET"

BOOTSTRAP_STARTED_AT=$(date '+%s')
/bin/launchctl bootstrap "$DOMAIN" "$PLIST_TARGET" || fail "LaunchAgent bootstrap failed"
wait_for_refresh "$BOOTSTRAP_STARTED_AT" || fail "RunAtLoad AccountUsage refresh was not observed"
wait_for_idle || fail "RunAtLoad refresh did not finish"
STARTED_AT=$(date '+%s')
/bin/launchctl kickstart -k "$SERVICE_TARGET" || fail "LaunchAgent kickstart failed"
wait_for_refresh "$STARTED_AT" || fail "initial AccountUsage refresh was not observed"
wait_for_idle || fail "kickstarted refresh did not finish"
"$ROOT_DIR/scripts/verify-launchd.sh"

echo "LaunchAgent installation completed."
echo "launchd.label=$LABEL"
echo "launchd.interval=$START_INTERVAL"

#!/bin/bash
set -euo pipefail
IFS=$'\n\t'

LABEL=com.mtkanedigikital.runcat-codex-usage
PYTHON_BIN=/usr/bin/python3
START_INTERVAL=600

fail() {
  echo "ERROR: $1" >&2
  exit 1
}

[ "$#" -eq 0 ] || fail "unsupported option"
[ "$(id -u)" -ne 0 ] || fail "root execution is not allowed"

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
ROOT_DIR=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd -P)
CODEX_HOME=${CODEX_HOME:-"${HOME:?HOME is required}/.codex"}
DOMAIN="gui/$(id -u)"
SERVICE_TARGET="$DOMAIN/$LABEL"
PLIST_TARGET="$HOME/Library/LaunchAgents/$LABEL.plist"
REFRESH_TARGET="$CODEX_HOME/runcat-refresh.py"

stat_uid() {
  stat -f '%u' "$1" 2>/dev/null || stat -c '%u' "$1"
}

stat_mode() {
  stat -f '%Lp' "$1" 2>/dev/null || stat -c '%a' "$1"
}

[ ! -L "$PLIST_TARGET" ] || fail "unsafe symbolic-link plist"
[ -f "$PLIST_TARGET" ] || fail "LaunchAgent plist is missing"
[ "$(stat_uid "$PLIST_TARGET")" = "$(id -u)" ] || fail "LaunchAgent plist owner mismatch"
[ "$(stat_mode "$PLIST_TARGET")" = "600" ] || fail "LaunchAgent plist mode must be 0600"
plutil -lint "$PLIST_TARGET" >/dev/null || fail "LaunchAgent plist is invalid"

CODEX_BIN=$(
  "$PYTHON_BIN" - "$PLIST_TARGET" "$LABEL" "$PYTHON_BIN" "$REFRESH_TARGET" \
    "$CODEX_HOME" "$START_INTERVAL" <<'PY'
import os
import plistlib
import sys

path, label, python_bin, refresh, codex_home, interval = sys.argv[1:]
with open(path, "rb") as source:
    document = plistlib.load(source)
expected_arguments = [python_bin, refresh]
environment = document.get("EnvironmentVariables")
if document.get("Label") != label:
    raise SystemExit(1)
if document.get("ProgramArguments") != expected_arguments:
    raise SystemExit(1)
if document.get("StartInterval") != int(interval) or document.get("RunAtLoad") is not True:
    raise SystemExit(1)
if "KeepAlive" in document or "WorkingDirectory" in document:
    raise SystemExit(1)
if document.get("StandardOutPath") != "/dev/null" or document.get("StandardErrorPath") != "/dev/null":
    raise SystemExit(1)
if not isinstance(environment, dict) or environment.get("CODEX_HOME") != codex_home:
    raise SystemExit(1)
codex_bin = environment.get("RUNCAT_CODEX_BIN")
if not isinstance(codex_bin, str) or not os.path.isabs(codex_bin) or not os.access(codex_bin, os.X_OK):
    raise SystemExit(1)
print(codex_bin)
PY
) || fail "LaunchAgent plist values are invalid"

SERVICE_OUTPUT=$(/bin/launchctl print "$SERVICE_TARGET" 2>/dev/null) \
  || fail "LaunchAgent is not registered"
printf '%s\n' "$SERVICE_OUTPUT" | grep -F -- "$PYTHON_BIN" >/dev/null \
  || fail "registered Python path mismatch"
printf '%s\n' "$SERVICE_OUTPUT" | grep -F -- "$REFRESH_TARGET" >/dev/null \
  || fail "registered refresh path mismatch"
printf '%s\n' "$SERVICE_OUTPUT" | grep -F -- "$CODEX_BIN" >/dev/null \
  || fail "registered codex path mismatch"

STATE=$(printf '%s\n' "$SERVICE_OUTPUT" \
  | awk -F'= ' '/state = / {gsub(/[[:space:]]/, "", $2); print $2; exit}')
LAST_EXIT=$(printf '%s\n' "$SERVICE_OUTPUT" \
  | awk -F'= ' '/last exit code = / {gsub(/[[:space:]]/, "", $2); print $2; exit}')
[ "$STATE" != "running" ] || fail "LaunchAgent refresh is still running"
[ "$LAST_EXIT" = "0" ] || fail "LaunchAgent last exit status is not zero"

"$ROOT_DIR/scripts/verify.sh"

PROCESS_HITS=$(LC_ALL=C ps -axo pid=,comm=,args= | LC_ALL=C awk '
  {
    pid=$1
    executable=$2
    $1=""
    $2=""
    command=$0
    if (command ~ /awk/ || command ~ /verify-launchd[.]sh/ || command ~ /verify[.]sh/) next
    is_python = executable ~ /[Pp]ython/ || executable ~ /runcat-(account-usage|refresh)[.]py/
    is_codex = executable ~ /[Cc]odex/
    if (is_codex && command ~ /app-server/) print "app-server pid=" pid
    else if (is_python && command ~ /runcat-account-usage[.]py/) print "helper pid=" pid
    else if (is_python && command ~ /runcat-refresh[.]py/) print "refresh pid=" pid
  }
')
if [ -n "$PROCESS_HITS" ]; then
  echo "$PROCESS_HITS" >&2
  fail "residual refresh process detected"
fi

echo "launchd.plist=ok"
echo "launchd.label=$LABEL"
echo "launchd.interval=$START_INTERVAL"
echo "launchd.runAtLoad=true"
echo "launchd.registered=true"
echo "launchd.state=$STATE"
echo "launchd.lastExitStatus=$LAST_EXIT"
echo "launchd.processes=none"

#!/bin/bash
set -euo pipefail
IFS=$'\n\t'

DRY_RUN=0

usage() {
  echo "Usage: scripts/verify.sh [--dry-run]" >&2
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
PYTHON_BIN=${PYTHON_BIN:-python3}
ACCOUNT_NAME=runcat-account-usage.py
HOOK_NAME=runcat-hook.py
REFRESH_NAME=runcat-refresh.py
ACCOUNT_SOURCE="$ROOT_DIR/$ACCOUNT_NAME"
HOOK_SOURCE="$ROOT_DIR/$HOOK_NAME"
REFRESH_SOURCE="$ROOT_DIR/$REFRESH_NAME"
ACCOUNT_TARGET="$CODEX_HOME/$ACCOUNT_NAME"
HOOK_TARGET="$CODEX_HOME/$HOOK_NAME"
REFRESH_TARGET="$CODEX_HOME/$REFRESH_NAME"
HOOKS_FILE="$CODEX_HOME/hooks.json"
USAGE_FILE="$CODEX_HOME/runcat-usage.json"

stat_uid() {
  stat -f '%u' "$1" 2>/dev/null || stat -c '%u' "$1"
}

stat_mode() {
  stat -f '%Lp' "$1" 2>/dev/null || stat -c '%a' "$1"
}

sha256_file() {
  if command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | awk '{print $1}'
  else
    sha256sum "$1" | awk '{print $1}'
  fi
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

validate_owned_directory "$CODEX_HOME"
validate_regular_file "$ACCOUNT_SOURCE"
validate_regular_file "$HOOK_SOURCE"
validate_regular_file "$REFRESH_SOURCE"
validate_regular_file "$ACCOUNT_TARGET"
validate_regular_file "$HOOK_TARGET"
validate_regular_file "$REFRESH_TARGET"
validate_regular_file "$HOOKS_FILE"
validate_regular_file "$USAGE_FILE"

[ "$(sha256_file "$ACCOUNT_SOURCE")" = "$(sha256_file "$ACCOUNT_TARGET")" ] \
  || fail "account helper SHA-256 mismatch"
[ "$(sha256_file "$HOOK_SOURCE")" = "$(sha256_file "$HOOK_TARGET")" ] \
  || fail "hook SHA-256 mismatch"
[ "$(sha256_file "$REFRESH_SOURCE")" = "$(sha256_file "$REFRESH_TARGET")" ] \
  || fail "refresh SHA-256 mismatch"
[ "$(stat_mode "$ACCOUNT_TARGET")" = "700" ] || fail "account helper mode must be 0700"
[ "$(stat_mode "$HOOK_TARGET")" = "700" ] || fail "hook mode must be 0700"
[ "$(stat_mode "$REFRESH_TARGET")" = "700" ] || fail "refresh mode must be 0700"

"$PYTHON_BIN" - "$HOOKS_FILE" "$HOOK_TARGET" <<'PY'
import json
import sys

hooks_path, target = sys.argv[1:]
try:
    with open(hooks_path, encoding="utf-8") as source:
        document = json.load(source)
except (OSError, UnicodeError, json.JSONDecodeError):
    raise SystemExit(1)

accepted_commands = {target, "~/.codex/runcat-hook.py", "$HOME/.codex/runcat-hook.py"}
for group in document.get("hooks", {}).get("Stop", []):
    if not isinstance(group, dict):
        continue
    for hook in group.get("hooks", []):
        if not isinstance(hook, dict):
            continue
        timeout = hook.get("timeout")
        if (
            hook.get("type") == "command"
            and hook.get("command") in accepted_commands
            and not isinstance(timeout, bool)
            and timeout == 5
        ):
            print("hooks.stop=ok")
            raise SystemExit(0)
raise SystemExit(1)
PY

"$PYTHON_BIN" - "$USAGE_FILE" <<'PY'
import datetime
import json
import re
import sys

path = sys.argv[1]
try:
    with open(path, encoding="utf-8") as source:
        document = json.load(source)
except (OSError, UnicodeError, json.JSONDecodeError):
    raise SystemExit(1)

if document.get("producer") != "runcat-codex-usage":
    raise SystemExit(1)
if document.get("producerVersion") != 2:
    raise SystemExit(1)
required_strings = ("dataQuality", "metricsBarValue", "lastUpdatedDate")
if any(not isinstance(document.get(name), str) or not document[name] for name in required_strings):
    raise SystemExit(1)
if document["dataQuality"] not in {"app-server", "transcript-fallback", "no-data"}:
    raise SystemExit(1)
if re.fullmatch(r"(?:7d )?\d+(?:\.\d+)?%", document["metricsBarValue"]) is None:
    raise SystemExit(1)
try:
    datetime.datetime.strptime(document["lastUpdatedDate"], "%Y-%m-%dT%H:%M:%SZ")
except ValueError:
    raise SystemExit(1)

print("json.valid=true")
print("producer=runcat-codex-usage")
print("producerVersion=2")
print("dataQuality=" + document["dataQuality"])
print("metricsBarValue=" + document["metricsBarValue"])
print("lastUpdatedDate=" + document["lastUpdatedDate"])
PY

PROCESS_HITS=$(LC_ALL=C ps -axo pid=,comm=,args= | LC_ALL=C awk '
  {
    pid=$1
    executable=$2
    $1=""
    $2=""
    command=$0
    if (command ~ /awk/ || command ~ /verify[.]sh/) next
    is_python = executable ~ /[Pp]ython/ || executable ~ /runcat-(account-usage|hook|refresh)[.]py/
    is_codex = executable ~ /[Cc]odex/
    if (is_codex && command ~ /app-server/) print "app-server pid=" pid
    else if (is_python && command ~ /runcat-account-usage[.]py/) print "helper pid=" pid
    else if (is_python && command ~ /runcat-hook[.]py/) print "hook pid=" pid
    else if (is_python && command ~ /runcat-refresh[.]py/) print "refresh pid=" pid
  }
')
if [ -n "$PROCESS_HITS" ]; then
  echo "$PROCESS_HITS" >&2
  fail "residual RunCat/Codex process detected"
fi

echo "files.sha256=ok"
echo "files.mode=0700"
echo "processes=none"
[ "$DRY_RUN" -eq 0 ] || echo "DRY-RUN: verification is read-only"

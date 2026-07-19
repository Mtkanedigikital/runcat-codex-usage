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
HOOKS_FILE="$CODEX_HOME/hooks.json"
USAGE_FILE="$CODEX_HOME/runcat-usage.json"
CONFIG_FILE="$CODEX_HOME/runcat-codex-usage-config.json"
NAMES=(
  runcat-account-usage.py
  runcat_config.py
  runcat-configure
  runcat-hook.py
  runcat-refresh.py
)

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
for name in "${NAMES[@]}"; do
  source="$ROOT_DIR/$name"
  target="$CODEX_HOME/$name"
  validate_regular_file "$source"
  validate_regular_file "$target"
  [ "$(sha256_file "$source")" = "$(sha256_file "$target")" ] \
    || fail "$name SHA-256 mismatch"
  [ "$(stat_mode "$target")" = "700" ] || fail "$name mode must be 0700"
done
validate_regular_file "$HOOKS_FILE"
validate_regular_file "$USAGE_FILE"

"$PYTHON_BIN" - "$HOOKS_FILE" "$CODEX_HOME/runcat-hook.py" <<'PY'
import json
import sys

hooks_path, target = sys.argv[1:]
try:
    with open(hooks_path, encoding="utf-8") as source:
        document = json.load(source)
except (OSError, UnicodeError, json.JSONDecodeError):
    raise SystemExit(1)
accepted = {target, "~/.codex/runcat-hook.py", "$HOME/.codex/runcat-hook.py"}
for group in document.get("hooks", {}).get("Stop", []):
    if not isinstance(group, dict):
        continue
    for hook in group.get("hooks", []):
        timeout = hook.get("timeout") if isinstance(hook, dict) else None
        if (isinstance(hook, dict) and hook.get("type") == "command"
                and hook.get("command") in accepted and not isinstance(timeout, bool)
                and timeout == 5):
            print("hooks.stop=ok")
            raise SystemExit(0)
raise SystemExit(1)
PY

"$PYTHON_BIN" - "$USAGE_FILE" "$CONFIG_FILE" <<'PY'
import datetime
import json
import os
import re
import stat
import sys

usage_path, config_path = sys.argv[1:]
try:
    with open(usage_path, encoding="utf-8") as source:
        document = json.load(source)
except (OSError, UnicodeError, json.JSONDecodeError):
    raise SystemExit(1)
if document.get("producer") != "runcat-codex-usage" or document.get("producerVersion") != 2:
    raise SystemExit(1)
if document.get("dataQuality") not in {"app-server", "transcript-fallback", "no-data"}:
    raise SystemExit(1)
metrics = document.get("metrics")
if not isinstance(metrics, list) or not all(isinstance(metric, dict) for metric in metrics):
    raise SystemExit(1)
allowed_titles = {
    "Model", "Context Used", "5h Remaining", "5h Reset",
    "7d Remaining", "7d Reset", "Source", "Context", "7d", "Reset",
}
if any(metric.get("title") not in allowed_titles for metric in metrics):
    raise SystemExit(1)
legacy_titles = {"Context", "7d", "Reset"}
schema = "legacy-compatible" if any(metric.get("title") in legacy_titles for metric in metrics) else "current"
bar = document.get("metricsBarValue")
if bar is not None and (
        not isinstance(bar, str)
        or re.fullmatch(
            r"(?:(?:(?:Ctx|5h|7d) )?\d+(?:\.\d+)?%|(?:Ctx|5h|7d) N/A)", bar
        ) is None
):
    raise SystemExit(1)
try:
    datetime.datetime.strptime(document["lastUpdatedDate"], "%Y-%m-%dT%H:%M:%SZ")
except (KeyError, TypeError, ValueError):
    raise SystemExit(1)

if os.path.lexists(config_path):
    info = os.lstat(config_path)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
        raise SystemExit(1)
    try:
        with open(config_path, encoding="utf-8") as source:
            config = json.load(source)
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise SystemExit(1)
    if not isinstance(config, dict):
        raise SystemExit(1)
    if config.get("metricsBar", "context") not in {"context", "five_hour", "weekly"}:
        raise SystemExit(1)
    for key in ("showFiveHour", "showWeekly", "showResetTimes"):
        if key in config and not isinstance(config[key], bool):
            raise SystemExit(1)
    print("settings.valid=true")
else:
    print("settings.defaults=true")
print("json.valid=true")
print("json.schema=" + schema)
print("producer=runcat-codex-usage")
print("producerVersion=2")
print("dataQuality=valid")
print("metricsBarValue=valid" if bar is not None else "metricsBarValue=omitted")
print("lastUpdatedDate=valid")
PY

PROCESS_HITS=$(LC_ALL=C ps -axo pid=,comm=,args= | LC_ALL=C awk '
  {
    pid=$1; executable=$2; $1=""; $2=""; command=$0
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
echo "files.count=5"
echo "processes=none"
[ "$DRY_RUN" -eq 0 ] || echo "DRY-RUN: verification is read-only"

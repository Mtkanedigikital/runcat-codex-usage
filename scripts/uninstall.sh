#!/bin/bash
set -euo pipefail
IFS=$'\n\t'

DRY_RUN=0
PURGE_DATA=0

usage() {
  echo "Usage: scripts/uninstall.sh [--dry-run] [--purge-data]" >&2
}

fail() {
  echo "ERROR: $1" >&2
  exit 1
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1 ;;
    --purge-data) PURGE_DATA=1 ;;
    -h|--help) usage; exit 0 ;;
    *) usage; fail "unsupported option" ;;
  esac
  shift
done

[ "$(id -u)" -ne 0 ] || fail "root execution is not allowed"

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
ROOT_DIR=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd -P)
CODEX_HOME=${CODEX_HOME:-"${HOME:?HOME is required}/.codex"}
LABEL=com.mtkanedigikital.runcat-codex-usage
DOMAIN="gui/$(id -u)"
LAUNCH_AGENT_PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOGS_DIR="$CODEX_HOME/logs"
LOG_TARGET="$LOGS_DIR/runcat-account-usage.log"
CONFIG_TARGET="$CODEX_HOME/runcat-codex-usage-config.json"
CONFIG_LOCK_TARGET="$CODEX_HOME/runcat-codex-usage-config.json.lock"
USAGE_TARGET="$CODEX_HOME/runcat-usage.json"
USAGE_LOCK_TARGET="$CODEX_HOME/runcat-usage.json.lock"
RUNTIME_TARGETS=(
  "$CODEX_HOME/runcat-account-usage.py"
  "$CODEX_HOME/runcat_config.py"
  "$CODEX_HOME/runcat-configure"
  "$CODEX_HOME/runcat-hook.py"
  "$CODEX_HOME/runcat-refresh.py"
)

stat_uid() {
  stat -f '%u' "$1" 2>/dev/null || stat -c '%u' "$1"
}

validate_owned_directory() {
  local path=$1
  local mode
  [ ! -L "$path" ] || fail "unsafe symbolic-link directory"
  [ -d "$path" ] || fail "required directory is missing"
  [ "$(stat_uid "$path")" = "$(id -u)" ] || fail "directory is not owned by the current user"
  mode=$(stat -f '%Lp' "$path" 2>/dev/null || stat -c '%a' "$path")
  [ $((8#$mode & 0022)) -eq 0 ] || fail "directory is writable by group or other users"
}

validate_regular_file_if_present() {
  local path=$1
  if [ -e "$path" ] || [ -L "$path" ]; then
    [ ! -L "$path" ] || fail "unsafe symbolic-link file"
    [ -f "$path" ] || fail "path is not a regular file"
    [ "$(stat_uid "$path")" = "$(id -u)" ] || fail "file is not owned by the current user"
  fi
}

ensure_backup_directory() {
  local path=$1
  if [ -e "$path" ] || [ -L "$path" ]; then
    validate_owned_directory "$path"
  else
    mkdir -m 700 -- "$path"
  fi
}

validate_owned_directory "$CODEX_HOME"
for path in "${RUNTIME_TARGETS[@]}"; do
  validate_regular_file_if_present "$path"
done

if [ -e "$LAUNCH_AGENT_PLIST" ] || [ -L "$LAUNCH_AGENT_PLIST" ]; then
  fail "LaunchAgent plist is still installed; run scripts/uninstall-launchd.sh first"
fi
if /bin/launchctl print "$DOMAIN/$LABEL" 2>/dev/null \
  | grep -F -- "$CODEX_HOME/runcat-refresh.py" >/dev/null; then
  fail "LaunchAgent is still registered; run scripts/uninstall-launchd.sh first"
fi

TARGETS=("${RUNTIME_TARGETS[@]}")
if [ "$PURGE_DATA" -eq 1 ]; then
  for path in "$USAGE_TARGET" "$USAGE_LOCK_TARGET" "$CONFIG_TARGET" \
    "$CONFIG_LOCK_TARGET" "$LOG_TARGET"; do
    validate_regular_file_if_present "$path"
    TARGETS+=("$path")
  done
fi

EXISTING=()
for path in "${TARGETS[@]}"; do
  [ ! -f "$path" ] || EXISTING+=("$path")
done

if [ "${#EXISTING[@]}" -eq 0 ]; then
  echo "Nothing to uninstall."
  echo "Settings, RunCat JSON, logs, and hooks.json were not modified."
  exit 0
fi

if [ "$DRY_RUN" -eq 1 ]; then
  for path in "${EXISTING[@]}"; do
    echo "DRY-RUN: would back up and remove $(basename -- "$path")"
  done
  if [ "$PURGE_DATA" -eq 0 ]; then
    echo "DRY-RUN: settings, RunCat JSON, locks, and logs would remain unchanged"
  fi
  echo "DRY-RUN: hooks.json would remain unchanged"
  exit 0
fi

BACKUPS_DIR="$CODEX_HOME/backups"
PROJECT_BACKUPS_DIR="$BACKUPS_DIR/runcat-codex-usage"
ensure_backup_directory "$BACKUPS_DIR"
ensure_backup_directory "$PROJECT_BACKUPS_DIR"
TIMESTAMP=$(date '+%Y%m%d-%H%M%S')
BACKUP_DIR="$PROJECT_BACKUPS_DIR/$TIMESTAMP"
if [ -e "$BACKUP_DIR" ] || [ -L "$BACKUP_DIR" ]; then
  BACKUP_DIR="$PROJECT_BACKUPS_DIR/${TIMESTAMP}-$$"
fi
mkdir -m 700 -- "$BACKUP_DIR"

for path in "${EXISTING[@]}"; do
  cp -p -- "$path" "$BACKUP_DIR/$(basename -- "$path")"
done

remove_failed=0
for path in "${EXISTING[@]}"; do
  rm -f -- "$path" || remove_failed=1
done
if [ "$remove_failed" -ne 0 ]; then
  echo "Uninstall was incomplete. Restore files from the reported backup." >&2
  fail "uninstall failed"
fi

echo "Uninstall completed."
echo "Backup: CODEX_HOME/backups/runcat-codex-usage/$(basename -- "$BACKUP_DIR")"
if [ "$PURGE_DATA" -eq 0 ]; then
  echo "Settings, RunCat JSON, locks, and logs were retained."
else
  echo "Settings, RunCat JSON, locks, and the account helper log were purged."
fi
echo "hooks.json was not modified."
echo "Workspace files were not modified."

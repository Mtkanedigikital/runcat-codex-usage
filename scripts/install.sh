#!/bin/bash
set -euo pipefail
IFS=$'\n\t'

DRY_RUN=0

usage() {
  echo "Usage: scripts/install.sh [--dry-run]" >&2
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
CONFIG_FILE="$CODEX_HOME/runcat-codex-usage-config.json"
NAMES=(
  runcat-account-usage.py
  runcat_config.py
  runcat-configure
  runcat-hook.py
  runcat-refresh.py
)
SOURCES=()
TARGETS=()
CHANGES=()
EXISTED=()
TEMP_FILES=()
TEST_TMP=""

for name in "${NAMES[@]}"; do
  SOURCES+=("$ROOT_DIR/$name")
  TARGETS+=("$CODEX_HOME/$name")
done

cleanup() {
  local path
  set +u
  for path in "${TEMP_FILES[@]}"; do
    [ -z "$path" ] || rm -f -- "$path" 2>/dev/null || true
  done
  if [ -n "$TEST_TMP" ] && [ -d "$TEST_TMP" ]; then
    rm -rf -- "$TEST_TMP"
  fi
  set -u
}
trap cleanup EXIT HUP INT TERM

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

show_hook_example() {
  cat >&2 <<'EOF'
Required Stop hook was not found. hooks.json was not changed.
Add an equivalent entry manually:
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "~/.codex/runcat-hook.py",
            "timeout": 5
          }
        ]
      }
    ]
  }
}
EOF
}

validate_hooks() {
  validate_regular_file_if_present "$HOOKS_FILE"
  [ -f "$HOOKS_FILE" ] || return 1
  "$PYTHON_BIN" - "$HOOKS_FILE" "$CODEX_HOME/runcat-hook.py" <<'PY'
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
        if (hook.get("type") == "command" and hook.get("command") in accepted_commands
                and not isinstance(timeout, bool) and timeout == 5):
            raise SystemExit(0)
raise SystemExit(1)
PY
}

run_preflight_tests() {
  TEST_TMP=$(mktemp -d "${TMPDIR:-/tmp}/runcat-install-test.XXXXXX")
  echo "Running Python syntax checks..."
  PYTHONPYCACHEPREFIX="$TEST_TMP/pycache" "$PYTHON_BIN" -m py_compile \
    "$ROOT_DIR/runcat-account-usage.py" "$ROOT_DIR/runcat_config.py" \
    "$ROOT_DIR/runcat-hook.py" "$ROOT_DIR/runcat-refresh.py" \
    "$ROOT_DIR/test_runcat_usage.py" "$ROOT_DIR/test_runcat_refresh.py" \
    "$ROOT_DIR/test_runcat_config.py" "$ROOT_DIR/test_readme.py" || return 1
  echo "Running Python tests..."
  (
    cd -- "$ROOT_DIR"
    PYTHONPYCACHEPREFIX="$TEST_TMP/pycache" PYTHONWARNINGS=error::ResourceWarning \
      "$PYTHON_BIN" -m unittest -v \
      test_runcat_usage.py test_runcat_refresh.py test_runcat_config.py test_readme.py
  ) || return 1
}

restore_previous_files() {
  local backup_dir=$1
  local index
  local temporary
  set +e
  for index in "${!NAMES[@]}"; do
    [ "${CHANGES[$index]}" -eq 1 ] || continue
    if [ "${EXISTED[$index]}" -eq 1 ]; then
      temporary=$(mktemp "$CODEX_HOME/.${NAMES[$index]}.restore.XXXXXX")
      install -m 700 -- "$backup_dir/${NAMES[$index]}" "$temporary"
      mv -f -- "$temporary" "${TARGETS[$index]}"
    else
      rm -f -- "${TARGETS[$index]}"
    fi
  done
  set -e
}

validate_owned_directory "$CODEX_HOME"
validate_regular_file_if_present "$CONFIG_FILE"
if [ -f "$CONFIG_FILE" ] && [ "$(stat_mode "$CONFIG_FILE")" != "600" ]; then
  fail "settings file mode must be 0600"
fi

for index in "${!NAMES[@]}"; do
  [ ! -L "${SOURCES[$index]}" ] && [ -f "${SOURCES[$index]}" ] \
    || fail "workspace runtime file is unsafe or missing"
  validate_regular_file_if_present "${TARGETS[$index]}"
done

if ! validate_hooks; then
  show_hook_example
  exit 2
fi
if ! run_preflight_tests; then
  fail "preflight tests failed; CODEX_HOME was not modified"
fi

for index in "${!NAMES[@]}"; do
  change=1
  existed=0
  if [ -f "${TARGETS[$index]}" ]; then
    existed=1
    if [ "$(sha256_file "${SOURCES[$index]}")" = "$(sha256_file "${TARGETS[$index]}")" ] \
      && [ "$(stat_mode "${TARGETS[$index]}")" = "700" ]; then
      change=0
    fi
  fi
  CHANGES+=("$change")
  EXISTED+=("$existed")
done

needs_change=0
for change in "${CHANGES[@]}"; do
  [ "$change" -eq 0 ] || needs_change=1
done
if [ "$needs_change" -eq 0 ]; then
  echo "Already installed and up to date."
  exit 0
fi

if [ "$DRY_RUN" -eq 1 ]; then
  for index in "${!NAMES[@]}"; do
    [ "${CHANGES[$index]}" -eq 0 ] || echo "DRY-RUN: would install ${NAMES[$index]}"
  done
  [ ! -f "$CONFIG_FILE" ] || echo "DRY-RUN: settings would be backed up and left unchanged"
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

for index in "${!NAMES[@]}"; do
  if [ "${CHANGES[$index]}" -eq 1 ] && [ "${EXISTED[$index]}" -eq 1 ]; then
    cp -p -- "${TARGETS[$index]}" "$BACKUP_DIR/${NAMES[$index]}"
  fi
done
if [ -f "$CONFIG_FILE" ]; then
  cp -p -- "$CONFIG_FILE" "$BACKUP_DIR/$(basename -- "$CONFIG_FILE")"
fi

for index in "${!NAMES[@]}"; do
  temporary=""
  if [ "${CHANGES[$index]}" -eq 1 ]; then
    temporary=$(mktemp "$CODEX_HOME/.${NAMES[$index]}.install.XXXXXX")
    install -m 700 -- "${SOURCES[$index]}" "$temporary"
  fi
  TEMP_FILES+=("$temporary")
done

deploy_failed=0
for index in "${!NAMES[@]}"; do
  if [ "$deploy_failed" -eq 0 ] && [ "${CHANGES[$index]}" -eq 1 ]; then
    if mv -f -- "${TEMP_FILES[$index]}" "${TARGETS[$index]}"; then
      TEMP_FILES[$index]=""
    else
      deploy_failed=1
    fi
  fi
done
if [ "$deploy_failed" -ne 0 ]; then
  restore_previous_files "$BACKUP_DIR"
  fail "installation failed and previous files were restored"
fi

for index in "${!NAMES[@]}"; do
  if [ "$(sha256_file "${SOURCES[$index]}")" != "$(sha256_file "${TARGETS[$index]}")" ] \
    || [ "$(stat_mode "${TARGETS[$index]}")" != "700" ]; then
    restore_previous_files "$BACKUP_DIR"
    fail "post-install verification failed and previous files were restored"
  fi
done

echo "Installation completed."
echo "Backup: CODEX_HOME/backups/runcat-codex-usage/$(basename -- "$BACKUP_DIR")"
echo "Settings were backed up when present and were not modified."
echo "hooks.json was verified and not modified."

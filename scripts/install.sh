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
TEST_TMP=""
ACCOUNT_TMP=""
HOOK_TMP=""
REFRESH_TMP=""

cleanup() {
  [ -z "$ACCOUNT_TMP" ] || rm -f -- "$ACCOUNT_TMP" 2>/dev/null || true
  [ -z "$HOOK_TMP" ] || rm -f -- "$HOOK_TMP" 2>/dev/null || true
  [ -z "$REFRESH_TMP" ] || rm -f -- "$REFRESH_TMP" 2>/dev/null || true
  if [ -n "$TEST_TMP" ] && [ -d "$TEST_TMP" ]; then
    rm -rf -- "$TEST_TMP"
  fi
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
  cat >&2 <<EOF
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
            raise SystemExit(0)
raise SystemExit(1)
PY
}

run_preflight_tests() {
  TEST_TMP=$(mktemp -d "${TMPDIR:-/tmp}/runcat-install-test.XXXXXX")
  echo "Running Python syntax checks..."
  PYTHONPYCACHEPREFIX="$TEST_TMP/pycache" "$PYTHON_BIN" -m py_compile \
    "$ACCOUNT_SOURCE" "$HOOK_SOURCE" "$REFRESH_SOURCE" \
    "$ROOT_DIR/test_runcat_usage.py" "$ROOT_DIR/test_runcat_refresh.py" || return 1
  echo "Running Python tests..."
  (
    cd -- "$ROOT_DIR"
    PYTHONPYCACHEPREFIX="$TEST_TMP/pycache" \
      PYTHONWARNINGS=error::ResourceWarning \
      "$PYTHON_BIN" -m unittest -v test_runcat_usage.py test_runcat_refresh.py
  ) || return 1
}

restore_previous_files() {
  local backup_dir=$1
  local account_existed=$2
  local hook_existed=$3
  local account_changed=$4
  local hook_changed=$5
  local refresh_existed=$6
  local refresh_changed=$7
  set +e
  if [ "$account_changed" -eq 1 ]; then
    if [ "$account_existed" -eq 1 ]; then
      ACCOUNT_TMP=$(mktemp "$CODEX_HOME/.${ACCOUNT_NAME}.restore.XXXXXX")
      install -m 700 -- "$backup_dir/$ACCOUNT_NAME" "$ACCOUNT_TMP"
      mv -f -- "$ACCOUNT_TMP" "$ACCOUNT_TARGET"
    else
      rm -f -- "$ACCOUNT_TARGET"
    fi
  fi
  if [ "$hook_changed" -eq 1 ]; then
    if [ "$hook_existed" -eq 1 ]; then
      HOOK_TMP=$(mktemp "$CODEX_HOME/.${HOOK_NAME}.restore.XXXXXX")
      install -m 700 -- "$backup_dir/$HOOK_NAME" "$HOOK_TMP"
      mv -f -- "$HOOK_TMP" "$HOOK_TARGET"
    else
      rm -f -- "$HOOK_TARGET"
    fi
  fi
  if [ "$refresh_changed" -eq 1 ]; then
    if [ "$refresh_existed" -eq 1 ]; then
      REFRESH_TMP=$(mktemp "$CODEX_HOME/.${REFRESH_NAME}.restore.XXXXXX")
      install -m 700 -- "$backup_dir/$REFRESH_NAME" "$REFRESH_TMP"
      mv -f -- "$REFRESH_TMP" "$REFRESH_TARGET"
    else
      rm -f -- "$REFRESH_TARGET"
    fi
  fi
  set -e
}

show_restore_commands() {
  local backup_dir=$1
  local backup_name
  backup_name=$(basename -- "$backup_dir")
  echo "Backup: CODEX_HOME/backups/runcat-codex-usage/$backup_name" >&2
  echo "Restore with the following commands if needed:" >&2
  if [ -f "$backup_dir/$ACCOUNT_NAME" ]; then
    printf 'install -m 700 "$CODEX_HOME/backups/runcat-codex-usage/%s/%s" "$CODEX_HOME/%s"\n' \
      "$backup_name" "$ACCOUNT_NAME" "$ACCOUNT_NAME" >&2
  fi
  if [ -f "$backup_dir/$HOOK_NAME" ]; then
    printf 'install -m 700 "$CODEX_HOME/backups/runcat-codex-usage/%s/%s" "$CODEX_HOME/%s"\n' \
      "$backup_name" "$HOOK_NAME" "$HOOK_NAME" >&2
  fi
  if [ -f "$backup_dir/$REFRESH_NAME" ]; then
    printf 'install -m 700 "$CODEX_HOME/backups/runcat-codex-usage/%s/%s" "$CODEX_HOME/%s"\n' \
      "$backup_name" "$REFRESH_NAME" "$REFRESH_NAME" >&2
  fi
}

validate_owned_directory "$CODEX_HOME"
[ ! -L "$ACCOUNT_SOURCE" ] && [ -f "$ACCOUNT_SOURCE" ] || fail "workspace account helper is unsafe or missing"
[ ! -L "$HOOK_SOURCE" ] && [ -f "$HOOK_SOURCE" ] || fail "workspace hook is unsafe or missing"
[ ! -L "$REFRESH_SOURCE" ] && [ -f "$REFRESH_SOURCE" ] || fail "workspace refresh is unsafe or missing"
validate_regular_file_if_present "$ACCOUNT_TARGET"
validate_regular_file_if_present "$HOOK_TARGET"
validate_regular_file_if_present "$REFRESH_TARGET"

if ! validate_hooks; then
  show_hook_example
  exit 2
fi

if ! run_preflight_tests; then
  fail "preflight tests failed; CODEX_HOME was not modified"
fi

ACCOUNT_CHANGE=1
HOOK_CHANGE=1
REFRESH_CHANGE=1
ACCOUNT_EXISTED=0
HOOK_EXISTED=0
REFRESH_EXISTED=0
if [ -f "$ACCOUNT_TARGET" ]; then
  ACCOUNT_EXISTED=1
  if [ "$(sha256_file "$ACCOUNT_SOURCE")" = "$(sha256_file "$ACCOUNT_TARGET")" ] \
    && [ "$(stat_mode "$ACCOUNT_TARGET")" = "700" ]; then
    ACCOUNT_CHANGE=0
  fi
fi
if [ -f "$HOOK_TARGET" ]; then
  HOOK_EXISTED=1
  if [ "$(sha256_file "$HOOK_SOURCE")" = "$(sha256_file "$HOOK_TARGET")" ] \
    && [ "$(stat_mode "$HOOK_TARGET")" = "700" ]; then
    HOOK_CHANGE=0
  fi
fi
if [ -f "$REFRESH_TARGET" ]; then
  REFRESH_EXISTED=1
  if [ "$(sha256_file "$REFRESH_SOURCE")" = "$(sha256_file "$REFRESH_TARGET")" ] \
    && [ "$(stat_mode "$REFRESH_TARGET")" = "700" ]; then
    REFRESH_CHANGE=0
  fi
fi

if [ "$ACCOUNT_CHANGE" -eq 0 ] && [ "$HOOK_CHANGE" -eq 0 ] && [ "$REFRESH_CHANGE" -eq 0 ]; then
  echo "Already installed and up to date."
  exit 0
fi

if [ "$DRY_RUN" -eq 1 ]; then
  [ "$ACCOUNT_CHANGE" -eq 0 ] || echo "DRY-RUN: would install $ACCOUNT_NAME"
  [ "$HOOK_CHANGE" -eq 0 ] || echo "DRY-RUN: would install $HOOK_NAME"
  [ "$REFRESH_CHANGE" -eq 0 ] || echo "DRY-RUN: would install $REFRESH_NAME"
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

if [ "$ACCOUNT_CHANGE" -eq 1 ] && [ "$ACCOUNT_EXISTED" -eq 1 ]; then
  cp -p -- "$ACCOUNT_TARGET" "$BACKUP_DIR/$ACCOUNT_NAME"
fi
if [ "$HOOK_CHANGE" -eq 1 ] && [ "$HOOK_EXISTED" -eq 1 ]; then
  cp -p -- "$HOOK_TARGET" "$BACKUP_DIR/$HOOK_NAME"
fi
if [ "$REFRESH_CHANGE" -eq 1 ] && [ "$REFRESH_EXISTED" -eq 1 ]; then
  cp -p -- "$REFRESH_TARGET" "$BACKUP_DIR/$REFRESH_NAME"
fi

if [ "$ACCOUNT_CHANGE" -eq 1 ]; then
  ACCOUNT_TMP=$(mktemp "$CODEX_HOME/.${ACCOUNT_NAME}.install.XXXXXX")
  install -m 700 -- "$ACCOUNT_SOURCE" "$ACCOUNT_TMP"
fi
if [ "$HOOK_CHANGE" -eq 1 ]; then
  HOOK_TMP=$(mktemp "$CODEX_HOME/.${HOOK_NAME}.install.XXXXXX")
  install -m 700 -- "$HOOK_SOURCE" "$HOOK_TMP"
fi
if [ "$REFRESH_CHANGE" -eq 1 ]; then
  REFRESH_TMP=$(mktemp "$CODEX_HOME/.${REFRESH_NAME}.install.XXXXXX")
  install -m 700 -- "$REFRESH_SOURCE" "$REFRESH_TMP"
fi

DEPLOY_FAILED=0
if [ "$ACCOUNT_CHANGE" -eq 1 ]; then
  mv -f -- "$ACCOUNT_TMP" "$ACCOUNT_TARGET" || DEPLOY_FAILED=1
fi
if [ "$DEPLOY_FAILED" -eq 0 ] && [ "$HOOK_CHANGE" -eq 1 ]; then
  mv -f -- "$HOOK_TMP" "$HOOK_TARGET" || DEPLOY_FAILED=1
fi
if [ "$DEPLOY_FAILED" -eq 0 ] && [ "$REFRESH_CHANGE" -eq 1 ]; then
  mv -f -- "$REFRESH_TMP" "$REFRESH_TARGET" || DEPLOY_FAILED=1
fi
if [ "$DEPLOY_FAILED" -ne 0 ]; then
  restore_previous_files "$BACKUP_DIR" "$ACCOUNT_EXISTED" "$HOOK_EXISTED" \
    "$ACCOUNT_CHANGE" "$HOOK_CHANGE" "$REFRESH_EXISTED" "$REFRESH_CHANGE"
  show_restore_commands "$BACKUP_DIR"
  fail "installation failed and previous files were restored"
fi

if [ "$(sha256_file "$ACCOUNT_SOURCE")" != "$(sha256_file "$ACCOUNT_TARGET")" ] \
  || [ "$(sha256_file "$HOOK_SOURCE")" != "$(sha256_file "$HOOK_TARGET")" ] \
  || [ "$(sha256_file "$REFRESH_SOURCE")" != "$(sha256_file "$REFRESH_TARGET")" ] \
  || [ "$(stat_mode "$ACCOUNT_TARGET")" != "700" ] \
  || [ "$(stat_mode "$HOOK_TARGET")" != "700" ] \
  || [ "$(stat_mode "$REFRESH_TARGET")" != "700" ]; then
  restore_previous_files "$BACKUP_DIR" "$ACCOUNT_EXISTED" "$HOOK_EXISTED" \
    "$ACCOUNT_CHANGE" "$HOOK_CHANGE" "$REFRESH_EXISTED" "$REFRESH_CHANGE"
  show_restore_commands "$BACKUP_DIR"
  fail "post-install verification failed and previous files were restored"
fi

echo "Installation completed."
echo "Backup: CODEX_HOME/backups/runcat-codex-usage/$(basename -- "$BACKUP_DIR")"
echo "hooks.json was verified and not modified."

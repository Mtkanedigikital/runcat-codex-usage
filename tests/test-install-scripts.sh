#!/bin/bash
set -euo pipefail
IFS=$'\n\t'

ROOT_DIR=$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
TEST_ROOT=$(mktemp -d "${TMPDIR:-/tmp}/runcat-script-tests.XXXXXX")
trap 'rm -rf -- "$TEST_ROOT"' EXIT HUP INT TERM

fail() {
  echo "TEST ERROR: $1" >&2
  exit 1
}

sha256_file() {
  shasum -a 256 "$1" | awk '{print $1}'
}

mode_of() {
  stat -f '%Lp' "$1" 2>/dev/null || stat -c '%a' "$1"
}

write_hooks() {
  local path=$1
  local command=$2
  mkdir -p -- "$(dirname -- "$path")"
  cat >"$path" <<EOF
{"hooks":{"Stop":[{"hooks":[{"type":"command","command":"$command","timeout":5}]}]}}
EOF
  chmod 600 "$path"
}

FAKE_HOME="$TEST_ROOT/home with spaces"
FAKE_CODEX_HOME="$FAKE_HOME/.codex"
mkdir -m 700 -p -- "$FAKE_CODEX_HOME/logs"
write_hooks "$FAKE_CODEX_HOME/hooks.json" "$FAKE_CODEX_HOME/runcat-hook.py"
printf 'old account\n' >"$FAKE_CODEX_HOME/runcat-account-usage.py"
printf 'old config runtime\n' >"$FAKE_CODEX_HOME/runcat_config.py"
printf 'old config launcher\n' >"$FAKE_CODEX_HOME/runcat-configure"
printf 'old hook\n' >"$FAKE_CODEX_HOME/runcat-hook.py"
printf 'old refresh\n' >"$FAKE_CODEX_HOME/runcat-refresh.py"
cat >"$FAKE_CODEX_HOME/runcat-codex-usage-config.json" <<'JSON'
{"metricsBar":"weekly","showFiveHour":true,"showWeekly":true,"showResetTimes":true}
JSON
chmod 700 "$FAKE_CODEX_HOME/runcat-account-usage.py" \
  "$FAKE_CODEX_HOME/runcat_config.py" "$FAKE_CODEX_HOME/runcat-configure" \
  "$FAKE_CODEX_HOME/runcat-hook.py" "$FAKE_CODEX_HOME/runcat-refresh.py"
chmod 600 "$FAKE_CODEX_HOME/runcat-codex-usage-config.json"

HOME="$FAKE_HOME" CODEX_HOME="$FAKE_CODEX_HOME" "$ROOT_DIR/scripts/install.sh"
[ "$(sha256_file "$ROOT_DIR/runcat-account-usage.py")" = "$(sha256_file "$FAKE_CODEX_HOME/runcat-account-usage.py")" ] || fail "account SHA mismatch"
[ "$(sha256_file "$ROOT_DIR/runcat_config.py")" = "$(sha256_file "$FAKE_CODEX_HOME/runcat_config.py")" ] || fail "config runtime SHA mismatch"
[ "$(sha256_file "$ROOT_DIR/runcat-configure")" = "$(sha256_file "$FAKE_CODEX_HOME/runcat-configure")" ] || fail "config launcher SHA mismatch"
[ "$(sha256_file "$ROOT_DIR/runcat-hook.py")" = "$(sha256_file "$FAKE_CODEX_HOME/runcat-hook.py")" ] || fail "hook SHA mismatch"
[ "$(sha256_file "$ROOT_DIR/runcat-refresh.py")" = "$(sha256_file "$FAKE_CODEX_HOME/runcat-refresh.py")" ] || fail "refresh SHA mismatch"
[ "$(mode_of "$FAKE_CODEX_HOME/runcat-account-usage.py")" = "700" ] || fail "account mode mismatch"
[ "$(mode_of "$FAKE_CODEX_HOME/runcat_config.py")" = "700" ] || fail "config runtime mode mismatch"
[ "$(mode_of "$FAKE_CODEX_HOME/runcat-configure")" = "700" ] || fail "config launcher mode mismatch"
[ "$(mode_of "$FAKE_CODEX_HOME/runcat-hook.py")" = "700" ] || fail "hook mode mismatch"
[ "$(mode_of "$FAKE_CODEX_HOME/runcat-refresh.py")" = "700" ] || fail "refresh mode mismatch"
BACKUP_COUNT=$(find "$FAKE_CODEX_HOME/backups/runcat-codex-usage" -mindepth 1 -maxdepth 1 -type d | wc -l | tr -d ' ')
[ "$BACKUP_COUNT" -eq 1 ] || fail "initial backup missing"

HOME="$FAKE_HOME" CODEX_HOME="$FAKE_CODEX_HOME" "$ROOT_DIR/scripts/install.sh"
BACKUP_COUNT_AFTER=$(find "$FAKE_CODEX_HOME/backups/runcat-codex-usage" -mindepth 1 -maxdepth 1 -type d | wc -l | tr -d ' ')
[ "$BACKUP_COUNT_AFTER" -eq "$BACKUP_COUNT" ] || fail "idempotent reinstall created backup"

chmod 600 "$FAKE_CODEX_HOME/runcat-hook.py"
chmod 600 "$FAKE_CODEX_HOME/runcat-refresh.py"
chmod 600 "$FAKE_CODEX_HOME/runcat-configure"
HOME="$FAKE_HOME" CODEX_HOME="$FAKE_CODEX_HOME" "$ROOT_DIR/scripts/install.sh"
[ "$(mode_of "$FAKE_CODEX_HOME/runcat-hook.py")" = "700" ] || fail "install did not repair hook mode"
[ "$(mode_of "$FAKE_CODEX_HOME/runcat-refresh.py")" = "700" ] || fail "install did not repair refresh mode"
[ "$(mode_of "$FAKE_CODEX_HOME/runcat-configure")" = "700" ] || fail "install did not repair config launcher mode"

cat >"$FAKE_CODEX_HOME/runcat-usage.json" <<'JSON'
{"title":"Codex","producer":"runcat-codex-usage","producerVersion":2,"dataQuality":"app-server","metrics":[{"title":"Model","formattedValue":"gpt-test"},{"title":"Context","formattedValue":"25%","normalizedValue":0.25},{"title":"7d","formattedValue":"80%","normalizedValue":0.8},{"title":"Reset","formattedValue":"old"},{"title":"Source","formattedValue":"app-server"}],"metricsBarValue":"7d 80%","lastUpdatedDate":"2026-01-01T00:00:00Z"}
JSON
chmod 600 "$FAKE_CODEX_HOME/runcat-usage.json"
HOME="$FAKE_HOME" CODEX_HOME="$FAKE_CODEX_HOME" "$ROOT_DIR/scripts/verify.sh"

cat >"$FAKE_CODEX_HOME/runcat-usage.json" <<'JSON'
{"title":"Codex","producer":"runcat-codex-usage","producerVersion":2,"dataQuality":"app-server","metrics":[{"title":"Model","formattedValue":"gpt-test"},{"title":"Context Used","formattedValue":"25%","normalizedValue":0.25},{"title":"7d Remaining","formattedValue":"80%","normalizedValue":0.8},{"title":"Source","formattedValue":"app-server"}],"metricsBarValue":"5h N/A","lastUpdatedDate":"2026-01-01T00:00:00Z"}
JSON
chmod 600 "$FAKE_CODEX_HOME/runcat-usage.json"
: >"$FAKE_CODEX_HOME/runcat-usage.json.lock"
chmod 600 "$FAKE_CODEX_HOME/runcat-usage.json.lock"
printf 'safe log\n' >"$FAKE_CODEX_HOME/logs/runcat-account-usage.log"
chmod 600 "$FAKE_CODEX_HOME/logs/runcat-account-usage.log"

HOME="$FAKE_HOME" CODEX_HOME="$FAKE_CODEX_HOME" "$ROOT_DIR/scripts/verify.sh"
HOME="$FAKE_HOME" CODEX_HOME="$FAKE_CODEX_HOME" "$ROOT_DIR/scripts/install.sh" --dry-run
HOME="$FAKE_HOME" CODEX_HOME="$FAKE_CODEX_HOME" "$ROOT_DIR/scripts/uninstall.sh" --dry-run

HOOKS_BEFORE=$(sha256_file "$FAKE_CODEX_HOME/hooks.json")
HOME="$FAKE_HOME" CODEX_HOME="$FAKE_CODEX_HOME" "$ROOT_DIR/scripts/uninstall.sh"
[ ! -e "$FAKE_CODEX_HOME/runcat-account-usage.py" ] || fail "account helper was not removed"
[ ! -e "$FAKE_CODEX_HOME/runcat_config.py" ] || fail "config runtime was not removed"
[ ! -e "$FAKE_CODEX_HOME/runcat-configure" ] || fail "config launcher was not removed"
[ ! -e "$FAKE_CODEX_HOME/runcat-hook.py" ] || fail "hook was not removed"
[ ! -e "$FAKE_CODEX_HOME/runcat-refresh.py" ] || fail "refresh was not removed"
[ -f "$FAKE_CODEX_HOME/runcat-usage.json" ] || fail "usage JSON was not retained"
[ -f "$FAKE_CODEX_HOME/runcat-codex-usage-config.json" ] || fail "settings were not retained"
[ -f "$FAKE_CODEX_HOME/logs/runcat-account-usage.log" ] || fail "log was not retained"
[ "$HOOKS_BEFORE" = "$(sha256_file "$FAKE_CODEX_HOME/hooks.json")" ] || fail "hooks changed during uninstall"

HOME="$FAKE_HOME" CODEX_HOME="$FAKE_CODEX_HOME" "$ROOT_DIR/scripts/install.sh"
HOME="$FAKE_HOME" CODEX_HOME="$FAKE_CODEX_HOME" "$ROOT_DIR/scripts/uninstall.sh" --purge-data
[ ! -e "$FAKE_CODEX_HOME/runcat-account-usage.py" ] || fail "account helper remained after purge"
[ ! -e "$FAKE_CODEX_HOME/runcat_config.py" ] || fail "config runtime remained after purge"
[ ! -e "$FAKE_CODEX_HOME/runcat-configure" ] || fail "config launcher remained after purge"
[ ! -e "$FAKE_CODEX_HOME/runcat-hook.py" ] || fail "hook remained after purge"
[ ! -e "$FAKE_CODEX_HOME/runcat-refresh.py" ] || fail "refresh remained after purge"
[ ! -e "$FAKE_CODEX_HOME/runcat-usage.json" ] || fail "usage JSON remained after purge"
[ ! -e "$FAKE_CODEX_HOME/runcat-usage.json.lock" ] || fail "lock remained after purge"
[ ! -e "$FAKE_CODEX_HOME/runcat-codex-usage-config.json" ] || fail "settings remained after purge"
[ ! -e "$FAKE_CODEX_HOME/runcat-codex-usage-config.json.lock" ] || fail "settings lock remained after purge"
[ ! -e "$FAKE_CODEX_HOME/logs/runcat-account-usage.log" ] || fail "log remained after purge"

MISSING_HOME="$TEST_ROOT/missing hooks home"
MISSING_CODEX_HOME="$MISSING_HOME/.codex"
mkdir -m 700 -p -- "$MISSING_CODEX_HOME"
printf '{}\n' >"$MISSING_CODEX_HOME/hooks.json"
printf 'sentinel\n' >"$MISSING_CODEX_HOME/runcat-hook.py"
chmod 700 "$MISSING_CODEX_HOME/runcat-hook.py"
MISSING_HOOK_HASH=$(sha256_file "$MISSING_CODEX_HOME/hooks.json")
if HOME="$MISSING_HOME" CODEX_HOME="$MISSING_CODEX_HOME" "$ROOT_DIR/scripts/install.sh"; then
  fail "install succeeded without required hooks"
fi
[ "$MISSING_HOOK_HASH" = "$(sha256_file "$MISSING_CODEX_HOME/hooks.json")" ] || fail "missing hooks file was modified"
[ "$(cat "$MISSING_CODEX_HOME/runcat-hook.py")" = "sentinel" ] || fail "target changed when hooks were missing"
[ ! -d "$MISSING_CODEX_HOME/backups" ] || fail "backup created when hooks were missing"

DRY_HOME="$TEST_ROOT/dry run home"
DRY_CODEX_HOME="$DRY_HOME/.codex"
mkdir -m 700 -p -- "$DRY_CODEX_HOME"
write_hooks "$DRY_CODEX_HOME/hooks.json" "$DRY_CODEX_HOME/runcat-hook.py"
HOME="$DRY_HOME" CODEX_HOME="$DRY_CODEX_HOME" "$ROOT_DIR/scripts/install.sh" --dry-run
[ ! -e "$DRY_CODEX_HOME/runcat-account-usage.py" ] || fail "dry-run installed account helper"
[ ! -e "$DRY_CODEX_HOME/runcat_config.py" ] || fail "dry-run installed config runtime"
[ ! -e "$DRY_CODEX_HOME/runcat-configure" ] || fail "dry-run installed config launcher"
[ ! -e "$DRY_CODEX_HOME/runcat-hook.py" ] || fail "dry-run installed hook"
[ ! -e "$DRY_CODEX_HOME/runcat-refresh.py" ] || fail "dry-run installed refresh"
[ ! -d "$DRY_CODEX_HOME/backups" ] || fail "dry-run created backups"

SYMLINK_HOME="$TEST_ROOT/symlink home"
SYMLINK_CODEX_HOME="$SYMLINK_HOME/.codex"
mkdir -m 700 -p -- "$SYMLINK_CODEX_HOME"
write_hooks "$SYMLINK_CODEX_HOME/hooks.json" "$SYMLINK_CODEX_HOME/runcat-hook.py"
SYMLINK_SENTINEL="$TEST_ROOT/symlink sentinel"
printf 'sentinel\n' >"$SYMLINK_SENTINEL"
ln -s "$SYMLINK_SENTINEL" "$SYMLINK_CODEX_HOME/runcat-hook.py"
if HOME="$SYMLINK_HOME" CODEX_HOME="$SYMLINK_CODEX_HOME" "$ROOT_DIR/scripts/install.sh"; then
  fail "install followed a target symlink"
fi
[ "$(cat "$SYMLINK_SENTINEL")" = "sentinel" ] || fail "symlink target was modified"
[ ! -d "$SYMLINK_CODEX_HOME/backups" ] || fail "backup created for unsafe symlink"

FAIL_ROOT="$TEST_ROOT/failing workspace"
mkdir -p -- "$FAIL_ROOT/scripts"
cp -- "$ROOT_DIR/scripts/install.sh" "$FAIL_ROOT/scripts/install.sh"
cp -- "$ROOT_DIR/runcat-account-usage.py" "$FAIL_ROOT/runcat-account-usage.py"
cp -- "$ROOT_DIR/runcat_config.py" "$FAIL_ROOT/runcat_config.py"
cp -- "$ROOT_DIR/runcat-configure" "$FAIL_ROOT/runcat-configure"
cp -- "$ROOT_DIR/runcat-hook.py" "$FAIL_ROOT/runcat-hook.py"
cp -- "$ROOT_DIR/runcat-refresh.py" "$FAIL_ROOT/runcat-refresh.py"
cp -- "$ROOT_DIR/test_runcat_refresh.py" "$FAIL_ROOT/test_runcat_refresh.py"
cp -- "$ROOT_DIR/test_runcat_config.py" "$FAIL_ROOT/test_runcat_config.py"
cp -- "$ROOT_DIR/test_readme.py" "$FAIL_ROOT/test_readme.py"
cp -- "$ROOT_DIR/README.md" "$FAIL_ROOT/README.md"
cp -- "$ROOT_DIR/CONTRIBUTING.md" "$FAIL_ROOT/CONTRIBUTING.md"
cp -- "$ROOT_DIR/SECURITY.md" "$FAIL_ROOT/SECURITY.md"
cp -- "$ROOT_DIR/LICENSE" "$FAIL_ROOT/LICENSE"
cp -- "$ROOT_DIR/VERSION" "$FAIL_ROOT/VERSION"
cat >"$FAIL_ROOT/test_runcat_usage.py" <<'PY'
import unittest

class Failure(unittest.TestCase):
    def test_failure(self):
        self.fail("intentional")
PY
chmod 700 "$FAIL_ROOT/scripts/install.sh"
FAIL_HOME="$TEST_ROOT/failing home"
FAIL_CODEX_HOME="$FAIL_HOME/.codex"
mkdir -m 700 -p -- "$FAIL_CODEX_HOME"
write_hooks "$FAIL_CODEX_HOME/hooks.json" "$FAIL_CODEX_HOME/runcat-hook.py"
printf 'unchanged account\n' >"$FAIL_CODEX_HOME/runcat-account-usage.py"
printf 'unchanged config runtime\n' >"$FAIL_CODEX_HOME/runcat_config.py"
printf 'unchanged config launcher\n' >"$FAIL_CODEX_HOME/runcat-configure"
printf 'unchanged hook\n' >"$FAIL_CODEX_HOME/runcat-hook.py"
printf 'unchanged refresh\n' >"$FAIL_CODEX_HOME/runcat-refresh.py"
chmod 700 "$FAIL_CODEX_HOME/runcat-account-usage.py" \
  "$FAIL_CODEX_HOME/runcat_config.py" "$FAIL_CODEX_HOME/runcat-configure" \
  "$FAIL_CODEX_HOME/runcat-hook.py" "$FAIL_CODEX_HOME/runcat-refresh.py"
ACCOUNT_BEFORE=$(sha256_file "$FAIL_CODEX_HOME/runcat-account-usage.py")
HOOK_BEFORE=$(sha256_file "$FAIL_CODEX_HOME/runcat-hook.py")
REFRESH_BEFORE=$(sha256_file "$FAIL_CODEX_HOME/runcat-refresh.py")
if HOME="$FAIL_HOME" CODEX_HOME="$FAIL_CODEX_HOME" "$FAIL_ROOT/scripts/install.sh"; then
  fail "install succeeded despite failing tests"
fi
[ "$ACCOUNT_BEFORE" = "$(sha256_file "$FAIL_CODEX_HOME/runcat-account-usage.py")" ] || fail "account target changed after test failure"
[ "$HOOK_BEFORE" = "$(sha256_file "$FAIL_CODEX_HOME/runcat-hook.py")" ] || fail "hook target changed after test failure"
[ "$REFRESH_BEFORE" = "$(sha256_file "$FAIL_CODEX_HOME/runcat-refresh.py")" ] || fail "refresh target changed after test failure"
[ ! -d "$FAIL_CODEX_HOME/backups" ] || fail "backup created before tests passed"

echo "script integration tests: OK"

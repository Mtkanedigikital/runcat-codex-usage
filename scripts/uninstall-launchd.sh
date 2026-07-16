#!/bin/bash
set -euo pipefail
IFS=$'\n\t'

DRY_RUN=0
LABEL=com.mtkanedigikital.runcat-codex-usage

usage() {
  echo "Usage: scripts/uninstall-launchd.sh [--dry-run]" >&2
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

DOMAIN="gui/$(id -u)"
SERVICE_TARGET="$DOMAIN/$LABEL"
PLIST_TARGET="${HOME:?HOME is required}/Library/LaunchAgents/$LABEL.plist"

stat_uid() {
  stat -f '%u' "$1" 2>/dev/null || stat -c '%u' "$1"
}

if [ -e "$PLIST_TARGET" ] || [ -L "$PLIST_TARGET" ]; then
  [ ! -L "$PLIST_TARGET" ] || fail "unsafe symbolic-link plist"
  [ -f "$PLIST_TARGET" ] || fail "LaunchAgent plist is not a regular file"
  [ "$(stat_uid "$PLIST_TARGET")" = "$(id -u)" ] || fail "LaunchAgent plist owner mismatch"
fi

REGISTERED=0
if /bin/launchctl print "$SERVICE_TARGET" >/dev/null 2>&1; then
  REGISTERED=1
fi

if [ "$DRY_RUN" -eq 1 ]; then
  [ "$REGISTERED" -eq 0 ] || echo "DRY-RUN: would bootout $LABEL"
  [ ! -f "$PLIST_TARGET" ] || echo "DRY-RUN: would remove $LABEL.plist"
  echo "DRY-RUN: RunCat JSON, logs, and installed Python files would remain unchanged"
  exit 0
fi

if [ "$REGISTERED" -eq 1 ]; then
  if ! /bin/launchctl bootout "$SERVICE_TARGET"; then
    /bin/launchctl print "$SERVICE_TARGET" >/dev/null 2>&1 \
      && fail "LaunchAgent bootout failed"
  fi
fi

if [ -f "$PLIST_TARGET" ]; then
  rm -f -- "$PLIST_TARGET"
fi

/bin/launchctl print "$SERVICE_TARGET" >/dev/null 2>&1 \
  && fail "LaunchAgent is still registered"

echo "LaunchAgent uninstall completed."
echo "launchd.label=$LABEL"
echo "launchd.registered=false"
echo "RunCat JSON, logs, and installed Python files were retained."

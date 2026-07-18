#!/bin/bash
set -euo pipefail
IFS=$'\n\t'

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
ROOT_DIR=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd -P)
CODEX_HOME=${CODEX_HOME:-"${HOME:?HOME is required}/.codex"}

if [ -x "$CODEX_HOME/runcat-configure" ] && [ -f "$CODEX_HOME/runcat_config.py" ]; then
  exec "$CODEX_HOME/runcat-configure"
fi

exec /usr/bin/python3 "$ROOT_DIR/runcat_config.py" \
  --refresh-script "$ROOT_DIR/runcat-refresh.py" ui

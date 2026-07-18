#!/usr/bin/env python3
"""Safely manage RunCat Codex Usage settings and the macOS settings UI."""

import argparse
import fcntl
import json
import os
import stat
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path


DEFAULT_CONFIG = {
    "metricsBar": "context",
    "showFiveHour": True,
    "showWeekly": True,
    "showResetTimes": True,
}
METRICS_BAR_VALUES = {"context", "five_hour", "weekly"}
MAX_CONFIG_BYTES = 64 * 1024


class ConfigError(RuntimeError):
    """Safe, detail-free configuration failure."""


def default_config():
    return dict(DEFAULT_CONFIG)


def sanitize_config(document):
    """Ignore unknown keys and replace invalid known values with safe defaults."""
    sanitized = default_config()
    if not isinstance(document, dict):
        return sanitized
    metrics_bar = document.get("metricsBar")
    if isinstance(metrics_bar, str) and metrics_bar in METRICS_BAR_VALUES:
        sanitized["metricsBar"] = metrics_bar
    for key in ("showFiveHour", "showWeekly", "showResetTimes"):
        if isinstance(document.get(key), bool):
            sanitized[key] = document[key]
    return sanitized


def _validate_owned_directory(path):
    try:
        info = path.lstat()
    except OSError as error:
        raise ConfigError from error
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
        raise ConfigError


def _safe_regular_file(path, required_mode=None):
    try:
        info = path.lstat()
    except OSError as error:
        raise ConfigError from error
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
        raise ConfigError
    if required_mode is not None and stat.S_IMODE(info.st_mode) != required_mode:
        raise ConfigError
    return info


def load_config(path):
    """Return validated settings, falling back to defaults for any unsafe input."""
    path = Path(path)
    try:
        _validate_owned_directory(path.parent)
        info = _safe_regular_file(path, 0o600)
        if info.st_size > MAX_CONFIG_BYTES:
            raise ConfigError
        with path.open(encoding="utf-8") as source:
            document = json.load(source)
    except FileNotFoundError:
        return default_config()
    except (ConfigError, OSError, UnicodeError, json.JSONDecodeError, ValueError):
        return default_config()
    return sanitize_config(document)


def _acquire_file_lock(path):
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_CLOEXEC", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags, 0o600)
    except OSError as error:
        raise ConfigError from error
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise ConfigError
        os.fchmod(descriptor, 0o600)
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        return descriptor
    except Exception:
        os.close(descriptor)
        raise


@contextmanager
def _optional_usage_lock(usage_path):
    if usage_path is None:
        yield
        return
    usage_path = Path(usage_path)
    _validate_owned_directory(usage_path.parent)
    descriptor = _acquire_file_lock(usage_path.with_name(usage_path.name + ".lock"))
    try:
        yield
    finally:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)


def save_config(path, settings, usage_path=None):
    """Atomically save sanitized settings while serializing against snapshot writers."""
    path = Path(path)
    settings = sanitize_config(settings)
    _validate_owned_directory(path.parent)
    with _optional_usage_lock(usage_path):
        lock_path = path.with_name(path.name + ".lock")
        descriptor = _acquire_file_lock(lock_path)
        temporary_path = None
        try:
            if path.exists() or path.is_symlink():
                _safe_regular_file(path, 0o600)
            file_descriptor, temporary_path = tempfile.mkstemp(
                prefix=".runcat-config-", dir=str(path.parent)
            )
            os.fchmod(file_descriptor, 0o600)
            with os.fdopen(file_descriptor, "w", encoding="utf-8") as output:
                json.dump(settings, output, ensure_ascii=True, indent=2, allow_nan=False)
                output.write("\n")
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary_path, path)
            temporary_path = None
            directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
            directory_fd = os.open(path.parent, directory_flags)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except Exception:
            if temporary_path is not None:
                try:
                    os.unlink(temporary_path)
                except OSError:
                    pass
            raise
        finally:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            finally:
                os.close(descriptor)
    return settings


def _validate_runtime_file(path):
    info = _safe_regular_file(path)
    if not info.st_mode & stat.S_IXUSR:
        raise ConfigError


def refresh_now(refresh_script, config_path, usage_path, python_bin):
    """Run one isolated refresh without exposing subprocess output."""
    refresh_script = Path(refresh_script)
    _validate_runtime_file(refresh_script)
    environment = os.environ.copy()
    environment["RUNCAT_CONFIG_FILE"] = str(config_path)
    environment["RUNCAT_OUT_FILE"] = str(usage_path)
    completed = subprocess.run(
        [python_bin, str(refresh_script)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=environment,
        timeout=65,
        check=False,
    )
    return completed.returncode == 0


def open_usage_json(usage_path):
    """Open only an existing, user-owned regular JSON file."""
    usage_path = Path(usage_path)
    _safe_regular_file(usage_path, 0o600)
    completed = subprocess.run(
        ["/usr/bin/open", "--", str(usage_path)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=15,
        check=False,
    )
    return completed.returncode == 0


MAIN_DIALOG = r'''
on run argv
  set choices to {"Edit Settings", "Reset to Defaults", "Refresh Now", "Open RunCat JSON", "Cancel"}
  set picked to choose from list choices with title "RunCat Codex Usage Settings" with prompt "Choose an action." default items {"Edit Settings"} OK button name "Continue" cancel button name "Cancel"
  if picked is false then return "Cancel"
  return item 1 of picked
end run
'''

METRICS_DIALOG = r'''
on run argv
  set currentValue to item 1 of argv
  set currentLabel to "Context"
  if currentValue is "five_hour" then set currentLabel to "5h Remaining"
  if currentValue is "weekly" then set currentLabel to "7d Remaining"
  set picked to choose from list {"Context", "5h Remaining", "7d Remaining"} with title "Metrics Bar" with prompt "Select the value shown in the Metrics Bar." default items {currentLabel} OK button name "Continue" cancel button name "Cancel"
  if picked is false then return "Cancel"
  return item 1 of picked
end run
'''

VISIBILITY_DIALOG = r'''
on run argv
  set options to {"Show 5-hour window", "Show weekly window", "Show reset times"}
  set selectedItems to {}
  if item 1 of argv is "true" then set end of selectedItems to item 1 of options
  if item 2 of argv is "true" then set end of selectedItems to item 2 of options
  if item 3 of argv is "true" then set end of selectedItems to item 3 of options
  set picked to choose from list options with title "Visible Metrics" with prompt "Select the rows to show." default items selectedItems OK button name "Continue" cancel button name "Cancel" with multiple selections allowed
  if picked is false then return "Cancel"
  set AppleScript's text item delimiters to linefeed
  return picked as text
end run
'''

APPLY_DIALOG = r'''
on run argv
  display dialog "Apply these settings and refresh RunCat now?" with title "RunCat Codex Usage Settings" buttons {"Cancel", "Apply"} default button "Apply" cancel button "Cancel"
  return "Apply"
end run
'''

RESET_DIALOG = r'''
on run argv
  display dialog "Reset all settings to defaults and refresh RunCat now?" with title "Reset to Defaults" buttons {"Cancel", "Reset to Defaults"} default button "Reset to Defaults" cancel button "Cancel" with icon caution
  return "Reset to Defaults"
end run
'''

NOTICE_DIALOG = r'''
on run argv
  display dialog (item 1 of argv) with title "RunCat Codex Usage Settings" buttons {"OK"} default button "OK"
  return "OK"
end run
'''


def run_osascript(script, arguments=()):
    completed = subprocess.run(
        ["/usr/bin/osascript", "-e", script, "--", *arguments],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=300,
        check=False,
    )
    if completed.returncode != 0:
        return None
    return completed.stdout.strip()


def show_notice(message):
    run_osascript(NOTICE_DIALOG, (message,))


def run_ui(config_path, usage_path, refresh_script, python_bin):
    """Run a native, keyboard-accessible dialog flow without a local server."""
    action = run_osascript(MAIN_DIALOG)
    if not action or action == "Cancel":
        return 0
    if action == "Refresh Now":
        show_notice(
            "Refresh completed." if refresh_now(refresh_script, config_path, usage_path, python_bin)
            else "Refresh failed. Existing settings and RunCat JSON were not changed."
        )
        return 0
    if action == "Open RunCat JSON":
        try:
            opened = open_usage_json(usage_path)
        except ConfigError:
            opened = False
        show_notice("RunCat JSON opened." if opened else "RunCat JSON is unavailable or unsafe.")
        return 0
    if action == "Reset to Defaults":
        if run_osascript(RESET_DIALOG) != "Reset to Defaults":
            return 0
        save_config(config_path, default_config(), usage_path)
        refreshed = refresh_now(refresh_script, config_path, usage_path, python_bin)
        show_notice("Defaults restored and refresh completed." if refreshed else
                    "Defaults were restored, but refresh failed. The existing RunCat JSON was preserved.")
        return 0

    current = load_config(config_path)
    metric_label = run_osascript(METRICS_DIALOG, (current["metricsBar"],))
    if not metric_label or metric_label == "Cancel":
        return 0
    selected = run_osascript(
        VISIBILITY_DIALOG,
        tuple(str(current[key]).lower() for key in ("showFiveHour", "showWeekly", "showResetTimes")),
    )
    if selected is None or selected == "Cancel":
        return 0
    if run_osascript(APPLY_DIALOG) != "Apply":
        return 0
    metric_values = {"Context": "context", "5h Remaining": "five_hour", "7d Remaining": "weekly"}
    settings = {
        "metricsBar": metric_values[metric_label],
        "showFiveHour": "Show 5-hour window" in selected.splitlines(),
        "showWeekly": "Show weekly window" in selected.splitlines(),
        "showResetTimes": "Show reset times" in selected.splitlines(),
    }
    save_config(config_path, settings, usage_path)
    refreshed = refresh_now(refresh_script, config_path, usage_path, python_bin)
    show_notice("Settings applied and refresh completed." if refreshed else
                "Settings were saved, but refresh failed. The existing RunCat JSON was preserved.")
    return 0


def parse_bool(value):
    if value == "true":
        return True
    if value == "false":
        return False
    raise argparse.ArgumentTypeError("expected true or false")


def parse_args(argv=None):
    codex_home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))).expanduser()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=os.environ.get("RUNCAT_CONFIG_FILE", str(codex_home / "runcat-codex-usage-config.json")))
    parser.add_argument("--usage", default=os.environ.get("RUNCAT_OUT_FILE", str(codex_home / "runcat-usage.json")))
    parser.add_argument("--refresh-script", default=str(codex_home / "runcat-refresh.py"))
    parser.add_argument("--python-bin", default=sys.executable)
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("show")
    set_parser = subparsers.add_parser("set")
    set_parser.add_argument("--metrics-bar", choices=sorted(METRICS_BAR_VALUES), required=True)
    set_parser.add_argument("--show-five-hour", type=parse_bool, required=True)
    set_parser.add_argument("--show-weekly", type=parse_bool, required=True)
    set_parser.add_argument("--show-reset-times", type=parse_bool, required=True)
    set_parser.add_argument("--no-refresh", action="store_true")
    reset_parser = subparsers.add_parser("reset")
    reset_parser.add_argument("--no-refresh", action="store_true")
    subparsers.add_parser("refresh")
    subparsers.add_parser("open-json")
    subparsers.add_parser("ui")
    return parser.parse_args(argv)


def main(argv=None):
    try:
        args = parse_args(argv)
        config_path = Path(args.config).expanduser()
        usage_path = Path(args.usage).expanduser()
        refresh_script = Path(args.refresh_script).expanduser()
        if args.command == "show":
            json.dump(load_config(config_path), sys.stdout, ensure_ascii=True, indent=2)
            sys.stdout.write("\n")
            return 0
        if args.command in {"set", "reset"}:
            settings = default_config() if args.command == "reset" else {
                "metricsBar": args.metrics_bar,
                "showFiveHour": args.show_five_hour,
                "showWeekly": args.show_weekly,
                "showResetTimes": args.show_reset_times,
            }
            save_config(config_path, settings, usage_path)
            if not args.no_refresh and not refresh_now(refresh_script, config_path, usage_path, args.python_bin):
                print("Settings were saved, but refresh failed. Existing RunCat JSON was preserved.", file=sys.stderr)
                return 1
            print("Settings saved.")
            return 0
        if args.command == "refresh":
            if not refresh_now(refresh_script, config_path, usage_path, args.python_bin):
                print("Refresh failed. Existing RunCat JSON was preserved.", file=sys.stderr)
                return 1
            print("Refresh completed.")
            return 0
        if args.command == "open-json":
            if not open_usage_json(usage_path):
                raise ConfigError
            return 0
        if args.command == "ui":
            return run_ui(config_path, usage_path, refresh_script, args.python_bin)
    except KeyboardInterrupt:
        print("Settings canceled.", file=sys.stderr)
        return 130
    except (ConfigError, OSError, subprocess.SubprocessError, ValueError, KeyError):
        print("RunCat Codex Usage settings failed safely. Existing data was preserved.", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

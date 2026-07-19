#!/usr/bin/env python3
"""Safely manage RunCat Codex Usage settings and the macOS settings UI."""

import argparse
import fcntl
import json
import math
import os
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


DEFAULT_CONFIG = {
    "metricsBar": "context",
    "showFiveHour": True,
    "showWeekly": True,
    "showResetTimes": True,
}
METRICS_BAR_VALUES = {"context", "five_hour", "weekly"}
MAX_CONFIG_BYTES = 64 * 1024
MAX_USAGE_BYTES = 1024 * 1024
PRODUCER = "runcat-codex-usage"
PRODUCER_VERSION = 2
SNAPSHOT_MAX_AGE_SECONDS = 2 * 600 + 60
AVAILABILITY_AVAILABLE = "available"
AVAILABILITY_UNAVAILABLE = "unavailable"
AVAILABILITY_UNKNOWN = "unknown"


class ConfigError(RuntimeError):
    """Safe, detail-free configuration failure."""


class ConfigConsistencyError(ConfigError):
    """The selected Metrics Bar value is hidden by the visibility settings."""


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


def normalize_config_consistency(settings):
    """Return a safe configuration whose Metrics Bar selection is visible."""
    normalized = dict(settings)
    selected = normalized.get("metricsBar")
    if selected == "five_hour" and not normalized.get("showFiveHour"):
        normalized["metricsBar"] = "context"
    elif selected == "weekly" and not normalized.get("showWeekly"):
        normalized["metricsBar"] = "context"
    return normalized


def validate_config_consistency(settings):
    """Reject a Metrics Bar selection whose metric group is hidden."""
    selected = settings.get("metricsBar")
    if selected == "five_hour" and not settings.get("showFiveHour"):
        raise ConfigConsistencyError
    if selected == "weekly" and not settings.get("showWeekly"):
        raise ConfigConsistencyError


METRICS_BAR_LABELS = {
    "context": "Context",
    "five_hour": "5h Remaining",
    "weekly": "7d Remaining",
}
UNAVAILABLE_SUFFIX = " — unavailable in latest refresh"
UNKNOWN_SUFFIX = " — availability unknown until refresh"
METRICS_BAR_PREFIXES = {
    "context": "Ctx",
    "five_hour": "5h",
    "weekly": "7d",
}
METRICS_BAR_TITLES = {
    "context": "Context Used",
    "five_hour": "5h Remaining",
    "weekly": "7d Remaining",
}
METRICS_BAR_VISIBILITY_KEYS = {
    "context": None,
    "five_hour": "showFiveHour",
    "weekly": "showWeekly",
}


def available_metrics_bar_values(settings):
    """Return Metrics Bar values allowed by the visible metric groups."""
    values = ["context"]
    if settings.get("showFiveHour"):
        values.append("five_hour")
    if settings.get("showWeekly"):
        values.append("weekly")
    return tuple(values)


def metric_is_available(metric):
    """Return whether a snapshot metric contains a safe percentage value."""
    if not isinstance(metric, dict):
        return False
    formatted = metric.get("formattedValue")
    normalized = metric.get("normalizedValue")
    if not isinstance(formatted, str) or not formatted.endswith("%"):
        return False
    if isinstance(normalized, bool) or not isinstance(normalized, (int, float)):
        return False
    try:
        percentage = float(formatted[:-1])
        normalized = float(normalized)
    except (TypeError, ValueError):
        return False
    return (
        math.isfinite(percentage)
        and math.isfinite(normalized)
        and 0 <= percentage <= 100
        and 0 <= normalized <= 1
        and abs(normalized - percentage / 100) <= 0.0051
    )


def parse_snapshot_timestamp(value):
    """Return a UTC timestamp for a strict ISO-8601 value, or None."""
    if not isinstance(value, str) or not value:
        return None
    candidate = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    timestamp = parsed.astimezone(timezone.utc).timestamp()
    return timestamp if math.isfinite(timestamp) else None


def snapshot_is_fresh(document, now=None):
    """Return whether a snapshot timestamp is current enough for UI status."""
    observed_at = parse_snapshot_timestamp(document.get("lastUpdatedDate"))
    if observed_at is None:
        return False
    current_time = time.time() if now is None else now
    if isinstance(current_time, bool) or not isinstance(current_time, (int, float)):
        return False
    current_time = float(current_time)
    if not math.isfinite(current_time):
        return False
    age = current_time - observed_at
    return 0 <= age <= SNAPSHOT_MAX_AGE_SECONDS


def unknown_metric_availability():
    """Return an availability result that makes no runtime claim."""
    return {value: AVAILABILITY_UNKNOWN for value in METRICS_BAR_VALUES}


def snapshot_metric_availability(document, settings):
    """Classify metrics in a fresh snapshot using its saved visibility settings."""
    metrics = document["metrics"]
    by_title = {metric.get("title"): metric for metric in metrics}
    availability = {}
    for value, title in METRICS_BAR_TITLES.items():
        metric = by_title.get(title)
        if metric_is_available(metric):
            availability[value] = AVAILABILITY_AVAILABLE
            continue
        if metric is not None:
            availability[value] = AVAILABILITY_UNAVAILABLE
            continue
        visibility_key = METRICS_BAR_VISIBILITY_KEYS[value]
        if visibility_key is None or settings.get(visibility_key):
            availability[value] = AVAILABILITY_UNAVAILABLE
        else:
            availability[value] = AVAILABILITY_UNKNOWN
    return availability


def load_snapshot_availability(path, settings, now=None):
    """Safely classify a recent owned RunCat snapshot; otherwise return unknown."""
    unknown = unknown_metric_availability()
    path = Path(path)
    descriptor = None
    try:
        _validate_owned_directory(path.parent)
        flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags)
        info = os.fstat(descriptor)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_size > MAX_USAGE_BYTES
        ):
            raise ConfigError
        with os.fdopen(descriptor, encoding="utf-8") as source:
            descriptor = None
            document = json.load(source)
        if (
            not isinstance(document, dict)
            or document.get("producer") != PRODUCER
            or document.get("producerVersion") != PRODUCER_VERSION
            or document.get("title") != "Codex"
            or not isinstance(document.get("metrics"), list)
            or not all(isinstance(metric, dict) for metric in document["metrics"])
        ):
            raise ConfigError
        if not snapshot_is_fresh(document, now=now):
            return unknown
        saved_settings = normalize_config_consistency(sanitize_config(settings))
        return snapshot_metric_availability(document, saved_settings)
    except (ConfigError, FileNotFoundError, OSError, UnicodeError, json.JSONDecodeError, ValueError):
        return unknown
    finally:
        if descriptor is not None:
            os.close(descriptor)


def metrics_bar_display_label(value, availability=None):
    """Return a user-facing label without changing the internal config value."""
    label = METRICS_BAR_LABELS[value]
    if availability is None:
        return label
    state = availability.get(value, AVAILABILITY_UNKNOWN)
    if state == AVAILABILITY_UNAVAILABLE:
        return label + UNAVAILABLE_SUFFIX
    if state == AVAILABILITY_UNKNOWN:
        return label + UNKNOWN_SUFFIX
    return label


def metrics_bar_value_from_display_label(label):
    """Map only known availability labels back to an internal value."""
    for value in METRICS_BAR_VALUES:
        base = METRICS_BAR_LABELS[value]
        if label in {base, base + UNAVAILABLE_SUFFIX, base + UNKNOWN_SUFFIX}:
            return value
    raise ConfigError


def metrics_bar_dialog_arguments(settings, availability=None):
    """Return the default display label followed by all visible labels."""
    values = available_metrics_bar_values(settings)
    selected = settings.get("metricsBar")
    if selected not in values:
        selected = "context"
    return (
        metrics_bar_display_label(selected, availability),
        *(metrics_bar_display_label(value, availability) for value in values),
    )


def apply_confirmation_message(selected, availability=None):
    """Explain unavailable or unknown data without changing the selection."""
    if availability is None:
        return "Apply these settings and refresh RunCat now?"
    state = availability.get(selected, AVAILABILITY_UNKNOWN)
    if state == AVAILABILITY_AVAILABLE:
        return "Apply these settings and refresh RunCat now?"
    label = METRICS_BAR_LABELS[selected]
    if state == AVAILABILITY_UNAVAILABLE:
        prefix = METRICS_BAR_PREFIXES[selected]
        return (
            f"Metrics Bar: {label}\n"
            "Current status: Unavailable\n"
            f'The Metrics Bar will show "{prefix} N/A" until {label} data becomes available.\n\n'
            "Apply these settings and refresh RunCat now?"
        )
    return (
        f"Metrics Bar: {label}\n"
        "Current status: Unknown until refresh\n"
        "Availability will be checked during the refresh after Apply.\n\n"
        "Apply these settings and refresh RunCat now?"
    )


def parse_visibility_result(result):
    """Parse the fixed machine-readable checkbox result from AppleScript."""
    if result is None or result == "" or result == "Cancel":
        return None
    values = result.split("\t")
    if len(values) != 3 or any(value not in {"0", "1"} for value in values):
        raise ConfigError
    return {
        "showFiveHour": values[0] == "1",
        "showWeekly": values[1] == "1",
        "showResetTimes": values[2] == "1",
    }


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
    return normalize_config_consistency(sanitize_config(document))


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
    validate_config_consistency(settings)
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
use framework "AppKit"
use scripting additions

property selectedAction : "Cancel"

on actionClicked_(sender)
  set selectedAction to (sender's title()) as text
  current application's NSApp's stopModalWithCode:(current application's NSModalResponseOK)
end actionClicked_

on makeActionButton(labelText, verticalPosition, keyEquivalentText)
  set actionButton to current application's NSButton's alloc()'s initWithFrame:{{50, verticalPosition}, {360, 34}}
  actionButton's setButtonType:(current application's NSButtonTypeMomentaryPushIn)
  actionButton's setBezelStyle:(current application's NSBezelStyleRounded)
  actionButton's setTitle:labelText
  actionButton's setAccessibilityLabel:labelText
  actionButton's setTarget:me
  actionButton's setAction:"actionClicked:"
  if keyEquivalentText is not "" then actionButton's setKeyEquivalent:keyEquivalentText
  return actionButton
end makeActionButton

on makeLabel(labelText, labelFrame, fontValue, alignmentValue)
  set textLabel to current application's NSTextField's alloc()'s initWithFrame:labelFrame
  textLabel's setStringValue:labelText
  textLabel's setBezeled:false
  textLabel's setDrawsBackground:false
  textLabel's setEditable:false
  textLabel's setSelectable:false
  textLabel's setFont:fontValue
  textLabel's setAlignment:alignmentValue
  return textLabel
end makeLabel

on run argv
  set selectedAction to "Cancel"
  set sharedApp to current application's NSApplication's sharedApplication()
  sharedApp's activateIgnoringOtherApps:true

  -- Use a standard titled panel so the window matches the later macOS dialogs.
  set styleMask to 1
  set panel to current application's NSPanel's alloc()'s initWithContentRect:{{0, 0}, {460, 320}} styleMask:styleMask backing:(current application's NSBackingStoreBuffered) defer:false
  panel's setTitle:"RunCat Codex Usage Settings"
  panel's setReleasedWhenClosed:false

  set contentView to panel's contentView()
  set promptLabel to makeLabel("Choose an action.", {{20, 280}, {420, 24}}, (current application's NSFont's systemFontOfSize:15), (current application's NSTextAlignmentCenter))

  set editButton to makeActionButton("Edit Settings", 226, "")
  set resetButton to makeActionButton("Reset to Defaults", 180, "")
  set refreshButton to makeActionButton("Refresh Now", 134, "")
  set openButton to makeActionButton("Open RunCat JSON", 88, "")
  set cancelButton to makeActionButton("Cancel", 30, "")
  editButton's setKeyEquivalent:(ASCII character 13)
  cancelButton's setKeyEquivalent:(ASCII character 27)

  contentView's addSubview:promptLabel
  contentView's addSubview:editButton
  contentView's addSubview:resetButton
  contentView's addSubview:refreshButton
  contentView's addSubview:openButton
  contentView's addSubview:cancelButton

  editButton's setNextKeyView:resetButton
  resetButton's setNextKeyView:refreshButton
  refreshButton's setNextKeyView:openButton
  openButton's setNextKeyView:cancelButton
  cancelButton's setNextKeyView:editButton

  panel's |center|()
  panel's setInitialFirstResponder:editButton
  panel's makeKeyAndOrderFront:me
  sharedApp's runModalForWindow:panel
  panel's orderOut:me
  return selectedAction
end run
'''

METRICS_DIALOG = r'''
on run argv
  if (count of argv) < 2 then return "Cancel"
  set currentLabel to item 1 of argv
  set choices to items 2 thru -1 of argv
  set picked to choose from list choices with title "Metrics Bar" with prompt "Select the value shown in the Metrics Bar. Only visible metrics are listed.\n\nAvailability is based on a recent RunCat snapshot. Unknown items are checked by the refresh after Apply; unavailable items remain selectable and show N/A until data becomes available." default items {currentLabel} OK button name "Continue" cancel button name "Cancel"
  if picked is false then return "Cancel"
  return item 1 of picked
end run
'''

VISIBILITY_DIALOG = r'''
use framework "AppKit"
use scripting additions

property selectedVisibilityAction : "Cancel"

on continueClicked_(sender)
  set selectedVisibilityAction to "Continue"
  current application's NSApp's stopModalWithCode:(current application's NSModalResponseOK)
end continueClicked_

on cancelClicked_(sender)
  set selectedVisibilityAction to "Cancel"
  current application's NSApp's stopModalWithCode:(current application's NSModalResponseCancel)
end cancelClicked_

on makeCheckbox(labelText, checkedValue, verticalPosition)
  set checkbox to current application's NSButton's alloc()'s initWithFrame:{{42, verticalPosition}, {376, 24}}
  checkbox's setButtonType:(current application's NSButtonTypeSwitch)
  checkbox's setTitle:labelText
  checkbox's setState:checkedValue
  checkbox's setAllowsMixedState:false
  checkbox's setAccessibilityLabel:labelText
  return checkbox
end makeCheckbox

on makeLabel(labelText, labelFrame, fontValue)
  set textLabel to current application's NSTextField's alloc()'s initWithFrame:labelFrame
  textLabel's setStringValue:labelText
  textLabel's setBezeled:false
  textLabel's setDrawsBackground:false
  textLabel's setEditable:false
  textLabel's setSelectable:false
  textLabel's setFont:fontValue
  textLabel's setLineBreakMode:(current application's NSLineBreakByWordWrapping)
  textLabel's setUsesSingleLineMode:false
  return textLabel
end makeLabel

on makeDialogButton(labelText, buttonFrame, actionName, keyEquivalentText)
  set dialogButton to current application's NSButton's alloc()'s initWithFrame:buttonFrame
  dialogButton's setButtonType:(current application's NSButtonTypeMomentaryPushIn)
  dialogButton's setBezelStyle:(current application's NSBezelStyleRounded)
  dialogButton's setTitle:labelText
  dialogButton's setAccessibilityLabel:labelText
  dialogButton's setTarget:me
  dialogButton's setAction:actionName
  if keyEquivalentText is not "" then dialogButton's setKeyEquivalent:keyEquivalentText
  return dialogButton
end makeDialogButton

on run argv
  if (count of argv) is not 3 then return "Cancel"
  set selectedVisibilityAction to "Cancel"
  set fiveHourState to 0
  set sevenDayState to 0
  set resetState to 0
  if item 1 of argv is "true" then set fiveHourState to 1
  if item 2 of argv is "true" then set sevenDayState to 1
  if item 3 of argv is "true" then set resetState to 1

  set sharedApp to current application's NSApplication's sharedApplication()
  sharedApp's activateIgnoringOtherApps:true

  -- Use a standard titled panel so the window matches the later macOS dialogs.
  set styleMask to 1
  set panel to current application's NSPanel's alloc()'s initWithContentRect:{{0, 0}, {460, 300}} styleMask:styleMask backing:(current application's NSBackingStoreBuffered) defer:false
  panel's setTitle:"Visible Metrics"
  panel's setReleasedWhenClosed:false

  set contentView to panel's contentView()
  set infoLabel to makeLabel("Select the metric groups to show. You can select multiple options.

Reset times are shown only for enabled 5h or 7d metrics.", {{42, 214}, {376, 68}}, (current application's NSFont's systemFontOfSize:14))

  set fiveHourCheckbox to makeCheckbox("Show 5h metrics", fiveHourState, 170)
  set sevenDayCheckbox to makeCheckbox("Show 7d metrics", sevenDayState, 134)
  set resetCheckbox to makeCheckbox("Show reset times", resetState, 98)
  set cancelButton to makeDialogButton("Cancel", {{54, 28}, {166, 34}}, "cancelClicked:", "")
  set continueButton to makeDialogButton("Continue", {{240, 28}, {166, 34}}, "continueClicked:", "")
  cancelButton's setKeyEquivalent:(ASCII character 27)
  continueButton's setKeyEquivalent:(ASCII character 13)

  contentView's addSubview:infoLabel
  contentView's addSubview:fiveHourCheckbox
  contentView's addSubview:sevenDayCheckbox
  contentView's addSubview:resetCheckbox
  contentView's addSubview:cancelButton
  contentView's addSubview:continueButton

  fiveHourCheckbox's setNextKeyView:sevenDayCheckbox
  sevenDayCheckbox's setNextKeyView:resetCheckbox
  resetCheckbox's setNextKeyView:cancelButton
  cancelButton's setNextKeyView:continueButton
  continueButton's setNextKeyView:fiveHourCheckbox

  panel's |center|()
  panel's setInitialFirstResponder:fiveHourCheckbox
  panel's makeKeyAndOrderFront:me
  sharedApp's runModalForWindow:panel
  panel's orderOut:me
  if selectedVisibilityAction is not "Continue" then return "Cancel"
  return ((fiveHourCheckbox's state()) as integer as text) & tab & ((sevenDayCheckbox's state()) as integer as text) & tab & ((resetCheckbox's state()) as integer as text)
end run
'''

APPLY_DIALOG = r'''
on run argv
  if (count of argv) is not 1 then return "Cancel"
  display dialog (item 1 of argv) with title "RunCat Codex Usage Settings" buttons {"Cancel", "Apply"} default button "Apply" cancel button "Cancel"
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
    visibility_result = run_osascript(
        VISIBILITY_DIALOG,
        tuple(str(current[key]).lower() for key in ("showFiveHour", "showWeekly", "showResetTimes")),
    )
    visibility = parse_visibility_result(visibility_result)
    if visibility is None:
        return 0
    candidate = dict(current)
    candidate.update(visibility)
    availability = load_snapshot_availability(usage_path, current)
    metric_label = run_osascript(
        METRICS_DIALOG, metrics_bar_dialog_arguments(candidate, availability)
    )
    if not metric_label or metric_label == "Cancel":
        return 0
    selected = metrics_bar_value_from_display_label(metric_label)
    if run_osascript(
        APPLY_DIALOG, (apply_confirmation_message(selected, availability),)
    ) != "Apply":
        return 0
    settings = {
        "metricsBar": selected,
        **visibility,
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
    except ConfigConsistencyError:
        print("Selected Metrics Bar value must be enabled in Visible Metrics.", file=sys.stderr)
        return 1
    except (ConfigError, OSError, subprocess.SubprocessError, ValueError, KeyError):
        print("RunCat Codex Usage settings failed safely. Existing data was preserved.", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

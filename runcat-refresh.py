#!/usr/bin/env python3
"""Refresh only Codex AccountUsage fields in an existing RunCat snapshot."""

import copy
import fcntl
import importlib.util
import math
import os
import signal
import stat
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


PRODUCER = "runcat-codex-usage"
PRODUCER_VERSION = 2
ACCOUNT_TITLES = {
    "5h Remaining",
    "5h Reset",
    "7d Remaining",
    "7d Reset",
    "7d",
    "Reset",
    "Source",
}
DEFAULT_REFRESH_BUDGET_SECONDS = 30.0
MAX_REFRESH_BUDGET_SECONDS = 60.0
DEFAULT_ACCOUNT_TIMEOUT_SECONDS = 20.0
MAX_ACCOUNT_TIMEOUT_SECONDS = 45.0


class ConfigurationError(RuntimeError):
    """Safe, detail-free refresh configuration failure."""


class Terminated(RuntimeError):
    """Request prompt cleanup when launchd stops the refresh process."""


def handle_termination(_signum, _frame):
    raise Terminated


def parse_finite_float(raw_value, minimum, maximum):
    try:
        value = float(raw_value)
    except (TypeError, ValueError) as error:
        raise ConfigurationError from error
    if not math.isfinite(value) or not minimum <= value <= maximum:
        raise ConfigurationError
    return value


def runtime_config():
    default_home = Path.home() / ".codex"
    codex_home = Path(os.environ.get("CODEX_HOME", str(default_home))).expanduser()
    out = Path(os.environ.get("RUNCAT_OUT_FILE", str(codex_home / "runcat-usage.json"))).expanduser()
    helper = Path(
        os.environ.get(
            "RUNCAT_ACCOUNT_USAGE_HELPER", str(codex_home / "runcat-account-usage.py")
        )
    ).expanduser()
    hook_library = Path(
        os.environ.get("RUNCAT_HOOK_LIBRARY", str(codex_home / "runcat-hook.py"))
    ).expanduser()
    config_path = Path(
        os.environ.get(
            "RUNCAT_CONFIG_FILE", str(codex_home / "runcat-codex-usage-config.json")
        )
    ).expanduser()
    budget = parse_finite_float(
        os.environ.get("RUNCAT_REFRESH_DEADLINE", str(DEFAULT_REFRESH_BUDGET_SECONDS)),
        1.0,
        MAX_REFRESH_BUDGET_SECONDS,
    )
    account_timeout = parse_finite_float(
        os.environ.get("RUNCAT_APP_SERVER_TIMEOUT", str(DEFAULT_ACCOUNT_TIMEOUT_SECONDS)),
        0.1,
        MAX_ACCOUNT_TIMEOUT_SECONDS,
    )
    if account_timeout >= budget:
        account_timeout = max(0.1, budget - 0.5)
    return out, helper, hook_library, config_path, budget, account_timeout


def validate_executable_source(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
        raise ConfigurationError


def load_hook_library(path):
    validate_executable_source(path)
    spec = importlib.util.spec_from_file_location("runcat_hook_shared", path)
    if spec is None or spec.loader is None:
        raise ConfigurationError
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def valid_owned_snapshot(snapshot, hook):
    if hook.snapshot_kind(snapshot) != "owned":
        return False
    if snapshot.get("producer") != PRODUCER or snapshot.get("producerVersion") != PRODUCER_VERSION:
        return False
    metrics = snapshot.get("metrics")
    return isinstance(metrics, list) and all(isinstance(metric, dict) for metric in metrics)


def build_candidate(existing, usage, hook):
    candidate = copy.deepcopy(existing)
    preserved = [
        metric for metric in candidate["metrics"] if metric.get("title") not in ACCOUNT_TITLES
    ]
    for metric in preserved:
        if metric.get("title") == "Context":
            metric["title"] = "Context Used"
    account_metrics = hook.account_rate_limit_metrics(usage)
    if not account_metrics:
        raise ConfigurationError
    candidate["metrics"] = preserved + account_metrics
    candidate["producer"] = PRODUCER
    candidate["producerVersion"] = PRODUCER_VERSION
    candidate["dataQuality"] = "app-server"
    candidate["observedAt"] = float(usage["observed_at"])
    candidate["lastUpdatedDate"] = datetime.fromtimestamp(
        candidate["observedAt"], timezone.utc
    ).strftime("%Y-%m-%dT%H:%M:%SZ")
    candidate.pop("metricsBarValue", None)
    return candidate


def run_refresh(out, helper_path, hook, config_path, deadline, account_timeout):
    hook.validate_output_parent(out)
    try:
        initial, initial_kind = hook.read_existing_snapshot(out)
    except hook.UnsafeOutputError:
        return False
    if initial_kind != "owned" or not valid_owned_snapshot(initial, hook):
        return False

    validate_executable_source(helper_path)
    usage = hook.read_account_usage(account_timeout, helper_path, deadline)

    lock_fd = hook.acquire_lock(out, deadline)
    try:
        hook.require_time(deadline, hook.WRITE_RESERVE_SECONDS)
        existing, existing_kind = hook.read_existing_snapshot(out)
        if existing_kind != "owned" or not valid_owned_snapshot(existing, hook):
            return False
        candidate = build_candidate(existing, usage, hook)
        settings = hook.runcat_config.load_config(config_path)
        candidate = hook.apply_settings_to_snapshot(candidate, settings)
        if not hook.candidate_should_replace(existing, existing_kind, candidate):
            return False
        hook.atomic_write(candidate, out, deadline)
        return True
    finally:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            os.close(lock_fd)


def main():
    try:
        signal.signal(signal.SIGTERM, handle_termination)
        signal.signal(signal.SIGINT, handle_termination)
        out, helper, hook_library, config_path, budget, account_timeout = runtime_config()
        hook = load_hook_library(hook_library)
        run_refresh(out, helper, hook, config_path, time.monotonic() + budget, account_timeout)
        return 0
    except Exception:
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

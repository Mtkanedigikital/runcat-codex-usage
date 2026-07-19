#!/usr/bin/env python3
"""RunCat Neo custom metrics producer for Codex lifecycle hooks."""

import copy
import fcntl
import json
import math
import os
import selectors
import signal
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import runcat_config


CODEX_HOME = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))).expanduser()
DEFAULT_OUT = CODEX_HOME / "runcat-usage.json"
DEFAULT_ACCOUNT_HELPER = CODEX_HOME / "runcat-account-usage.py"
DEFAULT_CONFIG_FILE = CODEX_HOME / "runcat-codex-usage-config.json"
PRODUCER = "runcat-codex-usage"
PRODUCER_VERSION = 2
DEFAULT_HOOK_BUDGET_SECONDS = 4.1
MIN_HOOK_BUDGET_SECONDS = 1.0
MAX_HOOK_BUDGET_SECONDS = 4.3
DEFAULT_ACCOUNT_TIMEOUT_SECONDS = 3.0
MAX_ACCOUNT_TIMEOUT_SECONDS = 3.2
WRITE_RESERVE_SECONDS = 0.35
PROCESS_TERMINATE_GRACE_SECONDS = 0.15
LOCK_POLL_SECONDS = 0.01
MAX_HOOK_INPUT_BYTES = 1024 * 1024
MAX_HELPER_OUTPUT_BYTES = 64 * 1024
MAX_TRANSCRIPT_BYTES = 2 * 1024 * 1024
JST = timezone(timedelta(hours=9), name="JST")
QUALITY_RANK = {"no-data": 1, "transcript-fallback": 2, "app-server": 3}
FIVE_HOUR_MINUTES = 300
FIVE_HOUR_TOLERANCE_MINUTES = 30
SEVEN_DAY_MINUTES = 10080
SEVEN_DAY_TOLERANCE_MINUTES = 1440


class DeadlineExceeded(TimeoutError):
    """The hook's absolute deadline no longer leaves enough safe time."""


class ConfigurationError(RuntimeError):
    """Safe, detail-free configuration failure."""


class UnsafeOutputError(RuntimeError):
    """The configured output path is not owned by this producer."""


def require_time(deadline, reserve=0.0):
    if time.monotonic() + reserve >= deadline:
        raise DeadlineExceeded


def parse_finite_float(raw_value, minimum, maximum, clamp_high=False):
    try:
        parsed = float(raw_value)
    except (TypeError, ValueError) as error:
        raise ConfigurationError from error
    if not math.isfinite(parsed) or parsed < minimum:
        raise ConfigurationError
    if parsed > maximum:
        if clamp_high:
            return maximum
        raise ConfigurationError
    return parsed


def runtime_config():
    hook_budget = parse_finite_float(
        os.environ.get("RUNCAT_HOOK_DEADLINE", str(DEFAULT_HOOK_BUDGET_SECONDS)),
        MIN_HOOK_BUDGET_SECONDS,
        MAX_HOOK_BUDGET_SECONDS,
        clamp_high=True,
    )
    account_timeout = parse_finite_float(
        os.environ.get("RUNCAT_APP_SERVER_TIMEOUT", str(DEFAULT_ACCOUNT_TIMEOUT_SECONDS)),
        0.1,
        MAX_ACCOUNT_TIMEOUT_SECONDS,
        clamp_high=True,
    )
    out = Path(os.environ.get("RUNCAT_OUT_FILE", str(DEFAULT_OUT))).expanduser()
    helper = Path(
        os.environ.get("RUNCAT_ACCOUNT_USAGE_HELPER", str(DEFAULT_ACCOUNT_HELPER))
    ).expanduser()
    config_path = Path(
        os.environ.get("RUNCAT_CONFIG_FILE", str(DEFAULT_CONFIG_FILE))
    ).expanduser()
    return hook_budget, account_timeout, out, helper, config_path


def read_hook_input(deadline):
    selector = selectors.DefaultSelector()
    file_descriptor = sys.stdin.fileno()
    chunks = []
    total = 0
    was_blocking = os.get_blocking(file_descriptor)
    try:
        os.set_blocking(file_descriptor, False)
        selector.register(file_descriptor, selectors.EVENT_READ)
        while True:
            require_time(deadline)
            events = selector.select(deadline - time.monotonic())
            if not events:
                raise DeadlineExceeded
            try:
                chunk = os.read(file_descriptor, min(65536, MAX_HOOK_INPUT_BYTES + 1 - total))
            except BlockingIOError:
                continue
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if total > MAX_HOOK_INPUT_BYTES:
                raise ValueError
        value = json.loads(b"".join(chunks))
        return value if isinstance(value, dict) else {}
    finally:
        selector.close()
        try:
            os.set_blocking(file_descriptor, was_blocking)
        except OSError:
            pass


def percentage_metric(title, percentage, integer=False):
    if isinstance(percentage, bool) or not isinstance(percentage, (int, float)):
        return None
    if not math.isfinite(float(percentage)):
        return None
    clamped = max(0.0, min(float(percentage), 100.0))
    if integer:
        formatted = str(int(round(clamped)))
    else:
        formatted = f"{clamped:.1f}".rstrip("0").rstrip(".")
    return {
        "title": title,
        "formattedValue": f"{formatted}%",
        "normalizedValue": round(clamped / 100, 4),
    }


def window_title(window_minutes):
    if isinstance(window_minutes, bool) or not isinstance(window_minutes, (int, float)):
        return None
    if not math.isfinite(float(window_minutes)):
        return None
    if window_minutes % 1440 == 0:
        return f"{window_minutes / 1440:g}d"
    if window_minutes % 60 == 0:
        return f"{window_minutes / 60:g}h"
    return f"{window_minutes:g}m"


def latest_token_count(transcript_path, deadline):
    if not transcript_path:
        return None
    file_descriptor = None
    try:
        require_time(deadline)
        flags = (
            os.O_RDONLY
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_NONBLOCK", 0)
        )
        file_descriptor = os.open(transcript_path, flags)
        file_info = os.fstat(file_descriptor)
        if not stat.S_ISREG(file_info.st_mode):
            return None
        offset = max(0, file_info.st_size - MAX_TRANSCRIPT_BYTES)
        data = os.pread(file_descriptor, file_info.st_size - offset, offset)
        require_time(deadline)
        if offset:
            first_newline = data.find(b"\n")
            if first_newline < 0:
                return None
            data = data[first_newline + 1 :]
        for index, raw_line in enumerate(reversed(data.splitlines())):
            if index % 128 == 0:
                require_time(deadline)
            try:
                event = json.loads(raw_line)
                if not isinstance(event, dict):
                    continue
                payload = event.get("payload")
                if isinstance(payload, dict) and payload.get("type") == "token_count":
                    return payload
            except (json.JSONDecodeError, UnicodeDecodeError, TypeError, ValueError):
                continue
    except (OSError, ValueError, OverflowError):
        return None
    finally:
        if file_descriptor is not None:
            try:
                os.close(file_descriptor)
            except OSError:
                pass
    return None


def context_metric(token_count):
    info = (token_count or {}).get("info")
    if not isinstance(info, dict):
        return None
    last_usage = info.get("last_token_usage")
    if not isinstance(last_usage, dict):
        return None
    used_tokens = last_usage.get("total_tokens")
    context_window = info.get("model_context_window")
    if isinstance(used_tokens, bool) or isinstance(context_window, bool):
        return None
    if not isinstance(used_tokens, (int, float)) or not isinstance(context_window, (int, float)):
        return None
    if not math.isfinite(float(used_tokens)) or not math.isfinite(float(context_window)):
        return None
    if context_window <= 0:
        return None
    return percentage_metric("Context Used", used_tokens / context_window * 100)


def transcript_rate_limit_metrics(token_count):
    rate_limits = (token_count or {}).get("rate_limits")
    if not isinstance(rate_limits, dict):
        return []
    selected = {}
    for key in ("primary", "secondary"):
        limit = rate_limits.get(key)
        if not isinstance(limit, dict):
            continue
        minutes = limit.get("window_minutes")
        used_percent = limit.get("used_percent")
        if isinstance(minutes, bool) or not isinstance(minutes, (int, float)):
            continue
        if isinstance(used_percent, bool) or not isinstance(used_percent, (int, float)):
            continue
        if not math.isfinite(float(minutes)) or not math.isfinite(float(used_percent)):
            continue
        if not 0.0 <= float(used_percent) <= 100.0:
            continue
        periods = (
            ("five_hour", FIVE_HOUR_MINUTES, FIVE_HOUR_TOLERANCE_MINUTES),
            ("weekly", SEVEN_DAY_MINUTES, SEVEN_DAY_TOLERANCE_MINUTES),
        )
        for period, target, tolerance in periods:
            distance = abs(float(minutes) - target)
            if distance <= tolerance:
                candidate = (distance, key, 100.0 - float(used_percent), limit.get("resets_at"))
                if period not in selected or candidate[:2] < selected[period][:2]:
                    selected[period] = candidate
    usage = {period: {"remaining_percent": item[2], "resets_at": item[3]}
             for period, item in selected.items()}
    metrics = account_rate_limit_metrics(usage, source="transcript fallback")
    if metrics:
        return metrics
    return metrics


def _signal_group(process, sig):
    try:
        os.killpg(process.pid, sig)
    except (OSError, ProcessLookupError):
        pass


def terminate_group_and_reap(process):
    if process is None:
        return
    try:
        _signal_group(process, signal.SIGTERM)
        try:
            process.wait(timeout=PROCESS_TERMINATE_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            _signal_group(process, signal.SIGKILL)
            process.wait()
        else:
            # Remove any app-server descendant that survived after the helper exited.
            _signal_group(process, signal.SIGKILL)
    finally:
        for stream in (process.stdout, process.stderr):
            if stream is not None and not stream.closed:
                try:
                    stream.close()
                except OSError:
                    pass


def read_account_usage(account_timeout, helper_path, deadline):
    require_time(deadline, WRITE_RESERVE_SECONDS + 0.2)
    remaining = deadline - time.monotonic() - WRITE_RESERVE_SECONDS
    helper_budget = min(account_timeout, remaining - PROCESS_TERMINATE_GRACE_SECONDS)
    if helper_budget < 0.1:
        raise DeadlineExceeded

    process = None
    try:
        process = subprocess.Popen(
            [
                sys.executable,
                str(helper_path),
                "--timeout",
                f"{helper_budget:.6f}",
                "--inherit-process-group",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        outer_timeout = deadline - time.monotonic() - WRITE_RESERVE_SECONDS
        if outer_timeout <= 0:
            raise DeadlineExceeded
        try:
            stdout, _ = process.communicate(timeout=outer_timeout)
        except subprocess.TimeoutExpired as error:
            raise DeadlineExceeded from error
        if process.returncode:
            raise subprocess.CalledProcessError(process.returncode, process.args)
        if len(stdout) > MAX_HELPER_OUTPUT_BYTES:
            raise ValueError
        usage = json.loads(stdout)
    finally:
        terminate_group_and_reap(process)

    if not isinstance(usage, dict) or usage.get("source") != "app-server":
        raise ValueError
    if usage.get("method") != "account/rateLimits/read" or usage.get("limit_id") != "codex":
        raise ValueError
    observed_at = usage.get("observed_at")
    if isinstance(observed_at, bool) or not isinstance(observed_at, (int, float)):
        raise ValueError
    if not math.isfinite(float(observed_at)):
        raise ValueError
    valid_windows = 0
    for name in ("five_hour", "weekly"):
        window = usage.get(name)
        if window is None:
            continue
        if not isinstance(window, dict):
            raise ValueError
        remaining_percent = window.get("remaining_percent")
        if isinstance(remaining_percent, bool) or not isinstance(remaining_percent, (int, float)):
            raise ValueError
        if not math.isfinite(float(remaining_percent)) or not 0 <= float(remaining_percent) <= 100:
            raise ValueError
        resets_at = window.get("resets_at")
        if resets_at is not None and (
            isinstance(resets_at, bool)
            or not isinstance(resets_at, (int, float))
            or not math.isfinite(float(resets_at))
            or float(resets_at) < 0
        ):
            raise ValueError
        valid_windows += 1
    if not valid_windows:
        raise ValueError
    return usage


def account_rate_limit_metrics(usage, source="app-server"):
    metrics = []
    periods = (
        ("five_hour", "5h Remaining", "5h Reset", "%H:%M JST"),
        ("weekly", "7d Remaining", "7d Reset", "%b %d %H:%M JST"),
    )
    for key, metric_title, reset_title, reset_format in periods:
        window = usage.get(key)
        if not isinstance(window, dict):
            continue
        metric = percentage_metric(metric_title, window.get("remaining_percent"), integer=True)
        if metric is None:
            continue
        metrics.append(metric)
        resets_at = window.get("resets_at")
        if not isinstance(resets_at, bool) and isinstance(resets_at, (int, float)):
            try:
                reset = datetime.fromtimestamp(resets_at, timezone.utc).astimezone(JST)
            except (OSError, OverflowError, ValueError):
                reset = None
            if reset is not None:
                metrics.append({"title": reset_title, "formattedValue": reset.strftime(reset_format)})
    if metrics:
        metrics.append({"title": "Source", "formattedValue": source})
    return metrics


def valid_metric_percentage(metric):
    """Return a validated formatted percentage, or None for unavailable data."""
    if not runcat_config.metric_is_available(metric):
        return None
    return metric["formattedValue"]


def selected_metrics_bar_value(metrics, selected):
    """Keep the selected metric identity and use N/A when its value is unavailable."""
    title = runcat_config.METRICS_BAR_TITLES[selected]
    prefix = runcat_config.METRICS_BAR_PREFIXES[selected]
    by_title = {
        metric.get("title"): metric
        for metric in metrics
        if isinstance(metric, dict)
    }
    formatted = valid_metric_percentage(by_title.get(title))
    return f"{prefix} {formatted if formatted is not None else 'N/A'}"


def apply_settings_to_snapshot(snapshot, settings):
    """Render visible rows and the configured Metrics Bar identity."""
    rendered = copy.deepcopy(snapshot)
    settings = runcat_config.normalize_config_consistency(
        runcat_config.sanitize_config(settings)
    )
    metrics = []
    for metric in rendered.get("metrics", []):
        if not isinstance(metric, dict):
            continue
        metric = copy.deepcopy(metric)
        title = metric.get("title")
        if title == "Context":
            metric["title"] = "Context Used"
            title = "Context Used"
        if title in {"5h Remaining", "5h Reset"} and not settings["showFiveHour"]:
            continue
        if title in {"7d Remaining", "7d Reset", "7d", "Reset"} and not settings["showWeekly"]:
            continue
        if title in {"5h Reset", "7d Reset", "Reset"} and not settings["showResetTimes"]:
            continue
        metrics.append(metric)
    rendered["metrics"] = metrics

    rendered["metricsBarValue"] = selected_metrics_bar_value(
        metrics, settings["metricsBar"]
    )
    return rendered


def _metric_source(snapshot):
    metrics = snapshot.get("metrics") if isinstance(snapshot, dict) else None
    if not isinstance(metrics, list):
        return None
    for metric in metrics:
        if isinstance(metric, dict) and metric.get("title") == "Source":
            return metric.get("formattedValue")
    return None


def _legacy_snapshot(snapshot):
    if not isinstance(snapshot, dict) or snapshot.get("producer") is not None:
        return False
    if snapshot.get("title") != "Codex" or snapshot.get("symbol") != "camera.aperture":
        return False
    metrics = snapshot.get("metrics")
    if not isinstance(metrics, list) or not metrics:
        return False
    return all(
        isinstance(metric, dict)
        and isinstance(metric.get("title"), str)
        and isinstance(metric.get("formattedValue"), str)
        for metric in metrics
    )


def snapshot_kind(snapshot):
    if not isinstance(snapshot, dict):
        return "foreign"
    if (
        snapshot.get("producer") == PRODUCER
        and snapshot.get("producerVersion") == PRODUCER_VERSION
        and snapshot.get("title") == "Codex"
        and isinstance(snapshot.get("metrics"), list)
    ):
        return "owned"
    if _legacy_snapshot(snapshot):
        return "legacy"
    return "foreign"


def snapshot_quality(snapshot):
    quality = snapshot.get("dataQuality") if isinstance(snapshot, dict) else None
    if quality in QUALITY_RANK:
        return quality
    source = _metric_source(snapshot)
    if source == "app-server":
        return "app-server"
    if source == "transcript fallback":
        return "transcript-fallback"
    return "no-data"


def snapshot_observed_at(snapshot):
    observed_at = snapshot.get("observedAt") if isinstance(snapshot, dict) else None
    if not isinstance(observed_at, bool) and isinstance(observed_at, (int, float)):
        if math.isfinite(float(observed_at)):
            return float(observed_at)
    text = snapshot.get("lastUpdatedDate") if isinstance(snapshot, dict) else None
    if isinstance(text, str):
        try:
            return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            pass
    return 0.0


def validate_output_parent(out):
    try:
        parent_info = out.parent.lstat()
    except OSError as error:
        raise UnsafeOutputError from error
    if not stat.S_ISDIR(parent_info.st_mode) or parent_info.st_uid != os.getuid():
        raise UnsafeOutputError
    if parent_info.st_mode & 0o022:
        raise UnsafeOutputError


def read_existing_snapshot(out):
    try:
        info = out.lstat()
    except FileNotFoundError:
        return None, "missing"
    except OSError as error:
        raise UnsafeOutputError from error
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
        raise UnsafeOutputError
    try:
        with out.open(encoding="utf-8") as source:
            snapshot = json.load(source)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as error:
        raise UnsafeOutputError from error
    return snapshot, snapshot_kind(snapshot)


def acquire_lock(out, deadline):
    lock_path = out.with_name(out.name + ".lock")
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        file_descriptor = os.open(lock_path, flags, 0o600)
    except OSError as error:
        raise UnsafeOutputError from error
    try:
        lock_info = os.fstat(file_descriptor)
        if not stat.S_ISREG(lock_info.st_mode) or lock_info.st_uid != os.getuid():
            raise UnsafeOutputError
        os.fchmod(file_descriptor, 0o600)
        while True:
            require_time(deadline, WRITE_RESERVE_SECONDS)
            try:
                fcntl.flock(file_descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return file_descriptor
            except BlockingIOError:
                time.sleep(min(LOCK_POLL_SECONDS, max(0.0, deadline - time.monotonic())))
    except Exception:
        os.close(file_descriptor)
        raise


def candidate_should_replace(existing, existing_kind, candidate):
    if existing_kind == "missing":
        return True
    if existing_kind not in ("owned", "legacy"):
        raise UnsafeOutputError
    existing_rank = QUALITY_RANK[snapshot_quality(existing)]
    candidate_rank = QUALITY_RANK[snapshot_quality(candidate)]
    if candidate_rank != existing_rank:
        return candidate_rank > existing_rank
    return snapshot_observed_at(candidate) > snapshot_observed_at(existing)


def atomic_write(snapshot, out, deadline):
    require_time(deadline, WRITE_RESERVE_SECONDS)
    file_descriptor, temporary_path = tempfile.mkstemp(prefix=".runcat-", dir=str(out.parent))
    try:
        os.fchmod(file_descriptor, 0o600)
        with os.fdopen(file_descriptor, "w", encoding="utf-8") as output:
            json.dump(snapshot, output, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        require_time(deadline, 0.1)
        os.replace(temporary_path, out)
        directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
        directory_fd = os.open(out.parent, directory_flags)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except Exception:
        try:
            os.unlink(temporary_path)
        except OSError:
            pass
        raise


def commit_candidate(candidate, out, deadline, config_path=None):
    validate_output_parent(out)
    lock_fd = acquire_lock(out, deadline)
    try:
        require_time(deadline, WRITE_RESERVE_SECONDS)
        existing, existing_kind = read_existing_snapshot(out)
        settings = (
            runcat_config.load_config(config_path)
            if config_path is not None
            else runcat_config.default_config()
        )
        rendered = apply_settings_to_snapshot(candidate, settings)
        if not candidate_should_replace(existing, existing_kind, rendered):
            return False
        atomic_write(rendered, out, deadline)
        return True
    finally:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            os.close(lock_fd)


def build_candidate(hook_input, token_count, usage, hook_started_at):
    model = hook_input.get("model")
    if isinstance(model, str):
        model = model.strip()
    else:
        model = ""
    if not model:
        model = "Codex"

    context = context_metric(token_count)
    if usage is not None:
        account_metrics = account_rate_limit_metrics(usage)
        quality = "app-server"
        observed_at = float(usage["observed_at"])
    else:
        account_metrics = transcript_rate_limit_metrics(token_count)
        quality = "transcript-fallback" if account_metrics else "no-data"
        observed_at = hook_started_at

    metrics = [{"title": "Model", "formattedValue": model}]
    if context is not None:
        metrics.append(context)
    metrics.extend(account_metrics)
    snapshot = {
        "title": "Codex",
        "symbol": "camera.aperture",
        "producer": PRODUCER,
        "producerVersion": PRODUCER_VERSION,
        "dataQuality": quality,
        "observedAt": observed_at,
        "metrics": metrics,
        "lastUpdatedDate": datetime.fromtimestamp(observed_at, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
    }
    return snapshot


def run_hook(deadline, account_timeout, out, helper_path, config_path, hook_started_at):
    hook_input = read_hook_input(deadline)
    require_time(deadline)
    token_count = latest_token_count(hook_input.get("transcript_path"), deadline)
    usage = None
    try:
        usage = read_account_usage(account_timeout, helper_path, deadline)
    except DeadlineExceeded:
        raise
    except Exception:
        usage = None
    candidate = build_candidate(hook_input, token_count, usage, hook_started_at)
    require_time(deadline, WRITE_RESERVE_SECONDS)
    return commit_candidate(candidate, out, deadline, config_path)


def main():
    hook_started_monotonic = time.monotonic()
    hook_started_at = time.time()
    try:
        hook_budget, account_timeout, out, helper_path, config_path = runtime_config()
        deadline = hook_started_monotonic + hook_budget
        run_hook(deadline, account_timeout, out, helper_path, config_path, hook_started_at)
    except Exception as error:
        print(f"RunCat Codex hook failed: {type(error).__name__}", file=sys.stderr)
    print("{}")


if __name__ == "__main__":
    main()

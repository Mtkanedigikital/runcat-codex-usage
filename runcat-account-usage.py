#!/usr/bin/env python3
"""Read Codex account rate limits through the official app-server JSON-RPC API."""

import argparse
import json
import math
import os
import selectors
import shutil
import signal
import stat
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path


METHOD = "account/rateLimits/read"
FIVE_HOUR_MINUTES = 5 * 60
# Five-hour buckets should stay close to the documented period. A 30-minute
# tolerance accepts minor server-side variation without confusing other windows.
FIVE_HOUR_TOLERANCE_MINUTES = 30
SEVEN_DAY_MINUTES = 7 * 24 * 60
# Codex has historically reported rolling weekly windows with small duration
# variations. Accept only 6-8 day windows, then choose the closest to 10080 min.
SEVEN_DAY_TOLERANCE_MINUTES = 24 * 60
DEFAULT_TIMEOUT_SECONDS = 15.0
MIN_TIMEOUT_SECONDS = 0.1
MAX_TIMEOUT_SECONDS = 60.0
PROCESS_TERMINATE_GRACE_SECONDS = 0.15
MAX_MESSAGE_BYTES = 1024 * 1024
LOG = Path.home() / ".codex" / "logs" / "runcat-account-usage.log"


class AppServerError(RuntimeError):
    """Safe, detail-free app-server failure."""


class ConfigurationError(RuntimeError):
    """Safe, detail-free configuration failure."""


class JsonLineClient:
    def __init__(self, process):
        self.process = process
        self.selector = selectors.DefaultSelector()
        self.selector.register(process.stdout, selectors.EVENT_READ)
        self.buffer = b""
        self.messages = []

    def send(self, message):
        encoded = json.dumps(message, separators=(",", ":")).encode("utf-8") + b"\n"
        self.process.stdin.write(encoded)
        self.process.stdin.flush()

    def _read_message(self, deadline):
        while not self.messages:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            events = self.selector.select(remaining)
            if not events:
                raise TimeoutError
            chunk = os.read(self.process.stdout.fileno(), 65536)
            if not chunk:
                raise AppServerError
            self.buffer += chunk
            if len(self.buffer) > MAX_MESSAGE_BYTES:
                raise AppServerError
            lines = self.buffer.split(b"\n")
            self.buffer = lines.pop()
            for line in lines:
                if not line.strip():
                    continue
                try:
                    message = json.loads(line)
                except (json.JSONDecodeError, UnicodeDecodeError) as error:
                    raise AppServerError from error
                if not isinstance(message, dict):
                    raise AppServerError
                self.messages.append(message)
        return self.messages.pop(0)

    def wait_for_response(self, request_id, deadline):
        while True:
            message = self._read_message(deadline)
            if "id" not in message:
                # A valid notification has method/params and no id.
                continue
            message_id = message["id"]
            if type(message_id) is not type(request_id) or message_id != request_id:
                continue
            if "method" in message:
                raise AppServerError
            has_result = "result" in message
            has_error = "error" in message
            if has_result == has_error:
                raise AppServerError
            if has_error:
                raise AppServerError
            result = message["result"]
            if not isinstance(result, dict):
                raise AppServerError
            return result

    def close(self):
        self.selector.close()


def _safe_directory_fd(path):
    directory_flags = os.O_RDONLY
    directory_flags |= getattr(os, "O_DIRECTORY", 0)
    directory_flags |= getattr(os, "O_NOFOLLOW", 0)
    directory_fd = os.open(path, directory_flags)
    directory_info = os.fstat(directory_fd)
    if not stat.S_ISDIR(directory_info.st_mode):
        os.close(directory_fd)
        raise OSError
    if directory_info.st_uid != os.getuid() or directory_info.st_mode & 0o022:
        os.close(directory_fd)
        raise OSError
    return directory_fd


def safe_log(error):
    """Log only time and exception class; never log payloads or exception text."""
    directory_fd = None
    file_descriptor = None
    try:
        directory_fd = _safe_directory_fd(LOG.parent)
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
        flags |= getattr(os, "O_CLOEXEC", 0)
        flags |= getattr(os, "O_NOFOLLOW", 0)
        file_descriptor = os.open(LOG.name, flags, 0o600, dir_fd=directory_fd)
        file_info = os.fstat(file_descriptor)
        if not stat.S_ISREG(file_info.st_mode) or file_info.st_uid != os.getuid():
            raise OSError
        os.fchmod(file_descriptor, 0o600)
        timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        line = f"{timestamp} app-server query failed: {type(error).__name__}\n"
        os.write(file_descriptor, line.encode("utf-8"))
    except OSError:
        pass
    finally:
        if file_descriptor is not None:
            try:
                os.close(file_descriptor)
            except OSError:
                pass
        if directory_fd is not None:
            try:
                os.close(directory_fd)
            except OSError:
                pass


def value(mapping, camel_name, snake_name):
    if not isinstance(mapping, dict):
        return None
    if camel_name in mapping:
        return mapping.get(camel_name)
    return mapping.get(snake_name)


def first_value(mapping, *names):
    if not isinstance(mapping, dict):
        return None
    for name in names:
        if name in mapping:
            return mapping.get(name)
    return None


def snapshot_limit_id(snapshot):
    limit_id = value(snapshot, "limitId", "limit_id")
    return limit_id if isinstance(limit_id, str) else None


def window_for_duration(snapshot, target_minutes, tolerance_minutes):
    """Choose the closest valid primary/secondary window in a narrow duration range."""
    candidates = []
    for key in ("primary", "secondary"):
        window = snapshot.get(key) if isinstance(snapshot, dict) else None
        if not isinstance(window, dict):
            continue
        minutes = first_value(
            window, "windowDurationMins", "window_duration_mins", "window_minutes"
        )
        used = first_value(window, "usedPercent", "used_percent")
        if isinstance(minutes, bool) or not isinstance(minutes, (int, float)):
            continue
        if isinstance(used, bool) or not isinstance(used, (int, float)):
            continue
        if not math.isfinite(float(minutes)) or not math.isfinite(float(used)):
            continue
        if not 0.0 <= float(used) <= 100.0:
            continue
        distance = abs(float(minutes) - target_minutes)
        if distance <= tolerance_minutes:
            candidates.append((distance, key, window, minutes, used))
    if not candidates:
        return None
    _, _, window, minutes, used = min(candidates, key=lambda item: item[:2])
    resets_at = first_value(window, "resetsAt", "resets_at")
    if (
        isinstance(resets_at, bool)
        or not isinstance(resets_at, (int, float))
        or not math.isfinite(float(resets_at))
        or float(resets_at) < 0.0
    ):
        resets_at = None
    return {
        "window_minutes": int(round(float(minutes))),
        "used_percent": int(round(float(used))),
        "remaining_percent": int(round(100.0 - float(used))),
        "resets_at": int(resets_at) if resets_at is not None else None,
    }


def codex_windows(snapshot):
    """Select the five-hour and weekly windows independently, regardless of field order."""
    selected = {}
    five_hour = window_for_duration(
        snapshot, FIVE_HOUR_MINUTES, FIVE_HOUR_TOLERANCE_MINUTES
    )
    weekly = window_for_duration(
        snapshot, SEVEN_DAY_MINUTES, SEVEN_DAY_TOLERANCE_MINUTES
    )
    if five_hour is not None:
        selected["five_hour"] = five_hour
    if weekly is not None:
        selected["weekly"] = weekly
    return selected


def select_account_usage(result):
    """Select only Codex windows; never relabel another rate-limit bucket."""
    by_limit_id = value(result, "rateLimitsByLimitId", "rate_limits_by_limit_id")
    legacy = value(result, "rateLimits", "rate_limits")

    if isinstance(by_limit_id, dict) and by_limit_id:
        codex = by_limit_id.get("codex")
        if isinstance(codex, dict):
            windows = codex_windows(codex)
            if windows:
                return {
                    "source": "app-server",
                    "method": METHOD,
                    "limit_id": "codex",
                    **windows,
                }
        # A populated multi-bucket response is authoritative. The legacy view is
        # considered only when it explicitly identifies itself as the Codex bucket.
        if isinstance(legacy, dict) and snapshot_limit_id(legacy) == "codex":
            windows = codex_windows(legacy)
            if windows:
                return {
                    "source": "app-server",
                    "method": METHOD,
                    "limit_id": "codex",
                    **windows,
                }
        raise AppServerError

    if isinstance(legacy, dict):
        legacy_id = snapshot_limit_id(legacy)
        if legacy_id not in (None, "codex"):
            raise AppServerError
        windows = codex_windows(legacy)
        if windows:
            return {
                "source": "app-server",
                "method": METHOD,
                "limit_id": legacy_id or "codex",
                **windows,
            }
    raise AppServerError


def _close_stdin(process):
    if process is None or process.stdin is None or process.stdin.closed:
        return
    try:
        process.stdin.close()
    except OSError:
        pass


def _signal_process(process, sig, isolated_process_group):
    try:
        if isolated_process_group:
            os.killpg(process.pid, sig)
        else:
            process.send_signal(sig)
    except (OSError, ProcessLookupError):
        pass


def terminate_and_reap(process, isolated_process_group):
    """Close stdin, terminate the server/group, then kill and reap the direct child."""
    if process is None:
        return
    try:
        _close_stdin(process)
        _signal_process(process, signal.SIGTERM, isolated_process_group)
        try:
            process.wait(timeout=PROCESS_TERMINATE_GRACE_SECONDS)
        except subprocess.TimeoutExpired:
            _signal_process(process, signal.SIGKILL, isolated_process_group)
            # SIGKILL cannot be handled or ignored. Waiting without another timeout
            # ensures that the direct child is reaped instead of leaving a zombie.
            process.wait()
        else:
            # The leader may have exited while descendants remain in its isolated group.
            if isolated_process_group:
                _signal_process(process, signal.SIGKILL, True)
    finally:
        for stream in (process.stdout, process.stderr):
            if stream is not None and not stream.closed:
                try:
                    stream.close()
                except OSError:
                    pass


def read_account_usage(timeout_seconds, inherit_process_group=False):
    codex_bin = os.environ.get("RUNCAT_CODEX_BIN") or shutil.which("codex")
    if not codex_bin:
        raise FileNotFoundError

    timeout_seconds = float(timeout_seconds)
    if not math.isfinite(timeout_seconds) or timeout_seconds < MIN_TIMEOUT_SECONDS:
        raise ConfigurationError
    timeout_seconds = min(timeout_seconds, MAX_TIMEOUT_SECONDS)
    deadline = time.monotonic() + timeout_seconds
    # Reserve enough of the helper budget for TERM/KILL cleanup.
    rpc_deadline = deadline - PROCESS_TERMINATE_GRACE_SECONDS
    if rpc_deadline <= time.monotonic():
        raise TimeoutError

    process = None
    client = None
    isolated_process_group = not inherit_process_group
    try:
        process = subprocess.Popen(
            [codex_bin, "app-server", "--stdio"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=0,
            start_new_session=isolated_process_group,
        )
        client = JsonLineClient(process)
        initialize_id = str(uuid.uuid4())
        rate_limits_id = str(uuid.uuid4())
        client.send(
            {
                "id": initialize_id,
                "method": "initialize",
                "params": {
                    "clientInfo": {
                        "name": "runcat-codex-usage",
                        "title": "RunCat Codex Usage",
                        "version": "2.0",
                    }
                },
            }
        )
        client.wait_for_response(initialize_id, rpc_deadline)
        client.send({"method": "initialized"})
        client.send({"id": rate_limits_id, "method": METHOD, "params": None})
        usage = select_account_usage(client.wait_for_response(rate_limits_id, rpc_deadline))
        usage["observed_at"] = time.time()
        return usage
    finally:
        if client is not None:
            try:
                client.close()
            except OSError:
                pass
        terminate_and_reap(process, isolated_process_group)


def parse_timeout(raw_value):
    try:
        timeout = float(raw_value)
    except (TypeError, ValueError) as error:
        raise ConfigurationError from error
    if not math.isfinite(timeout) or not MIN_TIMEOUT_SECONDS <= timeout <= MAX_TIMEOUT_SECONDS:
        raise ConfigurationError
    return timeout


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", default=None, help="total helper timeout in seconds")
    parser.add_argument(
        "--inherit-process-group",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    return parser.parse_args(argv)


def main(argv=None):
    try:
        args = parse_args(argv)
        raw_timeout = args.timeout
        if raw_timeout is None:
            raw_timeout = os.environ.get("RUNCAT_APP_SERVER_TIMEOUT", str(DEFAULT_TIMEOUT_SECONDS))
        timeout = parse_timeout(raw_timeout)
        usage = read_account_usage(timeout, inherit_process_group=args.inherit_process_group)
    except Exception as error:
        safe_log(error)
        return 1
    json.dump(usage, sys.stdout, ensure_ascii=False, separators=(",", ":"))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

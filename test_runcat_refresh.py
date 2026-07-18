#!/usr/bin/env python3
"""Tests for periodic AccountUsage-only refresh behavior."""

import importlib.util
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent
REFRESH_PATH = ROOT / "runcat-refresh.py"
HOOK_PATH = ROOT / "runcat-hook.py"


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


REFRESH = load_module("runcat_refresh", REFRESH_PATH)


def process_exists(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def usage_payload(observed_at, remaining=80, resets_at=2_000_000_000):
    return {
        "source": "app-server",
        "method": "account/rateLimits/read",
        "limit_id": "codex",
        "five_hour": {
            "window_minutes": 300,
            "used_percent": 18,
            "remaining_percent": 82,
            "resets_at": 1_900_000_000,
        },
        "weekly": {
            "window_minutes": 10080,
            "used_percent": 100 - remaining,
            "remaining_percent": remaining,
            "resets_at": resets_at,
        },
        "observed_at": observed_at,
    }


def owned_snapshot(observed_at=1000, remaining="10%", model="gpt-old", context="25%"):
    return {
        "title": "Codex",
        "symbol": "camera.aperture",
        "producer": "runcat-codex-usage",
        "producerVersion": 2,
        "dataQuality": "app-server",
        "observedAt": observed_at,
        "metrics": [
            {"title": "Model", "formattedValue": model, "extra": "preserve"},
            {"title": "Context Used", "formattedValue": context, "normalizedValue": 0.25},
            {"title": "7d Remaining", "formattedValue": remaining, "normalizedValue": 0.1},
            {"title": "7d Reset", "formattedValue": "old"},
            {"title": "Source", "formattedValue": "app-server"},
        ],
        "metricsBarValue": f"Ctx {context}",
        "lastUpdatedDate": "1970-01-01T00:16:40Z",
    }


class RefreshTests(unittest.TestCase):
    def make_helper(self, directory, payload=None, delay=0.0):
        path = Path(directory) / f"refresh-helper-{time.time_ns()}.py"
        if payload is None:
            source = f"import time\ntime.sleep({delay!r})\nraise SystemExit(1)\n"
        else:
            encoded = json.dumps(payload, separators=(",", ":"))
            source = f"import time\ntime.sleep({delay!r})\nprint({encoded!r})\n"
        path.write_text(source, encoding="utf-8")
        path.chmod(0o700)
        return path

    def env(self, directory, out, helper):
        env = os.environ.copy()
        env.update(
            {
                "CODEX_HOME": str(directory),
                "RUNCAT_OUT_FILE": str(out),
                "RUNCAT_ACCOUNT_USAGE_HELPER": str(helper),
                "RUNCAT_HOOK_LIBRARY": str(HOOK_PATH),
                "RUNCAT_CONFIG_FILE": str(Path(directory) / "runcat-codex-usage-config.json"),
                "RUNCAT_REFRESH_DEADLINE": "3",
                "RUNCAT_APP_SERVER_TIMEOUT": "2",
                "PYTHONDONTWRITEBYTECODE": "1",
            }
        )
        return env

    def run_refresh(self, directory, out, helper):
        return subprocess.run(
            [sys.executable, str(REFRESH_PATH)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=self.env(directory, out, helper),
            timeout=5,
            check=False,
        )

    def test_refresh_preserves_model_and_context(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "runcat-usage.json"
            before = owned_snapshot()
            out.write_text(json.dumps(before), encoding="utf-8")
            helper = self.make_helper(directory, usage_payload(2000, remaining=73))
            completed = self.run_refresh(directory, out, helper)
            self.assertEqual(completed.returncode, 0)
            self.assertEqual(completed.stdout, "")
            self.assertEqual(completed.stderr, "")
            after = json.loads(out.read_text(encoding="utf-8"))
            for title in ("Model", "Context Used"):
                old = next(metric for metric in before["metrics"] if metric["title"] == title)
                new = next(metric for metric in after["metrics"] if metric["title"] == title)
                self.assertEqual(new, old)
            self.assertEqual(
                next(metric for metric in after["metrics"] if metric["title"] == "7d Remaining")[
                    "formattedValue"
                ],
                "73%",
            )
            self.assertEqual(
                next(metric for metric in after["metrics"] if metric["title"] == "Source")[
                    "formattedValue"
                ],
                "app-server",
            )
            self.assertEqual(after["metricsBarValue"], "Ctx 25%")
            self.assertEqual(after["observedAt"], 2000)
            self.assertEqual(after["lastUpdatedDate"], "1970-01-01T00:33:20Z")

    def test_missing_snapshot_is_not_created(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "runcat-usage.json"
            helper = self.make_helper(directory, usage_payload(2000))
            completed = self.run_refresh(directory, out, helper)
            self.assertEqual(completed.returncode, 0)
            self.assertFalse(out.exists())

    def test_foreign_json_is_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "runcat-usage.json"
            original = b'{"title":"Other","private":"unchanged"}\n'
            out.write_bytes(original)
            helper = self.make_helper(directory, usage_payload(2000))
            completed = self.run_refresh(directory, out, helper)
            self.assertEqual(completed.returncode, 0)
            self.assertEqual(out.read_bytes(), original)

    def test_helper_failure_is_silent_and_preserves_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "runcat-usage.json"
            out.write_text(json.dumps(owned_snapshot()), encoding="utf-8")
            original = out.read_bytes()
            helper = self.make_helper(directory)
            completed = self.run_refresh(directory, out, helper)
            self.assertNotEqual(completed.returncode, 0)
            self.assertEqual(completed.stdout, "")
            self.assertEqual(completed.stderr, "")
            self.assertEqual(out.read_bytes(), original)

    def test_older_refresh_cannot_overwrite_newer_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "runcat-usage.json"
            original = owned_snapshot(observed_at=3000, remaining="90%", model="gpt-new")
            out.write_text(json.dumps(original), encoding="utf-8")
            helper = self.make_helper(directory, usage_payload(2000, remaining=10))
            completed = self.run_refresh(directory, out, helper)
            self.assertEqual(completed.returncode, 0)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8")), original)

    def test_concurrent_stop_preserves_new_model_and_context(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "runcat-usage.json"
            out.write_text(json.dumps(owned_snapshot()), encoding="utf-8")
            slow_refresh_helper = self.make_helper(
                directory, usage_payload(3000, remaining=70), delay=0.2
            )
            refresh_process = subprocess.Popen(
                [sys.executable, str(REFRESH_PATH)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=self.env(directory, out, slow_refresh_helper),
            )
            time.sleep(0.05)
            stop_helper = self.make_helper(directory, usage_payload(2500, remaining=75))
            hook_env = self.env(directory, out, stop_helper)
            hook_env.update(
                {
                    "RUNCAT_HOOK_DEADLINE": "2",
                    "RUNCAT_APP_SERVER_TIMEOUT": "1.5",
                }
            )
            hook = subprocess.run(
                [sys.executable, str(HOOK_PATH)],
                input=json.dumps({"model": "gpt-concurrent", "transcript_path": None}),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=hook_env,
                timeout=5,
                check=False,
            )
            refresh_process.communicate(timeout=5)
            self.assertEqual(hook.returncode, 0)
            snapshot = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(snapshot["observedAt"], 3000)
            self.assertEqual(
                next(metric for metric in snapshot["metrics"] if metric["title"] == "Model")[
                    "formattedValue"
                ],
                "gpt-concurrent",
            )

    def test_invalid_timeout_does_not_leak_value(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "runcat-usage.json"
            out.write_text(json.dumps(owned_snapshot()), encoding="utf-8")
            helper = self.make_helper(directory, usage_payload(2000))
            env = self.env(directory, out, helper)
            env["RUNCAT_REFRESH_DEADLINE"] = "SECRET_VALUE"
            completed = subprocess.run(
                [sys.executable, str(REFRESH_PATH)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
                timeout=5,
                check=False,
            )
            self.assertNotEqual(completed.returncode, 0)
            self.assertNotIn("SECRET_VALUE", completed.stderr)
            self.assertEqual(completed.stdout, "")
            self.assertEqual(completed.stderr, "")

    def test_sigterm_reaps_helper_process_group(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "runcat-usage.json"
            out.write_text(json.dumps(owned_snapshot()), encoding="utf-8")
            child_pid_file = Path(directory) / "child.pid"
            helper = Path(directory) / "spawning-helper.py"
            helper.write_text(
                "\n".join(
                    (
                        "import os, subprocess, sys, time",
                        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])",
                        "with open(os.environ['CHILD_PID_FILE'], 'w', encoding='ascii') as output:",
                        "    output.write(str(child.pid))",
                        "time.sleep(30)",
                    )
                )
                + "\n",
                encoding="utf-8",
            )
            helper.chmod(0o700)
            env = self.env(directory, out, helper)
            env["CHILD_PID_FILE"] = str(child_pid_file)
            process = subprocess.Popen(
                [sys.executable, str(REFRESH_PATH)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
            )
            child_pid_text = ""
            for _ in range(200):
                try:
                    child_pid_text = child_pid_file.read_text(encoding="ascii").strip()
                except FileNotFoundError:
                    pass
                if child_pid_text:
                    break
                time.sleep(0.01)
            self.assertTrue(child_pid_text)
            child_pid = int(child_pid_text)
            process.send_signal(signal.SIGTERM)
            stdout, stderr = process.communicate(timeout=5)
            self.assertNotEqual(process.returncode, 0)
            self.assertEqual(stdout, "")
            self.assertEqual(stderr, "")
            for _ in range(200):
                if not process_exists(child_pid):
                    break
                time.sleep(0.01)
            self.assertFalse(process_exists(child_pid))


if __name__ == "__main__":
    unittest.main(verbosity=2)

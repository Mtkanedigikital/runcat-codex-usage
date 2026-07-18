#!/usr/bin/env python3
"""Tests for safe settings storage, CLI helpers, and the macOS dialog flow."""

import fcntl
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import runcat_config as CONFIG


class ConfigStorageTests(unittest.TestCase):
    def paths(self, directory):
        root = Path(directory)
        return root / "config.json", root / "usage.json"

    def test_missing_and_broken_config_use_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            config, _ = self.paths(directory)
            self.assertEqual(CONFIG.load_config(config), CONFIG.DEFAULT_CONFIG)
            config.write_text("{broken", encoding="utf-8")
            config.chmod(0o600)
            self.assertEqual(CONFIG.load_config(config), CONFIG.DEFAULT_CONFIG)

    def test_valid_config_ignores_unknown_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            config, _ = self.paths(directory)
            config.write_text(json.dumps({
                "metricsBar": "weekly",
                "showFiveHour": False,
                "showWeekly": True,
                "showResetTimes": False,
                "futureKey": "ignored",
            }), encoding="utf-8")
            config.chmod(0o600)
            self.assertEqual(CONFIG.load_config(config), {
                "metricsBar": "weekly",
                "showFiveHour": False,
                "showWeekly": True,
                "showResetTimes": False,
            })

    def test_unknown_metrics_bar_and_invalid_types_use_defaults(self):
        document = {
            "metricsBar": "automatic",
            "showFiveHour": 1,
            "showWeekly": "true",
            "showResetTimes": None,
        }
        self.assertEqual(CONFIG.sanitize_config(document), CONFIG.DEFAULT_CONFIG)

    def test_symlink_owner_and_permission_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            config, _ = self.paths(directory)
            target = Path(directory) / "target.json"
            target.write_text('{"metricsBar":"weekly"}', encoding="utf-8")
            target.chmod(0o600)
            config.symlink_to(target)
            self.assertEqual(CONFIG.load_config(config), CONFIG.DEFAULT_CONFIG)
            config.unlink()
            config.write_text('{"metricsBar":"weekly"}', encoding="utf-8")
            config.chmod(0o644)
            self.assertEqual(CONFIG.load_config(config), CONFIG.DEFAULT_CONFIG)
            config.chmod(0o600)
            with mock.patch.object(CONFIG.os, "getuid", return_value=os.getuid() + 1):
                self.assertEqual(CONFIG.load_config(config), CONFIG.DEFAULT_CONFIG)

    def test_atomic_save_and_reset_to_defaults(self):
        with tempfile.TemporaryDirectory() as directory:
            config, usage = self.paths(directory)
            saved = CONFIG.save_config(config, {"metricsBar": "five_hour"}, usage)
            self.assertEqual(saved["metricsBar"], "five_hour")
            self.assertEqual(config.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(config.read_text(encoding="utf-8")), saved)
            self.assertFalse(any(Path(directory).glob(".runcat-config-*")))
            CONFIG.save_config(config, CONFIG.default_config(), usage)
            self.assertEqual(CONFIG.load_config(config), CONFIG.DEFAULT_CONFIG)

    def test_concurrent_writes_remain_complete_json(self):
        with tempfile.TemporaryDirectory() as directory:
            config, usage = self.paths(directory)
            errors = []

            def writer(value):
                try:
                    CONFIG.save_config(config, {
                        "metricsBar": value,
                        "showFiveHour": True,
                        "showWeekly": True,
                        "showResetTimes": True,
                    }, usage)
                except Exception as error:
                    errors.append(type(error).__name__)

            threads = [threading.Thread(target=writer, args=(value,))
                       for value in ("context", "five_hour", "weekly") * 4]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=5)
            self.assertFalse(errors)
            self.assertIn(CONFIG.load_config(config)["metricsBar"], CONFIG.METRICS_BAR_VALUES)

    def test_save_serializes_with_snapshot_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            config, usage = self.paths(directory)
            lock_path = usage.with_name(usage.name + ".lock")
            descriptor = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            finished = threading.Event()

            def save():
                CONFIG.save_config(config, CONFIG.default_config(), usage)
                finished.set()

            thread = threading.Thread(target=save)
            thread.start()
            time.sleep(0.05)
            self.assertFalse(finished.is_set())
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)
            thread.join(timeout=5)
            self.assertTrue(finished.is_set())


class ConfigUiTests(unittest.TestCase):
    def test_keyboard_interrupt_is_safe(self):
        with mock.patch.object(CONFIG, "parse_args", side_effect=KeyboardInterrupt):
            with mock.patch("sys.stderr") as stderr:
                self.assertEqual(CONFIG.main([]), 130)
        self.assertTrue(stderr.write.called)

    def test_apply_and_cancel(self):
        with tempfile.TemporaryDirectory() as directory:
            config, usage = ConfigStorageTests().paths(directory)
            refresh = Path(directory) / "refresh.py"
            refresh.write_text("", encoding="utf-8")
            refresh.chmod(0o700)
            answers = iter((
                "Edit Settings", "5h Remaining",
                "Show 5-hour window\nShow reset times", "Apply", "OK",
            ))
            with mock.patch.object(CONFIG, "run_osascript", side_effect=lambda *args: next(answers)):
                with mock.patch.object(CONFIG, "refresh_now", return_value=True):
                    self.assertEqual(CONFIG.run_ui(config, usage, refresh, os.sys.executable), 0)
            self.assertEqual(CONFIG.load_config(config), {
                "metricsBar": "five_hour",
                "showFiveHour": True,
                "showWeekly": False,
                "showResetTimes": True,
            })

            before = config.read_bytes()
            with mock.patch.object(CONFIG, "run_osascript", return_value="Cancel"):
                CONFIG.run_ui(config, usage, refresh, os.sys.executable)
            self.assertEqual(config.read_bytes(), before)

    def test_reset_refresh_and_open_actions(self):
        with tempfile.TemporaryDirectory() as directory:
            config, usage = ConfigStorageTests().paths(directory)
            CONFIG.save_config(config, {"metricsBar": "weekly"}, usage)
            refresh = Path(directory) / "refresh.py"
            refresh.write_text("", encoding="utf-8")
            refresh.chmod(0o700)
            answers = iter(("Reset to Defaults", "Reset to Defaults", "OK"))
            with mock.patch.object(CONFIG, "run_osascript", side_effect=lambda *args: next(answers)):
                with mock.patch.object(CONFIG, "refresh_now", return_value=True):
                    CONFIG.run_ui(config, usage, refresh, os.sys.executable)
            self.assertEqual(CONFIG.load_config(config), CONFIG.DEFAULT_CONFIG)

            answers = iter(("Refresh Now", "OK"))
            with mock.patch.object(CONFIG, "run_osascript", side_effect=lambda *args: next(answers)):
                with mock.patch.object(CONFIG, "refresh_now", return_value=False):
                    CONFIG.run_ui(config, usage, refresh, os.sys.executable)

            answers = iter(("Open RunCat JSON", "OK"))
            with mock.patch.object(CONFIG, "run_osascript", side_effect=lambda *args: next(answers)):
                with mock.patch.object(CONFIG, "open_usage_json", return_value=True):
                    CONFIG.run_ui(config, usage, refresh, os.sys.executable)

    def test_open_rejects_missing_file_and_never_uses_shell(self):
        with tempfile.TemporaryDirectory() as directory:
            usage = Path(directory) / "usage;touch injected.json"
            with self.assertRaises(CONFIG.ConfigError):
                CONFIG.open_usage_json(usage)
            usage.write_text("{}\n", encoding="utf-8")
            usage.chmod(0o600)
            completed = subprocess.CompletedProcess([], 0)
            with mock.patch.object(CONFIG.subprocess, "run", return_value=completed) as run:
                self.assertTrue(CONFIG.open_usage_json(usage))
            self.assertEqual(run.call_args.args[0], ["/usr/bin/open", "--", str(usage)])
            self.assertNotIn("shell", run.call_args.kwargs)

    def test_refresh_failure_and_save_failure_preserve_existing_files(self):
        with tempfile.TemporaryDirectory() as directory:
            config, usage = ConfigStorageTests().paths(directory)
            CONFIG.save_config(config, CONFIG.default_config(), usage)
            usage.write_text('{"preserve":true}\n', encoding="utf-8")
            usage.chmod(0o600)
            before_config = config.read_bytes()
            before_usage = usage.read_bytes()
            missing_refresh = Path(directory) / "missing.py"
            with self.assertRaises(CONFIG.ConfigError):
                CONFIG.refresh_now(missing_refresh, config, usage, os.sys.executable)
            self.assertEqual(config.read_bytes(), before_config)
            self.assertEqual(usage.read_bytes(), before_usage)

    def test_implementation_has_no_listener_or_shell_evaluation(self):
        source = Path(CONFIG.__file__).read_text(encoding="utf-8")
        for forbidden in ("http.server", "socket.listen", "shell=True", "eval(", "exec("):
            self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main(verbosity=2)

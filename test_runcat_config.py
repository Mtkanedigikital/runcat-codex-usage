#!/usr/bin/env python3
"""Tests for safe settings storage, CLI helpers, and the macOS dialog flow."""

import fcntl
from datetime import datetime, timedelta, timezone
import io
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

    def test_inconsistent_loaded_config_normalizes_to_context(self):
        with tempfile.TemporaryDirectory() as directory:
            config, _ = self.paths(directory)
            for selected, visibility_key in (("five_hour", "showFiveHour"),
                                             ("weekly", "showWeekly")):
                document = CONFIG.default_config()
                document["metricsBar"] = selected
                document[visibility_key] = False
                config.write_text(json.dumps(document), encoding="utf-8")
                config.chmod(0o600)
                loaded = CONFIG.load_config(config)
                self.assertEqual(loaded["metricsBar"], "context")
                self.assertFalse(loaded[visibility_key])

    def test_valid_metrics_bar_selections_remain_unchanged(self):
        for selected in ("context", "five_hour", "weekly"):
            settings = CONFIG.default_config()
            settings["metricsBar"] = selected
            self.assertEqual(
                CONFIG.normalize_config_consistency(settings)["metricsBar"], selected
            )

    def test_save_rejects_hidden_metrics_bar_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            config, usage = self.paths(directory)
            CONFIG.save_config(config, CONFIG.default_config(), usage)
            before = config.read_bytes()
            invalid = CONFIG.default_config()
            invalid.update({"metricsBar": "weekly", "showWeekly": False})
            with self.assertRaises(CONFIG.ConfigConsistencyError):
                CONFIG.save_config(config, invalid, usage)
            self.assertEqual(config.read_bytes(), before)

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
    @staticmethod
    def write_owned_snapshot(path, metrics, last_updated=None):
        if last_updated is None:
            last_updated = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        path.write_text(json.dumps({
            "title": "Codex",
            "producer": "runcat-codex-usage",
            "producerVersion": 2,
            "metrics": metrics,
            "lastUpdatedDate": last_updated,
        }), encoding="utf-8")
        path.chmod(0o600)

    def test_keyboard_interrupt_is_safe(self):
        with mock.patch.object(CONFIG, "parse_args", side_effect=KeyboardInterrupt):
            with mock.patch("sys.stderr") as stderr:
                self.assertEqual(CONFIG.main([]), 130)
        self.assertTrue(stderr.write.called)

    def test_apply_and_cancel(self):
        with tempfile.TemporaryDirectory() as directory:
            config, usage = ConfigStorageTests().paths(directory)
            self.write_owned_snapshot(usage, [
                {"title": "Context Used", "formattedValue": "25%", "normalizedValue": 0.25},
                {"title": "5h Remaining", "formattedValue": "80%", "normalizedValue": 0.8},
                {"title": "7d Remaining", "formattedValue": "60%", "normalizedValue": 0.6},
            ])
            refresh = Path(directory) / "refresh.py"
            refresh.write_text("", encoding="utf-8")
            refresh.chmod(0o700)
            answers = iter(("Edit Settings", "1\t0\t1", "5h Remaining", "Apply", "OK"))
            scripts = []

            def answer(script, arguments=()):
                scripts.append((script, arguments))
                return next(answers)

            with mock.patch.object(CONFIG, "run_osascript", side_effect=answer):
                with mock.patch.object(CONFIG, "refresh_now", return_value=True):
                    self.assertEqual(CONFIG.run_ui(config, usage, refresh, os.sys.executable), 0)
            self.assertEqual([call[0] for call in scripts[:4]], [
                CONFIG.MAIN_DIALOG,
                CONFIG.VISIBILITY_DIALOG,
                CONFIG.METRICS_DIALOG,
                CONFIG.APPLY_DIALOG,
            ])
            self.assertEqual(scripts[1][1], ("true", "true", "true"))
            self.assertEqual(scripts[2][1], ("Context", "Context", "5h Remaining"))
            self.assertEqual(
                scripts[3][1], ("Apply these settings and refresh RunCat now?",)
            )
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

    def test_main_dialog_uses_native_action_buttons_without_continue(self):
        self.assertIn('use framework "AppKit"', CONFIG.MAIN_DIALOG)
        self.assertIn("NSButtonTypeMomentaryPushIn", CONFIG.MAIN_DIALOG)
        self.assertIn("Edit Settings", CONFIG.MAIN_DIALOG)
        self.assertIn("Reset to Defaults", CONFIG.MAIN_DIALOG)
        self.assertIn("Refresh Now", CONFIG.MAIN_DIALOG)
        self.assertIn("Open RunCat JSON", CONFIG.MAIN_DIALOG)
        self.assertIn("Cancel", CONFIG.MAIN_DIALOG)
        self.assertIn("setAccessibilityLabel", CONFIG.MAIN_DIALOG)
        self.assertIn("setNextKeyView", CONFIG.MAIN_DIALOG)
        self.assertIn("NSPanel", CONFIG.MAIN_DIALOG)
        self.assertIn("set styleMask to 1", CONFIG.MAIN_DIALOG)
        self.assertIn("panel\'s setTitle:\"RunCat Codex Usage Settings\"", CONFIG.MAIN_DIALOG)
        self.assertNotIn("NSWindowStyleMaskFullSizeContentView", CONFIG.MAIN_DIALOG)
        self.assertNotIn("setTitleVisibility", CONFIG.MAIN_DIALOG)
        self.assertNotIn("setTitlebarAppearsTransparent", CONFIG.MAIN_DIALOG)
        self.assertNotIn("NSWindowStyleMaskTitled) +", CONFIG.MAIN_DIALOG)
        self.assertIn('makeActionButton("Cancel"', CONFIG.MAIN_DIALOG)
        self.assertIn("panel's setInitialFirstResponder:editButton", CONFIG.MAIN_DIALOG)
        self.assertIn("editButton's setKeyEquivalent:(ASCII character 13)", CONFIG.MAIN_DIALOG)
        self.assertIn("cancelButton's setKeyEquivalent:(ASCII character 27)", CONFIG.MAIN_DIALOG)
        self.assertNotIn('makeActionButton("Edit Settings", 226, ASCII character 13)', CONFIG.MAIN_DIALOG)
        self.assertIn("sharedApp's runModalForWindow:panel", CONFIG.MAIN_DIALOG)
        self.assertIn("panel's |center|()", CONFIG.MAIN_DIALOG)
        self.assertIn("panel's orderOut:me", CONFIG.MAIN_DIALOG)
        self.assertNotIn("panel's center()", CONFIG.MAIN_DIALOG)
        self.assertNotIn("NSAlert", CONFIG.MAIN_DIALOG)
        self.assertNotIn("setIcon", CONFIG.MAIN_DIALOG)
        self.assertNotIn("initWithSize:{1, 1}", CONFIG.MAIN_DIALOG)
        self.assertNotIn('addButtonWithTitle:"OK"', CONFIG.MAIN_DIALOG)
        self.assertNotIn("choose from list", CONFIG.MAIN_DIALOG)
        self.assertNotIn("Continue", CONFIG.MAIN_DIALOG)

    def test_native_checkbox_script_and_result_parser(self):
        self.assertIn("NSButtonTypeSwitch", CONFIG.VISIBILITY_DIALOG)
        self.assertIn("Show 5h metrics", CONFIG.VISIBILITY_DIALOG)
        self.assertIn("Show 7d metrics", CONFIG.VISIBILITY_DIALOG)
        self.assertIn("Show reset times", CONFIG.VISIBILITY_DIALOG)
        self.assertIn("You can select multiple options", CONFIG.VISIBILITY_DIALOG)
        self.assertIn("NSPanel", CONFIG.VISIBILITY_DIALOG)
        self.assertIn("set styleMask to 1", CONFIG.VISIBILITY_DIALOG)
        self.assertIn("panel\'s setTitle:\"Visible Metrics\"", CONFIG.VISIBILITY_DIALOG)
        self.assertNotIn("NSWindowStyleMaskFullSizeContentView", CONFIG.VISIBILITY_DIALOG)
        self.assertNotIn("setTitleVisibility", CONFIG.VISIBILITY_DIALOG)
        self.assertNotIn("setTitlebarAppearsTransparent", CONFIG.VISIBILITY_DIALOG)
        self.assertNotIn("NSWindowStyleMaskTitled) +", CONFIG.VISIBILITY_DIALOG)
        self.assertIn("sharedApp's runModalForWindow:panel", CONFIG.VISIBILITY_DIALOG)
        self.assertIn("panel's |center|()", CONFIG.VISIBILITY_DIALOG)
        self.assertIn("continueButton's setKeyEquivalent:(ASCII character 13)", CONFIG.VISIBILITY_DIALOG)
        self.assertIn("cancelButton's setKeyEquivalent:(ASCII character 27)", CONFIG.VISIBILITY_DIALOG)
        self.assertNotIn('makeDialogButton("Continue", {{240, 28}, {166, 34}}, "continueClicked:", ASCII character 13)', CONFIG.VISIBILITY_DIALOG)
        self.assertNotIn("panel's center()", CONFIG.VISIBILITY_DIALOG)
        self.assertNotIn("NSAlert", CONFIG.VISIBILITY_DIALOG)
        self.assertNotIn("setIcon", CONFIG.VISIBILITY_DIALOG)
        self.assertNotIn("initWithSize:{1, 1}", CONFIG.VISIBILITY_DIALOG)
        self.assertNotIn("multiple selections allowed", CONFIG.VISIBILITY_DIALOG)
        self.assertNotIn("Show weekly window", CONFIG.VISIBILITY_DIALOG)
        self.assertEqual(CONFIG.parse_visibility_result("1\t0\t1"), {
            "showFiveHour": True,
            "showWeekly": False,
            "showResetTimes": True,
        })
        self.assertIsNone(CONFIG.parse_visibility_result("Cancel"))
        for malformed in ("1\t0", "1\t0\t2", "true\tfalse\ttrue", "1\t0\t1\textra"):
            with self.subTest(malformed=malformed):
                with self.assertRaises(CONFIG.ConfigError):
                    CONFIG.parse_visibility_result(malformed)

    def test_dynamic_metrics_bar_choices_and_defaults(self):
        cases = (
            (False, False, ("context",), ("Context", "Context")),
            (True, False, ("context", "five_hour"),
             ("Context", "Context", "5h Remaining")),
            (False, True, ("context", "weekly"),
             ("Context", "Context", "7d Remaining")),
            (True, True, ("context", "five_hour", "weekly"),
             ("Context", "Context", "5h Remaining", "7d Remaining")),
        )
        for show_five_hour, show_weekly, values, arguments in cases:
            settings = CONFIG.default_config()
            settings.update({
                "showFiveHour": show_five_hour,
                "showWeekly": show_weekly,
            })
            with self.subTest(show_five_hour=show_five_hour, show_weekly=show_weekly):
                self.assertEqual(CONFIG.available_metrics_bar_values(settings), values)
                self.assertEqual(CONFIG.metrics_bar_dialog_arguments(settings), arguments)

        settings = CONFIG.default_config()
        settings["metricsBar"] = "weekly"
        self.assertEqual(CONFIG.metrics_bar_dialog_arguments(settings)[0], "7d Remaining")
        settings["showWeekly"] = False
        self.assertEqual(CONFIG.metrics_bar_dialog_arguments(settings)[0], "Context")

    def test_snapshot_availability_states_and_display_labels(self):
        with tempfile.TemporaryDirectory() as directory:
            usage = Path(directory) / "usage.json"
            now = 2_000_000_000.0
            observed = datetime.fromtimestamp(now - 30, timezone.utc).isoformat().replace(
                "+00:00", "Z"
            )
            self.write_owned_snapshot(usage, [
                {"title": "Context Used", "formattedValue": "25%", "normalizedValue": 0.25},
                {"title": "7d Remaining", "formattedValue": "60%", "normalizedValue": 0.6},
            ], observed)
            settings = CONFIG.default_config()
            availability = CONFIG.load_snapshot_availability(
                usage, settings, now=now
            )
            self.assertEqual(availability, {
                "context": CONFIG.AVAILABILITY_AVAILABLE,
                "five_hour": CONFIG.AVAILABILITY_UNAVAILABLE,
                "weekly": CONFIG.AVAILABILITY_AVAILABLE,
            })
            settings["metricsBar"] = "five_hour"
            arguments = CONFIG.metrics_bar_dialog_arguments(settings, availability)
            unavailable = "5h Remaining — unavailable in latest refresh"
            self.assertEqual(arguments, (
                unavailable,
                "Context",
                unavailable,
                "7d Remaining",
            ))
            self.assertEqual(
                CONFIG.metrics_bar_value_from_display_label(unavailable), "five_hour"
            )
            self.assertEqual(
                CONFIG.metrics_bar_value_from_display_label("7d Remaining"), "weekly"
            )
            with self.assertRaises(CONFIG.ConfigError):
                CONFIG.metrics_bar_value_from_display_label("5h Remaining — future suffix")

            settings["showFiveHour"] = False
            self.assertNotIn(
                unavailable,
                CONFIG.metrics_bar_dialog_arguments(settings, availability)[1:],
            )

    def test_snapshot_freshness_and_saved_visibility_make_unknown(self):
        with tempfile.TemporaryDirectory() as directory:
            usage = Path(directory) / "usage.json"
            now = 2_000_000_000.0
            fresh = datetime.fromtimestamp(now - 30, timezone.utc).isoformat().replace(
                "+00:00", "Z"
            )
            settings = CONFIG.default_config()
            settings["showWeekly"] = False
            self.write_owned_snapshot(usage, [
                {"title": "Context Used", "formattedValue": "25%", "normalizedValue": 0.25},
            ], fresh)
            availability = CONFIG.load_snapshot_availability(usage, settings, now=now)
            self.assertEqual(availability["context"], CONFIG.AVAILABILITY_AVAILABLE)
            self.assertEqual(availability["five_hour"], CONFIG.AVAILABILITY_UNAVAILABLE)
            self.assertEqual(availability["weekly"], CONFIG.AVAILABILITY_UNKNOWN)
            unknown = "7d Remaining — availability unknown until refresh"
            self.assertEqual(
                CONFIG.metrics_bar_display_label("weekly", availability), unknown
            )
            self.assertEqual(
                CONFIG.metrics_bar_value_from_display_label(unknown), "weekly"
            )

            stale = datetime.fromtimestamp(
                now - CONFIG.SNAPSHOT_MAX_AGE_SECONDS - 1, timezone.utc
            ).isoformat().replace("+00:00", "Z")
            self.write_owned_snapshot(usage, [
                {"title": "7d Remaining", "formattedValue": "60%", "normalizedValue": 0.6},
            ], stale)
            self.assertEqual(
                CONFIG.load_snapshot_availability(usage, settings, now=now),
                CONFIG.unknown_metric_availability(),
            )

            future = datetime.fromtimestamp(now + 1, timezone.utc).isoformat().replace(
                "+00:00", "Z"
            )
            self.write_owned_snapshot(usage, [], future)
            self.assertEqual(
                CONFIG.load_snapshot_availability(usage, settings, now=now),
                CONFIG.unknown_metric_availability(),
            )

            self.write_owned_snapshot(usage, [], "not-a-date")
            self.assertEqual(
                CONFIG.load_snapshot_availability(usage, settings, now=now),
                CONFIG.unknown_metric_availability(),
            )

    def test_missing_unsafe_and_malformed_snapshot_are_unknown(self):
        unknown = CONFIG.unknown_metric_availability()
        settings = CONFIG.default_config()
        with tempfile.TemporaryDirectory() as directory:
            usage = Path(directory) / "usage.json"
            with mock.patch.object(CONFIG.subprocess, "run") as run:
                self.assertEqual(
                    CONFIG.load_snapshot_availability(usage, settings), unknown
                )
            run.assert_not_called()
            usage.write_text("{broken", encoding="utf-8")
            usage.chmod(0o600)
            self.assertEqual(CONFIG.load_snapshot_availability(usage, settings), unknown)
            self.write_owned_snapshot(usage, [])
            usage.chmod(0o644)
            self.assertEqual(CONFIG.load_snapshot_availability(usage, settings), unknown)
            usage.chmod(0o600)
            usage.write_text(json.dumps({
                "title": "Codex", "producer": "foreign", "producerVersion": 2,
                "metrics": [], "lastUpdatedDate": "2026-01-01T00:00:00Z",
            }), encoding="utf-8")
            self.assertEqual(CONFIG.load_snapshot_availability(usage, settings), unknown)
            target = Path(directory) / "target.json"
            self.write_owned_snapshot(target, [])
            usage.unlink()
            usage.symlink_to(target)
            self.assertEqual(CONFIG.load_snapshot_availability(usage, settings), unknown)

    def test_apply_confirmation_distinguishes_availability_states(self):
        availability = {
            "context": CONFIG.AVAILABILITY_AVAILABLE,
            "five_hour": CONFIG.AVAILABILITY_UNAVAILABLE,
            "weekly": CONFIG.AVAILABILITY_UNKNOWN,
        }
        warning = CONFIG.apply_confirmation_message("five_hour", availability)
        self.assertIn("Metrics Bar: 5h Remaining", warning)
        self.assertIn("Current status: Unavailable", warning)
        self.assertIn('"5h N/A"', warning)
        self.assertNotIn("token", warning.lower())
        self.assertEqual(
            CONFIG.apply_confirmation_message("context", availability),
            "Apply these settings and refresh RunCat now?",
        )
        unknown = CONFIG.apply_confirmation_message("weekly", availability)
        self.assertIn("Current status: Unknown until refresh", unknown)
        self.assertIn("Availability will be checked during the refresh after Apply.", unknown)
        self.assertNotIn("7d N/A", unknown)

    def test_ui_saves_internal_value_from_unavailable_label(self):
        with tempfile.TemporaryDirectory() as directory:
            config, usage = ConfigStorageTests().paths(directory)
            CONFIG.save_config(config, CONFIG.default_config(), usage)
            self.write_owned_snapshot(usage, [
                {"title": "Context Used", "formattedValue": "25%", "normalizedValue": 0.25},
                {"title": "7d Remaining", "formattedValue": "60%", "normalizedValue": 0.6},
            ])
            refresh = Path(directory) / "refresh.py"
            refresh.write_text("", encoding="utf-8")
            refresh.chmod(0o700)
            unavailable = "5h Remaining — unavailable in latest refresh"
            answers = iter(("Edit Settings", "1\t1\t1", unavailable, "Apply", "OK"))
            scripts = []

            def answer(script, arguments=()):
                scripts.append((script, arguments))
                return next(answers)

            with mock.patch.object(CONFIG, "run_osascript", side_effect=answer):
                with mock.patch.object(CONFIG, "refresh_now", return_value=True):
                    self.assertEqual(
                        CONFIG.run_ui(config, usage, refresh, os.sys.executable), 0
                    )
            self.assertIn(unavailable, scripts[2][1])
            self.assertIn('"5h N/A"', scripts[3][1][0])
            saved = json.loads(config.read_text(encoding="utf-8"))
            self.assertEqual(saved["metricsBar"], "five_hour")
            self.assertNotIn("unavailable", config.read_text(encoding="utf-8"))

    def test_newly_enabled_hidden_metric_is_unknown_in_ui(self):
        with tempfile.TemporaryDirectory() as directory:
            config, usage = ConfigStorageTests().paths(directory)
            settings = CONFIG.default_config()
            settings.update({"showWeekly": False, "showResetTimes": False})
            CONFIG.save_config(config, settings, usage)
            self.write_owned_snapshot(usage, [
                {"title": "Context Used", "formattedValue": "25%", "normalizedValue": 0.25},
                {"title": "5h Remaining", "formattedValue": "80%", "normalizedValue": 0.8},
            ])
            refresh = Path(directory) / "refresh.py"
            refresh.write_text("", encoding="utf-8")
            refresh.chmod(0o700)
            unknown = "7d Remaining — availability unknown until refresh"
            answers = iter(("Edit Settings", "1\t1\t0", unknown, "Cancel"))
            scripts = []

            def answer(script, arguments=()):
                scripts.append((script, arguments))
                return next(answers)

            with mock.patch.object(CONFIG, "run_osascript", side_effect=answer):
                with mock.patch.object(CONFIG, "refresh_now") as refresh_now:
                    self.assertEqual(
                        CONFIG.run_ui(config, usage, refresh, os.sys.executable), 0
                    )
            self.assertIn(unknown, scripts[2][1])
            self.assertIn("Current status: Unknown until refresh", scripts[3][1][0])
            self.assertNotIn("7d N/A", scripts[3][1][0])
            refresh_now.assert_not_called()

    def test_unavailable_apply_cancel_preserves_files_and_skips_refresh(self):
        with tempfile.TemporaryDirectory() as directory:
            config, usage = ConfigStorageTests().paths(directory)
            CONFIG.save_config(config, CONFIG.default_config(), usage)
            self.write_owned_snapshot(usage, [
                {"title": "Context Used", "formattedValue": "25%", "normalizedValue": 0.25},
            ])
            before_config = (config.read_bytes(), config.stat().st_mtime_ns)
            before_usage = (usage.read_bytes(), usage.stat().st_mtime_ns)
            unavailable = "5h Remaining — unavailable in latest refresh"
            answers = iter(("Edit Settings", "1\t1\t1", unavailable, "Cancel"))
            with mock.patch.object(
                CONFIG, "run_osascript", side_effect=lambda *args: next(answers)
            ):
                with mock.patch.object(CONFIG, "refresh_now") as refresh:
                    self.assertEqual(
                        CONFIG.run_ui(
                            config, usage, Path(directory) / "refresh.py", os.sys.executable
                        ),
                        0,
                    )
            refresh.assert_not_called()
            self.assertEqual((config.read_bytes(), config.stat().st_mtime_ns), before_config)
            self.assertEqual((usage.read_bytes(), usage.stat().st_mtime_ns), before_usage)

    def test_cancel_at_each_edit_stage_preserves_files_and_skips_refresh(self):
        scenarios = (
            ("visible", ("Edit Settings", "Cancel"), 2),
            ("metrics", ("Edit Settings", "1\t1\t1", "Cancel"), 3),
            ("apply", ("Edit Settings", "1\t1\t1", "Context", "Cancel"), 4),
        )
        for name, responses, expected_calls in scenarios:
            with self.subTest(stage=name), tempfile.TemporaryDirectory() as directory:
                config, usage = ConfigStorageTests().paths(directory)
                CONFIG.save_config(config, CONFIG.default_config(), usage)
                usage.write_text('{"preserve":true}\n', encoding="utf-8")
                usage.chmod(0o600)
                before_config = (config.read_bytes(), config.stat().st_mtime_ns)
                before_usage = (usage.read_bytes(), usage.stat().st_mtime_ns)
                answers = iter(responses)
                with mock.patch.object(
                    CONFIG, "run_osascript", side_effect=lambda *args: next(answers)
                ) as osascript:
                    with mock.patch.object(CONFIG, "refresh_now") as refresh:
                        self.assertEqual(
                            CONFIG.run_ui(config, usage, Path(directory) / "refresh.py", os.sys.executable),
                            0,
                        )
                self.assertEqual(osascript.call_count, expected_calls)
                refresh.assert_not_called()
                self.assertEqual((config.read_bytes(), config.stat().st_mtime_ns), before_config)
                self.assertEqual((usage.read_bytes(), usage.stat().st_mtime_ns), before_usage)

    def test_malformed_checkbox_result_fails_without_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            config, usage = ConfigStorageTests().paths(directory)
            CONFIG.save_config(config, CONFIG.default_config(), usage)
            before = config.read_bytes()
            answers = iter(("Edit Settings", "malformed"))
            with mock.patch.object(CONFIG, "run_osascript", side_effect=lambda *args: next(answers)):
                with self.assertRaises(CONFIG.ConfigError):
                    CONFIG.run_ui(config, usage, Path(directory) / "refresh.py", os.sys.executable)
            self.assertEqual(config.read_bytes(), before)

    def test_cli_rejects_hidden_metrics_bar_and_accepts_valid_set(self):
        with tempfile.TemporaryDirectory() as directory:
            config, usage = ConfigStorageTests().paths(directory)
            CONFIG.save_config(config, CONFIG.default_config(), usage)
            usage.write_text('{"preserve":true}\n', encoding="utf-8")
            usage.chmod(0o600)
            before_config = config.read_bytes()
            before_usage = usage.read_bytes()
            invalid_args = [
                "--config", str(config), "--usage", str(usage),
                "set", "--metrics-bar", "weekly",
                "--show-five-hour", "true", "--show-weekly", "false",
                "--show-reset-times", "true",
            ]
            stderr = io.StringIO()
            with mock.patch("sys.stderr", stderr), mock.patch.object(CONFIG, "refresh_now") as refresh:
                self.assertEqual(CONFIG.main(invalid_args), 1)
            self.assertEqual(
                stderr.getvalue().strip(),
                "Selected Metrics Bar value must be enabled in Visible Metrics.",
            )
            refresh.assert_not_called()
            self.assertEqual(config.read_bytes(), before_config)
            self.assertEqual(usage.read_bytes(), before_usage)

            valid_args = [
                "--config", str(config), "--usage", str(usage),
                "set", "--metrics-bar", "weekly",
                "--show-five-hour", "false", "--show-weekly", "true",
                "--show-reset-times", "false", "--no-refresh",
            ]
            with mock.patch("sys.stdout", new_callable=io.StringIO):
                self.assertEqual(CONFIG.main(valid_args), 0)
            self.assertEqual(CONFIG.load_config(config), {
                "metricsBar": "weekly",
                "showFiveHour": False,
                "showWeekly": True,
                "showResetTimes": False,
            })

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

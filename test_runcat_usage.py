import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parent
ACCOUNT_PATH = ROOT / "runcat-account-usage.py"
HOOK_PATH = ROOT / "runcat-hook.py"


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ACCOUNT = load_module("runcat_account_usage", ACCOUNT_PATH)
HOOK = load_module("runcat_hook", HOOK_PATH)


def write_script(path, lines, executable=False):
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if executable:
        path.chmod(0o700)
    return path


def process_exists(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def weekly_snapshot(limit_id="codex", used=25, minutes=10080):
    return {
        "limitId": limit_id,
        "primary": {
            "windowDurationMins": minutes,
            "usedPercent": used,
            "resetsAt": 2000000000,
        },
    }


def usage_payload(observed_at=1000.0, remaining=75, five_hour_remaining=82):
    payload = {
        "source": "app-server",
        "method": "account/rateLimits/read",
        "limit_id": "codex",
        "five_hour": {
            "window_minutes": 300,
            "used_percent": 100 - five_hour_remaining,
            "remaining_percent": five_hour_remaining,
            "resets_at": 1900000000,
        },
        "weekly": {
            "window_minutes": 10080,
            "used_percent": 100 - remaining,
            "remaining_percent": remaining,
            "resets_at": 2000000000,
        },
        "observed_at": observed_at,
    }
    return payload


class AccountTests(unittest.TestCase):
    def make_fake_codex(self, directory, mode="normal"):
        path = Path(directory) / f"fake-codex-{mode}.py"
        if mode == "normal":
            lines = [
                "#!/usr/bin/env python3",
                "import json, sys",
                "for line in sys.stdin:",
                "    message = json.loads(line)",
                "    if message.get('method') == 'initialize':",
                "        print(json.dumps({'id': message['id'], 'result': {}}), flush=True)",
                "    elif message.get('method') == 'account/rateLimits/read':",
                "        snapshot = {'limitId': 'codex', 'primary': {'windowDurationMins': 300, 'usedPercent': 18}, 'secondary': {'windowDurationMins': 10080, 'usedPercent': 25}}",
                "        result = {'rateLimits': snapshot, 'rateLimitsByLimitId': {'codex': snapshot}}",
                "        print(json.dumps({'id': message['id'], 'result': result}), flush=True)",
            ]
        elif mode == "hang":
            lines = ["#!/usr/bin/env python3", "import time", "time.sleep(30)"]
        else:
            lines = ["#!/usr/bin/env python3", "raise SystemExit(7)"]
        return write_script(path, lines, executable=True)

    def test_normal_app_server(self):
        with tempfile.TemporaryDirectory() as directory:
            fake = self.make_fake_codex(directory)
            with mock.patch.dict(os.environ, {"RUNCAT_CODEX_BIN": str(fake)}):
                result = ACCOUNT.read_account_usage(1.0)
            self.assertEqual(result["limit_id"], "codex")
            self.assertEqual(result["five_hour"]["remaining_percent"], 82)
            self.assertEqual(result["weekly"]["remaining_percent"], 75)

    def test_unresponsive_app_server_is_reaped(self):
        with tempfile.TemporaryDirectory() as directory:
            fake = self.make_fake_codex(directory, "hang")
            real_popen = ACCOUNT.subprocess.Popen
            children = []

            def tracking_popen(*args, **kwargs):
                process = real_popen(*args, **kwargs)
                children.append(process)
                return process

            with mock.patch.dict(os.environ, {"RUNCAT_CODEX_BIN": str(fake)}):
                with mock.patch.object(ACCOUNT.subprocess, "Popen", side_effect=tracking_popen):
                    with self.assertRaises(TimeoutError):
                        ACCOUNT.read_account_usage(0.3)
            self.assertTrue(children)
            self.assertIsNotNone(children[0].poll())

    def test_abnormal_app_server_exit_is_reaped(self):
        with tempfile.TemporaryDirectory() as directory:
            fake = self.make_fake_codex(directory, "exit")
            with mock.patch.dict(os.environ, {"RUNCAT_CODEX_BIN": str(fake)}):
                with self.assertRaises(ACCOUNT.AppServerError):
                    ACCOUNT.read_account_usage(1.0)

    def test_client_constructor_failure_reaps_child(self):
        with tempfile.TemporaryDirectory() as directory:
            fake = self.make_fake_codex(directory, "hang")
            real_popen = ACCOUNT.subprocess.Popen
            children = []

            def tracking_popen(*args, **kwargs):
                process = real_popen(*args, **kwargs)
                children.append(process)
                return process

            with mock.patch.dict(os.environ, {"RUNCAT_CODEX_BIN": str(fake)}):
                with mock.patch.object(ACCOUNT.subprocess, "Popen", side_effect=tracking_popen):
                    with mock.patch.object(ACCOUNT, "JsonLineClient", side_effect=RuntimeError):
                        with self.assertRaises(RuntimeError):
                            ACCOUNT.read_account_usage(1.0)
            self.assertTrue(children)
            self.assertIsNotNone(children[0].poll())

    def test_json_rpc_ignores_boolean_id_and_notifications(self):
        messages = "".join(
            line + "\n"
            for line in (
                '{"id":true,"result":{"bad":true}}',
                '{"method":"notice","params":{}}',
                '{"id":99,"result":{}}',
                '{"id":1,"result":{"ok":true}}',
            )
        )
        code = "import sys;sys.stdout.write(" + repr(messages) + ");sys.stdout.flush()"
        process = subprocess.Popen(
            [sys.executable, "-c", code],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            bufsize=0,
        )
        client = ACCOUNT.JsonLineClient(process)
        try:
            self.assertEqual(client.wait_for_response(1, time.monotonic() + 1), {"ok": True})
        finally:
            client.close()
            process.wait(timeout=1)
            process.stdin.close()
            process.stdout.close()

    def test_json_rpc_rejects_invalid_matching_response(self):
        message = '{"id":"request","method":"notice","result":{}}\n'
        code = "import sys;sys.stdout.write(" + repr(message) + ");sys.stdout.flush()"
        process = subprocess.Popen(
            [sys.executable, "-c", code],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            bufsize=0,
        )
        client = ACCOUNT.JsonLineClient(process)
        try:
            with self.assertRaises(ACCOUNT.AppServerError):
                client.wait_for_response("request", time.monotonic() + 1)
        finally:
            client.close()
            process.wait(timeout=1)
            process.stdin.close()
            process.stdout.close()

    def test_multi_bucket_never_uses_non_codex(self):
        result = {
            "rateLimitsByLimitId": {
                "codex": {
                    "limitId": "codex",
                    "primary": {"windowDurationMins": 300, "usedPercent": 1},
                },
                "other": weekly_snapshot("other"),
            },
            "rateLimits": weekly_snapshot("other"),
        }
        selected = ACCOUNT.select_account_usage(result)
        self.assertIn("five_hour", selected)
        self.assertNotIn("weekly", selected)

    def test_closest_codex_weekly_window(self):
        result = {
            "rateLimitsByLimitId": {
                "codex": {
                    "limitId": "codex",
                    "primary": {"windowDurationMins": 9500, "usedPercent": 10},
                    "secondary": {"windowDurationMins": 10070, "usedPercent": 20},
                }
            }
        }
        selected = ACCOUNT.select_account_usage(result)
        self.assertEqual(selected["weekly"]["window_minutes"], 10070)
        self.assertEqual(selected["weekly"]["remaining_percent"], 80)

    def test_primary_secondary_order_does_not_define_period(self):
        for primary, secondary in ((300, 10080), (10080, 300)):
            with self.subTest(primary=primary):
                result = {
                    "rateLimitsByLimitId": {
                        "codex": {
                            "limitId": "codex",
                            "primary": {"windowDurationMins": primary, "usedPercent": 20},
                            "secondary": {"windowDurationMins": secondary, "usedPercent": 40},
                        }
                    }
                }
                selected = ACCOUNT.select_account_usage(result)
                self.assertEqual(selected["five_hour"]["window_minutes"], 300)
                self.assertEqual(selected["weekly"]["window_minutes"], 10080)

    def test_windows_are_selected_independently(self):
        cases = (
            ({"primary": {"windowDurationMins": 300, "usedPercent": 20}}, {"five_hour"}),
            ({"primary": {"windowDurationMins": 10080, "usedPercent": 20}}, {"weekly"}),
        )
        for snapshot, expected in cases:
            snapshot["limitId"] = "codex"
            selected = ACCOUNT.select_account_usage({"rateLimitsByLimitId": {"codex": snapshot}})
            self.assertEqual(set(selected) & {"five_hour", "weekly"}, expected)
        with self.assertRaises(ACCOUNT.AppServerError):
            ACCOUNT.select_account_usage(
                {"rateLimitsByLimitId": {"codex": {"limitId": "codex"}}}
            )

    def test_duration_boundaries_and_closest_candidate(self):
        snapshot = {
            "primary": {"windowDurationMins": 270, "usedPercent": 10},
            "secondary": {"window_duration_mins": 295, "used_percent": 20},
        }
        selected = ACCOUNT.codex_windows(snapshot)
        self.assertEqual(selected["five_hour"]["window_minutes"], 295)
        for minutes in (269, 331, 8639, 11521):
            with self.subTest(minutes=minutes):
                self.assertIsNone(
                    ACCOUNT.window_for_duration(
                        {"primary": {"windowDurationMins": minutes, "usedPercent": 1}},
                        ACCOUNT.FIVE_HOUR_MINUTES if minutes < 1000 else ACCOUNT.SEVEN_DAY_MINUTES,
                        ACCOUNT.FIVE_HOUR_TOLERANCE_MINUTES if minutes < 1000 else ACCOUNT.SEVEN_DAY_TOLERANCE_MINUTES,
                    )
                )
        self.assertIsNotNone(ACCOUNT.window_for_duration(
            {"primary": {"windowDurationMins": 330, "usedPercent": 1}}, 300, 30
        ))
        self.assertIsNotNone(ACCOUNT.window_for_duration(
            {"primary": {"windowDurationMins": 8640, "usedPercent": 1}}, 10080, 1440
        ))

    def test_invalid_numbers_are_rejected_without_losing_other_period(self):
        invalid_values = (True, -1, 101, float("nan"), float("inf"))
        for invalid in invalid_values:
            with self.subTest(invalid=invalid):
                selected = ACCOUNT.codex_windows({
                    "primary": {"windowDurationMins": 300, "usedPercent": invalid},
                    "secondary": {"windowDurationMins": 10080, "usedPercent": 25},
                })
                self.assertNotIn("five_hour", selected)
                self.assertIn("weekly", selected)

    def test_invalid_reset_is_omitted_but_usage_is_retained(self):
        for invalid in (True, -1, float("nan"), float("inf"), "secret"):
            with self.subTest(invalid=invalid):
                selected = ACCOUNT.codex_windows({
                    "primary": {"windowDurationMins": 300, "usedPercent": 25, "resetsAt": invalid}
                })
                self.assertEqual(selected["five_hour"]["remaining_percent"], 75)
                self.assertIsNone(selected["five_hour"]["resets_at"])

    def test_log_symlink_is_not_followed(self):
        with tempfile.TemporaryDirectory() as directory:
            parent = Path(directory)
            target = parent / "target"
            target.write_text("unchanged", encoding="utf-8")
            link = parent / "log"
            link.symlink_to(target)
            before_mode = target.stat().st_mode
            with mock.patch.object(ACCOUNT, "LOG", link):
                ACCOUNT.safe_log(RuntimeError())
            self.assertEqual(target.read_text(encoding="utf-8"), "unchanged")
            self.assertEqual(target.stat().st_mode, before_mode)

    def test_invalid_timeout_has_no_traceback_or_value(self):
        with tempfile.TemporaryDirectory() as directory:
            env = os.environ.copy()
            env.update({"HOME": directory, "RUNCAT_APP_SERVER_TIMEOUT": "SECRET_VALUE"})
            completed = subprocess.run(
                [sys.executable, str(ACCOUNT_PATH)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
                timeout=2,
                check=False,
            )
            self.assertNotEqual(completed.returncode, 0)
            self.assertNotIn("SECRET_VALUE", completed.stderr)
            self.assertNotIn("Traceback", completed.stderr)

    def test_non_finite_and_out_of_range_timeouts_are_rejected(self):
        for raw in ("nan", "inf", "-1", "0", "1e999"):
            with self.subTest(raw=raw):
                with self.assertRaises(ACCOUNT.ConfigurationError):
                    ACCOUNT.parse_timeout(raw)


class HookTests(unittest.TestCase):
    def make_helper(self, directory, payload=None, delay=0.0, spawn_child=False):
        path = Path(directory) / f"helper-{time.time_ns()}.py"
        if spawn_child:
            lines = [
                "import os, subprocess, sys, time",
                "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])",
                "with open(os.environ['CHILD_PID_FILE'], 'w', encoding='ascii') as output:",
                "    output.write(str(child.pid))",
                "time.sleep(30)",
            ]
        elif payload is None:
            lines = ["import time", f"time.sleep({delay!r})", "raise SystemExit(1)"]
        else:
            encoded = json.dumps(payload, separators=(",", ":"))
            lines = ["import time", f"time.sleep({delay!r})", f"print({encoded!r})"]
        return write_script(path, lines)

    def hook_env(self, out, helper, extra=None):
        env = os.environ.copy()
        env.update(
            {
                "PYTHONDONTWRITEBYTECODE": "1",
                "RUNCAT_OUT_FILE": str(out),
                "RUNCAT_ACCOUNT_USAGE_HELPER": str(helper),
                "RUNCAT_HOOK_DEADLINE": "2.0",
                "RUNCAT_APP_SERVER_TIMEOUT": "1.2",
                "RUNCAT_CONFIG_FILE": str(Path(out).parent / "config.json"),
            }
        )
        if extra:
            env.update(extra)
        return env

    def run_hook(self, directory, helper, hook_input, out=None, extra_env=None):
        out = Path(out or (Path(directory) / "out.json"))
        started = time.monotonic()
        completed = subprocess.run(
            [sys.executable, str(HOOK_PATH)],
            input=json.dumps(hook_input),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=self.hook_env(out, helper, extra_env),
            timeout=6,
            check=False,
        )
        return completed, time.monotonic() - started, out

    def run_hook_async(self, out, helper):
        return subprocess.Popen(
            [sys.executable, str(HOOK_PATH)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=self.hook_env(out, helper),
        )

    def test_huge_transcript_uses_complete_tail_event(self):
        with tempfile.TemporaryDirectory() as directory:
            transcript = Path(directory) / "transcript.jsonl"
            token = {
                "payload": {
                    "type": "token_count",
                    "info": {
                        "last_token_usage": {"total_tokens": 100},
                        "model_context_window": 1000,
                    },
                    "rate_limits": {
                        "secondary": {"window_minutes": 10080, "used_percent": 30}
                    },
                }
            }
            transcript.write_bytes(
                b"x" * (HOOK.MAX_TRANSCRIPT_BYTES + 200)
                + b"\n"
                + json.dumps(token).encode("utf-8")
                + b"\n"
            )
            helper = self.make_helper(directory)
            completed, elapsed, out = self.run_hook(
                directory,
                helper,
                {"model": "gpt-test", "transcript_path": str(transcript)},
            )
            self.assertEqual(completed.stdout, "{}\n")
            self.assertLess(elapsed, 5)
            snapshot = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(snapshot["dataQuality"], "transcript-fallback")
            self.assertEqual(snapshot["producer"], HOOK.PRODUCER)

    def test_card_labels_resets_and_normalized_values(self):
        usage = usage_payload(observed_at=2000, remaining=46, five_hour_remaining=82)
        metrics = HOOK.account_rate_limit_metrics(usage)
        by_title = {metric["title"]: metric for metric in metrics}
        self.assertEqual(by_title["5h Remaining"]["formattedValue"], "82%")
        self.assertEqual(by_title["5h Remaining"]["normalizedValue"], 0.82)
        self.assertEqual(by_title["7d Remaining"]["formattedValue"], "46%")
        self.assertEqual(by_title["7d Remaining"]["normalizedValue"], 0.46)
        self.assertIn("5h Reset", by_title)
        self.assertIn("7d Reset", by_title)
        context = HOOK.context_metric({
            "info": {"last_token_usage": {"total_tokens": 540}, "model_context_window": 1000}
        })
        self.assertEqual(context["title"], "Context Used")
        self.assertEqual(context["normalizedValue"], 0.54)

    def test_reset_times_follow_system_timezone_and_dst(self):
        original_tz = os.environ.get("TZ")

        def rendered_reset(timestamp, timezone_value):
            os.environ["TZ"] = timezone_value
            time.tzset()
            usage = usage_payload()
            usage["five_hour"]["resets_at"] = timestamp
            metrics = HOOK.account_rate_limit_metrics(usage)
            by_title = {metric["title"]: metric for metric in metrics}
            return by_title["5h Reset"]["formattedValue"]

        try:
            utc_value = rendered_reset(1_900_000_000, "UTC0")
            winter_value = rendered_reset(
                1_893_456_000,
                "PST8PDT,M3.2.0,M11.1.0",
            )
            summer_value = rendered_reset(
                1_900_000_000,
                "PST8PDT,M3.2.0,M11.1.0",
            )

            self.assertTrue(utc_value.endswith(" UTC"), utc_value)
            self.assertTrue(winter_value.endswith(" PST"), winter_value)
            self.assertTrue(summer_value.endswith(" PDT"), summer_value)
            self.assertNotEqual(utc_value, summer_value)
        finally:
            if original_tz is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = original_tz
            time.tzset()

    def test_missing_window_or_reset_omits_only_that_row(self):
        usage = usage_payload()
        usage.pop("five_hour")
        usage["weekly"]["resets_at"] = None
        titles = [metric["title"] for metric in HOOK.account_rate_limit_metrics(usage)]
        self.assertNotIn("5h Remaining", titles)
        self.assertNotIn("5h Reset", titles)
        self.assertIn("7d Remaining", titles)
        self.assertNotIn("7d Reset", titles)
        self.assertIn("Source", titles)

    def test_settings_filter_rows_and_select_metrics_bar(self):
        full = HOOK.build_candidate(
            {"model": "gpt-test"},
            {"info": {"last_token_usage": {"total_tokens": 540}, "model_context_window": 1000}},
            usage_payload(observed_at=2000, remaining=46, five_hour_remaining=82),
            1000,
        )
        cases = (
            ("context", "Ctx 54%"),
            ("five_hour", "5h 82%"),
            ("weekly", "7d 46%"),
        )
        for selected, expected in cases:
            with self.subTest(selected=selected):
                rendered = HOOK.apply_settings_to_snapshot(full, {
                    "metricsBar": selected,
                    "showFiveHour": True,
                    "showWeekly": True,
                    "showResetTimes": True,
                })
                self.assertEqual(rendered["metricsBarValue"], expected)

        rendered = HOOK.apply_settings_to_snapshot(full, {
            "metricsBar": "five_hour",
            "showFiveHour": False,
            "showWeekly": True,
            "showResetTimes": False,
        })
        titles = {metric["title"] for metric in rendered["metrics"]}
        self.assertFalse({"5h Remaining", "5h Reset", "7d Reset"} & titles)
        self.assertIn("7d Remaining", titles)
        self.assertEqual(rendered["metricsBarValue"], "Ctx 54%")

    def test_metrics_bar_unavailable_keeps_selected_identity(self):
        metrics = [
            {"title": "Context Used", "formattedValue": "54%", "normalizedValue": 0.54},
            {"title": "5h Remaining", "formattedValue": "82%", "normalizedValue": 0.82},
            {"title": "7d Remaining", "formattedValue": "46%", "normalizedValue": 0.46},
        ]
        for selected, title, expected in (
            ("context", "Context Used", "Ctx N/A"),
            ("five_hour", "5h Remaining", "5h N/A"),
            ("weekly", "7d Remaining", "7d N/A"),
        ):
            settings = {
                "metricsBar": selected,
                "showFiveHour": True,
                "showWeekly": True,
                "showResetTimes": True,
            }
            unavailable = [metric for metric in metrics if metric["title"] != title]
            rendered = HOOK.apply_settings_to_snapshot({"metrics": unavailable}, settings)
            with self.subTest(selected=selected):
                self.assertEqual(rendered["metricsBarValue"], expected)

        five_hour_settings = {
            "metricsBar": "five_hour", "showFiveHour": True,
            "showWeekly": True, "showResetTimes": True,
        }
        unavailable = HOOK.apply_settings_to_snapshot(
            {"metrics": [metrics[0], metrics[2]]}, five_hour_settings
        )
        recovered = HOOK.apply_settings_to_snapshot(
            {"metrics": metrics}, five_hour_settings
        )
        self.assertEqual(unavailable["metricsBarValue"], "5h N/A")
        self.assertEqual(recovered["metricsBarValue"], "5h 82%")

        weekly_settings = dict(five_hour_settings, metricsBar="weekly")
        unavailable = HOOK.apply_settings_to_snapshot(
            {"metrics": [metrics[0], metrics[1]]}, weekly_settings
        )
        recovered = HOOK.apply_settings_to_snapshot(
            {"metrics": metrics}, weekly_settings
        )
        self.assertEqual(unavailable["metricsBarValue"], "7d N/A")
        self.assertEqual(recovered["metricsBarValue"], "7d 46%")

    def test_metrics_bar_malformed_selected_value_is_na(self):
        settings = {
            "metricsBar": "five_hour", "showFiveHour": True,
            "showWeekly": True, "showResetTimes": True,
        }
        for metric in (
            {"title": "5h Remaining", "formattedValue": "---", "normalizedValue": 0.82},
            {"title": "5h Remaining", "formattedValue": "82%", "normalizedValue": float("nan")},
            {"title": "5h Remaining", "formattedValue": "182%", "normalizedValue": 1.82},
            {"title": "5h Remaining", "formattedValue": "82%", "normalizedValue": 0.12},
        ):
            with self.subTest(metric=metric):
                rendered = HOOK.apply_settings_to_snapshot({"metrics": [metric]}, settings)
                self.assertEqual(rendered["metricsBarValue"], "5h N/A")

    def test_fifo_transcript_does_not_block(self):
        with tempfile.TemporaryDirectory() as directory:
            fifo = Path(directory) / "transcript.fifo"
            os.mkfifo(fifo)
            helper = self.make_helper(directory)
            completed, elapsed, out = self.run_hook(
                directory, helper, {"transcript_path": str(fifo)}
            )
            self.assertEqual(completed.stdout, "{}\n")
            self.assertLess(elapsed, 5)
            self.assertEqual(json.loads(out.read_text())["dataQuality"], "no-data")

    def test_no_transcript_and_helper_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            helper = self.make_helper(directory)
            completed, elapsed, out = self.run_hook(directory, helper, {})
            self.assertEqual(completed.stdout, "{}\n")
            self.assertLess(elapsed, 5)
            self.assertEqual(json.loads(out.read_text())["dataQuality"], "no-data")

    def test_missing_helper_is_safe(self):
        with tempfile.TemporaryDirectory() as directory:
            helper = Path(directory) / "missing-helper.py"
            completed, elapsed, out = self.run_hook(directory, helper, {})
            self.assertEqual(completed.stdout, "{}\n")
            self.assertLess(elapsed, 5)
            self.assertEqual(json.loads(out.read_text())["dataQuality"], "no-data")

    def test_outer_timeout_kills_helper_group_and_child(self):
        with tempfile.TemporaryDirectory() as directory:
            pid_file = Path(directory) / "child.pid"
            helper = self.make_helper(directory, spawn_child=True)
            completed, elapsed, _ = self.run_hook(
                directory,
                helper,
                {},
                extra_env={"RUNCAT_HOOK_DEADLINE": "1.0", "CHILD_PID_FILE": str(pid_file)},
            )
            self.assertEqual(completed.stdout, "{}\n")
            self.assertLess(elapsed, 5)
            pid = int(pid_file.read_text())
            for _ in range(100):
                if not process_exists(pid):
                    break
                time.sleep(0.01)
            self.assertFalse(process_exists(pid))

    def test_fallback_cannot_overwrite_app_server(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "out.json"
            app_helper = self.make_helper(
                directory, usage_payload(observed_at=time.time() + 10), delay=0.05
            )
            fallback_helper = self.make_helper(directory, delay=0.2)
            fallback = self.run_hook_async(out, fallback_helper)
            app = self.run_hook_async(out, app_helper)
            app.communicate("{}", timeout=5)
            fallback.communicate("{}", timeout=5)
            snapshot = json.loads(out.read_text())
            self.assertEqual(snapshot["dataQuality"], "app-server")

    def test_older_app_result_cannot_overwrite_newer(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "out.json"
            old_helper = self.make_helper(
                directory, usage_payload(observed_at=1000, remaining=10), delay=0.2
            )
            new_helper = self.make_helper(
                directory, usage_payload(observed_at=2000, remaining=90), delay=0.05
            )
            old_process = self.run_hook_async(out, old_helper)
            new_process = self.run_hook_async(out, new_helper)
            new_process.communicate("{}", timeout=5)
            old_process.communicate("{}", timeout=5)
            snapshot = json.loads(out.read_text())
            self.assertEqual(snapshot["observedAt"], 2000)
            metric = next(item for item in snapshot["metrics"] if item["title"] == "7d Remaining")
            self.assertEqual(metric["formattedValue"], "90%")

    def test_foreign_json_is_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "foreign.json"
            original = b'{"title":"Other","ok":true}\n'
            out.write_bytes(original)
            helper = self.make_helper(directory, usage_payload(observed_at=time.time()))
            completed, _, _ = self.run_hook(directory, helper, {}, out=out)
            self.assertEqual(completed.stdout, "{}\n")
            self.assertEqual(out.read_bytes(), original)

    def test_lock_wait_respects_deadline(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "out.json"
            lock_path = Path(str(out) + ".lock")
            lock_fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
            HOOK.fcntl.flock(lock_fd, HOOK.fcntl.LOCK_EX | HOOK.fcntl.LOCK_NB)
            candidate = {
                "title": "Codex",
                "symbol": "camera.aperture",
                "producer": HOOK.PRODUCER,
                "producerVersion": HOOK.PRODUCER_VERSION,
                "dataQuality": "no-data",
                "observedAt": time.time(),
                "metrics": [],
                "lastUpdatedDate": "2026-01-01T00:00:00Z",
            }
            try:
                with self.assertRaises(HOOK.DeadlineExceeded):
                    HOOK.commit_candidate(candidate, out, time.monotonic() + 0.1)
            finally:
                HOOK.fcntl.flock(lock_fd, HOOK.fcntl.LOCK_UN)
                os.close(lock_fd)
            self.assertFalse(out.exists())

    def test_legacy_snapshot_migrates_only_with_newer_equal_quality(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "legacy.json"
            legacy = {
                "title": "Codex",
                "symbol": "camera.aperture",
                "metrics": [
                    {"title": "Model", "formattedValue": "gpt-old"},
                    {"title": "7d", "formattedValue": "10%"},
                    {"title": "Source", "formattedValue": "app-server"},
                ],
                "lastUpdatedDate": "2020-01-01T00:00:00Z",
            }
            out.write_text(json.dumps(legacy), encoding="utf-8")
            helper = self.make_helper(
                directory, usage_payload(observed_at=2000000000, remaining=90)
            )
            completed, _, _ = self.run_hook(directory, helper, {}, out=out)
            self.assertEqual(completed.stdout, "{}\n")
            snapshot = json.loads(out.read_text())
            self.assertEqual(snapshot["producer"], HOOK.PRODUCER)
            self.assertEqual(snapshot["producerVersion"], HOOK.PRODUCER_VERSION)

    def test_large_timeout_is_clamped_and_bad_values_are_safe(self):
        with mock.patch.dict(
            os.environ,
            {"RUNCAT_HOOK_DEADLINE": "999", "RUNCAT_APP_SERVER_TIMEOUT": "999"},
        ):
            hook_budget, account_timeout, _, _, _ = HOOK.runtime_config()
        self.assertEqual(hook_budget, HOOK.MAX_HOOK_BUDGET_SECONDS)
        self.assertEqual(account_timeout, HOOK.MAX_ACCOUNT_TIMEOUT_SECONDS)
        for raw in ("nan", "inf", "-1", "0", "1e999"):
            with self.subTest(raw=raw):
                with mock.patch.dict(os.environ, {"RUNCAT_APP_SERVER_TIMEOUT": raw}):
                    with self.assertRaises(HOOK.ConfigurationError):
                        HOOK.runtime_config()

    def test_invalid_timeout_does_not_leak_value(self):
        with tempfile.TemporaryDirectory() as directory:
            secret = "SECRET_TIMEOUT_VALUE"
            helper = self.make_helper(directory)
            completed, _, _ = self.run_hook(
                directory,
                helper,
                {},
                extra_env={"RUNCAT_APP_SERVER_TIMEOUT": secret},
            )
            self.assertEqual(completed.stdout, "{}\n")
            self.assertNotIn(secret, completed.stderr)
            self.assertNotIn("Traceback", completed.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)

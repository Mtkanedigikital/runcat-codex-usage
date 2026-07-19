#!/usr/bin/env python3
"""Structural and bilingual consistency checks for README.md."""

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()


def fenced_blocks(text, language):
    pattern = re.compile(r"^```" + re.escape(language) + r"\n(.*?)^```$", re.MULTILINE | re.DOTALL)
    return [match.group(1) for match in pattern.finditer(text)]


def gfm_slug(heading):
    slug = heading.strip().lower()
    slug = re.sub(r"[^\w\- ]", "", slug, flags=re.UNICODE)
    return slug.replace(" ", "-")


class ReadmeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.english_start = README.index("# English\n")
        cls.japanese_start = README.index("# 日本語\n")
        cls.english = README[cls.english_start:cls.japanese_start]
        cls.japanese = README[cls.japanese_start:]

    def test_release_version_and_tested_environment_are_bilingual(self):
        self.assertRegex(VERSION, r"^\d+\.\d+\.\d+$")

        common = (
            "MacBook Pro",
            "Apple M3 Pro",
            "18 GB",
            "arm64",
            "macOS Tahoe 26.5.2",
            "Codex CLI",
            "0.144.5",
            "RunCat Neo",
            "1.0 (1.0.3)",
            VERSION,
        )
        for item in common:
            with self.subTest(item=item):
                self.assertIn(item, self.english)
                self.assertIn(item, self.japanese)

        self.assertIn("## Tested Environment", self.english)
        self.assertIn("## 動作確認環境", self.japanese)
        self.assertIn("not a pinned requirement", self.english)
        self.assertIn("固定要件ではなく", self.japanese)
        self.assertIn("macOS system timezone", self.english)
        self.assertIn("macOSシステムタイムゾーン", self.japanese)
        self.assertIn("output JSON compatibility generation", self.english)
        self.assertIn("出力JSONの互換性世代", self.japanese)

    def test_english_is_first_and_navigation_order_is_fixed(self):
        self.assertLess(self.english_start, self.japanese_start)
        self.assertTrue(README.startswith(
            "# RunCat Codex Usage\n\nEnglish | [日本語](#日本語)\n\n# English\n"
        ))
        self.assertIn("[English](#english) | 日本語", self.japanese[:80])

    def test_gfm_language_anchors_exist(self):
        headings = re.findall(r"^# (.+)$", README, re.MULTILINE)
        slugs = {gfm_slug(heading) for heading in headings}
        self.assertIn("english", slugs)
        self.assertIn("日本語", slugs)
        self.assertIn("(#english)", README)
        self.assertIn("(#日本語)", README)

    def test_heading_and_code_block_structure_matches(self):
        english_h2 = re.findall(r"^## ", self.english, re.MULTILINE)
        japanese_h2 = re.findall(r"^## ", self.japanese, re.MULTILINE)
        english_h3 = re.findall(r"^### ", self.english, re.MULTILINE)
        japanese_h3 = re.findall(r"^### ", self.japanese, re.MULTILINE)
        self.assertEqual(len(english_h2), len(japanese_h2))
        self.assertEqual(len(english_h3), len(japanese_h3))
        for language in ("sh", "json", "text"):
            self.assertEqual(
                fenced_blocks(self.english, language),
                fenced_blocks(self.japanese, language),
                language,
            )

    def test_required_specification_is_present_in_both_languages(self):
        required = (
            '"metricsBar": "context"',
            '"showFiveHour": true',
            '"showWeekly": true',
            '"showResetTimes": true',
            '"producerVersion": 2',
            "5h Remaining",
            "7d Remaining",
            "Ctx 54%",
            "5h 82%",
            "7d 46%",
            "Ctx N/A",
            "5h N/A",
            "7d N/A",
            "StartInterval=600",
            "com.mtkanedigikital.runcat-codex-usage",
            "--purge-data",
            "Settings → Metrics → Custom Metrics",
            "Add Custom Metrics Source",
            "unofficial extended integration",
            "`actions`",
            "`button`",
            "`url`",
        )
        for item in required:
            with self.subTest(item=item):
                self.assertIn(item, self.english)
                self.assertIn(item, self.japanese)
        self.assertNotIn("Add JSON Source", README)

    def test_settings_ui_is_documented_in_both_languages(self):
        common = (
            "./scripts/configure.sh",
            "$HOME/.codex/runcat-configure",
            "Edit Settings",
            "Reset to Defaults",
            "Refresh Now",
            "Open RunCat JSON",
            "Cancel",
            "Context",
            "5h Remaining",
            "7d Remaining",
            "Visible Metrics",
            "Show 5h metrics",
            "Show 7d metrics",
            "Show reset times",
            "Settings applied and refresh completed.",
            "Settings were saved, but refresh failed. The existing RunCat JSON was preserved.",
            "Defaults restored and refresh completed.",
            "Refresh completed.",
            "RunCat JSON opened.",
            "./scripts/verify.sh",
            "./scripts/verify-launchd.sh",
        )
        for item in common:
            with self.subTest(item=item):
                self.assertIn(item, self.english)
                self.assertIn(item, self.japanese)

        english_headings = (
            "## Settings UI",
            "### How to Open the Settings UI",
            "### Available Actions",
            "### Editing Settings",
            "### Unavailable Metrics Bar Data",
            "### Manual Verification",
            "### RunCat Neo-owned Footer Localization",
            "### Future In-Card Settings Button",
        )
        japanese_headings = (
            "## 設定UI",
            "### 設定UIの起動方法",
            "### 利用できる操作",
            "### 設定変更の流れ",
            "### Metrics Barデータを取得できない場合",
            "### 手動確認",
            "### RunCat Neo本体が所有するフッター表示",
            "### 将来のカード内設定ボタン",
        )
        for heading in english_headings:
            self.assertIn(heading, self.english)
        for heading in japanese_headings:
            self.assertIn(heading, self.japanese)

    def test_checkbox_workflow_and_visible_metrics_choices_are_bilingual(self):
        common = (
            "Visible Metrics",
            "Metrics Bar",
            "Show 5h metrics",
            "Show 7d metrics",
            "Show reset times",
            "Command-click",
            "Context",
            "5h Remaining",
            "7d Remaining",
            "`weekly`",
            "Ctx",
            "5h",
            "7d",
        )
        for item in common:
            with self.subTest(item=item):
                self.assertIn(item, self.english)
                self.assertIn(item, self.japanese)

        self.assertIn("Visible Metrics uses native checkboxes", self.english)
        self.assertIn("multiple metric groups", self.english)
        self.assertIn("opens Visible Metrics directly and then shows Metrics Bar", self.english)
        self.assertIn("`Context` is always listed", self.english)
        self.assertIn("listed only when their metric groups are visible", self.english)
        self.assertIn("internal configuration value `weekly` is retained", self.english)
        self.assertIn("unavailable and remains selectable", self.english)
        self.assertIn("unavailable in latest refresh", self.english)
        self.assertIn("availability unknown until refresh", self.english)

        self.assertIn("Visible Metricsはネイティブのチェックボックス", self.japanese)
        self.assertIn("複数のmetric group", self.japanese)
        self.assertIn("Visible Metricsが直接開き、その後にMetrics Bar", self.japanese)
        self.assertIn("`Context`は常に候補", self.japanese)
        self.assertIn("対応metric groupが表示中の場合だけ候補", self.japanese)
        self.assertIn("内部設定値`weekly`は後方互換", self.japanese)
        self.assertIn("unavailableとして", self.japanese)
        self.assertIn("unavailable in latest refresh", self.japanese)
        self.assertIn("availability unknown until refresh", self.japanese)

        forbidden = (
            "Show weekly window",
            "weekly window",
            "Weekly Remaining",
            "Weekly Reset",
            "Command-click is required",
            "Command-clickが必要",
            "hidden metrics may be selected",
            "非表示metricも選択可能",
        )
        for phrase in forbidden:
            self.assertNotIn(phrase, README)

    def test_native_main_buttons_and_three_state_availability_are_bilingual(self):
        common = (
            "native button",
            "available",
            "unavailable",
            "unknown",
            "availability unknown until refresh",
            "1,260",
            "stale",
        )
        for item in common:
            with self.subTest(item=item):
                self.assertIn(item, self.english)
                self.assertIn(item, self.japanese)

        self.assertIn("each action starts with one click", self.english)
        self.assertIn("opening screen has no selection list and no `Continue` button", self.english)
        self.assertIn("Click the native `Edit Settings` button once", self.english)
        self.assertIn("Unknown does not mean unavailable", self.english)
        self.assertIn("Apply runs a refresh to determine the actual state", self.english)
        self.assertIn("sleep", self.english)

        self.assertIn("各操作は1クリックで始まり", self.japanese)
        self.assertIn("起動画面に選択リストや`Continue`ボタンはありません", self.japanese)
        self.assertIn("native `Edit Settings`ボタンを1回クリック", self.japanese)
        self.assertIn("unknownはunavailableを意味せず", self.japanese)
        self.assertIn("Apply後のrefreshで実際の状態を判定", self.japanese)
        self.assertIn("スリープ", self.japanese)

        forbidden = (
            "unavailable in current snapshot",
            "起動画面で`Continue`",
            "opening screen and then select `Continue`",
        )
        for phrase in forbidden:
            self.assertNotIn(phrase, README)

    def test_unavailable_metrics_bar_data_is_bilingual(self):
        common = (
            "Ctx N/A",
            "5h N/A",
            "7d N/A",
            '"metricsBar": "five_hour"',
            '"showFiveHour": true',
            "5h Remaining — unavailable in latest refresh",
            "7d Remaining — availability unknown until refresh",
            "Show 7d metrics",
            "Visible Metrics",
            "Metrics Bar",
            "Apply",
        )
        for item in common:
            with self.subTest(item=item):
                self.assertIn(item, self.english)
                self.assertIn(item, self.japanese)

        self.assertIn("never switches to another metric", self.english)
        self.assertIn("automatically returns to `5h xx%`", self.english)
        self.assertIn("Visibility, pre-Apply availability, and runtime availability are separate", self.english)
        self.assertIn("inconsistent stored selection is safely normalized to Context", self.english)
        self.assertIn("Unavailable 5h or 7d rows are still omitted", self.english)

        self.assertIn("別metricへ切り替えません", self.japanese)
        self.assertIn("`5h xx%`へ自動的に戻ります", self.japanese)
        self.assertIn("非表示、Apply前availability、runtime unavailableは別", self.japanese)
        self.assertIn("矛盾選択は安全にContextへ正規化", self.japanese)
        self.assertIn("カード上で捏造せず、引き続き省略", self.japanese)

        forbidden = (
            "5h ---",
            "7d ---",
            "confirm fallback to Context",
            "Contextなど表示中かつ利用可能な値へのfallback",
            "1. selected value\n2. Context",
            "1. 選択した値\n2. Context",
        )
        for phrase in forbidden:
            self.assertNotIn(phrase, README)

    def test_footer_localization_ownership_is_explicit(self):
        for section in (self.english, self.japanese):
            self.assertIn("Last updated", section)
            self.assertIn("最終更新日", section)
            self.assertIn("RunCat Neo", section)
        self.assertIn("rendered and localized by RunCat Neo itself", self.english)
        self.assertIn("cannot be controlled by this JSON producer", self.english)
        self.assertIn("expected behavior", self.english)
        self.assertIn("RunCat Neo本体が描画・localize", self.japanese)
        self.assertIn("本JSON producerから制御できません", self.japanese)
        self.assertIn("正常動作", self.japanese)

    def test_future_in_card_action_is_clearly_not_implemented(self):
        for section in (self.english, self.japanese):
            self.assertIn("runcat-codex-usage://settings", section)
            self.assertIn("allowlisted", section)
            self.assertIn("`actions`", section)
            self.assertIn("`settingsURL`", section)
        self.assertIn("gear button is not implemented", self.english)
        self.assertIn("arbitrary shell command", self.english)
        self.assertIn("backward-compatible", self.english)
        self.assertIn("existing JSON without an action would continue to work", self.english)
        self.assertIn("requires a future RunCat Neo change", self.english)
        self.assertIn("gear button（歯車ボタン）は未実装", self.japanese)
        self.assertIn("任意shell command", self.japanese)
        self.assertIn("後方互換", self.japanese)
        self.assertIn("actionなしの既存JSONは従来どおり動作", self.japanese)
        self.assertIn("RunCat Neo側変更", self.japanese)

        forbidden_claims = (
            "in-card settings button is available",
            "gear button is already implemented",
            "custom URL scheme is currently installed",
            "`actions` field is supported",
            "RunCat Neo executes shell commands",
            "`command` fieldを推奨",
        )
        for claim in forbidden_claims:
            self.assertNotIn(claim, README)

    def test_language_key_is_not_added_to_json(self):
        for block in fenced_blocks(README, "json"):
            self.assertNotIn('"language"', block)

    def test_local_links_and_english_only_public_documents(self):
        links = re.findall(r"\[[^]]+\]\(([^)]+)\)", README)
        for target in links:
            if target.startswith(("#", "https://")):
                continue
            self.assertTrue((ROOT / target).is_file(), target)
        self.assertIn("(CONTRIBUTING.md)", self.english)
        self.assertIn("(CONTRIBUTING.md)", self.japanese)
        self.assertIn("(SECURITY.md)", self.english)
        self.assertIn("(SECURITY.md)", self.japanese)
        self.assertNotIn("CONTRIBUTING.ja.md", README)
        self.assertNotIn("SECURITY.ja.md", README)

    def test_all_fences_are_balanced(self):
        self.assertEqual(README.count("```" ) % 2, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)

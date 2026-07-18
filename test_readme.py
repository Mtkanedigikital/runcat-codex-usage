#!/usr/bin/env python3
"""Structural and bilingual consistency checks for README.md."""

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent
README = (ROOT / "README.md").read_text(encoding="utf-8")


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
            "Show 5-hour window",
            "Show weekly window",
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
            "### Fallback Behavior",
            "### Manual Verification",
            "### RunCat Neo-owned Footer Localization",
            "### Future In-Card Settings Button",
        )
        japanese_headings = (
            "## 設定UI",
            "### 設定UIの起動方法",
            "### 利用できる操作",
            "### 設定変更の流れ",
            "### フォールバック動作",
            "### 手動確認",
            "### RunCat Neo本体が所有するフッター表示",
            "### 将来のカード内設定ボタン",
        )
        for heading in english_headings:
            self.assertIn(heading, self.english)
        for heading in japanese_headings:
            self.assertIn(heading, self.japanese)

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

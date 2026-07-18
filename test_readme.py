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

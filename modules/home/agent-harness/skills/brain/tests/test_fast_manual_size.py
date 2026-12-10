"""The manual's size budget: AGENTS.md is loaded in full every session, and
Antigravity truncates long rules files."""

from __future__ import annotations

import unittest

from fixture import TEMPLATES

AGENTS_MAX = 22_000
RULES_MAX = 9_000


class ManualSize(unittest.TestCase):
    def test_agents_md(self):
        size = (TEMPLATES / "AGENTS.md").stat().st_size
        self.assertLessEqual(size, AGENTS_MAX, f"templates/AGENTS.md is {size} bytes")

    def test_rules_files(self):
        rules = sorted((TEMPLATES / ".agents" / "rules").glob("*.md"))
        self.assertTrue(rules, "no rules files found")
        for path in rules:
            with self.subTest(rule=path.name):
                size = path.stat().st_size
                self.assertLessEqual(size, RULES_MAX, f"{path.name} is {size} bytes")


if __name__ == "__main__":
    unittest.main()

"""Fast tier: remedies and refusals name a `brain` command or the resolved
store, never a fixed `~/brain` (design v21 §3.3, lab 5): a session working in
another store must not be sent to the default one. No string constant in
brain.py (docstrings and help texts included) names it; the default store is
built from the home directory (`default_store()`), never written as a path."""

from __future__ import annotations

import ast
import os
import unittest
from unittest import mock

from fixture import BRAIN_PY, parsed
from workload import WorkloadCase

# (line, reason) of a literal that may name it. Empty: keep it that way.
ALLOWED: dict = {}


class NoFixedStore(unittest.TestCase):
    def test_no_string_literal_names_the_default_store(self):
        hits = [(n.lineno, n.value[:80]) for n in ast.walk(parsed(BRAIN_PY))
                if isinstance(n, ast.Constant) and isinstance(n.value, str)
                and "~/brain" in n.value and n.lineno not in ALLOWED]
        self.assertEqual(hits, [])


class RemediesNameTheStore(WorkloadCase):
    def test_a_remedy_quotes_the_resolved_store(self):
        spaced = self.sb.root / "my store"
        spaced.mkdir()
        b = self.module()
        with mock.patch.dict(os.environ, {"BRAIN_DIR": str(spaced)}):
            self.assertEqual(b._store_arg(), f"'{spaced.resolve()}'")

    def test_the_where_hook_points_at_the_stores_own_rules(self):
        elsewhere = self.sb.root / "elsewhere"
        elsewhere.mkdir()
        code, out, _ = self.inproc("where", "--hook", "--dir", elsewhere)
        self.assertEqual(code, 0)
        self.assertIn(f"follow {self.store.resolve()}/.agents/rules/file-a-session.md", out)


if __name__ == "__main__":
    unittest.main()

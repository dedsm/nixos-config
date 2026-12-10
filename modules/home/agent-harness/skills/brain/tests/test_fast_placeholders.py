"""Placeholders only: nothing that ships or that the tests carry names a real
person, employer, page or user-specific number.

Two lists. BRAIN_DENY_WORDS (comma- or newline-separated, from the environment
at test time, unset in the Nix check) holds the user's real names, so the list
itself never enters the repository; without it that half is skipped with a
notice. The fixed list of generic leaks is always checked.

Both lists cover brain.py, the tests, docs/brain-skill.md (when the repo is
there, i.e. not in the Nix build, which copies the skill directory only),
SKILL.md and the templates. The deny-word scan is split in two: code, docs and
fixtures must be clean now; SKILL.md and the templates (the manual) are only
rewritten in v20's manual package (WP10), so `test_deny_words_manual` is
expected red with BRAIN_DENY_WORDS set until then.
"""

from __future__ import annotations

import os
import re
import sys
import unittest

from fixture import BRAIN_PY, HERE, SKILL, TEMPLATES

DOC = SKILL.parents[3] / "docs" / "brain-skill.md"

# Spelled in pieces so this file does not trip its own scan.
FIXED = ["Yubi" + "Key", "day" + "-30", "day" + " 30"]


def _code_docs_fixtures() -> list:
    files = [BRAIN_PY] + ([DOC] if DOC.is_file() else [])
    files += [p for p in HERE.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    return sorted(files)


def _manual() -> list:
    return sorted([SKILL / "SKILL.md"] + [p for p in TEMPLATES.rglob("*") if p.is_file()])


def _label(path) -> str:
    for base in (SKILL, DOC.parents[1]):
        try:
            return str(path.relative_to(base))
        except ValueError:
            pass
    return str(path)


def _deny_words(case: unittest.TestCase) -> list:
    raw = os.environ.get("BRAIN_DENY_WORDS", "")
    words = [w.strip() for w in re.split(r"[,\n]", raw) if w.strip()]
    if not words:
        print("\nnotice: BRAIN_DENY_WORDS unset; deny-list scan skipped", file=sys.stderr)
        case.skipTest("BRAIN_DENY_WORDS unset")
    return words


def _hits(words, files) -> list:
    pats = [(w, re.compile(r"(?<![\w-])" + re.escape(w) + r"(?![\w-])", re.I)) for w in words]
    hits = []
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for n, line in enumerate(text.splitlines(), 1):
            for w, pat in pats:
                if pat.search(line):
                    hits.append(f"{_label(path)}:{n}: {w!r}")
    return hits


class Placeholders(unittest.TestCase):
    def test_fixed_generic_leaks(self):
        self.assertEqual(_hits(FIXED, _code_docs_fixtures() + _manual()), [])

    def test_deny_words_code_docs_fixtures(self):
        self.assertEqual(_hits(_deny_words(self), _code_docs_fixtures()), [])

    def test_deny_words_manual(self):
        self.assertEqual(_hits(_deny_words(self), _manual()), [])


if __name__ == "__main__":
    unittest.main()

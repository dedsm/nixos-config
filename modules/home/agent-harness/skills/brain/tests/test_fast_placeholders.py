"""Placeholders only: nothing that ships or that the tests carry names a real
person, employer, page or user-specific number.

Two lists. BRAIN_DENY_WORDS (comma- or newline-separated, from the environment
at test time, unset in the Nix check) holds the user's real names, so the list
itself never enters the repository; without it that half is skipped with a
notice. The fixed list of generic leaks is always checked.

Both lists cover brain.py, the tests, the herdr mod (skills/brain/herdr-mod,
snapshots included), docs/brain-space.md, docs/brain-skill.md (when they can be found:
BRAIN_DOCS_DIR in the Nix test build, the repo in a checkout; the CLI's own
build copies the skill directory only and scans without them), SKILL.md and the
templates. The deny-word scan is split in two: code, docs and
fixtures must be clean now; SKILL.md and the templates (the manual) are only
rewritten in v20's manual package (WP10), so `test_deny_words_manual` is
expected red with BRAIN_DENY_WORDS set until then.
"""

from __future__ import annotations

import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

from fixture import BRAIN_PY, HERE, SKILL, TEMPLATES, docs_dir

# docs/ sits at the repo root, five levels above this file's skill directory; the
# Nix test build copies the document in and names it with BRAIN_DOCS_DIR. None
# where neither applies (the CLI build's shallow /build/src), and then the scan
# runs without the doc.
_DOCS = docs_dir()
DOC = _DOCS / "brain-skill.md" if _DOCS is not None else None
HERDR_MOD = SKILL / "herdr-mod"
SPACE_DOC = _DOCS / "brain-space.md" if _DOCS is not None else None

# Spelled in pieces so this file does not trip its own scan.
FIXED = ["Yubi" + "Key", "day" + "-30", "day" + " 30"]


def _code_docs_fixtures() -> list:
    files = [BRAIN_PY] + [d for d in (DOC, SPACE_DOC) if d is not None and d.is_file()]
    files += [p for p in HERE.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    files += [p for p in HERDR_MOD.rglob("*") if p.is_file() and "__pycache__" not in p.parts] \
        if HERDR_MOD.is_dir() else []
    return sorted(files)


def _manual() -> list:
    return sorted([SKILL / "SKILL.md"] + [p for p in TEMPLATES.rglob("*") if p.is_file()])


def _label(path) -> str:
    for base in (SKILL,) + ((DOC.parents[1],) if DOC is not None else ()):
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

    def test_deny_words(self):
        words = _deny_words(self)
        for name, files in (("code, docs and fixtures", _code_docs_fixtures()),
                            ("the manual", _manual())):
            with self.subTest(name):
                self.assertEqual(_hits(words, files), [])


class DocsLookup(unittest.TestCase):
    """The doc's location is computed at import, so it must never raise: the
    CLI build runs this file from a shallow sandbox path without BRAIN_DOCS_DIR."""

    def test_the_lookup(self):
        env = {k: v for k, v in os.environ.items() if k != "BRAIN_DOCS_DIR"}
        with self.subTest("a shallow skill directory means no doc"), \
                mock.patch.dict(os.environ, env, clear=True):
            for shallow in ("/build/src", "/src", "/a/b/c/d"):
                self.assertIsNone(docs_dir(Path(shallow)))
            self.assertEqual(docs_dir(Path("/a/b/c/d/e/f")), Path("/a/docs"))
        with self.subTest("BRAIN_DOCS_DIR wins"), \
                mock.patch.dict(os.environ, {"BRAIN_DOCS_DIR": "/x/docs"}):
            self.assertEqual(docs_dir(Path("/build/src")), Path("/x/docs"))


if __name__ == "__main__":
    unittest.main()

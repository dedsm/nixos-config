"""Slow tier: the two read-model facts that need real git, in an encrypted
store: a page's `dirty` flag and an inbox entry's `committed` flag (a line in
HEAD's `raw/inbox.md`, read through the decrypting reader)."""

from __future__ import annotations

import json
import unittest

from fixture import SandboxCase, budget, require_tools, tclock
from workload import DAY, fm


class RealGit(SandboxCase):
    def setUp(self):
        super().setUp()
        require_tools("git")
        self.store = self.sb.mkstore("wp2rm")
        self.env = {"BRAIN_DIR": str(self.store), **tclock(DAY)}

    def b(self, *args):
        r = self.sb.brain(*args, extra=self.env)
        self.assertEqual(r.returncode, 0, f"{args}: {r.stdout}{r.stderr}")
        return r

    def put(self, rel, text):
        p = self.store / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    @budget(5, "two commits over git-crypt (about 1 s each) and three `pages` reads")
    def test_dirty_follows_the_working_file_against_head(self):
        self.put("projects/saved-x.md", fm("Saved X", "project", "active"))
        self.b("commit", "projects/saved-x.md")
        self.put("projects/draft-y.md", fm("Draft Y", "project", "active"))
        dirty = {p["stem"]: p["dirty"] for p in json.loads(self.b("pages", "--json").stdout)["pages"]}
        self.assertEqual((dirty["saved-x"], dirty["draft-y"]), (False, True))
        self.put("projects/saved-x.md", fm("Saved X", "project", "active") + "\nmore\n")
        dirty = {p["stem"]: p["dirty"] for p in json.loads(self.b("pages", "--json").stdout)["pages"]}
        self.assertEqual((dirty["saved-x"], dirty["draft-y"]), (True, True))
        self.b("commit", "projects/saved-x.md", "projects/draft-y.md")
        doc = json.loads(self.b("pages", "--json").stdout)
        self.assertFalse(any(p["dirty"] for p in doc["pages"]))

    @budget(3, "a commit over git-crypt (about 1 s) and an `inbox` read through the decrypting reader")
    def test_committed_is_the_line_in_head(self):
        first = "- 2026-12-01 09:30 — look into the backup schedule"
        self.put("raw/inbox.md", f"# Inbox\n\nUnprocessed captures.\n\n{first}\n")
        self.b("commit", "raw/inbox.md")
        second = "- 2026-12-02 08:00 — a later thought"
        self.put("raw/inbox.md", f"# Inbox\n\nUnprocessed captures.\n\n{first}\n{second}\n")
        entries = json.loads(self.b("inbox", "--json").stdout)["entries"]
        self.assertEqual([(e["text"], e["committed"]) for e in entries],
                         [("look into the backup schedule", True), ("a later thought", False)])


if __name__ == "__main__":
    unittest.main()

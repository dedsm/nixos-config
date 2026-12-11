"""Slow tier: the two read-model facts that need real git, in an encrypted
store: a page's `dirty` flag and an inbox entry's `committed` flag (a line in
HEAD's `raw/inbox.md`, read through the decrypting reader)."""

from __future__ import annotations

import json
import unittest

from fixture import SandboxCase, budget, load_brain, require_tools, tclock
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
    def test_committed_is_the_file_in_head(self):
        import datetime  # noqa: PLC0415
        render = load_brain()._inbox_render
        for n, (stamp, text) in enumerate((("2026-12-01 09:30", "look into the backup schedule"),
                                           ("2026-12-02 08:00", "a later thought"))):
            cap = render(datetime.datetime.strptime(stamp, "%Y-%m-%d %H:%M"), text)
            self.put(cap["path"], cap["content"])
            if n == 0:
                self.b("commit", cap["path"])
        entries = json.loads(self.b("inbox", "--json").stdout)["entries"]
        self.assertEqual([(e["text"], e["committed"]) for e in entries],
                         [("look into the backup schedule", True), ("a later thought", False)])


if __name__ == "__main__":
    unittest.main()

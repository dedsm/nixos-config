"""Slow tier: the two read-model facts that need real git, in an encrypted
store: a page's `dirty` flag and an inbox entry's `committed` flag (its file in
HEAD, read through the decrypting reader)."""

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

    @budget(3, "one commit over git-crypt (about 1 s), two `pages` reads and an `inbox` read "
               "through the decrypting reader")
    def test_dirty_and_committed_follow_the_working_files_against_head(self):
        import datetime  # noqa: PLC0415
        render = load_brain()._inbox_render
        caps = [render(datetime.datetime.strptime(stamp, "%Y-%m-%d %H:%M"), text)
                for stamp, text in (("2026-12-01 09:30", "look into the backup schedule"),
                                    ("2026-12-02 08:00", "a later thought"))]
        self.put("projects/saved-x.md", fm("Saved X", "project", "active"))
        self.put(caps[0]["path"], caps[0]["content"])
        self.b("commit", "projects/saved-x.md", caps[0]["path"])
        self.put("projects/draft-y.md", fm("Draft Y", "project", "active"))
        self.put(caps[1]["path"], caps[1]["content"])

        def dirty():
            return {p["stem"]: p["dirty"] for p in json.loads(self.b("pages", "--json").stdout)["pages"]}
        with self.subTest("a page is dirty when its working file is not HEAD's"):
            got = dirty()
            self.assertEqual((got["saved-x"], got["draft-y"]), (False, True))
            self.put("projects/saved-x.md", fm("Saved X", "project", "active") + "\nmore\n")
            got = dirty()
            self.assertEqual((got["saved-x"], got["draft-y"]), (True, True))
        with self.subTest("an inbox entry is committed when its file is in HEAD"):
            entries = json.loads(self.b("inbox", "--json").stdout)["entries"]
            self.assertEqual([(e["text"], e["committed"]) for e in entries],
                             [("look into the backup schedule", True), ("a later thought", False)])

if __name__ == "__main__":
    unittest.main()

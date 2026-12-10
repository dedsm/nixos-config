"""Path normalisation for `brain commit`, and `q --due-before` (fast tier: a
store directory without git)."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from fixture import SandboxCase, load_brain


class StoreRelpath(SandboxCase):
    def setUp(self):
        super().setUp()
        self.store = (self.sb.root / "store").resolve()
        (self.store / "projects").mkdir(parents=True)
        (self.sb.root / "elsewhere").mkdir()
        self.env = {"BRAIN_DIR": str(self.store)}

    def relpath(self, raw, cwd):
        with mock.patch.dict(os.environ, self.env):
            return load_brain()._store_relpath(raw, cwd)

    def test_store_relative_ignores_cwd(self):
        for cwd in (self.store, self.store / "projects", self.sb.root / "elsewhere"):
            self.assertEqual(self.relpath("projects/p1.md", cwd), "projects/p1.md")

    def test_dot_slash_resolves_against_cwd(self):
        self.assertEqual(self.relpath("./p3.md", self.store / "projects"), "projects/p3.md")
        self.assertEqual(self.relpath("../log.md", self.store / "projects"), "log.md")
        self.assertEqual(self.relpath("./log.md", self.store), "log.md")

    def test_absolute_inside_store(self):
        self.assertEqual(self.relpath(str(self.store / "projects" / "p1.md"), self.sb.root),
                         "projects/p1.md")

    def test_outside_the_store_is_refused(self):
        for raw, cwd in ((str(self.sb.root / "x.md"), self.store),
                         ("../x.md", self.store),
                         ("./x.md", self.sb.root / "elsewhere"),
                         ("../../elsewhere/x.md", self.store / "projects"),
                         ("projects/../../x.md", self.store)):
            with self.subTest(raw=raw), self.assertRaises(SystemExit):
                self.relpath(raw, cwd)

    def test_dotdot_inside_a_store_relative_path_is_normalised(self):
        self.assertEqual(self.relpath("projects/../log.md", self.store), "log.md")


class DueBefore(SandboxCase):
    def setUp(self):
        super().setUp()
        self.store = self.sb.root / "store"
        import shutil
        from fixture import TEMPLATES
        shutil.copytree(TEMPLATES, self.store)
        self.env = {"BRAIN_DIR": str(self.store), "BRAIN_TEST": "1", "BRAIN_TODAY": "2026-12-09"}

    def q(self, *args):
        r = self.sb.brain("q", *args, extra=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_done_and_archived_pages_are_hidden(self):
        for slug, status in (("d1", "done"), ("d2", "archived"), ("d3", "active"),
                             ("d4", "blocked")):
            r = self.sb.brain("new", "project", slug, "--status", status, "--due", "2026-12-01",
                              extra=self.env)
            self.assertEqual(r.returncode, 0, r.stderr)
        out = self.q("--due-before", "2027-01-01")
        self.assertNotIn("d1", out)
        self.assertNotIn("d2", out)
        self.assertIn("d3", out)
        self.assertIn("d4", out)


if __name__ == "__main__":
    unittest.main()

"""Path normalisation for `brain commit` (fast tier: a store directory without
git). `q --due-before` is in test_fast_dates."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from fixture import SandboxCase, load_brain


class StoreRelpath(SandboxCase):
    def test_store_relative_paths(self):
        store = (self.sb.root / "store").resolve()
        (store / "projects").mkdir(parents=True)
        elsewhere = self.sb.root / "elsewhere"
        elsewhere.mkdir()
        with mock.patch.dict(os.environ, {"BRAIN_DIR": str(store)}):
            relpath = load_brain()._store_relpath
            # (name, raw path, cwd, store-relative result)
            cases = [
                ("store-relative from the store", "projects/p1.md", store, "projects/p1.md"),
                ("store-relative from a bucket", "projects/p1.md", store / "projects",
                 "projects/p1.md"),
                ("store-relative from outside", "projects/p1.md", elsewhere, "projects/p1.md"),
                ("./ resolves against the cwd", "./p3.md", store / "projects", "projects/p3.md"),
                ("../ resolves against the cwd", "../log.md", store / "projects", "log.md"),
                ("./ at the root", "./log.md", store, "log.md"),
                ("absolute inside the store", str(store / "projects" / "p1.md"), self.sb.root,
                 "projects/p1.md"),
                (".. inside a store-relative path", "projects/../log.md", store, "log.md"),
            ]
            for name, raw, cwd, want in cases:
                with self.subTest(name):
                    self.assertEqual(relpath(raw, cwd), want)
            for raw, cwd in ((str(self.sb.root / "x.md"), store),
                             ("../x.md", store),
                             ("./x.md", elsewhere),
                             ("../../elsewhere/x.md", store / "projects"),
                             ("projects/../../x.md", store)):
                with self.subTest(refused=raw), self.assertRaises(SystemExit):
                    relpath(raw, cwd)


if __name__ == "__main__":
    unittest.main()

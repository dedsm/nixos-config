"""Slow tier: `tests/workload.py seed` (the acceptance blocks' fixture content,
v21 plan WP1): each profile commits through the real gate with generated
messages and leaves a clean tree, so a later write meets no `dirty` path."""

from __future__ import annotations

import unittest

from fixture import HERE, PYTHON, SandboxCase, budget, require_tools, tclock
from workload import profile_groups


@budget(5, "each profile is one or two commits through the real gate and hooks over "
           "git-crypt (about 1 s a commit), run as the shell runs it")
class Seed(SandboxCase):
    def seed(self, profile):
        require_tools("git")
        store = self.sb.mkstore("s")
        r = self.sb.run([PYTHON, HERE / "workload.py", "seed", store, "--profile", profile],
                        extra={"BRAIN_DIR": str(store), **tclock("2026-12-10")})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return store

    def check(self, profile, messages):
        store = self.seed(profile)
        self.assertEqual(self.sb.git(store, "status", "--porcelain").stdout, "")
        log = self.sb.git(store, "log", "--format=%s%x00%cI").stdout.splitlines()
        self.assertEqual([ln.split("\0")[0] for ln in log[:len(messages)]], messages)
        self.assertTrue(all(ln.split("\0")[1].startswith("2026-12-10T09:00:00")
                            for ln in log[:len(messages)]))
        tracked = set(self.sb.git(store, "ls-files").stdout.splitlines())
        for group in profile_groups(profile):
            self.assertLessEqual(set(group), tracked)

    def test_full(self):
        self.check("full", ["resources: 4 files",
                            "goals: 1 file; projects: 2 files; areas: 1 file; resources: 5 "
                            "files; raw: 2 files"])

    def test_minimal(self):
        self.check("minimal", ["goals: 1 file; projects: 1 file; areas: 1 file"])


if __name__ == "__main__":
    unittest.main()

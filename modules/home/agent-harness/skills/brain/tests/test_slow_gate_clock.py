"""Slow tier: the test clock never reaches a commit, against a real git store
built by the fixture (the preamble's mkstore). The refusals themselves (every
clock variable, `check --staged`, `commit`, `sync`, `_run`) are
test_fast_clock's; here, on a real store, the fixtures' allowance and the plain
environment get through, and a refused sync writes nothing. That a commit with
the allowance is dated by the clock is what every slow commit test relies on."""

from __future__ import annotations

import unittest

from fixture import T0, SandboxCase, budget, git_dates, load_brain, require_tools


class Fixture(SandboxCase):
    def test_the_fixture_store(self):
        require_tools("git")
        store = self.sb.mkstore("wp1")
        env = {"BRAIN_DIR": str(store)}
        with self.subTest("stamped at T0, clean"):
            log = self.sb.git(store, "log", "--format=%aI %cI %s").stdout.strip()
            v = load_brain().TEMPLATE_VERSION
            self.assertEqual(log, f"{T0}T09:00:00+01:00 {T0}T09:00:00+01:00 brain sync: stamp v{v}")
            self.assertEqual(self.sb.git(store, "status", "--porcelain").stdout, "")
            r = self.sb.brain("version", extra=env)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with self.subTest("the scaffold's dates are T0's"):
            self.assertNotIn("1970-01-01", (store / "index.md").read_text(encoding="utf-8"))
            r = self.sb.brain("q", "--json", extra=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("1970-01-01", r.stdout)
        with self.subTest("the global git config is isolated"):
            r = self.sb.git(store, "config", "--get", "commit.gpgsign", check=False)
            self.assertEqual(r.stdout, "")
            r = self.sb.git(store, "config", "--global", "--get", "core.hooksPath", check=False)
            self.assertEqual(r.stdout, "")


class GateAndSync(SandboxCase):
    @budget(4.5, "a commit to set up, gate runs, and a real `brain sync`: its commit through the gate and the hooks (about 1 s over git-crypt), then the full warm")
    def test_the_allowance_passes_and_a_clock_stops_sync_before_it_writes(self):
        require_tools("git")
        store = self.sb.mkstore("wp1")
        env = {"BRAIN_DIR": str(store)}

        def head() -> str:
            return self.sb.git(store, "rev-parse", "HEAD").stdout.strip()
        # something for sync to do: a scaffold file it puts back
        self.sb.git(store, "rm", "-q", "mocs/orgs.md")
        self.sb.git(store, "commit", "-qm", "mocs: 1 file", extra=git_dates("2026-12-02"))
        with self.subTest("check --staged passes with the allowance and without a clock"):
            (store / "raw" / "x.md").write_text("x\n", encoding="utf-8")
            self.sb.git(store, "add", "raw/x.md")
            for extra in ({"BRAIN_TEST": "1", "BRAIN_TEST_ALLOW_COMMIT": "1"}, {}):
                r = self.sb.brain("check", "--staged", extra={**env, **extra})
                self.assertEqual(r.returncode, 0, f"{extra}: {r.stdout}{r.stderr}")
            self.sb.git(store, "rm", "-q", "--cached", "raw/x.md")
            (store / "raw" / "x.md").unlink()
        before = head()
        with self.subTest("sync under a test clock refuses and writes nothing"):
            r = self.sb.brain("sync", extra={**env, "BRAIN_TEST": "1", "BRAIN_TODAY": "2030-01-01"})
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("test clock set: refusing", r.stderr)
            self.assertEqual(head(), before)
            self.assertFalse((store / "mocs" / "orgs.md").exists())
            self.assertEqual(self.sb.git(store, "status", "--porcelain").stdout, "")
        with self.subTest("sync without a test clock commits"):
            r = self.sb.brain("sync", extra=env)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertNotEqual(head(), before)
            self.assertTrue((store / "mocs" / "orgs.md").exists())


if __name__ == "__main__":
    unittest.main()

"""Slow tier: the test clock never reaches a commit, against a real git store
built by the fixture (the preamble's mkstore)."""

from __future__ import annotations

import unittest

from fixture import T0, SandboxCase, git_dates, require_tools, tclock


class Fixture(SandboxCase):
    def setUp(self):
        super().setUp()
        require_tools("git")
        self.store = self.sb.mkstore("wp1")

    def test_store_is_stamped_at_t0(self):
        log = self.sb.git(self.store, "log", "--format=%aI %cI %s").stdout.strip()
        self.assertEqual(log, f"{T0}T09:00:00+01:00 {T0}T09:00:00+01:00 brain sync: init")
        status = self.sb.git(self.store, "status", "--porcelain").stdout
        self.assertEqual(status, "")
        r = self.sb.brain("version", extra={"BRAIN_DIR": str(self.store)})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_scaffold_dates_are_t0(self):
        index = (self.store / "index.md").read_text(encoding="utf-8")
        self.assertNotIn("1970-01-01", index)
        r = self.sb.brain("q", "--json", extra={"BRAIN_DIR": str(self.store)})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("1970-01-01", r.stdout)

    def test_global_config_isolated(self):
        r = self.sb.git(self.store, "config", "--get", "commit.gpgsign", check=False)
        self.assertEqual(r.stdout, "")
        r = self.sb.git(self.store, "config", "--global", "--get", "core.hooksPath", check=False)
        self.assertEqual(r.stdout, "")


class GateRefusal(SandboxCase):
    def setUp(self):
        super().setUp()
        require_tools("git")
        self.store = self.sb.mkstore("wp1")
        (self.store / "raw" / "x.md").write_text("", encoding="utf-8")
        self.sb.git(self.store, "add", "raw/x.md")
        self.env = {"BRAIN_DIR": str(self.store)}

    def test_check_staged(self):
        r = self.sb.brain("check", "--staged", extra={**self.env, "BRAIN_TEST": "1"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("test clock set: refusing", r.stderr)
        r = self.sb.brain("check", "--staged", extra={**self.env, "BRAIN_TEST_SEED": "3"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("test clock set: refusing", r.stderr)
        r = self.sb.brain("check", "--staged", extra={**self.env, "BRAIN_TEST": "1",
                                                      "BRAIN_TEST_ALLOW_COMMIT": "1"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.sb.brain("check", "--staged", extra=self.env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_commit(self):
        r = self.sb.brain("commit", "-m", "capture x", "raw/x.md",
                          extra={**self.env, "BRAIN_TODAY": "2030-01-01"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("test clock set: refusing", r.stderr)
        self.assertEqual(self.sb.git(self.store, "rev-list", "--count", "HEAD").stdout.strip(), "1")

        r = self.sb.brain("commit", "-m", "capture x", "--log", "captured x", "raw/x.md",
                          extra={**self.env, **tclock("2026-12-02"), **git_dates("2026-12-02")})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.sb.git(self.store, "rev-list", "--count", "HEAD").stdout.strip(), "2")
        logmd = self.sb.git(self.store, "show", "HEAD:log.md").stdout
        self.assertIn("- 2026-12-02 — captured x", logmd)
        date = self.sb.git(self.store, "log", "-1", "--format=%aI").stdout.strip()
        self.assertEqual(date, "2026-12-02T09:00:00+01:00")


class SyncRefusal(SandboxCase):
    """`brain sync` commits, so it refuses a test clock before writing anything."""

    def setUp(self):
        super().setUp()
        require_tools("git")
        self.store = self.sb.mkstore("wp1")
        self.sb.git(self.store, "rm", "-q", "mocs/orgs.md")
        self.sb.git(self.store, "commit", "-qm", "drop a scaffold file",
                    extra=git_dates("2026-12-02"))
        self.env = {"BRAIN_DIR": str(self.store)}

    def _head(self) -> str:
        return self.sb.git(self.store, "rev-parse", "HEAD").stdout.strip()

    def test_sync_refuses_and_writes_nothing(self):
        head = self._head()
        r = self.sb.brain("sync", extra={**self.env, "BRAIN_TEST": "1",
                                         "BRAIN_TODAY": "2030-01-01"})
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("test clock set: refusing", r.stderr)
        self.assertEqual(self._head(), head)
        self.assertFalse((self.store / "mocs" / "orgs.md").exists())
        self.assertEqual(self.sb.git(self.store, "status", "--porcelain").stdout, "")

    def test_sync_without_test_clock_commits(self):
        head = self._head()
        r = self.sb.brain("sync", extra=self.env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotEqual(self._head(), head)
        self.assertTrue((self.store / "mocs" / "orgs.md").exists())


if __name__ == "__main__":
    unittest.main()

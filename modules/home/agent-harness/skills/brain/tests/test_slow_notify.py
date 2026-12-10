"""`brain health --notify` against a real store: workload first, the repeat
policy and `new:` markers, counts only for sensitive items."""

from __future__ import annotations

import json
import unittest

from fixture import SandboxCase, git_dates, quiet, require_tools, tclock

DAY = "2026-12-07"
NOW = "2026-12-29T09:"


class HealthNotify(SandboxCase):
    def setUp(self):
        super().setUp()
        require_tools("git")
        self.store = self.sb.mkstore("wp5")
        self.env = {"BRAIN_DIR": str(self.store), **tclock(DAY), **git_dates(DAY)}

    def b(self, *args, now=None, extra=None):
        env = dict(self.env)
        if now:
            env.pop("BRAIN_TODAY")
            env["BRAIN_NOW"] = now
        env.update(extra or {})
        return self.sb.brain(*args, extra=env)

    def new_overdue(self, slug="o1"):
        r = self.b("new", "project", slug, "--status", "active", "--due", "2026-12-20")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_always_prints_every_token_workload_first_and_exits_1(self):
        self.new_overdue()
        r = self.b("health", "--notify", "--no-fetch", now=NOW + "32")
        self.assertEqual(r.returncode, 1, r.stderr)
        lines = quiet(r.stdout).splitlines()
        self.assertTrue(any("overdue" in ln for ln in lines), lines)
        self.assertFalse(any(ln.startswith("new:") for ln in lines))
        r2 = self.b("health", "--notify", "--no-fetch", now=NOW + "33")     # always repeats
        self.assertEqual((r2.returncode, quiet(r2.stdout)), (1, quiet(r.stdout)))

    def test_change_second_identical_run_is_empty_and_a_new_token_is_marked(self):
        (self.store / "brain.toml").write_text('[notify]\nrepeat = "change"\n', encoding="utf-8")
        self.new_overdue()
        r = self.b("health", "--notify", "--no-fetch", now=NOW + "32")
        self.assertEqual(r.returncode, 1)
        self.assertIn("overdue", r.stdout)
        r = self.b("health", "--notify", "--no-fetch", now=NOW + "33")
        self.assertEqual((r.returncode, quiet(r.stdout)), (0, ""))
        self.sb.brain("capture", "something", extra={**self.env})            # an inbox line: a new token
        r = self.b("health", "--notify", "--no-fetch", now=NOW + "34")
        self.assertEqual(r.returncode, 1, r.stderr)
        marked = [ln for ln in quiet(r.stdout).splitlines() if ln.startswith("new:")]
        self.assertTrue(marked, r.stdout)
        self.assertFalse(any("overdue" in ln and ln.startswith("new:")
                             for ln in quiet(r.stdout).splitlines()))

    def test_a_token_that_clears_and_returns_is_new_again(self):
        (self.store / "brain.toml").write_text('[notify]\nrepeat = "change"\n', encoding="utf-8")
        self.new_overdue()
        self.b("health", "--notify", "--no-fetch", now=NOW + "32")
        self.assertEqual(self.b("done", "projects/o1.md").returncode, 0)
        r = self.b("health", "--notify", "--no-fetch", now=NOW + "33")    # a change: sent
        self.assertNotIn("overdue", r.stdout)
        self.assertFalse(any(ln.startswith("new:") for ln in quiet(r.stdout).splitlines()))
        r = self.b("health", "--notify", "--no-fetch", now=NOW + "33")    # then quiet
        self.assertEqual((r.returncode, quiet(r.stdout)), (0, ""))
        self.new_overdue("o2")
        r = self.b("health", "--notify", "--no-fetch", now=NOW + "34")
        self.assertTrue(quiet(r.stdout).startswith("new:"), r.stdout)

    def test_an_age_that_moves_is_not_a_change(self):
        # Weekday slots, one inbox line and nothing else changing: the inbox
        # token's text carries its age ("oldest 22d", then "23d"), which must
        # not make every day's notification new again.
        (self.store / "brain.toml").write_text(
            '[notify]\ndays = ["mon", "tue", "wed", "thu", "fri"]\nat = "09:30"\n'
            'repeat = "change"\n', encoding="utf-8")
        self.assertEqual(self.sb.brain("capture", "something", extra=self.env).returncode, 0)
        r = self.b("health", "--notify", "--no-fetch", now="2026-12-29T09:32")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("new: inbox 1 pending (oldest 22d)", quiet(r.stdout))
        for day in ("2026-12-30", "2026-12-31"):
            r = self.b("health", "--notify", "--no-fetch", now=day + "T09:32")
            self.assertEqual((r.returncode, quiet(r.stdout)), (0, ""), day)

    def test_a_token_that_clears_while_another_remains_is_a_change(self):
        (self.store / "brain.toml").write_text('[notify]\nrepeat = "change"\n', encoding="utf-8")
        self.new_overdue()
        self.assertEqual(self.sb.brain("capture", "something", extra=self.env).returncode, 0)
        r = self.b("health", "--notify", "--no-fetch", now=NOW + "32")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(self.b("done", "projects/o1.md").returncode, 0)
        r = self.b("health", "--notify", "--no-fetch", now=NOW + "33")
        self.assertEqual(r.returncode, 1, r.stderr)
        lines = quiet(r.stdout).splitlines()
        self.assertTrue(any(ln.startswith("inbox ") for ln in lines), lines)   # unmarked
        self.assertFalse(any("overdue" in ln or ln.startswith("new:") for ln in lines), lines)
        r = self.b("health", "--notify", "--no-fetch", now=NOW + "34")
        self.assertEqual((r.returncode, quiet(r.stdout)), (0, ""))

    def test_state_file_holds_no_token_text(self):
        (self.store / "brain.toml").write_text('[notify]\nrepeat = "change"\n', encoding="utf-8")
        self.new_overdue()
        self.b("health", "--notify", "--no-fetch", now=NOW + "32")
        state = (self.sb.root / "state" / "brain" / "notify.json").read_text(encoding="utf-8")
        self.assertNotIn("overdue", state)
        self.assertIn(str(self.store.resolve()), json.loads(state)["stores"])


if __name__ == "__main__":
    unittest.main()

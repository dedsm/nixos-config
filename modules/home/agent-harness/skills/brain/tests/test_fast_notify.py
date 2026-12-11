"""`brain notify`: the slot rule, the claim and the state file (fast tier: a
store directory without git, the pure slot functions and the CLI)."""

from __future__ import annotations

import datetime
import json
import os
import re
import time
import unittest
from pathlib import Path
from unittest import mock

from subprocess import DEVNULL

from fixture import SandboxCase, load_brain, quiet

DT = datetime.datetime


def utc_offset(zone: str, instant: str) -> int:
    """libc's UTC offset, in seconds, for `zone` at `instant` (what the CLI's
    local time reading gets from TZ), with this process's zone put back."""
    when = DT.fromisoformat(instant).timestamp()
    try:
        with mock.patch.dict(os.environ, {"TZ": zone}):
            time.tzset()
            return time.localtime(when).tm_gmtoff
    finally:
        time.tzset()


class SlotRule(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = load_brain()

    def latest(self, days, at, now):
        return self.b._notify_latest_slot(days, at, DT.fromisoformat(now))

    def test_latest_slot_is_the_newest_one_not_after_now(self):
        # 2026-12-07 is a Monday
        self.assertEqual(self.latest(["mon"], "10:00", "2026-12-07T10:00"), DT(2026, 12, 7, 10, 0))
        self.assertEqual(self.latest(["mon"], "10:00", "2026-12-07T09:59"), DT(2026, 11, 30, 10, 0))
        self.assertEqual(self.latest(["mon"], "10:00", "2026-12-15T08:00"), DT(2026, 12, 14, 10, 0))

    def test_several_days(self):
        self.assertEqual(self.latest(["mon", "thu"], "09:30", "2026-12-09T12:00"),
                         DT(2026, 12, 7, 9, 30))
        self.assertEqual(self.latest(["mon", "thu"], "09:30", "2026-12-10T09:30"),
                         DT(2026, 12, 10, 9, 30))

    def test_every_day_of_the_week_is_a_slot(self):
        days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
        self.assertEqual(self.latest(days, "00:00", "2026-12-09T00:00"), DT(2026, 12, 9, 0, 0))

    def test_decide_before_at_and_twice_in_one_slot(self):
        d = self.b._notify_decide
        sched = (["mon"], "10:00")
        now = DT(2026, 12, 7, 9, 59)
        self.assertEqual(d(None, now, *sched)[0], False)
        now = DT(2026, 12, 7, 10, 5)
        due, slot = d(None, now, *sched)
        self.assertEqual((due, slot), (True, DT(2026, 12, 7, 10, 0)))
        self.assertEqual(d(slot.isoformat(timespec="minutes"), DT(2026, 12, 7, 10, 20), *sched)[0],
                         False)

    def test_missed_slot_fires_once(self):
        d = self.b._notify_decide
        due, slot = d("2026-12-07T10:00", DT(2026, 12, 15, 8, 0), ["mon"], "10:00")
        self.assertEqual((due, slot), (True, DT(2026, 12, 14, 10, 0)))
        self.assertEqual(d(slot.isoformat(timespec="minutes"), DT(2026, 12, 15, 8, 15),
                           ["mon"], "10:00")[0], False)

    def test_first_run_fires_only_a_slot_from_today(self):
        d = self.b._notify_decide
        self.assertEqual(d(None, DT(2026, 12, 8, 11, 0), ["mon"], "10:00")[0], False)
        self.assertEqual(d(None, DT(2026, 12, 7, 23, 0), ["mon"], "10:00")[0], True)

    def test_dst_slot_that_does_not_exist_fires_at_the_first_run_after(self):
        # 2027-03-28 is the Amsterdam spring-forward Sunday: 02:30 never happens.
        d = self.b._notify_decide
        sched = (["sun"], "02:30")
        self.assertEqual(d("2027-03-21T02:30", DT(2027, 3, 28, 1, 59), *sched)[0], False)
        due, slot = d("2027-03-21T02:30", DT(2027, 3, 28, 3, 0), *sched)
        self.assertEqual((due, slot), (True, DT(2027, 3, 28, 2, 30)))
        self.assertEqual(d(slot.isoformat(timespec="minutes"), DT(2027, 3, 28, 3, 15), *sched)[0],
                         False)


class Claim(SandboxCase):
    """The CLI against a directory with no git: notify needs none."""

    def setUp(self):
        super().setUp()
        self.store = self.sb.root / "store"
        self.store.mkdir()
        self.state = self.sb.root / "state" / "brain" / "notify.json"

    def claim(self, now, tz=None, *extra):
        env = {"BRAIN_DIR": str(self.store), "BRAIN_TEST": "1", "BRAIN_NOW": now}
        if tz:
            env["TZ"] = tz
        return self.sb.brain("notify", "--claim", *extra, extra=env)

    def local(self, text):
        p = self.sb.root / "config" / "brain" / "local.toml"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def test_before_at_and_twice_in_one_slot(self):
        self.assertEqual(self.claim("2026-12-07T09:59").returncode, 3)
        self.assertEqual(self.claim("2026-12-07T10:05").returncode, 0)
        self.assertEqual(self.claim("2026-12-07T10:20").returncode, 3)

    def test_a_missed_slot_fires_once(self):
        self.assertEqual(self.claim("2026-12-07T10:05").returncode, 0)
        self.assertEqual(self.claim("2026-12-15T08:00").returncode, 0)
        self.assertEqual(self.claim("2026-12-15T08:15").returncode, 3)

    def test_first_run_on_a_day_not_in_the_list(self):
        self.assertEqual(self.claim("2026-12-08T11:00").returncode, 3)

    def test_dst_spring_forward(self):
        # The instants are given in UTC, so the local wall-clock reading comes
        # from TZ (as a real clock's would): in Amsterdam 01:00Z on 2027-03-28
        # is 03:00 CEST, the first reading after the skipped 02:30; in UTC it
        # is 01:00, before the slot. The same three instants, two answers.
        # Without the tz database (a build sandbox has no /usr/share/zoneinfo)
        # libc reads an unknown zone as UTC, and this test would only see UTC's
        # answers: say so instead (the Nix check points TZDIR at tzdata).
        self.assertEqual(utc_offset("Europe/Amsterdam", "2027-03-28T01:00+00:00"), 7200,
                         "Europe/Amsterdam is not in the tz database: set TZDIR")
        self.local(f'[stores."{self.store.resolve()}".notify]\ndays = ["sun"]\nat = "02:30"\n')
        instants = ("2027-03-28T00:59+00:00", "2027-03-28T01:00+00:00", "2027-03-28T01:15+00:00")
        self.assertEqual([self.claim(i, "Europe/Amsterdam").returncode for i in instants],
                         [3, 0, 3])
        self.state.unlink()
        self.assertEqual([self.claim(i, "UTC").returncode for i in instants], [3, 3, 3])
        self.assertEqual(self.claim("2027-03-28T02:31+00:00", "UTC").returncode, 0)

    def test_disabled(self):
        self.local(f'[stores."{self.store.resolve()}".notify]\nenabled = false\n')
        self.assertEqual(self.claim("2026-12-07T10:05").returncode, 3)

    def test_brain_toml_and_local_toml_schedules(self):
        (self.store / "brain.toml").write_text(
            '[notify]\ndays = ["tue"]\nat = "09:30"\n', encoding="utf-8")
        self.assertEqual(self.claim("2026-12-07T10:05").returncode, 3)      # Mon: not a day
        self.assertEqual(self.claim("2026-12-08T09:31").returncode, 0)      # Tue
        self.local(f'[stores."{self.store.resolve()}".notify]\ndays = ["wed"]\n')
        self.assertEqual(self.claim("2026-12-09T09:31").returncode, 0)      # local.toml wins

    def test_invalid_config_uses_the_builtin_schedule_and_still_claims(self):
        (self.store / "brain.toml").write_text('[notify]\ndays = ["tue"]\nbogus = 1\n',
                                               encoding="utf-8")
        self.assertEqual(self.claim("2026-12-01T09:31").returncode, 3)      # Tue: built-in is Mon
        r = self.claim("2026-12-07T10:05")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.claim("2026-12-07T10:06").returncode, 3)      # and it did claim

    def test_a_valid_local_table_survives_an_invalid_brain_toml(self):
        # A machine that opted out stays out when brain.toml breaks (a key
        # synced from a newer machine, or ciphertext in a locked store).
        self.local(f'[stores."{self.store.resolve()}".notify]\nenabled = false\n')
        (self.store / "brain.toml").write_text('[notify]\nbogus = 1\n', encoding="utf-8")
        self.assertEqual(self.claim("2026-12-07T10:05").returncode, 3)

    def test_another_stores_broken_table_changes_nothing_here(self):
        (self.store / "brain.toml").write_text('[notify]\ndays = ["tue"]\nat = "09:30"\n',
                                               encoding="utf-8")
        self.local('[stores."/some/other/store".notify]\nat = "9:30"\n')
        r = self.claim("2026-12-08T09:31")
        self.assertEqual(r.returncode, 0, r.stderr)
        env = {"BRAIN_DIR": str(self.store), "BRAIN_TEST": "1", "BRAIN_NOW": "2026-12-08T09:32"}
        status = quiet(self.sb.brain("notify", "--status", extra=env).stdout)
        self.assertIn("schedule:      tue at 09:30", status)
        self.assertIn('stores."/some/other/store": notify.at', status)
        config = quiet(self.sb.brain("config", extra=env).stdout)
        self.assertRegex(config, r"notify\.days\s+\[?\"?tue")

    def test_disabled_locally_with_another_stores_table_broken(self):
        self.local(f'[stores."{self.store.resolve()}".notify]\nenabled = false\n'
                   '[stores."/some/other/store".notify]\nat = "9:30"\n')
        self.assertEqual(self.claim("2026-12-07T10:05").returncode, 3)

    def test_sent_must_hold_ids(self):
        self.state.parent.mkdir(parents=True)
        bad = {"schema": 1, "stores": {str(self.store.resolve()): {"sent": [{}]}}}
        self.state.write_text(json.dumps(bad), encoding="utf-8")
        r = self.claim("2026-12-07T10:05")
        self.assertEqual(r.returncode, 1)
        self.assertIn("notify.json", r.stderr)
        r = self.sb.brain("notify", "--status", extra={
            "BRAIN_DIR": str(self.store), "BRAIN_TEST": "1", "BRAIN_NOW": "2026-12-08T12:00"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("notify.json", r.stderr)

    def test_corrupt_state_is_an_error_naming_the_file(self):
        self.state.parent.mkdir(parents=True)
        self.state.write_text("garbage\n", encoding="utf-8")
        r = self.claim("2026-12-07T10:05")
        self.assertEqual(r.returncode, 1)
        self.assertIn("notify.json", r.stderr)
        self.assertEqual(self.state.read_text(encoding="utf-8"), "garbage\n")   # not overwritten

    def test_state_is_keyed_by_store_and_written_atomically(self):
        self.assertEqual(self.claim("2026-12-07T10:05").returncode, 0)
        data = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertIn(str(self.store.resolve()), data["stores"])
        self.assertEqual(data["stores"][str(self.store.resolve())]["claimed_slot"],
                         "2026-12-07T10:00")
        self.assertEqual([p.name for p in self.state.parent.iterdir() if p.suffix == ".tmp"], [])

    def test_two_concurrent_claims_give_exactly_one_zero(self):
        env = {"BRAIN_DIR": str(self.store), "BRAIN_TEST": "1", "BRAIN_NOW": "2026-12-21T10:01"}
        procs = [self.sb.popen(self.sb.brain_argv("notify", "--claim"), extra=env,
                               stdout=DEVNULL, stderr=DEVNULL)
                 for _ in range(6)]
        codes = sorted(p.wait(timeout=60) for p in procs)
        self.assertEqual(codes, [0, 3, 3, 3, 3, 3])

    def test_status(self):
        self.assertEqual(self.claim("2026-12-07T10:05").returncode, 0)
        r = self.sb.brain("notify", "--status", extra={
            "BRAIN_DIR": str(self.store), "BRAIN_TEST": "1", "BRAIN_NOW": "2026-12-08T12:00"})
        self.assertEqual(r.returncode, 0, r.stderr)
        out = quiet(r.stdout)
        for needle in ("enabled", "mon", "10:00", "2026-12-07T10:00", "2026-12-14T10:00",
                       "notify.json"):
            self.assertIn(needle, out)

    def test_status_names_a_corrupt_file(self):
        self.state.parent.mkdir(parents=True)
        self.state.write_text("{", encoding="utf-8")
        r = self.sb.brain("notify", "--status", extra={
            "BRAIN_DIR": str(self.store), "BRAIN_TEST": "1", "BRAIN_NOW": "2026-12-08T12:00"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("notify.json", r.stderr)

    def status(self):
        return self.sb.brain("notify", "--status", extra={
            "BRAIN_DIR": str(self.store), "BRAIN_TEST": "1", "BRAIN_NOW": "2026-12-08T12:00"})

    def test_an_unreadable_state_file_is_an_error_and_stays(self):
        self.state.mkdir(parents=True)                 # a directory: unreadable, even as root
        for r in (self.claim("2026-12-07T10:05"), self.status()):
            self.assertEqual((r.returncode, r.stdout), (1, ""))
            self.assertRegex(quiet(r.stderr),
                             rf"^brain notify: {re.escape(str(self.state))}: cannot be read: ")
        self.assertTrue(self.state.is_dir())
        self.assertEqual(sorted(p.name for p in self.state.parent.iterdir()),
                         ["notify.json", "notify.lock"])

    def test_a_claimed_slot_that_is_not_a_date_time_is_an_error_and_stays(self):
        self.state.parent.mkdir(parents=True)
        bad = json.dumps({"schema": 1, "stores": {
            str(self.store.resolve()): {"claimed_slot": "next monday"}}})
        self.state.write_text(bad, encoding="utf-8")
        for r in (self.claim("2026-12-07T10:05"), self.status()):
            self.assertEqual(r.returncode, 1)
            self.assertIn(f"brain notify: {self.state}: not a brain notify state file — "
                          "delete it to start over", r.stderr)
        self.assertEqual(self.state.read_text(encoding="utf-8"), bad)

    def test_any_other_failure_exits_one_and_says_what(self):
        def boom(b):
            def raiser(*a, **k):
                raise KeyError("simulated")
            b._notify_decide = raiser
        r = self.sb.brain("notify", "--claim", setup=boom, extra={
            "BRAIN_DIR": str(self.store), "BRAIN_TEST": "1", "BRAIN_NOW": "2026-12-07T10:05"})
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertEqual(quiet(r.stderr), "brain notify: KeyError: 'simulated'\n")
        self.assertFalse(self.state.exists())

    def test_a_corrupt_state_file_fails_health_notify_with_two(self):
        """Under `repeat = "change"` health --notify reads and writes the state:
        a corrupt file is health's internal error (2, nothing on stdout), which
        the notify wrapper reports instead of a silent or partial message."""
        (self.store / "brain.toml").write_text('[notify]\nrepeat = "change"\n', encoding="utf-8")
        self.state.parent.mkdir(parents=True)
        self.state.write_text("{", encoding="utf-8")
        r = self.sb.brain("health", "--no-fetch", "--notify", extra={
            "BRAIN_DIR": str(self.store), "BRAIN_TEST": "1", "BRAIN_NOW": "2026-12-07T10:05"})
        self.assertEqual((r.returncode, r.stdout), (2, ""))
        self.assertIn("brain health: internal error: RuntimeError: ", r.stderr)
        self.assertIn("notify.json: not valid JSON", r.stderr)
        self.assertEqual(self.state.read_text(encoding="utf-8"), "{")

    def test_needs_a_mode(self):
        r = self.sb.brain("notify", extra={"BRAIN_DIR": str(self.store)})
        self.assertNotEqual(r.returncode, 0)


class Marks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = load_brain()

    def tok(self, key, count, detail):
        return {"key": key, "count": count, "detail": detail}

    def test_mark_new_only_marks_tokens_not_seen_before(self):
        toks = [self.tok("overdue", 1, "1 overdue"), self.tok("inbox", 3, "3 inbox")]
        seen = [self.b._notify_token_id(toks[0])]
        lines, fresh = self.b._notify_lines(toks, seen, "change")
        self.assertEqual(lines, ["1 overdue", "new: 3 inbox"])
        self.assertTrue(fresh)

    def test_nothing_new_under_change(self):
        toks = [self.tok("overdue", 1, "1 overdue")]
        lines, fresh = self.b._notify_lines(toks, [self.b._notify_token_id(toks[0])], "change")
        self.assertFalse(fresh)

    def test_always_never_marks_and_is_always_fresh(self):
        toks = [self.tok("overdue", 1, "1 overdue")]
        lines, fresh = self.b._notify_lines(toks, [self.b._notify_token_id(toks[0])], "always")
        self.assertEqual(lines, ["1 overdue"])
        self.assertTrue(fresh)

    def test_a_changed_count_is_new(self):
        a = self.b._notify_token_id(self.tok("overdue", 1, "1 overdue"))
        c = self.b._notify_token_id(self.tok("overdue", 2, "2 overdue"))
        self.assertNotEqual(a, c)

    def test_an_age_in_the_text_is_not_a_change(self):
        a = self.tok("inbox", 1, "inbox 1 pending (oldest 22d)")
        b = self.tok("inbox", 1, "inbox 1 pending (oldest 23d)")
        self.assertEqual(self.b._notify_token_id(a), self.b._notify_token_id(b))
        lines, send = self.b._notify_lines([b], [self.b._notify_token_id(a)], "change")
        self.assertFalse(send)

    def test_a_cleared_token_is_a_change_and_the_rest_go_unmarked(self):
        over, quiet_ = self.tok("overdue", 1, "1 overdue"), self.tok("quiet", 2, "2 gone quiet")
        seen = [self.b._notify_token_id(over), self.b._notify_token_id(quiet_)]
        lines, send = self.b._notify_lines([quiet_], seen, "change")
        self.assertEqual((lines, send), (["2 gone quiet"], True))
        self.assertEqual(self.b._notify_lines([], seen, "change"), ([], False))   # clean: no send


if __name__ == "__main__":
    unittest.main()

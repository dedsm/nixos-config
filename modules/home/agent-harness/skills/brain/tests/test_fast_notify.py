"""`brain notify` and `brain health --notify`: the slot rule, the claim and the
state file, the repeat policy and its `new:` markers (fast tier: a store
directory without git, the pure slot and marking functions, and the CLI). How
a store's schedule resolves from brain.toml and local.toml is
test_fast_config.MachineLayer's; here the claim is shown to use it."""

from __future__ import annotations

import datetime
import json
import os
import re
import time
import unittest
from unittest import mock

from subprocess import DEVNULL

from fixture import SandboxCase, budget, load_brain, quiet
from workload import WorkloadCase, fm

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

    def test_the_latest_slot_is_the_newest_one_not_after_now(self):
        # 2026-12-07 is a Monday
        week = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
        for days, at, now, want in (
                (["mon"], "10:00", "2026-12-07T10:00", DT(2026, 12, 7, 10, 0)),
                (["mon"], "10:00", "2026-12-07T09:59", DT(2026, 11, 30, 10, 0)),
                (["mon"], "10:00", "2026-12-15T08:00", DT(2026, 12, 14, 10, 0)),
                (["mon", "thu"], "09:30", "2026-12-09T12:00", DT(2026, 12, 7, 9, 30)),
                (["mon", "thu"], "09:30", "2026-12-10T09:30", DT(2026, 12, 10, 9, 30)),
                (week, "00:00", "2026-12-09T00:00", DT(2026, 12, 9, 0, 0))):
            with self.subTest(days=days, at=at, now=now):
                self.assertEqual(self.b._notify_latest_slot(days, at, DT.fromisoformat(now)), want)

    def test_decide(self):
        d = self.b._notify_decide
        mon10 = (["mon"], "10:00")
        sun0230 = (["sun"], "02:30")
        # (name, last claimed slot, now, schedule, (due, slot) or due alone)
        cases = [
            ("before `at`", None, DT(2026, 12, 7, 9, 59), mon10, False),
            ("the slot", None, DT(2026, 12, 7, 10, 5), mon10, (True, DT(2026, 12, 7, 10, 0))),
            ("twice in one slot", "2026-12-07T10:00", DT(2026, 12, 7, 10, 20), mon10, False),
            ("a missed slot fires once", "2026-12-07T10:00", DT(2026, 12, 15, 8, 0), mon10,
             (True, DT(2026, 12, 14, 10, 0))),
            ("...and only once", "2026-12-14T10:00", DT(2026, 12, 15, 8, 15), mon10, False),
            ("a first run fires no slot from an earlier day", None, DT(2026, 12, 8, 11, 0),
             mon10, False),
            ("a first run fires today's slot", None, DT(2026, 12, 7, 23, 0), mon10, True),
            # 2027-03-28 is the Amsterdam spring-forward Sunday: 02:30 never happens.
            ("DST: before the skipped slot", "2027-03-21T02:30", DT(2027, 3, 28, 1, 59),
             sun0230, False),
            ("DST: the first run after it", "2027-03-21T02:30", DT(2027, 3, 28, 3, 0), sun0230,
             (True, DT(2027, 3, 28, 2, 30))),
            ("DST: once", "2027-03-28T02:30", DT(2027, 3, 28, 3, 15), sun0230, False),
        ]
        for name, last, now, sched, want in cases:
            with self.subTest(name):
                got = d(last, now, *sched)
                self.assertEqual(got if isinstance(want, tuple) else got[0], want)


class Claim(SandboxCase):
    """The CLI against a directory with no git: notify needs none."""

    def setUp(self):
        super().setUp()
        self.store = self.sb.root / "store"
        self.store.mkdir()
        self.state = self.sb.root / "state" / "brain" / "notify.json"

    def env(self, now):
        return {"BRAIN_DIR": str(self.store), "BRAIN_TEST": "1", "BRAIN_NOW": now}

    def claim(self, now, tz=None):
        return self.sb.brain("notify", "--claim",
                             extra={**self.env(now), **({"TZ": tz} if tz else {})})

    def status(self, now="2026-12-08T12:00"):
        return self.sb.brain("notify", "--status", extra=self.env(now))

    def local(self, text):
        p = self.sb.root / "config" / "brain" / "local.toml"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def test_the_claim_follows_the_slot_rule(self):
        # the built-in schedule: Mondays at 10:00 (2026-12-07 is a Monday)
        for now, code in (("2026-12-01T11:00", 3),       # a first run on a day not in the list
                          ("2026-12-07T09:59", 3),       # before `at`
                          ("2026-12-07T10:05", 0),
                          ("2026-12-07T10:20", 3),       # twice in one slot
                          ("2026-12-15T08:00", 0),       # a missed slot fires once
                          ("2026-12-15T08:15", 3)):
            with self.subTest(now=now):
                self.assertEqual(self.claim(now).returncode, code)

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

    @budget(0.5, "nine in-process `notify` and `config` runs over four configurations")
    def test_the_claim_takes_its_schedule_from_the_config(self):
        mine = f'[stores."{self.store.resolve()}".notify]\n'
        brain_toml = self.store / "brain.toml"

        def fresh(brain=None, local=None):
            for p in (brain_toml, self.state, self.sb.root / "config" / "brain" / "local.toml"):
                p.unlink(missing_ok=True)
            if brain is not None:
                brain_toml.write_text(brain, encoding="utf-8")
            if local is not None:
                self.local(local)
        with self.subTest("brain.toml's schedule, then local.toml's"):
            fresh('[notify]\ndays = ["tue"]\nat = "09:30"\n')
            self.assertEqual(self.claim("2026-12-07T10:05").returncode, 3)      # Mon: not a day
            self.assertEqual(self.claim("2026-12-08T09:31").returncode, 0)      # Tue
            self.local(mine + 'days = ["wed"]\n')
            self.assertEqual(self.claim("2026-12-09T09:31").returncode, 0)      # local.toml wins
        with self.subTest("disabled in local.toml, even with brain.toml broken"):
            fresh(local=mine + "enabled = false\n")
            self.assertEqual(self.claim("2026-12-07T10:05").returncode, 3)
            brain_toml.write_text('[notify]\nbogus = 1\n', encoding="utf-8")
            self.assertEqual(self.claim("2026-12-07T10:05").returncode, 3)
        with self.subTest("an invalid brain.toml: the built-in schedule, and it still claims"):
            fresh('[notify]\ndays = ["tue"]\nbogus = 1\n')
            self.assertEqual(self.claim("2026-12-01T09:31").returncode, 3)      # Tue: built-in is Mon
            r = self.claim("2026-12-07T10:05")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(self.claim("2026-12-07T10:06").returncode, 3)      # and it did claim
        with self.subTest("another store's broken table changes nothing here"):
            fresh('[notify]\ndays = ["tue"]\nat = "09:30"\n',
                  '[stores."/some/other/store".notify]\nat = "9:30"\n')
            r = self.claim("2026-12-08T09:31")
            self.assertEqual(r.returncode, 0, r.stderr)
            status = quiet(self.status("2026-12-08T09:32").stdout)
            self.assertIn("schedule:      tue at 09:30", status)
            self.assertIn('stores."/some/other/store": notify.at', status)
            config = quiet(self.sb.brain("config", extra=self.env("2026-12-08T09:32")).stdout)
            self.assertRegex(config, r"notify\.days\s+\[?\"?tue")

    @budget(0.5, "two in-process runs for each of five bad state files, and `health --notify`")
    def test_a_bad_state_file_is_an_error_and_stays(self):
        store = str(self.store.resolve())
        bad_slot = json.dumps({"schema": 1, "stores": {store: {"claimed_slot": "next monday"}}})
        cases = [
            ("garbage", "garbage\n", None),
            ("not JSON", "{", None),
            ("sent must hold ids", json.dumps({"schema": 1, "stores": {store: {"sent": [{}]}}}),
             None),
            ("a claimed slot that is not a date-time", bad_slot,
             f"brain notify: {self.state}: not a brain notify state file — delete it to start over"),
        ]
        self.state.parent.mkdir(parents=True)
        for name, text, says in cases:
            with self.subTest(name):
                self.state.write_text(text, encoding="utf-8")
                for r in (self.claim("2026-12-07T10:05"), self.status()):
                    self.assertEqual((r.returncode, r.stdout), (1, ""))
                    self.assertIn(says or "notify.json", r.stderr)
                self.assertEqual(self.state.read_text(encoding="utf-8"), text)   # not overwritten
        with self.subTest("health --notify under repeat = change: its internal error, 2"):
            # health --notify reads and writes the state then: a corrupt file is
            # health's internal error (nothing on stdout), which the notify
            # wrapper reports instead of a silent or partial message.
            (self.store / "brain.toml").write_text('[notify]\nrepeat = "change"\n',
                                                   encoding="utf-8")
            self.state.write_text("{", encoding="utf-8")
            r = self.sb.brain("health", "--no-fetch", "--notify",
                              extra=self.env("2026-12-07T10:05"))
            self.assertEqual((r.returncode, r.stdout), (2, ""))
            self.assertIn("brain health: internal error: RuntimeError: ", r.stderr)
            self.assertIn("notify.json: not valid JSON", r.stderr)
            self.assertEqual(self.state.read_text(encoding="utf-8"), "{")
        with self.subTest("an unreadable state file"):
            self.state.unlink()
            self.state.mkdir()                 # a directory: unreadable, even as root
            for r in (self.claim("2026-12-07T10:05"), self.status()):
                self.assertEqual((r.returncode, r.stdout), (1, ""))
                self.assertRegex(quiet(r.stderr),
                                 rf"^brain notify: {re.escape(str(self.state))}: cannot be read: ")
            self.assertTrue(self.state.is_dir())
            self.assertEqual(sorted(p.name for p in self.state.parent.iterdir()),
                             ["notify.json", "notify.lock"])

    def test_the_state_and_the_status(self):
        self.assertEqual(self.claim("2026-12-07T10:05").returncode, 0)
        with self.subTest("the state is keyed by store and written atomically"):
            data = json.loads(self.state.read_text(encoding="utf-8"))
            self.assertEqual(data["stores"][str(self.store.resolve())]["claimed_slot"],
                             "2026-12-07T10:00")
            self.assertEqual([p.name for p in self.state.parent.iterdir() if p.suffix == ".tmp"],
                             [])
        with self.subTest("the status"):
            r = self.status()
            self.assertEqual(r.returncode, 0, r.stderr)
            out = quiet(r.stdout)
            for needle in ("enabled", "mon", "10:00", "2026-12-07T10:00", "2026-12-14T10:00",
                           "notify.json"):
                self.assertIn(needle, out)

    @budget(1.5, "four real CLI processes racing for one claim")
    def test_concurrent_claims_give_exactly_one_zero(self):
        procs = [self.sb.popen(self.sb.brain_argv("notify", "--claim"),
                               extra=self.env("2026-12-21T10:01"), stdout=DEVNULL, stderr=DEVNULL)
                 for _ in range(4)]
        codes = sorted(p.wait(timeout=60) for p in procs)
        self.assertEqual(codes, [0, 3, 3, 3])

    def test_usage_and_internal_errors(self):
        with self.subTest("a mode is required"):
            r = self.sb.brain("notify", extra={"BRAIN_DIR": str(self.store)})
            self.assertNotEqual(r.returncode, 0)
        with self.subTest("any other failure exits one and says what"):
            def boom(b):
                def raiser(*a, **k):
                    raise KeyError("simulated")
                b._notify_decide = raiser
            r = self.sb.brain("notify", "--claim", setup=boom, extra=self.env("2026-12-07T10:05"))
            self.assertEqual((r.returncode, r.stdout), (1, ""))
            self.assertEqual(quiet(r.stderr), "brain notify: KeyError: 'simulated'\n")
            self.assertFalse(self.state.exists())


class Marks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = load_brain()

    @staticmethod
    def tok(key, count, detail):
        return {"key": key, "count": count, "detail": detail}

    def test_the_lines_and_whether_to_send(self):
        over, inbox = self.tok("overdue", 1, "1 overdue"), self.tok("inbox", 3, "3 inbox")
        gone = self.tok("quiet", 2, "2 gone quiet")
        aged = (self.tok("inbox", 1, "inbox 1 pending (oldest 22d)"),
                self.tok("inbox", 1, "inbox 1 pending (oldest 23d)"))
        # (name, tokens, tokens seen last time, repeat, (lines, send))
        cases = [
            ("only tokens not seen before are marked", [over, inbox], [over], "change",
             (["1 overdue", "new: 3 inbox"], True)),
            ("nothing new under change", [over], [over], "change", (["1 overdue"], False)),
            ("always never marks and always sends", [over], [over], "always",
             (["1 overdue"], True)),
            ("an age in the text is not a change", [aged[1]], [aged[0]], "change",
             (["inbox 1 pending (oldest 23d)"], False)),
            ("a cleared token is a change, the rest go unmarked", [gone], [over, gone], "change",
             (["2 gone quiet"], True)),
            ("all clear: nothing to send", [], [over, gone], "change", ([], False)),
        ]
        for name, toks, seen, repeat, want in cases:
            with self.subTest(name):
                ids = [self.b._notify_token_id(t) for t in seen]
                self.assertEqual(tuple(self.b._notify_lines(toks, ids, repeat)), want)

    def test_a_token_id_is_its_key_and_count(self):
        tid = self.b._notify_token_id
        self.assertNotEqual(tid(self.tok("overdue", 1, "1 overdue")),
                            tid(self.tok("overdue", 2, "2 overdue")))
        self.assertEqual(tid(self.tok("inbox", 1, "inbox 1 pending (oldest 22d)")),
                         tid(self.tok("inbox", 1, "inbox 1 pending (oldest 23d)")))


class HealthNotify(WorkloadCase):
    """`brain health --notify` end to end: workload first, the repeat policy,
    `new:` markers, and the state file. The activity clock is given as ok, so
    the only tokens are the ones a test makes."""

    day = "2026-12-07"

    def setUp(self):
        super().setUp()
        del self.env["BRAIN_TODAY"]                     # each run names BRAIN_NOW instead

    def notify(self, now):
        code, out, err = self.inproc("health", "--notify", "--no-fetch", clock_ok=True,
                                     extra={"BRAIN_NOW": now})
        self.assertIn(code, (0, 1), err)
        return code, quiet(out)

    def capture(self):
        code, _, err = self.inproc("capture", "something", extra={"BRAIN_NOW": "2026-12-07T09:00"})
        self.assertEqual(code, 0, err)

    @budget(0.8, "nine in-process `health --notify` runs, each one step of the sequence")
    def test_the_repeat_policy_over_a_sequence_of_runs(self):
        now = "2026-12-29T09:%02d"
        self.put("projects/o1.md", fm("O1", due="2026-12-20"))
        with self.subTest("always (the default): every token, every time, nothing marked"):
            first = self.notify(now % 30)
            self.assertEqual(first[0], 1)
            self.assertIn("overdue", first[1])
            self.assertFalse([ln for ln in first[1].splitlines() if ln.startswith("new:")])
            self.assertEqual(self.notify(now % 31), first)
        # what those runs sent is recorded too: start the change policy afresh
        (self.sb.root / "state" / "brain" / "notify.json").unlink(missing_ok=True)
        self.config('[notify]\nrepeat = "change"\n')
        steps = [
            # (step, change to the store before the run, exit code, check of the lines)
            ("change: the first run sends", None, 1, lambda ls: any("overdue" in x for x in ls)),
            ("change: an identical run sends nothing", None, 0, lambda ls: ls == []),
            ("change: a new token is marked, the old one is not", self.capture, 1,
             lambda ls: any(x.startswith("new: inbox") for x in ls)
             and not any("overdue" in x and x.startswith("new:") for x in ls)),
            ("change: a token that clears while another remains is a change",
             lambda: self.put("projects/o1.md", fm("O1", "project", "done", due="2026-12-20")),
             1, lambda ls: any(x.startswith("inbox ") for x in ls)
             and not any("overdue" in x or x.startswith("new:") for x in ls)),
            ("change: then nothing", None, 0, lambda ls: ls == []),
            ("change: a token that clears and returns is new again",
             lambda: self.put("projects/o2.md", fm("O2", due="2026-12-20")), 1,
             lambda ls: ls[0].startswith("new:") and "overdue" in ls[0]),
        ]
        for n, (step, change, code, check) in enumerate(steps, 32):
            with self.subTest(step):
                if change:
                    change()
                got, out = self.notify(now % n)
                self.assertEqual(got, code, f"{step}: {out}")
                self.assertTrue(check(out.splitlines()), f"{step}: {out}")
            if n == 32:
                with self.subTest("the state file holds no token text"):
                    state = self.sb.root / "state" / "brain" / "notify.json"
                    text = state.read_text(encoding="utf-8")
                    self.assertNotIn("overdue", text)
                    self.assertIn(str(self.store.resolve()), json.loads(text)["stores"])

    @budget(0.4, "a capture and three in-process `health --notify` runs")
    def test_an_age_that_moves_is_not_a_change(self):
        # Weekday slots, one inbox line and nothing else changing: the inbox
        # token's text carries its age ("oldest 22d", then "23d"), which must
        # not make every day's notification new again.
        self.config('[notify]\ndays = ["mon", "tue", "wed", "thu", "fri"]\nat = "09:30"\n'
                    'repeat = "change"\n')
        self.capture()
        code, out = self.notify("2026-12-29T09:32")
        self.assertEqual(code, 1)
        self.assertIn("new: inbox 1 pending (oldest 22d)", out)
        for day in ("2026-12-30", "2026-12-31"):
            self.assertEqual(self.notify(day + "T09:32"), (0, ""), day)


if __name__ == "__main__":
    unittest.main()

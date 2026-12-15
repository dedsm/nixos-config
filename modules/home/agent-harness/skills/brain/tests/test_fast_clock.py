"""The single clock: BRAIN_TODAY / BRAIN_NOW / BRAIN_TEST_SEED, honoured only
under BRAIN_TEST=1, and the gate's refusal while any of them is set; and the
activity clock's budget, lifted under BRAIN_TEST=1 unless
BRAIN_TEST_CLOCK_BUDGET names one."""

from __future__ import annotations

import ast
import contextlib
import datetime
import io
import os
import random
import re
import shutil
import unittest
from unittest import mock

from fixture import BRAIN_PY, TEMPLATES, SandboxCase, budget, calls_by_function, load_brain, parsed

DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
REAL = object()         # the expected date: the real one, sampled around the call


def load_with(case: unittest.TestCase, env: dict):
    """A fresh brain module under os.environ without the caller's clock
    variables, plus `env` (restored when `case` ends)."""
    clean = {k: v for k, v in os.environ.items()
             if k not in ("BRAIN_TEST", "BRAIN_TODAY", "BRAIN_NOW", "BRAIN_TEST_SEED",
                          "BRAIN_TEST_CLOCK_BUDGET", "BRAIN_TEST_ALLOW_COMMIT")}
    clean.update(env)
    patcher = mock.patch.dict(os.environ, clean, clear=True)
    patcher.start()
    case.addCleanup(patcher.stop)
    return load_brain()


class ClockOverride(SandboxCase):
    def test_brain_today_under_each_environment(self):
        """`brain today`: (environment, the date it prints or REAL, what stderr
        says once, what it never says). A malformed or disagreeing override is
        an error with nothing on stdout."""
        on = {"BRAIN_TEST": "1"}
        cases = [
            ("BRAIN_TODAY ignored without BRAIN_TEST", {"BRAIN_TODAY": "2030-01-01"}, REAL,
             ["BRAIN_TODAY ignored (set BRAIN_TEST=1)"], "clock overridden"),
            ("BRAIN_NOW, the seed and the budget ignored without BRAIN_TEST",
             {"BRAIN_NOW": "2030-01-02T08:00", "BRAIN_TEST_SEED": "7",
              "BRAIN_TEST_CLOCK_BUDGET": "0.5"}, REAL,
             ["BRAIN_NOW ignored (set BRAIN_TEST=1)", "BRAIN_TEST_SEED ignored (set BRAIN_TEST=1)",
              "BRAIN_TEST_CLOCK_BUDGET ignored (set BRAIN_TEST=1)"], "clock overridden"),
            ("BRAIN_TODAY", {**on, "BRAIN_TODAY": "2030-01-01"}, "2030-01-01",
             ["clock overridden"], None),
            ("BRAIN_NOW alone drives today", {**on, "BRAIN_NOW": "2030-01-02T08:00"},
             "2030-01-02", ["clock overridden"], None),
            ("agreeing overrides", {**on, "BRAIN_TODAY": "2030-01-02",
                                    "BRAIN_NOW": "2030-01-02T23:59"}, "2030-01-02", [], None),
            ("BRAIN_TEST alone is the real clock", on, REAL, [], "clock overridden"),
        ]
        for name, extra, want, once, never in cases:
            with self.subTest(name):
                before = datetime.date.today().isoformat()
                r = self.sb.brain("today", extra=extra)
                after = datetime.date.today().isoformat()
                self.assertEqual(r.returncode, 0, r.stderr)
                if want is REAL:
                    self.assertRegex(r.stdout.strip(), DATE)
                    self.assertIn(r.stdout.strip(), {before, after})
                else:
                    self.assertEqual(r.stdout.strip(), want)
                for text in once:
                    self.assertEqual(r.stderr.count(text), 1, text)
                if never:
                    self.assertNotIn(never, r.stderr)
        for name, extra, why in (
                ("disagreeing overrides", {"BRAIN_TODAY": "2030-01-01",
                                           "BRAIN_NOW": "2030-01-02T08:00"},
                 "BRAIN_TODAY and BRAIN_NOW disagree"),
                ("a month that does not exist", {"BRAIN_TODAY": "2030-13-01"}, "BRAIN_TODAY"),
                ("a word for a date", {"BRAIN_TODAY": "soon"}, "BRAIN_TODAY"),
                ("a word for a time", {"BRAIN_NOW": "yesterday"}, "BRAIN_NOW")):
            with self.subTest(name):
                r = self.sb.brain("today", extra={**on, **extra})
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual(r.stdout, "")
                self.assertIn(why, r.stderr)

    def test_the_writers_date_by_the_clock(self):
        store = self.sb.root / "s"
        (store / "raw").mkdir(parents=True)
        with self.subTest("capture stamps from BRAIN_NOW"):
            r = self.sb.brain("capture", "an example capture",
                              extra={"BRAIN_DIR": str(store), "BRAIN_TEST": "1",
                                     "BRAIN_NOW": "2030-01-02T08:05"})
            self.assertEqual(r.returncode, 0, r.stderr)
            (written,) = (store / "raw" / "inbox").glob("*.md")
            self.assertTrue(written.name.startswith("2030-01-02-0805-e-"), written.name)
            self.assertIn("captured: 2030-01-02 08:05\n", written.read_text(encoding="utf-8"))
        with self.subTest("snooze counts from BRAIN_TODAY"):
            here = self.sb.home / "example-dir"
            here.mkdir()
            r = self.sb.brain("snooze", "--dir", here, "--days", "3",
                              extra={"BRAIN_DIR": str(store), "BRAIN_TEST": "1",
                                     "BRAIN_TODAY": "2030-01-01"})
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("until 2030-01-04", r.stdout)


class InProcessClock(unittest.TestCase):
    def test_today_and_now_come_from_the_overrides(self):
        with self.subTest("days_since counts from BRAIN_TODAY"):
            b = load_with(self, {"BRAIN_TEST": "1", "BRAIN_TODAY": "2030-01-11"})
            self.assertEqual(b.days_since("2030-01-01"), 10)
            self.assertEqual(b._today(), datetime.date(2030, 1, 11))
        with self.subTest("with BRAIN_TODAY alone, now is a stable noon"):
            class NoWallClock(datetime.datetime):
                @classmethod
                def now(cls, tz=None):
                    raise AssertionError("the wall clock was read")

                @classmethod
                def today(cls):
                    raise AssertionError("the wall clock was read")
            with mock.patch.object(datetime, "datetime", NoWallClock):
                first = b._now()
                second = b._now()
            self.assertEqual(first, datetime.datetime(2030, 1, 11, 12, 0))
            self.assertEqual(second, first)
        with self.subTest("BRAIN_NOW"):
            b = load_with(self, {"BRAIN_TEST": "1", "BRAIN_NOW": "2030-01-02T08:00"})
            self.assertEqual(b._now(), datetime.datetime(2030, 1, 2, 8, 0))

    def test_the_activity_clock_budget_is_lifted_under_brain_test(self):
        """A machine's load must not decide a test's result: under BRAIN_TEST=1
        the clock's budget is lifted unless BRAIN_TEST_CLOCK_BUDGET names one;
        a full build (None) stays unlimited; a bad value is an error."""
        b = load_with(self, {})
        self.assertEqual(b._clock_budget(b.ACTIVITY_BUDGET), b.ACTIVITY_BUDGET)
        b = load_with(self, {"BRAIN_TEST_CLOCK_BUDGET": "0.5"})          # ignored without
        self.assertEqual(b._clock_budget(b.ACTIVITY_BUDGET), b.ACTIVITY_BUDGET)
        b = load_with(self, {"BRAIN_TEST": "1"})
        self.assertIsNone(b._clock_budget(b.ACTIVITY_BUDGET))
        b = load_with(self, {"BRAIN_TEST": "1", "BRAIN_TEST_CLOCK_BUDGET": "0.5"})
        self.assertEqual(b._clock_budget(b.ACTIVITY_BUDGET), 0.5)
        self.assertIsNone(b._clock_budget(None))
        for bad in ("0", "-1", "soon"):
            b = load_with(self, {"BRAIN_TEST": "1", "BRAIN_TEST_CLOCK_BUDGET": bad})
            with self.subTest(bad=bad), contextlib.redirect_stderr(io.StringIO()) as err, \
                    self.assertRaises(SystemExit):
                b._clock_budget(b.ACTIVITY_BUDGET)
            self.assertIn("BRAIN_TEST_CLOCK_BUDGET", err.getvalue())

    def test_the_random_source(self):
        with self.subTest("BRAIN_TEST_SEED makes it reproducible"):
            b1 = load_with(self, {"BRAIN_TEST": "1", "BRAIN_TEST_SEED": "42"})
            first = [b1._random().random() for _ in range(3)]
            b2 = load_brain()
            self.assertEqual(first, [b2._random().random() for _ in range(3)])
            self.assertIs(b2._random(), b2._random())
        for name, env in (("no seed is secrets", {"BRAIN_TEST": "1"}),
                          ("the seed is ignored without BRAIN_TEST", {"BRAIN_TEST_SEED": "42"})):
            with self.subTest(name):
                self.assertIsInstance(load_with(self, env)._random(), random.SystemRandom)


# Wall-clock reads in the `time` module. monotonic/perf_counter/sleep measure
# intervals and stay allowed; localtime/gmtime/ctime/asctime/strftime are
# reads only without the explicit time argument that makes them conversions
# (a conversion of time.time() is caught at the inner call).
_TIME_ALWAYS = ("time", "time_ns")
_TIME_NO_ARG = {"localtime": 1, "gmtime": 1, "ctime": 1, "asctime": 1, "strftime": 2}


def reads_clock(call: ast.Call) -> bool:
    f = call.func
    if not isinstance(f, ast.Attribute):
        return False
    owner = ast.unparse(f.value).split(".")[-1]
    if owner in ("date", "datetime"):
        return f.attr in ("today", "now", "utcnow")
    if owner == "time":
        return f.attr in _TIME_ALWAYS or (
            f.attr in _TIME_NO_ARG and len(call.args) < _TIME_NO_ARG[f.attr])
    return False


class StaticScans(unittest.TestCase):
    """brain.py, parsed once: nothing reads the system clock but `_now` (and
    `_today` through it), and every commit-recording git verb passes `_run`'s
    test-clock guard before it can spawn."""

    @budget(1.5, "parses brain.py (about 15k lines) once for its four scans")
    def test_one_clock_and_one_commit_chokepoint(self):
        tree = parsed(BRAIN_PY)
        with self.subTest("the clock is read only in _now"):
            sites = calls_by_function(BRAIN_PY, reads_clock)
            self.assertEqual([s for s in sites if s[0] != "_now"], [],
                             "system clock read outside _now")
            self.assertTrue(sites, "_now must read the system clock")
        with self.subTest("no clock name is imported bare"):
            # `from time import time` or `import datetime as dt` would hide a read
            bad = []
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module in ("time", "datetime"):
                    bad.append((node.lineno, ast.unparse(node)))
                elif isinstance(node, ast.Import):
                    bad += [(node.lineno, ast.unparse(node)) for a in node.names
                            if a.name in ("time", "datetime") and a.asname]
            self.assertEqual(bad, [])
        with self.subTest("_run guards before it spawns"):
            # with test_fast_run proving _run the only spawner, no git commit
            # literal anywhere in brain.py can reach a process unguarded
            refuse = [ln for fn, ln in calls_by_function(
                BRAIN_PY, lambda c: getattr(c.func, "id", None) == "_refuse_test_clock")
                if fn == "_run"]
            spawn = [ln for fn, ln in calls_by_function(
                BRAIN_PY, lambda c: getattr(c.func, "attr", None) == "run"
                and getattr(getattr(c.func, "value", None), "id", None) == "subprocess")
                if fn == "_run"]
            self.assertTrue(refuse and spawn)
            self.assertLess(max(refuse), min(spawn))
        with self.subTest("commit verbs reach only the git wrappers, which all end in _run"):
            verbs = load_brain().GIT_COMMIT_VERBS
            wrappers = {"_git_store", "_git", "git"}
            bad = []
            for node in ast.walk(tree):
                if (isinstance(node, ast.Call) and node.args
                        and isinstance(node.args[0], ast.Constant) and node.args[0].value in verbs
                        and getattr(node.func, "id", None) not in wrappers
                        and getattr(node.func, "attr", None) != "add_parser"):
                    bad.append((node.lineno, ast.unparse(node)[:60]))
            self.assertEqual(bad, [])

    def test_the_clock_scan_sees_what_it_claims(self):
        reads = ["time.time()", "time.time_ns()", "time.localtime()", "time.gmtime()",
                 "time.ctime()", "time.asctime()", "time.strftime('%H')",
                 "datetime.datetime.fromtimestamp(time.time())", "datetime.date.today()",
                 "datetime.datetime.utcnow()"]
        conversions = ["time.monotonic()", "time.perf_counter()", "time.sleep(1)",
                       "time.localtime(0)", "time.strftime('%H', t)",
                       "datetime.datetime.fromtimestamp(st.st_mtime)"]
        for src, hit in [(s, True) for s in reads] + [(s, False) for s in conversions]:
            with self.subTest(src=src):
                calls = [n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Call)]
                self.assertEqual(any(reads_clock(c) for c in calls), hit)


class GateRefusesTestClock(SandboxCase):
    """The refusal happens before any git call, so it is checkable without git."""

    VARS = ({"BRAIN_TEST": "1"}, {"BRAIN_TODAY": "2030-01-01"},
            {"BRAIN_NOW": "2030-01-02T08:00"}, {"BRAIN_TEST_SEED": "1"},
            {"BRAIN_TEST": "1", "BRAIN_TODAY": "2030-01-01"})

    def test_every_committing_verb_refuses_each_clock_variable(self):
        store = self.sb.root / "s"
        (store / ".git").mkdir(parents=True)
        # check and commit with the sandbox's (absent) store; sync with one to write to
        for args, where in ((("check", "--staged"), {}),
                            (("commit", "-m", "raw: 1 file", "raw/x.md"), {}),
                            (("sync",), {"BRAIN_DIR": str(store)})):
            for extra in self.VARS:
                with self.subTest(verb=args[0], env=extra):
                    r = self.sb.brain(*args, extra={**where, **extra})
                    self.assertEqual(r.returncode, 1)
                    self.assertIn("test clock set: refusing", r.stderr)
                    # sync refuses before it writes anything
                    self.assertEqual(sorted(p.name for p in store.iterdir()), [".git"])

    def test_what_commits_nothing_is_not_refused(self):
        with self.subTest("the allowance lifts the gate's refusal"):
            # past the refusal the gate goes on to read the staged tree, which the
            # fast tier's stubbed git cannot give: that failure proves the gate ran
            r = self.sb.brain("check", "--staged", extra={"BRAIN_TEST": "1",
                                                          "BRAIN_TEST_ALLOW_COMMIT": "1"})
            self.assertEqual(r.returncode, 1)
            self.assertNotIn("test clock set: refusing", r.stderr)
            self.assertIn("error: cannot read the staged tree: git ls-files", r.stderr)
            # G7 and the raw/ rule read the staged diff too, and fail closed on it
            self.assertIn("error: cannot read the staged tree: git diff --cached", r.stderr)
            self.assertIn("brain check: 4 error(s)", r.stderr)
        with self.subTest("sync --dry-run"):
            store = self.sb.root / "s"
            (store / ".git").mkdir(parents=True)
            r = self.sb.brain("sync", "--dry-run", extra={"BRAIN_DIR": str(store),
                                                         "BRAIN_TEST": "1"})
            self.assertEqual(r.returncode, 0, r.stderr)
        with self.subTest("check without --staged, on a clean store"):
            store = self.sb.root / "t"
            shutil.copytree(TEMPLATES, store)
            (store / ".brain-version").write_text(f"{load_brain().TEMPLATE_VERSION}\n",
                                                  encoding="utf-8")
            r = self.sb.brain("check", extra={"BRAIN_DIR": str(store), "BRAIN_TEST": "1",
                                              "BRAIN_TODAY": "2030-01-01"})
            self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)
            self.assertEqual(r.stderr,
                             "brain: clock overridden (BRAIN_TEST=1, today = 2030-01-01)\n")


class RunRefusesCommitVerbs(unittest.TestCase):
    """`_run` is the chokepoint every CLI-made commit passes: it refuses a git
    verb that records a commit under a test clock, before spawning anything."""

    def test_git_verb(self):
        b = load_with(self, {})
        cases = {("git", "-C", "/s", "commit", "-m", "store: 1 file"): "commit",
                 ("/usr/bin/git", "-c", "a.b=c", "-C", "/s", "merge"): "merge",
                 ("git", "--git-dir", "/s/.git", "--no-pager", "pull"): "pull",
                 ("git", "-C", "/s", "status"): "status",
                 ("git-crypt", "unlock"): None, ("dstask", "commit"): None, ("git",): None}
        for cmd, verb in cases.items():
            with self.subTest(cmd=cmd):
                self.assertEqual(b._git_verb(list(cmd)), verb)

    def test_commit_verbs_are_refused_without_spawning_unless_allowed(self):
        with self.subTest("every commit verb under a test clock"):
            b = load_with(self, {"BRAIN_TEST": "1", "BRAIN_TODAY": "2030-01-01"})
            with mock.patch.object(b.subprocess, "run") as spawn:
                for verb in sorted(b.GIT_COMMIT_VERBS):
                    with self.subTest(verb=verb), self.assertRaises(SystemExit):
                        b._run(["git", "-C", "/nonexistent", verb, "x"])
                spawn.assert_not_called()
        done = mock.Mock(returncode=0, stdout="", stderr="")
        for name, env, cmd in (
                ("a commit with the allowance", {"BRAIN_TEST": "1", "BRAIN_TEST_ALLOW_COMMIT": "1"},
                 ["git", "-C", "/s", "commit", "-m", "store: 1 file"]),
                ("another verb under the clock", {"BRAIN_TEST": "1"}, ["git", "-C", "/s", "status"])):
            with self.subTest(name):
                b = load_with(self, env)
                with mock.patch.object(b.subprocess, "run", return_value=done):
                    self.assertEqual(b._run(cmd).state, "ok")


if __name__ == "__main__":
    unittest.main()

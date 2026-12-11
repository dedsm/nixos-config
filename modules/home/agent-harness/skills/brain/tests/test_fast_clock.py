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

from fixture import BRAIN_PY, TEMPLATES, SandboxCase, calls_by_function, load_brain

DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ClockOverride(SandboxCase):
    def test_today_ignored_without_brain_test(self):
        before = datetime.date.today().isoformat()
        r = self.sb.brain("today", extra={"BRAIN_TODAY": "2030-01-01"})
        after = datetime.date.today().isoformat()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout.strip(), DATE)
        self.assertIn(r.stdout.strip(), {before, after})     # the real date, sampled around it
        self.assertEqual(r.stderr.count("BRAIN_TODAY ignored (set BRAIN_TEST=1)"), 1)
        self.assertNotIn("clock overridden", r.stderr)

    def test_now_and_seed_ignored_without_brain_test(self):
        before = datetime.date.today().isoformat()
        r = self.sb.brain("today", extra={"BRAIN_NOW": "2030-01-02T08:00",
                                          "BRAIN_TEST_SEED": "7",
                                          "BRAIN_TEST_CLOCK_BUDGET": "0.5"})
        after = datetime.date.today().isoformat()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(r.stdout.strip(), {before, after})
        self.assertEqual(r.stderr.count("BRAIN_NOW ignored (set BRAIN_TEST=1)"), 1)
        self.assertEqual(r.stderr.count("BRAIN_TEST_SEED ignored (set BRAIN_TEST=1)"), 1)
        self.assertEqual(r.stderr.count("BRAIN_TEST_CLOCK_BUDGET ignored (set BRAIN_TEST=1)"), 1)

    def test_today_override(self):
        r = self.sb.brain("today", extra={"BRAIN_TEST": "1", "BRAIN_TODAY": "2030-01-01"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "2030-01-01")
        self.assertEqual(r.stderr.count("clock overridden"), 1)

    def test_now_alone_drives_today(self):
        r = self.sb.brain("today", extra={"BRAIN_TEST": "1", "BRAIN_NOW": "2030-01-02T08:00"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "2030-01-02")
        self.assertEqual(r.stderr.count("clock overridden"), 1)

    def test_agreeing_overrides(self):
        r = self.sb.brain("today", extra={"BRAIN_TEST": "1", "BRAIN_TODAY": "2030-01-02",
                                          "BRAIN_NOW": "2030-01-02T23:59"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "2030-01-02")

    def test_disagreeing_overrides_error(self):
        r = self.sb.brain("today", extra={"BRAIN_TEST": "1", "BRAIN_TODAY": "2030-01-01",
                                          "BRAIN_NOW": "2030-01-02T08:00"})
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")
        self.assertIn("BRAIN_TODAY and BRAIN_NOW disagree", r.stderr)

    def test_malformed_overrides_error(self):
        for extra in ({"BRAIN_TODAY": "2030-13-01"}, {"BRAIN_TODAY": "soon"},
                      {"BRAIN_NOW": "yesterday"}):
            with self.subTest(extra=extra):
                r = self.sb.brain("today", extra={"BRAIN_TEST": "1", **extra})
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual(r.stdout, "")
                self.assertIn(next(iter(extra)), r.stderr)

    def test_brain_test_alone_is_the_real_clock(self):
        r = self.sb.brain("today", extra={"BRAIN_TEST": "1"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout.strip(), DATE)
        self.assertNotIn("clock overridden", r.stderr)

    def test_capture_stamps_from_now(self):
        store = self.sb.root / "s"
        (store / "raw").mkdir(parents=True)
        r = self.sb.brain("capture", "an example capture",
                          extra={"BRAIN_DIR": str(store), "BRAIN_TEST": "1",
                                 "BRAIN_NOW": "2030-01-02T08:05"})
        self.assertEqual(r.returncode, 0, r.stderr)
        (written,) = (store / "raw" / "inbox").glob("*.md")
        self.assertTrue(written.name.startswith("2030-01-02-0805-e-"), written.name)
        self.assertIn("captured: 2030-01-02 08:05\n", written.read_text(encoding="utf-8"))

    def test_snooze_counts_from_today(self):
        store = self.sb.root / "s"
        store.mkdir()
        here = self.sb.home / "example-dir"
        here.mkdir()
        r = self.sb.brain("snooze", "--dir", here, "--days", "3",
                          extra={"BRAIN_DIR": str(store), "BRAIN_TEST": "1",
                                 "BRAIN_TODAY": "2030-01-01"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("until 2030-01-04", r.stdout)


class InProcessClock(unittest.TestCase):
    def _load(self, env: dict):
        clean = {k: v for k, v in os.environ.items()
                 if k not in ("BRAIN_TEST", "BRAIN_TODAY", "BRAIN_NOW", "BRAIN_TEST_SEED",
                              "BRAIN_TEST_CLOCK_BUDGET")}
        clean.update(env)
        patcher = mock.patch.dict(os.environ, clean, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        return load_brain()

    def test_days_since_uses_the_clock(self):
        b = self._load({"BRAIN_TEST": "1", "BRAIN_TODAY": "2030-01-11"})
        self.assertEqual(b.days_since("2030-01-01"), 10)
        self.assertEqual(b._today(), datetime.date(2030, 1, 11))

    def test_now_with_today_only_is_noon_and_stable(self):
        b = self._load({"BRAIN_TEST": "1", "BRAIN_TODAY": "2030-01-11"})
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

    def test_now_override(self):
        b = self._load({"BRAIN_TEST": "1", "BRAIN_NOW": "2030-01-02T08:00"})
        self.assertEqual(b._now(), datetime.datetime(2030, 1, 2, 8, 0))

    def test_the_activity_clock_budget_is_lifted_under_brain_test(self):
        """A machine's load must not decide a test's result: under BRAIN_TEST=1
        the clock's budget is lifted unless BRAIN_TEST_CLOCK_BUDGET names one;
        a full build (None) stays unlimited; a bad value is an error."""
        b = self._load({})
        self.assertEqual(b._clock_budget(b.ACTIVITY_BUDGET), b.ACTIVITY_BUDGET)
        b = self._load({"BRAIN_TEST_CLOCK_BUDGET": "0.5"})          # ignored without
        self.assertEqual(b._clock_budget(b.ACTIVITY_BUDGET), b.ACTIVITY_BUDGET)
        b = self._load({"BRAIN_TEST": "1"})
        self.assertIsNone(b._clock_budget(b.ACTIVITY_BUDGET))
        b = self._load({"BRAIN_TEST": "1", "BRAIN_TEST_CLOCK_BUDGET": "0.5"})
        self.assertEqual(b._clock_budget(b.ACTIVITY_BUDGET), 0.5)
        self.assertIsNone(b._clock_budget(None))
        for bad in ("0", "-1", "soon"):
            b = self._load({"BRAIN_TEST": "1", "BRAIN_TEST_CLOCK_BUDGET": bad})
            with self.subTest(bad=bad), contextlib.redirect_stderr(io.StringIO()) as err, \
                    self.assertRaises(SystemExit):
                b._clock_budget(b.ACTIVITY_BUDGET)
            self.assertIn("BRAIN_TEST_CLOCK_BUDGET", err.getvalue())

    def test_seed_makes_random_reproducible(self):
        b1 = self._load({"BRAIN_TEST": "1", "BRAIN_TEST_SEED": "42"})
        first = [b1._random().random() for _ in range(3)]
        b2 = load_brain()
        self.assertEqual(first, [b2._random().random() for _ in range(3)])
        self.assertIs(b2._random(), b2._random())

    def test_no_seed_is_secrets(self):
        b = self._load({"BRAIN_TEST": "1"})
        self.assertIsInstance(b._random(), random.SystemRandom)

    def test_seed_ignored_without_brain_test(self):
        b = self._load({"BRAIN_TEST_SEED": "42"})
        self.assertIsInstance(b._random(), random.SystemRandom)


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


class OnlyOneClock(unittest.TestCase):
    """No call site reads the system clock except _now (and _today through it)."""

    def test_clock_reads_only_in_now(self):
        sites = calls_by_function(BRAIN_PY, reads_clock)
        self.assertEqual([s for s in sites if s[0] != "_now"], [],
                         "system clock read outside _now")
        self.assertTrue(sites, "_now must read the system clock")

    def test_predicate_catches_time_module_reads(self):
        reads = ["time.time()", "time.time_ns()", "time.localtime()", "time.gmtime()",
                 "time.ctime()", "time.asctime()", "time.strftime('%H')",
                 "datetime.datetime.fromtimestamp(time.time())", "datetime.date.today()",
                 "datetime.datetime.utcnow()"]
        conversions = ["time.monotonic()", "time.perf_counter()", "time.sleep(1)",
                       "time.localtime(0)", "time.strftime('%H', t)",
                       "datetime.datetime.fromtimestamp(st.st_mtime)"]
        for src in reads:
            calls = [n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Call)]
            self.assertTrue(any(reads_clock(c) for c in calls), src)
        for src in conversions:
            calls = [n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Call)]
            self.assertFalse(any(reads_clock(c) for c in calls), src)

    def test_no_clock_names_imported_bare(self):
        """`from time import time` or `import datetime as dt` would hide a read
        from the predicate above."""
        bad = []
        for node in ast.walk(ast.parse(BRAIN_PY.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module in ("time", "datetime"):
                bad.append((node.lineno, ast.unparse(node)))
            elif isinstance(node, ast.Import):
                bad += [(node.lineno, ast.unparse(node)) for a in node.names
                        if a.name in ("time", "datetime") and a.asname]
        self.assertEqual(bad, [])


class GateRefusesTestClock(SandboxCase):
    """The refusal happens before any git call, so it is checkable without git."""

    VARS = ({"BRAIN_TEST": "1"}, {"BRAIN_TODAY": "2030-01-01"},
            {"BRAIN_NOW": "2030-01-02T08:00"}, {"BRAIN_TEST_SEED": "1"},
            {"BRAIN_TEST": "1", "BRAIN_TODAY": "2030-01-01"})

    def test_check_staged_refuses(self):
        for extra in self.VARS:
            with self.subTest(extra=extra):
                r = self.sb.brain("check", "--staged", extra=extra)
                self.assertEqual(r.returncode, 1)
                self.assertIn("test clock set: refusing", r.stderr)

    def test_commit_refuses(self):
        for extra in self.VARS:
            with self.subTest(extra=extra):
                r = self.sb.brain("commit", "-m", "raw: 1 file", "raw/x.md", extra=extra)
                self.assertEqual(r.returncode, 1)
                self.assertIn("test clock set: refusing", r.stderr)

    def test_allow_commit_lifts_the_refusal(self):
        """Past the refusal, the gate goes on to read the staged tree, which the
        fast tier's stubbed git cannot give: that failure proves the gate ran."""
        r = self.sb.brain("check", "--staged", extra={"BRAIN_TEST": "1",
                                                      "BRAIN_TEST_ALLOW_COMMIT": "1"})
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("test clock set: refusing", r.stderr)
        self.assertIn("error: cannot read the staged tree: git ls-files", r.stderr)
        # G7 and the raw/ rule read the staged diff too, and fail closed on it
        self.assertIn("error: cannot read the staged tree: git diff --cached", r.stderr)
        self.assertIn("brain check: 4 error(s)", r.stderr)

    def test_sync_refuses_before_writing(self):
        store = self.sb.root / "s"
        (store / ".git").mkdir(parents=True)
        for extra in self.VARS:
            with self.subTest(extra=extra):
                r = self.sb.brain("sync", extra={"BRAIN_DIR": str(store), **extra})
                self.assertEqual(r.returncode, 1)
                self.assertIn("test clock set: refusing", r.stderr)
                self.assertEqual(sorted(p.name for p in store.iterdir()), [".git"])

    def test_sync_dry_run_is_not_refused(self):
        store = self.sb.root / "s"
        (store / ".git").mkdir(parents=True)
        r = self.sb.brain("sync", "--dry-run", extra={"BRAIN_DIR": str(store),
                                                     "BRAIN_TEST": "1"})
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_plain_check_is_not_refused(self):
        """`check` without --staged commits nothing: it runs under the test
        clock and passes on a clean store."""
        store = self.sb.root / "s"
        shutil.copytree(TEMPLATES, store)
        (store / ".brain-version").write_text(f"{load_brain().TEMPLATE_VERSION}\n",
                                              encoding="utf-8")
        r = self.sb.brain("check", extra={"BRAIN_DIR": str(store), "BRAIN_TEST": "1",
                                          "BRAIN_TODAY": "2030-01-01"})
        self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)
        self.assertEqual(r.stderr, "brain: clock overridden (BRAIN_TEST=1, today = 2030-01-01)\n")


class RunRefusesCommitVerbs(unittest.TestCase):
    """`_run` is the chokepoint every CLI-made commit passes: it refuses a git
    verb that records a commit under a test clock, before spawning anything."""

    def _load(self, env: dict):
        clean = {k: v for k, v in os.environ.items()
                 if k not in ("BRAIN_TEST", "BRAIN_TODAY", "BRAIN_NOW", "BRAIN_TEST_SEED",
                              "BRAIN_TEST_ALLOW_COMMIT")}
        clean.update(env)
        patcher = mock.patch.dict(os.environ, clean, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        return load_brain()

    def test_git_verb(self):
        b = self._load({})
        cases = {("git", "-C", "/s", "commit", "-m", "store: 1 file"): "commit",
                 ("/usr/bin/git", "-c", "a.b=c", "-C", "/s", "merge"): "merge",
                 ("git", "--git-dir", "/s/.git", "--no-pager", "pull"): "pull",
                 ("git", "-C", "/s", "status"): "status",
                 ("git-crypt", "unlock"): None, ("dstask", "commit"): None, ("git",): None}
        for cmd, verb in cases.items():
            with self.subTest(cmd=cmd):
                self.assertEqual(b._git_verb(list(cmd)), verb)

    def test_commit_verbs_refused_without_spawning(self):
        b = self._load({"BRAIN_TEST": "1", "BRAIN_TODAY": "2030-01-01"})
        with mock.patch.object(b.subprocess, "run") as spawn:
            for verb in sorted(b.GIT_COMMIT_VERBS):
                with self.subTest(verb=verb), self.assertRaises(SystemExit):
                    b._run(["git", "-C", "/nonexistent", verb, "x"])
            spawn.assert_not_called()

    def test_allow_commit_and_other_verbs_pass(self):
        done = mock.Mock(returncode=0, stdout="", stderr="")
        b = self._load({"BRAIN_TEST": "1", "BRAIN_TEST_ALLOW_COMMIT": "1"})
        with mock.patch.object(b.subprocess, "run", return_value=done):
            self.assertEqual(b._run(["git", "-C", "/s", "commit", "-m", "store: 1 file"]).state, "ok")
        b = self._load({"BRAIN_TEST": "1"})
        with mock.patch.object(b.subprocess, "run", return_value=done):
            self.assertEqual(b._run(["git", "-C", "/s", "status"]).state, "ok")

    def test_run_guards_before_spawning(self):
        """Structurally: _run calls _refuse_test_clock before its one spawn,
        and test_fast_run proves _run is the only spawner — so no git commit
        literal anywhere in brain.py can reach a process unguarded."""
        refuse = [ln for fn, ln in calls_by_function(
            BRAIN_PY, lambda c: getattr(c.func, "id", None) == "_refuse_test_clock")
            if fn == "_run"]
        spawn = [ln for fn, ln in calls_by_function(
            BRAIN_PY, lambda c: getattr(c.func, "attr", None) == "run"
            and getattr(getattr(c.func, "value", None), "id", None) == "subprocess")
            if fn == "_run"]
        self.assertTrue(refuse and spawn)
        self.assertLess(max(refuse), min(spawn))

    def test_commit_literals_reach_only_git_wrappers(self):
        """Every call passing a commit verb as its first argument is one of the
        git wrappers, which all end in _run."""
        verbs = load_brain().GIT_COMMIT_VERBS
        wrappers = {"_git_store", "_git", "git"}
        bad = []
        for node in ast.walk(ast.parse(BRAIN_PY.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and node.args
                    and isinstance(node.args[0], ast.Constant) and node.args[0].value in verbs
                    and getattr(node.func, "id", None) not in wrappers
                    and getattr(node.func, "attr", None) != "add_parser"):
                bad.append((node.lineno, ast.unparse(node)[:60]))
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()

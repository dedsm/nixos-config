#!/usr/bin/env python3
"""The brain test suite's parallel runner (stdlib only, Python 3.9+).

    tests/prun.py                         every test (test_*.py), -j = all CPUs
    tests/prun.py --fast                  the fast tier only (test_fast_*.py)
    tests/prun.py test_slow_commit test_fast_day.Day   files, classes or single tests
    tests/prun.py -j 4 --strict-budget    four workers; a test over its budget fails the run

Discovers like `unittest discover -s tests`, then hands work units to a pool of
worker processes (spawned). The workers share one directory for the run
(BRAIN_TESTS_SHARED, under the run's scratch TMPDIR) where the fixture builds
brain.py's compiled code (here, before any worker starts), each template store
and the GPG keys once for the whole run: the first worker that needs one builds
it, the others wait for it and copy it. A unit is a TestCase class, or a single
test of a class expected to take longer than --split seconds, so one long class
is not the run's floor. Units go out longest first, by the times the previous
run recorded (--times, a JSON file in the user cache directory by default) or,
without them (the Nix checks pass `--times none`), by the budget a test
declares with `fixture.budget`, else an estimate per tier.

Every run prints the failures, the ten slowest tests (wall and CPU time), and
each test over its tier's budget (fast 0.2 s, slow 1 s, or the budget its
`fixture.budget` decorator names with a reason). A budget is judged on the
test's CPU time: its own process and the programs it ran and waited for (wall
time in a parallel run mostly says how many other tests were running). A
budget is a test's time on an idle machine; with more than one worker every
core is busy (lower clock speeds, shared cores), so it is judged against
LOAD_FACTOR times the budget. A test's times exclude the fixture's
once-per-process setup (`fixture.setup_seconds`, `fixture.setup_cpu`), which
lands on whichever test asks first. Over-budget tests are a warning (neither
time is deterministic) unless --strict-budget is given. Exit status 1 on any failure, error, unexpected
success, a module or name that does not load, a worker process that dies
(os._exit, a signal, the OOM killer: the unit it was running is reported), or a
run that ran no test.

The name does not match `test_*`, so discovery never collects it.
"""

from __future__ import annotations

import argparse
import atexit
import concurrent.futures as cf
import contextlib
import io
import json
import multiprocessing as mp
import multiprocessing.util
import os
import shutil
import sys
import tempfile
import time
import traceback
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))

# Per-test time budgets, seconds on an idle machine (docs/brain-skill.md,
# "Writing tests").
BUDGET = {"fast": 0.2, "slow": 1.0}
# How much slower a test may be in a parallel run than its budget: at the
# default -j (every CPU) a test's wall time is about twice an idle run's.
LOAD_FACTOR = 2.0
# Estimates for units with no recorded time: per test, by tier.
ESTIMATE = {"fast": 0.05, "slow": 0.6}


def tier(test_id: str) -> str:
    return "fast" if test_id.split(".", 1)[0].startswith("test_fast_") else "slow"


def _iter_tests(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from _iter_tests(t)
        else:
            yield t


def _is_load_error(t) -> bool:
    return type(t).__module__ in ("unittest.loader", "unittest.suite") or \
        type(t).__name__ in ("_FailedTest", "ModuleImportFailure", "_ErrorHolder")


def _worker_init(start_dir: str, marks: str) -> None:
    global _MARKS
    _MARKS = marks
    sys.path.insert(0, start_dir)
    # A pool worker leaves through os._exit, which skips atexit: run the
    # fixture's exit handlers (template stores, gpg agents) from a finalizer.
    multiprocessing.util.Finalize(None, atexit._run_exitfuncs, exitpriority=100)


_MARKS = None  # a worker's directory of started-unit marks (main's, per run)


def _setup_seconds() -> tuple:
    """(wall, CPU) seconds the fixture has spent on its once-per-process setup
    so far (0 for a suite without the fixture)."""
    fx = sys.modules.get("fixture")
    return getattr(fx, "setup_seconds", 0.0), getattr(fx, "setup_cpu", 0.0)


def _cpu() -> float:
    """CPU seconds of this process and the children it has waited for."""
    t = os.times()
    return t.user + t.system + t.children_user + t.children_system


class _Timed(unittest.TextTestResult):
    """A result that records each test's wall and CPU time (this process and
    the programs it ran), less what the fixture spent during it on setup it
    does once per process (compiling brain.py, a template store)."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.times = {}
        self.cpu = {}
        self._t0 = None

    def startTest(self, test):
        self._t0, self._c0, self._s0 = time.perf_counter(), _cpu(), _setup_seconds()
        super().startTest(test)

    def stopTest(self, test):
        super().stopTest(test)
        if self._t0 is not None:
            wall, cpu = _setup_seconds()
            self.times[test.id()] = time.perf_counter() - self._t0 - (wall - self._s0[0])
            self.cpu[test.id()] = max(0.0, _cpu() - self._c0 - (cpu - self._s0[1]))


def _budget_of(test) -> tuple:
    """(seconds, reason) the test declares with `fixture.budget`, else the tier's."""
    method = getattr(test, getattr(test, "_testMethodName", ""), None)
    declared = getattr(method, "brain_budget", None) or getattr(type(test), "brain_budget", None)
    if declared:
        return declared
    return BUDGET[tier(test.id())], None


def _run_unit(unit: tuple):
    """Run one unit in a worker. Its mark (a file named by the unit's index)
    exists while it runs: a unit whose mark outlives a dead worker is the one
    that worker was running."""
    index, key, names = unit
    mark = os.path.join(_MARKS, str(index)) if _MARKS else None
    if mark:
        open(mark, "w").close()
    t0, c0 = time.perf_counter(), _cpu()
    out = {"run": 0, "fail": [], "xpass": [], "skip": 0, "times": {}, "cpu": {}, "budgets": {}}
    try:
        suite = unittest.defaultTestLoader.loadTestsFromNames(names)
        for t in _iter_tests(suite):
            if not _is_load_error(t):
                out["budgets"][t.id()] = _budget_of(t)[0]
        res = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0,
                                      resultclass=_Timed).run(suite)
        out.update(run=res.testsRun, skip=len(res.skipped), times=res.times, cpu=res.cpu,
                   fail=[(str(t), tb) for t, tb in res.failures + res.errors],
                   xpass=[str(t) for t in res.unexpectedSuccesses])
    except BaseException:  # noqa: BLE001 — SystemExit from a setUpClass included
        out["fail"] = [(key, traceback.format_exc())]
    out["s"] = time.perf_counter() - t0
    out["c"] = _cpu() - c0
    if mark:
        os.unlink(mark)
    return key, out


def _lost(key: str, why: str) -> dict:
    return {"run": 0, "fail": [(key, why)], "xpass": [], "skip": 0, "times": {}, "cpu": {},
            "budgets": {}, "s": 0.0, "c": 0.0}


def _pool_round(units: list, jobs: int, start: str, marks: str, results: dict) -> tuple:
    """Run `units` [(index, key, ids)] on `jobs` spawned workers, filling
    `results`. Returns ([], []) when the pool survived, else (the unfinished
    units that had started, the unfinished units that had not)."""
    ctx = mp.get_context("spawn")
    ex = cf.ProcessPoolExecutor(jobs, mp_context=ctx, initializer=_worker_init,
                                initargs=(start, marks))
    broken = False
    try:
        futures = {ex.submit(_run_unit, u): u for u in units}
        for fut in cf.as_completed(futures):
            try:
                key, out = fut.result()
            except cf.BrokenExecutor:
                broken = True
                continue
            results[key] = out
            sys.stderr.write("F" if out["fail"] or out["xpass"] else ".")
            sys.stderr.flush()
    except BaseException:
        ex.shutdown(wait=False, cancel_futures=True)
        raise
    ex.shutdown(wait=True)
    if not broken:
        return [], []
    left = [u for u in units if u[1] not in results]
    started = [u for u in left if os.path.exists(os.path.join(marks, str(u[0])))]
    for u in started:
        os.unlink(os.path.join(marks, str(u[0])))
    return started, [u for u in left if u not in started]


def _run_all(units: list, jobs: int, start: str, marks: str) -> dict:
    """Every unit, on a pool of `jobs` workers. When a worker dies (os._exit,
    a signal, the OOM killer) the pool breaks and its teardown kills the other
    workers too. The unit the dead worker was running is a failure. When more
    than one unit had started, each reruns alone to tell that one from those
    the teardown cut short; the units that had not started run on a fresh
    pool. So one bad test fails the run without hiding the others."""
    results: dict = {}
    pending = units
    while pending:
        started, unstarted = _pool_round(pending, jobs, start, marks, results)
        if not started and not unstarted:
            break
        if not started:     # the pool broke before any unit started: no worker runs
            for u in unstarted:
                results[u[1]] = _lost(u[1], "a worker process died before it ran a unit")
            break
        if len(started) == 1:
            results[started[0][1]] = _lost(started[0][1], DIED)
        else:               # the pool's teardown killed the others mid-unit too
            for u in started:
                _pool_round([u], 1, start, marks, results)
                if u[1] not in results:
                    results[u[1]] = _lost(u[1], DIED)
        pending = unstarted
    return results


DIED = ("the worker process running this unit died (os._exit, a signal or the OOM "
        "killer): no result came back")


def _times_path(arg: str | None) -> str | None:
    if arg == "none":
        return None
    if arg:
        return arg
    cache = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(cache, "brain-tests", "times.json")


def _discover(start: str, pattern: str, names: list) -> tuple:
    loader = unittest.defaultTestLoader
    if names:
        ids = []
        for n in names:
            n = os.path.basename(n)
            n = n[:-3] if n.endswith(".py") else n
            ids.append(n)
        suite = loader.loadTestsFromNames(ids)
    else:
        suite = loader.discover(start, pattern=pattern, top_level_dir=start)
    tests, errors = [], []
    for t in _iter_tests(suite):
        (errors if _is_load_error(t) else tests).append(t)
    return tests, errors


def _estimate(test) -> float:
    """A test's expected seconds when no run recorded them: the budget its
    `fixture.budget` declares (what it is expected to cost), else its tier's
    estimate."""
    method = getattr(test, getattr(test, "_testMethodName", ""), None)
    declared = getattr(method, "brain_budget", None) or getattr(type(test), "brain_budget", None)
    return declared[0] if declared else ESTIMATE[tier(test.id())]


def _units(tests: list, prev: dict, split: float) -> list:
    """[(key, [test ids], expected seconds)], longest first."""
    by_class = {}
    guess = {}
    for t in tests:
        cls = t.id().rsplit(".", 1)[0]
        by_class.setdefault(cls, []).append(t.id())
        guess[t.id()] = _estimate(t)
    units = []
    for cls, ids in by_class.items():
        est = {i: prev.get(i, guess[i]) for i in ids}
        total = sum(est.values())
        if total > split and len(ids) > 1:
            units += [(i, [i], est[i]) for i in ids]
        else:
            units.append((cls, ids, total))
    units.sort(key=lambda u: -u[2])
    return units


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    ap.add_argument("names", nargs="*",
                    help="test modules (file names too), classes or tests; default: discover")
    ap.add_argument("-j", type=int, default=0, help="workers (default, or 0: every CPU)")
    ap.add_argument("-p", default="test_*.py", help="discovery pattern (default test_*.py)")
    ap.add_argument("--fast", action="store_true", help="the fast tier only (test_fast_*.py)")
    ap.add_argument("--slow", action="store_true", help="the slow tier only (test_slow_*.py)")
    ap.add_argument("--split", type=float, default=2.0,
                    help="run a class expected to take longer than this many seconds "
                         "test by test (default 2)")
    ap.add_argument("--times", help="recorded times, read for ordering and rewritten "
                                    "(default: ~/.cache/brain-tests/times.json; 'none' "
                                    "to neither read nor write)")
    ap.add_argument("--strict-budget", action="store_true",
                    help="fail the run when a test is over its time budget")
    ap.add_argument("--slowest", type=int, default=10, help="how many slowest tests to list")
    ap.add_argument("--dir", default=HERE,
                    help="the tests directory (default: the one this runner is in)")
    a = ap.parse_args(argv)
    pattern = "test_fast_*.py" if a.fast else "test_slow_*.py" if a.slow else a.p
    start = os.path.abspath(a.dir)

    # One scratch TMPDIR for the run, removed at the end, kept short: gpg-agent
    # socket paths must fit sun_path (104 bytes on macOS). The fixture builds
    # its templates and its launcher once for every worker under SHARED_ENV.
    scratch = tempfile.mkdtemp(prefix="p")
    try:
        return _main(a, start, pattern, scratch)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


# The fixture's (fixture.SHARED_ENV): a directory every worker of a run shares.
SHARED_ENV = "BRAIN_TESTS_SHARED"


def _main(a, start: str, pattern: str, scratch: str) -> int:
    os.environ["TMPDIR"] = scratch
    tempfile.tempdir = None
    os.environ[SHARED_ENV] = os.path.join(scratch, "shared")
    sys.path.insert(0, start)
    tests, load_errors = _discover(start, pattern, a.names)
    # The fixture compiles brain.py once for the whole run, here: every
    # worker loads that code object instead of compiling it again.
    launcher = getattr(sys.modules.get("fixture"), "_launcher", None)
    if tests and callable(launcher):
        launcher()
    times_file = _times_path(a.times)
    prev = {}
    if times_file and os.path.exists(times_file):
        try:
            with open(times_file, encoding="utf-8") as f:
                prev = json.load(f)
        except (OSError, ValueError):
            prev = {}
    units = _units(tests, prev, a.split)

    marks = os.path.join(scratch, ".prun-units")
    os.mkdir(marks)

    t0 = time.perf_counter()
    jobs = max(1, min(a.j or os.cpu_count() or 2, len(units) or 1))
    results = _run_all([(i, k, ids) for i, (k, ids, _) in enumerate(units)],
                       jobs, start, marks)
    wall = time.perf_counter() - t0
    sys.stderr.write("\n")

    run = sum(r["run"] for r in results.values())
    skip = sum(r["skip"] for r in results.values())
    fails = [f for r in results.values() for f in r["fail"]]
    xpass = [x for r in results.values() for x in r["xpass"]]
    times = {k: v for r in results.values() for k, v in r["times"].items()}
    budgets = {k: v for r in results.values() for k, v in r["budgets"].items()}
    cpus = {k: v for r in results.values() for k, v in r["cpu"].items()}
    for t, tb in fails:
        print("=" * 70 + f"\nFAIL: {t}\n" + "-" * 70 + f"\n{tb}")
    for t in xpass:
        print(f"UNEXPECTED SUCCESS: {t}")
    for t in load_errors:
        print(f"LOAD ERROR: {t.id()}")
        err = getattr(t, "_exception", None)
        if err is not None:
            print(f"  {err}")

    slowest = sorted(times.items(), key=lambda kv: -kv[1])[:a.slowest]
    if slowest:
        print(f"Slowest {len(slowest)} tests (wall, CPU):")
        for k, v in slowest:
            print(f"  {v:6.2f}s {cpus.get(k, 0.0):6.2f}s  {k}")
    # Judged on CPU time (the test's process and the programs it waited for):
    # wall time mostly measures how many other tests were running.
    factor = LOAD_FACTOR if jobs > 1 else 1.0
    allowed = {k: factor * budgets.get(k, BUDGET[tier(k)]) for k in cpus}
    over = sorted(((k, v, allowed[k]) for k, v in cpus.items() if v > allowed[k]),
                  key=lambda x: -x[1])
    if over:
        print(f"{'FAIL' if a.strict_budget else 'warning'}: {len(over)} test(s) over their "
              f"time budget in CPU time (fast {BUDGET['fast']}s, slow {BUDGET['slow']}s, or "
              f"`fixture.budget`; times {factor:g} with -j{jobs}):")
        for k, v, b in over:
            print(f"  {v:6.2f}s > {b:g}s  {k}")

    summed = sum(r["s"] for r in results.values())
    cpu = sum(r.get("c", 0.0) for r in results.values())
    print(f"Ran {run} tests in {wall:.1f}s with -j{jobs} ({len(units)} units, "
          f"{summed:.1f}s summed, {cpu:.1f}s CPU, skipped={skip})")
    if times_file and run:
        prev.update({k: round(v, 3) for k, v in times.items()})
        # Replaced, never rewritten in place: two runs at once (two checkouts,
        # two sessions) must not leave each other a torn file.
        tmp = f"{times_file}.{os.getpid()}.tmp"
        try:
            os.makedirs(os.path.dirname(times_file), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(prev, f, indent=0, sort_keys=True)
            os.replace(tmp, times_file)
        except OSError:
            with contextlib.suppress(OSError):
                os.remove(tmp)
    bad = bool(fails or xpass or load_errors or not run or (a.strict_budget and over))
    print("FAILED" if bad else "OK")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

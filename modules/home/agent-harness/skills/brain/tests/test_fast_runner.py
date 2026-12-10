"""tests/prun.py fails closed: a worker process that dies, or a unit that
raises SystemExit, is a failure of the run (exit 1), never a hang. Each case
runs the real runner on a throwaway suite in the sandbox."""

from __future__ import annotations

import sys
import textwrap
import unittest

from fixture import HERE, SandboxCase, budget

PRUN = HERE / "prun.py"

SUITE = textwrap.dedent('''\
    import os
    import unittest


    class Dies(unittest.TestCase):
        def test_the_worker_exits(self):
            os._exit(0)


    class Exits(unittest.TestCase):
        @classmethod
        def setUpClass(cls):
            raise SystemExit(0)

        def test_never_runs(self):
            pass


    class Fine(unittest.TestCase):
        def test_passes(self):
            pass
    ''')


@budget(0.5, "runs the real runner: an interpreter, then spawned worker processes, "
             "and a fresh pool after the one a test kills")
class DeadWorker(SandboxCase):
    def prun(self, *args):
        suite = self.sb.root / "suite"
        suite.mkdir(exist_ok=True)
        (suite / "test_cases.py").write_text(SUITE, encoding="utf-8")
        # A hang would be the bug: the timeout turns it into an error, not a stall.
        return self.sb.run([sys.executable, PRUN, "--dir", suite, "--times", "none", *args],
                           timeout=30)

    def check(self, r):
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("FAIL: test_cases.Dies\n", r.stdout)
        self.assertIn("the worker process running this unit died", r.stdout)
        self.assertIn("FAIL: test_cases.Exits\n", r.stdout)
        self.assertIn("SystemExit: 0", r.stdout)
        # The innocent test still ran and passed.
        self.assertIn("Ran 1 tests", r.stdout)
        self.assertTrue(r.stdout.rstrip().endswith("FAILED"), r.stdout)

    def test_one_worker(self):
        self.check(self.prun("-j", "1"))

    def test_a_pool(self):
        """Other units may have started when the worker died (the pool's
        teardown kills them too): each reruns alone, so only the dying one is
        reported."""
        self.check(self.prun("-j", "3"))


if __name__ == "__main__":
    unittest.main()

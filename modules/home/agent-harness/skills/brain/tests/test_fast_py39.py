"""`brain version` must run on a python without tomllib (3.9/3.10), so an old
interpreter can still report the version skew instead of crashing."""

from __future__ import annotations

import unittest

from fixture import BRAIN_PY, PYTHON, SandboxCase


class NoTomllib(SandboxCase):
    def setUp(self):
        super().setUp()
        self.stub = self.sb.root / "py39"
        self.stub.mkdir()
        (self.stub / "tomllib.py").write_text(
            'raise ImportError("tomllib is not available (simulated python 3.9)")\n',
            encoding="utf-8")
        self.extra = {"PYTHONPATH": str(self.stub)}

    def test_stub_raises(self):
        r = self.sb.run([PYTHON, "-c", "import tomllib"], extra=self.extra)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("simulated python 3.9", r.stderr)

    def test_version_runs(self):
        store = self.sb.root / "s"
        store.mkdir()
        # A real interpreter: PYTHONPATH must reach the import system.
        r = self.sb.brain("version", extra={**self.extra, "BRAIN_DIR": str(store)}, spawn=True)
        self.assertEqual(r.returncode, 1, r.stderr)          # unstamped: not current
        self.assertNotIn("Traceback", r.stderr)
        self.assertRegex(r.stdout, r"^cli v\d+, store unstamped")
        self.assertTrue(BRAIN_PY.exists())


if __name__ == "__main__":
    unittest.main()

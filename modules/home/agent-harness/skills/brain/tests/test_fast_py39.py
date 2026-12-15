"""`brain version` must run on a python without tomllib (3.9/3.10), so an old
interpreter can still report the version skew instead of crashing."""

from __future__ import annotations

import unittest

from fixture import PYTHON, SandboxCase


class NoTomllib(SandboxCase):
    def test_version_runs(self):
        stub = self.sb.root / "py39"
        stub.mkdir()
        (stub / "tomllib.py").write_text(
            'raise ImportError("tomllib is not available (simulated python 3.9)")\n',
            encoding="utf-8")
        extra = {"PYTHONPATH": str(stub)}
        with self.subTest("the stub hides tomllib from a real interpreter"):
            r = self.sb.run([PYTHON, "-c", "import tomllib"], extra=extra)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("simulated python 3.9", r.stderr)
        store = self.sb.root / "s"
        store.mkdir()
        # A real interpreter: PYTHONPATH must reach the import system.
        r = self.sb.brain("version", extra={**extra, "BRAIN_DIR": str(store)}, spawn=True)
        self.assertEqual(r.returncode, 1, r.stderr)          # unstamped: not current
        self.assertNotIn("Traceback", r.stderr)
        self.assertRegex(r.stdout, r"^cli v\d+, store unstamped")


if __name__ == "__main__":
    unittest.main()

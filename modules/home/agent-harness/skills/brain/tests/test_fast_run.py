"""`_run`, the one subprocess wrapper: ok / unavailable / timeout, never a
timeout mistaken for empty output."""

from __future__ import annotations

import ast
import os
import sys
import time
import unittest
from unittest import mock

import fake_dstask
from fixture import BRAIN_PY, SandboxCase, calls_by_function, load_brain

PY = sys.executable


class Run(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = load_brain()

    def test_ok(self):
        state, out, detail = self.b._run([PY, "-c", "print('hi')"], 10)
        self.assertEqual((state, out, detail), ("ok", "hi\n", ""))

    def test_input(self):
        r = self.b._run([PY, "-c", "import sys; print(sys.stdin.read().upper())"], 10,
                        input_text="abc")
        self.assertEqual((r.state, r.stdout), ("ok", "ABC\n"))

    def test_nonzero_exit_is_unavailable_with_detail(self):
        r = self.b._run([PY, "-c", "import sys; print('out'); sys.exit('boom')"], 10)
        state, out, detail = r
        self.assertEqual(state, "unavailable")
        self.assertIn("boom", detail)
        self.assertEqual(out, "out\n")
        self.assertEqual(r.returncode, 1)
        self.assertIn("boom", r.stderr)

    def test_missing_binary_is_unavailable(self):
        state, out, detail = self.b._run(["/nonexistent/brain-test-binary"], 10)
        self.assertEqual((state, out), ("unavailable", ""))
        self.assertIn("not found", detail)

    def test_timeout_is_reported(self):
        t0 = time.monotonic()
        r = self.b._run([PY, "-c", "import time; time.sleep(30)"], 0.5)
        state, out, detail = r
        self.assertLess(time.monotonic() - t0, 10)
        self.assertEqual(state, "timeout")
        self.assertEqual(out, "")
        self.assertIn("timed out", detail)
        self.assertIsNone(r.returncode)

    def test_git_store_check_raises(self):
        import subprocess  # noqa: PLC0415
        with mock.patch.object(self.b, "_run",
                               return_value=self.b.RunResult("unavailable", "", "x", 128, "x")):
            with self.assertRaises(subprocess.CalledProcessError):
                self.b._git_store("status", check=True)


_SUBPROCESS = ("run", "Popen", "call", "check_call", "check_output", "getoutput",
               "getstatusoutput")
_OS = ("system", "popen", "fork", "forkpty", "posix_spawn", "posix_spawnp")


def spawns(call: ast.Call) -> bool:
    f = call.func
    if not isinstance(f, ast.Attribute):
        return False
    owner = getattr(f.value, "id", None)
    if owner == "subprocess":
        return f.attr in _SUBPROCESS
    if owner == "os":
        return f.attr in _OS or f.attr.startswith(("exec", "spawn"))
    if owner == "pty":
        return f.attr in ("spawn", "fork")
    return False


class OneWrapper(unittest.TestCase):
    def test_subprocess_only_inside_run(self):
        sites = calls_by_function(BRAIN_PY, spawns)
        self.assertEqual([s for s in sites if s[0] != "_run"], [],
                         "process spawned outside _run")
        self.assertTrue(sites)

    def test_predicate_catches_every_spawner(self):
        hits = ["subprocess.run(c)", "subprocess.Popen(c)", "subprocess.getoutput(c)",
                "subprocess.getstatusoutput(c)", "os.system(c)", "os.popen(c)",
                "os.execvp(c, a)", "os.execl(c)", "os.spawnlp(m, c)", "os.posix_spawn(c, a, e)",
                "os.fork()", "pty.spawn(c)"]
        misses = ["os.path.join(a)", "os.environ.get(a)", "subprocess.CalledProcessError(1, c)"]
        for src in hits:
            self.assertTrue(spawns(ast.parse(src).body[0].value), src)
        for src in misses:
            self.assertFalse(spawns(ast.parse(src).body[0].value), src)

    def test_no_spawner_imported_bare(self):
        """`from subprocess import run` or `import os as o` would hide a spawn
        from the predicate above."""
        bad = []
        for node in ast.walk(ast.parse(BRAIN_PY.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module in ("subprocess", "pty"):
                bad.append((node.lineno, ast.unparse(node)))
            elif isinstance(node, ast.ImportFrom) and node.module == "os":
                bad += [(node.lineno, ast.unparse(node)) for a in node.names
                        if a.name in _OS or a.name.startswith(("exec", "spawn")) or a.name == "*"]
            elif isinstance(node, ast.Import):
                bad += [(node.lineno, ast.unparse(node)) for a in node.names
                        if a.name in ("subprocess", "os", "pty") and a.asname]
        self.assertEqual(bad, [])


class DstaskThroughRun(SandboxCase):
    def _open(self, mode):
        bindir = self.sb.root / f"bin-{mode}"
        fake_dstask.install(bindir, mode)
        env = {**self.sb.env, "PATH": f"{bindir}{os.pathsep}{self.sb.env.get('PATH', '')}"}
        with mock.patch.dict(os.environ, env, clear=True):
            return load_brain()._dstask_open()

    def test_json(self):
        tasks = self._open("json")
        self.assertEqual(len(tasks), 2)

    def test_failures_are_empty_for_now(self):
        # WP4 turns these into the tri-state reader; WP1 only reroutes the call.
        for mode in ("exit1", "badjson"):
            with self.subTest(mode=mode):
                self.assertEqual(self._open(mode), [])


if __name__ == "__main__":
    unittest.main()

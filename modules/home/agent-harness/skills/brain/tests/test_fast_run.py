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
from fixture import BRAIN_PY, SandboxCase, budget, calls_by_function, load_brain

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

    @budget(2, "waits out a real 0.5 s timeout of a real process")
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
    def _read(self, mode):
        bindir = self.sb.root / f"bin-{mode}"
        shim = fake_dstask.install(bindir, mode)
        env = {**self.sb.env, "BRAIN_DSTASK": str(shim)}
        with mock.patch.dict(os.environ, env, clear=True):
            b = load_brain()
            return b._dstask_read(b._default_config())

    def test_json(self):
        r = self._read("json")
        self.assertEqual((r.state, len(r.tasks)), ("ok", 2))

    def test_failures_are_unavailable_never_an_empty_list(self):
        for mode in ("exit1", "badjson"):
            with self.subTest(mode=mode):
                r = self._read(mode)
                self.assertEqual((r.state, r.tasks), ("unavailable", []))


class ToolPaths(unittest.TestCase):
    """git and dstask resolve as: environment override, baked path, PATH."""

    @classmethod
    def setUpClass(cls):
        cls.b = load_brain()

    def test_each_placeholder_appears_once_in_the_source(self):
        text = BRAIN_PY.read_text(encoding="utf-8")
        self.assertEqual(text.count("@git@"), 1)
        self.assertEqual(text.count("@dstask@"), 1)

    def test_an_unsubstituted_placeholder_counts_as_absent(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("BRAIN_GIT", None)
            os.environ.pop("BRAIN_DSTASK", None)
            self.assertEqual(self.b._tool("git"), "git")
            self.assertEqual(self.b._tool("dstask"), "dstask")

    def test_baked_then_environment(self):
        with mock.patch.object(self.b, "_GIT", "/store/x/bin/git"), \
                mock.patch.object(self.b, "_DSTASK", "/store/y/bin/dstask"):
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("BRAIN_GIT", None)
                os.environ.pop("BRAIN_DSTASK", None)
                self.assertEqual(self.b._tool("git"), "/store/x/bin/git")
                self.assertEqual(self.b._tool("dstask"), "/store/y/bin/dstask")
            with mock.patch.dict(os.environ, {"BRAIN_GIT": "/o/git", "BRAIN_DSTASK": "/o/d"}):
                self.assertEqual(self.b._tool("git"), "/o/git")
                self.assertEqual(self.b._tool("dstask"), "/o/d")

    def test_run_resolves_a_bare_git_and_dstask(self):
        script = f"#!/bin/sh\necho \"$0:$*\"\n"
        with mock.patch.dict(os.environ, {}, clear=False):
            import tempfile  # noqa: PLC0415
            with tempfile.TemporaryDirectory() as d:
                fake = os.path.join(d, "fakegit")
                with open(fake, "w", encoding="utf-8") as fh:
                    fh.write(script)
                os.chmod(fake, 0o755)
                os.environ["BRAIN_GIT"] = fake
                r = self.b._run(["git", "status", "-s"], 10)
                self.assertEqual(r.state, "ok")
                self.assertEqual(r.stdout.strip(), f"{fake}:status -s")
                # a commit verb is still recognised through the override
                os.environ.update({"BRAIN_TEST": "1", "BRAIN_TODAY": "2026-12-09"})
                os.environ.pop("BRAIN_TEST_ALLOW_COMMIT", None)
                with self.assertRaises(SystemExit):
                    self.b._run(["git", "commit", "-m", "store: 1 file"], 10)


if __name__ == "__main__":
    unittest.main()

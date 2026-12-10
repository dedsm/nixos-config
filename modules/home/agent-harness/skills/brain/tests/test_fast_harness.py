"""The test harness's own pieces: the schema checker and the fake dstask."""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

import fake_dstask
import schemacheck
from fixture import SandboxCase

SCHEMA = {
    "type": "object",
    "required": ["schema", "items"],
    "properties": {
        "schema": {"type": "string", "enum": ["brain.example/1"]},
        "count": {"type": ["integer", "null"]},
        "items": {"type": "array", "items": {
            "type": "object", "required": ["id"],
            "properties": {"id": {"type": "string"}, "ok": {"type": "boolean"}}}},
    },
}


class SchemaCheck(unittest.TestCase):
    def test_valid(self):
        doc = {"schema": "brain.example/1", "count": None, "items": [{"id": "a", "ok": True}]}
        self.assertEqual(schemacheck.check(doc, SCHEMA), [])

    def test_violations(self):
        doc = {"schema": "brain.other/1", "count": True, "items": [{"ok": 1}]}
        errs = schemacheck.check(doc, SCHEMA)
        self.assertTrue(any("$.schema" in e and "not in" in e for e in errs), errs)
        self.assertTrue(any("$.count" in e for e in errs), errs)       # bool is not integer
        self.assertTrue(any("$.items[0]" in e and "'id'" in e for e in errs), errs)
        self.assertTrue(any("$.items[0].ok" in e for e in errs), errs)

    def test_missing_required(self):
        self.assertTrue(schemacheck.check({}, SCHEMA))

    def test_unsupported_keyword_fails_closed(self):
        errs = schemacheck.check(1, {"type": "integer", "minimum": 3})
        self.assertTrue(errs and "unsupported" in errs[0])

    def run_cli(self, instance: str):
        """`schemacheck.py SCHEMA < INSTANCE`, as the acceptance blocks run it."""
        here = pathlib.Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "schema.json"
            path.write_text(json.dumps(SCHEMA))
            return subprocess.run([sys.executable, str(here / "schemacheck.py"), str(path)],
                                  input=instance, capture_output=True, text=True)

    def test_the_command_line_prints_ok_for_a_valid_document(self):
        r = self.run_cli(json.dumps({"schema": "brain.example/1", "items": []}))
        self.assertEqual((r.returncode, r.stdout), (0, "ok\n"))

    def test_the_command_line_fails_on_a_violation(self):
        r = self.run_cli("{}")
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("ok", r.stdout.split())
        self.assertIn("missing required key 'schema'", r.stdout)

    def test_the_command_line_fails_on_input_that_is_not_json(self):
        r = self.run_cli("")
        self.assertEqual(r.returncode, 1)


class FakeDstask(SandboxCase):
    def _run(self, mode, *args):
        shim = fake_dstask.install(self.sb.root / mode, mode)
        return subprocess.run([str(shim), *args], capture_output=True, text=True,
                              env={**self.sb.env, "FAKE_DSTASK_SLEEP": "5"}, timeout=2)

    def test_json(self):
        r = self._run("json", "show-open", "--")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(len(json.loads(r.stdout)), 2)

    def test_exit1(self):
        self.assertEqual(self._run("exit1").returncode, 1)

    def test_badjson(self):
        r = self._run("badjson")
        with self.assertRaises(ValueError):
            json.loads(r.stdout)

    def test_context_empty(self):
        self.assertEqual(json.loads(self._run("context-empty", "show-open").stdout), [])
        self.assertEqual(len(json.loads(self._run("context-empty", "show-open", "--").stdout)), 2)

    def test_timeout(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            self._run("timeout")

    def test_argv_log(self):
        log = self.sb.root / "argv.log"
        shim = fake_dstask.install(self.sb.root / "a", "json")
        subprocess.run([str(shim), "show-open", "--"], capture_output=True,
                       env={**self.sb.env, "FAKE_DSTASK_ARGV": str(log)}, check=True)
        self.assertEqual(json.loads(log.read_text()), ["show-open", "--"])


class FastTierHasNoTools(SandboxCase):
    """The fast tier sees no git, dstask, git-crypt or gnupg, on a dev machine
    as in the CLI's Nix build: a fast test can't pass locally and fail there."""

    def test_tools_unreachable(self):
        self.assertTrue(self.sb.fast)
        for name in ("git", "dstask", "git-crypt", "gpg"):
            with self.subTest(tool=name):
                try:
                    r = subprocess.run([name, "--version"], capture_output=True, text=True,
                                       env=self.sb.env, timeout=10)
                except FileNotFoundError:
                    continue
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("not available in the fast test tier", r.stderr)


if __name__ == "__main__":
    unittest.main()

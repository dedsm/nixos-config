"""The test harness's own pieces: the schema checker, the contract check every
`--json` CLI call gets (fixture.check_contract_output), and the fake dstask."""

from __future__ import annotations

import json
import pathlib
import sys
import unittest

import fake_dstask
import schemacheck
from fixture import SandboxCase, budget, check_contract_output, contract_errors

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


class SchemaCheck(SandboxCase):
    def test_the_checker(self):
        with self.subTest("a valid document has no errors"):
            doc = {"schema": "brain.example/1", "count": None, "items": [{"id": "a", "ok": True}]}
            self.assertEqual(schemacheck.check(doc, SCHEMA), [])
        with self.subTest("every violation is reported at its path"):
            doc = {"schema": "brain.other/1", "count": True, "items": [{"ok": 1}]}
            errs = schemacheck.check(doc, SCHEMA)
            self.assertTrue(any("$.schema" in e and "not in" in e for e in errs), errs)
            self.assertTrue(any("$.count" in e for e in errs), errs)       # bool is not integer
            self.assertTrue(any("$.items[0]" in e and "'id'" in e for e in errs), errs)
            self.assertTrue(any("$.items[0].ok" in e for e in errs), errs)
        with self.subTest("a missing required key is an error"):
            self.assertTrue(schemacheck.check({}, SCHEMA))
        with self.subTest("an unsupported keyword fails closed"):
            errs = schemacheck.check(1, {"type": "integer", "minimum": 3})
            self.assertTrue(errs and "unsupported" in errs[0])

    def test_the_command_line(self):
        """`schemacheck.py SCHEMA < INSTANCE`, as the acceptance blocks run it."""
        here = pathlib.Path(__file__).resolve().parent
        path = self.sb.root / "schema.json"
        path.write_text(json.dumps(SCHEMA))

        def run(instance):
            return self.sb.run([sys.executable, here / "schemacheck.py", path],
                               input_text=instance)
        with self.subTest("a valid document prints ok"):
            r = run(json.dumps({"schema": "brain.example/1", "items": []}))
            self.assertEqual((r.returncode, r.stdout), (0, "ok\n"))
        with self.subTest("a violation fails and names the key"):
            r = run("{}")
            self.assertEqual(r.returncode, 1)
            self.assertNotIn("ok", r.stdout.split())
            self.assertIn("missing required key 'schema'", r.stdout)
        with self.subTest("input that is not JSON fails"):
            self.assertEqual(run("").returncode, 1)


class ContractCheck(unittest.TestCase):
    """Every `--json` document a test's CLI call prints is checked against the
    schema its `schema` field names, before the test sees it."""

    def test_the_output_check(self):
        with self.subTest("a document breaking its contract fails the call"):
            with self.assertRaisesRegex(AssertionError, "breaks brain.inbox/1"):
                check_contract_output(["inbox", "--json"], json.dumps({"schema": "brain.inbox/1"}))
        with self.subTest("a contract with no schema file is an error, never a pass"):
            self.assertIn("no schema file", contract_errors({"schema": "brain.nothing/1"})[0])
        with self.subTest("a document naming no contract is not checked"):
            self.assertEqual(contract_errors({"schema": 1, "stores": {}}), [])
            check_contract_output(["notify", "--json"], json.dumps([1, 2]))
        with self.subTest("without --json, or with output that is not JSON, nothing is checked"):
            check_contract_output(["inbox"], json.dumps({"schema": "brain.inbox/1"}))
            check_contract_output(["inbox", "--json"], "brain: refused\n")


class FakeDstask(SandboxCase):
    def test_each_mode(self):
        def run(mode, *args, extra=None):
            shim = fake_dstask.install(self.sb.root / mode, mode)
            return self.sb.run([shim, *args], timeout=10, extra=extra)
        with self.subTest("json lists the tasks"):
            r = run("json", "show-open", "--")
            self.assertEqual(r.returncode, 0)
            self.assertEqual(len(json.loads(r.stdout)), 2)
        with self.subTest("exit1 exits 1"):
            self.assertEqual(run("exit1").returncode, 1)
        with self.subTest("badjson prints what is not JSON"):
            with self.assertRaises(ValueError):
                json.loads(run("badjson").stdout)
        with self.subTest("context-empty hides the tasks unless the context is overridden"):
            self.assertEqual(json.loads(run("context-empty", "show-open").stdout), [])
            self.assertEqual(len(json.loads(run("context-empty", "show-open", "--").stdout)), 2)
        with self.subTest("FAKE_DSTASK_ARGV logs the argv"):
            log = self.sb.root / "argv.log"
            r = run("json", "show-open", "--", extra={"FAKE_DSTASK_ARGV": str(log)})
            self.assertEqual(r.returncode, 0)
            self.assertEqual(json.loads(log.read_text()), ["show-open", "--"])


class FastTierHasNoTools(SandboxCase):
    """The fast tier sees no git, dstask, git-crypt or gnupg, on a dev machine
    as in the CLI's Nix build: a fast test can't pass locally and fail there."""

    @budget(0.3, "runs four stub programs the sandbox has just written (a new executable costs a security scan on macOS)")
    def test_tools_unreachable(self):
        self.assertTrue(self.sb.fast)
        for name in ("git", "dstask", "git-crypt", "gpg"):
            with self.subTest(tool=name):
                try:
                    r = self.sb.run([name, "--version"], timeout=10)
                except FileNotFoundError:
                    continue
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("not available in the fast test tier", r.stderr)


if __name__ == "__main__":
    unittest.main()

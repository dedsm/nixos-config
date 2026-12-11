"""Fast tier: `brain.write/1` (design v21 §1.13, lean), the result of every
write that commits: the document builder, its schema and goldens, and the refusal
codes (every code the CLI can emit is in the schema's enum and the design's
list)."""

from __future__ import annotations

import ast
import json
import os
import unittest

import schemacheck
from fixture import BRAIN_PY, HERE, SKILL, SandboxCase, load_brain, tree_bytes
from workload import WorkloadCase

GOLDEN = HERE / "golden"


def schema():
    return json.loads((SKILL / "schemas" / "brain.write.v1.json").read_text(encoding="utf-8"))


class WriteDoc(SandboxCase):
    def setUp(self):
        super().setUp()
        self.b = load_brain()

    def success(self):
        return self.b._write_doc(
            "set", ["set", "project-x", "status", "planned"], ok=True,
            paths=["projects/project-x.md"], regenerated=["index.md"],
            commit={"id": "<commit>", "message": "projects: 1 file"},
            push={"state": "skipped", "detail": None})

    def refusal(self):
        return self.b._write_doc(
            "set", ["set", "project-x", "next", "x"], ok=False,
            refusal=self.b.Refused("dirty", "projects/project-x.md has uncommitted changes "
                                   "(another session, or an edit in progress): commit or "
                                   "discard them first", "brain commit projects/project-x.md"))

    def test_the_registry_names_the_contract(self):
        self.assertEqual(self.b.CONTRACTS["brain.write"], 1)
        self.assertEqual(self.success()["schema"], "brain.write/1")

    def test_both_documents_satisfy_the_schema(self):
        for doc in (self.success(), self.refusal()):
            self.assertEqual(schemacheck.check(doc, schema()), [])

    def test_every_key_is_always_present(self):
        self.assertEqual(set(self.success()), set(self.refusal()))
        self.assertEqual(set(self.success()), set(schema()["required"]))
        bare = self.b._write_doc("set", ["set"], ok=True)
        self.assertEqual((bare["paths"], bare["regenerated"], bare["commit"], bare["push"],
                          bare["refusal"], bare["notes"]), ([], [], None, None, None, []))

    def test_the_documents_match_the_builders_output_in_the_goldens(self):
        """The slow tier's real documents are normalised to the same shape
        (`<commit>` for the id); these are the builder's, which must agree."""
        for name, doc in (("write.json", self.success()), ("write-refusal.json", self.refusal())):
            with self.subTest(name):
                got = json.loads(json.dumps(doc))
                want = json.loads((GOLDEN / name).read_text(encoding="utf-8"))
                self.assertEqual(set(got), set(want))
                self.assertEqual(schemacheck.check(want, schema()), [])

    def test_the_refusal_codes_are_the_designs_and_the_schemas(self):
        enum = schema()["properties"]["refusal"]["properties"]["code"]["enum"]
        self.assertEqual(list(self.b.REFUSAL_CODES), enum)

    def test_every_code_the_cli_emits_is_a_known_one(self):
        tree = ast.parse(BRAIN_PY.read_text(encoding="utf-8"))
        used = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "id", None)
                if name == "Refused" and node.args and isinstance(node.args[0], ast.Constant):
                    used.add(node.args[0].value)
                for kw in node.keywords:
                    if kw.arg in ("refusal", "code") and isinstance(kw.value, ast.Constant) \
                            and isinstance(kw.value.value, str) and name in ("die", "Refused"):
                        used.add(kw.value.value)
        self.assertTrue(used >= {"dirty", "gate", "sign", "invalid", "not_found"}, used)
        self.assertEqual(sorted(used - set(self.b.REFUSAL_CODES)), [])


class CommitFailures(SandboxCase):
    def setUp(self):
        super().setUp()
        self.b = load_brain()

    def test_a_crashed_hook_is_reported_by_the_error_line_not_the_traceback_header(self):
        err = ("Traceback (most recent call last):\n  File \"brain.py\", line 1, in <module>\n"
               "UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff\n")
        ref = self.b._commit_refusal(self.b.RunResult("unavailable", "", "exit 1", 1, err))
        self.assertEqual(ref.code, "commit")
        self.assertIn("UnicodeDecodeError", ref.message)
        self.assertNotIn("Traceback", ref.message)

    def test_a_hooks_own_message_is_still_its_first_line(self):
        ref = self.b._commit_refusal(self.b.RunResult("unavailable", "", "exit 1", 1,
                                                      "simulated: no\nmore detail\n"))
        self.assertEqual(ref.message, "git commit failed: simulated: no")

    def test_a_rollback_that_cannot_unstage_does_not_claim_the_store_is_as_it_was(self):
        b = self.b
        b._git_store = lambda *a, **k: b.RunResult("unavailable", "", "boom", 128, "fatal: boom")
        b.brain_dir = lambda: self.sb.root
        with self.assertRaises(RuntimeError) as caught:
            b._rollback({}, {}, [], ["projects/x.md"])
        self.assertIn("could not unstage", str(caught.exception))
        self.assertIn("reset -q", str(caught.exception))


class States(WorkloadCase):
    """A locked, plain or absent store answers a write with a document (exit 1)
    and touches nothing, whatever the verb."""

    def locked(self, b):
        b._crypt_state = lambda hooks=True: b.CryptState(
            "locked", "no key on this checkout", "brain encrypt --unlock (needs your GPG key)")

    def plain(self, b):
        b._crypt_state = lambda hooks=True: b.CryptState(
            "plain", "never encrypted", "brain init a new store and move the content")

    def doc(self, argv, setup, extra=None):
        before = tree_bytes(self.store)
        code, out, err = self.inproc(*argv, setup=setup, extra=extra)
        self.assertEqual(code, 1, err)
        doc = json.loads(out)
        self.assertEqual(schemacheck.check(doc, schema()), [])
        self.assertEqual(tree_bytes(self.store), before)
        return doc

    def test_a_locked_store_refuses_every_write_with_locked(self):
        for argv in (["do", "--json", "set", "x", "next", "y"],
                     ["capture", "x", "--commit", "--json"],
                     ["capture", "--drop", "e-00000000", "--json"]):
            with self.subTest(argv):
                ref = self.doc(argv, self.locked)["refusal"]
                self.assertEqual(ref["code"], "locked")
                self.assertIn("brain encrypt --unlock", ref["remedy"])

    def test_a_plain_store_refuses_every_write_with_plain(self):
        for argv in (["do", "--json", "set", "x", "next", "y"],
                     ["capture", "x", "--commit", "--json"]):
            with self.subTest(argv):
                self.assertEqual(self.doc(argv, self.plain)["refusal"]["code"], "plain")

    def test_no_store_refuses_with_a_command_to_make_one(self):
        none = self.sb.root / "none"
        doc = self.doc(["do", "--json", "set", "x", "next", "y"], None,
                       extra={"BRAIN_DIR": str(none)})
        self.assertEqual(doc["refusal"]["code"], "invalid")
        self.assertIn(f"no brain store at {none.resolve()}", doc["refusal"]["message"])

    def test_the_default_store_is_never_named_in_a_message(self):
        doc = self.doc(["do", "--json", "set", "x", "next", "y"], self.locked)
        self.assertNotIn("~/brain", json.dumps(doc))


class DeferredPush(SandboxCase):
    """`BRAIN_HOOK_PUSH=defer` (set by every writer that reports its push) keeps
    the post-commit hook from pushing; the hook still warms the activity cache."""

    def hook(self, env):
        from unittest import mock  # noqa: PLC0415
        pushes, runs = [], []
        with mock.patch.dict(os.environ, {**self.sb.env, **env}, clear=True):
            b = load_brain()
            b._post_commit_push = lambda say: pushes.append(1)
            b._run = lambda cmd, **kw: runs.append(cmd)
            self.assertEqual(b._hook_post_commit([]), 0)
        return pushes, runs

    def test_a_deferred_push_is_not_made_by_the_hook(self):
        pushes, runs = self.hook({"BRAIN_HOOK_PUSH": "defer"})
        self.assertEqual(pushes, [])
        self.assertEqual(len(runs), 1)          # the detached `activity --warm`

    def test_without_it_the_hook_pushes(self):
        pushes, _ = self.hook({})
        self.assertEqual(pushes, [1])


if __name__ == "__main__":
    unittest.main()

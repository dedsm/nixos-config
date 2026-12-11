"""Fast tier: the v21 read contracts (design v21 §1.2, §1.6–1.11) as documents:
each validates against its schema file, matches its golden for the seed
profiles, is deterministic, and keeps its shape for a locked, plain and absent
store. Regenerate the goldens after a deliberate change with
BRAIN_UPDATE_GOLDEN=1."""

from __future__ import annotations

import json
import os
import shutil
import unittest

import schemacheck
from fixture import HERE, SKILL, budget
from test_fast_actions import committed
from workload import WorkloadCase, write_profile

GOLDEN = HERE / "golden"

# name -> (argv, contract, profiles with a golden)
CASES = {
    "pages": (["pages"], "brain.pages", ("full", "minimal")),
    "page": (["page", "project-x"], "brain.page", ("full", "minimal")),
    "links": (["links", "--to", "project-x"], "brain.links", ("full",)),
    "series": (["meet", "--series"], "brain.series", ("full",)),
    "prep": (["meet", "pat-doe", "--prep"], "brain.prep", ("full",)),
    "meetings": (["meet", "pat-doe", "--list"], "brain.meetings", ("full",)),
    "reviews": (["perf", "--list"], "brain.reviews", ("full",)),
    "perf": (["perf", "review-example"], "brain.perf", ("full",)),
    "evidence": (["evidence", "--list"], "brain.evidence", ("full",)),
    "inbox": (["inbox"], "brain.inbox", ("full",)),
}


def schema(contract):
    return json.loads((SKILL / "schemas" / f"{contract}.v1.json").read_text(encoding="utf-8"))


class Contracts(WorkloadCase):
    def doc(self, argv, **kw):
        code, out, err = self.inproc(*argv, "--json", **kw)
        self.assertEqual(code, 0, f"{argv}: {err}")
        return json.loads(out)

    def locked(self, b):
        b._crypt_state = lambda hooks=True: b.CryptState(
            "locked", "no key on this checkout", "brain encrypt --unlock (needs your GPG key)")

    def plain(self, b):
        b._crypt_state = lambda hooks=True: b.CryptState(
            "plain", "never encrypted", "brain encrypt: move the store")

    @budget(1.5, "runs the ten reads of the contract table once")
    def test_each_contract_is_registered_with_a_schema_and_the_documents_name_it(self):
        self.seed("full")
        registry = self.module().CONTRACTS
        for name, (argv, contract, _) in CASES.items():
            with self.subTest(name):
                self.assertEqual(registry[contract], 1)
                doc = self.doc(argv)
                self.assertEqual(doc["schema"], f"{contract}/1")
                self.assertEqual(schemacheck.check(doc, schema(contract)), [])

    @budget(1.5, "runs each of the ten reads twice")
    def test_a_read_twice_is_the_same_but_for_generated_at(self):
        self.seed("full")
        for name, (argv, _, _) in CASES.items():
            with self.subTest(name):
                a, b = self.doc(argv), self.doc(argv)
                a.pop("generated_at", None), b.pop("generated_at", None)
                self.assertEqual(a, b)

    @budget(1.5, "runs the ten reads on two seed profiles")
    def test_the_goldens(self):
        for profile in ("full", "minimal"):
            store = self.sb.root / profile
            shutil.copytree(self.store, store)
            write_profile(store, profile)
            for name, (argv, contract, profiles) in CASES.items():
                if profile not in profiles:
                    continue
                with self.subTest(name=name, profile=profile):
                    self.golden(f"{name}{'-minimal' if profile == 'minimal' else ''}.json",
                                self.doc(argv, extra={"BRAIN_DIR": str(store)}), store)

    def test_the_inbox_of_a_writable_store_golden_holds_brains_own_actions(self):
        # the render snapshot of File this and Drop takes this document, so a change to those
        # actions (label, mnemonic, confirm, argv) shows up there
        self.seed("full")
        doc = self.doc(["inbox"], setup=committed)
        self.assertEqual(schemacheck.check(doc, schema("brain.inbox")), [])
        self.assertTrue(all(len(e["actions"]) == 2 for e in doc["entries"]))
        self.golden("inbox-committed.json", doc, self.store)

    def golden(self, name, doc, store):
        text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
        for s in sorted({str(store.resolve()), str(store)}, key=len, reverse=True):
            text = text.replace(s, "<store>")
        norm = json.loads(text)
        norm["generated_at"] = "<generated_at>"
        path = GOLDEN / name
        if os.environ.get("BRAIN_UPDATE_GOLDEN") == "1":
            path.write_text(json.dumps(norm, indent=2, ensure_ascii=False) + "\n",
                            encoding="utf-8")
        self.assertTrue(path.exists(), f"{path}: missing (BRAIN_UPDATE_GOLDEN=1 writes it)")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), norm, name)

    @budget(1.5, "runs the ten reads twice (unlocked and locked)")
    def test_a_locked_store_gives_the_same_shape_and_nothing_in_it(self):
        self.seed("full")
        for name, (argv, contract, _) in CASES.items():
            if name == "perf":              # a review's own JSON is not a store-wide read
                continue
            with self.subTest(name):
                full = self.doc(argv)
                doc = self.doc(argv, setup=self.locked)
                self.assertEqual(schemacheck.check(doc, schema(contract)), [])
                self.assertEqual(set(doc), set(full))
                self.assertEqual((doc["store"]["state"], doc["store"]["version"]),
                                 ("locked", None))
                self.assertEqual(doc["store"]["remedy"],
                                 "brain encrypt --unlock (needs your GPG key)")
                for key, value in doc.items():
                    if isinstance(value, list) and key != "groups":     # groups is a constant
                        self.assertEqual(value, [], key)

    def test_the_text_forms_refuse_a_locked_store_like_q_while_the_json_forms_answer_it(self):
        self.seed("full")
        forms = [["pages"], ["page", "project-x"], ["inbox"], ["perf", "--list"],
                 ["evidence", "--list"], ["meet", "--series"], ["meet", "pat-doe", "--prep"],
                 ["meet", "pat-doe", "--list"], ["links", "--to", "project-x"]]
        for argv in forms:
            with self.subTest(argv):
                code, out, err = self.inproc(*argv, setup=self.locked)
                self.assertEqual((code, out), (1, ""))
                self.assertIn("store is locked", err)
                code, out, err = self.inproc(*argv, "--json", setup=self.locked)
                self.assertEqual(code, 0, err)
                self.assertEqual(json.loads(out)["store"]["state"], "locked")

    def test_a_locked_page_is_null(self):
        self.seed("full")
        doc = self.doc(["page", "project-x"], setup=self.locked)
        self.assertIsNone(doc["page"])
        self.assertEqual(doc["blocks"], [])

    @budget(1.5, "runs the ten reads on a plain store")
    def test_a_plain_store_is_computed_as_normal(self):
        self.seed("full")
        for name, (argv, contract, _) in CASES.items():
            if name == "perf":
                continue
            with self.subTest(name):
                doc = self.doc(argv, setup=self.plain)
                self.assertEqual(doc["store"]["state"], "plain")
                self.assertEqual(schemacheck.check(doc, schema(contract)), [])
        self.assertTrue(self.doc(["pages"], setup=self.plain)["pages"])

    def test_no_store_gives_state_off(self):
        none = self.sb.root / "none"
        for name, (argv, contract, _) in CASES.items():
            if name == "perf":
                continue
            with self.subTest(name):
                doc = self.doc(argv, extra={"BRAIN_DIR": str(none)})
                self.assertEqual(doc["store"]["state"], "off")
                self.assertEqual(doc["store"]["remedy"], f"no brain store at {none.resolve()}: "
                                 "`brain init` or `brain clone <url>`")
                self.assertEqual(schemacheck.check(doc, schema(contract)), [])

    def test_an_internal_error_exits_two_and_prints_nothing_on_stdout(self):
        self.seed("full")

        def boom(b):
            def raiser(*a, **k):
                raise RuntimeError("simulated")
            b._pages_doc = raiser
        code, out, err = self.inproc("pages", "--json", setup=boom)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("brain pages: internal error: RuntimeError: simulated", err)


if __name__ == "__main__":
    unittest.main()

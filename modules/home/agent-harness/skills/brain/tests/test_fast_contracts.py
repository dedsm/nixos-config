"""Fast tier: the v21 read contracts (design v21 §1.2, §1.4, §1.6–1.11, §5.2)
as documents: each validates against its schema file (every `--json` call is
checked by the fixture), names a registered contract, matches its golden for
the seed profiles and reads the same twice, and keeps its shape for a locked,
plain and absent store; an internal error exits 2 with nothing on stdout.
Every golden a fast test writes is written here (the herdr mod's render
snapshots read them: `day-minimal.json`, Today of a store without series, and
`inbox-committed.json`, the Inbox with brain's own File this and Drop).
Regenerate the goldens after a deliberate change with BRAIN_UPDATE_GOLDEN=1."""

from __future__ import annotations

import json
import shutil
import unittest

from fixture import GOLDEN, TEMPLATES, assert_golden, budget
from test_fast_actions import committed
from workload import WorkloadCase, write_profile

EXAMPLES = TEMPLATES / "examples" / "modules"
EXAMPLE_NAMES = ("decisions", "home-maintenance", "project-board", "reading-list")

# name -> argv of the store-wide reads whose locked, plain and absent shapes are
# tested here (the full profile's golden is `<name>.json`).
CASES = {
    "pages": ["pages"],
    "page": ["page", "project-x"],
    "links": ["links", "--to", "project-x"],
    "series": ["meet", "--series"],
    "prep": ["meet", "pat-doe", "--prep"],
    "meetings": ["meet", "pat-doe", "--list"],
    "reviews": ["perf", "--list"],
    "evidence": ["evidence", "--list"],
    "inbox": ["inbox"],
    "modules": ["module", "--list"],
    "module-decisions": ["module", "decisions"],
}

# (golden, profile, argv, setup): every golden a fast test writes. The `full`
# store also holds the four example modules (the ui and module goldens need
# them; the others do not see them).
GOLDENS = [
    *((f"{name}.json", "full", argv, None) for name, argv in CASES.items()
      if not name.startswith("module")),
    ("perf.json", "full", ["perf", "review-example"], None),
    ("pages-minimal.json", "minimal", ["pages"], None),
    ("page-minimal.json", "minimal", ["page", "project-x"], None),
    ("inbox-committed.json", "full", ["inbox"], committed),
    ("day-minimal.json", "minimal", ["day"], None),
    ("ui.json", "full", ["ui"], None),
    ("ui-minimal.json", "minimal", ["ui"], None),
    ("modules.json", "full", ["module", "--list"], None),
    *((f"module-{n}.json", "full", ["module", n], None) for n in EXAMPLE_NAMES),
]


def locked(b):
    b._crypt_state = lambda hooks=True: b.CryptState(
        "locked", "no key on this checkout", "brain encrypt --unlock (needs your GPG key)")


def plain(b):
    b._crypt_state = lambda hooks=True: b.CryptState(
        "plain", "never encrypted", "brain encrypt: move the store")


class Contracts(WorkloadCase):
    def doc(self, argv, **kw):
        code, out, err = self.inproc(*argv, "--json", **kw)
        self.assertEqual(code, 0, f"{argv}: {err}")
        return json.loads(out)

    def profile(self, profile):
        """A store of the seed `profile` (the full one with the example modules)."""
        store = self.sb.root / profile
        if not store.exists():
            shutil.copytree(self.store, store)
            write_profile(store, profile)
            if profile == "full":
                (store / "modules").mkdir()
                for name in EXAMPLE_NAMES:
                    shutil.copy(EXAMPLES / f"{name}.toml", store / "modules")
        return store

    def use_store(self, store):
        """Every later call of this test reads `store`."""
        self.env["BRAIN_DIR"] = str(store)

    @budget(2, "reads the 21 golden documents of two seed profiles, the full ones twice")
    def test_each_document_names_a_registered_contract_matches_its_golden_and_reads_the_same(self):
        registry = self.module().CONTRACTS
        for name, profile, argv, setup in GOLDENS:
            with self.subTest(name):
                store = self.profile(profile)
                extra = {"BRAIN_DIR": str(store)}
                doc = self.doc(argv, extra=extra, setup=setup)
                contract, _, major = doc["schema"].partition("/")
                self.assertEqual(registry.get(contract), int(major), "not a registered contract")
                # (perf.json has no generated_at of its own: its golden holds the placeholder)
                assert_golden(self, name, doc, stores=(store,),
                              normalise=lambda n: {**n, "generated_at": "<generated_at>"})
                if profile == "full":
                    again = self.doc(argv, extra=extra, setup=setup)
                    doc.pop("generated_at", None), again.pop("generated_at", None)
                    self.assertEqual(again, doc, "a second read differs")

    @budget(0.5, "reads the eleven store-wide documents locked, each as JSON and as text")
    def test_a_locked_store_gives_the_same_shape_with_nothing_in_it_and_the_text_forms_refuse(self):
        self.use_store(self.profile("full"))
        for name, argv in CASES.items():
            with self.subTest(name):
                golden = json.loads((GOLDEN / f"{name}.json").read_text(encoding="utf-8"))
                doc = self.doc(argv, setup=locked)
                self.assertEqual(set(doc), set(golden))
                self.assertEqual((doc["store"]["state"], doc["store"]["version"]),
                                 ("locked", None))
                self.assertEqual(doc["store"]["remedy"],
                                 "brain encrypt --unlock (needs your GPG key)")
                for key, value in doc.items():
                    if isinstance(value, list) and key != "groups":     # groups is a constant
                        self.assertEqual(value, [], key)
                if name == "page":
                    self.assertIsNone(doc["page"])
                # the text form refuses like q, while the JSON form answers
                code, out, err = self.inproc(*argv, setup=locked)
                self.assertEqual((code, out), (1, ""), "the text form of a locked store")
                self.assertIn("store is locked", err)

    @budget(0.6, "reads the eleven store-wide documents of a plain store")
    def test_a_plain_store_is_computed_as_normal(self):
        self.use_store(self.profile("full"))
        for name, argv in CASES.items():
            with self.subTest(name):
                self.assertEqual(self.doc(argv, setup=plain)["store"]["state"], "plain")
        self.assertTrue(self.doc(["pages"], setup=plain)["pages"])

    @budget(0.3, "reads the twelve store-wide documents without a store")
    def test_no_store_gives_state_off(self):
        none = self.sb.root / "none"
        for name, argv in {**CASES, "module-x": ["module", "x"]}.items():
            with self.subTest(name):
                doc = self.doc(argv, extra={"BRAIN_DIR": str(none)})
                self.assertEqual(doc["store"]["state"], "off")
                self.assertEqual(doc["store"]["remedy"], f"no brain store at {none.resolve()}: "
                                 "`brain init` or `brain clone <url>`")

    def test_an_internal_error_exits_two_and_prints_nothing_on_stdout(self):
        self.use_store(self.profile("full"))
        for argv, function, verb in ((["pages"], "_pages_doc", "pages"),
                                     (["ui"], "_ui_doc", "ui"),
                                     (["module", "decisions"], "_module_doc", "module")):
            with self.subTest(verb):
                def boom(b, function=function):
                    def raiser(*a, **k):
                        raise RuntimeError("simulated")
                    setattr(b, function, raiser)
                code, out, err = self.inproc(*argv, "--json", setup=boom)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(f"brain {verb}: internal error: RuntimeError: simulated", err)

if __name__ == "__main__":
    unittest.main()

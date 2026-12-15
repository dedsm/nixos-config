"""Fast tier: `brain ui --json` (brain.ui/1, design v21 §1.4), the brain space's
handshake: the contract registry, the session argv from the resolved store and
local.toml's agent, the locked and no-store documents, and the hand-off
templates. The documents of both seed profiles (schema, hand-offs, reserved
keys, watch patterns) are goldens in test_fast_contracts."""

from __future__ import annotations

import json
import shutil
import string
import unittest

from fixture import SKILL
from workload import WorkloadCase, write_profile

SCHEMAS = SKILL / "schemas"


def schema(name):
    return json.loads((SCHEMAS / name).read_text(encoding="utf-8"))


class Ui(WorkloadCase):
    def ui(self, *args, extra=None, setup=None):
        code, out, err = self.inproc("ui", "--json", *args, extra=extra, setup=setup)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def test_contracts_are_the_registry_and_each_has_its_schema_file(self):
        b = self.module()
        self.assertEqual(self.ui()["contracts"], b.CONTRACTS)
        files = {p.name for p in SCHEMAS.glob("*.json")}
        self.assertEqual(files, {f"{name}.v{major}.json" for name, major in b.CONTRACTS.items()})
        for name, major in b.CONTRACTS.items():
            self.assertEqual(schema(f"{name}.v{major}.json")["title"], f"{name}/{major}")

    def test_session_argv_names_the_resolved_store_for_a_relative_store_flag(self):
        r = self.sb.brain("--store", self.store.name, "ui", "--json", cwd=self.sb.root,
                          extra={**self.env, "BRAIN_DIR": ""})
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(r.stdout)
        abs_store = str(self.store.resolve())
        self.assertEqual(doc["session"], {"argv": ["env", f"BRAIN_DIR={abs_store}", "claude"],
                                          "label": f"brain.store={abs_store}",
                                          "folder": abs_store})
        self.assertEqual(doc["store"]["path"], abs_store)

    def test_the_agent_comes_from_local_toml(self):
        local = self.sb.root / "config" / "brain" / "local.toml"
        local.parent.mkdir(parents=True)
        local.write_text(f'[stores."{self.store.resolve()}".session]\nagent = ["agy", "--x"]\n',
                         encoding="utf-8")
        self.assertEqual(self.ui()["session"]["argv"][2:], ["agy", "--x"])

    def test_session_agent_in_brain_toml_is_refused(self):
        self.config('[session]\nagent = ["agy"]\n')
        code, _, err = self.inproc("check")
        self.assertEqual(code, 1)
        self.assertIn("session.agent: not a store key", err)
        self.assertIn('[stores."<path>".session]', err)

    def test_a_locked_store_gives_the_partial_document(self):
        self.seed("full")

        def locked(b):
            b._crypt_state = lambda hooks=True: b.CryptState(
                "locked", "no key on this checkout", "brain encrypt --unlock (needs your GPG key)")
        doc = self.ui(setup=locked)
        self.assertEqual((doc["store"]["state"], doc["store"]["version"], doc["store"]["remedy"]),
                         ("locked", None, "brain encrypt --unlock (needs your GPG key)"))
        self.assertEqual(doc["views_state"], "partial")
        self.assertEqual([v["id"] for v in doc["views"]], ["today", "inbox", "browse"])
        self.assertEqual({v["reason"] for v in doc["views"]}, {"always"})
        self.assertEqual(doc["hidden"], [{"id": v, "reason": "store locked"}
                                         for v in ("meetings", "reviews", "people")])
        self.assertNotIn("summarise_meeting", doc["handoffs"])
        self.assertNotIn("draft_review", doc["handoffs"])

    def test_no_store_gives_the_partial_document_with_state_off(self):
        none = self.sb.root / "none"
        doc = self.ui(extra={"BRAIN_DIR": str(none)})
        self.assertEqual(doc["store"]["state"], "off")
        self.assertEqual(doc["store"]["remedy"],
                         f"no brain store at {none.resolve()}: `brain init` or `brain clone <url>`")
        self.assertEqual((doc["views_state"], [v["id"] for v in doc["views"]]),
                         ("partial", ["today", "inbox", "browse"]))
        self.assertEqual({h["reason"] for h in doc["hidden"]}, {"no store"})

    def test_handoffs_use_only_the_documented_placeholders(self):
        self.seed("full")
        b = self.module()
        doc = self.ui()
        self.assertEqual(set(doc["handoffs"]), set(b.HANDOFFS))
        for key, text in doc["handoffs"].items():
            names = {f for _, f, _, _ in string.Formatter().parse(text) if f is not None}
            self.assertLessEqual(names, set(b.HANDOFF_PLACEHOLDERS), key)
        for form in doc["capture"]["forms"].values():
            names = {f for _, f, _, _ in string.Formatter().parse(form) if f is not None}
            self.assertLessEqual(names, {"text", "stem"})

    def test_ui_show_and_hide_change_the_tabs_never_the_handoffs(self):
        for profile, toml, want in (
                ("full", '[ui]\nhide = ["meetings", "reviews"]\n',
                 {"summarise_meeting", "draft_review"}),         # hiding a tab keeps its hand-off
                ("minimal", '[ui]\nshow = ["meetings", "reviews"]\n', set())):  # forcing adds none
            with self.subTest(profile=profile, ui=toml):
                store = self.sb.root / profile
                shutil.copytree(self.store, store)
                write_profile(store, profile)
                (store / "brain.toml").write_text(toml, encoding="utf-8")
                doc = self.ui(extra={"BRAIN_DIR": str(store)})
                ids = [v["id"] for v in doc["views"]]
                self.assertEqual("meetings" in ids, profile == "minimal")
                self.assertEqual(set(doc["handoffs"]) & {"summarise_meeting", "draft_review"}, want)

    def test_a_blank_agent_item_is_refused(self):
        local = self.sb.root / "config" / "brain" / "local.toml"
        local.parent.mkdir(parents=True)
        local.write_text(f'[stores."{self.store.resolve()}".session]\nagent = ["claude", " "]\n',
                         encoding="utf-8")
        code, _, err = self.inproc("config", "--check")
        self.assertEqual(code, 1, err)
        self.assertIn("session.agent: item 2: must not be blank", err)
        self.assertEqual(self.ui()["session"]["argv"][2:], ["claude"])

    def test_the_text_form_says_why_a_view_is_hidden(self):
        self.seed("minimal")
        code, out, _ = self.inproc("ui")
        self.assertEqual(code, 0)
        self.assertIn("meetings  no series or meeting page", out)
        self.assertIn("session  env BRAIN_DIR=", out)



if __name__ == "__main__":
    unittest.main()

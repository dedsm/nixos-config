"""Fast tier: which views (tabs) a store has (`brain ui`'s `views` and
`hidden`, design v21 §2.1): each detection rule, `brain.toml` `[ui]` (show,
hide, order) and its errors in `brain check`, and store modules' views. The
default order, refresh intervals and module view entries of the two seed
profiles are the golden `ui` documents (test_fast_contracts)."""

from __future__ import annotations

import json
import shutil
import unittest

from fixture import TEMPLATES, budget
from workload import WorkloadCase, fm

EXAMPLES = TEMPLATES / "examples" / "modules"
ALWAYS = ["today", "inbox", "browse"]


class Views(WorkloadCase):
    def doc(self, extra=None):
        code, out, err = self.inproc("ui", "--json", extra=extra)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def ids(self, extra=None):
        return [v["id"] for v in self.doc(extra)["views"]]

    def reasons(self, doc=None):
        d = doc or self.doc()
        return {v["id"]: v["reason"] for v in d["views"]}, {h["id"]: h["reason"] for h in d["hidden"]}

    def fresh(self, name):
        """A copy of this test's untouched store, made the one the CLI and the
        builders use."""
        store = self.sb.root / name
        shutil.copytree(self.pristine, store)
        self.store = store
        self.env["BRAIN_DIR"] = str(store)

    def setUp(self):
        super().setUp()
        self.pristine = self.sb.root / "pristine"
        shutil.copytree(self.store, self.pristine)

    def module(self, name):
        target = self.store / "modules" / f"{name}.toml"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(EXAMPLES / f"{name}.toml", target)

    @budget(0.5, "nine stores, each copied and read once")
    def test_each_detection_rule(self):
        def meeting_alone():
            self.series(status="archived")
            self.meeting("n-0000a1", "2026-12-02")

        def two_people():
            self.person("pat-doe")
            self.person("sam-roe")

        # name -> (what the store holds, the views, the reason of the view it adds)
        cases = {
            "an empty store has the three always-on views": (lambda: None, ALWAYS, None),
            "a series page adds meetings (and its person, people)": (
                self.series, ["today", "meetings", "people", "inbox", "browse"],
                ("meetings", "detected: 1 series")),
            "a meeting page alone adds meetings": (
                meeting_alone, None, ("meetings", "detected: 1 meeting page")),
            "an archived series makes no view": (
                lambda: self.series(status="archived", with_=()), ALWAYS, None),
            "a person page adds people": (two_people, None, ("people", "detected: 2 person pages")),
            "an evidence page adds reviews": (
                lambda: self.put("resources/evidence-self.md",
                                 fm("Evidence", "resource", tags=["evidence"])),
                None, ("reviews", "detected: 1 evidence page")),
            "a review page adds reviews": (
                lambda: self.put("resources/review-example.md",
                                 fm("Review", "resource", "planned", due="2027-01-08",
                                    tags=["perf-review"])),
                None, ("reviews", "detected: 1 review page")),
            "a review cycle adds reviews": (
                lambda: self.config('[reviews]\ncycle = "6m"\nanchor = 2026-06-15\n'),
                None, ("reviews", "detected: 1 review cycle")),
            "an archived person's review cycle makes no view": (
                lambda: self.put("archive/old-person.md",
                                 fm("Old person", "resource", "archived", tags=["person"],
                                    review_cycle="6m", review_anchor="2026-06-15")),
                ALWAYS, None),
        }
        for i, (what, (build, ids, reason)) in enumerate(cases.items()):
            with self.subTest(what):
                self.fresh(f"c{i}")
                build()
                doc = self.doc()
                shown, hidden = self.reasons(doc)
                if ids is not None:
                    self.assertEqual([v["id"] for v in doc["views"]], ids)
                if reason is not None:
                    self.assertEqual(shown[reason[0]], reason[1])
                if i == 0:
                    self.assertEqual(set(shown.values()), {"always"})
                    self.assertEqual(hidden, {"meetings": "no series or meeting page",
                                              "reviews": "no review cycle, review or evidence page",
                                              "people": "no person page"})
                    self.assertEqual(doc["views_state"], "complete")
                if reason == ("people", "detected: 2 person pages"):
                    people = next(v for v in doc["views"] if v["id"] == "people")
                    self.assertEqual(people["command"], ["pages", "--tag", "person", "--json"])

    def test_ui_show_hide_and_order(self):
        # name -> (the seed profile or None, a module to add, brain.toml, the views,
        # {id: reason} of views shown or hidden)
        cases = {
            "show forces a view": (None, None, '[ui]\nshow = ["people"]\n', None,
                                   {"people": "brain.toml: forced"}),
            "hide hides a detected view": ("person", None, '[ui]\nhide = ["people"]\n', ALWAYS,
                                           {"people": "brain.toml: hidden"}),
            "order puts its views first and the rest in default order": (
                "full", None, '[ui]\norder = ["inbox", "people", "module:reading-list", "today"]\n',
                ["inbox", "people", "today", "meetings", "reviews", "browse"], {}),
            "order places a module": (
                None, "reading-list", '[ui]\norder = ["module:reading-list"]\n',
                ["module:reading-list", "today", "inbox", "browse"], {}),
            "hide hides a module": (
                None, "reading-list", '[ui]\nhide = ["module:reading-list"]\n', ALWAYS,
                {"module:reading-list": "brain.toml: hidden"}),
        }
        for i, (what, (store, module, toml, ids, reasons)) in enumerate(cases.items()):
            with self.subTest(what):
                self.fresh(f"c{i}")
                if store == "person":
                    self.person()
                elif store:
                    self.seed(store)
                if module:
                    self.module(module)
                self.config(toml)
                doc = self.doc()
                if ids is not None:
                    self.assertEqual([v["id"] for v in doc["views"]], ids)
                shown, hidden = self.reasons(doc)
                for view, reason in reasons.items():
                    self.assertEqual({**shown, **hidden}[view], reason)

    def test_an_undecodable_brain_toml_contributes_nothing(self):
        self.person()
        (self.store / "brain.toml").write_bytes(b'[ui]\nhide = ["people"]\n\xff\xfe\n')
        self.assertEqual(self.ids(), ["today", "people", "inbox", "browse"])

    def test_an_invalid_module_is_hidden_with_its_first_error(self):
        (self.store / "modules").mkdir()
        (self.store / "modules" / "bad.toml").write_text(
            'schema = 1\nview = "pie"\n[source]\npages = {}\n', encoding="utf-8")
        shown, hidden = self.reasons()
        self.assertNotIn("module:bad", shown)
        self.assertEqual(hidden["module:bad"],
                         'modules/bad.toml:2: view: "pie" is not a view type (calendar, table, '
                         'list, board)')

    def test_a_ui_list_naming_a_module_the_store_has_passes_check(self):
        self.module("reading-list")
        self.config('[ui]\norder = ["module:reading-list"]\nhide = ["module:reading-list"]\n')
        code, _, err = self.inproc("check")
        self.assertEqual(code, 0, err)

    @budget(0.5, "six brain.toml files, each checked and its views read")
    def test_each_ui_error_in_check_and_an_invalid_file_contributes_nothing(self):
        cases = {
            '[ui]\norder = ["module:nope"]\n':
                'brain.toml: ui.order: "module:nope" names no module — '
                'modules/nope.toml does not exist',
            '[ui]\nhide = ["module:nope"]\n': 'ui.hide: "module:nope" names no module',
            '[ui]\norder = ["calendar"]\n': 'brain.toml: ui.order: item "calendar" is not a view',
            '[ui]\nshow = ["people"]\nhide = ["today"]\n':
                'brain.toml: ui.hide: "today" is always shown — today, inbox and browse '
                'cannot be hidden',
            '[ui]\nshow = ["people"]\nhide = ["people"]\n':
                'brain.toml: ui.show: "people" is in both ui.show and ui.hide',
            '[ui]\ntabs = ["today"]\n': "brain.toml: ui.tabs: unknown key",
        }
        for toml, needle in cases.items():
            with self.subTest(needle):
                self.config(toml)
                code, _, err = self.inproc("check")
                self.assertEqual(code, 1, err)
                self.assertIn(needle, err)
                # an invalid file contributes nothing: the views are the detected ones
                self.assertEqual(self.ids(), ALWAYS)


if __name__ == "__main__":
    unittest.main()

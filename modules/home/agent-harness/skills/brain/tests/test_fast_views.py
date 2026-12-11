"""Fast tier: which views (tabs) a store has (`brain ui`'s `views` and
`hidden`, design v21 §2.1): one test per detection rule, `brain.toml` `[ui]`
(show, hide, order) and its errors in `brain check`, and the golden `ui`
documents of the two seed profiles. Regenerate the goldens after a deliberate
change with BRAIN_UPDATE_GOLDEN=1."""

from __future__ import annotations

import json
import os
import shutil
import unittest

from fixture import HERE, TEMPLATES
from workload import WorkloadCase, fm, write_profile

GOLDEN = HERE / "golden"
EXAMPLES = TEMPLATES / "examples" / "modules"


class Views(WorkloadCase):
    def doc(self, extra=None):
        code, out, err = self.inproc("ui", "--json", extra=extra)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def ids(self, extra=None):
        return [v["id"] for v in self.doc(extra)["views"]]

    def reasons(self):
        d = self.doc()
        return {v["id"]: v["reason"] for v in d["views"]}, {h["id"]: h["reason"] for h in d["hidden"]}

    # -- detection --------------------------------------------------------------

    def test_an_empty_store_has_the_three_always_on_views(self):
        shown, hidden = self.reasons()
        self.assertEqual(self.ids(), ["today", "inbox", "browse"])
        self.assertEqual(set(shown.values()), {"always"})
        self.assertEqual(hidden, {"meetings": "no series or meeting page",
                                  "reviews": "no review cycle, review or evidence page",
                                  "people": "no person page"})
        self.assertEqual(self.doc()["views_state"], "complete")

    def test_a_series_page_adds_meetings(self):
        self.series()                       # with its person: people appears too
        shown, _ = self.reasons()
        self.assertEqual(shown["meetings"], "detected: 1 series")
        self.assertEqual(self.ids(), ["today", "meetings", "people", "inbox", "browse"])

    def test_a_meeting_page_alone_adds_meetings(self):
        self.series(status="archived")
        self.meeting("n-0000a1", "2026-12-02")
        self.assertEqual(self.reasons()[0]["meetings"], "detected: 1 meeting page")

    def test_an_archived_series_makes_no_view(self):
        self.series(status="archived", with_=())
        self.assertNotIn("meetings", self.ids())

    def test_a_person_page_adds_people(self):
        self.person("pat-doe")
        self.person("sam-roe")
        shown, _ = self.reasons()
        self.assertEqual(shown["people"], "detected: 2 person pages")
        people = next(v for v in self.doc()["views"] if v["id"] == "people")
        self.assertEqual(people["command"], ["pages", "--tag", "person", "--json"])

    def test_an_evidence_page_adds_reviews(self):
        self.put("resources/evidence-self.md", fm("Evidence", "resource", tags=["evidence"]))
        self.assertEqual(self.reasons()[0]["reviews"], "detected: 1 evidence page")

    def test_a_review_page_adds_reviews(self):
        self.put("resources/review-example.md", fm("Review", "resource", "planned",
                                                   due="2027-01-08", tags=["perf-review"]))
        self.assertEqual(self.reasons()[0]["reviews"], "detected: 1 review page")

    def test_a_review_cycle_adds_reviews(self):
        self.config('[reviews]\ncycle = "6m"\nanchor = 2026-06-15\n')
        self.assertEqual(self.reasons()[0]["reviews"], "detected: 1 review cycle")

    def test_an_archived_persons_review_cycle_makes_no_view(self):
        self.put("archive/old-person.md", fm("Old person", "resource", "archived",
                                             tags=["person"], review_cycle="6m",
                                             review_anchor="2026-06-15"))
        self.assertEqual(self.ids(), ["today", "inbox", "browse"])

    def test_views_follow_the_default_order_and_carry_their_refresh(self):
        self.seed("full")
        views = self.doc()["views"]
        self.assertEqual([v["id"] for v in views],
                         ["today", "meetings", "reviews", "people", "inbox", "browse"])
        self.assertEqual({v["id"]: v["refresh"]["interval_s"] for v in views},
                         {"today": 300, "meetings": 300, "reviews": None, "people": None,
                          "inbox": None, "browse": None})
        self.assertTrue(all(v["props"] == {"view": v["id"]} and v["kind"] == v["id"]
                            for v in views))

    # -- store modules ------------------------------------------------------------

    def module(self, name, store=None):
        target = (store or self.store) / "modules" / f"{name}.toml"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(EXAMPLES / f"{name}.toml", target)

    def test_a_module_file_adds_its_view_before_browse(self):
        self.module("reading-list")
        self.assertEqual(self.ids(), ["today", "inbox", "module:reading-list", "browse"])
        view = next(v for v in self.doc()["views"] if v["id"] == "module:reading-list")
        self.assertEqual(view, {
            "id": "module:reading-list", "kind": "module", "name": "reading-list", "mod": None,
            "title": "Reading list", "tab_name": "reading-list",
            "props": {"view": "module:reading-list"},
            "command": ["module", "reading-list", "--json"], "reason": "module",
            "refresh": {"interval_s": None}})

    def test_module_views_are_by_name_between_inbox_and_the_rest(self):
        self.seed("full")
        for name in ("reading-list", "home-maintenance", "decisions", "project-board"):
            self.module(name)
        self.assertEqual(self.ids(), [
            "today", "meetings", "reviews", "people", "inbox", "module:decisions",
            "module:home-maintenance", "module:project-board", "module:reading-list", "browse"])

    def test_an_invalid_module_is_hidden_with_its_first_error(self):
        (self.store / "modules").mkdir()
        (self.store / "modules" / "bad.toml").write_text(
            'schema = 1\nview = "pie"\n[source]\npages = {}\n', encoding="utf-8")
        shown, hidden = self.reasons()
        self.assertNotIn("module:bad", shown)
        self.assertEqual(hidden["module:bad"],
                         'modules/bad.toml:2: view: "pie" is not a view type (calendar, table, '
                         'list, board)')

    def test_ui_order_places_a_module_and_ui_hide_hides_it(self):
        self.module("reading-list")
        self.config('[ui]\norder = ["module:reading-list"]\n')
        self.assertEqual(self.ids(), ["module:reading-list", "today", "inbox", "browse"])
        self.config('[ui]\nhide = ["module:reading-list"]\n')
        shown, hidden = self.reasons()
        self.assertNotIn("module:reading-list", shown)
        self.assertEqual(hidden["module:reading-list"], "brain.toml: hidden")

    def test_a_ui_list_naming_a_module_the_store_lacks_is_an_error(self):
        self.ui_error('[ui]\norder = ["module:nope"]\n',
                      'brain.toml: ui.order: "module:nope" names no module — '
                      'modules/nope.toml does not exist')
        self.ui_error('[ui]\nhide = ["module:nope"]\n', 'ui.hide: "module:nope" names no module')

    def test_a_ui_list_naming_a_module_the_store_has_passes_check(self):
        self.module("reading-list")
        self.config('[ui]\norder = ["module:reading-list"]\nhide = ["module:reading-list"]\n')
        code, _, err = self.inproc("check")
        self.assertEqual(code, 0, err)

    # -- [ui] -------------------------------------------------------------------

    def test_show_forces_a_view(self):
        self.config('[ui]\nshow = ["people"]\n')
        self.assertEqual(self.reasons()[0]["people"], "brain.toml: forced")

    def test_hide_hides_a_detected_view(self):
        self.person()
        self.config('[ui]\nhide = ["people"]\n')
        shown, hidden = self.reasons()
        self.assertNotIn("people", shown)
        self.assertEqual(hidden["people"], "brain.toml: hidden")

    def test_order_puts_its_views_first_and_the_rest_in_default_order(self):
        self.seed("full")
        self.config('[ui]\norder = ["inbox", "people", "module:reading-list", "today"]\n')
        self.assertEqual(self.ids(), ["inbox", "people", "today", "meetings", "reviews", "browse"])

    def test_an_undecodable_brain_toml_contributes_nothing(self):
        self.person()
        (self.store / "brain.toml").write_bytes(b'[ui]\nhide = ["people"]\n\xff\xfe\n')
        self.assertEqual(self.ids(), ["today", "people", "inbox", "browse"])

    def ui_error(self, toml, *needles):
        self.config(toml)
        code, _, err = self.inproc("check")
        self.assertEqual(code, 1, err)
        for needle in needles:
            self.assertIn(needle, err)
        # an invalid file contributes nothing: the views are the detected ones
        self.assertEqual(self.ids(), ["today", "inbox", "browse"])

    def test_an_unknown_view_id_is_an_error(self):
        self.ui_error('[ui]\norder = ["calendar"]\n',
                      'brain.toml: ui.order: item "calendar" is not a view')

    def test_hiding_an_always_on_view_is_an_error(self):
        self.ui_error('[ui]\nshow = ["people"]\nhide = ["today"]\n',
                      'brain.toml: ui.hide: "today" is always shown — today, inbox and browse '
                      'cannot be hidden')

    def test_one_id_in_show_and_hide_is_an_error(self):
        self.ui_error('[ui]\nshow = ["people"]\nhide = ["people"]\n',
                      'brain.toml: ui.show: "people" is in both ui.show and ui.hide')

    def test_an_unknown_ui_key_is_an_error(self):
        self.ui_error('[ui]\ntabs = ["today"]\n', "brain.toml: ui.tabs: unknown key")

    # -- goldens ----------------------------------------------------------------

    def golden(self, name, store):
        doc = self.doc(extra={"BRAIN_DIR": str(store)})
        text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
        for s in sorted({str(store.resolve()), str(store)}, key=len, reverse=True):
            text = text.replace(s, "<store>")
        norm = json.loads(text)
        norm["generated_at"] = "<generated_at>"
        text = json.dumps(norm, indent=2, ensure_ascii=False) + "\n"
        path = GOLDEN / name
        if os.environ.get("BRAIN_UPDATE_GOLDEN") == "1":
            path.write_text(text, encoding="utf-8")
        self.assertTrue(path.exists(), f"{path}: missing (BRAIN_UPDATE_GOLDEN=1 writes it)")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), norm, name)

    def test_golden_ui_documents(self):
        for profile, name in (("full", "ui.json"), ("minimal", "ui-minimal.json")):
            with self.subTest(profile=profile):
                store = self.sb.root / profile
                shutil.copytree(self.store, store)
                write_profile(store, profile)
                if profile == "full":           # the four example modules, in the full store
                    for example in sorted(EXAMPLES.glob("*.toml")):
                        self.module(example.stem, store)
                self.golden(name, store)


if __name__ == "__main__":
    unittest.main()

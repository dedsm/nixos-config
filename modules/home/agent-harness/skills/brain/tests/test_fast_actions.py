"""Fast tier: the `actions` brain computes for the brain space (design v21
§3.1): which item offers which action, its argv, its primary pick, mnemonics
outside `keys.reserved`, and nothing for a feature the store lacks."""

from __future__ import annotations

import json
import unittest

from fixture import budget
from workload import SEED_SERIES, WorkloadCase, fm

PAGE_KEYS = ["done", "status", "next", "due", "attention"]


def committed(b):
    """Every inbox line counts as in HEAD (these stores have no git)."""
    def head(relp):
        try:
            return (b.brain_dir() / relp).read_text(encoding="utf-8")
        except FileNotFoundError:
            raise b.GitReadError("no such file") from None
    b._head_text = head


class Actions(WorkloadCase):
    def doc(self, *argv, setup=None):
        code, out, err = self.inproc(*argv, "--json", setup=setup)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def page(self, ref, **kw):
        return self.doc("page", ref, **kw)

    def keys(self, actions):
        return [a["key"] for a in actions]

    def every_list(self):
        """(label, actions) of every list the documents of a seeded store carry."""
        out = []
        day = self.doc("day")
        for sec, items in day["sections"].items():
            out += [(f"day.{sec} {i['id']}", i["actions"]) for i in items]
        out += [(f"pick {e['item']['id']}", e["item"]["actions"]) for e in day["pick"]]
        for p in self.doc("pages")["pages"]:
            page = self.page(p["path"])
            out.append((f"page {p['path']}", page["actions"]))
            out += [(f"{p['path']} milestone", m["actions"])
                    for m in (page["milestones"] or {"items": []})["items"]]
            out += [(f"{p['path']} topic", t["actions"]) for t in page["topics"]]
        out += [(f"series {s['stem']}", s["actions"]) for s in self.doc("meet", "--series")["series"]]
        out += [(f"inbox {e['id']}", e["actions"]) for e in self.doc("inbox", setup=committed)["entries"]]
        out += [(f"review subject {r['title']}", r["actions"])
                for r in self.doc("perf", "--list")["subjects"]]
        return out

    def test_a_live_page_offers_done_and_the_four_field_setters(self):
        self.seed("minimal")
        actions = self.page("project-x")["actions"]
        self.assertEqual(self.keys(actions), PAGE_KEYS)
        done, status, nxt, due, attention = actions
        self.assertEqual(done["argv"], ["done", "projects/project-x.md"])
        self.assertEqual(status["argv"], ["set", "projects/project-x.md", "status", "{value}"])
        self.assertEqual(status["input"], {"name": "value", "type": "enum", "default": "active",
                                           "choices": ["idea", "planned", "active", "blocked",
                                                       "done", "archived"]})
        self.assertEqual((nxt["input"]["type"], due["input"]["type"]), ("text", "date"))
        self.assertEqual(attention["input"]["choices"], ["focus", "tracking"])
        self.assertTrue(all(a["undoable"] is False and a["primary"] is False for a in actions))

    def test_a_done_page_offers_only_a_new_status(self):
        self.put("projects/old.md", fm("Old", status="done", finished="2026-12-02"))
        actions = self.page("old")["actions"]
        self.assertEqual(self.keys(actions), ["status"])
        self.assertEqual(actions[0]["input"]["default"], "done")

    def test_done_asks_first_only_for_a_page_with_an_open_child(self):
        self.seed("full")
        goal = {a["key"]: a for a in self.page("example-goal")["actions"]}
        self.assertIn("open children", goal["done"]["confirm"])
        leaf = {a["key"]: a for a in self.page("project-x")["actions"]}
        self.assertIsNone(leaf["done"]["confirm"])

    @budget(1.5, "reads every page of the full seed once")
    def test_a_placeholder_is_there_exactly_when_the_action_takes_input(self):
        self.seed("full")
        for label, actions in self.every_list():
            for a in actions:
                with self.subTest(label, key=a["key"]):
                    argv = a["argv"] or []
                    self.assertEqual("{value}" in argv, a["input"] is not None)
                    self.assertEqual(sum("{" in x for x in argv), int(a["input"] is not None))

    @budget(1.5, "reads every page of the full seed once")
    def test_no_mnemonic_is_reserved_or_repeats_within_an_item(self):
        self.seed("full")
        reserved = set(self.doc("ui")["keys"]["reserved"])
        for label, actions in self.every_list():
            with self.subTest(label):
                marks = [a["mnemonic"] for a in actions]
                self.assertFalse(set(marks) & reserved, marks)
                self.assertEqual(len(marks), len(set(marks)))
                self.assertEqual(len(self.keys(actions)), len(set(self.keys(actions))))

    @budget(1, "reads every page of the minimal seed once")
    def test_the_minimal_store_offers_no_meeting_topic_review_evidence_or_promise_action(self):
        self.seed("minimal")
        offered = {k for _, actions in self.every_list() for k in self.keys(actions)}
        self.assertTrue(offered)
        self.assertLessEqual(offered, {"done", "status", "next", "due", "attention", "tick"})
        self.assertEqual(self.doc("meet", "--series")["series"], [])

    def test_a_milestone_and_an_open_topic_tick_by_the_id_they_carry(self):
        self.seed("full")
        items = self.page("project-x")["milestones"]["items"]
        self.assertEqual([m["actions"] for m in items if m["done"]], [[]])
        todo = next(m for m in items if not m["done"] and m["id"])
        (tick,) = todo["actions"]
        self.assertEqual((tick["key"], tick["argv"]), ("tick", ["tick", todo["id"]]))
        meeting = f"resources/{SEED_SERIES}/2026-12-02-{SEED_SERIES}.md"
        topics = {t["state"]: t for t in self.page(meeting)["topics"]}
        self.assertEqual(topics["open"]["actions"][0]["argv"], ["tick", topics["open"]["id"]])
        self.assertEqual(topics["ticked"]["actions"], [])

    def test_a_series_without_its_next_page_offers_start_and_a_topic(self):
        self.seed("full")
        (s,) = self.doc("meet", "--series")["series"]
        self.assertEqual(self.keys(s["actions"]), ["start", "topic"])
        start, topic = s["actions"]
        self.assertEqual(start["argv"], ["meet", f"resources/{SEED_SERIES}.md", "--date", "today"])
        self.assertEqual(topic["argv"], ["meet", f"resources/{SEED_SERIES}.md", "--topic", "{value}"])
        self.assertEqual(topic["input"]["type"], "text")

    def test_a_series_whose_next_meeting_has_its_page_offers_no_start(self):
        self.series()
        self.meeting("n-0000a1", "2026-12-02")
        self.meeting("n-0000a1", "2026-12-09", "planned")
        (s,) = self.doc("meet", "--series")["series"]
        self.assertEqual(self.keys(s["actions"]), ["topic"])

    def test_an_ended_series_and_a_series_without_a_cadence_or_page_offer_less(self):
        self.series(status="archived")
        self.meeting("n-0000a1", "2026-12-02")
        self.assertEqual(self.doc("meet", "--series")["series"][0]["actions"], [])
        self.series(cadence=None)
        (s,) = self.doc("meet", "--series")["series"]
        self.assertEqual(self.keys(s["actions"]), ["start"])    # no date to put a topic on

    def test_the_prep_document_carries_the_series_actions(self):
        self.seed("full")
        prep = self.doc("meet", "pat-doe", "--prep")
        self.assertEqual(prep["actions"], prep["series"]["actions"])
        self.assertEqual(self.keys(prep["actions"]), ["start", "topic"])

    def test_day_items_offer_what_their_type_allows(self):
        self.seed("full")
        by_id = {i["id"]: i for sec in self.doc("day")["sections"].values() for i in sec}
        self.assertEqual(self.keys(by_id["projects/project-x.md"]["actions"]), PAGE_KEYS)
        ms = next(i for i in by_id.values() if i["type"] == "milestone")
        self.assertEqual(self.keys(ms["actions"]), ["tick"])
        meeting = next(i for i in by_id.values() if i["type"] == "meeting")
        self.assertEqual(self.keys(meeting["actions"]), ["start", "topic"])

    def test_the_pick_marks_one_primary_action_by_its_reason(self):
        self.seed("full")
        picked = {}
        for e in self.doc("day")["pick"]:
            primary = [a["key"] for a in e["item"]["actions"] if a["primary"]]
            self.assertLessEqual(len(primary), 1)
            picked[(e["reason"], e["item"]["type"])] = primary
        self.assertEqual(picked[("meeting_today", "meeting")], ["start"])
        self.assertEqual(picked[("focus", "page")], ["next"])
        self.assertEqual(picked[("due_soon", "page")], ["due"])
        self.assertEqual(picked[("due_soon", "milestone")], ["tick"])

    def test_the_sections_copy_of_an_item_is_not_marked_primary(self):
        self.seed("full")
        day = self.doc("day")
        self.assertTrue(any(a["primary"] for e in day["pick"] for a in e["item"]["actions"]))
        self.assertFalse(any(a["primary"] for items in day["sections"].values()
                             for i in items for a in i["actions"]))

    def test_a_locked_or_plain_store_offers_nothing(self):
        self.seed("full")
        plain = lambda b: setattr(b, "_crypt_state", lambda hooks=True: b.CryptState(   # noqa: E731
            "plain", "never encrypted", "brain init"))
        locked = lambda b: setattr(b, "_crypt_state", lambda hooks=True: b.CryptState(  # noqa: E731
            "locked", "no key", "brain encrypt --unlock"))
        for name, setup in (("plain", plain), ("locked", locked)):
            with self.subTest(name):
                day = self.doc("day", setup=setup)
                items = [i for sec in day["sections"].values() for i in sec]
                self.assertTrue(items or name == "locked")
                self.assertTrue(all(i["actions"] == [] for i in items))
                self.assertTrue(all(e["item"]["actions"] == [] for e in day["pick"]))
                if name == "plain":
                    page = self.page("project-x", setup=setup)
                    self.assertEqual((page["actions"], page["handoffs"]), ([], []))
                    inbox = self.doc("inbox", setup=lambda b: (committed(b), plain(b)))
                    self.assertTrue(inbox["entries"])
                    self.assertEqual(inbox["actions"], [])
                    self.assertTrue(all(m["actions"] == [] for m in page["milestones"]["items"]))
                    self.assertTrue(all(s["actions"] == []
                                        for s in self.doc("meet", "--series", setup=setup)["series"]))

    # -- hand-offs, Drop, and the date of a Start -----------------------------------------

    def test_a_committed_inbox_entry_offers_to_file_it_and_to_drop_it(self):
        self.seed("full")
        entries = self.doc("inbox", setup=committed)["entries"]
        self.assertTrue(entries)
        for e in entries:
            file, drop = e["actions"]
            self.assertEqual((file["key"], file["argv"]), ("file", None))
            self.assertEqual(file["handoff"], {"key": "file_entry", "params": {"entry_id": e["id"]}})
            self.assertEqual((drop["key"], drop["argv"], drop["handoff"]),
                             ("drop", ["capture", "--drop", e["id"]], None))
            self.assertTrue(drop["confirm"])

    def test_a_writable_store_offers_the_page_and_inbox_hand_offs_and_a_locked_one_none(self):
        self.seed("full")
        self.assertEqual([h["key"] for h in self.page("project-x")["handoffs"]], ["update_page"])
        (process,) = self.doc("inbox")["actions"]
        self.assertEqual((process["key"], process["argv"], process["handoff"]),
                         ("process", None, {"key": "process_inbox", "params": {}}))
        locked = lambda b: setattr(b, "_crypt_state", lambda hooks=True: b.CryptState(   # noqa: E731
            "locked", "no key", "brain encrypt --unlock"))
        self.assertEqual(self.page("project-x", setup=locked)["handoffs"], [])
        self.assertEqual(self.doc("inbox", setup=locked)["actions"], [])

    def test_an_empty_inbox_has_nothing_to_process(self):
        self.seed("minimal")
        (self.store / "raw" / "inbox.md").write_text("", encoding="utf-8")
        doc = self.doc("inbox")
        self.assertEqual((doc["entries"], doc["actions"]), ([], []))

    def test_an_uncommitted_entry_and_an_unwritable_store_offer_nothing(self):
        self.seed("full")
        self.assertTrue(all(e["actions"] == [] for e in self.doc("inbox")["entries"]))
        locked = lambda b: (committed(b), setattr(b, "_crypt_state", lambda hooks=True: b.CryptState(  # noqa: E731
            "locked", "no key", "brain encrypt --unlock")))
        self.assertTrue(all(e["actions"] == []
                            for e in self.doc("inbox", setup=locked)["entries"]))

    def test_a_review_subject_with_an_open_review_offers_the_draft_hand_off(self):
        self.seed("full")
        me = self.doc("perf", "--list")["subjects"][0]
        (draft,) = me["actions"]
        self.assertEqual((draft["key"], draft["argv"]), ("draft", None))
        self.assertEqual(draft["handoff"], {"key": "draft_review", "params": {
            "path": "resources/review-example.md", "stem": "review-example"}})

    @budget(2.5, "reads every page of the full seed once, and the inbox and reviews")
    def test_a_hand_off_names_a_template_and_only_its_placeholders(self):
        self.seed("full")
        ui = self.doc("ui")
        lists = self.every_list()
        handoffs = [a for _, actions in lists for a in actions if a["handoff"]]
        self.assertTrue(handoffs)
        for a in handoffs:
            with self.subTest(a["key"]):
                self.assertIsNone(a["argv"])
                self.assertIn(a["handoff"]["key"], ui["handoffs"])
                self.assertLessEqual(set(a["handoff"]["params"]),
                                     set(self.module().HANDOFF_PLACEHOLDERS))
                self.assertIsNone(a["input"])
        for label, actions in lists:
            for a in actions:
                self.assertEqual(a["argv"] is None, a["handoff"] is not None, (label, a["key"]))

    def test_the_minimal_store_has_no_review_hand_off(self):
        self.seed("minimal")
        self.assertEqual(self.doc("perf", "--list")["subjects"], [])

    def test_a_meeting_ahead_prepares_its_own_date_instead_of_starting_today(self):
        self.series()
        self.meeting("n-0000a1", "2026-12-03")          # weekly: the next one is 2026-12-10
        (s,) = self.doc("meet", "--series")["series"]
        self.assertEqual((s["next"], s["days_until"]), ("2026-12-10", 1))
        start = s["actions"][0]
        self.assertEqual((start["key"], start["label"]), ("start", "Prepare meeting page"))
        self.assertEqual(start["argv"], ["meet", "resources/n-0000a1.md", "--date", "2026-12-10"])

    def test_a_meeting_today_starts_today(self):
        self.series()
        self.meeting("n-0000a1", "2026-12-02")          # weekly: the next one is today
        (s,) = self.doc("meet", "--series")["series"]
        self.assertEqual((s["next"], s["days_until"]), ("2026-12-09", 0))
        self.assertEqual(s["actions"][0]["label"], "Start meeting")
        self.assertEqual(s["actions"][0]["argv"], ["meet", "resources/n-0000a1.md", "--date", "today"])

    def test_an_overdue_meeting_starts_today(self):
        self.series()
        self.meeting("n-0000a1", "2026-11-25")          # the next one was 2026-12-02
        (s,) = self.doc("meet", "--series")["series"]
        self.assertLess(s["days_until"], 0)
        self.assertEqual(s["actions"][0]["argv"], ["meet", "resources/n-0000a1.md", "--date", "today"])


if __name__ == "__main__":
    unittest.main()

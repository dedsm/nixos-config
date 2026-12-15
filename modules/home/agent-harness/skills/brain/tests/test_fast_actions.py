"""Fast tier: the `actions` brain computes for the brain space (design v21
§3.1): which item offers which action, its argv, its primary pick, mnemonics
outside `keys.reserved`, and nothing for a feature the store lacks. The
actions of the seed profiles' documents (a live page's done and setters, a
series' start and topic, a review subject's draft, an inbox entry's File this
and Drop, a writable page's and inbox's hand-offs) are in the goldens of
test_fast_contracts, and a locked store's empty lists in its locked test."""

from __future__ import annotations

import json
import unittest

from fixture import TEMPLATES, budget
from workload import SEED_SERIES, WorkloadCase, fm

PAGE_KEYS = ["done", "status", "next", "due", "attention"]
EXAMPLES = TEMPLATES / "examples" / "modules"


def committed(b):
    """Every inbox file counts as in HEAD (these stores have no git)."""
    b._inbox_in_head = lambda: {f.name for f in b._inbox_names()}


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
        """(label, actions) of every list the documents of a seeded store carry,
        and the documents read: {name: document}."""
        out, docs = [], {}
        day = docs["day"] = self.doc("day")
        for sec, items in day["sections"].items():
            out += [(f"day.{sec} {i['id']}", i["actions"]) for i in items]
        out += [(f"pick {e['item']['id']}", e["item"]["actions"]) for e in day["pick"]]
        for p in self.doc("pages")["pages"]:
            page = self.page(p["path"])
            out.append((f"page {p['path']}", page["actions"]))
            out += [(f"{p['path']} milestone", m["actions"])
                    for m in (page["milestones"] or {"items": []})["items"]]
            out += [(f"{p['path']} topic", t["actions"]) for t in page["topics"]]
        docs["series"] = self.doc("meet", "--series")
        out += [(f"series {s['stem']}", s["actions"]) for s in docs["series"]["series"]]
        docs["inbox"] = self.doc("inbox", setup=committed)
        out += [(f"inbox {e['id']}", e["actions"]) for e in docs["inbox"]["entries"]]
        out.append(("inbox", docs["inbox"]["actions"]))
        docs["reviews"] = self.doc("perf", "--list")
        out += [(f"review subject {r['title']}", r["actions"])
                for r in docs["reviews"]["subjects"]]
        for m in self.doc("module", "--list")["modules"]:
            docs[f"module {m['name']}"] = mod = self.doc("module", m["name"])
            out += [(f"module {m['name']} {i['id']}", i["actions"]) for i in mod["items"]]
        return out, docs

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

    @budget(3, "reads every page of the full seed and every example module once")
    def test_every_action_of_the_full_store_keeps_the_invariants(self):
        self.seed("full")
        for f in sorted(EXAMPLES.glob("*.toml")):
            self.put(f"modules/{f.name}", f.read_text(encoding="utf-8"))
        self.put("modules/cal.toml", 'schema = 1\nview = "calendar"\n[source]\n'
                                     'pages = { kind = "project" }\n[fields]\ndate = "due"\n')
        b = self.module()
        ui = self.doc("ui")
        reserved = set(ui["keys"]["reserved"])
        lists, docs = self.every_list()
        handoffs = [a for _, actions in lists for a in actions if a["handoff"]]
        self.assertTrue(handoffs)
        for label, actions in lists:
            with self.subTest(label):
                marks = [a["mnemonic"] for a in actions]
                self.assertFalse(set(marks) & reserved, f"a reserved mnemonic: {marks}")
                self.assertEqual(len(marks), len(set(marks)), "a mnemonic repeats in an item")
                self.assertEqual(len(self.keys(actions)), len(set(self.keys(actions))),
                                 "a key repeats in an item")
                for a in actions:
                    argv = a["argv"] or []
                    # a placeholder is there exactly when the action takes input
                    self.assertEqual("{value}" in argv, a["input"] is not None, a["key"])
                    self.assertEqual(sum("{" in x for x in argv), int(a["input"] is not None))
                    # an action runs argv or hands off, never both
                    self.assertEqual(a["argv"] is None, a["handoff"] is not None, a["key"])
                    if a["handoff"]:
                        # a hand-off names a template and only its placeholders
                        self.assertIn(a["handoff"]["key"], ui["handoffs"])
                        self.assertLessEqual(set(a["handoff"]["params"]),
                                             set(b.HANDOFF_PLACEHOLDERS))
                        self.assertIsNone(a["input"])
        navs = {name: doc["nav"] for name, doc in docs.items() if name.startswith("module ")}
        self.assertGreater(sum(map(len, navs.values())), 3)
        for name, nav in navs.items():
            with self.subTest(name, part="nav"):
                marks = [n["mnemonic"] for n in nav]
                self.assertFalse(set(marks) & reserved, f"a reserved navigation key: {marks}")
                self.assertEqual(len(marks), len(set(marks)), "a navigation key repeats")

    @budget(1.5, "reads every page of the minimal seed once")
    def test_the_minimal_store_offers_no_meeting_topic_review_evidence_or_promise_action(self):
        self.seed("minimal")
        lists, docs = self.every_list()
        offered = {k for _, actions in lists for k in self.keys(actions)}
        self.assertTrue(offered)
        self.assertLessEqual(offered, {"done", "status", "next", "due", "attention", "tick"})
        self.assertEqual(docs["series"]["series"], [])
        self.assertEqual(docs["reviews"]["subjects"], [])
        # an empty inbox has nothing to process
        self.assertEqual((docs["inbox"]["entries"], docs["inbox"]["actions"]), ([], []))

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

    def test_a_series_offers_what_its_state_allows(self):
        # sid -> (what it is, series fields, its meetings, the action keys, the start's
        # label and date, the next date and days until it); the store's day is 2026-12-09
        cases = {
            "n-0000b1": ("its next meeting has its page", {},
                         [("2026-12-02", "done"), ("2026-12-09", "planned")],
                         ["topic"], None, ("2026-12-09", 0)),
            "n-0000b2": ("an ended series", {"status": "archived"}, [("2026-12-02", "done")],
                         [], None, None),
            "n-0000b3": ("no cadence: no date to put a topic on", {"cadence": None},
                         [("2026-12-02", "done")], ["start"], None, None),
            "n-0000b4": ("a meeting ahead prepares its own date", {}, [("2026-12-03", "done")],
                         ["start", "topic"], ("Prepare meeting page", "2026-12-10"),
                         ("2026-12-10", 1)),
            "n-0000b5": ("a meeting today starts today", {}, [("2026-12-02", "done")],
                         ["start", "topic"], ("Start meeting", "today"), ("2026-12-09", 0)),
            "n-0000b6": ("an overdue meeting starts today", {}, [("2026-11-25", "done")],
                         ["start", "topic"], ("Start meeting", "today"), ("2026-12-02", -7)),
        }
        for sid, (_, fields, meetings, *_rest) in cases.items():
            self.series(sid, **fields)
            for date, status in meetings:
                self.meeting(sid, date, status)
        got = {s["stem"]: s for s in self.doc("meet", "--series")["series"]}
        for sid, (what, _, _, keys, start, nxt) in cases.items():
            with self.subTest(what):
                s = got[sid]
                self.assertEqual(self.keys(s["actions"]), keys)
                if start:
                    label, date = start
                    self.assertEqual((s["actions"][0]["label"], s["actions"][0]["argv"]),
                                     (label, ["meet", f"resources/{sid}.md", "--date", date]))
                if nxt:
                    self.assertEqual((s["next"], s["days_until"]), nxt)

    def test_day_items_offer_what_their_type_allows_and_the_pick_marks_one_primary(self):
        self.seed("full")
        day = self.doc("day")
        with self.subTest("each item type's actions"):
            by_id = {i["id"]: i for sec in day["sections"].values() for i in sec}
            self.assertEqual(self.keys(by_id["projects/project-x.md"]["actions"]), PAGE_KEYS)
            ms = next(i for i in by_id.values() if i["type"] == "milestone")
            self.assertEqual(self.keys(ms["actions"]), ["tick"])
            meeting = next(i for i in by_id.values() if i["type"] == "meeting")
            self.assertEqual(self.keys(meeting["actions"]), ["start", "topic"])
        with self.subTest("the pick marks one primary action by its reason"):
            picked = {}
            for e in day["pick"]:
                primary = [a["key"] for a in e["item"]["actions"] if a["primary"]]
                self.assertLessEqual(len(primary), 1)
                picked[(e["reason"], e["item"]["type"])] = primary
            self.assertEqual(picked[("meeting_today", "meeting")], ["start"])
            self.assertEqual(picked[("focus", "page")], ["next"])
            self.assertEqual(picked[("due_soon", "page")], ["due"])
            self.assertEqual(picked[("due_soon", "milestone")], ["tick"])
        with self.subTest("the sections' copy of an item is not marked primary"):
            self.assertFalse(any(a["primary"] for items in day["sections"].values()
                                 for i in items for a in i["actions"]))

    @budget(0.6, "reads the day of a plain and a locked store, and a plain page, inbox and series")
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
                    self.assertTrue(all(e["actions"] == [] for e in inbox["entries"]))
                    self.assertTrue(all(m["actions"] == [] for m in page["milestones"]["items"]))
                    self.assertTrue(all(s["actions"] == []
                                        for s in self.doc("meet", "--series", setup=setup)["series"]))


if __name__ == "__main__":
    unittest.main()

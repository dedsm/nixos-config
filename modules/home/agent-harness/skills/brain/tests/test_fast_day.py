"""`brain day`: limits, the pick ranking and its overflow, the sections and their
flags, the summary and balance, the JSON contract, the no-store document, parity
with `health`, and the session-hook text. Fast tier: no git. Every `--json`
document a test reads is checked against its schema by the fixture."""

from __future__ import annotations

import json
import os
import unittest
from unittest import mock

from fixture import budget, load_brain, schema
from workload import V, WorkloadCase, fm, task

OWED = '[tasks]\nowed_tag = "owed"\nwaiting_tag = "waiting"\n'


class Limits(WorkloadCase):
    def setUp(self):
        super().setUp()
        self.put("projects/f1.md", fm("F1", attention="focus", next="go"))
        self.put("projects/w1.md", fm("W1"))
        self.put("projects/w2.md", fm("W2"))
        self.put("projects/t1.md", fm("T1", attention="tracking"))
        self.put("projects/o1.md", fm("O1", owner="sam-roe"))
        self.put("projects/b1.md", fm("B1", status="blocked"))
        self.put("projects/i1.md", fm("I1", status="idea"))
        self.put("goals/g1.md", fm("G1", "goal", attention="focus"))

    def groups(self, text):
        """{group: [paths]} as `_limit_groups` selects them under brain.toml `text`."""
        self.config(text)
        with mock.patch.dict(os.environ, {**self.sb.env, **self.env}, clear=True):
            b = load_brain()
            return {k: items for k, _, items in b._limit_groups(b._all_pages_parsed(),
                                                                 b._load_config())}

    def test_the_selectors(self):
        with self.subTest("the defaults select what the design says"):
            g = self.groups("[limits.focus]\nmax = 9\n[limits.active]\nmax = 9\n"
                            "[limits.tracking]\nmax = 9\n")
            self.assertEqual(g["focus"], ["goals/g1.md", "projects/f1.md"])
            self.assertEqual(g["active"], ["projects/f1.md", "projects/o1.md", "projects/w1.md",
                                           "projects/w2.md"])
            self.assertEqual(g["tracking"], ["projects/t1.md"])
        with self.subTest("one page counts in every group that selects it"):
            g = self.groups('[limits.focus]\nmax = 1\nkinds = ["project"]\n'
                            '[limits.active]\nmax = 1\nattentions = ["focus", "none"]\n')
            self.assertEqual(g["focus"], ["projects/f1.md"])
            self.assertIn("projects/f1.md", g["active"])
        with self.subTest("statuses"):
            g = self.groups('[limits.active]\nmax = 9\nstatuses = ["active", "blocked"]\n')
            self.assertIn("projects/b1.md", g["active"])
            self.assertNotIn("projects/i1.md", g["active"])
        with self.subTest("owner"):
            self.assertEqual(self.groups('[limits.active]\nmax = 9\nowner = "other"\n')["active"],
                             ["projects/o1.md"])
            mine = self.groups('[limits.active]\nmax = 9\nowner = "me"\n')["active"]
            self.assertNotIn("projects/o1.md", mine)
            self.assertIn("projects/w1.md", mine)
        with self.subTest("the `none` attention means no attention set"):
            self.assertEqual(self.groups('[limits.active]\nmax = 9\nattentions = ["none"]\n')
                             ["active"], ["projects/o1.md", "projects/w1.md", "projects/w2.md"])

    @budget(0.6, "five in-process `day` runs, one per configuration")
    def test_the_limit_token_and_where_it_shows(self):
        def limits(text):
            self.config(text)
            doc = self.day_json()
            return {lim["key"]: lim for lim in doc["limits"]}, doc
        with self.subTest("a group with no maximum is not listed"):
            lims, doc = limits("")
            self.assertEqual((lims, doc["summary"]["over_limits"]), ({}, []))
            self.assertNotIn("limit", self.keys(doc))
        with self.subTest("silent at the maximum"):
            lims, doc = limits("[limits.active]\nmax = 4\n")
            self.assertEqual((lims["active"]["count"], lims["active"]["over"]), (4, False))
            self.assertNotIn("limit", self.keys(doc))
        with self.subTest("fires above it"):
            lims, doc = limits("[limits.active]\nmax = 3\n")
            self.assertEqual((lims["active"]["count"], lims["active"]["over"]), (4, True))
            (tok,) = [t for t in doc["tokens"] if t["key"] == "limit"]
            self.assertEqual((tok["class"], tok["count"], tok["detail"]),
                             ("workload", 1, "active 4>3"))
            self.assertIn("brain set", tok["remedy"])
            self.assertEqual(doc["summary"]["over_limits"], ["active"])
        with self.subTest("the header line"):
            self.config("[limits.focus]\nmax = 2\n[limits.active]\nmax = 3\n"
                        "[limits.tracking]\nmax = 2\n")
            self.assertIn("focus 2/2 · active 4/3 ⚠ · tracking 1/2", self.ok("day").stdout)
        with self.subTest("pages over a limit are in flight"):
            _, doc = limits("[limits.tracking]\nmax = 0\n[limits.active]\nmax = 1\n")
            (w1,) = [i for i in doc["sections"]["in_flight"] if i["id"] == "projects/w1.md"]
            self.assertIn("over_limit", w1["flags"])


class Pick(WorkloadCase):
    def setUp(self):
        super().setUp()
        self.person()

    def ids(self, doc):
        return [p["item"]["id"] for p in doc["pick"]]

    def test_the_ranking_rules_in_order(self):
        self.config(OWED + "[due]\nlead_days = 3\n[day]\npick_max = 8\n")
        self.put("projects/o1.md", fm("O1", due="2026-12-05"))
        self.put("projects/of.md", fm("OF", due="2026-12-06", attention="focus", next="x"))
        self.put("projects/l1.md", fm("L1", due="2026-12-11"))
        self.put("projects/f1.md", fm("F1", attention="focus", next="walk it"))
        self.put("projects/s1.md", fm("S1", due="2026-12-20"))
        self.put("projects/q1.md", fm("Q1", created="2026-10-01"))
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-01T10:00:00+01:00"),
                    task("u2", ["owed", "pat-doe"], created="2026-12-08T10:00:00+01:00")])
        doc = self.day_json()
        self.assertEqual([p["reason"] for p in doc["pick"]],
                         ["overdue", "overdue", "owed_alert", "due_lead", "focus", "owed",
                          "due_soon", "quiet"])
        self.assertEqual(self.ids(doc), [
            "projects/o1.md", "projects/of.md", "dstask:u1", "projects/l1.md", "projects/f1.md",
            "dstask:u2", "projects/s1.md", "projects/q1.md"])
        self.assertEqual([p["rank"] for p in doc["pick"]], list(range(1, 9)))
        self.assertEqual(doc["summary"]["first_pick"], "projects/o1.md")
        # each item once: the overdue focus page is not also a focus pick
        self.assertEqual(len(set(self.ids(doc))), len(self.ids(doc)))

    def test_the_places(self):
        """`_pick` on ranked candidates: `pick_max` places, `focus_reserve` of
        them kept for the most urgent focus items (capped by how many there
        are), lower ranks filling what is left, ties by date then id."""
        pick = self.module()._pick

        def c(reason, key, ident):
            return (reason, key, {"id": ident})
        over = [c("overdue", f"2026-12-0{n}", f"o{n}") for n in (1, 2, 3)]
        # (name, pick_max, focus_reserve, candidates, picked ids, overflow by reason)
        cases = [
            ("the overflow keeps the reserved focus place", 3, 1,
             over + [c("focus", "2027-01-01", "f1"), c("focus", "9999-99-99", "f2")],
             ["o1", "o2", "f1"], {"overdue": 1, "focus": 1}),
            ("the reserve goes to the most urgent focus items", 3, 2,
             over + [c("focus", "9999-99-99", "aa"), c("focus", "2027-03-01", "zb"),
                     c("focus", "2026-12-20", "za")],
             ["o1", "za", "zb"], {"overdue": 2, "focus": 1}),
            ("no reserve lets the top ranks take every place", 3, 0,
             over + [c("focus", "9999-99-99", "f1")], ["o1", "o2", "o3"], {"focus": 1}),
            ("the reserve is capped by the number of focus items", 3, 2,
             over + [c("focus", "9999-99-99", "f1")], ["o1", "o2", "f1"], {"overdue": 1}),
            ("lower ranks fill what is left", 4, 2,
             [over[0], c("focus", "9999-99-99", "f1"), c("due_soon", "2026-12-12", "s1"),
              c("due_soon", "2026-12-13", "s2")], ["o1", "f1", "s1", "s2"], {}),
            ("the pick is capped at pick_max", 2, 0,
             [c("due_soon", f"2026-12-1{n}", f"s{n}") for n in (1, 2, 3, 4)], ["s1", "s2"],
             {"due_soon": 2}),
            ("ties break by date, then id", 8, 0,
             [c("overdue", "2026-12-05", x) for x in ("b", "a", "c")], ["a", "b", "c"], {}),
            ("each item once, at its best reason", 8, 2,
             [c("focus", "9999-99-99", "o1"), over[0]], ["o1"], {}),
        ]
        for name, pick_max, reserve, cands, ids, more in cases:
            with self.subTest(name):
                got, extra = pick(cands, {"day.pick_max": pick_max, "day.focus_reserve": reserve})
                self.assertEqual([p["item"]["id"] for p in got], ids)
                self.assertEqual([p["rank"] for p in got], list(range(1, len(ids) + 1)))
                self.assertEqual({r: n for r, n in extra.items() if n}, more)
        with self.subTest("each item once: its best reason is the one kept"):
            got, _ = pick([c("focus", "9999-99-99", "o1"), over[0]],
                          {"day.pick_max": 8, "day.focus_reserve": 2})
            self.assertEqual([p["reason"] for p in got], ["overdue"])

    def test_focus_picks_rank_by_due_date_undated_last(self):
        self.config("[day]\npick_max = 8\nfocus_reserve = 2\n")
        self.put("projects/aa.md", fm("AA", attention="focus", next="a"))
        self.put("projects/zb.md", fm("ZB", attention="focus", next="b", due="2027-03-01"))
        self.put("projects/za.md", fm("ZA", attention="focus", next="c", due="2026-12-20"))
        self.put("projects/f0.md", fm("F0", attention="focus"))      # no `next`: not a pick
        doc = self.day_json()
        self.assertEqual(self.ids(doc), ["projects/za.md", "projects/zb.md", "projects/aa.md"])
        self.assertEqual([p["reason"] for p in doc["pick"]], ["focus"] * 3)
        self.assertEqual([p["item"]["date"] for p in doc["pick"]],
                         ["2026-12-20", "2027-03-01", None])
        self.assertEqual([p["item"]["days_until"] for p in doc["pick"]], [11, 82, None])

    def test_a_sensitive_pick_is_named_in_day_but_not_in_its_prompt_line(self):
        self.put("resources/n-0000a1.md", fm("Review of Pat Doe", "resource", "active",
                                             tags=["perf-review"], due="2026-12-05",
                                             extra='subject: "[[pat-doe]]"\n'))
        doc = self.day_json()
        (item,) = doc["sections"]["overdue"]
        self.assertTrue(item["sensitive"])
        self.assertIn("sensitive", item["flags"])
        self.assertEqual(item["type"], "review")
        self.assertEqual(item["title"], "Review of Pat Doe")
        self.assertEqual(doc["summary"]["sensitive"], 1)
        self.assertNotIn("Pat Doe", doc["summary"]["line"])
        self.assertIn("Review of Pat Doe", self.ok("day").stdout)


class Sections(WorkloadCase):
    def test_quiet_work_and_goals(self):
        self.put("projects/q1.md", fm("Q1", created="2026-10-01"))
        self.put("projects/q2.md", fm("Q2", created="2026-10-01", extra="quiet_days: 5\n"))
        self.put("projects/q3.md", fm("Q3", created="2026-10-01", extra="quiet_days: 0\n"))
        self.put("projects/q21.md", fm("Q21", created="2026-11-18"))          # 21 days
        self.put("projects/q22.md", fm("Q22", created="2026-11-17"))          # 22
        self.put("projects/ok.md", fm("OK", created="2026-12-01"))
        self.put("goals/g1.md", fm("G1", "goal", created="2026-10-01"))           # no children
        self.put("goals/g2.md", fm("G2", "goal", created="2026-10-01"))
        self.put("projects/c2.md", fm("C2", created="2026-11-01", parent='"[[g2]]"',
                                      extra="quiet_days: 0\n"))
        self.put("goals/g3.md", fm("G3", "goal", created="2026-12-05"))           # fresh
        doc = self.day_json()
        by = {i["id"]: i for i in doc["sections"]["quiet"]}
        work = [i for i in doc["sections"]["quiet"] if i["id"].startswith("projects/")]
        with self.subTest("quiet over the threshold, most quiet first; quiet_days 0 never"):
            self.assertEqual([i["id"] for i in work],
                             ["projects/q1.md", "projects/q2.md", "projects/q22.md"])
            self.assertIn("over_threshold", by["projects/q1.md"]["flags"])
        with self.subTest("silent at the threshold, quiet above it"):
            self.assertNotIn("projects/q21.md", by)
        with self.subTest("each item carries its threshold and its source"):
            self.assertEqual((by["projects/q1.md"]["quiet_days"], by["projects/q1.md"]["quiet_threshold"],
                              by["projects/q1.md"]["threshold_source"]), (69, 21, "default"))
            self.assertEqual((by["projects/q2.md"]["quiet_threshold"],
                              by["projects/q2.md"]["threshold_source"]), (5, "page"))
        with self.subTest("goals are never quiet but can be stalled or orphaned"):
            self.assertIn("orphaned", by["goals/g1.md"]["flags"])
            self.assertIn("stalled", by["goals/g2.md"]["flags"])
            self.assertNotIn("stalled", by["goals/g3.md"]["flags"])
            self.assertTrue(all("over_threshold" not in by[g]["flags"]
                                for g in ("goals/g1.md", "goals/g2.md", "goals/g3.md")))
            toks = {t["key"]: t for t in doc["tokens"]}
            self.assertEqual(toks["quiet"]["count"], 3)                 # the goals not among them
            self.assertEqual(toks["goals"]["class"], "workload")
        with self.subTest("brain.toml's threshold"):
            self.config("[quiet]\nordinary = 30\n")
            by = {i["id"]: i for i in self.day_json()["sections"]["quiet"]}
            self.assertEqual((by["projects/q1.md"]["quiet_threshold"],
                              by["projects/q1.md"]["threshold_source"]), (30, "brain.toml"))

    def test_in_flight_blocked_and_unscheduled(self):
        self.put("projects/f1.md", fm("F1", attention="focus", next="go"))
        self.put("projects/f0.md", fm("F0", attention="focus"))
        self.put("projects/w1.md", fm("W1"))
        self.put("projects/t1.md", fm("T1", attention="tracking"))
        self.put("projects/b1.md", fm("B1", status="blocked"))
        self.put("projects/p1.md", fm("P1", status="planned"))
        self.put("projects/p2.md", fm("P2", status="planned", due="2027-03-01"))
        self.put("projects/p3.md", fm("P3", status="planned")
                 + "\n## Milestones\n\n- [ ] 2027-03-01 — x\n")
        self.put("projects/i1.md", fm("I1", status="idea"))
        doc = self.day_json()
        with self.subTest("in flight: focus pages with next first, then the active group"):
            flight = doc["sections"]["in_flight"]
            self.assertEqual((flight[0]["id"], flight[0]["next"]), ("projects/f1.md", "go"))
            self.assertEqual(sorted(i["id"] for i in flight[1:]),
                             ["projects/f0.md", "projects/w1.md"])
        with self.subTest("blocked, and planned work with no date"):
            self.assertEqual([i["id"] for i in doc["sections"]["blocked"]], ["projects/b1.md"])
            self.assertEqual([i["id"] for i in doc["sections"]["unscheduled"]], ["projects/p1.md"])
            self.assertIn("unscheduled", doc["sections"]["unscheduled"][0]["flags"])
            self.assertEqual((doc["summary"]["blocked"], doc["summary"]["unscheduled"]), (1, 1))
            self.assertEqual(self.keys(doc), [])                 # planned pages never push

    def test_horizon_lists_live_half_and_year_goals(self):
        self.put("goals/y1.md", fm("Y1", "goal", horizon="year", due="2027-06-30")
                 + "\n## Milestones\n\n- [ ] 2027-02-01 — first\n- [ ] 2027-01-15 — earlier\n")
        self.put("goals/h1.md", fm("H1", "goal", horizon="half"))
        self.put("goals/q1.md", fm("Q1", "goal"))
        self.put("goals/yd.md", fm("YD", "goal", status="done", horizon="year"))
        doc = self.day_json()
        by = {i["id"]: i for i in doc["sections"]["horizon"]}
        self.assertEqual(sorted(by), ["goals/h1.md", "goals/y1.md"])
        y1 = by["goals/y1.md"]
        self.assertEqual((y1["date"], y1["days_until"]), ("2027-06-30", 203))
        self.assertEqual(y1["next_milestone"], {"date": "2027-01-15", "text": "earlier"})
        self.assertIsNone(by["goals/h1.md"]["next_milestone"])
        full = self.ok("day", "--full").stdout
        self.assertIn("Y1 · due 2027-06-30 (in 203d) · next milestone 2027-01-15 — earlier", full)


class Invariant(WorkloadCase):
    """Every workload token has an item in a section that shows it."""

    SECTIONS = {"overdue": ["overdue"], "quiet": ["quiet"], "goals": ["quiet"],
                "owed": ["owed"], "due_soon": ["due_soon"], "limit": ["in_flight"],
                "meetings": ["overdue"], "review_missing": ["prepare"]}

    def test_the_table_covers_every_workload_token(self):
        b = self.module()
        workload = {k for k, (cls, _) in b.TOKEN_TABLE.items() if cls == "workload"}
        self.assertEqual(workload - set(self.SECTIONS), set(),
                         "a new workload token needs its section here and in `day`")

    def test_each_token_shows_an_item(self):
        self.person()
        self.put("projects/o1.md", fm("O1", due="2026-12-05"))
        self.put("projects/s1.md", fm("S1", due="2026-12-10"))
        self.put("projects/q1.md", fm("Q1", created="2026-10-01"))
        self.put("goals/g1.md", fm("G1", "goal", created="2026-10-01"))
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-01T10:00:00+01:00")])
        self.put("resources/n-0000a1.md", fm("1:1 with Pat", "resource", created="2026-11-01",
                                             extra='with:\n  - "[[pat-doe]]"\ncadence: 1w\n',
                                             tags=["series"]))
        self.config(OWED + "[due]\nlead_days = 3\n[limits.active]\nmax = 1\n"
                    '[reviews]\ncycle = "6m"\nanchor = 2026-01-08\nlead_days = 30\n')
        doc = self.day_json()
        fired = {t["key"] for t in doc["tokens"] if t["class"] == "workload"}
        self.assertEqual(fired, set(self.SECTIONS))
        for key in fired:
            self.assertTrue(any(doc["sections"][s] for s in self.SECTIONS[key]), key)


class Summary(WorkloadCase):
    @budget(0.4, "three in-process `day --json` runs as the store fills")
    def test_the_summary(self):
        with self.subTest("a quiet store says so"):
            doc = self.day_json()
            self.assertEqual(doc["summary"]["line"], "nothing pending")
            self.assertEqual((doc["pick"], doc["summary"]["first_pick"]), ([], None))
        self.person()
        self.config(OWED + "[limits.active]\nmax = 1\n")
        self.put("projects/o1.md", fm("O1", due="2026-12-05", next="agree scope"))
        self.put("projects/w1.md", fm("W1"))
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-01T10:00:00+01:00")])
        with self.subTest("the prompt line"):
            self.assertEqual(self.day_json()["summary"]["line"],
                             "active 2/1 ⚠ · 1 overdue · 1 owed ⚠ · next: agree scope")
        with self.subTest("the counts"):
            self.put("projects/s1.md", fm("S1", due="2026-12-12"))
            self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-01T10:00:00+01:00"),
                        task("u3", ["owed", "pat-doe"], created="2026-12-08T10:00:00+01:00"),
                        task("u2", ["waiting", "pat-doe"])])
            s = self.day_json()["summary"]
            self.assertEqual((s["overdue"], s["owed"], s["owed_alert"], s["due_soon"],
                              s["waiting"], s["due_lead"], s["meetings_today"]),
                             (1, 2, 1, 1, 1, 0, 0))

    @budget(0.6, "four in-process `day --json` runs with the activity clock given")
    def test_the_balance(self):
        """The balance needs the activity clock: here a page's activity is its
        `updated` date (the degraded clock's empty shape is test_fast_activity's)."""
        empty = {"deep_on": [], "others_quiet": 0, "owed_alert": 0, "line": None}

        def balance():
            code, out, err = self.inproc("day", "--json", clock_ok=True)
            self.assertEqual(code, 0, err)
            return json.loads(out)["summary"]["balance"]
        self.put("projects/deep.md", fm("Deep", created="2026-12-08", updated="2026-12-09"))
        with self.subTest("nothing to balance leaves it empty"):
            self.assertEqual(balance(), empty)
        self.put("projects/idle.md", fm("Idle", created="2026-10-01"))
        with self.subTest("deep on one page while another counted page is quiet"):
            b = balance()
            self.assertEqual(b["deep_on"], ["projects/deep.md"])
            self.assertEqual((b["others_quiet"], b["owed_alert"]), (1, 0))
            self.assertEqual(b["line"], "deep on deep (active today) · 1 other counted page quiet")
        with self.subTest("quiet.focus = 0 keeps it empty"):
            self.config("[quiet]\nfocus = 0\n")
            self.assertEqual(balance(), empty)
        with self.subTest("owed past the alert counts too"):
            (self.store / "projects/idle.md").unlink()
            self.person()
            self.config(OWED)
            self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-01T10:00:00+01:00")])
            self.assertEqual(balance()["line"], "deep on deep (active today) · 1 owed past 3d")


class Documents(WorkloadCase):
    def rich(self):
        self.person()
        self.config(OWED + "[due]\nlead_days = 3\n[limits.active]\nmax = 1\n")
        self.put("projects/o1.md", fm("O1", due="2026-12-05", attention="focus", next="x"))
        self.put("projects/s1.md", fm("S1", due="2026-12-11"))
        self.put("projects/q1.md", fm("Q1", created="2026-10-01"))
        self.put("goals/g1.md", fm("G1", "goal", horizon="year", due="2027-06-30"))
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-01T10:00:00+01:00",
                         due="2026-12-08T00:00:00+01:00"),
                    task("u2", ["waiting", "pat-doe"]), task("u3", ["owed"])])

    def snapshot(self):
        return sorted((p, p.read_bytes()) for p in self.store.rglob("*") if p.is_file())

    @budget(0.4, "`day --json`, `day` and `health --json` over one store")
    def test_the_day_and_health_documents(self):
        self.rich()
        before = self.snapshot()
        day, health = self.day_json(), self.health_json()
        with self.subTest("the day document"):
            self.assertEqual((day["schema"], day["date"]), ("brain.day/1", "2026-12-09"))
            self.assertEqual(day["store"], {"path": str(self.store), "version": V,
                                            "cli_version": V})
            self.assertEqual(day["config"], {"ok": True, "errors": []})
        with self.subTest("every key of every item is always present"):
            keys = None
            for item in [i for sec in day["sections"].values() for i in sec] \
                    + [p["item"] for p in day["pick"]]:
                keys = keys or set(item)
                self.assertEqual(set(item), keys)
        with self.subTest("the health document"):
            self.assertEqual(health["schema"], "brain.health/1")
            self.assertFalse(health["ok"])
            self.assertEqual([i["key"] for i in health["issues"]],
                             [t["key"] for t in health["tokens"]])
            self.assertTrue(all(set(t) == {"key", "class", "count", "detail", "remedy"}
                                for t in health["tokens"]))
            self.assertIsInstance(health["hook"], str)
        with self.subTest("day and health report the same tokens and sources"):
            self.assertEqual(day["tokens"], health["tokens"])
            self.assertEqual(day["sources"], health["sources"])
        with self.subTest("day never changes the store"):
            self.ok("day")
            self.assertEqual(self.snapshot(), before)

    def test_every_enum_of_the_contract_is_in_the_schema(self):
        d = schema("brain.day.v1.json")
        item = d["properties"]["pick"]["items"]["properties"]["item"]["properties"]
        self.assertEqual(set(item["type"]["enum"]), {"page", "milestone", "task", "meeting", "review"})
        self.assertEqual(set(d["properties"]["pick"]["items"]["properties"]["reason"]["enum"]),
                         {"overdue", "owed_alert", "due_lead", "meeting_today", "focus", "owed",
                          "due_soon", "quiet"})
        self.assertEqual(set(item["flags"]["items"]["enum"]), {
            "overdue", "due_today", "in_lead", "in_window", "owed_alert", "over_threshold",
            "stalled", "orphaned", "blocked", "focus", "tracking", "over_limit", "carried",
            "planned_past", "sensitive", "unscheduled"})
        self.assertEqual(set(item["threshold_source"]["enum"]),
                         {"default", "built-in", "brain.toml", "local.toml", "ancestor", "page",
                          "flag", None})
        src = d["properties"]["sources"]["properties"]["dstask"]["properties"]["state"]["enum"]
        self.assertEqual(set(src), {"ok", "unavailable", "off", "skipped", "degraded", "absent",
                                    "locked", "plain", "stale"})
        self.assertEqual(set(d["properties"]["sources"]["properties"]["clock"]["properties"]
                             ["kind"]["enum"]), {"activity", None})

    def test_the_no_store_document(self):
        empty = self.sb.root / "nostore"
        empty.mkdir()
        doc = self.day_json(extra={"BRAIN_DIR": str(empty)})
        self.assertIsNone(doc["store"])
        self.assertEqual(doc["summary"]["line"], "no brain store")
        self.assertTrue(all(s["state"] == "off" and s["detail"] == "no store"
                            for s in doc["sources"].values()))
        self.assertEqual((doc["pick"], doc["tokens"], doc["limits"]), ([], [], []))
        self.assertTrue(all(v == [] for v in doc["sections"].values()))
        r = self.b("day", extra={"BRAIN_DIR": str(empty)})
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "no brain store"))
        r = self.b("health", extra={"BRAIN_DIR": str(empty)})
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        with self.subTest("a missing directory is no store too"):
            self.assertIsNone(self.day_json(extra={"BRAIN_DIR": str(self.sb.root / "missing")})
                              ["store"])

    def test_an_invalid_config_is_a_token_and_the_run_uses_the_defaults(self):
        self.config("[due]\nlead_days = 999\n")
        doc = self.day_json()
        self.assertFalse(doc["config"]["ok"])
        self.assertTrue(any("lead_days" in e for e in doc["config"]["errors"]))
        self.assertIn("config", self.keys(doc))

    def test_the_counts_line_names_the_reach_it_counted(self):
        # A lead longer than the window lists an item beyond the window; the
        # count must not call it "due within" the window.
        self.put("projects/o1.md", fm("O1", due="2026-12-01"))
        self.put("projects/s1.md", fm("S1", due="2026-12-29"))       # 20 days out
        self.config("[due]\nlead_days = 30\n[day]\npick_max = 1\nfocus_reserve = 0\n")
        short = self.ok("day").stdout
        self.assertIn("1 due within 20d", short)
        self.assertNotIn("due within 14d", short)

    @budget(0.4, "`day`, `day --no-dstask` and `day --full` over one store")
    def test_the_text_view_is_short_by_default_and_full_on_request(self):
        self.rich()
        self.put("projects/s2.md", fm("S2", due="2026-12-20"))
        self.put("projects/b1.md", fm("B1", status="blocked"))
        self.put("projects/p1.md", fm("P1", status="planned"))
        self.put("projects/p2.md", fm("P2", status="planned"))
        self.config(OWED + "[due]\nlead_days = 3\n[limits.active]\nmax = 1\n[day]\npick_max = 4\n")
        short = self.ok("day").stdout
        # the header names the store version and the dstask state (§D6)
        self.assertIn(f"brain day — Wed 2026-12-09 · store v{V} · dstask ok", short)
        # the counts line: overflow, due soon outside the pick, waiting with the
        # oldest age, blocked, and planned work with no date (§D5)
        self.assertIn("+ 1 more quiet · 1 due within 14d · 1 waiting (5d) · 1 blocked"
                      " · 2 unscheduled", short)
        self.assertTrue(self.ok("day", "--no-dstask").stdout.splitlines()[0]
                        .endswith(f"store v{V} · dstask skipped"))
        self.assertIn("Pick", short)
        self.assertIn("brain day --full", short)
        self.assertNotIn("Waiting on others", short)
        self.assertLess(len(short.splitlines()), 20)
        full = self.ok("day", "--full").stdout
        for head in ("Overdue", "Owed", "Due soon", "In flight", "Gone quiet", "Waiting on others",
                     "Horizon", "Tokens"):
            self.assertIn(head, full, head)


class Hook(WorkloadCase):
    """`health --hook`, `--class`, `--notify` and the exit codes. The activity
    clock is given as ok so a clean store is clean. The store is the default one
    here (HOME/brain links to it), which the hook does not name; a store that is
    not the default gets a `store:` line first."""

    def setUp(self):
        super().setUp()
        home = self.sb.root / "home-default"
        home.mkdir()
        (home / "brain").symlink_to(self.store)
        self.env["HOME"] = str(home)

    def hook(self, *args, **kw):
        return self.inproc("health", "--no-fetch", "--hook", *args, clock_ok=True, **kw)

    @budget(1.2, "eleven in-process `health` runs (the clock given), one per state of the store")
    def test_the_hook_lines(self):
        """One store taken through each state the hook reports; each step names
        what it checks, and each starts from the store the step before left."""
        store_line = f"store v{V - 1} < cli v{V} — run brain sync"
        pointer = (f"Brain owner's instructions: {self.store}/PERSONAL.md "
                   "— read before writing to the store")
        with self.subTest("a clean store prints nothing"):
            self.assertEqual(self.hook(), (0, "", ""))
            self.assertEqual(self.inproc("health", "--no-fetch", clock_ok=True), (0, "", ""))
        with self.subTest("the degraded clock is a store token that the hook shows"):
            code, out, _ = self.inproc("health", "--no-fetch", "--hook")
            self.assertEqual(code, 1)
            self.assertIn("activity clock degraded (not a git repository)", out)
        template_personal = self.read("PERSONAL.md")
        with self.subTest("the owner's pointer appears once the file is written"):
            self.put("areas/example-goal.md", fm("Example goal", "area"))
            self.put("PERSONAL.md", "# Mine\n\nRead [[example-goal]] first.\n")
            code, out, _ = self.hook()
            self.assertEqual((code, out.strip()), (0, pointer))     # the pointer is not a token
        self.put("PERSONAL.md", template_personal)
        with self.subTest("the store line only"):
            self.put(".brain-version", f"{V - 1}\n")
            code, out, _ = self.hook()
            self.assertEqual((code, out.splitlines()), (1, [store_line]))
        self.put(".brain-version", f"{V}\n")
        self.put("projects/o1.md", fm("O1", due="2026-12-05"))
        with self.subTest("the workload line only, and the JSON carries it"):
            code, out, _ = self.hook()
            self.assertEqual((code, out.splitlines()), (1, ["Workload: 1 overdue — run brain day"]))
            code, out, _ = self.inproc("health", "--no-fetch", "--json", clock_ok=True)
            self.assertEqual((code, json.loads(out)["hook"]),
                             (1, "Workload: 1 overdue — run brain day"))
        with self.subTest("a store other than the default is named first"):
            other = {"HOME": str(self.sb.home)}
            code, out, _ = self.hook(extra=other)
            self.assertEqual((code, out.splitlines()),
                             (1, [f"store: {self.store.resolve()}",
                                  "Workload: 1 overdue — run brain day"]))
            self.put("projects/o1.md", fm("O1"))
            code, out, _ = self.hook(extra=other)
            self.assertEqual((code, out.splitlines()), (0, [f"store: {self.store.resolve()}"]))
        with self.subTest("store lines first, then one workload line, the pointer last"):
            self.person()
            self.config(OWED + "[limits.active]\nmax = 1\n")
            self.put(".brain-version", f"{V - 1}\n")
            self.put("projects/o1.md", fm("O1", due="2026-12-05"))
            self.put("projects/o2.md", fm("O2"))
            self.put("PERSONAL.md", "# Mine\n")
            self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-01T10:00:00+01:00")])
            code, out, _ = self.hook()
            self.assertEqual((code, out.splitlines()), (1, [
                store_line, "Workload: 1 overdue · 1 owed past 3d · active 2/1 — run brain day",
                pointer]))

    @budget(0.5, "four in-process `brain health` runs, one per class filter and output form")
    def test_class_filters(self):
        self.put(".brain-version", f"{V - 1}\n")
        self.put("projects/o1.md", fm("O1", due="2026-12-05"))
        code, out, _ = self.inproc("health", "--no-fetch", "--class", "store", clock_ok=True)
        self.assertEqual((code, "overdue" in out, f"v{V - 1}" in out), (1, False, True))
        code, out, _ = self.inproc("health", "--no-fetch", "--class", "workload", clock_ok=True)
        self.assertEqual((code, "overdue" in out, f"v{V - 1}" in out), (1, True, False))
        code, out, _ = self.inproc("health", "--no-fetch", "--class", "workload", "--json",
                                   clock_ok=True)
        self.assertEqual([t["key"] for t in json.loads(out)["tokens"]], ["overdue"])
        self.put(".brain-version", f"{V}\n")
        self.assertEqual(self.inproc("health", "--no-fetch", "--class", "store",
                                     clock_ok=True)[0], 0)

    @budget(0.4, "three in-process `health` runs (the activity clock given)")
    def test_notify_carries_every_token_workload_first_and_names_no_sensitive_title(self):
        self.put(".brain-version", f"{V - 1}\n")
        self.put("projects/o1.md", fm("O1", due="2026-12-05"))
        self.put("resources/n-0000a1.md", fm("Review of Pat Doe", "resource", "active",
                                             tags=["perf-review"], subject="me", due="2026-12-04"))
        code, out, _ = self.inproc("health", "--no-fetch", "--notify", clock_ok=True)
        self.assertEqual(code, 1)
        self.assertLess(out.index("2 overdue"), out.index(f"store v{V - 1}"))
        self.assertNotIn("Pat Doe", out)
        self.assertNotIn("Pat Doe", self.hook()[1])
        self.assertEqual(self.inproc("health", "--no-fetch", "--notify", clock_ok=True,
                                     extra={"BRAIN_DIR": str(self.sb.root / "none")})[:2], (0, ""))

    @budget(0.3, "six in-process runs, each failing at once")
    def test_an_internal_error_exits_two_and_prints_nothing_on_stdout(self):
        def boom(b):
            def raiser(*a, **k):
                raise RuntimeError("simulated")
            b._state = raiser
        for args in (("health", "--no-fetch", "--hook"), ("health", "--no-fetch", "--notify"),
                     ("health", "--no-fetch", "--json"), ("health", "--no-fetch"),
                     ("day", "--json"), ("day",)):
            with self.subTest(args=args):
                code, out, err = self.inproc(*args, setup=boom)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("simulated", err)
                if args[0] == "day":
                    self.assertEqual(err, "brain day: internal error: RuntimeError: simulated\n")


class ItemsV21(WorkloadCase):
    """v21's additions within brain.day/1 (design v21 §1.5): `stem`, `series`
    and `actions` on every item, a task's `context`, and `summary.badge`."""

    def items(self, doc):
        return [i for sec in doc["sections"].values() for i in sec] + [p["item"] for p in doc["pick"]]

    def test_the_stem_and_series_of_each_item_type(self):
        self.config(OWED)
        self.series()
        self.meeting("n-0000a1", "2026-12-02")
        self.meeting("n-0000a1", "2026-12-09", "planned")
        self.series("n-0000b2", "1:1 with Sam", with_=("sam-roe",))
        self.meeting("n-0000b2", "2026-12-02")             # next (12-09) has no page yet
        self.put("projects/o1.md", fm("O1", due="2026-12-05")
                 + "\n## Milestones\n\n- [ ] 2026-12-12 — cut\n")
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-01T10:00:00+01:00")])
        doc = self.day_json()
        by_type = {}
        for i in self.items(doc):
            by_type.setdefault(i["type"], []).append(i)
        with self.subTest("pages, milestones and tasks"):
            self.assertEqual({i["stem"] for i in by_type["page"] if i["id"] == "projects/o1.md"},
                             {"o1"})
            self.assertEqual({i["stem"] for i in by_type["milestone"]}, {"o1"})
            self.assertEqual({i["stem"] for i in by_type["task"]}, {None})
            self.assertTrue(all(i["series"] is None for t, items in by_type.items()
                                if t != "meeting" for i in items))
            self.assertTrue(all(isinstance(i["actions"], list) for i in self.items(doc)))
        meetings = {i["series"]["stem"]: i for i in by_type["meeting"]}
        with self.subTest("a meeting item is its planned page, and names its series"):
            self.assertEqual(meetings["n-0000a1"]["stem"], "2026-12-09-n-0000a1")
            self.assertEqual(meetings["n-0000a1"]["series"],
                             {"path": "resources/n-0000a1.md", "stem": "n-0000a1",
                              "title": "1:1 with Pat", "sensitive": True})
        with self.subTest("a meeting item without its page has no stem"):
            self.assertIsNone(meetings["n-0000b2"]["stem"])

    def test_a_task_carries_its_project_page_its_sources_and_its_creation_date(self):
        self.config(OWED)
        self.series()
        uuid = "4f2a9c1e-0000-4000-8000-000000000001"
        self.meeting("n-0000a1", "2026-12-02")
        mtg = self.store / "resources/n-0000a1/2026-12-02-n-0000a1.md"
        mtg.write_text(mtg.read_text(encoding="utf-8")
                       + f"- [ ] Pat asked for the options audit by Friday (dstask:{uuid[:8]})\n",
                       encoding="utf-8")
        # a meeting's generated Promises region is no source
        promised = self.store / self.meeting("n-0000a1", "2026-11-25")
        promised.write_text(promised.read_text(encoding="utf-8")
                            + "\n## Promises\n<!-- BEGIN generated: brain meet -->\n"
                            f"- owe: a task — dstask:{uuid[:8]}\n<!-- END generated -->\n",
                            encoding="utf-8")
        self.put("projects/platform-direction.md", fm("Platform direction")
                 + f"\nThe audit feeds the decision: dstask:{uuid}\n")
        self.put("projects/other.md", fm("Other", extra=f'links:\n  - "dstask:{uuid}"\n'))
        self.put("projects/unrelated.md", fm("Unrelated") + "\n- dstask:6 and dstask:ffffffff\n")
        self.tasks([task(uuid, ["owed", "pat-doe"], project="platform-direction",
                         created="2026-12-02T10:00:00+01:00"),
                    task("u2", ["owed"], project="no-such-page", n=2),
                    task("u3", ["owed"], n=3)])
        items = self.items(self.day_json())
        tasks = {i["id"]: i for i in items if i["type"] == "task"}
        ctx = tasks[f"dstask:{uuid}"]["context"]
        self.assertEqual(ctx["project"]["path"], "projects/platform-direction.md")
        self.assertEqual(ctx["created"], "2026-12-02")
        self.assertEqual([(s["page"]["path"], s["date"], s["line"]) for s in ctx["sources"]], [
            ("resources/n-0000a1/2026-12-02-n-0000a1.md", "2026-12-02",
             "Pat asked for the options audit by Friday"),
            ("projects/other.md", None, None),
            ("projects/platform-direction.md", None, "The audit feeds the decision")])
        self.assertTrue(ctx["sources"][0]["page"]["sensitive"])
        self.assertEqual(tasks["dstask:u2"]["context"],
                         {"project": None, "sources": [], "created": "2026-12-04"})
        self.assertIsNone(tasks["dstask:u3"]["context"]["project"])
        self.assertTrue(all(i["context"] is None for i in items if i["type"] != "task"))

    @budget(0.4, "three in-process `day --json` runs, the last one locked")
    def test_the_badge_counts_what_needs_the_person_today(self):
        with self.subTest("nothing: no badge"):
            self.assertIsNone(self.day_json()["summary"]["badge"])
        self.config(OWED)
        self.series()
        self.meeting("n-0000a1", "2026-12-02")             # a meeting today (12-09)
        self.put("projects/o1.md", fm("O1", due="2026-12-05"))                   # overdue
        self.put("projects/f1.md", fm("F1", attention="focus", next="go"))       # not counted
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-01T10:00:00+01:00")])
        with self.subTest("the meeting, the overdue page and the owed task; not the focus pick"):
            doc = self.day_json()
            self.assertEqual(sorted(p["reason"] for p in doc["pick"]),
                             ["focus", "meeting_today", "overdue", "owed_alert"])
            self.assertEqual(doc["summary"]["badge"], "3")
        with self.subTest("null when locked"):
            def locked(b):
                b._crypt_state = lambda hooks=True: b.CryptState(
                    "locked", "no key on this checkout",
                    "brain encrypt --unlock (needs your GPG key)")
            code, out, err = self.inproc("day", "--json", setup=locked)
            self.assertEqual(code, 0, err)
            doc = json.loads(out)
            self.assertEqual(doc["sources"]["encryption"]["state"], "locked")
            self.assertIsNone(doc["summary"]["badge"])


if __name__ == "__main__":
    unittest.main()

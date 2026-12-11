"""`brain day`: limits, the pick ranking and its overflow, the sections and their
flags, the summary and balance, the JSON contract, the no-store document, parity
with `health`, and the session-hook text. Fast tier: no git."""

from __future__ import annotations

import json
import unittest

import schemacheck
from fixture import SKILL, budget
from workload import V, WorkloadCase, fm, task

SCHEMAS = SKILL / "schemas"
OWED = '[tasks]\nowed_tag = "owed"\nwaiting_tag = "waiting"\n'


def schema(name):
    return json.loads((SCHEMAS / name).read_text(encoding="utf-8"))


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

    def limits(self, text):
        self.config(text)
        doc = self.day_json()
        return {lim["key"]: lim for lim in doc["limits"]}, doc

    def test_a_group_with_no_maximum_is_not_listed(self):
        lims, doc = self.limits("")
        self.assertEqual(lims, {})
        self.assertEqual(doc["summary"]["over_limits"], [])
        self.assertNotIn("limit", self.keys(doc))

    def test_the_defaults_select_what_the_design_says(self):
        lims, _ = self.limits("[limits.focus]\nmax = 9\n[limits.active]\nmax = 9\n"
                              "[limits.tracking]\nmax = 9\n")
        self.assertEqual(lims["focus"]["items"], ["goals/g1.md", "projects/f1.md"])
        self.assertEqual(lims["active"]["items"],
                         ["projects/f1.md", "projects/o1.md", "projects/w1.md", "projects/w2.md"])
        self.assertEqual(lims["tracking"]["items"], ["projects/t1.md"])
        self.assertEqual(lims["focus"]["count"], 2)

    def test_the_token_is_silent_at_the_maximum_and_fires_above_it(self):
        lims, doc = self.limits("[limits.active]\nmax = 4\n")
        self.assertEqual((lims["active"]["count"], lims["active"]["over"]), (4, False))
        self.assertNotIn("limit", self.keys(doc))
        lims, doc = self.limits("[limits.active]\nmax = 3\n")
        self.assertEqual((lims["active"]["count"], lims["active"]["over"]), (4, True))
        (tok,) = [t for t in doc["tokens"] if t["key"] == "limit"]
        self.assertEqual((tok["class"], tok["count"], tok["detail"]), ("workload", 1, "active 4>3"))
        self.assertIn("brain set", tok["remedy"])
        self.assertEqual(doc["summary"]["over_limits"], ["active"])

    def test_one_page_counts_in_every_group_that_selects_it(self):
        lims, _ = self.limits("[limits.focus]\nmax = 1\nkinds = [\"project\"]\n"
                              "[limits.active]\nmax = 1\nattentions = [\"focus\", \"none\"]\n")
        self.assertIn("projects/f1.md", lims["focus"]["items"])
        self.assertIn("projects/f1.md", lims["active"]["items"])
        self.assertEqual(lims["focus"]["count"], 1)

    def test_blocked_and_statuses(self):
        lims, _ = self.limits('[limits.active]\nmax = 9\nstatuses = ["active", "blocked"]\n')
        self.assertIn("projects/b1.md", lims["active"]["items"])
        self.assertNotIn("projects/i1.md", lims["active"]["items"])

    def test_owner_selector(self):
        lims, _ = self.limits('[limits.active]\nmax = 9\nowner = "other"\n')
        self.assertEqual(lims["active"]["items"], ["projects/o1.md"])
        lims, _ = self.limits('[limits.active]\nmax = 9\nowner = "me"\n')
        self.assertNotIn("projects/o1.md", lims["active"]["items"])
        self.assertIn("projects/w1.md", lims["active"]["items"])

    def test_the_none_attention_means_no_attention_set(self):
        lims, _ = self.limits('[limits.active]\nmax = 9\nattentions = ["none"]\n')
        self.assertEqual(lims["active"]["items"],
                         ["projects/o1.md", "projects/w1.md", "projects/w2.md"])

    def test_the_header_line(self):
        self.config("[limits.focus]\nmax = 2\n[limits.active]\nmax = 3\n[limits.tracking]\nmax = 2\n")
        r = self.ok("day")
        self.assertIn("focus 2/2 · active 4/3 ⚠ · tracking 1/2", r.stdout)

    def test_pages_over_a_limit_are_in_flight(self):
        self.config("[limits.tracking]\nmax = 0\n[limits.active]\nmax = 1\n")
        doc = self.day_json()
        ids = [i["id"] for i in doc["sections"]["in_flight"]]
        self.assertIn("projects/w1.md", ids)
        self.assertIn("over_limit", [i for i in doc["sections"]["in_flight"]
                                     if i["id"] == "projects/w1.md"][0]["flags"])


class Pick(WorkloadCase):
    def setUp(self):
        super().setUp()
        self.person()

    def ids(self, doc):
        return [p["item"]["id"] for p in doc["pick"]]

    def reasons(self, doc):
        return [p["reason"] for p in doc["pick"]]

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
        self.assertEqual(self.reasons(doc), ["overdue", "overdue", "owed_alert", "due_lead",
                                             "focus", "owed", "due_soon", "quiet"])
        self.assertEqual(self.ids(doc), [
            "projects/o1.md", "projects/of.md", "dstask:u1", "projects/l1.md", "projects/f1.md",
            "dstask:u2", "projects/s1.md", "projects/q1.md"])
        self.assertEqual([p["rank"] for p in doc["pick"]], list(range(1, 9)))
        self.assertEqual(doc["summary"]["first_pick"], "projects/o1.md")
        # each item once: the overdue focus page is not also a focus pick
        self.assertEqual(len(set(self.ids(doc))), len(self.ids(doc)))

    def test_ties_break_by_date_then_id(self):
        for slug in ("b", "a", "c"):
            self.put(f"projects/{slug}.md", fm(slug.upper(), due="2026-12-05"))
        self.assertEqual(self.ids(self.day_json()),
                         ["projects/a.md", "projects/b.md", "projects/c.md"])

    def test_overflow_keeps_the_reserved_focus_places(self):
        self.config("[day]\npick_max = 3\nfocus_reserve = 1\n")
        for n in (1, 2, 3):
            self.put(f"projects/o{n}.md", fm(f"O{n}", due=f"2026-12-0{n}"))
        self.put("projects/f1.md", fm("F1", attention="focus", next="a", due="2027-01-01"))
        self.put("projects/f2.md", fm("F2", attention="focus", next="b"))
        doc = self.day_json()
        self.assertEqual(self.ids(doc), ["projects/o1.md", "projects/o2.md", "projects/f1.md"])
        self.assertEqual(self.reasons(doc), ["overdue", "overdue", "focus"])
        self.assertEqual(doc["summary"]["more"]["overdue"], 1)
        self.assertEqual(doc["summary"]["more"]["focus"], 1)

    def test_focus_picks_rank_by_due_date_then_id_undated_last(self):
        self.config("[day]\npick_max = 8\nfocus_reserve = 2\n")
        self.put("projects/aa.md", fm("AA", attention="focus", next="a"))
        self.put("projects/zb.md", fm("ZB", attention="focus", next="b", due="2027-03-01"))
        self.put("projects/za.md", fm("ZA", attention="focus", next="c", due="2026-12-20"))
        doc = self.day_json()
        self.assertEqual(self.ids(doc), ["projects/za.md", "projects/zb.md", "projects/aa.md"])
        self.assertEqual(self.reasons(doc), ["focus"] * 3)
        self.assertEqual([p["item"]["date"] for p in doc["pick"]],
                         ["2026-12-20", "2027-03-01", None])
        self.assertEqual([p["item"]["days_until"] for p in doc["pick"]], [11, 82, None])

    def test_the_reserve_goes_to_the_most_urgent_focus_pages(self):
        self.config("[day]\npick_max = 3\nfocus_reserve = 2\n")
        for n in (1, 2, 3):
            self.put(f"projects/o{n}.md", fm(f"O{n}", due=f"2026-12-0{n}"))
        self.put("projects/aa.md", fm("AA", attention="focus", next="a"))
        self.put("projects/zb.md", fm("ZB", attention="focus", next="b", due="2027-03-01"))
        self.put("projects/za.md", fm("ZA", attention="focus", next="c", due="2026-12-20"))
        doc = self.day_json()
        self.assertEqual(self.ids(doc), ["projects/o1.md", "projects/za.md", "projects/zb.md"])
        self.assertEqual(doc["summary"]["more"]["focus"], 1)
        self.assertEqual(doc["summary"]["more"]["overdue"], 2)

    def test_no_reserve_lets_the_top_ranks_take_every_place(self):
        self.config("[day]\npick_max = 3\nfocus_reserve = 0\n")
        for n in (1, 2, 3):
            self.put(f"projects/o{n}.md", fm(f"O{n}", due=f"2026-12-0{n}"))
        self.put("projects/f1.md", fm("F1", attention="focus", next="a"))
        doc = self.day_json()
        self.assertEqual(self.reasons(doc), ["overdue"] * 3)
        self.assertEqual(doc["summary"]["more"]["focus"], 1)

    def test_the_reserve_is_capped_by_the_number_of_focus_items(self):
        self.config("[day]\npick_max = 3\nfocus_reserve = 2\n")
        for n in (1, 2, 3):
            self.put(f"projects/o{n}.md", fm(f"O{n}", due=f"2026-12-0{n}"))
        self.put("projects/f1.md", fm("F1", attention="focus", next="a"))
        doc = self.day_json()
        self.assertEqual(self.reasons(doc), ["overdue", "overdue", "focus"])
        self.assertEqual(doc["summary"]["more"]["overdue"], 1)

    def test_lower_ranks_fill_what_is_left(self):
        self.config("[day]\npick_max = 4\nfocus_reserve = 2\n")
        self.put("projects/o1.md", fm("O1", due="2026-12-01"))
        self.put("projects/f1.md", fm("F1", attention="focus", next="a"))
        self.put("projects/s1.md", fm("S1", due="2026-12-12"))
        self.put("projects/s2.md", fm("S2", due="2026-12-13"))
        doc = self.day_json()
        self.assertEqual(self.reasons(doc), ["overdue", "focus", "due_soon", "due_soon"])
        self.assertEqual(sum(doc["summary"]["more"].values()), 0)

    def test_a_focus_page_without_next_is_not_a_pick(self):
        self.put("projects/f1.md", fm("F1", attention="focus"))
        self.assertEqual(self.day_json()["pick"], [])

    def test_the_pick_is_capped_at_pick_max(self):
        self.config("[day]\npick_max = 2\nfocus_reserve = 0\n")
        for n in (1, 2, 3, 4):
            self.put(f"projects/s{n}.md", fm(f"S{n}", due=f"2026-12-1{n}"))
        doc = self.day_json()
        self.assertEqual(len(doc["pick"]), 2)
        self.assertEqual(doc["summary"]["more"]["due_soon"], 2)

    def test_a_sensitive_pick_is_named_in_day_but_not_in_its_prompt_line(self):
        self.person()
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
        r = self.ok("day")
        self.assertIn("Review of Pat Doe", r.stdout)


class Sections(WorkloadCase):
    def test_in_flight_lists_focus_pages_with_next_then_the_active_group(self):
        self.put("projects/f1.md", fm("F1", attention="focus", next="go"))
        self.put("projects/f0.md", fm("F0", attention="focus"))
        self.put("projects/w1.md", fm("W1"))
        self.put("projects/t1.md", fm("T1", attention="tracking"))
        ids = [i["id"] for i in self.day_json()["sections"]["in_flight"]]
        self.assertEqual(ids[0], "projects/f1.md")
        self.assertEqual(sorted(ids[1:]), ["projects/f0.md", "projects/w1.md"])
        self.assertEqual(self.day_json()["sections"]["in_flight"][0]["next"], "go")

    def test_quiet_work_carries_its_threshold_and_its_source(self):
        self.put("projects/q1.md", fm("Q1", created="2026-10-01"))
        self.put("projects/q2.md", fm("Q2", created="2026-10-01", extra="quiet_days: 5\n"))
        self.put("projects/q3.md", fm("Q3", created="2026-10-01", extra="quiet_days: 0\n"))
        self.put("projects/ok.md", fm("OK", created="2026-12-01"))
        self.config("[quiet]\nordinary = 30\n")
        doc = self.day_json()
        by = {i["id"]: i for i in doc["sections"]["quiet"]}
        self.assertEqual(sorted(by), ["projects/q1.md", "projects/q2.md"])    # q3: never quiet
        self.assertEqual((by["projects/q1.md"]["quiet_days"], by["projects/q1.md"]["quiet_threshold"],
                          by["projects/q1.md"]["threshold_source"]), (69, 30, "brain.toml"))
        self.assertEqual((by["projects/q2.md"]["quiet_threshold"],
                          by["projects/q2.md"]["threshold_source"]), (5, "page"))
        self.assertIn("over_threshold", by["projects/q1.md"]["flags"])
        self.assertEqual([i["id"] for i in doc["sections"]["quiet"]][0], "projects/q1.md")  # most quiet
        self.assertEqual(self.keys(doc), ["quiet"])

    def test_quiet_is_silent_at_the_threshold_and_fires_above_it(self):
        self.put("projects/q1.md", fm("Q1", created="2026-11-18"))             # 21 days
        self.assertEqual(self.keys(self.day_json()), [])
        self.put("projects/q1.md", fm("Q1", created="2026-11-17"))             # 22
        self.assertEqual(self.keys(self.day_json()), ["quiet"])

    def test_default_source_names_the_default(self):
        self.put("projects/q1.md", fm("Q1", created="2026-10-01"))
        (item,) = self.day_json()["sections"]["quiet"]
        self.assertEqual((item["quiet_threshold"], item["threshold_source"]), (21, "default"))

    def test_goals_are_never_quiet_but_can_be_stalled_or_orphaned(self):
        self.put("goals/g1.md", fm("G1", "goal", created="2026-10-01"))           # no children
        self.put("goals/g2.md", fm("G2", "goal", created="2026-10-01"))
        self.put("projects/c2.md", fm("C2", created="2026-11-01", parent='"[[g2]]"',
                                      extra="quiet_days: 0\n"))
        self.put("goals/g3.md", fm("G3", "goal", created="2026-12-05"))           # fresh
        doc = self.day_json()
        flags = {i["id"]: i["flags"] for i in doc["sections"]["quiet"]}
        self.assertIn("orphaned", flags["goals/g1.md"])
        self.assertIn("stalled", flags["goals/g2.md"])
        self.assertNotIn("goals/g3.md", [k for k in flags if "stalled" in flags[k]])
        self.assertNotIn("quiet", self.keys(doc))
        (tok,) = [t for t in doc["tokens"] if t["key"] == "goals"]
        self.assertEqual(tok["class"], "workload")

    def test_blocked_and_unscheduled(self):
        self.put("projects/b1.md", fm("B1", status="blocked"))
        self.put("projects/p1.md", fm("P1", status="planned"))
        self.put("projects/p2.md", fm("P2", status="planned", due="2027-03-01"))
        self.put("projects/p3.md", fm("P3", status="planned") + "\n## Milestones\n\n- [ ] 2027-03-01 — x\n")
        self.put("projects/i1.md", fm("I1", status="idea"))
        doc = self.day_json()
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
        self.config(OWED + "[due]\nlead_days = 3\n[limits.active]\nmax = 1\n")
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
    def test_a_quiet_store_says_so(self):
        doc = self.day_json()
        self.assertEqual(doc["summary"]["line"], "nothing pending")
        self.assertEqual(doc["pick"], [])
        self.assertIsNone(doc["summary"]["first_pick"])

    def test_the_prompt_line(self):
        self.person()
        self.config(OWED + "[limits.active]\nmax = 1\n")
        self.put("projects/o1.md", fm("O1", due="2026-12-05", next="agree scope"))
        self.put("projects/w1.md", fm("W1"))
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-01T10:00:00+01:00")])
        line = self.day_json()["summary"]["line"]
        self.assertEqual(line, "active 2/1 ⚠ · 1 overdue · 1 owed ⚠ · next: agree scope")

    def test_counts(self):
        self.person()
        self.config(OWED)
        self.put("projects/o1.md", fm("O1", due="2026-12-05"))
        self.put("projects/s1.md", fm("S1", due="2026-12-12"))
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-08T10:00:00+01:00"),
                    task("u2", ["waiting", "pat-doe"])])
        s = self.day_json()["summary"]
        self.assertEqual((s["overdue"], s["owed"], s["owed_alert"], s["due_soon"], s["waiting"],
                          s["due_lead"], s["meetings_today"]), (1, 1, 0, 1, 1, 0, 0))


class Balance(WorkloadCase):
    """The balance needs the activity clock; the tests give it one (a page's
    activity is its `updated` date)."""

    def balance(self):
        code, out, err = self.inproc("day", "--json", clock_ok=True)
        self.assertEqual(code, 0, err)
        return json.loads(out)["summary"]["balance"]

    def deep_and_idle(self):
        self.put("projects/deep.md", fm("Deep", created="2026-10-01", updated="2026-12-09"))
        self.put("projects/idle.md", fm("Idle", created="2026-10-01"))

    def test_deep_on_one_page_while_another_counted_page_is_quiet(self):
        self.deep_and_idle()
        b = self.balance()
        self.assertEqual(b["deep_on"], ["projects/deep.md"])
        self.assertEqual((b["others_quiet"], b["owed_alert"]), (1, 0))
        self.assertEqual(b["line"], "deep on deep (active today) · 1 other counted page quiet")

    def test_owed_past_the_alert_counts_too(self):
        self.person()
        self.config(OWED)
        self.put("projects/deep.md", fm("Deep", created="2026-12-08", updated="2026-12-09"))
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-01T10:00:00+01:00")])
        b = self.balance()
        self.assertEqual(b["line"], "deep on deep (active today) · 1 owed past 3d")

    def test_nothing_to_balance_leaves_it_empty(self):
        self.put("projects/deep.md", fm("Deep", created="2026-12-08", updated="2026-12-09"))
        b = self.balance()
        self.assertEqual((b["deep_on"], b["line"]), ([], None))

    def test_quiet_focus_zero_keeps_it_empty(self):
        self.deep_and_idle()
        self.config("[quiet]\nfocus = 0\n")
        self.assertEqual(self.balance(), {"deep_on": [], "others_quiet": 0, "owed_alert": 0,
                                          "line": None})

    def test_a_degraded_clock_gives_the_empty_shape(self):
        self.deep_and_idle()
        doc = self.day_json()
        self.assertEqual(doc["summary"]["balance"],
                         {"deep_on": [], "others_quiet": 0, "owed_alert": 0, "line": None})
        self.assertEqual(doc["sources"]["clock"]["state"], "degraded")
        self.assertEqual(doc["sources"]["clock"]["detail"], "not a git repository")
        self.assertIn("clock", [t["key"] for t in doc["tokens"]])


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

    def test_the_day_document_matches_its_schema(self):
        self.rich()
        doc = self.day_json()
        self.assertEqual(schemacheck.check(doc, schema("brain.day.v1.json")), [])
        self.assertEqual(doc["schema"], "brain.day/1")
        self.assertEqual(doc["date"], "2026-12-09")
        self.assertEqual(doc["store"], {"path": str(self.store), "version": V,
                                        "cli_version": V})
        self.assertEqual(doc["config"], {"ok": True, "errors": []})

    def test_the_health_document_matches_its_schema(self):
        self.rich()
        doc = self.health_json()
        self.assertEqual(schemacheck.check(doc, schema("brain.health.v1.json")), [])
        self.assertEqual(doc["schema"], "brain.health/1")
        self.assertFalse(doc["ok"])
        self.assertEqual([i["key"] for i in doc["issues"]], [t["key"] for t in doc["tokens"]])
        self.assertTrue(all(set(t) == {"key", "class", "count", "detail", "remedy"}
                            for t in doc["tokens"]))
        self.assertIsInstance(doc["hook"], str)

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

    def test_every_key_of_every_item_is_always_present(self):
        self.rich()
        doc = self.day_json()
        keys = None
        for sec in doc["sections"].values():
            for item in sec:
                keys = keys or set(item)
                self.assertEqual(set(item), keys)
        for p in doc["pick"]:
            self.assertEqual(set(p["item"]), keys)

    def test_the_no_store_document(self):
        empty = self.sb.root / "nostore"
        empty.mkdir()
        r = self.b("day", "--json", extra={"BRAIN_DIR": str(empty)})
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = json.loads(r.stdout)
        self.assertEqual(schemacheck.check(doc, schema("brain.day.v1.json")), [])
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

    def test_a_missing_directory_is_no_store_too(self):
        r = self.b("day", "--json", extra={"BRAIN_DIR": str(self.sb.root / "missing")})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIsNone(json.loads(r.stdout)["store"])

    def test_day_and_health_report_the_same_tokens_and_sources(self):
        self.rich()
        day, health = self.day_json(), self.health_json()
        self.assertEqual(day["tokens"], health["tokens"])
        self.assertEqual(day["sources"], health["sources"])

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

    def test_day_never_changes_the_store(self):
        self.rich()
        before = sorted((p, p.read_bytes()) for p in self.store.rglob("*") if p.is_file())
        self.ok("day")
        self.ok("day", "--json")
        self.assertEqual(before, sorted((p, p.read_bytes())
                                        for p in self.store.rglob("*") if p.is_file()))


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

    def test_a_store_other_than_the_default_is_named_first(self):
        self.put("projects/o1.md", fm("O1", due="2026-12-05"))
        code, out, _ = self.hook(extra={"HOME": str(self.sb.home)})
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), [f"store: {self.store.resolve()}",
                                            "Workload: 1 overdue — run brain day"])
        self.put("projects/o1.md", fm("O1"))
        code, out, _ = self.hook(extra={"HOME": str(self.sb.home)})
        self.assertEqual((code, out.splitlines()), (0, [f"store: {self.store.resolve()}"]))

    def hook(self, *args, **kw):
        return self.inproc("health", "--no-fetch", "--hook", *args, clock_ok=True, **kw)

    def test_clean_prints_nothing(self):
        self.assertEqual(self.hook(), (0, "", ""))
        self.assertEqual(self.inproc("health", "--no-fetch", clock_ok=True), (0, "", ""))

    def test_store_only(self):
        self.put(".brain-version", f"{V - 1}\n")
        code, out, _ = self.hook()
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), [f"store v{V - 1} < cli v{V} — run brain sync"])

    def test_workload_only(self):
        self.put("projects/o1.md", fm("O1", due="2026-12-05"))
        code, out, _ = self.hook()
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["Workload: 1 overdue — run brain day"])

    def test_both_store_lines_first_then_one_workload_line(self):
        self.person()
        self.config(OWED + "[limits.active]\nmax = 1\n")
        self.put(".brain-version", f"{V - 1}\n")
        self.put("projects/o1.md", fm("O1", due="2026-12-05"))
        self.put("projects/o2.md", fm("O2"))
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-01T10:00:00+01:00")])
        code, out, _ = self.hook()
        lines = out.splitlines()
        self.assertEqual(code, 1)
        self.assertEqual(lines[0], f"store v{V - 1} < cli v{V} — run brain sync")
        self.assertEqual(lines[1], "Workload: 1 overdue · 1 owed past 3d · active 2/1 — run brain day")
        self.assertEqual(len(lines), 2)

    def test_the_personal_pointer_appears_only_when_the_file_was_written(self):
        self.assertEqual(self.hook()[1], "")
        self.put("areas/example-goal.md", fm("Example goal", "area"))
        self.put("PERSONAL.md", "# Mine\n\nRead [[example-goal]] first.\n")
        code, out, _ = self.hook()
        self.assertEqual(code, 0)                  # the pointer is not a token
        self.assertEqual(out.strip(), f"Brain owner's instructions: {self.store}/PERSONAL.md "
                                      "— read before writing to the store")

    def test_the_pointer_comes_last(self):
        self.put("PERSONAL.md", "# Mine\n")
        self.put("projects/o1.md", fm("O1", due="2026-12-05"))
        lines = self.hook()[1].splitlines()
        self.assertTrue(lines[0].startswith("Workload:"))
        self.assertTrue(lines[-1].startswith("Brain owner's instructions:"))

    @budget(0.3, "four in-process `brain health` runs, one per class filter and output form")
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

    def test_json_carries_the_hook_text(self):
        self.put("projects/o1.md", fm("O1", due="2026-12-05"))
        code, out, _ = self.inproc("health", "--no-fetch", "--json", clock_ok=True)
        doc = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(doc["hook"], "Workload: 1 overdue — run brain day")

    def test_an_internal_error_exits_two_and_prints_nothing_on_stdout(self):
        def boom(b):
            def raiser(*a, **k):
                raise RuntimeError("simulated")
            b._state = raiser
        for flag in ("--hook", "--notify", "--json", None):
            args = ["health", "--no-fetch"] + ([flag] if flag else [])
            code, out, err = self.inproc(*args, setup=boom)
            self.assertEqual(code, 2, flag)
            self.assertEqual(out, "", flag)
            self.assertIn("simulated", err)

    def test_the_degraded_clock_is_a_store_token_that_the_hook_shows(self):
        code, out, _ = self.inproc("health", "--no-fetch", "--hook")
        self.assertEqual(code, 1)
        self.assertIn("activity clock degraded (not a git repository)", out)


class DayFailures(WorkloadCase):
    def test_an_internal_error_exits_two_and_prints_nothing_on_stdout(self):
        def boom(b):
            def raiser(*a, **k):
                raise RuntimeError("simulated")
            b._state = raiser
        for flag in ("--json", None):
            args = ["day"] + ([flag] if flag else [])
            code, out, err = self.inproc(*args, setup=boom)
            self.assertEqual((code, out), (2, ""), flag)
            self.assertEqual(err, "brain day: internal error: RuntimeError: simulated\n", flag)

    def test_dstask_json_that_is_an_object_is_unavailable_never_no_tasks(self):
        self.config('[tasks]\nowed_tag = "owed"\n')
        self.tasks_file.write_text(json.dumps({"tasks": [task("u1", ["owed"])]}),
                                   encoding="utf-8")
        doc = self.day_json()
        self.assertEqual(doc["sources"]["dstask"],
                         {"state": "unavailable",
                          "detail": "dstask output is not JSON (a list of tasks)"})
        self.assertIn("dstask", self.keys(doc))
        self.assertEqual(doc["sections"]["owed"], [])


class ReviewStillWorks(WorkloadCase):
    def test_review_text_and_json(self):
        self.put("goals/g1.md", fm("G1", "goal", horizon="year", due="2027-06-30"))
        self.put("goals/g2.md", fm("G2", "goal"))
        self.put("projects/p1.md", fm("P1", attention="focus", next="go", parent='"[[g2]]"'))
        r = self.ok("review")
        self.assertIn("Horizon", r.stdout)
        self.assertIn("g1", r.stdout)
        self.assertIn("Goals (1)", r.stdout)
        doc = json.loads(self.ok("review", "--json").stdout)
        self.assertEqual([g["ref"] for g in doc["goals"]], ["g2"])
        self.assertEqual([g["ref"] for g in doc["horizon"]], ["g1"])
        self.assertEqual(doc["dstask_open"], 0)


class ItemsV21(WorkloadCase):
    """v21's additions within brain.day/1 (design v21 §1.5): `stem`, `series`
    and `actions` on every item, and `summary.badge`."""

    def items(self, doc):
        return [i for sec in doc["sections"].values() for i in sec] + [p["item"] for p in doc["pick"]]

    def test_stem_per_item_type(self):
        self.config(OWED)
        self.series()
        self.meeting("n-0000a1", "2026-12-02")
        self.meeting("n-0000a1", "2026-12-09", "planned")
        self.put("projects/o1.md", fm("O1", due="2026-12-05")
                 + "\n## Milestones\n\n- [ ] 2026-12-12 — cut\n")
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-01T10:00:00+01:00")])
        doc = self.day_json()
        by_type = {}
        for i in self.items(doc):
            by_type.setdefault(i["type"], []).append(i)
        self.assertEqual({i["stem"] for i in by_type["page"] if i["id"] == "projects/o1.md"},
                         {"o1"})
        self.assertEqual({i["stem"] for i in by_type["milestone"]}, {"o1"})
        self.assertEqual({i["stem"] for i in by_type["task"]}, {None})
        meeting = by_type["meeting"][0]
        self.assertEqual(meeting["stem"], "2026-12-09-n-0000a1")
        self.assertEqual(meeting["series"], {"path": "resources/n-0000a1.md", "stem": "n-0000a1",
                                             "title": "1:1 with Pat", "sensitive": True})
        self.assertTrue(all(i["series"] is None for t, items in by_type.items()
                            if t != "meeting" for i in items))
        self.assertTrue(all(isinstance(i["actions"], list) for i in self.items(doc)))

    def test_a_task_carries_its_project_page_its_sources_and_its_creation_date(self):
        self.config(OWED)
        self.series()
        uuid = "4f2a9c1e-0000-4000-8000-000000000001"
        self.meeting("n-0000a1", "2026-12-02")
        mtg = self.store / "resources/n-0000a1/2026-12-02-n-0000a1.md"
        mtg.write_text(mtg.read_text(encoding="utf-8")
                       + f"- [ ] Pat asked for the options audit by Friday (dstask:{uuid[:8]})\n",
                       encoding="utf-8")
        self.put("projects/platform-direction.md", fm("Platform direction")
                 + f"\nThe audit feeds the decision: dstask:{uuid}\n")
        self.put("projects/other.md", fm("Other", extra=f'links:\n  - "dstask:{uuid}"\n'))
        self.put("projects/unrelated.md", fm("Unrelated") + "\n- dstask:6 and dstask:ffffffff\n")
        self.tasks([task(uuid, ["owed", "pat-doe"], project="platform-direction",
                         created="2026-12-02T10:00:00+01:00"),
                    task("u2", ["owed"], project="no-such-page", n=2),
                    task("u3", ["owed"], n=3)])
        tasks = {i["id"]: i for i in self.items(self.day_json()) if i["type"] == "task"}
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
        self.assertTrue(all(i["context"] is None for i in self.items(self.day_json())
                            if i["type"] != "task"))

    def test_a_meetings_generated_promises_are_not_a_source(self):
        self.config(OWED)
        self.series()
        uuid = "4f2a9c1e-0000-4000-8000-000000000001"
        self.meeting("n-0000a1", "2026-12-02")
        mtg = self.store / "resources/n-0000a1/2026-12-02-n-0000a1.md"
        mtg.write_text(mtg.read_text(encoding="utf-8")
                       + "\n## Promises\n<!-- BEGIN generated: brain meet -->\n"
                       f"- owe: a task — dstask:{uuid[:8]}\n<!-- END generated -->\n",
                       encoding="utf-8")
        self.tasks([task(uuid, ["owed", "pat-doe"])])
        items = [i for i in self.items(self.day_json()) if i["type"] == "task"]  # pick and owed
        self.assertTrue(items)
        self.assertTrue(all(i["context"]["sources"] == [] for i in items))

    def test_a_meeting_item_without_its_page_has_no_stem(self):
        self.series()
        self.meeting("n-0000a1", "2026-12-02")             # next (12-09) has no page yet
        meeting = next(i for i in self.items(self.day_json()) if i["type"] == "meeting")
        self.assertIsNone(meeting["stem"])
        self.assertEqual(meeting["series"]["stem"], "n-0000a1")

    def test_badge_counts_what_needs_the_person_today(self):
        self.assertIsNone(self.day_json()["summary"]["badge"])
        self.config(OWED)
        self.series()
        self.meeting("n-0000a1", "2026-12-02")             # a meeting today (12-09)
        self.put("projects/o1.md", fm("O1", due="2026-12-05"))                   # overdue
        self.put("projects/f1.md", fm("F1", attention="focus", next="go"))       # not counted
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-01T10:00:00+01:00")])
        doc = self.day_json()
        reasons = sorted(p["reason"] for p in doc["pick"])
        self.assertEqual(reasons, ["focus", "meeting_today", "overdue", "owed_alert"])
        self.assertEqual(doc["summary"]["badge"], "3")

    def test_badge_is_null_when_locked(self):
        self.put("projects/o1.md", fm("O1", due="2026-12-05"))

        def locked(b):
            b._crypt_state = lambda hooks=True: b.CryptState(
                "locked", "no key on this checkout", "brain encrypt --unlock (needs your GPG key)")
        code, out, err = self.inproc("day", "--json", setup=locked)
        self.assertEqual(code, 0, err)
        doc = json.loads(out)
        self.assertEqual(doc["sources"]["encryption"]["state"], "locked")
        self.assertIsNone(doc["summary"]["badge"])
        self.assertEqual(schemacheck.check(doc, schema("brain.day.v1.json")), [])


if __name__ == "__main__":
    unittest.main()

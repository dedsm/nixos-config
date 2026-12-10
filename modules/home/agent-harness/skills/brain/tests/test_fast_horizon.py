"""Long-term planning: the `horizon` field on goals, the nesting rule (an error
in every mode), the index's "Horizon (beyond the quarter)" section and the
quarter-goal rollup. Fast tier: a store directory without git."""

from __future__ import annotations

import json
import re
import unittest

from fixture import quiet
from workload import WorkloadCase, fm


def goal(title, horizon=None, status="active", parent=None, **fields):
    if horizon:
        fields["horizon"] = horizon
    if parent:
        fields["parent"] = f'"[[{parent}]]"'
    return fm(title, "goal", status, **fields)


class Nesting(WorkloadCase):
    def check(self):
        r = self.b("check")
        return r.returncode, quiet(r.stderr)

    def pair(self, parent_h, child_h, **child):
        self.put("goals/g1.md", goal("G1", parent_h))
        self.put("goals/g2.md", goal("G2", child_h, parent="g1", **child))

    def test_a_child_with_an_equal_horizon_is_an_error_with_the_remedy(self):
        self.pair(None, None)
        code, err = self.check()
        self.assertEqual(code, 1)
        self.assertIn("goals/g2.md: horizon nesting", err)
        self.assertIn("brain set g1 horizon half", err)
        self.assertIn("re-parent the child", err)

    def test_the_remedy_names_the_next_longer_horizon_than_the_childs(self):
        self.pair("half", "half")
        self.assertIn("brain set g1 horizon year", self.check()[1])
        self.pair("quarter", "half")
        self.assertIn("brain set g1 horizon year", self.check()[1])

    def test_a_child_that_is_already_the_longest_can_only_be_reparented(self):
        self.pair("year", "year")
        code, err = self.check()
        self.assertEqual(code, 1)
        self.assertIn("re-parent the child", err)
        self.assertNotIn("brain set g1 horizon", err)

    def test_a_longer_parent_is_fine(self):
        for parent_h, child_h in (("year", None), ("year", "quarter"), ("year", "half"),
                                  ("half", "quarter"), ("half", None)):
            self.pair(parent_h, child_h)
            self.assertEqual(self.check()[0], 0, (parent_h, child_h))

    def test_other_parents_are_not_nesting(self):
        self.put("areas/a1.md", fm("A1", "area"))
        self.put("goals/g1.md", goal("G1", parent="a1"))
        self.put("projects/p1.md", fm("P1", parent='"[[g1]]"'))
        self.assertEqual(self.check()[0], 0)

    def test_a_finished_child_is_not_a_live_pair(self):
        self.pair(None, None, finished="2026-12-01")
        self.put("goals/g2.md", goal("G2", status="done", parent="g1", finished="2026-12-01"))
        self.assertEqual(self.check()[0], 0)

    def test_the_gate_reads_the_index_not_the_working_tree(self):
        # check --staged needs git; the staged variant is in the slow tier
        self.pair(None, None)
        self.assertEqual(self.check()[0], 1)

    def test_new_refuses_a_child_that_does_not_reach_less_far(self):
        self.put("goals/g1.md", goal("G1"))
        r = self.b("new", "goal", "g2", "--parent", "g1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("horizon nesting", r.stderr)
        self.assertFalse((self.store / "goals" / "g2.md").exists())
        self.put("goals/g1.md", goal("G1", "year"))
        self.ok("new", "goal", "g2", "--parent", "g1")
        self.assertEqual(self.check()[0], 0)

    def test_new_takes_a_horizon_and_only_for_goals(self):
        self.ok("new", "goal", "g1", "--horizon", "year")
        self.assertRegex(self.read("goals/g1.md"), r"(?m)^horizon: year$")
        r = self.b("new", "project", "p1", "--horizon", "year")
        self.assertEqual(r.returncode, 1)
        self.assertIn("horizon", r.stderr)
        r = self.b("new", "goal", "g2", "--horizon", "decade")
        self.assertEqual(r.returncode, 2)

    def test_set_refuses_what_check_would_refuse(self):
        self.put("goals/g1.md", goal("G1", "year"))
        self.put("goals/g2.md", goal("G2", "quarter", parent="g1"))
        r = self.b("set", "g2", "horizon", "year")
        self.assertEqual(r.returncode, 1)
        self.assertIn("horizon nesting", r.stderr)
        self.assertIn("horizon: quarter", self.read("goals/g2.md"))
        r = self.b("set", "g1", "horizon", "quarter")
        self.assertEqual(r.returncode, 1)
        self.assertIn("horizon: year", self.read("goals/g1.md"))
        self.put("goals/g3.md", goal("G3"))
        r = self.b("set", "g3", "parent", "g2")
        self.assertEqual(r.returncode, 1)
        self.assertIn("horizon nesting", r.stderr)
        self.ok("set", "g2", "horizon", "half")
        self.assertEqual(self.check()[0], 0)

    def test_unset_refuses_what_check_would_refuse(self):
        self.put("goals/y1.md", goal("Y1", "year"))
        self.put("goals/h1.md", goal("H1", "half", parent="y1"))
        self.put("goals/q1.md", goal("Q1", "quarter", parent="h1"))
        r = self.b("unset", "y1", "horizon")
        self.assertEqual(r.returncode, 1)
        self.assertIn("horizon nesting", r.stderr)
        self.assertIn("horizon: year", self.read("goals/y1.md"))
        r = self.b("unset", "h1", "horizon")
        self.assertEqual(r.returncode, 1)
        self.assertIn("horizon: half", self.read("goals/h1.md"))
        self.assertEqual(self.check()[0], 0)
        self.ok("unset", "q1", "horizon")              # quarter is the default: no change in reach
        self.ok("unset", "h1", "parent")               # dropping the parent ends the pair
        self.assertEqual(self.check()[0], 0)

    def test_setting_the_parents_horizon_repairs_a_v19_pair(self):
        self.pair(None, None)
        self.assertEqual(self.check()[0], 1)
        self.ok("set", "g2", "next", "keep going")           # unrelated edits are not blocked
        self.ok("set", "g1", "horizon", "half")
        self.assertEqual(self.check()[0], 0)

    def test_the_review_and_health_do_not_choke_on_a_bad_pair(self):
        self.pair(None, None)
        self.ok("review")
        r = self.b("health", "--no-fetch", "--json")
        self.assertEqual(r.returncode, 1, r.stderr)          # tokens, not a crash (2)
        self.assertEqual(self.keys(json.loads(r.stdout)), ["goals"])      # g2 orphaned


class IndexSection(WorkloadCase):
    def index(self):
        self.ok("reindex")
        return self.read("index.md")

    def section(self, text, title):
        m = re.search(rf"(?ms)^## {re.escape(title)}\n(.*?)(?=^## |\Z|<!-- END)", text)
        return m.group(1).strip() if m else None

    def test_a_fresh_store_has_the_section_and_it_is_empty(self):
        text = self.index()
        self.assertEqual(self.section(text, "Horizon (beyond the quarter)"), "_(none)_")
        self.ok("reindex", "--check")

    def test_the_template_index_is_current(self):
        fresh = (self.store / "index.md").read_text(encoding="utf-8")
        self.ok("reindex")
        self.assertEqual(self.read("index.md"), fresh)

    def test_half_and_year_goals_are_listed_with_their_child_goals(self):
        self.put("goals/y1.md", goal("Y1", "year", summary="the long one"))
        self.put("goals/h1.md", goal("H1", "half", summary="the half one"))
        self.put("goals/q1.md", goal("Q1", parent="y1", summary="this quarter"))
        self.put("goals/q2.md", goal("Q2", summary="also this quarter"))
        self.put("goals/yd.md", goal("YD", "year", status="done"))
        text = self.index()
        hz = self.section(text, "Horizon (beyond the quarter)")
        self.assertEqual(hz.splitlines(), [
            "- [[h1]] — `active` — the half one",
            "- [[y1]] — `active` — the long one",
            "  - [[q1]] — `active` — this quarter",
        ])
        goals = self.section(text, "Goals (this quarter)")
        self.assertIn("[[q1]]", goals)
        self.assertIn("[[q2]]", goals)
        self.assertNotIn("[[y1]]", goals)
        self.assertNotIn("[[h1]]", goals)
        self.assertNotIn("[[yd]]", hz)
        self.ok("reindex", "--check")

    def test_the_section_follows_the_goals_section(self):
        text = self.index()
        order = [m.group(1) for m in re.finditer(r"(?m)^## (.+)$", text)]
        self.assertEqual(order[:2], ["Goals (this quarter)", "Horizon (beyond the quarter)"])


class Rollup(WorkloadCase):
    def test_the_review_rollup_covers_quarter_goals_only(self):
        self.put("goals/y1.md", goal("Y1", "year", due="2027-06-30"))
        self.put("goals/q1.md", goal("Q1", due="2026-12-31"))
        self.put("projects/p1.md", fm("P1", parent='"[[q1]]"'))
        out = self.ok("review").stdout
        self.assertIn("Goals (1)", out)
        self.assertIn("Horizon (1)", out)
        self.assertIn("2027-06-30", out)
        self.assertIn("203d", out)

    def test_the_review_horizon_names_the_next_dated_milestone(self):
        self.put("goals/y1.md", goal("Y1", "year", due="2027-12-31")
                 + "\n## Milestones\n\n- [ ] 2027-03-01 — first half shipped\n"
                 "- [ ] 2027-06-01 — second\n")
        out = self.ok("review").stdout
        self.assertIn("next milestone 2027-03-01 — first half shipped", out)
        doc = json.loads(self.ok("review", "--json").stdout)
        (y1,) = doc["horizon"]
        self.assertEqual(y1["next_milestone"], {"date": "2027-03-01", "text": "first half shipped"})

    def test_a_horizon_goal_is_never_orphaned_or_stalled(self):
        self.put("goals/y1.md", goal("Y1", "year", created="2026-01-01"))
        doc = self.day_json()
        self.assertNotIn("goals", self.keys(doc))
        self.assertEqual([i["id"] for i in doc["sections"]["horizon"]], ["goals/y1.md"])


if __name__ == "__main__":
    unittest.main()

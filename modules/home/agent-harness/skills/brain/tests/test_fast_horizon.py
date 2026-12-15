"""Long-term planning: the `horizon` field on goals, the nesting rule (an error
in every mode), the index's "Horizon (beyond the quarter)" section and the
quarter-goal rollup in `review` and `day`. Fast tier: a store directory without
git; the gate's staged variant of the nesting rule is in test_slow_day."""

from __future__ import annotations

import json
import re
import unittest

from fixture import budget, quiet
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

    def test_check_judges_every_pair(self):
        """Every pair in one store, one `check`: each child's own error line,
        with the remedy naming the next longer horizon than the child's."""
        # stem -> (parent horizon, child horizon, remedy in the error or None for no error)
        pairs = {
            "eq": (None, None, "`brain set eqp horizon half` or re-parent the child"),
            "hh": ("half", "half", "`brain set hhp horizon year` or re-parent the child"),
            "qh": ("quarter", "half", "`brain set qhp horizon year` or re-parent the child"),
            "yy": ("year", "year", "re-parent the child"),
            "yn": ("year", None, None), "yq": ("year", "quarter", None),
            "yh": ("year", "half", None), "hq": ("half", "quarter", None),
            "hn": ("half", None, None),
        }
        for stem, (ph, ch, _) in pairs.items():
            self.put(f"goals/{stem}p.md", goal(stem.upper(), ph))
            self.put(f"goals/{stem}c.md", goal(stem.upper() + "C", ch, parent=f"{stem}p"))
        # other parents are not nesting; a finished child is not a live pair
        self.put("areas/a1.md", fm("A1", "area"))
        self.put("goals/ga.md", goal("GA", parent="a1"))
        self.put("projects/pp.md", fm("PP", parent='"[[ga]]"'))
        self.put("goals/fp.md", goal("FP"))
        self.put("goals/fc.md", goal("FC", status="done", parent="fp", finished="2026-12-01"))
        code, err = self.check()
        self.assertEqual(code, 1)
        lines = [ln for ln in err.splitlines() if ": horizon nesting" in ln]
        for stem, (ph, ch, remedy) in pairs.items():
            with self.subTest(parent=ph, child=ch):
                mine = [ln for ln in lines if f"goals/{stem}c.md: horizon nesting" in ln]
                if remedy is None:
                    self.assertEqual(mine, [])
                else:
                    (line,) = mine
                    self.assertEqual(line.rsplit(": ", 1)[1], remedy, line)
        with self.subTest("an area parent, a project child and a finished child are no pairs"):
            self.assertEqual(len(lines), 4, lines)

    def test_new_takes_a_horizon_and_keeps_the_rule(self):
        with self.subTest("new refuses a child that does not reach less far"):
            self.put("goals/g1.md", goal("G1"))
            r = self.b("new", "goal", "g2", "--parent", "g1")
            self.assertEqual(r.returncode, 1)
            self.assertIn("horizon nesting", r.stderr)
            self.assertFalse((self.store / "goals" / "g2.md").exists())
            self.put("goals/g1.md", goal("G1", "year"))
            self.ok("new", "goal", "g2", "--parent", "g1")
            self.assertEqual(self.check()[0], 0)
        with self.subTest("new takes a horizon, for goals only"):
            self.ok("new", "goal", "g3", "--horizon", "year")
            self.assertRegex(self.read("goals/g3.md"), r"(?m)^horizon: year$")
            r = self.b("new", "project", "p1", "--horizon", "year")
            self.assertEqual(r.returncode, 1)
            self.assertIn("horizon", r.stderr)
            r = self.b("new", "goal", "g4", "--horizon", "decade")
            self.assertEqual(r.returncode, 2)

    @budget(0.4, "eight in-process `set` and `check` runs, each a refusal or its repair")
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
        with self.subTest("setting the parent's horizon repairs a v19 pair"):
            self.pair(None, None)
            self.assertEqual(self.check()[0], 1)
            self.ok("set", "g2", "next", "keep going")           # unrelated edits are not blocked
            self.ok("set", "g1", "horizon", "half")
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

    def test_a_fresh_store_has_the_section_empty_after_the_goals(self):
        fresh = self.read("index.md")
        text = self.index()
        self.assertEqual(text, fresh, "the template's index.md is not what reindex writes")
        self.assertEqual(self.section(text, "Horizon (beyond the quarter)"), "_(none)_")
        order = [m.group(1) for m in re.finditer(r"(?m)^## (.+)$", text)]
        self.assertEqual(order[:2], ["Goals (this quarter)", "Horizon (beyond the quarter)"])
        self.ok("reindex", "--check")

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


class Rollup(WorkloadCase):
    def test_review_and_day_keep_horizon_goals_out_of_the_rollup(self):
        self.put("goals/y1.md", goal("Y1", "year", due="2027-06-30", created="2026-01-01")
                 + "\n## Milestones\n\n- [ ] 2027-03-01 — first half shipped\n"
                 "- [ ] 2027-06-01 — second\n")
        self.put("goals/h1.md", goal("H1", "half", created="2026-01-01"))     # no date, no milestone
        self.put("goals/q1.md", goal("Q1", due="2026-12-31"))
        self.put("projects/p1.md", fm("P1", attention="focus", next="go", parent='"[[q1]]"'))
        with self.subTest("review text"):
            out = self.ok("review").stdout
            for needle in ("Goals (1)", "Horizon (2)", "2027-06-30", "203d",
                           "next milestone 2027-03-01 — first half shipped"):
                self.assertIn(needle, out)
        with self.subTest("review --json"):
            doc = json.loads(self.ok("review", "--json").stdout)
            self.assertEqual([g["ref"] for g in doc["goals"]], ["q1"])
            horizon = {g["ref"]: g for g in doc["horizon"]}
            self.assertEqual(sorted(horizon), ["h1", "y1"])
            self.assertEqual(horizon["y1"]["next_milestone"], {"date": "2027-03-01",
                                                               "text": "first half shipped"})
            self.assertIsNone(horizon["h1"]["next_milestone"])
            self.assertEqual(doc["dstask_open"], 0)
        with self.subTest("a horizon goal is never orphaned or stalled"):
            doc = self.day_json()
            self.assertNotIn("goals", self.keys(doc))
            self.assertEqual(sorted(i["id"] for i in doc["sections"]["horizon"]),
                             ["goals/h1.md", "goals/y1.md"])


if __name__ == "__main__":
    unittest.main()

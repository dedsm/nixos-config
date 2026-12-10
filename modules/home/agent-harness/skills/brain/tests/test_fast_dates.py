"""Dated items: `due`, dated milestones and task `due` through one `_date_items`
and `_due_state`, the lead and window rules, month-end clamping, generated
regions, and `q --due-within`. Fast tier: a store directory without git."""

from __future__ import annotations

import datetime
import hashlib
import json
import unittest

from workload import WorkloadCase, fm, task


def sha8(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


class DueState(WorkloadCase):
    """DAY is 2026-12-09."""

    def doc(self, due, lead=None, status="active", extra="", cfg=None):
        self.put("projects/p1.md", fm("P1", status=status, due=due,
                                      extra=extra + (f"lead_days: {lead}\n" if lead is not None
                                                     else "")))
        if cfg:
            tables = {}
            for (table, key), value in cfg.items():
                tables.setdefault(table, []).append(f"{key} = {value}\n")
            self.config("".join(f"[{t}]\n{''.join(rows)}" for t, rows in tables.items()))
        return self.day_json()

    def test_due_today_is_due_soon_not_overdue(self):
        doc = self.doc("2026-12-09")
        self.assertEqual(doc["sections"]["overdue"], [])
        (item,) = doc["sections"]["due_soon"]
        self.assertEqual((item["id"], item["days_until"], item["date"]),
                         ("projects/p1.md", 0, "2026-12-09"))
        self.assertIn("due_today", item["flags"])
        self.assertNotIn("overdue", item["flags"])
        self.assertEqual(self.keys(doc), [])

    def test_the_day_after_it_is_overdue(self):
        doc = self.doc("2026-12-08")
        (item,) = doc["sections"]["overdue"]
        self.assertEqual((item["days_until"], "overdue" in item["flags"]), (-1, True))
        self.assertEqual(doc["sections"]["due_soon"], [])
        self.assertEqual(self.keys(doc), ["overdue"])
        self.assertEqual(doc["summary"]["overdue"], 1)

    def test_lead_zero_pushes_nothing_even_on_the_due_date(self):
        for due in ("2026-12-09", "2026-12-10", "2026-12-20"):
            self.assertEqual(self.keys(self.doc(due)), [], due)

    def test_the_lead_token_fires_inside_the_lead_and_not_one_day_before(self):
        cfg = {("due", "lead_days"): 3}
        self.assertEqual(self.keys(self.doc("2026-12-12", cfg=cfg)), ["due_soon"])    # 3 = lead
        self.assertEqual(self.keys(self.doc("2026-12-13", cfg=cfg)), [])              # 4
        doc = self.doc("2026-12-09", cfg=cfg)                                          # today
        self.assertEqual(self.keys(doc), ["due_soon"])
        self.assertIn("in_lead", doc["sections"]["due_soon"][0]["flags"])

    def test_the_window_lists_without_pushing(self):
        doc = self.doc("2026-12-23")                      # 14 days: the window's last day
        self.assertEqual(len(doc["sections"]["due_soon"]), 1)
        self.assertIn("in_window", doc["sections"]["due_soon"][0]["flags"])
        self.assertEqual(self.doc("2026-12-24")["sections"]["due_soon"], [])   # 15 days

    def test_the_listing_reaches_as_far_as_the_longer_of_window_and_lead(self):
        cfg = {("due", "window_days"): 2, ("due", "lead_days"): 5}
        doc = self.doc("2026-12-13", cfg=cfg)               # 4 days: past the window, in the lead
        self.assertEqual(len(doc["sections"]["due_soon"]), 1)
        self.assertEqual(self.keys(doc), ["due_soon"])
        self.assertEqual(self.doc("2026-12-15", cfg=cfg)["sections"]["due_soon"], [])   # 6

    def test_a_page_field_overrides_the_store_lead(self):
        cfg = {("due", "lead_days"): 3}
        self.assertEqual(self.keys(self.doc("2026-12-14", lead=5, cfg=cfg)), ["due_soon"])
        self.assertEqual(self.keys(self.doc("2026-12-11", lead=0, cfg=cfg)), [])   # 0 on the page

    def test_an_ancestor_lead_is_inherited(self):
        self.put("areas/a1.md", fm("A1", "area", lead_days=6))
        self.put("projects/p1.md", fm("P1", due="2026-12-15", parent='"[[a1]]"'))
        self.assertEqual(self.keys(self.day_json()), ["due_soon"])

    def test_done_and_archived_are_never_dated_items(self):
        for status in ("done", "archived"):
            doc = self.doc("2026-12-10", status=status, cfg={("due", "lead_days"): 3})
            self.assertEqual(doc["sections"]["due_soon"], [], status)
            self.assertEqual(self.keys(doc), [], status)
            doc = self.doc("2026-12-01", status=status)
            self.assertEqual(doc["sections"]["overdue"], [], status)

    def test_planned_pages_with_a_date_are_dated(self):
        doc = self.doc("2026-12-01", status="planned")
        self.assertEqual(len(doc["sections"]["overdue"]), 1)

    def test_a_task_due_date_is_a_dated_item(self):
        self.tasks([task("u1", due="2026-12-05T00:00:00+01:00", n=3, summary="file taxes"),
                    task("u2", due="2026-12-11T00:00:00+01:00", summary="book travel")])
        self.config("[due]\nlead_days = 3\n")
        doc = self.day_json()
        self.assertEqual([i["id"] for i in doc["sections"]["overdue"]], ["dstask:u1"])
        self.assertEqual([i["id"] for i in doc["sections"]["due_soon"]], ["dstask:u2"])
        self.assertEqual(self.keys(doc), ["due_soon", "overdue"])

    def test_the_review_briefing_counts_the_same_overdue(self):
        # A page `due`, an unticked dated milestone and a task `due`: review reads
        # the same state as health and day, so it counts all three.
        self.doc("2026-12-01")
        self.put("projects/p2.md", fm("P2", due="2027-03-01")
                 + "\n## Milestones\n\n- [ ] 2026-12-05 — ship beta\n")
        self.tasks([task("u1", due="2026-12-04T00:00:00+01:00", summary="file taxes")])
        r = self.ok("review", "--json")
        overdue = json.loads(r.stdout)["overdue"]
        self.assertEqual([(i["type"], i["ref"]) for i in overdue],
                         [("page", "p1"), ("task", None), ("milestone", "p2")])
        self.assertEqual([i["id"] for i in overdue][1], "dstask:u1")
        self.assertEqual(overdue[2]["title"], "ship beta")
        health = self.health_json()
        (tok,) = [t for t in health["tokens"] if t["key"] == "overdue"]
        self.assertEqual(len(overdue), tok["count"])
        text = self.ok("review").stdout
        self.assertIn("Overdue (3)", text)
        self.assertIn("ship beta (milestone of projects/p2.md)", text)
        self.assertIn("file taxes", text)

    def test_the_review_reports_an_unavailable_dstask(self):
        self.use_dstask("exit1")
        doc = json.loads(self.ok("review", "--json").stdout)
        self.assertEqual(doc["dstask"]["state"], "unavailable")
        self.assertEqual(doc["dstask_open"], 0)
        self.assertIn("dstask unavailable", self.ok("review").stdout)


class Milestones(WorkloadCase):
    BODY = ("\n# P1\n\n## Milestones\n\n- [ ] 2026-12-12 — ship the first cut\n"
            "- [x] 2026-12-01 — kick off\n- [ ] write the plan\n")

    def page(self, body=None, status="active", kind="project", **fields):
        text = fm("P1", kind, status, **fields)
        self.put("projects/p1.md", text.split("# P1\n")[0] + (body or self.BODY).lstrip("\n"))

    def test_an_unticked_dated_milestone_is_a_dated_item(self):
        self.page()
        doc = self.day_json()
        (item,) = doc["sections"]["due_soon"]
        text = "ship the first cut"
        self.assertEqual(item["type"], "milestone")
        self.assertEqual(item["id"], f"projects/p1.md#m-2026-12-12-{sha8(text)}")
        self.assertEqual((item["path"], item["title"], item["date"], item["days_until"]),
                         ("projects/p1.md", text, "2026-12-12", 3))

    def test_ticked_and_undated_lines_are_not_dated_items(self):
        self.page()
        doc = self.day_json()
        self.assertEqual(len(doc["sections"]["due_soon"]), 1)
        b = self.module()
        done_total = b._milestones(b.parse_page(self.store / "projects" / "p1.md"))
        self.assertEqual(done_total, (1, 3))              # undated lines count as before

    def test_a_passed_milestone_is_overdue_and_uses_the_pages_lead(self):
        self.page("\n## Milestones\n\n- [ ] 2026-12-05 — plan\n- [ ] 2026-12-11 — draft\n",
                  lead_days=2)
        doc = self.day_json()
        self.assertEqual([i["title"] for i in doc["sections"]["overdue"]], ["plan"])
        self.assertEqual(self.keys(doc), ["due_soon", "overdue"])

    def test_done_pages_and_non_work_pages_hold_no_dated_milestones(self):
        self.page(status="done")
        self.assertEqual(self.day_json()["sections"]["due_soon"], [])
        self.page(kind="resource")
        self.assertEqual(self.day_json()["sections"]["due_soon"], [])

    def test_examples_in_code_and_comments_are_not_milestones(self):
        self.page("\n## Milestones\n\n```\n- [ ] 2026-12-12 — in a fence\n```\n"
                  "<!-- - [ ] 2026-12-12 — in a comment -->\n- [ ] 2026-12-13 — real\n")
        doc = self.day_json()
        self.assertEqual([i["title"] for i in doc["sections"]["due_soon"]], ["real"])

    def test_generated_regions_are_skipped(self):
        self.page("\n## Milestones\n\n<!-- BEGIN generated: example -->\n"
                  "- [ ] 2026-12-12 — generated\n<!-- END generated -->\n"
                  "- [ ] 2026-12-13 — mine\n")
        doc = self.day_json()
        self.assertEqual([i["title"] for i in doc["sections"]["due_soon"]], ["mine"])
        b = self.module()
        self.assertEqual(b._milestones(b.parse_page(self.store / "projects" / "p1.md")), (0, 1))

    def test_the_section_ends_at_the_next_heading(self):
        self.page("\n## Milestones\n\n- [ ] 2026-12-13 — one\n\n## Notes\n\n- [ ] 2026-12-14 — two\n")
        self.assertEqual([i["title"] for i in self.day_json()["sections"]["due_soon"]], ["one"])


class NearMisses(WorkloadCase):
    CASES = {
        "- [ ] 2026-12-3 — short day": "date",
        "- [ ] 2026-13-01 — month 13": "date",
        "- [ ] 2026-02-30 — no such day": "date",
        "- [ ] 2026-12-30 - hyphen": "separator",
        "- [ ] 2026-12-30: colon": "separator",
        "- [ ] 2026-12-30 no separator": "separator",
        "- [ ] 2026-12-30 — ": "text",
        "- [ ] 30/12/2026 — day first": "date",
        "- [ ] 2026/12/30 — slashes": "date",
    }
    GOOD = ["- [ ] 2026-12-30 — fine", "- [x] 2026-12-30 — ticked", "- [ ] write it",
            "- [ ] version 2026 plan", "- [ ] 12 things to do"]

    def scan(self, line):
        b = self.module()
        return b._milestone_findings(f"## Milestones\n\n{line}\n")

    def test_each_near_miss_is_found_with_its_line(self):
        for line, why in self.CASES.items():
            with self.subTest(line=line):
                found = self.scan(line)
                self.assertEqual([n for n, _ in found], [3])
                self.assertIn("- [ ] YYYY-MM-DD — <text>", found[0][1])

    def test_good_lines_are_clean(self):
        for line in self.GOOD:
            with self.subTest(line=line):
                self.assertEqual(self.scan(line), [])

    def test_only_added_lines_can_be_limited(self):
        b = self.module()
        text = "## Milestones\n\n- [ ] 2026-12-3 — old\n- [ ] 2026-12-4 — new\n"
        self.assertEqual([n for n, _ in b._milestone_findings(text)], [3, 4])
        self.assertEqual([n for n, _ in b._milestone_findings(text, only_lines={4})], [4])

    def test_outside_the_section_is_ignored(self):
        b = self.module()
        self.assertEqual(b._milestone_findings("## Notes\n\n- [ ] 2026-12-3 — x\n"), [])

    def test_check_warns_on_an_existing_page(self):
        self.put("projects/p1.md", fm("P1") + "\n## Milestones\n\n- [ ] 2026-12-3 — early\n")
        r = self.b("check")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("projects/p1.md:", r.stderr)
        self.assertIn("milestone", r.stderr)
        self.assertEqual(self.b("check", "--strict").returncode, 1)


class Cadence(WorkloadCase):
    def test_month_arithmetic_clamps_to_the_month_end(self):
        b = self.module()
        D = datetime.date
        cases = [((2026, 1, 31), "1m", (2026, 2, 28)), ((2024, 1, 31), "1m", (2024, 2, 29)),
                 ((2026, 8, 31), "1m", (2026, 9, 30)), ((2026, 12, 15), "1m", (2027, 1, 15)),
                 ((2026, 12, 31), "2m", (2027, 2, 28)), ((2026, 3, 31), "12m", (2027, 3, 31)),
                 ((2024, 2, 29), "12m", (2025, 2, 28)), ((2026, 1, 31), "13m", (2027, 2, 28)),
                 ((2026, 12, 9), "2w", (2026, 12, 23)), ((2026, 12, 9), "10d", (2026, 12, 19)),
                 ((2026, 12, 9), "0d", (2026, 12, 9))]
        for start, spec, want in cases:
            self.assertEqual(b._add_cadence(D(*start), spec), D(*want), (start, spec))

    def test_a_bad_cadence_is_refused(self):
        b = self.module()
        for spec in ("", "m", "1y", "1.5w", "-1d", "1 d"):
            with self.assertRaises(ValueError, msg=spec):
                b._add_cadence(datetime.date(2026, 1, 1), spec)


class GeneratedRegions(WorkloadCase):
    def test_the_index_marker_fits_the_region_grammar(self):
        b = self.module()
        self.ok("reindex")
        text = self.read("index.md")
        m = b.GEN_REGION_RE.search(text)
        self.assertIsNotNone(m)
        self.assertTrue(m.group(0).startswith(b.GEN_BEGIN))
        self.assertTrue(m.group(0).endswith(b.GEN_END))
        self.assertIsNotNone(b.GEN_REGION_RE.fullmatch(
            "<!-- BEGIN generated: evidence -->\nx\n<!-- END generated -->"))

    def test_the_state_lint_skips_a_generated_region_and_keeps_line_numbers(self):
        b = self.module()
        line = "PR #12 merged\n"
        inside = "intro\n<!-- BEGIN generated: x -->\n" + line + "<!-- END generated -->\nPR #13 merged\n"
        hits = b._state_lint(inside)
        self.assertEqual([h[0] for h in hits], [5])
        self.assertEqual([h[0] for h in b._state_lint("intro\n" + line)], [2])


class DueWithin(WorkloadCase):
    def setUp(self):
        super().setUp()
        self.put("projects/soon.md", fm("Soon", due="2026-12-12"))
        self.put("projects/later.md", fm("Later", due="2026-12-30"))
        self.put("projects/past.md", fm("Past", due="2026-12-01"))
        self.put("projects/today.md", fm("Today", due="2026-12-09"))
        self.put("projects/done.md", fm("Done", status="done", due="2026-12-10"))
        self.put("projects/ms.md", fm("Ms") + "\n## Milestones\n\n- [ ] 2026-12-10 — step\n")

    def refs(self, n):
        r = self.ok("q", "--due-within", str(n), "--json")
        return [p["ref"] for p in json.loads(r.stdout)]

    def test_lists_pages_dated_within_n_days_soonest_first(self):
        self.assertEqual(self.refs(3), ["today", "ms", "soon"])

    def test_n_is_inclusive_and_zero_is_today(self):
        self.assertEqual(self.refs(0), ["today"])
        self.assertEqual(self.refs(1), ["today", "ms"])
        self.assertEqual(self.refs(21), ["today", "ms", "soon", "later"])

    def test_overdue_and_done_pages_are_not_included(self):
        self.assertNotIn("past", self.refs(30))
        self.assertNotIn("done", self.refs(30))

    def test_text_output_names_the_date(self):
        r = self.ok("q", "--due-within", "3")
        self.assertIn("2026-12-12", r.stdout)
        self.assertIn("soon", r.stdout)

    def test_a_negative_n_is_a_usage_error(self):
        r = self.b("q", "--due-within", "-1")
        self.assertEqual(r.returncode, 2, r.stdout)
        self.assertIn("--due-within", r.stderr)
        self.assertEqual(r.stdout, "")


if __name__ == "__main__":
    unittest.main()

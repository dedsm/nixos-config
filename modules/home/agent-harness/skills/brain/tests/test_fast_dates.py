"""Dated items: `due`, dated milestones and task `due` through one `_date_items`
and `_due_state`, the lead and window rules, month-end clamping, generated
regions, and `q --due-within` / `--due-before`. Fast tier: a store directory
without git."""

from __future__ import annotations

import datetime
import hashlib
import json
import unittest

from fixture import budget
from workload import SeriesCase, WorkloadCase, fm, task


def sha8(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


class DueState(SeriesCase):
    """DAY is 2026-12-09."""

    def test_the_due_state_rule(self):
        # (days from today, lead, window) -> (days_until, flags), or None: not listed
        cases = [
            ((-1, 0, 14), (-1, ["overdue"])),
            ((0, 0, 14), (0, ["due_today", "in_window"])),            # due today: soon, not overdue
            ((0, 3, 14), (0, ["due_today", "in_lead", "in_window"])),
            ((1, 0, 14), (1, ["in_window"])),                         # a lead of 0 never pushes
            ((3, 3, 14), (3, ["in_lead", "in_window"])),              # the lead's last day
            ((4, 3, 14), (4, ["in_window"])),
            ((14, 0, 14), (14, ["in_window"])),                       # the window's last day
            ((15, 0, 14), None),
            ((4, 5, 2), (4, ["in_lead"])),        # listed as far as the longer of window and lead
            ((6, 5, 2), None),
        ]
        day = datetime.date.fromisoformat(self.day)
        for (offset, lead, window), want in cases:
            with self.subTest(offset=offset, lead=lead, window=window):
                date = (day + datetime.timedelta(days=offset)).isoformat()
                got = self.call("_due_state", date, lead, window)
                self.assertEqual(None if got is None else (got["days_until"], got["flags"]), want)

    def test_every_dated_item_in_day(self):
        """Pages, an ancestor's and a page's own lead, statuses and task dates
        in one store: each item's section and flags, and the tokens they push."""
        self.config("[due]\nlead_days = 3\n")
        self.put("projects/over.md", fm("Over", due="2026-12-08"))
        self.put("projects/today.md", fm("Today", due="2026-12-09"))
        self.put("projects/far.md", fm("Far", due="2026-12-13"))                  # 4: window only
        self.put("projects/plead.md", fm("PLead", due="2026-12-14", lead_days=5))  # page lead
        self.put("projects/pzero.md", fm("PZero", due="2026-12-11", lead_days=0))
        self.put("areas/a1.md", fm("A1", "area", lead_days=6))
        self.put("projects/child.md", fm("Child", due="2026-12-15", parent='"[[a1]]"'))
        self.put("projects/done.md", fm("Done", status="done", due="2026-12-10"))
        self.put("projects/arch.md", fm("Arch", status="archived", due="2026-12-01"))
        self.put("projects/plan.md", fm("Plan", status="planned", due="2026-12-01"))
        self.tasks([task("u1", due="2026-12-05T00:00:00+01:00", n=3, summary="file taxes"),
                    task("u2", due="2026-12-11T00:00:00+01:00", summary="book travel")])
        doc = self.day_json()
        flags = {i["id"]: (sec, i["flags"]) for sec in ("overdue", "due_soon")
                 for i in doc["sections"][sec]}
        want = {
            "projects/over.md": ("overdue", ["overdue"]),
            "projects/plan.md": ("overdue", ["overdue", "planned_past"]),   # planned pages are dated
            "dstask:u1": ("overdue", ["overdue"]),
            "projects/today.md": ("due_soon", ["due_today", "in_lead", "in_window"]),
            "projects/far.md": ("due_soon", ["in_window"]),
            "projects/plead.md": ("due_soon", ["in_lead", "in_window"]),   # the page's lead wins
            "projects/pzero.md": ("due_soon", ["in_window"]),              # 0 on the page
            "projects/child.md": ("due_soon", ["in_lead", "in_window"]),   # the area's lead
            "dstask:u2": ("due_soon", ["in_lead", "in_window"]),           # a task takes the store's
        }
        for item, (sec, fl) in want.items():
            with self.subTest(item):
                self.assertEqual(flags.get(item, (None, None))[0], sec)
                self.assertEqual([f for f in flags[item][1] if f != "sensitive"], fl)
        with self.subTest("done and archived pages are never dated items"):
            self.assertEqual(sorted(flags), sorted(want))
        with self.subTest("the tokens count what is overdue and what is in its lead"):
            toks = {t["key"]: t["count"] for t in doc["tokens"] if t["key"] != "clock"}
            self.assertEqual(toks, {"overdue": 3, "due_soon": 4})
            self.assertEqual(doc["summary"]["overdue"], 3)

    @budget(0.4, "`review --json`, `health --json` and `review` over one store")
    def test_the_review_briefing_counts_the_same_overdue(self):
        # A page `due`, an unticked dated milestone and a task `due`: review reads
        # the same state as health and day, so it counts all three.
        self.put("projects/p1.md", fm("P1", due="2026-12-01"))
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
    BODY = ("\n## Milestones\n\n- [ ] 2026-12-12 — ship the first cut\n"
            "- [x] 2026-12-01 — kick off\n- [ ] write the plan\n")

    def page(self, slug, body, status="active", kind="project", **fields):
        self.put(f"projects/{slug}.md", fm(slug.upper(), kind, status, **fields) + body)

    def test_dated_milestones(self):
        self.page("p1", self.BODY)
        self.page("p2", "\n## Milestones\n\n- [ ] 2026-12-05 — plan\n- [ ] 2026-12-11 — draft\n",
                  lead_days=2)
        self.page("p3", "\n## Milestones\n\n```\n- [ ] 2026-12-12 — in a fence\n```\n"
                  "<!-- - [ ] 2026-12-12 — in a comment -->\n- [ ] 2026-12-13 — real\n")
        self.page("p4", "\n## Milestones\n\n<!-- BEGIN generated: example -->\n"
                  "- [ ] 2026-12-12 — generated\n<!-- END generated -->\n"
                  "- [ ] 2026-12-13 — mine\n")
        self.page("p5", "\n## Milestones\n\n- [ ] 2026-12-13 — one\n\n## Notes\n\n"
                  "- [ ] 2026-12-14 — two\n")
        self.page("p6", self.BODY, status="done")
        self.page("r1", self.BODY, kind="resource")
        doc = self.day_json()
        by = {}
        for sec in ("overdue", "due_soon"):
            for i in doc["sections"][sec]:
                self.assertEqual(i["type"], "milestone", i["id"])
                by.setdefault(i["path"], []).append((sec, i["title"]))
        with self.subTest("an unticked dated milestone is a dated item"):
            (item,) = [i for i in doc["sections"]["due_soon"] if i["path"] == "projects/p1.md"]
            text = "ship the first cut"
            self.assertEqual(item["id"], f"projects/p1.md#m-2026-12-12-{sha8(text)}")
            self.assertEqual((item["title"], item["date"], item["days_until"]),
                             (text, "2026-12-12", 3))
        want = {
            "projects/p1.md": [("due_soon", "ship the first cut")],   # ticked and undated: no items
            "projects/p2.md": [("overdue", "plan"), ("due_soon", "draft")],
            "projects/p3.md": [("due_soon", "real")],                 # not in code or comments
            "projects/p4.md": [("due_soon", "mine")],                 # not in a generated region
            "projects/p5.md": [("due_soon", "one")],                  # the section ends at a heading
        }
        for path, items in want.items():
            with self.subTest(path):
                self.assertEqual(by.get(path), items)
        with self.subTest("done pages and non-work pages hold no dated milestones"):
            self.assertEqual(sorted(by), sorted(want))
        with self.subTest("a passed milestone is overdue; the page's lead pushes the next"):
            self.assertEqual(self.keys(doc), ["due_soon", "overdue"])
        with self.subTest("the milestone count: undated lines count, generated ones do not"):
            b = self.module()
            self.assertEqual(b._milestones(b.parse_page(self.store / "projects/p1.md")), (1, 3))
            self.assertEqual(b._milestones(b.parse_page(self.store / "projects/p4.md")), (0, 1))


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

    def test_the_findings(self):
        find = self.module()._milestone_findings
        for line in self.CASES:
            with self.subTest(near_miss=line):
                found = find(f"## Milestones\n\n{line}\n")
                self.assertEqual([n for n, _ in found], [3])
                self.assertIn("- [ ] YYYY-MM-DD — <text>", found[0][1])
        for line in self.GOOD:
            with self.subTest(good=line):
                self.assertEqual(find(f"## Milestones\n\n{line}\n"), [])
        with self.subTest("only added lines can be limited"):
            text = "## Milestones\n\n- [ ] 2026-12-3 — old\n- [ ] 2026-12-4 — new\n"
            self.assertEqual([n for n, _ in find(text)], [3, 4])
            self.assertEqual([n for n, _ in find(text, only_lines={4})], [4])
        with self.subTest("outside the section is ignored"):
            self.assertEqual(find("## Notes\n\n- [ ] 2026-12-3 — x\n"), [])

    def test_check_warns_on_an_existing_page(self):
        self.put("projects/p1.md", fm("P1") + "\n## Milestones\n\n- [ ] 2026-12-3 — early\n")
        r = self.b("check")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("projects/p1.md:", r.stderr)
        self.assertIn("milestone", r.stderr)
        self.assertEqual(self.b("check", "--strict").returncode, 1)


class Pure(WorkloadCase):
    def test_cadence_arithmetic_clamps_to_the_month_end_and_refuses_a_bad_spec(self):
        b = self.module()
        D = datetime.date
        cases = [((2026, 1, 31), "1m", (2026, 2, 28)), ((2024, 1, 31), "1m", (2024, 2, 29)),
                 ((2026, 8, 31), "1m", (2026, 9, 30)), ((2026, 12, 15), "1m", (2027, 1, 15)),
                 ((2026, 12, 31), "2m", (2027, 2, 28)), ((2026, 3, 31), "12m", (2027, 3, 31)),
                 ((2024, 2, 29), "12m", (2025, 2, 28)), ((2026, 1, 31), "13m", (2027, 2, 28)),
                 ((2026, 12, 9), "2w", (2026, 12, 23)), ((2026, 12, 9), "10d", (2026, 12, 19))]
        for start, spec, want in cases:
            with self.subTest(start=start, spec=spec):
                self.assertEqual(b._add_cadence(D(*start), spec), D(*want))
        for spec in ("", "m", "1y", "1.5w", "-1d", "1 d", "0d", "0w", "0m", "00m"):
            with self.subTest(refused=spec), self.assertRaises(ValueError):
                b._add_cadence(datetime.date(2026, 1, 1), spec)

    def test_generated_regions(self):
        b = self.module()
        with self.subTest("the index marker fits the region grammar"):
            self.ok("reindex")
            m = b.GEN_REGION_RE.search(self.read("index.md"))
            self.assertIsNotNone(m)
            self.assertTrue(m.group(0).startswith(b.GEN_BEGIN))
            self.assertTrue(m.group(0).endswith(b.GEN_END))
            self.assertIsNotNone(b.GEN_REGION_RE.fullmatch(
                "<!-- BEGIN generated: evidence -->\nx\n<!-- END generated -->"))
        with self.subTest("the state lint skips a generated region and keeps line numbers"):
            line = "PR #12 merged\n"
            inside = ("intro\n<!-- BEGIN generated: x -->\n" + line
                      + "<!-- END generated -->\nPR #13 merged\n")
            self.assertEqual([h[0] for h in b._state_lint(inside)], [5])
            self.assertEqual([h[0] for h in b._state_lint("intro\n" + line)], [2])


class DueWithinAndBefore(WorkloadCase):
    @budget(0.6, "seven in-process `q` runs over one store")
    def test_q_by_due_date(self):
        self.put("projects/soon.md", fm("Soon", due="2026-12-12"))
        self.put("projects/later.md", fm("Later", due="2026-12-30"))
        self.put("projects/past.md", fm("Past", due="2026-12-01"))
        self.put("projects/today.md", fm("Today", due="2026-12-09"))
        # `new --status done` stamps `finished` (the page reads as done everywhere)
        self.ok("new", "project", "done", "--status", "done", "--due", "2026-12-10")
        self.put("projects/arch.md", fm("Arch", status="archived", due="2026-12-01"))
        self.put("projects/stuck.md", fm("Stuck", status="blocked", due="2026-12-01"))
        self.put("projects/ms.md", fm("Ms") + "\n## Milestones\n\n- [ ] 2026-12-10 — step\n")

        def refs(n):
            r = self.ok("q", "--due-within", str(n), "--json")
            return [p["ref"] for p in json.loads(r.stdout)]
        # dated within n days, soonest first, n inclusive; never overdue or done
        for n, want in ((0, ["today"]), (1, ["today", "ms"]), (3, ["today", "ms", "soon"]),
                        (21, ["today", "ms", "soon", "later"]),
                        (30, ["today", "ms", "soon", "later"])):
            with self.subTest(due_within=n):
                self.assertEqual(refs(n), want)
        with self.subTest("the text output names the date"):
            r = self.ok("q", "--due-within", "3")
            self.assertIn("2026-12-12", r.stdout)
            self.assertIn("soon", r.stdout)
        with self.subTest("a negative n is a usage error"):
            r = self.b("q", "--due-within", "-1")
            self.assertEqual((r.returncode, r.stdout), (2, ""))
            self.assertIn("--due-within", r.stderr)
        with self.subTest("--due-before hides done and archived pages"):
            out = self.ok("q", "--due-before", "2027-01-01").stdout
            for ref in ("past", "stuck", "soon", "later"):
                self.assertIn(ref, out)
            self.assertNotIn("done", out)
            self.assertNotIn("arch", out)


if __name__ == "__main__":
    unittest.main()

"""Performance reviews and evidence (design D2): the evidence line format and the
one-page-per-subject rule, `brain evidence`, `brain perf` (window, collection,
`--write`, `--new`), review cycles and the `review_missing` token, and the `day`
Prepare section. Fast tier: no git. That `meet`, `evidence` and `perf --write`
leave an ordinary commit (no trailer) is test_slow_series.Carry's meet-commit
test."""

from __future__ import annotations

import datetime
import json
import os
import unittest
from unittest import mock

from fixture import budget
from workload import SeriesCase, fm, task

OWED = '[tasks]\nowed_tag = "owed"\nwaiting_tag = "waiting"\n'
BODY = ("\n## What is judged\n\n## Assessment\n\n## Evidence\n\n## Outcome\n\n")
NEUTRAL_PATH = r"^resources/n-[0-9a-hjkmnp-tv-z]{6}\.md$"


class ReviewCase(SeriesCase):
    def setUp(self):
        super().setUp()
        self.person("pat-doe")
        self.person("sam-roe")
        self.put("areas/example-area.md", fm("Example area", "area"))

    def review(self, slug="review-example", due="2027-01-08", status="planned", subject=None,
               created="2026-12-01", body=BODY, **fields):
        extra = f'subject: "[[{subject}]]"\n' if subject else ""
        self.put(f"resources/{slug}.md", fm("Review", "resource", status, created=created,
                                            due=due, extra=extra, tags=["perf-review"],
                                            parent="[[example-area]]", **fields) + body)
        return f"resources/{slug}.md"

    def evidence_page(self, slug="evidence-self", subject=None, lines=(), created="2026-12-01"):
        extra = f'subject: "[[{subject}]]"\n' if subject else ""
        body = "\n## Evidence\n\n" + "".join(f"{ln}\n" for ln in lines)
        self.put(f"resources/{slug}.md", fm("Evidence", "resource", "active", created=created,
                                            extra=extra, tags=["evidence"]) + body)
        return f"resources/{slug}.md"

    def perf_json(self, ref, day="2027-01-05", *args):
        r = self.ok("perf", ref, "--json", *args, extra={"BRAIN_TODAY": day})
        return json.loads(r.stdout)

    def remove(self, *rels):
        for rel in rels:
            (self.store / rel).unlink(missing_ok=True)


class EvidenceFormat(ReviewCase):
    def test_the_line_format(self):
        ok = self.call
        for line in ("- 2026-12-20 — shipped the memo",
                     "- 2026-12-20 — shipped the memo, saved a week — [[example-area]]",
                     "- 2026-12-20 — ran the incident review (from [[pat-doe]])",
                     "- 2026-12-20 — a thing — [[example-area]] (from [[pat-doe]])"):
            self.assertTrue(ok("_evidence_line_ok", line), line)
        for line in ("2026-12-20 — no dash", "- 2026-12-20 - hyphen", "- 12-20 — short date",
                     "- 2026-12-20 — ", "- 2026-13-40 — impossible date", "* 2026-12-20 — star",
                     "- 2026-12-20 — a — [[x]] — [[y]]"):
            self.assertFalse(ok("_evidence_line_ok", line), line)

    def test_check_judges_the_lines_and_one_page_per_subject(self):
        with self.subTest("a badly formed line is found; a comment in the section is not read"):
            self.put("resources/evidence-self.md", fm("E", "resource", tags=["evidence"])
                     + "\n## Evidence\n\n<!-- - 2026-01-01 — a form example -->\n"
                       "<!-- - yesterday — a commented bad line -->\n"
                       "- 2026-12-20 — fine\n- yesterday — not a date\n")
            code, err = self.check()
            self.assertIn("resources/evidence-self.md", err)
            self.assertEqual(err.count("evidence line"), 1, err)
        self.remove("resources/evidence-self.md")
        with self.subTest("two pages for one subject (none and `me` are the same one)"):
            self.evidence_page("evidence-a")
            self.put("resources/evidence-b.md", fm("E", "resource", tags=["evidence"],
                                                   extra="subject: me\n") + "\n## Evidence\n")
            code, err = self.check()
            self.assertEqual(code, 1)
            self.assertIn("two evidence pages for the same subject", err)
            self.assertIn("evidence-a", err)
            self.assertIn("evidence-b", err)
        self.remove("resources/evidence-a.md", "resources/evidence-b.md")
        with self.subTest("one page each for different subjects is fine"):
            self.evidence_page("evidence-self")
            self.evidence_page("n-0000e1", subject="pat-doe")
            self.evidence_page("n-0000e2", subject="sam-roe")
            code, err = self.check()
            self.assertEqual(code, 0, err)


class EvidenceVerb(ReviewCase):
    def setUp(self):
        super().setUp()
        self.evidence_page("evidence-self")
        self.evidence_page("n-0000e1", subject="pat-doe")

    def ev(self, *args, day="2026-12-20"):
        return self.ok("evidence", *args, extra={"BRAIN_TODAY": day})

    def own_lines(self):
        return [ln for ln in self.read("resources/evidence-self.md").splitlines()
                if ln.startswith("- ")]

    def test_a_line_is_prepended_to_the_page_its_subject_names(self):
        with self.subTest("your own page, dated today, newest first"):
            r = self.ev("shipped the memo")
            self.assertEqual(r.stdout.strip().splitlines()[-1], "resources/evidence-self.md")
            self.ev("second", day="2026-12-21")
            self.assertEqual(self.own_lines(), ["- 2026-12-21 — second",
                                                "- 2026-12-20 — shipped the memo"])
        with self.subTest("--page, --from and --date"):
            self.ev("ran the incident review", "--page", "example-area", "--from", "pat-doe",
                    "--date", "2026-12-15")
            self.assertEqual(self.own_lines()[0], "- 2026-12-15 — ran the incident review — "
                                                  "[[example-area]] (from [[pat-doe]])")
        with self.subTest("a person's page is found by its subject field, not its name"):
            r = self.ev("pat-doe", "owned the migration")
            self.assertEqual(r.stdout.strip().splitlines()[-1], "resources/n-0000e1.md")
            self.assertIn("- 2026-12-20 — owned the migration", self.read("resources/n-0000e1.md"))
            self.assertNotIn("owned the migration", self.read("resources/evidence-self.md"))
        with self.subTest("the result passes check"):
            code, err = self.check()
            self.assertEqual(code, 0, err)
        with self.subTest("the section is inserted after the title when missing"):
            self.put("resources/evidence-self.md", fm("E", "resource", tags=["evidence"])
                     + "\n# E\n\nSome intro.\n")
            self.ev("first")
            self.assertRegex(self.read("resources/evidence-self.md"),
                             r"# E\n\n## Evidence\n\n- 2026-12-20 — first\n")

    def test_refusals_write_nothing(self):
        for args, says in ((["sam-roe", "x"], ["no evidence page for sam-roe",
                                               "brain new resource --evidence --subject sam-roe"]),
                           (["   "], "evidence needs some text"),
                           (["a", "--date", "yesterday"], "--date 'yesterday' is not YYYY-MM-DD"),
                           (["a", "--page", "no-such-page"], "no-such-page"),
                           (["a", "--from", "example-area"], "example-area"),
                           (["line one\nline two"], "one line without [[links]]")):
            with self.subTest(repr(args)):
                self.refused("evidence", *args, says=says, extra={"BRAIN_TODAY": "2026-12-20"})


class Cycles(ReviewCase):
    def hook_finishes(self):
        """The session hook returns with its line (exit 1: something to say,
        here at least the fast tier's degraded clock), never an internal error."""
        r = self.b("health", "--no-fetch", "--hook")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertTrue(r.stdout.strip())

    def declare(self, lead=14, anchor="2026-01-05"):
        self.config(f'[reviews]\ncycle = "6m"\nanchor = {anchor}\nlead_days = {lead}\n')

    def tokens(self, day):
        return self.keys(self.health_json(extra={"BRAIN_TODAY": day}))

    def test_the_next_cycle_date(self):
        d = datetime.date
        f = lambda a, c, t: self.call("_next_cycle_date", d.fromisoformat(a), c, d.fromisoformat(t))
        with self.subTest("the smallest anchor plus k cycles not before today"):
            self.assertEqual(f("2026-01-05", "6m", "2026-12-09"), d(2027, 1, 5))
            self.assertEqual(f("2026-01-05", "6m", "2027-01-05"), d(2027, 1, 5))
            self.assertEqual(f("2026-01-05", "6m", "2026-01-01"), d(2026, 1, 5))
            self.assertEqual(f("2026-12-07", "2w", "2026-12-09"), d(2026, 12, 21))
            self.assertEqual(f("2026-01-31", "1m", "2026-03-01"), d(2026, 3, 31))  # from the anchor, not iterated
        with self.subTest("a cycle that does not advance is refused, never looped"):
            for bad in ("0m", "0w", "0d", "", "6y"):
                with self.assertRaises(ValueError, msg=bad):
                    self.call("_next_cycle_date", d(2026, 6, 15), bad, d(2026, 12, 9))

    def test_a_zero_cycle_is_an_error_and_readers_finish(self):
        with self.subTest("in brain.toml: a config error"):
            self.config('[reviews]\ncycle = "0m"\nanchor = 2026-06-15\n')
            r = self.b("config", "--check")
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("reviews.cycle", r.stdout + r.stderr)
            self.hook_finishes()
        with self.subTest("a zero cycle past validation is skipped by the reader"):
            mod = self.module()
            cfg = mod._default_config()
            cfg.values.update({"reviews.cycle": "0m", "reviews.anchor": datetime.date(2026, 6, 15)})
            with mock.patch.dict(os.environ, {**self.sb.env, **self.env}, clear=True):
                self.assertEqual(mod._review_cycles([], cfg, mod._RefIndex([])), [])
        self.config("")
        with self.subTest("on a person page: a check error"):
            self.put("resources/pat-doe.md", fm("Pat", "resource", tags=["person"],
                                                extra="review_cycle: 0w\nreview_anchor: 2026-06-15\n"))
            code, err = self.check()
            self.assertEqual(code, 1)
            self.assertIn("resources/pat-doe.md: review_cycle", err)
            self.assertEqual(self.b("day", "--json").returncode, 0)
            self.hook_finishes()

    @budget(0.5, "eleven health reads and one day read over five store set-ups")
    def test_review_missing(self):
        """The token fires within `lead_days` of the next cycle date when no
        perf-review page of that subject is due within half a cycle of it."""
        reviews = ("review-a", "n-0000b1", "n-0000b2")
        for name, config, person_cycle, pages, expected in (
                ("nothing fires until a cycle is declared", "", False, (),
                 {"2027-01-01": False}),
                ("it fires inside the lead (27 days out, 11 days out, on the day)", None, False, (),
                 {"2026-12-09": False, "2026-12-25": True, "2027-01-05": True}),
                ("a review page within half a cycle covers it", None, False,
                 (("review-a", "2027-01-08", "planned", None),), {"2026-12-25": False}),
                ("a review page further than half a cycle does not", None, False,
                 (("review-a", "2026-09-30", "planned", None),), {"2026-12-25": True}),
                ("a review's status does not matter", None, False,
                 (("review-a", "2027-01-08", "done", None),), {"2026-12-25": False}),
                ("a report's cycle is not covered by your own review", "[reviews]\nlead_days = 14\n",
                 True, (("n-0000b1", "2027-01-08", "planned", None),), {"2026-12-25": True}),
                ("a report's cycle is covered by a review with them as subject",
                 "[reviews]\nlead_days = 14\n", True,
                 (("n-0000b2", "2027-01-08", "planned", "pat-doe"),), {"2026-12-25": False})):
            with self.subTest(name):
                self.remove(*(f"resources/{r}.md" for r in reviews))
                if config is None:
                    self.declare()
                else:
                    self.config(config)
                self.person("pat-doe", extra="review_cycle: 6m\nreview_anchor: 2026-01-05\n"
                            if person_cycle else "")
                for slug, due, status, subject in pages:
                    self.review(slug, due=due, status=status, subject=subject)
                for day, fires in expected.items():
                    self.assertEqual("review_missing" in self.tokens(day), fires, day)
        with self.subTest("a person without their own cycle is not prepared for"):
            self.remove(*(f"resources/{r}.md" for r in reviews))
            self.person("pat-doe")
            self.declare()
            self.review("review-a", due="2027-01-08")
            doc = self.day_json(extra={"BRAIN_TODAY": "2026-12-25"})
            self.assertEqual([i for i in doc["sections"]["prepare"] if i["type"] == "review"
                              and "n-" in i["id"]], [])

    def test_the_prepare_section(self):
        with self.subTest("a missing review, its token counted"):
            self.declare()
            doc = self.day_json(extra={"BRAIN_TODAY": "2026-12-25"})
            (item,) = doc["sections"]["prepare"]
            self.assertEqual((item["type"], item["date"], item["days_until"]),
                             ("review", "2027-01-05", 11))
            self.assertFalse(item["sensitive"])
            (tok,) = [t for t in doc["tokens"] if t["key"] == "review_missing"]
            self.assertEqual((tok["class"], tok["count"]), ("workload", 1))
        self.config("")
        with self.subTest("open reviews within the lead and no further"):
            self.review("review-near", due="2026-12-20")
            self.review("review-far", due="2027-01-08")
            self.review("review-done", due="2026-12-12", status="done")
            ids = [i["id"] for i in self.day_json()["sections"]["prepare"]]
            self.assertEqual(ids, ["resources/review-near.md"])
            self.config("[reviews]\nlead_days = 40\n")
            ids = sorted(i["id"] for i in self.day_json()["sections"]["prepare"])
            self.assertEqual(ids, ["resources/review-far.md", "resources/review-near.md"])
        self.config("")
        self.remove("resources/review-near.md", "resources/review-far.md")
        with self.subTest("a report's review is sensitive"):
            self.review("n-0000b2", due="2026-12-20", subject="pat-doe")
            (item,) = self.day_json()["sections"]["prepare"]
            self.assertTrue(item["sensitive"])
            self.assertEqual(item["type"], "review")

    def test_perf_new_creates_the_page_the_cycle_asks_for(self):
        day = {"BRAIN_TODAY": "2026-12-25"}
        with self.subTest("your own: a readable path, and the token goes"):
            self.declare()
            r = self.ok("perf", "--new", extra=day)
            path = r.stdout.strip().splitlines()[-1]
            self.assertEqual(path, "resources/review-2027-01-05.md")
            self.assertIn("due: 2027-01-05", self.read(path))
            self.assertNotIn("review_missing", self.tokens("2026-12-25"))
        with self.subTest("a person needs a declared cycle"):
            self.refused("perf", "--new", "sam-roe", says="no review cycle declared", extra=day)
        with self.subTest("a person's review gets a neutral ID"):
            self.person("sam-roe", extra="review_cycle: 6m\nreview_anchor: 2026-01-05\n")
            r = self.ok("perf", "--new", "sam-roe", extra=day)
            path = r.stdout.strip().splitlines()[-1]
            self.assertRegex(path, NEUTRAL_PATH)
            for line in ('subject: "[[sam-roe]]"', "due: 2027-01-05"):
                self.assertIn(line, self.read(path))


class Perf(ReviewCase):
    def setUp(self):
        super().setUp()
        self.config(OWED)
        self.evidence_page(lines=["- 2026-12-20 — shipped the memo — [[example-area]]",
                                  "- 2026-11-01 — an earlier thing"])

    def test_the_window(self):
        with self.subTest("from the evidence page's creation to the due date"):
            self.review(created="2026-12-03")
            doc = self.perf_json("review-example")
            self.assertEqual(doc["window"], {"from": "2026-12-01", "from_exclusive": False,
                                             "to": "2027-01-08"})
            self.assertEqual([e["date"] for e in doc["evidence"]], ["2026-12-20"])
        with self.subTest("from the previous review of the same subject, exclusive"):
            self.review("review-prev", due="2026-12-10", status="done")
            self.review("n-0000b1", due="2026-11-20", subject="pat-doe")     # another subject
            doc = self.perf_json("review-example")
            self.assertEqual(doc["window"], {"from": "2026-12-10", "from_exclusive": True,
                                             "to": "2027-01-08"})
        self.remove("resources/review-prev.md", "resources/n-0000b1.md")
        with self.subTest("without an evidence page, from the review page's creation"):
            self.remove("resources/evidence-self.md")
            doc = self.perf_json("review-example")
            self.assertEqual(doc["window"]["from"], "2026-12-03")

    def test_refusals_write_nothing(self):
        self.put("resources/review-nodue.md", fm("R", "resource", "planned",
                                                 tags=["perf-review"]) + BODY)
        self.review("review-done", status="done")
        day = {"BRAIN_TODAY": "2027-01-05"}
        for args, says in (
                (["review-nodue"], ["no due date", "brain set review-nodue due YYYY-MM-DD"]),
                (["review-nodue", "--write"], ["no due date", "brain set review-nodue due YYYY-MM-DD"]),
                (["example-area"], "is not a perf-review page"),
                (["example-area", "--write"], "is not a perf-review page"),
                (["review-done", "--write"], "is done")):
            with self.subTest(" ".join(args)):
                self.refused("perf", *args, says=says, extra=day)

    def test_the_work_pages_under_the_parent_and_their_log_entries(self):
        self.review()
        self.put("projects/p1.md", fm("P1", started="2026-12-10", parent="[[example-area]]"))
        self.put("projects/p2.md", fm("P2", status="done", finished="2026-12-18",
                                      parent="[[example-area]]"))
        self.put("projects/p3.md", fm("P3", started="2026-10-10", parent="[[example-area]]"))
        self.put("goals/g1.md", fm("G1", "goal", parent="[[example-area]]")
                 + "\n## Milestones\n- [x] a\n- [ ] b\n")
        self.put("log.md", "# Log\n\n- 2026-12-20 — shipped [[p1]]\n- 2026-10-01 — old [[p3]]\n")
        self.put("log-archive/2026.md", "# Log archive — 2026\n\n- 2026-12-11 — began [[p1]]\n"
                                        "- 2026-10-01 — before the window [[p1]]\n")
        doc = self.perf_json("review-example")
        pages = {p["path"]: p for p in doc["pages"]}
        with self.subTest("pages that started or finished in the window, with milestones"):
            self.assertEqual(sorted(pages), ["goals/g1.md", "projects/p1.md", "projects/p2.md"])
            self.assertEqual(pages["goals/g1.md"]["milestones"], [1, 2])
            self.assertEqual(pages["projects/p2.md"]["finished"], "2026-12-18")
        with self.subTest("log entries in the window, from log.md and log-archive/"):
            self.assertEqual([(e["date"], e["path"], e["text"]) for e in doc["log"]],
                             [("2026-12-20", "projects/p1.md", "shipped [[p1]]"),
                              ("2026-12-11", "projects/p1.md", "began [[p1]]")])

    def test_owed_tasks_through_both_dstask_commands(self):
        """Through the real shim process: the argv it receives is the reader's."""
        self.real_dstask()
        self.review()
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-01T10:00:00+01:00",
                         summary="still open"),
                    task("u2", ["owed", "pat-doe"], created="2027-01-04T10:00:00+01:00",
                         summary="fresh")])
        done = task("u3", ["owed", "pat-doe"], summary="kept promise")
        done.update(status="resolved", resolved="2026-12-22T10:00:00+01:00")
        old = task("u4", ["owed"], summary="resolved long ago")
        old.update(status="resolved", resolved="2026-10-22T10:00:00+01:00")
        self.resolved([done, old])
        doc = self.perf_json("review-example")
        with self.subTest("resolved in the window are kept, open past the threshold are late"):
            self.assertEqual([t["summary"] for t in doc["tasks"]["kept"]], ["kept promise"])
            self.assertEqual([t["summary"] for t in doc["tasks"]["late"]], ["still open"])
            self.assertEqual(doc["tasks"]["state"], "ok")
        with self.subTest("show-open and show-resolved, with the context bypass"):
            calls = [json.loads(ln) for ln in self.argv_log.read_text().splitlines()]
            self.assertIn(["show-open", "--"], calls)
            self.assertIn(["show-resolved", "--"], calls)

    def test_unavailable_dstask_is_said_never_an_empty_list(self):
        self.review()
        self.use_dstask("exit1")
        self.ok("perf", "review-example", "--write", extra={"BRAIN_TODAY": "2027-01-05"})
        text = self.read("resources/review-example.md")
        self.assertRegex(text, r"dstask unavailable \(.+\) on 2027-01-05")
        self.assertNotIn("Kept:", text)
        self.assertIn("shipped the memo", text)

    def test_a_person_review_collects_their_meetings_tasks_and_evidence(self):
        self.put("resources/n-0000e1.md", fm("Evidence", "resource", "active", created="2026-12-01",
                                             extra='subject: "[[pat-doe]]"\n', tags=["evidence"])
                 + "\n## Evidence\n\n- 2026-12-15 — owned the migration\n")
        self.series("n-0000a1", created="2026-11-01")
        self.meeting("n-0000a1", "2026-12-09")
        self.meeting("n-0000a1", "2026-10-09")
        self.review("n-0000b1", subject="pat-doe", created="2026-12-01")
        self.tasks([task("u1", ["owed", "pat-doe"], summary="for pat"),
                    task("u2", ["waiting", "pat-doe"], summary="from pat"),
                    task("u3", ["owed", "sam-roe"], summary="not pat")])
        doc = self.perf_json("n-0000b1")
        self.assertEqual([e["text"] for e in doc["evidence"]], ["owned the migration"])
        self.assertEqual([m["date"] for m in doc["meetings"]], ["2026-12-09"])
        self.assertEqual([t["summary"] for t in doc["tasks"]["owed"]], ["for pat"])
        self.assertEqual([t["summary"] for t in doc["tasks"]["waiting"]], ["from pat"])

    def test_perf_prints_and_write_keeps_one_region_under_the_evidence_heading(self):
        self.review()
        day = {"BRAIN_TODAY": "2027-01-05"}
        before = self.read("resources/review-example.md")
        with self.subTest("without --write it prints and writes nothing"):
            r = self.ok("perf", "review-example", extra=day)
            self.assertIn("shipped the memo", r.stdout)
            self.assertEqual(self.read("resources/review-example.md"), before)
        with self.subTest("--write puts the region under ## Evidence, before ## Outcome"):
            self.ok("perf", "review-example", "--write", extra=day)
            text = self.read("resources/review-example.md")
            self.assertRegex(text, r"## Evidence\n\n<!-- BEGIN generated: brain perf — [^\n]*-->\n")
            self.assertIn("shipped the memo", text)
            self.assertLess(text.index("BEGIN generated"), text.index("## Outcome"))
        with self.subTest("the written page passes check"):
            code, err = self.check(day="2027-01-05")
            self.assertEqual(code, 0, err)
        with self.subTest("the next --write replaces the region"):
            self.evidence_page(lines=["- 2026-12-28 — new thing", "- 2026-12-20 — shipped the memo"])
            self.ok("perf", "review-example", "--write", extra={"BRAIN_TODAY": "2027-01-06"})
            again = self.read("resources/review-example.md")
            self.assertEqual(again.count("BEGIN generated"), 1)
            self.assertIn("new thing", again)

    def test_write_inserts_the_heading_before_outcome_and_else_at_the_end(self):
        self.review(body="\n## Assessment\n\n## Outcome\n\nx\n")
        self.ok("perf", "review-example", "--write", extra={"BRAIN_TODAY": "2027-01-05"})
        text = self.read("resources/review-example.md")
        self.assertRegex(text, r"## Evidence\n\n<!-- BEGIN generated(?s:.*)<!-- END generated -->\n\n## Outcome")
        self.review(body="\n## Assessment\n\nonly this\n")
        self.ok("perf", "review-example", "--write", extra={"BRAIN_TODAY": "2027-01-05"})
        text = self.read("resources/review-example.md")
        self.assertTrue(text.rstrip().endswith("<!-- END generated -->"))
        self.assertIn("## Evidence", text[text.index("only this"):])


if __name__ == "__main__":
    unittest.main()

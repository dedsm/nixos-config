"""Performance reviews and evidence (design D2): the evidence line format and the
one-page-per-subject rule, `brain evidence`, `brain perf` (window, collection,
`--write`, `--new`), review cycles and the `review_missing` token, and the `day`
Prepare section. Fast tier: no git."""

from __future__ import annotations

import datetime
import json
import re
import unittest

from workload import SeriesCase, fm, task

OWED = '[tasks]\nowed_tag = "owed"\nwaiting_tag = "waiting"\n'
BODY = ("\n## What is judged\n\n## Assessment\n\n## Evidence\n\n## Outcome\n\n")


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

    def test_a_page_with_a_badly_formed_line_is_found(self):
        self.evidence_page(lines=["- 2026-12-20 — fine", "- yesterday — not a date"])
        code, err = self.check()
        self.assertIn("resources/evidence-self.md", err)
        self.assertIn("evidence line", err)

    def test_comments_in_the_section_are_ignored(self):
        self.put("resources/evidence-self.md", fm("E", "resource", tags=["evidence"])
                 + "\n## Evidence\n\n<!-- - 2026-01-01 — a form example -->\n- 2026-12-20 — real\n")
        self.assertEqual(self.check()[1].count("evidence line"), 0)

    def test_two_evidence_pages_for_one_subject_are_an_error(self):
        self.evidence_page("evidence-a")
        self.evidence_page("evidence-b")
        code, err = self.check()
        self.assertEqual(code, 1)
        self.assertIn("two evidence pages for the same subject", err)
        self.assertIn("evidence-a", err)
        self.assertIn("evidence-b", err)

    def test_own_evidence_with_subject_me_and_without_one_are_the_same_subject(self):
        self.evidence_page("evidence-a")
        self.put("resources/evidence-b.md", fm("E", "resource", tags=["evidence"],
                                               extra="subject: me\n") + "\n## Evidence\n")
        self.assertEqual(self.check()[0], 1)

    def test_one_page_each_for_different_subjects_is_fine(self):
        self.evidence_page("evidence-self")
        self.evidence_page("n-0000e1", subject="pat-doe")
        self.evidence_page("n-0000e2", subject="sam-roe")
        self.assertEqual(self.check()[0], 0, self.check()[1])


class EvidenceVerb(ReviewCase):
    def setUp(self):
        super().setUp()
        self.evidence_page("evidence-self")
        self.evidence_page("n-0000e1", subject="pat-doe")

    def ev(self, *args, day="2026-12-20"):
        r = self.b("evidence", *args, extra={"BRAIN_TODAY": day})
        return r

    def test_a_line_is_prepended_to_the_own_page_dated_today(self):
        r = self.ev("shipped the memo")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip().splitlines()[-1], "resources/evidence-self.md")
        self.ev("second", day="2026-12-21")
        lines = [ln for ln in self.read("resources/evidence-self.md").splitlines()
                 if ln.startswith("- ")]
        self.assertEqual(lines, ["- 2026-12-21 — second", "- 2026-12-20 — shipped the memo"])

    def test_page_from_and_date_options(self):
        self.ev("ran the incident review", "--page", "example-area", "--from", "pat-doe",
                "--date", "2026-12-15")
        self.assertIn("- 2026-12-15 — ran the incident review — [[example-area]] "
                      "(from [[pat-doe]])", self.read("resources/evidence-self.md"))

    def test_the_subject_picks_the_page_by_its_field_not_its_name(self):
        r = self.ev("pat-doe", "owned the migration")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip().splitlines()[-1], "resources/n-0000e1.md")
        self.assertIn("- 2026-12-20 — owned the migration", self.read("resources/n-0000e1.md"))
        self.assertNotIn("owned the migration", self.read("resources/evidence-self.md"))

    def test_the_section_is_inserted_after_the_title_when_missing(self):
        self.put("resources/evidence-self.md", fm("E", "resource", tags=["evidence"])
                 + "\n# E\n\nSome intro.\n")
        self.ev("first")
        self.assertRegex(self.read("resources/evidence-self.md"),
                         r"# E\n\n## Evidence\n\n- 2026-12-20 — first\n")

    def test_a_subject_without_an_evidence_page_says_how_to_make_one(self):
        self.refused("evidence", "sam-roe", "x", extra={"BRAIN_TODAY": "2026-12-20"},
                     says=["no evidence page for sam-roe",
                           "brain new resource --evidence --subject sam-roe"])

    def test_bad_input_is_refused(self):
        for args, says in ((["   "], "evidence needs some text"),
                           (["a", "--date", "yesterday"], "--date 'yesterday' is not YYYY-MM-DD"),
                           (["a", "--page", "no-such-page"], "no-such-page"),
                           (["a", "--from", "example-area"], "example-area"),
                           (["line one\nline two"], "one line without [[links]]")):
            self.refused("evidence", *args, says=says, extra={"BRAIN_TODAY": "2026-12-20"})

    def test_the_result_passes_check(self):
        self.ev("shipped the memo", "--page", "example-area")
        self.assertEqual(self.check()[0], 0, self.check()[1])


class Cycles(ReviewCase):
    def test_the_next_cycle_date_is_the_smallest_anchor_plus_k_cycles_not_before_today(self):
        d = datetime.date
        f = lambda a, c, t: self.call("_next_cycle_date", d.fromisoformat(a), c, d.fromisoformat(t))
        self.assertEqual(f("2026-01-05", "6m", "2026-12-09"), d(2027, 1, 5))
        self.assertEqual(f("2026-01-05", "6m", "2027-01-05"), d(2027, 1, 5))
        self.assertEqual(f("2026-01-05", "6m", "2026-01-01"), d(2026, 1, 5))
        self.assertEqual(f("2026-12-07", "2w", "2026-12-09"), d(2026, 12, 21))
        self.assertEqual(f("2026-01-31", "1m", "2026-03-01"), d(2026, 3, 31))     # from the anchor, not iterated

    def hook_finishes(self):
        """The session hook returns with its line (exit 1: something to say,
        here at least the fast tier's degraded clock), never an internal error."""
        r = self.b("health", "--no-fetch", "--hook")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertTrue(r.stdout.strip())

    def test_a_cycle_that_does_not_advance_is_refused_never_looped(self):
        d = datetime.date
        for bad in ("0m", "0w", "0d", "", "6y"):
            with self.assertRaises(ValueError, msg=bad):
                self.call("_next_cycle_date", d(2026, 6, 15), bad, d(2026, 12, 9))

    def test_a_zero_cycle_in_brain_toml_is_a_config_error_and_readers_finish(self):
        self.config('[reviews]\ncycle = "0m"\nanchor = 2026-06-15\n')
        r = self.b("config", "--check")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("reviews.cycle", r.stdout + r.stderr)
        self.hook_finishes()
        # Even a cycle that got past validation is skipped by the reader, not looped on.
        mod = self.module()
        cfg = mod._default_config()
        cfg.values.update({"reviews.cycle": "0m", "reviews.anchor": datetime.date(2026, 6, 15)})
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {**self.sb.env, **self.env}, clear=True):
            self.assertEqual(mod._review_cycles([], cfg, mod._RefIndex([])), [])

    def test_a_zero_review_cycle_on_a_person_is_a_check_error_and_readers_finish(self):
        self.put("resources/pat-doe.md", fm("Pat", "resource", tags=["person"],
                                            extra="review_cycle: 0w\nreview_anchor: 2026-06-15\n"))
        code, err = self.check()
        self.assertEqual(code, 1)
        self.assertIn("resources/pat-doe.md: review_cycle", err)
        self.assertEqual(self.b("day", "--json").returncode, 0)
        self.hook_finishes()

    def declare(self, lead=14, anchor="2026-01-05"):
        self.config(f'[reviews]\ncycle = "6m"\nanchor = {anchor}\nlead_days = {lead}\n')

    def tokens(self, day):
        return self.keys(self.health_json(extra={"BRAIN_TODAY": day}))

    def test_nothing_fires_until_a_cycle_is_declared(self):
        self.assertNotIn("review_missing", self.tokens("2027-01-01"))

    def test_it_fires_inside_the_lead_when_no_review_page_covers_the_date(self):
        self.declare()
        self.assertNotIn("review_missing", self.tokens("2026-12-09"))        # 27 days out
        self.assertIn("review_missing", self.tokens("2026-12-25"))           # 11 days out
        self.assertIn("review_missing", self.tokens("2027-01-05"))           # on the day

    def test_a_review_page_within_half_a_cycle_covers_it(self):
        self.declare()
        self.review("review-a", due="2027-01-08")
        self.assertNotIn("review_missing", self.tokens("2026-12-25"))

    def test_a_review_page_further_than_half_a_cycle_does_not(self):
        self.declare()
        self.review("review-a", due="2026-09-30")
        self.assertIn("review_missing", self.tokens("2026-12-25"))

    def test_a_reviews_status_does_not_matter(self):
        self.declare()
        self.review("review-a", due="2027-01-08", status="done")
        self.assertNotIn("review_missing", self.tokens("2026-12-25"))

    def test_a_report_review_is_judged_per_subject(self):
        self.put("resources/pat-doe.md", fm("Pat", "resource", tags=["person"],
                                            extra="review_cycle: 6m\nreview_anchor: 2026-01-05\n"))
        self.config("[reviews]\nlead_days = 14\n")
        self.review("n-0000b1", due="2027-01-08")                            # own review: not Pat's
        self.assertIn("review_missing", self.tokens("2026-12-25"))
        self.review("n-0000b2", due="2027-01-08", subject="pat-doe")
        self.assertNotIn("review_missing", self.tokens("2026-12-25"))

    def test_a_person_without_their_own_cycle_is_not_reviewed(self):
        self.declare()
        self.review("review-a", due="2027-01-08")
        self.assertNotIn("review_missing", self.tokens("2026-12-25"))
        doc = self.day_json(extra={"BRAIN_TODAY": "2026-12-25"})
        self.assertEqual([i for i in doc["sections"]["prepare"] if i["type"] == "review"
                          and "n-" in i["id"]], [])

    def test_the_prepare_section_shows_the_missing_review_and_its_token_count(self):
        self.declare()
        doc = self.day_json(extra={"BRAIN_TODAY": "2026-12-25"})
        (item,) = doc["sections"]["prepare"]
        self.assertEqual((item["type"], item["date"], item["days_until"]), ("review", "2027-01-05", 11))
        self.assertFalse(item["sensitive"])
        (tok,) = [t for t in doc["tokens"] if t["key"] == "review_missing"]
        self.assertEqual((tok["class"], tok["count"]), ("workload", 1))

    def test_the_prepare_section_lists_reviews_within_the_lead_and_no_further(self):
        self.review("review-near", due="2026-12-20")
        self.review("review-far", due="2027-01-08")
        self.review("review-done", due="2026-12-12", status="done")
        ids = [i["id"] for i in self.day_json()["sections"]["prepare"]]
        self.assertEqual(ids, ["resources/review-near.md"])
        self.config("[reviews]\nlead_days = 40\n")
        ids = sorted(i["id"] for i in self.day_json()["sections"]["prepare"])
        self.assertEqual(ids, ["resources/review-far.md", "resources/review-near.md"])

    def test_a_report_review_in_prepare_is_sensitive(self):
        self.review("n-0000b2", due="2026-12-20", subject="pat-doe")
        (item,) = self.day_json()["sections"]["prepare"]
        self.assertTrue(item["sensitive"])
        self.assertEqual(item["type"], "review")

    def test_new_creates_the_page_the_cycle_asks_for_and_the_token_goes(self):
        self.declare()
        r = self.b("perf", "--new", extra={"BRAIN_TODAY": "2026-12-25"})
        self.assertEqual(r.returncode, 0, r.stderr)
        path = r.stdout.strip().splitlines()[-1]
        self.assertEqual(path, "resources/review-2027-01-05.md")
        self.assertIn("due: 2027-01-05", self.read(path))
        self.assertNotIn("review_missing", self.tokens("2026-12-25"))

    def test_new_for_a_person_picks_a_neutral_id_and_needs_a_declared_cycle(self):
        self.refused("perf", "--new", "sam-roe", says="no review cycle declared",
                     extra={"BRAIN_TODAY": "2026-12-25"})
        self.put("resources/sam-roe.md", fm("Sam", "resource", tags=["person"],
                                            extra="review_cycle: 6m\nreview_anchor: 2026-01-05\n"))
        r = self.b("perf", "--new", "sam-roe", extra={"BRAIN_TODAY": "2026-12-25"})
        self.assertEqual(r.returncode, 0, r.stderr)
        path = r.stdout.strip().splitlines()[-1]
        self.assertRegex(path, r"^resources/n-[0-9a-hjkmnp-tv-z]{6}\.md$")
        self.assertIn('subject: "[[sam-roe]]"', self.read(path))
        self.assertIn("due: 2027-01-05", self.read(path))


class Perf(ReviewCase):
    def setUp(self):
        super().setUp()
        self.config(OWED)
        self.evidence_page(lines=["- 2026-12-20 — shipped the memo — [[example-area]]",
                                  "- 2026-11-01 — an earlier thing"])

    def test_the_window_runs_from_the_evidence_pages_creation_to_the_due_date(self):
        self.review(created="2026-12-03")
        doc = self.perf_json("review-example")
        self.assertEqual(doc["window"], {"from": "2026-12-01", "from_exclusive": False,
                                         "to": "2027-01-08"})
        self.assertEqual([e["date"] for e in doc["evidence"]], ["2026-12-20"])

    def test_without_an_evidence_page_the_review_pages_creation_starts_it(self):
        (self.store / "resources/evidence-self.md").unlink()
        self.review(created="2026-12-03")
        doc = self.perf_json("review-example")
        self.assertEqual(doc["window"]["from"], "2026-12-03")

    def test_the_previous_review_of_the_same_subject_ends_where_this_one_starts(self):
        self.review("review-prev", due="2026-12-10", status="done")
        self.review("n-0000b1", due="2026-11-20", subject="pat-doe")         # another subject
        self.review()
        doc = self.perf_json("review-example")
        self.assertEqual(doc["window"], {"from": "2026-12-10", "from_exclusive": True,
                                         "to": "2027-01-08"})

    def test_a_review_needs_a_due_date(self):
        self.put("resources/review-example.md", fm("R", "resource", "planned",
                                                   tags=["perf-review"]) + BODY)
        for args in (["review-example"], ["review-example", "--write"]):
            self.refused("perf", *args, says=["no due date",
                                              "brain set review-example due YYYY-MM-DD"])

    def test_a_page_that_is_not_a_review_is_refused(self):
        for args in (["example-area"], ["example-area", "--write"]):
            self.refused("perf", *args, says="is not a perf-review page")

    def test_pages_under_the_parent_that_moved_in_the_window_are_collected(self):
        self.review()
        self.put("projects/p1.md", fm("P1", started="2026-12-10", parent="[[example-area]]"))
        self.put("projects/p2.md", fm("P2", status="done", finished="2026-12-18",
                                      parent="[[example-area]]"))
        self.put("projects/p3.md", fm("P3", started="2026-10-10", parent="[[example-area]]"))
        self.put("goals/g1.md", fm("G1", "goal", parent="[[example-area]]")
                 + "\n## Milestones\n- [x] a\n- [ ] b\n")
        self.put("log.md", "# Log\n\n- 2026-12-12 — worked on [[p1]]\n- 2026-10-01 — old [[p3]]\n")
        doc = self.perf_json("review-example")
        pages = {p["path"]: p for p in doc["pages"]}
        self.assertEqual(sorted(pages), ["goals/g1.md", "projects/p1.md", "projects/p2.md"])
        self.assertEqual(pages["goals/g1.md"]["milestones"], [1, 2])
        self.assertEqual(pages["projects/p2.md"]["finished"], "2026-12-18")
        self.assertEqual([e["path"] for e in doc["log"]], ["projects/p1.md"])

    def test_log_entries_rotated_into_log_archive_are_collected_too(self):
        self.review()
        self.put("projects/p1.md", fm("P1", started="2026-12-10", parent="[[example-area]]"))
        self.put("log.md", "# Log\n\n- 2026-12-20 — shipped [[p1]]\n")
        self.put("log-archive/2026.md", "# Log archive — 2026\n\n- 2026-12-11 — began [[p1]]\n"
                                        "- 2026-10-01 — before the window [[p1]]\n")
        doc = self.perf_json("review-example")
        self.assertEqual([(e["date"], e["text"]) for e in doc["log"]],
                         [("2026-12-20", "shipped [[p1]]"), ("2026-12-11", "began [[p1]]")])

    def test_owed_tasks_resolved_in_the_window_are_kept_and_open_late_ones_are_late(self):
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
        self.assertEqual([t["summary"] for t in doc["tasks"]["kept"]], ["kept promise"])
        self.assertEqual([t["summary"] for t in doc["tasks"]["late"]], ["still open"])
        self.assertEqual(doc["tasks"]["state"], "ok")

    def test_dstask_is_read_through_both_commands_with_the_context_bypass(self):
        self.real_dstask()          # the argv the real process receives
        self.review()
        self.perf_json("review-example")
        calls = [json.loads(ln) for ln in self.argv_log.read_text().splitlines()]
        self.assertIn(["show-open", "--"], calls)
        self.assertIn(["show-resolved", "--"], calls)

    def test_unavailable_dstask_is_said_never_an_empty_list(self):
        self.review()
        self.use_dstask("exit1")
        r = self.ok("perf", "review-example", "--write", extra={"BRAIN_TODAY": "2027-01-05"})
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

    def test_read_only_without_write(self):
        self.review()
        before = self.read("resources/review-example.md")
        r = self.ok("perf", "review-example", extra={"BRAIN_TODAY": "2027-01-05"})
        self.assertIn("shipped the memo", r.stdout)
        self.assertEqual(self.read("resources/review-example.md"), before)

    def test_write_puts_a_region_under_the_evidence_heading_and_replaces_it_next_time(self):
        self.review()
        self.ok("perf", "review-example", "--write", extra={"BRAIN_TODAY": "2027-01-05"})
        text = self.read("resources/review-example.md")
        self.assertRegex(text, r"## Evidence\n\n<!-- BEGIN generated: brain perf — [^\n]*-->\n")
        self.assertIn("shipped the memo", text)
        self.assertLess(text.index("BEGIN generated"), text.index("## Outcome"))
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

    def test_write_refuses_a_done_review(self):
        self.review(status="done")
        self.refused("perf", "review-example", "--write", says="is done",
                     extra={"BRAIN_TODAY": "2027-01-05"})

    def test_the_written_page_passes_check(self):
        self.review()
        self.ok("perf", "review-example", "--write", extra={"BRAIN_TODAY": "2027-01-05"})
        code, err = self.check(day="2027-01-05")
        self.assertEqual(code, 0, err)


class CommitsHaveNoTrailer(ReviewCase):
    def test_the_writers_print_paths_for_an_ordinary_commit(self):
        self.series("n-0000a1")
        r = self.ok("meet", "pat-doe", extra={"BRAIN_TODAY": "2026-12-16"})
        self.assertNotIn("Brain-Mechanical", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()

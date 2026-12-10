"""1:1 series and meetings (design D1) and neutral IDs (D7): the neutral ID draw, `new`
for the sensitive shapes, `mv`'s refusals and `mv --neutral`, N1 in `check`, the series
state (last, next, overdue), topics and their carry-forward, `brain meet`, the
`meetings` token, the `day` Meetings section and `meeting_today` pick, and the
generated `mocs/meetings.md`. Fast tier: no git."""

from __future__ import annotations

import json
import os
import re
import unittest
from unittest import mock

from fixture import load_brain, tree_bytes
from workload import SeriesCase, fm, task

NEUTRAL = re.compile(r"^n-[0-9a-hjkmnp-tv-z]{6}$")
OWED = '[tasks]\nowed_tag = "owed"\nwaiting_tag = "waiting"\n'


class NeutralIds(SeriesCase):
    def test_the_id_has_the_crockford_shape(self):
        for _ in range(20):
            self.assertRegex(self.call("_neutral_id", set()), NEUTRAL)

    def test_the_draw_is_reproducible_under_a_seed_and_differs_between_seeds(self):
        a = self.call("_neutral_id", set(), seed="7")
        self.assertEqual(a, self.call("_neutral_id", set(), seed="7"))
        self.assertNotEqual(a, self.call("_neutral_id", set(), seed="8"))

    def test_a_stem_clash_redraws(self):
        class Script:
            def __init__(self):
                self.chars = iter("aaaaaabbbbbb")

            def choice(self, seq):
                return next(self.chars)

        env = {**self.sb.env, **self.env}
        with mock.patch.dict(os.environ, env, clear=True):
            b = load_brain()
            script = Script()
            b._random = lambda: script
            self.assertEqual(b._neutral_id({"n-aaaaaa"}), "n-bbbbbb")

    def test_a_clash_with_an_existing_page_or_folder_in_the_store_redraws(self):
        self.series("n-0000a1")
        self.put("resources/n-0000a2/x.md", fm("X", "resource"))
        taken = self.call("_taken_stems")
        self.assertTrue({"n-0000a1", "n-0000a2", "x"} <= set(taken))


class NewShapes(SeriesCase):
    def setUp(self):
        super().setUp()
        self.person("pat-doe")
        self.person("sam-roe")
        self.put("areas/example-area.md", fm("Example area", "area"))

    def new(self, *args):
        return self.b("new", "resource", *args)

    def refused_new(self, *args, says):
        return self.refused("new", "resource", *args, says=says)

    def test_series_without_with_refuses(self):
        self.refused_new("--series", "--cadence", "1w", says="--series needs --with <person>")

    def test_a_slug_for_a_sensitive_shape_refuses(self):
        for args in (["1on1-pat-doe", "--series", "--with", "pat-doe"],
                     ["r-pat", "--perf-review", "--subject", "pat-doe", "--due", "2027-01-08"],
                     ["e-pat", "--evidence", "--subject", "pat-doe"]):
            self.refused_new(*args, says="a sensitive page gets a neutral ID: omit the slug")

    def test_a_perf_review_needs_a_due_date(self):
        for args in (["review-example", "--perf-review"],
                     ["--perf-review", "--subject", "pat-doe"]):
            self.refused_new(*args, says="--perf-review needs --due YYYY-MM-DD")

    def test_a_series_is_created_at_a_neutral_path_and_prints_it(self):
        r = self.new("--series", "--with", "pat-doe", "--cadence", "1w", "--parent",
                     "example-area", "--title", "1:1 with Pat")
        self.assertEqual(r.returncode, 0, r.stderr)
        path = r.stdout.strip().splitlines()[-1]
        self.assertRegex(path, r"^resources/n-[0-9a-hjkmnp-tv-z]{6}\.md$")
        text = self.read(path)
        for line in ('title: "1:1 with Pat"', "kind: resource", "status: active", "owner: me",
                     "cadence: 1w", "tags: [series]", 'parent: "[[example-area]]"'):
            self.assertIn(line, text)
        self.assertIn('with:\n  - "[[pat-doe]]"', text)
        self.assertIn("## Purpose", text)
        self.assertIn("## Agreements", text)
        self.assertEqual(self.check()[0], 0, self.check()[1])

    def test_a_group_series_names_several_people_and_optional_fields(self):
        r = self.new("--series", "--with", "pat-doe,sam-roe", "--grace-days", "2",
                     "--dstask-tag", "leads")
        self.assertEqual(r.returncode, 0, r.stderr)
        text = self.read(r.stdout.strip().splitlines()[-1])
        self.assertIn('  - "[[pat-doe]]"\n  - "[[sam-roe]]"', text)
        self.assertIn("grace_days: 2", text)
        self.assertIn("dstask_tag: leads", text)

    def test_with_must_name_person_pages(self):
        self.refused_new("--series", "--with", "nobody", says="nobody")
        self.refused_new("--series", "--with", "example-area", says="not a person page")

    def test_an_own_review_and_own_evidence_take_a_readable_slug(self):
        r = self.new("review-example", "--perf-review", "--due", "2027-01-08",
                     "--parent", "example-area")
        self.assertEqual(r.returncode, 0, r.stderr)
        text = self.read("resources/review-example.md")
        for line in ("status: planned", "due: 2027-01-08", "tags: [perf-review]"):
            self.assertIn(line, text)
        for h in ("## What is judged", "## Assessment", "## Evidence", "## Outcome"):
            self.assertIn(h, text)
        self.assertNotIn("subject:", text)
        r = self.new("evidence-self", "--evidence", "--parent", "example-area")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("tags: [evidence]", self.read("resources/evidence-self.md"))
        self.assertIn("## Evidence", self.read("resources/evidence-self.md"))

    def test_an_own_review_without_a_slug_asks_for_one(self):
        self.refused_new("--perf-review", "--due", "2027-01-08", says="needs a slug")

    def test_a_report_review_and_evidence_get_neutral_ids(self):
        r = self.new("--perf-review", "--subject", "sam-roe", "--due", "2027-01-08")
        self.assertEqual(r.returncode, 0, r.stderr)
        path = r.stdout.strip().splitlines()[-1]
        self.assertRegex(path, r"^resources/n-[0-9a-hjkmnp-tv-z]{6}\.md$")
        self.assertIn('subject: "[[sam-roe]]"', self.read(path))
        r = self.new("--evidence", "--subject", "sam-roe")
        self.assertRegex(r.stdout.strip().splitlines()[-1], r"^resources/n-")

    def test_shape_options_need_their_shape(self):
        self.refused_new("x1", "--with", "pat-doe", says="--with applies to --series")
        self.refused_new("x1", "--cadence", "1w", says="--cadence applies to --series")
        self.refused_new("x1", "--subject", "pat-doe",
                         says="--subject applies to --perf-review and --evidence")

    def test_a_bad_cadence_refuses_a_zero_count_included(self):
        for bad in ("weekly", "0w", "0m"):
            self.refused_new("--series", "--with", "pat-doe", "--cadence", bad, says="cadence")

    def test_the_two_shapes_do_not_combine(self):
        before = tree_bytes(self.store)
        r = self.new("--series", "--evidence", "--with", "pat-doe")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not allowed with argument", r.stderr)
        self.assertEqual(tree_bytes(self.store), before)

    def test_a_perf_review_without_due_is_a_check_error(self):
        self.put("resources/review-example.md", fm("R", "resource", "planned",
                                                   tags=["perf-review"]))
        code, err = self.check()
        self.assertEqual(code, 1)
        self.assertIn("resources/review-example.md: perf-review without 'due'", err)

    def test_a_zero_cadence_on_a_series_is_a_check_error(self):
        self.series("n-0000a1", cadence="0w")
        code, err = self.check()
        self.assertEqual(code, 1)
        self.assertIn("resources/n-0000a1.md: cadence", err)
        self.assertEqual(self.b("day", "--json").returncode, 0)


class Rename(SeriesCase):
    """`mv`'s refusals and `mv --neutral`."""

    def setUp(self):
        super().setUp()
        self.person("pat-doe")
        self.person("sam-roe")
        self.put("areas/example-area.md", fm("Example area", "area"))

    def readable_series(self):
        self.series("sync-sam", "Sync", ("sam-roe",), parent="[[example-area]]")
        self.meeting("sync-sam", "2026-12-02", title="Sync")
        self.meeting("sync-sam", "2026-12-09", title="Sync")
        self.put("projects/p1.md", fm("P1") + "\nSee [[sync-sam]] and [[resources/sync-sam]].\n")

    def test_a_neutral_series_and_a_meeting_page_refuse_every_move(self):
        self.series("n-0000a1")
        self.meeting("n-0000a1", "2026-12-09")
        for ref, dest in (("n-0000a1", ["resources/x"]), ("n-0000a1", ["--neutral"]),
                          ("2026-12-09-n-0000a1", ["resources/n-0000a1/x"]),
                          ("2026-12-09-n-0000a1", ["--neutral"])):
            self.refused("mv", ref, *dest, says=["never needs renaming", "brain set"])

    def test_a_sensitive_page_is_never_given_a_readable_stem(self):
        self.readable_series()
        self.refused("mv", "sync-sam", "resources/sync-sam-2",
                     says=["a sensitive page needs a neutral ID", "--neutral"])

    def test_a_destination_and_neutral_do_not_combine_and_one_is_needed(self):
        self.readable_series()
        self.refused("mv", "sync-sam", "resources/x", "--neutral",
                     says="give either a destination or --neutral")
        self.refused("mv", "sync-sam", says="give a destination")

    def test_neutral_moves_a_misplaced_meeting_page_to_its_series_path(self):
        self.series("n-0000a1")
        self.put("resources/2026-12-09-pat.md",
                 fm("1:1 with Pat — 2026-12-09", "resource", "done", created="2026-12-09",
                    extra='parent: "[[n-0000a1]]"\n', tags=["event"]) + "\n## Topics\n")
        self.put("projects/p1.md", fm("P1") + "\nSee [[2026-12-09-pat]].\n")
        code, err = self.check()
        self.assertEqual(code, 1)
        self.assertIn("`brain mv 2026-12-09-pat --neutral` moves it there", err)
        self.refused("mv", "2026-12-09-pat", "resources/n-0000a1/2026-12-09-n-0000a1",
                     says="--neutral")
        r = self.ok("mv", "2026-12-09-pat", "--neutral")
        self.assertIn("renamed resources/2026-12-09-pat.md → "
                      "resources/n-0000a1/2026-12-09-n-0000a1.md", r.stdout)
        self.assertIn("[[2026-12-09-n-0000a1]]", self.read("projects/p1.md"))
        self.assertTrue((self.store / "resources/n-0000a1.md").exists())
        self.assertEqual(self.check()[0], 0, self.check()[1])

    def test_neutral_on_a_readable_series_moves_its_misplaced_meetings_too(self):
        self.readable_series()
        self.put("resources/2026-12-16-sync.md",
                 fm("Sync — 2026-12-16", "resource", "planned", created="2026-12-16",
                    extra='parent: "[[sync-sam]]"\n', tags=["event"]) + "\n## Topics\n")
        r = self.ok("mv", "sync-sam", "--neutral")
        new = re.search(r"→ resources/(n-[0-9a-hjkmnp-tv-z]{6})\.md$", r.stdout, re.M).group(1)
        self.assertIn(f"renamed resources/2026-12-16-sync.md → resources/{new}/2026-12-16-{new}.md",
                      r.stdout)
        self.assertEqual(self.check()[0], 0, self.check()[1])

    def test_neutral_renames_the_series_its_folder_and_every_meeting(self):
        self.readable_series()
        r = self.ok("mv", "sync-sam", "--neutral")
        arrows = [ln for ln in r.stdout.splitlines() if ln.startswith("renamed ")]
        self.assertEqual(len(arrows), 3, r.stdout)
        new = re.search(r"→ resources/(n-[0-9a-hjkmnp-tv-z]{6})\.md$", arrows[0]).group(1)
        self.assertRegex(arrows[0], r"^renamed resources/sync-sam\.md → resources/n-")
        self.assertFalse((self.store / "resources/sync-sam.md").exists())
        self.assertFalse((self.store / "resources/sync-sam").exists())
        for d in ("2026-12-02", "2026-12-09"):
            self.assertIn(f"renamed resources/sync-sam/{d}-sync-sam.md → "
                          f"resources/{new}/{d}-{new}.md", arrows)
            m = self.read(f"resources/{new}/{d}-{new}.md")
            self.assertIn(f'parent: "[[{new}]]"', m)
        self.assertIn(f"[[{new}]] and [[resources/{new}]]", self.read("projects/p1.md"))
        self.assertIn('with:\n  - "[[sam-roe]]"', self.read(f"resources/{new}.md"))
        self.assertEqual(self.check()[0], 0, self.check()[1])

    def test_neutral_renames_a_readable_report_review_and_rewrites_subject_links(self):
        self.put("resources/review-sam.md", fm("Review Sam", "resource", "planned",
                                              tags=["perf-review"],
                                              extra='subject: "[[sam-roe]]"\ndue: 2027-01-08\n'))
        self.put("projects/p1.md", fm("P1") + "\nSee [[review-sam]].\n")
        r = self.ok("mv", "review-sam", "--neutral")
        new = re.search(r"→ resources/(n-[0-9a-hjkmnp-tv-z]{6})\.md$", r.stdout, re.M).group(1)
        self.assertIn(f"[[{new}]]", self.read("projects/p1.md"))
        self.assertIn('subject: "[[sam-roe]]"', self.read(f"resources/{new}.md"))

    def test_neutral_refuses_a_page_that_is_not_sensitive(self):
        self.refused("mv", "example-area", "--neutral",
                     says="is not a sensitive page: only series, their meetings, and reviews or "
                          "evidence about a person get neutral IDs")
        self.put("resources/review-example.md", fm("R", "resource", tags=["perf-review"],
                                                   due="2027-01-08"))
        self.refused("mv", "review-example", "--neutral", says="not a sensitive page")

    def test_neutral_prints_the_dstask_retag_line_for_a_series_known_by_its_stem(self):
        self.readable_series()
        self.tasks([task("u1", ["owed", "sync-sam"], n=4)])
        r = self.ok("mv", "sync-sam", "--neutral")
        self.assertRegex(r.stdout, r"dstask 4 modify -sync-sam \+n-")


class NeutralRuleN1(SeriesCase):
    def setUp(self):
        super().setUp()
        self.person("pat-doe")

    def test_a_readable_series_is_an_error_naming_the_remedy(self):
        self.series("sync-pat")
        code, err = self.check()
        self.assertEqual(code, 1)
        self.assertIn("resources/sync-pat.md: a sensitive page needs a neutral ID — "
                      "`brain mv sync-pat --neutral`", err)

    def test_a_readable_report_review_and_evidence_are_errors_but_own_pages_are_not(self):
        self.put("resources/review-pat.md", fm("R", "resource", tags=["perf-review"],
                                               due="2027-01-08", extra='subject: "[[pat-doe]]"\n'))
        self.put("resources/evidence-pat.md", fm("E", "resource", tags=["evidence"],
                                                 extra='subject: "[[pat-doe]]"\n'))
        self.put("resources/review-me.md", fm("Rm", "resource", tags=["perf-review"],
                                              due="2027-01-08", extra="subject: me\n"))
        self.put("resources/evidence-me.md", fm("Em", "resource", tags=["evidence"]))
        code, err = self.check()
        self.assertEqual(code, 1)
        self.assertIn("resources/review-pat.md: a sensitive page needs a neutral ID", err)
        self.assertIn("resources/evidence-pat.md: a sensitive page needs a neutral ID", err)
        self.assertNotIn("review-me.md", err)
        self.assertNotIn("evidence-me.md", err)

    def test_a_meeting_page_must_sit_at_its_series_path(self):
        self.series("n-0000a1")
        self.meeting("n-0000a1", "2026-12-09")
        self.assertEqual(self.check()[0], 0, self.check()[1])
        (self.store / "resources/n-0000a1/2026-12-09-n-0000a1.md").rename(
            self.store / "resources/n-0000a1/standup.md")
        code, err = self.check()
        self.assertEqual(code, 1)
        self.assertIn("resources/n-0000a1/standup.md: a sensitive page needs a neutral ID", err)
        self.assertIn("resources/n-0000a1/<YYYY-MM-DD>-n-0000a1.md", err)

    def test_a_neutral_series_passes(self):
        self.series("n-0000a1")
        self.assertEqual(self.check()[0], 0, self.check()[1])


class SeriesState(SeriesCase):
    def setUp(self):
        super().setUp()
        self.person("pat-doe")

    def test_next_is_created_plus_cadence_with_no_meetings(self):
        s = self.series("n-0000a1", created="2026-12-01")
        st = self.state(s)
        self.assertEqual((st["last"], st["next"]), (None, "2026-12-08"))

    def test_next_is_last_plus_cadence(self):
        s = self.series("n-0000a1", created="2026-11-01")
        self.meeting("n-0000a1", "2026-12-02")
        st = self.state(s)
        self.assertEqual((st["last"], st["next"]), ("2026-12-02", "2026-12-09"))

    def test_next_is_the_earliest_planned_meeting(self):
        s = self.series("n-0000a1")
        self.meeting("n-0000a1", "2026-12-02")
        self.meeting("n-0000a1", "2026-12-20", "planned")
        self.meeting("n-0000a1", "2026-12-12", "planned")
        st = self.state(s)
        self.assertEqual((st["last"], st["next"]), ("2026-12-02", "2026-12-12"))

    def test_months_clamp_to_the_last_day(self):
        s = self.series("n-0000a1", cadence="1m", created="2026-01-01")
        self.meeting("n-0000a1", "2026-01-31")
        self.assertEqual(self.state(s)["next"], "2026-02-28")
        s2 = self.series("n-0000a2", cadence="1m", created="2026-01-01")
        self.meeting("n-0000a2", "2024-01-31")
        self.assertEqual(self.state(s2)["next"], "2024-02-29")

    def test_no_cadence_and_no_planned_page_means_no_next_and_never_overdue(self):
        s = self.series("n-0000a1", cadence=None)
        st = self.state(s, day="2027-06-01")
        self.assertEqual((st["next"], st["overdue"]), (None, False))

    def test_overdue_is_silent_at_the_grace_and_fires_one_day_past_it(self):
        s = self.series("n-0000a1", created="2026-12-01", grace_days=2)   # next 12-08, grace 2
        self.assertFalse(self.state(s, day="2026-12-10")["overdue"])
        self.assertTrue(self.state(s, day="2026-12-11")["overdue"])

    def test_the_store_grace_applies_without_a_series_grace(self):
        s = self.series("n-0000a1", created="2026-12-01")
        self.config("[meetings]\ngrace_days = 3\n")
        self.assertFalse(self.state(s, day="2026-12-11")["overdue"])
        self.assertTrue(self.state(s, day="2026-12-12")["overdue"])

    def test_a_planned_page_past_its_date_is_overdue_whatever_the_grace(self):
        s = self.series("n-0000a1", grace_days=30)
        self.meeting("n-0000a1", "2026-12-10", "planned")
        st = self.state(s, day="2026-12-11")
        self.assertTrue(st["overdue"])
        self.assertEqual(st["planned_past"], ["2026-12-10"])
        self.assertFalse(self.state(s, day="2026-12-10")["overdue"])

    def test_an_archived_series_is_never_overdue(self):
        s = self.series("n-0000a1", status="archived")
        self.assertFalse(self.state(s, day="2027-06-01")["overdue"])


class Topics(SeriesCase):
    def test_a_topic_identity_is_its_origin_date_and_the_hash_of_its_text(self):
        import hashlib
        h = hashlib.sha1(b"who signs off API contract changes").hexdigest()[:6]
        self.assertEqual(self.call("_topic_id", "2026-12-09", "who signs off API contract changes"),
                         f"2026-12-09#{h}")
        self.assertEqual(self.call("_topic_id", "2026-12-09", "  who signs   off API\tcontract changes "),
                         f"2026-12-09#{h}")

    def test_the_reader_tells_ticked_struck_carried_and_fresh_topics_apart(self):
        text = ("# T\n\n## Topics\n<!-- - [ ] in a comment -->\n"
                "- [ ] fresh\n- [x] done one\n- [ ] ↩ 2026-12-02#abc123 — carried reworded\n"
                "- [ ] ↩ 2026-12-02#def456 — ~~dropped~~\n- [ ] ~~struck fresh~~\n\n## Notes\n- [ ] not a topic\n")
        topics = self.call("_topics_of", text, "2026-12-09")
        got = [(t.id.split("#")[0], t.text, t.ticked, t.struck, t.carried) for t in topics]
        self.assertEqual(len(got), 5)
        self.assertEqual(got[0], ("2026-12-09", "fresh", False, False, False))
        self.assertEqual(got[1][2], True)
        self.assertEqual(got[2], ("2026-12-02", "carried reworded", False, False, True))
        self.assertEqual(topics[2].id, "2026-12-02#abc123")
        self.assertTrue(got[3][3] and got[3][4])
        self.assertTrue(got[4][3])


class Meet(SeriesCase):
    def setUp(self):
        super().setUp()
        self.person("pat-doe")
        self.sid = "n-0000a1"
        self.series(self.sid, created="2026-12-01")

    def meet(self, *args, day="2026-12-09"):
        return self.b("meet", *args, extra={"BRAIN_TODAY": day})

    def ok_meet(self, *args, day="2026-12-09"):
        r = self.meet(*args, day=day)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def path(self, date):
        return f"resources/{self.sid}/{date}-{self.sid}.md"

    def test_creating_a_planned_page_by_person_and_by_series(self):
        r = self.ok_meet("pat-doe")
        self.assertEqual(r.stdout.strip().splitlines()[-1], self.path("2026-12-09"))
        text = self.read(self.path("2026-12-09"))
        for line in ('title: "1:1 with Pat — 2026-12-09"', "kind: resource", "status: planned",
                     f'parent: "[[{self.sid}]]"', "tags: [event]"):
            self.assertIn(line, text)
        for h in ("## Topics", "## Promises", "## Notes", "## Decisions"):
            self.assertIn(h, text)
        self.assertIn("<!-- BEGIN generated: brain meet — open dstask tasks for this series on "
                      "2026-12-09 -->", text)
        r = self.ok_meet(self.sid, "--date", "2026-12-16")
        self.assertEqual(r.stdout.strip().splitlines()[-1], self.path("2026-12-16"))
        self.assertEqual(self.check(day="2026-12-09")[0], 0, self.check(day="2026-12-09")[1])

    def test_a_past_date_makes_a_done_page_and_today_or_later_a_planned_one(self):
        self.ok_meet("pat-doe", "--date", "2026-12-02")
        self.assertIn("status: done", self.read(self.path("2026-12-02")))
        self.ok_meet("pat-doe", "--date", "today")
        self.assertIn("status: planned", self.read(self.path("2026-12-09")))

    def test_the_date_must_be_a_date(self):
        self.refused("meet", "pat-doe", "--date", "next week", says="next week")

    def test_a_held_meeting_is_not_rewritten(self):
        self.meeting(self.sid, "2026-12-02")
        self.refused("meet", "pat-doe", "--date", "2026-12-02",
                     says=f"{self.path('2026-12-02')} is done: a held meeting is not rewritten")

    def test_open_topics_are_carried_and_closed_ones_are_not(self):
        self.meeting(self.sid, "2026-12-02",
                     topics=["still open", "covered", "~~dropped~~"])
        p = self.path("2026-12-02")
        self.put(p, self.read(p).replace("- [ ] covered", "- [x] covered"))
        self.ok_meet("pat-doe", "--date", "2026-12-09")
        text = self.read(self.path("2026-12-09"))
        self.assertEqual(len(re.findall(r"↩ 2026-12-02#[0-9a-f]{6} — still open", text)), 1)
        self.assertNotIn("covered", text)
        self.assertNotIn("dropped", text)

    def test_a_topic_reworded_on_a_held_page_keeps_its_identity(self):
        self.meeting(self.sid, "2026-12-02", topics=["old words"])
        self.ok_meet("pat-doe", "--date", "2026-12-09")
        carried = self.read(self.path("2026-12-09"))
        marker = re.search(r"↩ (2026-12-02#[0-9a-f]{6}) — old words", carried).group(1)
        self.put(self.path("2026-12-09"), carried.replace("old words", "new words")
                 .replace("status: planned", "status: done"))
        self.ok_meet("pat-doe", "--date", "2026-12-16")
        self.assertIn(f"↩ {marker} — new words", self.read(self.path("2026-12-16")))

    def test_a_topic_ticked_on_a_later_held_meeting_is_closed(self):
        self.meeting(self.sid, "2026-12-02", topics=["q"])
        self.ok_meet("pat-doe", "--date", "2026-12-09")
        p = self.path("2026-12-09")
        self.put(p, self.read(p).replace("- [ ] ↩", "- [x] ↩").replace("planned", "done"))
        self.ok_meet("pat-doe", "--date", "2026-12-16")
        self.assertNotIn("↩", self.read(self.path("2026-12-16")))

    def test_a_refresh_is_idempotent_and_restores_a_missing_carry(self):
        self.meeting(self.sid, "2026-12-02", topics=["keep me"])
        self.ok_meet("pat-doe", "--date", "2026-12-16")
        first = self.read(self.path("2026-12-16"))
        self.ok_meet("pat-doe", "--date", "2026-12-16")
        self.assertEqual(self.read(self.path("2026-12-16")), first)
        self.put(self.path("2026-12-16"),
                 "".join(ln for ln in first.splitlines(True) if "↩" not in ln))
        self.ok_meet("pat-doe", "--date", "2026-12-16")
        self.assertEqual(self.read(self.path("2026-12-16")).count("↩"), 1)

    def test_a_refresh_inserts_topics_after_the_title_on_a_page_that_lacks_it(self):
        self.meeting(self.sid, "2026-12-02", topics=["carry"])
        self.put(self.path("2026-12-16"), fm("1:1 with Pat — 2026-12-16", "resource", "planned",
                                             extra=f'parent: "[[{self.sid}]]"\n', tags=["event"])
                 + "\n## Notes\n\nhi\n")
        self.ok_meet("pat-doe", "--date", "2026-12-16")
        text = self.read(self.path("2026-12-16"))
        self.assertRegex(text, r"# 1:1 with Pat — 2026-12-16\n\n## Topics\n(?:.*\n)*?- \[ \] ↩ ")
        self.assertIn("## Notes\n\nhi", text)

    def test_one_page_per_series_per_date(self):
        self.ok_meet("pat-doe", "--date", "2026-12-16")
        self.ok_meet("pat-doe", "--date", "2026-12-16")
        self.assertEqual(sorted(p.name for p in (self.store / "resources" / self.sid).iterdir()),
                         [f"2026-12-16-{self.sid}.md"])

    def test_a_note_names_other_planned_pages_still_open(self):
        self.ok_meet("pat-doe", "--date", "2026-12-16")
        r = self.ok_meet("pat-doe", "--date", "2026-12-23")
        self.assertIn(self.path("2026-12-16"), r.stderr)

    def test_by_person_with_zero_one_and_two_series(self):
        self.person("sam-roe")
        r = self.meet("sam-roe")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no active series", r.stderr)
        self.series("n-0000a2", "Second with Pat", ("pat-doe",))
        r = self.meet("pat-doe")
        self.assertEqual(r.returncode, 1)
        self.assertIn("1:1 with Pat", r.stderr)
        self.assertIn("Second with Pat", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_a_group_series_is_not_a_one_to_one_for_its_members(self):
        self.person("sam-roe")
        self.series("n-0000a3", "Leads", ("pat-doe", "sam-roe"), cadence="2w")
        self.assertEqual(self.meet("sam-roe").returncode, 1)
        self.ok_meet("n-0000a3")

    def test_an_archived_series_gets_no_meeting(self):
        self.series("n-0000a9", "Old", ("pat-doe",), status="archived")
        r = self.meet("n-0000a9")
        self.assertEqual(r.returncode, 1)
        self.assertIn("archived", r.stderr)

    def test_the_promises_region_lists_both_directions_with_dates_and_uuids(self):
        self.config(OWED)
        self.tasks([task("3f2a1c9e-0000-4000-8000-000000000001", ["owed", "pat-doe"],
                         created="2026-12-04T10:00:00+01:00", summary="port guarantees"),
                    task("9b0e44d1-0000-4000-8000-000000000002", ["waiting", "pat-doe"],
                         created="2026-12-07T10:00:00+01:00", summary="phase-2 estimate"),
                    task("aaaaaaaa-0000-4000-8000-000000000003", ["owed", "sam-roe"],
                         summary="someone else")])
        self.ok_meet("pat-doe", "--date", "2026-12-16")
        text = self.read(self.path("2026-12-16"))
        self.assertIn("I owe:\n- port guarantees (since 2026-12-04) — dstask:3f2a1c9e", text)
        self.assertIn("They owe:\n- phase-2 estimate (since 2026-12-07) — dstask:9b0e44d1", text)
        self.assertNotIn("someone else", text)

    def test_a_group_series_with_a_dstask_tag_collects_that_tag(self):
        self.config(OWED)
        self.put("resources/n-0000a3.md", fm("Leads", "resource", "active", tags=["series"],
                                             extra='with:\n  - "[[pat-doe]]"\ncadence: 2w\n'
                                                   "dstask_tag: leads\n"))
        self.tasks([task("u1", ["owed", "leads"], summary="for the group"),
                    task("u2", ["owed", "pat-doe"], summary="for pat only")])
        self.ok_meet("n-0000a3", "--date", "2026-12-16")
        text = self.read("resources/n-0000a3/2026-12-16-n-0000a3.md")
        self.assertIn("for the group", text)
        self.assertNotIn("for pat only", text)

    def test_a_promise_summary_with_a_state_word_passes_the_state_lint(self):
        self.config(OWED)
        self.tasks([task("u1", ["owed", "pat-doe"], summary="merged #12")])
        self.ok_meet("pat-doe", "--date", "2026-12-16")
        self.assertIn("merged #12", self.read(self.path("2026-12-16")))
        code, err = self.check(day="2026-12-09")
        self.assertEqual(code, 0, err)
        self.assertNotIn("state reading", err)

    def test_dstask_unavailable_is_said_not_an_empty_list(self):
        self.config(OWED)
        self.use_dstask("exit1")
        self.ok_meet("pat-doe", "--date", "2026-12-16")
        text = self.read(self.path("2026-12-16"))
        self.assertRegex(text, r"dstask unavailable \(.+\) on 2026-12-09")
        self.assertNotIn("I owe:", text)

    def test_no_configured_task_tags_is_said(self):
        self.ok_meet("pat-doe", "--date", "2026-12-16")
        self.assertIn("no task tags configured", self.read(self.path("2026-12-16")))

    def test_prep_is_read_only_and_lists_state_topics_promises_and_decisions(self):
        self.config(OWED)
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-04T10:00:00+01:00",
                         summary="port guarantees")])
        self.meeting(self.sid, "2026-12-02", topics=["open one"], decisions=["use the new API"])
        before = {p: p.read_text() for p in self.store.rglob("*.md")}
        r = self.ok_meet("pat-doe", "--prep")
        self.assertEqual({p: p.read_text() for p in self.store.rglob("*.md")}, before)
        for needle in ("last 2026-12-02", "next 2026-12-09", "open one", "port guarantees",
                       "use the new API"):
            self.assertIn(needle, r.stdout)

    def test_prep_says_when_a_page_has_no_topics_section(self):
        self.put(self.path("2026-12-02"), fm("1:1 with Pat — 2026-12-02", "resource", "done",
                                             extra=f'parent: "[[{self.sid}]]"\n', tags=["event"])
                 + "\n## Notes\n")
        r = self.ok_meet("pat-doe", "--prep")
        self.assertIn(f"no ## Topics section on {self.path('2026-12-02')}", r.stdout)

    def test_list_is_newest_first_with_held_and_planned(self):
        self.meeting(self.sid, "2026-12-02")
        self.meeting(self.sid, "2026-12-16", "planned")
        self.meeting(self.sid, "2026-12-09")
        lines = self.ok_meet("pat-doe", "--list").stdout.splitlines()
        self.assertEqual([ln.split()[0] for ln in lines], ["2026-12-16", "2026-12-09", "2026-12-02"])
        self.assertIn("planned", lines[0])
        self.assertIn("held", lines[1])


class CarryRule(SeriesCase):
    """The carry findings the gate turns into errors, seen through `check` as warnings."""

    def test_a_meeting_missing_an_open_topic_is_found_with_the_remedy(self):
        self.person("pat-doe")
        self.series("n-0000a1")
        self.meeting("n-0000a1", "2026-12-02", topics=["carry me"])
        self.meeting("n-0000a1", "2026-12-09", "planned")
        code, err = self.check()
        self.assertIn("2026-12-02#", err)
        self.assertIn("brain meet n-0000a1", err)
        self.assertEqual(code, 0)        # outside the gate: a warning


class DayAndTokens(SeriesCase):
    def setUp(self):
        super().setUp()
        self.person("pat-doe")
        self.series("n-0000a1", created="2026-12-01")

    def test_the_meetings_token_fires_one_day_past_the_next_meeting(self):
        self.meeting("n-0000a1", "2026-12-09")                      # last 12-09, next 12-16
        self.assertNotIn("meetings", self.keys(self.health_json(extra={"BRAIN_TODAY": "2026-12-16"})))
        doc = self.health_json(extra={"BRAIN_TODAY": "2026-12-17"})
        self.assertIn("meetings", self.keys(doc))
        (tok,) = [t for t in doc["tokens"] if t["key"] == "meetings"]
        self.assertEqual(tok["class"], "workload")
        self.assertEqual(tok["count"], 1)

    def test_an_overdue_series_is_an_overdue_item_marked_sensitive(self):
        self.meeting("n-0000a1", "2026-12-09")
        doc = self.day_json(extra={"BRAIN_TODAY": "2026-12-17"})
        (item,) = [i for i in doc["sections"]["overdue"] if i["type"] == "meeting"]
        self.assertEqual(item["id"], "resources/n-0000a1.md@2026-12-16")
        self.assertTrue(item["sensitive"])
        self.assertIn("overdue", item["flags"])
        self.assertEqual(item["title"], "1:1 with Pat")
        self.assertEqual(item["date"], "2026-12-16")
        self.assertEqual(item["people"], ["pat-doe"])
        self.assertNotIn("Pat", doc["summary"]["line"])

    def test_a_planned_page_past_its_date_carries_planned_past(self):
        self.meeting("n-0000a1", "2026-12-10", "planned")
        doc = self.day_json(extra={"BRAIN_TODAY": "2026-12-11"})
        (item,) = [i for i in doc["sections"]["overdue"] if i["type"] == "meeting"]
        self.assertIn("planned_past", item["flags"])
        self.assertEqual(item["path"], "resources/n-0000a1/2026-12-10-n-0000a1.md")

    def test_a_meeting_today_is_a_pick_and_counted(self):
        self.meeting("n-0000a1", "2026-12-09", "planned")
        doc = self.day_json()
        self.assertEqual(doc["summary"]["meetings_today"], 1)
        self.assertEqual([p["reason"] for p in doc["pick"]], ["meeting_today"])
        self.assertEqual(doc["pick"][0]["item"]["type"], "meeting")
        self.assertIn("1 meeting today", doc["summary"]["line"])
        self.assertNotIn("Pat", doc["summary"]["line"])
        (m,) = doc["sections"]["meetings"]
        self.assertEqual(m["days_until"], 0)

    def test_a_meeting_inside_the_lead_is_listed_but_not_picked(self):
        self.meeting("n-0000a1", "2026-12-10", "planned")           # tomorrow, default lead 1
        doc = self.day_json()
        self.assertEqual(len(doc["sections"]["meetings"]), 1)
        self.assertEqual(doc["pick"], [])
        self.config("[meetings]\nlead_days = 0\n")
        self.assertEqual(self.day_json()["sections"]["meetings"], [])

    def test_a_meeting_outside_the_lead_is_not_listed(self):
        self.meeting("n-0000a1", "2026-12-20", "planned")
        self.assertEqual(self.day_json()["sections"]["meetings"], [])

    def test_the_text_view_names_the_meeting_for_the_user_and_the_hook_does_not(self):
        self.meeting("n-0000a1", "2026-12-09")
        self.assertIn("1:1 with Pat", self.ok("day", "--full", extra={"BRAIN_TODAY": "2026-12-17"}).stdout)
        r = self.b("health", "--no-fetch", "--hook", extra={"BRAIN_TODAY": "2026-12-17"})
        self.assertIn("1 meeting", r.stdout)
        self.assertNotIn("Pat", r.stdout)
        r = self.b("health", "--no-fetch", "--notify", extra={"BRAIN_TODAY": "2026-12-17"})
        self.assertIn("1 meeting", r.stdout)            # the notification has its count
        self.assertNotIn("Pat", r.stdout)
        self.assertNotIn("n-0000a1", r.stdout)

    def test_summary_overdue_counts_the_whole_overdue_section(self):
        self.meeting("n-0000a1", "2026-12-09")                      # overdue from 12-17
        self.put("projects/p1.md", fm("P1", due="2026-12-10"))
        doc = self.day_json(extra={"BRAIN_TODAY": "2027-01-10"})
        self.assertEqual(sorted(i["type"] for i in doc["sections"]["overdue"]), ["meeting", "page"])
        self.assertEqual(doc["summary"]["overdue"], len(doc["sections"]["overdue"]))
        self.assertIn("2 overdue", doc["summary"]["line"])
        self.assertNotIn("Pat", doc["summary"]["line"])

    def test_an_own_review_is_not_sensitive_but_a_report_review_is(self):
        self.put("resources/review-me.md", fm("Review", "resource", "planned", tags=["perf-review"],
                                              due="2026-12-05"))
        self.put("resources/n-0000b1.md", fm("Review of Pat", "resource", "planned",
                                             tags=["perf-review"], due="2026-12-06",
                                             extra='subject: "[[pat-doe]]"\n'))
        by = {i["id"]: i for i in self.day_json()["sections"]["overdue"]}
        self.assertFalse(by["resources/review-me.md"]["sensitive"])
        self.assertTrue(by["resources/n-0000b1.md"]["sensitive"])

    def test_meeting_pages_are_sensitive_through_their_series(self):
        self.meeting("n-0000a1", "2026-12-09", "planned")
        doc = self.day_json()
        self.assertEqual(doc["summary"]["sensitive"], 1)


class MeetingsMoc(SeriesCase):
    def setUp(self):
        super().setUp()
        self.person("pat-doe")
        self.series("n-0000a1", created="2026-12-01")
        self.meeting("n-0000a1", "2026-12-02")

    def reindex(self):
        r = self.b("reindex")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_the_template_ships_the_directory(self):
        self.assertTrue((self.store / "mocs/meetings.md").exists())

    def test_the_directory_lists_each_series_by_title_through_an_alias(self):
        self.reindex()
        text = self.read("mocs/meetings.md")
        self.assertIn("[[n-0000a1|1:1 with Pat]]", text)
        self.assertIn("[[pat-doe]]", text)
        self.assertIn("1w", text)
        self.assertIn("2026-12-02", text)            # last
        self.assertIn("2026-12-09", text)            # next
        self.assertEqual(self.check()[0], 0, self.check()[1])

    def test_a_planned_meeting_is_the_next_date(self):
        self.meeting("n-0000a1", "2026-12-14", "planned")
        self.reindex()
        self.assertIn("2026-12-14", self.read("mocs/meetings.md"))

    def test_the_series_and_its_meetings_stay_out_of_index_and_the_people_directory_column(self):
        self.reindex()
        self.assertNotIn("n-0000a1", self.read("index.md"))
        self.assertNotIn("[[meetings]]", self.read("mocs/people.md"))

    def test_reindex_check_notices_a_stale_directory(self):
        self.reindex()
        self.assertEqual(self.b("reindex", "--check").returncode, 0)
        self.meeting("n-0000a1", "2026-12-14", "planned")
        self.assertEqual(self.b("reindex", "--check").returncode, 1)

    def test_the_directory_is_independent_of_the_date(self):
        self.reindex()
        first = self.read("mocs/meetings.md")
        self.ok("reindex", extra={"BRAIN_TODAY": "2027-03-03"})
        self.assertEqual(self.read("mocs/meetings.md"), first)


class DayInvariantForSeries(SeriesCase):
    def test_the_review_briefing_copes_with_an_overdue_series(self):
        self.person("pat-doe")
        self.series("n-0000a1")
        self.ok("review", extra={"BRAIN_TODAY": "2027-01-20"})
        r = self.ok("review", "--json", extra={"BRAIN_TODAY": "2027-01-20"})
        self.assertTrue(any(i["type"] == "meeting" for i in json.loads(r.stdout)["overdue"]))


if __name__ == "__main__":
    unittest.main()

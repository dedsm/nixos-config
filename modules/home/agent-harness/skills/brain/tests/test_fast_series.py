"""1:1 series and meetings (design D1) and neutral IDs (D7): the neutral ID draw, `new`
for the sensitive shapes, `mv`'s refusals and `mv --neutral`, N1 in `check`, the series
state (last, next, overdue), topics and their carry-forward, `brain meet`, the
`meetings` token, the `day` Meetings section and `meeting_today` pick, and the
generated `mocs/meetings.md`. Fast tier: no git. The JSON read models of meetings
(`meet --series/--prep/--list --json`) are in test_fast_readmodels."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import unittest
from unittest import mock

from fixture import budget, load_brain, tree_bytes
from workload import SeriesCase, fm, task

NEUTRAL = re.compile(r"^n-[0-9a-hjkmnp-tv-z]{6}$")
NEUTRAL_PATH = r"^resources/n-[0-9a-hjkmnp-tv-z]{6}\.md$"
OWED = '[tasks]\nowed_tag = "owed"\nwaiting_tag = "waiting"\n'


class NeutralIds(SeriesCase):
    def test_the_draw_has_the_crockford_shape_and_is_reproducible_under_a_seed(self):
        with mock.patch.dict(os.environ, {**self.sb.env, **self.env}, clear=True):
            b = load_brain()
            for _ in range(20):
                self.assertRegex(b._neutral_id(set()), NEUTRAL)
        a = self.call("_neutral_id", set(), seed="7")
        self.assertEqual(a, self.call("_neutral_id", set(), seed="7"))
        self.assertNotEqual(a, self.call("_neutral_id", set(), seed="8"))

    def test_a_clash_with_a_taken_stem_redraws(self):
        class Script:
            def __init__(self):
                self.chars = iter("aaaaaabbbbbb")

            def choice(self, seq):
                return next(self.chars)

        with self.subTest("a drawn stem that is taken is drawn again"):
            with mock.patch.dict(os.environ, {**self.sb.env, **self.env}, clear=True):
                b = load_brain()
                script = Script()
                b._random = lambda: script
                self.assertEqual(b._neutral_id({"n-aaaaaa"}), "n-bbbbbb")
        with self.subTest("the store's pages and folders are the taken stems"):
            self.series("n-0000a1")
            self.put("resources/n-0000a2/x.md", fm("X", "resource"))
            self.assertTrue({"n-0000a1", "n-0000a2", "x"} <= set(self.call("_taken_stems")))


class NewShapes(SeriesCase):
    def setUp(self):
        super().setUp()
        self.person("pat-doe")
        self.person("sam-roe")
        self.put("areas/example-area.md", fm("Example area", "area"))

    def new(self, *args):
        return self.b("new", "resource", *args)

    @budget(0.4, "sixteen refused `new` runs, each with a tree snapshot before and after")
    def test_refusals_write_nothing(self):
        sensitive_slug = "a sensitive page gets a neutral ID: omit the slug"
        for args, says in (
                (["--series", "--cadence", "1w"], "--series needs --with <person>"),
                (["1on1-pat-doe", "--series", "--with", "pat-doe"], sensitive_slug),
                (["r-pat", "--perf-review", "--subject", "pat-doe", "--due", "2027-01-08"],
                 sensitive_slug),
                (["e-pat", "--evidence", "--subject", "pat-doe"], sensitive_slug),
                (["review-example", "--perf-review"], "--perf-review needs --due YYYY-MM-DD"),
                (["--perf-review", "--subject", "pat-doe"], "--perf-review needs --due YYYY-MM-DD"),
                (["--perf-review", "--due", "2027-01-08"], "needs a slug"),
                (["--series", "--with", "nobody"], "nobody"),
                (["--series", "--with", "example-area"], "not a person page"),
                (["x1", "--with", "pat-doe"], "--with applies to --series"),
                (["x1", "--cadence", "1w"], "--cadence applies to --series"),
                (["x1", "--subject", "pat-doe"],
                 "--subject applies to --perf-review and --evidence"),
                (["--series", "--with", "pat-doe", "--cadence", "weekly"], "cadence"),
                (["--series", "--with", "pat-doe", "--cadence", "0w"], "cadence"),
                (["--series", "--with", "pat-doe", "--cadence", "0m"], "cadence")):
            with self.subTest(" ".join(args)):
                self.refused("new", "resource", *args, says=says)
        with self.subTest("the two shapes do not combine (a usage error)"):
            before = tree_bytes(self.store)
            r = self.new("--series", "--evidence", "--with", "pat-doe")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("not allowed with argument", r.stderr)
            self.assertEqual(tree_bytes(self.store), before)

    def test_a_series_is_created_at_a_neutral_path_and_prints_it(self):
        with self.subTest("a 1:1 series"):
            r = self.new("--series", "--with", "pat-doe", "--cadence", "1w", "--parent",
                         "example-area", "--title", "1:1 with Pat")
            self.assertEqual(r.returncode, 0, r.stderr)
            path = r.stdout.strip().splitlines()[-1]
            self.assertRegex(path, NEUTRAL_PATH)
            text = self.read(path)
            for line in ('title: "1:1 with Pat"', "kind: resource", "status: active", "owner: me",
                         "cadence: 1w", "tags: [series]", 'parent: "[[example-area]]"',
                         'with:\n  - "[[pat-doe]]"', "## Purpose", "## Agreements"):
                self.assertIn(line, text)
        with self.subTest("a group series names several people and the optional fields"):
            r = self.new("--series", "--with", "pat-doe,sam-roe", "--grace-days", "2",
                         "--dstask-tag", "leads")
            self.assertEqual(r.returncode, 0, r.stderr)
            text = self.read(r.stdout.strip().splitlines()[-1])
            for line in ('  - "[[pat-doe]]"\n  - "[[sam-roe]]"', "grace_days: 2",
                         "dstask_tag: leads"):
                self.assertIn(line, text)
        code, err = self.check()
        self.assertEqual(code, 0, err)

    def test_an_own_review_and_own_evidence_take_a_readable_slug(self):
        r = self.new("review-example", "--perf-review", "--due", "2027-01-08",
                     "--parent", "example-area")
        self.assertEqual(r.returncode, 0, r.stderr)
        text = self.read("resources/review-example.md")
        for line in ("status: planned", "due: 2027-01-08", "tags: [perf-review]",
                     "## What is judged", "## Assessment", "## Evidence", "## Outcome"):
            self.assertIn(line, text)
        self.assertNotIn("subject:", text)
        r = self.new("evidence-self", "--evidence", "--parent", "example-area")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("tags: [evidence]", self.read("resources/evidence-self.md"))
        self.assertIn("## Evidence", self.read("resources/evidence-self.md"))

    def test_a_report_review_and_evidence_get_neutral_ids(self):
        r = self.new("--perf-review", "--subject", "sam-roe", "--due", "2027-01-08")
        self.assertEqual(r.returncode, 0, r.stderr)
        path = r.stdout.strip().splitlines()[-1]
        self.assertRegex(path, NEUTRAL_PATH)
        self.assertIn('subject: "[[sam-roe]]"', self.read(path))
        r = self.new("--evidence", "--subject", "sam-roe")
        self.assertRegex(r.stdout.strip().splitlines()[-1], NEUTRAL_PATH)

    def test_check_errors_on_the_shapes_fields(self):
        with self.subTest("a perf-review without due"):
            self.put("resources/review-example.md", fm("R", "resource", "planned",
                                                       tags=["perf-review"]))
            code, err = self.check()
            self.assertEqual(code, 1)
            self.assertIn("resources/review-example.md: perf-review without 'due'", err)
            (self.store / "resources/review-example.md").unlink()
        with self.subTest("a zero cadence on a series, which `day` still reads"):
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

    @budget(0.4, "nine refused `mv` runs, each with a tree snapshot before and after")
    def test_refusals_write_nothing(self):
        self.series("n-0000a1")
        self.meeting("n-0000a1", "2026-12-09")
        self.readable_series()
        self.put("resources/review-example.md", fm("R", "resource", tags=["perf-review"],
                                                   due="2027-01-08"))
        never = ["never needs renaming", "brain set"]
        not_sensitive = "not a sensitive page"
        for argv, says in (
                (["n-0000a1", "resources/x"], never),
                (["n-0000a1", "--neutral"], never),
                (["2026-12-09-n-0000a1", "resources/n-0000a1/x"], never),
                (["2026-12-09-n-0000a1", "--neutral"], never),
                (["sync-sam", "resources/sync-sam-2"],
                 ["a sensitive page needs a neutral ID", "--neutral"]),
                (["sync-sam", "resources/x", "--neutral"], "give either a destination or --neutral"),
                (["sync-sam"], "give a destination"),
                (["example-area", "--neutral"],
                 "is not a sensitive page: only series, their meetings, and reviews or evidence "
                 "about a person get neutral IDs"),
                (["review-example", "--neutral"], not_sensitive)):
            with self.subTest(" ".join(argv)):
                self.refused("mv", *argv, says=says)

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
        code, err = self.check()
        self.assertEqual(code, 0, err)

    def test_neutral_renames_the_series_its_folder_every_meeting_and_its_tasks(self):
        """One `mv --neutral` of a readable series with two meetings in its folder and
        one misplaced elsewhere, linked by stem and by path, with an open task
        tagged with its stem."""
        self.readable_series()
        self.put("resources/2026-12-16-sync.md",
                 fm("Sync — 2026-12-16", "resource", "planned", created="2026-12-16",
                    extra='parent: "[[sync-sam]]"\n', tags=["event"]) + "\n## Topics\n")
        self.tasks([task("u1", ["owed", "sync-sam"], n=4)])
        r = self.ok("mv", "sync-sam", "--neutral")
        arrows = [ln for ln in r.stdout.splitlines() if ln.startswith("renamed ")]
        self.assertEqual(len(arrows), 4, r.stdout)
        self.assertRegex(arrows[0], r"^renamed resources/sync-sam\.md → resources/n-")
        new = re.search(r"→ resources/(n-[0-9a-hjkmnp-tv-z]{6})\.md$", arrows[0]).group(1)
        with self.subTest("the series and its folder are gone"):
            self.assertFalse((self.store / "resources/sync-sam.md").exists())
            self.assertFalse((self.store / "resources/sync-sam").exists())
        with self.subTest("every meeting moves to the new folder with its parent rewritten"):
            for old, d in (("sync-sam/2026-12-02-sync-sam", "2026-12-02"),
                           ("sync-sam/2026-12-09-sync-sam", "2026-12-09"),
                           ("2026-12-16-sync", "2026-12-16")):
                self.assertIn(f"renamed resources/{old}.md → resources/{new}/{d}-{new}.md", arrows)
                self.assertIn(f'parent: "[[{new}]]"', self.read(f"resources/{new}/{d}-{new}.md"))
        with self.subTest("links keep their form and the series keeps its people"):
            self.assertIn(f"[[{new}]] and [[resources/{new}]]", self.read("projects/p1.md"))
            self.assertIn('with:\n  - "[[sam-roe]]"', self.read(f"resources/{new}.md"))
        with self.subTest("the dstask retag line for a task tagged with the old stem"):
            self.assertIn(f"dstask 4 modify -sync-sam +{new}", r.stdout)
        code, err = self.check()
        self.assertEqual(code, 0, err)

    def test_neutral_renames_a_readable_report_review_and_rewrites_subject_links(self):
        self.put("resources/review-sam.md", fm("Review Sam", "resource", "planned",
                                              tags=["perf-review"],
                                              extra='subject: "[[sam-roe]]"\ndue: 2027-01-08\n'))
        self.put("projects/p1.md", fm("P1") + "\nSee [[review-sam]].\n")
        r = self.ok("mv", "review-sam", "--neutral")
        new = re.search(r"→ resources/(n-[0-9a-hjkmnp-tv-z]{6})\.md$", r.stdout, re.M).group(1)
        self.assertIn(f"[[{new}]]", self.read("projects/p1.md"))
        self.assertIn('subject: "[[sam-roe]]"', self.read(f"resources/{new}.md"))


class NeutralRuleN1(SeriesCase):
    def test_check_finds_every_sensitive_page_without_its_neutral_path(self):
        self.person("pat-doe")
        self.series("n-0000a1")
        self.meeting("n-0000a1", "2026-12-09")
        with self.subTest("a neutral series and its meeting at the series path pass"):
            code, err = self.check()
            self.assertEqual(code, 0, err)
        self.series("sync-pat")
        self.put("resources/review-pat.md", fm("R", "resource", tags=["perf-review"],
                                               due="2027-01-08", extra='subject: "[[pat-doe]]"\n'))
        self.put("resources/evidence-pat.md", fm("E", "resource", tags=["evidence"],
                                                 extra='subject: "[[pat-doe]]"\n'))
        self.put("resources/review-me.md", fm("Rm", "resource", tags=["perf-review"],
                                              due="2027-01-08", extra="subject: me\n"))
        self.put("resources/evidence-me.md", fm("Em", "resource", tags=["evidence"]))
        (self.store / "resources/n-0000a1/2026-12-09-n-0000a1.md").rename(
            self.store / "resources/n-0000a1/standup.md")
        code, err = self.check()
        self.assertEqual(code, 1)
        with self.subTest("a readable series, naming the remedy"):
            self.assertIn("resources/sync-pat.md: a sensitive page needs a neutral ID — "
                          "`brain mv sync-pat --neutral`", err)
        with self.subTest("a readable report review and evidence page"):
            self.assertIn("resources/review-pat.md: a sensitive page needs a neutral ID", err)
            self.assertIn("resources/evidence-pat.md: a sensitive page needs a neutral ID", err)
        with self.subTest("your own review and evidence keep their readable slugs"):
            self.assertNotIn("review-me.md", err)
            self.assertNotIn("evidence-me.md", err)
        with self.subTest("a meeting page away from its series path"):
            self.assertIn("resources/n-0000a1/standup.md: a sensitive page needs a neutral ID", err)
            self.assertIn("resources/n-0000a1/<YYYY-MM-DD>-n-0000a1.md", err)


class SeriesState(SeriesCase):
    def setUp(self):
        super().setUp()
        self.person("pat-doe")

    def test_last_and_next(self):
        with self.subTest("no meetings: next is created plus the cadence"):
            s = self.series("n-0000a1", created="2026-12-01")
            st = self.state(s)
            self.assertEqual((st["last"], st["next"]), (None, "2026-12-08"))
        with self.subTest("next is the last held meeting plus the cadence"):
            s = self.series("n-0000a2", created="2026-11-01")
            self.meeting("n-0000a2", "2026-12-02")
            st = self.state(s)
            self.assertEqual((st["last"], st["next"]), ("2026-12-02", "2026-12-09"))
        with self.subTest("next is the earliest planned meeting"):
            s = self.series("n-0000a3")
            self.meeting("n-0000a3", "2026-12-02")
            self.meeting("n-0000a3", "2026-12-20", "planned")
            self.meeting("n-0000a3", "2026-12-12", "planned")
            st = self.state(s)
            self.assertEqual((st["last"], st["next"]), ("2026-12-02", "2026-12-12"))
        with self.subTest("months clamp to the month's last day, leap years included"):
            s = self.series("n-0000a4", cadence="1m", created="2026-01-01")
            self.meeting("n-0000a4", "2026-01-31")
            self.assertEqual(self.state(s)["next"], "2026-02-28")
            s = self.series("n-0000a5", cadence="1m", created="2026-01-01")
            self.meeting("n-0000a5", "2024-01-31")
            self.assertEqual(self.state(s)["next"], "2024-02-29")
        with self.subTest("no cadence and no planned page: no next, never overdue"):
            s = self.series("n-0000a6", cadence=None)
            st = self.state(s, day="2027-06-01")
            self.assertEqual((st["next"], st["overdue"]), (None, False))

    def test_overdue(self):
        self.config("[meetings]\ngrace_days = 3\n")
        with self.subTest("silent at the series' grace, fires one day past it"):
            s = self.series("n-0000a1", created="2026-12-01", grace_days=2)   # next 12-08
            self.assertFalse(self.state(s, day="2026-12-10")["overdue"])
            self.assertTrue(self.state(s, day="2026-12-11")["overdue"])
        with self.subTest("the store's grace applies without a series grace"):
            s = self.series("n-0000a2", created="2026-12-01")
            self.assertFalse(self.state(s, day="2026-12-11")["overdue"])
            self.assertTrue(self.state(s, day="2026-12-12")["overdue"])
        with self.subTest("a planned page past its date is overdue whatever the grace"):
            s = self.series("n-0000a3", grace_days=30)
            self.meeting("n-0000a3", "2026-12-10", "planned")
            st = self.state(s, day="2026-12-11")
            self.assertTrue(st["overdue"])
            self.assertEqual(st["planned_past"], ["2026-12-10"])
            self.assertFalse(self.state(s, day="2026-12-10")["overdue"])
        with self.subTest("an archived series is never overdue"):
            s = self.series("n-0000a4", status="archived")
            self.assertFalse(self.state(s, day="2027-06-01")["overdue"])


class Topics(SeriesCase):
    def test_a_topic_identity_is_its_origin_date_and_the_hash_of_its_text(self):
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

    def test_creating_pages_by_person_and_by_series(self):
        with self.subTest("by person: a planned page for today with the four sections"):
            r = self.ok_meet("pat-doe")
            self.assertEqual(r.stdout.strip().splitlines()[-1], self.path("2026-12-09"))
            text = self.read(self.path("2026-12-09"))
            for line in ('title: "1:1 with Pat — 2026-12-09"', "kind: resource", "status: planned",
                         f'parent: "[[{self.sid}]]"', "tags: [event]", "## Topics", "## Promises",
                         "## Notes", "## Decisions",
                         "<!-- BEGIN generated: brain meet — open dstask tasks for this series "
                         "on 2026-12-09 -->"):
                self.assertIn(line, text)
        with self.subTest("by series id, a later date; the note names the other planned page"):
            r = self.ok_meet(self.sid, "--date", "2026-12-16")
            self.assertEqual(r.stdout.strip().splitlines()[-1], self.path("2026-12-16"))
            self.assertIn(self.path("2026-12-09"), r.stderr)
        with self.subTest("a past date makes a done page"):
            self.ok_meet("pat-doe", "--date", "2026-12-02")
            self.assertIn("status: done", self.read(self.path("2026-12-02")))
        with self.subTest("--list prints them newest first, held or planned"):
            lines = self.ok_meet("pat-doe", "--list").stdout.splitlines()
            self.assertEqual([ln.split()[:2] for ln in lines],
                             [["2026-12-16", "planned"], ["2026-12-09", "planned"],
                              ["2026-12-02", "held"]])
        code, err = self.check(day="2026-12-09")
        self.assertEqual(code, 0, err)

    def test_refusals_write_nothing(self):
        self.meeting(self.sid, "2026-12-02")
        self.person("sam-roe")
        self.series("n-0000a3", "Leads", ("pat-doe", "sam-roe"), cadence="2w")
        self.series("n-0000a9", "Old", ("pat-doe",), status="archived")
        day = {"BRAIN_TODAY": "2026-12-09"}
        for argv, says in (
                (["pat-doe", "--date", "next week"], "next week"),
                (["pat-doe", "--date", "2026-12-02"],
                 f"{self.path('2026-12-02')} is done: a held meeting is not rewritten"),
                (["sam-roe"], "no active series"),          # in a group series only
                (["n-0000a9"], "archived")):
            with self.subTest(" ".join(argv)):
                self.refused("meet", *argv, says=says, extra=day)
        with self.subTest("two 1:1 series with one person name both"):
            self.series("n-0000a2", "Second with Pat", ("pat-doe",))
            r = self.refused("meet", "pat-doe", says=["1:1 with Pat", "Second with Pat"], extra=day)
            self.assertNotIn("Traceback", r.stderr)
        with self.subTest("a group series is met by its id"):
            self.ok_meet("n-0000a3")

    def test_open_topics_carry_forward_by_identity(self):
        """A scenario over three meetings: what the second carries from the first,
        then what the third carries once the second is held with edits."""
        self.meeting(self.sid, "2026-12-02",
                     topics=["still open", "covered", "~~dropped~~", "old words", "q"])
        p = self.path("2026-12-02")
        self.put(p, self.read(p).replace("- [ ] covered", "- [x] covered"))
        self.ok_meet("pat-doe", "--date", "2026-12-09")
        second = self.read(self.path("2026-12-09"))
        with self.subTest("open topics are carried once; ticked and struck ones are not"):
            self.assertEqual(len(re.findall(r"↩ 2026-12-02#[0-9a-f]{6} — still open", second)), 1)
            self.assertNotIn("covered", second)
            self.assertNotIn("dropped", second)
        marker = re.search(r"↩ (2026-12-02#[0-9a-f]{6}) — old words", second).group(1)
        self.put(self.path("2026-12-09"),
                 second.replace("old words", "new words").replace("- [ ] ↩", "- [x] ↩", 1)
                 .replace("status: planned", "status: done"))
        self.assertIn("- [x] ↩", self.read(self.path("2026-12-09")), "the first carried line ticked")
        self.ok_meet("pat-doe", "--date", "2026-12-16")
        third = self.read(self.path("2026-12-16"))
        with self.subTest("a topic reworded on a held page keeps its identity"):
            self.assertIn(f"↩ {marker} — new words", third)
        with self.subTest("a topic ticked on a later held meeting is closed"):
            self.assertNotIn("still open", third)
        with self.subTest("a topic left open on the held page stays carried"):
            self.assertIn("— q\n", third)

    def test_a_refresh_is_idempotent_and_restores_what_is_missing(self):
        self.meeting(self.sid, "2026-12-02", topics=["keep me"])
        self.ok_meet("pat-doe", "--date", "2026-12-16")
        first = self.read(self.path("2026-12-16"))
        with self.subTest("a second run changes nothing and makes no second page"):
            self.ok_meet("pat-doe", "--date", "2026-12-16")
            self.assertEqual(self.read(self.path("2026-12-16")), first)
            self.assertEqual(sorted(p.name for p in (self.store / "resources" / self.sid).iterdir()),
                             [f"2026-12-02-{self.sid}.md", f"2026-12-16-{self.sid}.md"])
        with self.subTest("a missing carry is restored"):
            self.put(self.path("2026-12-16"),
                     "".join(ln for ln in first.splitlines(True) if "↩" not in ln))
            self.ok_meet("pat-doe", "--date", "2026-12-16")
            self.assertEqual(self.read(self.path("2026-12-16")).count("↩"), 1)
        with self.subTest("## Topics is inserted after the title of a page that lacks it"):
            self.put(self.path("2026-12-23"), fm("1:1 with Pat — 2026-12-23", "resource", "planned",
                                                 extra=f'parent: "[[{self.sid}]]"\n', tags=["event"])
                     + "\n## Notes\n\nhi\n")
            self.ok_meet("pat-doe", "--date", "2026-12-23")
            text = self.read(self.path("2026-12-23"))
            self.assertRegex(text, r"# 1:1 with Pat — 2026-12-23\n\n## Topics\n(?:.*\n)*?- \[ \] ↩ ")
            self.assertIn("## Notes\n\nhi", text)

    def test_the_promises_region(self):
        """Both directions for the series' people, with dates and short uuids, or
        the series' own dstask tag for a group; a summary with a state word
        passes the state lint."""
        self.config(OWED)
        self.person("sam-roe")
        self.series("n-0000a3", "Leads", ("sam-roe",), cadence="2w", extra="dstask_tag: leads\n")
        self.tasks([task("3f2a1c9e-0000-4000-8000-000000000001", ["owed", "pat-doe"],
                         created="2026-12-04T10:00:00+01:00", summary="port guarantees"),
                    task("9b0e44d1-0000-4000-8000-000000000002", ["waiting", "pat-doe"],
                         created="2026-12-07T10:00:00+01:00", summary="phase-2 estimate"),
                    task("aaaaaaaa-0000-4000-8000-000000000003", ["owed", "sam-roe"],
                         summary="for sam only"),
                    task("u4", ["owed", "leads"], summary="for the group"),
                    task("u5", ["owed", "pat-doe"], summary="merged #12")])
        self.ok_meet("pat-doe", "--date", "2026-12-16")
        self.ok_meet("n-0000a3", "--date", "2026-12-16")
        text = self.read(self.path("2026-12-16"))
        group = self.read("resources/n-0000a3/2026-12-16-n-0000a3.md")
        with self.subTest("a 1:1 lists both directions"):
            self.assertIn("I owe:\n- port guarantees (since 2026-12-04) — dstask:3f2a1c9e", text)
            self.assertIn("They owe:\n- phase-2 estimate (since 2026-12-07) — dstask:9b0e44d1", text)
            self.assertNotIn("for sam only", text)
            self.assertNotIn("for the group", text)
        with self.subTest("a group series with a dstask tag collects that tag"):
            self.assertIn("for the group", group)
            self.assertNotIn("for sam only", group)
        with self.subTest("a summary with a state word passes the state lint"):
            self.assertIn("merged #12", text)
            code, err = self.check(day="2026-12-09")
            self.assertEqual(code, 0, err)
            self.assertNotIn("state reading", err)

    def test_an_empty_promises_region_says_why(self):
        with self.subTest("no configured task tags"):
            self.ok_meet("pat-doe", "--date", "2026-12-16")
            self.assertIn("no task tags configured", self.read(self.path("2026-12-16")))
        with self.subTest("dstask unavailable is said, never an empty list"):
            self.config(OWED)
            self.use_dstask("exit1")
            self.ok_meet("pat-doe", "--date", "2026-12-23")
            text = self.read(self.path("2026-12-23"))
            self.assertRegex(text, r"dstask unavailable \(.+\) on 2026-12-09")
            self.assertNotIn("I owe:", text)

    def test_prep_is_read_only_and_lists_state_topics_promises_and_decisions(self):
        self.config(OWED)
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-04T10:00:00+01:00",
                         summary="port guarantees")])
        self.meeting(self.sid, "2026-12-02", topics=["open one"])
        latest = self.path("2026-12-05")         # held, with decisions but no ## Topics
        self.put(latest, fm("1:1 with Pat — 2026-12-05", "resource", "done", created="2026-12-05",
                            extra=f'parent: "[[{self.sid}]]"\n', tags=["event"])
                 + "\n## Notes\n\n## Decisions\n- use the new API\n")
        before = tree_bytes(self.store)
        r = self.ok_meet("pat-doe", "--prep")
        self.assertEqual(tree_bytes(self.store), before)
        for needle in ("last 2026-12-05", "next 2026-12-12", "open one", "port guarantees",
                       "use the new API", f"no ## Topics section on {latest}"):
            self.assertIn(needle, r.stdout)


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

    @budget(0.4, "two health reads, the hook and notification lines, two day and two review runs")
    def test_an_overdue_series_everywhere_it_is_reported(self):
        """Last held 12-09, so next 12-16 and overdue from 12-17; a page due 12-10
        is overdue beside it."""
        self.meeting("n-0000a1", "2026-12-09")
        self.put("projects/p1.md", fm("P1", due="2026-12-10"))
        late = {"BRAIN_TODAY": "2026-12-17"}
        with self.subTest("the meetings token fires one day past the next meeting"):
            self.assertNotIn("meetings",
                             self.keys(self.health_json(extra={"BRAIN_TODAY": "2026-12-16"})))
            doc = self.health_json(extra=late)
            (tok,) = [t for t in doc["tokens"] if t["key"] == "meetings"]
            self.assertEqual((tok["class"], tok["count"]), ("workload", 1))
        doc = self.day_json(extra=late)
        with self.subTest("an overdue item of type meeting, marked sensitive"):
            (item,) = [i for i in doc["sections"]["overdue"] if i["type"] == "meeting"]
            self.assertEqual(item["id"], "resources/n-0000a1.md@2026-12-16")
            self.assertTrue(item["sensitive"])
            self.assertIn("overdue", item["flags"])
            self.assertEqual((item["title"], item["date"], item["people"]),
                             ("1:1 with Pat", "2026-12-16", ["pat-doe"]))
        with self.subTest("summary.overdue counts the whole overdue section"):
            self.assertEqual(sorted(i["type"] for i in doc["sections"]["overdue"]),
                             ["meeting", "page"])
            self.assertEqual(doc["summary"]["overdue"], 2)
            self.assertIn("2 overdue", doc["summary"]["line"])
            self.assertNotIn("Pat", doc["summary"]["line"])
        with self.subTest("the text view names the meeting; the hook and notification do not"):
            self.assertIn("1:1 with Pat", self.ok("day", "--full", extra=late).stdout)
            for mode in ("--hook", "--notify"):
                r = self.b("health", "--no-fetch", mode, extra=late)
                self.assertIn("1 meeting", r.stdout, mode)
                self.assertNotIn("Pat", r.stdout, mode)
                self.assertNotIn("n-0000a1", r.stdout, mode)
        with self.subTest("the review briefing copes with an overdue series"):
            self.ok("review", extra=late)
            r = self.ok("review", "--json", extra=late)
            self.assertTrue(any(i["type"] == "meeting" for i in json.loads(r.stdout)["overdue"]))

    def test_a_planned_meeting_by_its_distance_from_today(self):
        folder = self.store / "resources/n-0000a1"
        for name, date, day, lead, listed in (
                ("today: a pick, counted, the page sensitive through its series",
                 "2026-12-09", "2026-12-09", None, 1),
                ("tomorrow: inside the default lead, listed, not picked", "2026-12-10",
                 "2026-12-09", None, 1),
                ("tomorrow with lead_days 0: not listed", "2026-12-10", "2026-12-09", 0, 0),
                ("outside the lead: not listed", "2026-12-20", "2026-12-09", None, 0),
                ("yesterday: overdue with planned_past", "2026-12-10", "2026-12-11", None, None)):
            with self.subTest(name):
                shutil.rmtree(folder, ignore_errors=True)
                self.config("" if lead is None else f"[meetings]\nlead_days = {lead}\n")
                self.meeting("n-0000a1", date, "planned")
                doc = self.day_json(extra={"BRAIN_TODAY": day})
                meetings = doc["sections"]["meetings"]
                if date == day:
                    self.assertEqual(doc["summary"]["meetings_today"], 1)
                    self.assertEqual([p["reason"] for p in doc["pick"]], ["meeting_today"])
                    self.assertEqual(doc["pick"][0]["item"]["type"], "meeting")
                    self.assertIn("1 meeting today", doc["summary"]["line"])
                    self.assertNotIn("Pat", doc["summary"]["line"])
                    self.assertEqual([m["days_until"] for m in meetings], [0])
                    self.assertEqual(doc["summary"]["sensitive"], 1)
                elif date < day:
                    (item,) = [i for i in doc["sections"]["overdue"] if i["type"] == "meeting"]
                    self.assertIn("planned_past", item["flags"])
                    self.assertEqual(item["path"], "resources/n-0000a1/2026-12-10-n-0000a1.md")
                else:
                    self.assertEqual(len(meetings), listed)
                    self.assertEqual(doc["pick"], [])

    def test_an_own_review_is_not_sensitive_but_a_report_review_is(self):
        self.put("resources/review-me.md", fm("Review", "resource", "planned", tags=["perf-review"],
                                              due="2026-12-05"))
        self.put("resources/n-0000b1.md", fm("Review of Pat", "resource", "planned",
                                             tags=["perf-review"], due="2026-12-06",
                                             extra='subject: "[[pat-doe]]"\n'))
        by = {i["id"]: i for i in self.day_json()["sections"]["overdue"]}
        self.assertFalse(by["resources/review-me.md"]["sensitive"])
        self.assertTrue(by["resources/n-0000b1.md"]["sensitive"])


class MeetingsMoc(SeriesCase):
    def setUp(self):
        super().setUp()
        self.person("pat-doe")
        self.series("n-0000a1", created="2026-12-01")
        self.meeting("n-0000a1", "2026-12-02")

    def test_the_directory_lists_each_series_and_nothing_else_does(self):
        self.assertTrue((self.store / "mocs/meetings.md").exists(), "the template ships it")
        self.ok("reindex")
        text = self.read("mocs/meetings.md")
        with self.subTest("one line per series: title through an alias, people, cadence, dates"):
            for needle in ("[[n-0000a1|1:1 with Pat]]", "[[pat-doe]]", "1w",
                           "2026-12-02",              # last
                           "2026-12-09"):             # next
                self.assertIn(needle, text)
        with self.subTest("the series and its meetings stay out of index and the people column"):
            self.assertNotIn("n-0000a1", self.read("index.md"))
            self.assertNotIn("[[meetings]]", self.read("mocs/people.md"))
        with self.subTest("the directory does not depend on the date"):
            self.ok("reindex", extra={"BRAIN_TODAY": "2027-03-03"})
            self.assertEqual(self.read("mocs/meetings.md"), text)
        code, err = self.check()
        self.assertEqual(code, 0, err)

    def test_a_planned_meeting_makes_the_directory_stale_and_is_the_next_date(self):
        self.ok("reindex")
        self.assertEqual(self.b("reindex", "--check").returncode, 0)
        self.meeting("n-0000a1", "2026-12-14", "planned")
        self.assertEqual(self.b("reindex", "--check").returncode, 1)
        self.ok("reindex")
        self.assertIn("2026-12-14", self.read("mocs/meetings.md"))


if __name__ == "__main__":
    unittest.main()

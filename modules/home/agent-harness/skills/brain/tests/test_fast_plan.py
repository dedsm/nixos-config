"""Fast tier: the writers of `brain do` split into a plan (the full write set,
computed before anything is written) and an apply (design v21 §3.3, lean). The
plan names exactly the files its apply changes, creates and nothing else;
`tick` and `meet --topic` (new in v21) and their ids; `do`'s argument parsing.
No git: the commit side is test_slow_do.py."""

from __future__ import annotations

import json
import unittest

from fixture import tree_bytes
from workload import SeriesCase, fm

SID = "n-0000a1"
MEETING = f"resources/{SID}/2026-12-02-{SID}.md"
PLANNED = f"resources/{SID}/2026-12-14-{SID}.md"


class Plans(SeriesCase):
    """Each writer's plan against what its apply really changes."""

    def setUp(self):
        super().setUp()
        self.seed("full")

    def plan(self, name, *args, day=None, **kw):
        return self.call(name, *args, day=day, **kw)

    def applied(self, plan):
        """(paths changed, paths created) by applying `plan` to the store."""
        before = tree_bytes(self.store)
        self.call("_apply_plan", plan)
        after = tree_bytes(self.store)
        changed = {p for p in after if before.get(p) != after[p]}
        return changed, set(after) - set(before)

    def check(self, plan):
        changed, created = self.applied(plan)
        self.assertEqual(changed, set(plan.changes))
        self.assertEqual(created, set(plan.created))
        for relp, text in plan.changes.items():
            self.assertEqual(self.read(relp), text)

    def test_set_names_the_one_page_it_rewrites(self):
        plan = self.plan("_plan_set", "project-x", "next", "walk the scripts")
        self.assertEqual(set(plan.changes), {"projects/project-x.md"})
        self.assertEqual(plan.created, set())
        self.assertEqual(plan.out, ["projects/project-x.md: next = walk the scripts"])
        self.check(plan)

    def test_set_unset_and_done_apply_what_they_plan(self):
        self.check(self.plan("_plan_unset", "project-x", "next"))
        self.check(self.plan("_plan_done", "project-y"))

    def test_the_second_identical_set_plans_nothing(self):
        self.check(self.plan("_plan_set", "project-x", "next", "x"))
        again = self.plan("_plan_set", "project-x", "next", "x")
        self.assertEqual((again.changes, again.created), ({}, set()))

    def test_unset_of_an_unset_field_plans_nothing(self):
        plan = self.plan("_plan_unset", "project-y", "next")
        self.assertEqual(plan.changes, {})
        self.assertEqual(plan.out, ["projects/project-y.md: next already unset"])

    def test_planning_writes_nothing(self):
        before = tree_bytes(self.store)
        for name, args in (("_plan_set", ("project-x", "status", "planned")),
                           ("_plan_done", ("project-y",)),
                           ("_plan_meet", (SID, "2026-12-14", "a topic"))):
            self.plan(name, *args)
        self.assertEqual(tree_bytes(self.store), before)

    def test_a_refusal_in_a_plan_names_its_code(self):
        for name, args, code in (("_plan_set", ("no-such-page", "next", "x"), "not_found"),
                                 ("_plan_meet", (SID, "2026-12-02"), "done_page")):
            with self.subTest(name):
                with self.assertRaises(SystemExit) as caught:
                    self.plan(name, *args)
                self.assertEqual(caught.exception.refusal, code)

    # -- meet --------------------------------------------------------------

    def test_meet_start_creates_the_page_and_nothing_else(self):
        plan = self.plan("_plan_meet", SID, "2026-12-14", None)
        self.assertEqual((set(plan.changes), plan.created), ({PLANNED}, {PLANNED}))
        self.check(plan)

    def test_meet_start_on_an_existing_planned_page_refreshes_only_that_page(self):
        self.check(self.plan("_plan_meet", SID, "2026-12-14", None))
        # a held meeting that carries a new open topic since the planned page was made
        self.put(MEETING, self.read(MEETING).replace("- [x] covered", "- [x] covered\n- [ ] one more"))
        plan = self.plan("_plan_meet", SID, "2026-12-14", None)
        self.assertEqual((set(plan.changes), plan.created), ({PLANNED}, set()))
        self.check(plan)
        self.assertIn("one more", self.read(PLANNED))

    def test_meet_topic_goes_to_the_next_date_and_creates_that_page(self):
        plan = self.plan("_plan_meet", SID, None, "ask about the plan", day="2026-12-03")
        # held 2026-12-02 + 1w cadence: the next meeting is 2026-12-09
        nxt = f"resources/{SID}/2026-12-09-{SID}.md"
        self.assertEqual((set(plan.changes), plan.created), ({nxt}, {nxt}))
        self.assertIn("- [ ] ask about the plan", plan.changes[nxt])
        self.assertEqual(len(plan.notes), 1)

    def test_meet_topic_on_a_series_that_missed_its_date_goes_to_a_page_for_today(self):
        # held 2026-12-02 + 1w cadence: 2026-12-09 passed without a meeting
        today = f"resources/{SID}/2026-12-10-{SID}.md"
        plan = self.plan("_plan_meet", SID, None, "plan the offsite", day="2026-12-10")
        self.assertEqual((set(plan.changes), plan.created), ({today}, {today}))
        self.assertIn("status: planned", plan.changes[today])
        self.assertIn("- [ ] plan the offsite", plan.changes[today])
        self.check(plan)

    def test_meet_topic_with_a_past_date_and_no_page_is_still_refused(self):
        with self.assertRaises(SystemExit) as caught:
            self.plan("_plan_meet", SID, "2026-12-08", "late", day="2026-12-10")
        self.assertEqual(caught.exception.refusal, "invalid")

    def test_a_topic_goes_to_the_earliest_planned_page_and_is_found_by_its_id(self):
        self.check(self.plan("_plan_meet", SID, "2026-12-14", None))
        plan = self.plan("_plan_meet", SID, None, "  ask   about\tthe plan ")
        self.assertEqual((set(plan.changes), plan.created), ({PLANNED}, set()))
        (note,) = plan.notes
        topic_id = note.split(" ", 1)[1]
        self.assertTrue(topic_id.startswith(f"{PLANNED}#"), "the id `tick` takes, path first")
        topic_id = topic_id.partition("#")[2]
        self.check(plan)
        text = self.read(PLANNED)
        self.assertIn("- [ ] ask about the plan\n", text)
        found = [t for t in self.call("_topics_of", self.call("parse_page",
                 self.store / PLANNED).body, "2026-12-14")]
        self.assertIn(topic_id, [t.id for t in found])
        # the new topic is the last line of the Topics section, after the carried ones
        topics = [ln for ln in text.splitlines() if ln.startswith("- [")]
        self.assertEqual(topics[-1], "- [ ] ask about the plan")

    def test_a_topic_on_a_page_without_a_topics_section_adds_the_section(self):
        self.put(PLANNED, fm("1:1 with Pat — 2026-12-14", "resource", "planned",
                             created="2026-12-09", extra=f'parent: "[[{SID}]]"\n',
                             tags=["event"]) + "\n# 1:1 with Pat — 2026-12-14\n\n## Notes\n")
        plan = self.plan("_plan_meet", SID, "2026-12-14", "first topic")
        self.check(plan)
        text = self.read(PLANNED)
        self.assertLess(text.index("## Topics"), text.index("- [ ] first topic"))
        self.assertLess(text.index("- [ ] first topic"), text.index("## Notes"))

    def test_a_duplicate_topic_and_unfit_text_are_refused(self):
        self.check(self.plan("_plan_meet", SID, "2026-12-14", "same"))
        for text, says in (("same", "already a topic"), ("   ", "empty"),
                           ("↩ 2026-12-01#abcdef — x", "carry arrow"), ("~~gone~~", "struck"),
                           ("x <!-- y", "comment")):
            with self.subTest(text):
                with self.assertRaises(SystemExit) as caught:
                    self.plan("_plan_meet", SID, "2026-12-14", text)
                self.assertEqual(caught.exception.refusal, "invalid")
                self.assertIn(says, caught.exception.message)

    def test_a_topic_on_a_past_date_with_no_page_is_refused(self):
        with self.assertRaises(SystemExit) as caught:
            self.plan("_plan_meet", SID, "2026-12-05", "late", day="2026-12-09")
        self.assertEqual(caught.exception.refusal, "invalid")
        self.assertIn("before today", caught.exception.message)

    def test_a_series_without_a_cadence_needs_a_date_for_a_topic(self):
        self.series("n-0000b2", title="Group sync", cadence="")
        with self.assertRaises(SystemExit) as caught:
            self.plan("_plan_meet", "n-0000b2", None, "x")
        self.assertIn("--date", caught.exception.message)

    # -- tick --------------------------------------------------------------

    def test_tick_a_milestone_flips_its_box_and_stamps_the_page(self):
        page = self.call("parse_page", self.store / "projects/project-x.md")
        date, text = next((d, t) for d, t in self.call("_dated_milestones", page))
        ident = self.call("_milestone_id", "projects/project-x.md", date, text)
        plan = self.plan("_plan_tick", ident)
        self.assertEqual(set(plan.changes), {"projects/project-x.md"})
        self.check(plan)
        body = self.read("projects/project-x.md")
        self.assertIn(f"- [x] {date} — {text}", body)
        self.assertIn("updated: 2026-12-09", body)
        self.assertEqual(self.plan("_plan_tick", ident).changes, {})     # ticking it again: no-op

    def test_tick_a_topic_by_the_meeting_page_and_its_id(self):
        body = self.call("parse_page", self.store / MEETING).body
        topic = next(t for t in self.call("_topics_of", body, "2026-12-02") if not t.ticked)
        plan = self.plan("_plan_tick", f"{MEETING}#{topic.id}")
        self.check(plan)
        self.assertIn(f"- [x] {topic.text}", self.read(MEETING))

    def test_tick_refusals(self):
        for ident, code in (("projects/project-x.md", "invalid"),
                            ("projects/project-x.md#m-2026-12-15-00000000", "not_found"),
                            (f"{MEETING}#2026-12-02#ffffff", "not_found"),
                            ("no-such-page#m-2026-12-15-00000000", "not_found")):
            with self.subTest(ident):
                with self.assertRaises(SystemExit) as caught:
                    self.plan("_plan_tick", ident)
                self.assertEqual(caught.exception.refusal, code)

    def test_a_struck_topic_cannot_be_ticked(self):
        self.put(MEETING, self.read(MEETING).replace("- [x] covered", "- [ ] ~~dropped~~"))
        body = self.call("parse_page", self.store / MEETING).body
        topic = next(t for t in self.call("_topics_of", body, "2026-12-02") if t.struck)
        with self.assertRaises(SystemExit) as caught:
            self.plan("_plan_tick", f"{MEETING}#{topic.id}")
        self.assertIn("struck", caught.exception.message)

    # -- the verbs as commands (the working tree only, no commit) -----------

    def test_tick_and_meet_topic_as_commands(self):
        r = self.ok("meet", SID, "--date", "2026-12-14", "--topic", "ask about the plan")
        self.assertEqual(r.stdout.strip(), PLANNED)
        page = self.call("parse_page", self.store / PLANNED)
        ident = next(t.id for t in self.call("_topics_of", page.body, "2026-12-14")
                     if t.text == "ask about the plan")
        r = self.ok("tick", f"{PLANNED}#{ident}")
        self.assertIn("ticked topic", r.stdout)
        self.assertIn("- [x] ask about the plan", self.read(PLANNED))

    def test_topic_goes_with_neither_prep_nor_list_nor_series(self):
        for flag in ("--prep", "--list"):
            r = self.b("meet", SID, flag, "--topic", "x")
            self.assertEqual(r.returncode, 1, flag)
        r = self.b("meet", "--series", "--topic", "x")
        self.assertEqual(r.returncode, 1)


class DoArguments(SeriesCase):
    """`do` re-parses its verb with the CLI's own parser, then plans it."""

    def setUp(self):
        super().setUp()
        self.seed("full")

    def refused(self, *argv):
        """The Refused `_plan_for(argv)` raises (the class belongs to the module
        `call` loaded, so it is told by name)."""
        try:
            self.call("_plan_for", list(argv))
        except Exception as e:  # noqa: BLE001
            self.assertEqual(type(e).__name__, "Refused", e)
            return e
        self.fail(f"{argv}: not refused")

    def test_a_verb_do_does_not_run(self):
        for argv in (["mv", "a", "b"], ["capture", "x"], ["commit"], [], ["perf", "--write"]):
            with self.subTest(argv):
                self.assertEqual(self.refused(*argv).code, "invalid")

    def test_missing_and_extra_arguments(self):
        self.assertEqual(self.refused("set", "project-x", "next").code, "invalid")
        self.assertEqual(self.refused("tick").code, "invalid")

    def test_meet_through_do_only_starts_or_adds_a_topic(self):
        for argv in (["meet", SID, "--prep"], ["meet", SID, "--list"], ["meet", "--series"],
                     ["meet", SID, "--json"], ["meet", "--date", "2026-12-14"]):
            with self.subTest(argv):
                self.assertEqual(self.refused(*argv).code, "invalid")

    def test_a_value_may_start_with_a_dash(self):
        plan = self.call("_plan_for", ["set", "project-x", "next", "-1 day: ring them"])
        self.assertIn("-1 day: ring them", plan.changes["projects/project-x.md"])

    def test_a_topic_may_start_with_a_dash(self):
        for topic in ("-urgent", "--draft", "-1 on headcount"):
            with self.subTest(topic):
                ns = self.call("_parse_verb", ["meet", SID, "--topic", topic])
                self.assertEqual(ns.topic, topic)
        ns = self.call("_parse_verb", ["meet", SID, "--topic", "-x", "--date", "2026-12-14"])
        self.assertEqual((ns.topic, ns.date), ("-x", "2026-12-14"))

    def test_a_meet_plan_names_the_pages_it_read_for_the_dirty_check(self):
        plan = self.call("_plan_for", ["meet", SID, "--date", "2026-12-14"])
        held = f"resources/{SID}/2026-12-02-{SID}.md"
        self.assertEqual(plan.reads, [f"resources/{SID}.md", held])
        self.assertTrue(held not in plan.changes)

    def test_a_meet_topic_plan_carries_the_topic_id(self):
        plan = self.call("_plan_for", ["meet", SID, "--topic", "plan the offsite"])
        (note,) = plan.notes
        self.assertEqual(plan.ids, {"topic": note.split(" ", 1)[1]})

    def test_a_die_in_a_plan_carries_its_code_and_makes_no_noise(self):
        r = self.refused("set", "no-such-page", "next", "x")
        self.assertEqual((r.code, r.message), ("not_found", "no page matching 'no-such-page'"))
        r = self.refused("set", "project-x", "status", "nonsense")
        self.assertEqual(r.code, "invalid")

    def test_the_planned_document_is_json_serialisable(self):
        plan = self.call("_plan_for", ["done", "project-y"])
        json.dumps({"paths": sorted(plan.changes), "notes": plan.notes})


if __name__ == "__main__":
    unittest.main()

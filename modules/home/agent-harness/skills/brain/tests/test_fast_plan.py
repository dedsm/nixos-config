"""Fast tier: the writers of `brain do` split into a plan (the full write set,
computed before anything is written) and an apply (design v21 §3.3, lean). The
plan names exactly the files its apply changes, creates and nothing else, and
what each verb writes there (the field, `finished:`, the ticked box, the topic);
`tick` and `meet --topic` (new in v21) and their ids; `do`'s argument parsing.
No git: the commit side is test_slow_do.py."""

from __future__ import annotations

import hashlib
import unittest

from fixture import tree_bytes
from workload import DAY, SeriesCase, fm

SID = "n-0000a1"
MEETING = f"resources/{SID}/2026-12-02-{SID}.md"
PLANNED = f"resources/{SID}/2026-12-14-{SID}.md"
PROJECT_X = "projects/project-x.md"
PROJECT_Y = "projects/project-y.md"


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

    def refusal(self, name, *args, day=None):
        """The BrainExit a plan raises (its `refusal` code and `message`)."""
        with self.assertRaises(SystemExit) as caught:
            self.plan(name, *args, day=day)
        return caught.exception

    def test_set_unset_and_done_plan_exactly_what_they_apply(self):
        # (behaviour, plan, args, the page, what it holds after, what it no longer holds, out)
        for what, name, args, page, has, lacks, out in (
                ("set a field", "_plan_set", ("project-x", "next", "walk the scripts"),
                 PROJECT_X, "next: walk the scripts", None,
                 ["projects/project-x.md: next = walk the scripts"]),
                ("moving a date is a set on the date field", "_plan_set",
                 ("project-x", "due", "2027-01-05"), PROJECT_X, "due: 2027-01-05", None, None),
                ("unset removes the field", "_plan_unset", ("project-x", "next"), PROJECT_X,
                 None, "next:", None),
                ("done stamps the page", "_plan_done", ("project-y",), PROJECT_Y,
                 f"finished: {DAY}", None, None)):
            with self.subTest(what):
                plan = self.plan(name, *args)
                self.assertEqual((set(plan.changes), plan.created), ({page}, set()))
                if out is not None:
                    self.assertEqual(plan.out, out)
                self.check(plan)
                text = self.read(page)
                if has:
                    self.assertIn(has, text)
                if lacks:
                    self.assertNotIn(lacks, text)
                if name == "_plan_done":
                    self.assertIn("status: done", text)
        with self.subTest("the second identical set plans nothing"):
            self.check(self.plan("_plan_set", "project-x", "next", "x"))
            again = self.plan("_plan_set", "project-x", "next", "x")
            self.assertEqual((again.changes, again.created), ({}, set()))
        with self.subTest("unset of an unset field plans nothing"):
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

    # -- meet --------------------------------------------------------------

    def test_meet_start_creates_the_page_then_refreshes_only_that_page(self):
        plan = self.plan("_plan_meet", SID, "2026-12-14", None)
        self.assertEqual((set(plan.changes), plan.created), ({PLANNED}, {PLANNED}))
        self.check(plan)
        # a held meeting that carries a new open topic since the planned page was made
        self.put(MEETING, self.read(MEETING).replace("- [x] covered", "- [x] covered\n- [ ] one more"))
        plan = self.plan("_plan_meet", SID, "2026-12-14", None)
        self.assertEqual((set(plan.changes), plan.created), ({PLANNED}, set()),
                         "a start on an existing planned page refreshes only that page")
        self.check(plan)
        self.assertIn("one more", self.read(PLANNED))

    def test_a_topic_without_a_date_goes_to_the_next_meeting(self):
        # held 2026-12-02 + 1w cadence: the next meeting is 2026-12-09
        for what, day, page in (
                ("the next date's page is created", "2026-12-03",
                 f"resources/{SID}/2026-12-09-{SID}.md"),
                ("a series that missed its date gets a page for today", "2026-12-10",
                 f"resources/{SID}/2026-12-10-{SID}.md")):
            with self.subTest(what):
                plan = self.plan("_plan_meet", SID, None, "plan the offsite", day=day)
                self.assertEqual((set(plan.changes), plan.created), ({page}, {page}))
                self.assertIn("status: planned", plan.changes[page])
                self.assertIn("- [ ] plan the offsite", plan.changes[page])
                self.assertEqual(len(plan.notes), 1)

    def test_a_topic_goes_to_the_earliest_planned_page_and_is_found_by_its_id(self):
        self.check(self.plan("_plan_meet", SID, "2026-12-14", None))
        plan = self.plan("_plan_meet", SID, None, "  ask   about\tthe plan ")
        self.assertEqual((set(plan.changes), plan.created), ({PLANNED}, set()))
        (note,) = plan.notes
        topic_id = note.split(" ", 1)[1]
        # the id `tick` takes: path first, then the origin date and the text's hash
        digest = hashlib.sha1(b"ask about the plan").hexdigest()[:6]
        self.assertEqual(topic_id, f"{PLANNED}#2026-12-14#{digest}")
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

    def test_plan_refusals_name_their_code(self):
        self.check(self.plan("_plan_meet", SID, "2026-12-14", "same"))
        self.series("n-0000b2", title="Group sync", cadence="")
        # (behaviour, args, day, code, what the message says)
        for what, args, day, code, says in (
                ("an unknown page", ("_plan_set", "no-such-page", "next", "x"), None,
                 "not_found", "no page matching"),
                ("a held meeting", ("_plan_meet", SID, "2026-12-02"), None, "done_page", None),
                ("a topic on a past date with no page", ("_plan_meet", SID, "2026-12-05", "late"),
                 "2026-12-09", "invalid", "before today"),
                ("a series without a cadence needs a date for a topic",
                 ("_plan_meet", "n-0000b2", None, "x"), None, "invalid", "--date"),
                ("a duplicate topic", ("_plan_meet", SID, "2026-12-14", "same"), None,
                 "invalid", "already a topic"),
                ("an empty topic", ("_plan_meet", SID, "2026-12-14", "   "), None, "invalid",
                 "empty"),
                ("a topic with the carry arrow",
                 ("_plan_meet", SID, "2026-12-14", "↩ 2026-12-01#abcdef — x"), None, "invalid",
                 "carry arrow"),
                ("a struck topic", ("_plan_meet", SID, "2026-12-14", "~~gone~~"), None,
                 "invalid", "struck"),
                ("a topic with a comment", ("_plan_meet", SID, "2026-12-14", "x <!-- y"), None,
                 "invalid", "comment")):
            with self.subTest(what):
                e = self.refusal(*args, day=day)
                self.assertEqual(e.refusal, code)
                if says:
                    self.assertIn(says, e.message)

    # -- tick --------------------------------------------------------------

    def test_tick_flips_the_box(self):
        with self.subTest("a milestone, by its id: ticked, the page stamped, again a no-op"):
            page = self.call("parse_page", self.store / PROJECT_X)
            date, text = next((d, t) for d, t in self.call("_dated_milestones", page))
            ident = self.call("_milestone_id", PROJECT_X, date, text)
            plan = self.plan("_plan_tick", ident)
            self.assertEqual(set(plan.changes), {PROJECT_X})
            self.check(plan)
            body = self.read(PROJECT_X)
            self.assertIn(f"- [x] {date} — {text}", body)
            self.assertIn(f"updated: {DAY}", body)
            self.assertEqual(self.plan("_plan_tick", ident).changes, {})
        with self.subTest("a topic, by the meeting page and its id"):
            body = self.call("parse_page", self.store / MEETING).body
            topic = next(t for t in self.call("_topics_of", body, "2026-12-02") if not t.ticked)
            plan = self.plan("_plan_tick", f"{MEETING}#{topic.id}")
            self.assertEqual(set(plan.changes), {MEETING})
            self.check(plan)
            self.assertIn(f"- [x] {topic.text}", self.read(MEETING))

    def test_tick_refusals(self):
        self.put(MEETING, self.read(MEETING).replace("- [x] covered", "- [ ] ~~dropped~~"))
        body = self.call("parse_page", self.store / MEETING).body
        struck = next(t for t in self.call("_topics_of", body, "2026-12-02") if t.struck)
        for ident, code, says in (
                ("projects/project-x.md", "invalid", "not an item id"),
                ("projects/project-x.md#m-2026-12-15-00000000", "not_found", "no milestone"),
                (f"{MEETING}#2026-12-02#ffffff", "not_found", "no topic"),
                ("no-such-page#m-2026-12-15-00000000", "not_found", None),
                (f"{MEETING}#{struck.id}", None, "struck")):
            with self.subTest(ident):
                e = self.refusal("_plan_tick", ident)
                if code:
                    self.assertEqual(e.refusal, code)
                if says:
                    self.assertIn(says, e.message)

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
        for argv in ((SID, "--prep"), (SID, "--list"), ("--series",)):
            with self.subTest(argv):
                r = self.b("meet", *argv, "--topic", "x")
                self.assertEqual(r.returncode, 1, r.stderr)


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

    def test_argv_do_refuses_names_its_code(self):
        # (argv, code, the message when it is asserted whole)
        for argv, code, message in (
                (["mv", "a", "b"], "invalid", None), (["capture", "x"], "invalid", None),
                (["commit"], "invalid", None), ([], "invalid", None),
                (["perf", "--write"], "invalid", None),
                (["set", "project-x", "next"], "invalid", None), (["tick"], "invalid", None),
                (["meet", SID, "--prep"], "invalid", None), (["meet", SID, "--list"], "invalid", None),
                (["meet", "--series"], "invalid", None), (["meet", SID, "--json"], "invalid", None),
                (["meet", "--date", "2026-12-14"], "invalid", None),
                (["set", "project-x", "status", "nonsense"], "invalid", None),
                # a die in a plan carries its code and its message, and makes no noise
                (["set", "no-such-page", "next", "x"], "not_found",
                 "no page matching 'no-such-page'")):
            with self.subTest(argv):
                r = self.refused(*argv)
                self.assertEqual(r.code, code)
                if message:
                    self.assertEqual(r.message, message)

    def test_each_verb_is_planned_by_its_writer(self):
        page = self.call("parse_page", self.store / PROJECT_X)
        date, text = next((d, t) for d, t in self.call("_dated_milestones", page))
        milestone = self.call("_milestone_id", PROJECT_X, date, text)
        for argv, changes in ((["set", "project-x", "status", "planned"], {PROJECT_X}),
                              (["unset", "project-x", "next"], {PROJECT_X}),
                              (["done", "project-y"], {PROJECT_Y}),
                              (["tick", milestone], {PROJECT_X}),
                              (["meet", SID, "--date", "2026-12-14"], {PLANNED})):
            with self.subTest(argv):
                plan = self.call("_plan_for", argv)
                self.assertEqual((plan.verb, set(plan.changes)), (argv[0], changes))

    def test_a_value_or_a_topic_may_start_with_a_dash(self):
        plan = self.call("_plan_for", ["set", "project-x", "next", "-1 day: ring them"])
        self.assertIn("-1 day: ring them", plan.changes[PROJECT_X])
        for topic in ("-urgent", "--draft", "-1 on headcount"):
            with self.subTest(topic):
                ns = self.call("_parse_verb", ["meet", SID, "--topic", topic])
                self.assertEqual(ns.topic, topic)
        ns = self.call("_parse_verb", ["meet", SID, "--topic", "-x", "--date", "2026-12-14"])
        self.assertEqual((ns.topic, ns.date), ("-x", "2026-12-14"))

    def test_a_meet_plan_names_the_pages_it_read_and_the_topic_id(self):
        plan = self.call("_plan_for", ["meet", SID, "--date", "2026-12-14"])
        self.assertEqual(plan.reads, [f"resources/{SID}.md", MEETING], "for the dirty check")
        self.assertNotIn(MEETING, plan.changes)
        plan = self.call("_plan_for", ["meet", SID, "--topic", "plan the offsite"])
        (note,) = plan.notes
        self.assertEqual(plan.ids, {"topic": note.split(" ", 1)[1]})


if __name__ == "__main__":
    unittest.main()

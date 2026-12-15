"""The activity clock's pure parts (design M6) and per-attention quiet (per kind),
fast tier: no git. What counts as a substantive change to a page (a body line
outside generated regions, or the `status:` line; never other frontmatter, a link
rewrite or whitespace), the log lines a commit adds and the pages they name, the
clock's own rename pairing, the per-kind quiet rules on a given set of activity
dates, `q --stale` on activity, and `index.md` independent of the date. The
history itself (author dates, commits, the cache) is in test_slow_activity."""

from __future__ import annotations

import json
import unittest

from fixture import budget, load_brain
from workload import WorkloadCase, fm

B = load_brain()

PAGE = ("---\ntitle: X\nkind: project\nstatus: active\nverified: 2026-11-01\n"
        "next: call\n---\n\n# X\n\nSome body text about [[other]].\n\n## Notes\n\n- a note\n")


def edit(text, old, new):
    assert old in text, old
    return text.replace(old, new, 1)


class Clock(unittest.TestCase):
    def test_what_is_substantive(self):
        gen = PAGE + f"\n{B.GEN_BEGIN}\n- one\n{B.GEN_END}\n"
        broken = "---\ntitle: X\nstatus: active\nverified: 2026-11-01\n\nbody\n"
        # (name, old, new, substantive?)
        cases = [
            ("an added body line", PAGE, PAGE + "- another note\n", True),
            ("an edited body line", PAGE, edit(PAGE, "a note", "a changed note"), True),
            ("the status line", PAGE, edit(PAGE, "status: active", "status: blocked"), True),
            ("an added page", None, PAGE, True),
            ("a page without a closing marker is all body", broken,
             broken.replace("2026-11-01", "2026-12-01"), True),
            ("a real edit on a line with a rewritten link", PAGE,
             edit(PAGE, "Some body text about [[other]]", "Other text about [[other2]]"), True),
            *((f"frontmatter: {new!r}", PAGE, edit(PAGE, old, new), False) for old, new in (
                ("verified: 2026-11-01", "verified: 2026-12-01"),
                ("next: call", "next: write"),
                ("next: call", "next: call\ndue: 2027-01-01"),
                ("next: call", "next: call\nprogress: half\nupdated: 2026-12-02"),
                ("next: call", "next: call\nattention: focus\ntags: [x]"))),
            *((f"a link rewrite to {new}", PAGE, edit(PAGE, "[[other]]", new), False)
              for new in ("[[projects/other2]]", "[[other2|Other]]", "[[other#h]]")),
            ("whitespace in a line", PAGE, edit(PAGE, "- a note", "-   a note   "), False),
            ("trailing blank lines", PAGE, PAGE + "\n\n\n", False),
            ("blank lines after a heading", PAGE, edit(PAGE, "## Notes\n", "## Notes\n\n\n"),
             False),
            ("CRLF", PAGE, PAGE.replace("\n", "\r\n"), False),
            ("a generated region", gen, gen.replace("- one", "- one\n- two"), False),
        ]
        for name, old, new, want in cases:
            with self.subTest(name):
                self.assertEqual(B._substantive(old, new), want)
        with self.subTest("the substance of no page, and of one without a closing marker"):
            self.assertEqual(B._substance(None), (None, ()))
            self.assertEqual(B._substance(broken)[0], None)

    def test_the_lines_a_commit_adds_to_the_log(self):
        log = "# Log\n\n- 2026-12-01 — earlier [[a]]\n"
        old_log = "# Log\n\n- 2026-12-05 — new [[b]]\n- 2026-12-01 — earlier [[a]]\n"
        new_log = "# Log\n\n- 2026-12-05 — new [[b]]\n"
        archive = "# Log archive 2026\n\n- 2026-12-01 — earlier [[a]]\n"
        cases = [
            ("an added line", [(log, "# Log\n\n- 2026-12-05 — called about [[b]]\n"
                                     "- 2026-12-01 — earlier [[a]]\n")],
             ["- 2026-12-05 — called about [[b]]"]),
            ("a new file", [(None, log)], ["# Log", "- 2026-12-01 — earlier [[a]]"]),
            ("a whitespace reflow adds nothing",
             [(log, log.replace("earlier [[a]]", "earlier  [[a]] "))], []),
            ("a line moved between log files adds nothing",
             [(old_log, new_log), (None, archive)], ["# Log archive 2026"]),
            ("out of a deleted file, with a new line beside the move",
             [(archive, None), (None, archive + "- 2026-12-06 — more [[a]]\n")],
             ["- 2026-12-06 — more [[a]]"]),
        ]
        for name, changes, want in cases:
            with self.subTest(name):
                self.assertEqual(B._log_net(changes), want)
        self.assertEqual(B._log_added(log, log + "- x\n"), ["- x"])

    def test_the_pages_a_log_line_names(self):
        pages = {"projects/px.md", "projects/py.md", "areas/px.md", "goals/g1.md"}
        line = "- x — [[py|the label]] and [[g1#Milestones]] and [[projects/px]] and [[nope]]"
        self.assertEqual(B._log_targets(line, pages),
                         {"projects/py.md", "goals/g1.md", "projects/px.md"})
        # a bare stem two pages share is ambiguous, as the linter says: nothing
        self.assertEqual(B._log_targets("[[px]]", pages), set())

    def test_mechanical_commits(self):
        # The trailer must say exactly `true`: anything else is a person's commit,
        # and reading it as mechanical would hide activity (fail open).
        for subject, trailers, want in (
                ("store: 1 file", "true", True), ("store: 1 file", "True", True),
                ("store: 1 file", " true ", True), ("store: 1 file", "false,true", True),
                ("store: 1 file", "false", False), ("store: 1 file", "untrue", False),
                ("store: 1 file", "not true", False), ("store: 1 file", "", False),
                ("brain sync: mechanical refresh", "", True),
                ("store: brain sync: notes", "", False)):
            with self.subTest(subject=subject, trailers=trailers):
                self.assertEqual(B._is_mechanical(subject, trailers), want)

    def test_rename_pairing(self):
        lines = "\n".join(f"line {i}" for i in range(10)) + "\n"
        base = "\n".join(f"l{i}" for i in range(10)) + "\n"
        a, b, c = "a" * 40, "b" * 40, "c" * 40
        one, two, three = "1" * 40, "2" * 40, "3" * 40
        # (name, deleted, added, texts, pairs)
        cases = [
            ("equal blob ids pair first",
             [("projects/a.md", one), ("projects/b.md", two)],
             [("archive/b.md", two), ("archive/a.md", one)], {},
             [("projects/a.md", "archive/a.md"), ("projects/b.md", "archive/b.md")]),
            ("a rename with edits pairs by ratio", [("projects/px.md", a)],
             [("projects/py.md", b), ("projects/pz.md", c)],
             {a: lines, b: lines + "one more\n",
              c: "\n".join(f"other {i}" for i in range(10)) + "\n"},
             [("projects/px.md", "projects/py.md")]),
            ("below half is no rename", [("projects/a.md", a)], [("projects/b.md", b)],
             {a: "a\nb\nc\nd\n", b: "w\nx\ny\nz\n"}, []),
            ("greedy, the highest ratio first", [("projects/old.md", one)],
             [("projects/far.md", three), ("projects/near.md", two)],
             {one: base, two: base + "x\n", three: base + "x\ny\nz\n"},
             [("projects/old.md", "projects/near.md")]),
            ("equal ratios: the first by path", [("projects/old.md", one)],
             [("projects/far.md", three), ("projects/near.md", two)],
             {one: base, two: base + "x\n", three: base + "y\n"},
             [("projects/old.md", "projects/far.md")]),
        ]
        for name, dels, adds, texts, want in cases:
            with self.subTest(name):
                self.assertEqual(sorted(B._pair_renames(dels, adds, texts)), sorted(want))


class Clockless(WorkloadCase):
    """No git: the clock is degraded and every page's activity is its `created`."""

    def test_degraded_without_git_uses_created_only(self):
        self.put("projects/p1.md", fm("P1", created="2026-10-01", updated="2026-12-08",
                                      verified="2026-12-08"))
        doc = self.day_json()
        self.assertEqual(doc["sources"]["clock"],
                         {"state": "degraded", "kind": "activity", "detail": "not a git repository"})
        (item,) = doc["sections"]["quiet"]
        self.assertEqual(item["quiet_days"], 69)          # verified/updated no longer count
        self.assertIn("clock", [t["key"] for t in doc["tokens"]])
        with self.subTest("the balance needs the clock: the empty shape"):
            self.assertEqual(doc["summary"]["balance"],
                             {"deep_on": [], "others_quiet": 0, "owed_alert": 0, "line": None})


class PerKind(WorkloadCase):
    """The quiet rules per kind, on activity dates the test gives."""

    def dated(self, *args, dates=None):
        def setup(b):
            def activity(pages, cfg, as_of, **kw):
                got = {b.rel(p.path): (str(p.fields["created"]), "created") for p in pages
                       if p.fields.get("created")}
                got.update({k: (v, "test") for k, v in (dates or {}).items()})
                return b.Activity("ok", None, got)
            b._activity = activity
        code, out, err = self.inproc(*args, setup=setup)
        self.assertEqual(code, 0, err)
        return json.loads(out) if "--json" in args else out

    @budget(0.6, "two in-process `day --json` runs over a store of seventeen pages")
    def test_the_quiet_rules_per_kind(self):
        old = "2026-09-01"
        child = {"created": old, "extra": "quiet_days: 0\n"}
        # an area aggregates its descendants: a grandchild moved yesterday, or not
        self.put("areas/a1.md", fm("A1", "area", created=old))
        self.put("goals/g1.md", fm("G1", "goal", created=old, parent='"[[a1]]"'))
        self.put("projects/c1.md", fm("C1", parent='"[[g1]]"', **child))
        self.put("areas/a2.md", fm("A2", "area", created=old))
        self.put("goals/g2.md", fm("G2", "goal", created=old, parent='"[[a2]]"'))
        self.put("projects/c2.md", fm("C2", parent='"[[g2]]"', **child))
        # a goal is never quiet and stalls only with every live child, or its own activity
        self.put("goals/g3.md", fm("G3", "goal", created=old, attention="focus"))
        self.put("projects/c3.md", fm("C3", parent='"[[g3]]"', **child))
        self.put("goals/g4.md", fm("G4", "goal", created=old))
        self.put("projects/c4.md", fm("C4", parent='"[[g4]]"', **child))
        self.put("goals/g5.md", fm("G5", "goal", created=old))
        self.put("projects/c5.md", fm("C5", parent='"[[g5]]"', **child))
        # blocked, planned and idea work; activity beats the stamps
        self.put("projects/b1.md", fm("B1", status="blocked", created=old))
        self.put("projects/p1.md", fm("P1", status="planned", created="2026-01-01"))
        self.put("projects/i1.md", fm("I1", status="idea", created="2026-01-01"))
        self.put("projects/s1.md", fm("S1", created=old, updated="2026-12-09",
                                      verified="2026-12-09"))
        dates = {"projects/c1.md": "2026-12-08", "projects/c2.md": "2026-10-01",
                 "projects/c3.md": "2026-12-08", "projects/c4.md": "2026-10-01",
                 "projects/c5.md": "2026-10-01", "goals/g5.md": "2026-12-01",
                 "projects/s1.md": "2026-10-01"}
        q = {i["id"]: i for i in self.dated("day", "--json", dates=dates)["sections"]["quiet"]}
        with self.subTest("an area with a grandchild that moved yesterday is not quiet"):
            self.assertNotIn("areas/a1.md", q)
        with self.subTest("an area whose descendants are all quiet is quiet"):
            self.assertEqual(q["areas/a2.md"]["quiet_days"], 69)
        with self.subTest("a goal with a live child is not quiet"):
            self.assertNotIn("goals/g3.md", q)
            self.assertNotIn("goals/g1.md", q)
        with self.subTest("a goal stalls with every live child"):
            self.assertEqual(q["goals/g4.md"]["flags"].count("stalled"), 1)
            self.assertNotIn("over_threshold", q["goals/g4.md"]["flags"])
            self.assertIn("stalled", q["goals/g2.md"]["flags"])
        with self.subTest("the goal's own activity clears the stall"):
            self.assertNotIn("goals/g5.md", q)
        with self.subTest("blocked work is not quiet by default; planned and idea never"):
            for page in ("projects/b1.md", "projects/p1.md", "projects/i1.md"):
                self.assertNotIn(page, q)
        with self.subTest("activity beats the stamps"):
            self.assertEqual(q["projects/s1.md"]["quiet_days"], 69)
        with self.subTest("blocked work is quiet with quiet.blocked"):
            self.config("[quiet]\nblocked = 30\n")
            q = {i["id"]: i for i in self.dated("day", "--json", dates=dates)["sections"]["quiet"]}
            self.assertEqual(q["projects/b1.md"]["quiet_threshold"], 30)
            self.assertNotIn("projects/p1.md", q)

    @budget(0.4, "three in-process runs: two `q --stale` and a `review`")
    def test_q_stale_and_review_read_activity(self):
        self.put("projects/p1.md", fm("P1", created="2026-09-01", extra="quiet_days: 0\n"))
        self.put("projects/p2.md", fm("P2", created="2026-09-01", updated="2026-12-09"))
        dates = {"projects/p1.md": "2026-11-29", "projects/p2.md": "2026-12-08"}
        with self.subTest("q --stale, its flag beating quiet_days: 0"):
            out = self.dated("q", "--stale", "5", "--json", dates=dates)
            self.assertEqual([p["ref"] for p in out], ["p1"])
            self.assertEqual(self.dated("q", "--stale", "30", "--json", dates=dates), [])
        with self.subTest("review shows the quiet days from activity"):
            out = self.dated("review", dates={"projects/p2.md": "2026-10-01"})
            self.assertIn("quiet 69d", out)
            self.assertIn("Gone quiet (1)", out)


class IndexHasNoDate(WorkloadCase):
    def test_index_md_is_the_same_at_two_dates(self):
        self.put("projects/p1.md", fm("P1", created="2026-01-01"))
        self.ok("reindex", extra={"BRAIN_TODAY": "2026-12-09"})
        first = self.read("index.md")
        self.assertNotIn("⚠", first)
        self.ok("reindex", extra={"BRAIN_TODAY": "2027-06-01"})
        self.assertEqual(self.read("index.md"), first)
        self.assertEqual(self.b("reindex", "--check", extra={"BRAIN_TODAY": "2030-01-01"})
                         .returncode, 0)


if __name__ == "__main__":
    unittest.main()

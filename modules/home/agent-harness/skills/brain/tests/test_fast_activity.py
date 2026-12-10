"""The activity clock's pure parts (design M6) and per-attention quiet (per kind),
fast tier: no git. What counts as a substantive change to a page (a body line
outside generated regions, or the `status:` line; never other frontmatter, a link
rewrite or whitespace), the log lines a commit adds and the pages they name, the
clock's own rename pairing, the per-kind quiet rules on a given set of activity
dates, `q --stale` on activity, and `index.md` independent of the date. The
history itself (author dates, commits, the cache) is in test_slow_activity."""

from __future__ import annotations

import unittest

from fixture import load_brain
from workload import WorkloadCase, fm

B = load_brain()

PAGE = ("---\ntitle: X\nkind: project\nstatus: active\nverified: 2026-11-01\n"
        "next: call\n---\n\n# X\n\nSome body text about [[other]].\n\n## Notes\n\n- a note\n")


def edit(text, old, new):
    assert old in text, old
    return text.replace(old, new, 1)


class Substance(unittest.TestCase):
    def test_a_body_line_counts(self):
        self.assertTrue(B._substantive(PAGE, PAGE + "- another note\n"))
        self.assertTrue(B._substantive(PAGE, edit(PAGE, "a note", "a changed note")))

    def test_the_status_line_counts(self):
        self.assertTrue(B._substantive(PAGE, edit(PAGE, "status: active", "status: blocked")))

    def test_other_frontmatter_does_not(self):
        for old, new in (("verified: 2026-11-01", "verified: 2026-12-01"),
                         ("next: call", "next: write"),
                         ("next: call", "next: call\ndue: 2027-01-01"),
                         ("next: call", "next: call\nprogress: half\nupdated: 2026-12-02"),
                         ("next: call", "next: call\nattention: focus\ntags: [x]")):
            self.assertFalse(B._substantive(PAGE, edit(PAGE, old, new)), new)

    def test_a_link_rewrite_does_not(self):
        for new in ("[[projects/other2]]", "[[other2|Other]]", "[[other#h]]"):
            self.assertFalse(B._substantive(PAGE, edit(PAGE, "[[other]]", new)), new)
        # a real edit on the same line still counts
        self.assertTrue(B._substantive(PAGE, edit(PAGE, "Some body text about [[other]]",
                                                  "Other text about [[other2]]")))

    def test_whitespace_does_not(self):
        self.assertFalse(B._substantive(PAGE, edit(PAGE, "- a note", "-   a note   ")))
        self.assertFalse(B._substantive(PAGE, PAGE + "\n\n\n"))
        self.assertFalse(B._substantive(PAGE, edit(PAGE, "## Notes\n", "## Notes\n\n\n")))

    def test_crlf_does_not(self):
        self.assertFalse(B._substantive(PAGE, PAGE.replace("\n", "\r\n")))

    def test_a_generated_region_does_not(self):
        gen = f"\n{B.GEN_BEGIN}\n- one\n{B.GEN_END}\n"
        base = PAGE + gen
        self.assertFalse(B._substantive(base, base.replace("- one", "- one\n- two")))

    def test_a_page_without_a_closing_marker_is_all_body(self):
        broken = "---\ntitle: X\nstatus: active\nverified: 2026-11-01\n\nbody\n"
        self.assertTrue(B._substantive(broken, broken.replace("2026-11-01", "2026-12-01")))
        self.assertEqual(B._substance(broken)[0], None)

    def test_an_added_page_counts_and_a_removed_one_has_nothing(self):
        self.assertTrue(B._substantive(None, PAGE))
        self.assertEqual(B._substance(None), (None, ()))


class LogLines(unittest.TestCase):
    LOG = "# Log\n\n- 2026-12-01 — earlier [[a]]\n"

    def test_added_lines(self):
        new = "# Log\n\n- 2026-12-05 — called about [[b]]\n- 2026-12-01 — earlier [[a]]\n"
        self.assertEqual(B._log_added(self.LOG, new), ["- 2026-12-05 — called about [[b]]"])
        self.assertEqual(B._log_added(None, self.LOG), ["# Log", "- 2026-12-01 — earlier [[a]]"])

    def test_a_whitespace_reflow_adds_nothing(self):
        self.assertEqual(B._log_added(self.LOG, self.LOG.replace("earlier [[a]]", "earlier  [[a]] ")),
                         [])

    def test_a_line_moved_between_log_files_adds_nothing(self):
        old_log = "# Log\n\n- 2026-12-05 — new [[b]]\n- 2026-12-01 — earlier [[a]]\n"
        new_log = "# Log\n\n- 2026-12-05 — new [[b]]\n"
        archive = "# Log archive 2026\n\n- 2026-12-01 — earlier [[a]]\n"
        self.assertEqual(B._log_net([(old_log, new_log), (None, archive)]),
                         ["# Log archive 2026"])
        # and out of a deleted file, with a genuinely new line beside the move
        self.assertEqual(B._log_net([(archive, None),
                                     (None, archive + "- 2026-12-06 — more [[a]]\n")]),
                         ["- 2026-12-06 — more [[a]]"])

    def test_link_forms_resolve(self):
        pages = {"projects/px.md", "projects/py.md", "areas/px.md", "goals/g1.md"}
        line = "- x — [[py|the label]] and [[g1#Milestones]] and [[projects/px]] and [[nope]]"
        self.assertEqual(B._log_targets(line, pages),
                         {"projects/py.md", "goals/g1.md", "projects/px.md"})
        # a bare stem two pages share is ambiguous, as the linter says: nothing
        self.assertEqual(B._log_targets("[[px]]", pages), set())


class Mechanical(unittest.TestCase):
    # The trailer must say exactly `true`: anything else is a person's commit,
    # and reading it as mechanical would hide activity (fail open).
    def test_the_trailer_value_must_be_true(self):
        for trailers, want in (("true", True), ("True", True), (" true ", True),
                               ("false,true", True), ("false", False), ("untrue", False),
                               ("not true", False), ("", False)):
            self.assertEqual(B._is_mechanical("store: 1 file", trailers), want, trailers)

    def test_a_sync_subject_is_mechanical(self):
        self.assertTrue(B._is_mechanical("brain sync: mechanical refresh", ""))
        self.assertFalse(B._is_mechanical("store: brain sync: notes", ""))


class Pairing(unittest.TestCase):
    def test_equal_blob_ids_pair_first(self):
        dels = [("projects/a.md", "1" * 40), ("projects/b.md", "2" * 40)]
        adds = [("archive/b.md", "2" * 40), ("archive/a.md", "1" * 40)]
        self.assertEqual(sorted(B._pair_renames(dels, adds, {})),
                         [("projects/a.md", "archive/a.md"), ("projects/b.md", "archive/b.md")])

    def test_a_rename_with_edits_pairs_by_ratio(self):
        old = "\n".join(f"line {i}" for i in range(10)) + "\n"
        new = old + "one more\n"
        other = "\n".join(f"other {i}" for i in range(10)) + "\n"
        texts = {"a" * 40: old, "b" * 40: new, "c" * 40: other}
        dels = [("projects/px.md", "a" * 40)]
        adds = [("projects/py.md", "b" * 40), ("projects/pz.md", "c" * 40)]
        self.assertEqual(B._pair_renames(dels, adds, texts), [("projects/px.md", "projects/py.md")])

    def test_below_half_is_no_rename(self):
        texts = {"a" * 40: "a\nb\nc\nd\n", "b" * 40: "w\nx\ny\nz\n"}
        self.assertEqual(B._pair_renames([("projects/a.md", "a" * 40)],
                                         [("projects/b.md", "b" * 40)], texts), [])

    def test_greedy_highest_ratio_then_path(self):
        base = "\n".join(f"l{i}" for i in range(10)) + "\n"
        texts = {"1" * 40: base, "2" * 40: base + "x\n", "3" * 40: base + "x\ny\nz\n"}
        dels = [("projects/old.md", "1" * 40)]
        adds = [("projects/far.md", "3" * 40), ("projects/near.md", "2" * 40)]
        self.assertEqual(B._pair_renames(dels, adds, texts),
                         [("projects/old.md", "projects/near.md")])
        # equal ratios: the first by path wins
        texts["3" * 40] = base + "y\n"
        self.assertEqual(B._pair_renames(dels, adds, texts),
                         [("projects/old.md", "projects/far.md")])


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
        import json
        return json.loads(out) if "--json" in args else out

    def quiet_ids(self, dates=None):
        doc = self.dated("day", "--json", dates=dates)
        return {i["id"]: i for i in doc["sections"]["quiet"]}

    def test_an_area_aggregates_its_descendants(self):
        self.put("areas/a1.md", fm("A1", "area", created="2026-09-01"))
        self.put("goals/g1.md", fm("G1", "goal", created="2026-09-01", parent='"[[a1]]"'))
        self.put("projects/c1.md", fm("C1", created="2026-09-01", parent='"[[g1]]"',
                                      extra="quiet_days: 0\n"))
        q = self.quiet_ids({"projects/c1.md": "2026-12-08"})
        self.assertNotIn("areas/a1.md", q)                  # a grandchild moved yesterday
        q = self.quiet_ids({"projects/c1.md": "2026-10-01"})
        self.assertEqual(q["areas/a1.md"]["quiet_days"], 69)

    def test_a_goal_is_never_quiet_and_stalls_only_with_every_live_child(self):
        self.put("goals/g1.md", fm("G1", "goal", created="2026-09-01", attention="focus"))
        self.put("projects/c1.md", fm("C1", created="2026-09-01", parent='"[[g1]]"',
                                      extra="quiet_days: 0\n"))
        q = self.quiet_ids({"projects/c1.md": "2026-12-08"})
        self.assertNotIn("goals/g1.md", q)
        q = self.quiet_ids({"projects/c1.md": "2026-10-01"})
        self.assertEqual(q["goals/g1.md"]["flags"].count("stalled"), 1)
        self.assertNotIn("over_threshold", q["goals/g1.md"]["flags"])
        # the goal's own activity clears the stall as well
        q = self.quiet_ids({"projects/c1.md": "2026-10-01", "goals/g1.md": "2026-12-01"})
        self.assertNotIn("goals/g1.md", q)

    def test_blocked_work_is_quiet_only_with_quiet_blocked(self):
        self.put("projects/b1.md", fm("B1", status="blocked", created="2026-09-01"))
        self.assertNotIn("projects/b1.md", self.quiet_ids())
        self.config("[quiet]\nblocked = 30\n")
        self.assertEqual(self.quiet_ids()["projects/b1.md"]["quiet_threshold"], 30)

    def test_planned_and_idea_are_never_quiet(self):
        self.put("projects/p1.md", fm("P1", status="planned", created="2026-01-01"))
        self.put("projects/i1.md", fm("I1", status="idea", created="2026-01-01"))
        self.assertEqual(self.quiet_ids(), {})

    def test_activity_beats_stamps(self):
        self.put("projects/p1.md", fm("P1", created="2026-09-01", updated="2026-12-09",
                                      verified="2026-12-09"))
        q = self.quiet_ids({"projects/p1.md": "2026-10-01"})
        self.assertEqual(q["projects/p1.md"]["quiet_days"], 69)

    def test_q_stale_reads_activity_and_its_flag_overrides(self):
        self.put("projects/p1.md", fm("P1", created="2026-09-01", extra="quiet_days: 0\n"))
        self.put("projects/p2.md", fm("P2", created="2026-09-01", updated="2026-12-09"))
        dates = {"projects/p1.md": "2026-11-29", "projects/p2.md": "2026-12-08"}
        out = self.dated("q", "--stale", "5", "--json", dates=dates)
        self.assertEqual([p["ref"] for p in out], ["p1"])       # the flag beats quiet_days: 0
        out = self.dated("q", "--stale", "30", "--json", dates=dates)
        self.assertEqual(out, [])

    def test_review_shows_quiet_days_from_activity(self):
        self.put("projects/p1.md", fm("P1", created="2026-09-01", updated="2026-12-09"))
        out = self.dated("review", dates={"projects/p1.md": "2026-10-01"})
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

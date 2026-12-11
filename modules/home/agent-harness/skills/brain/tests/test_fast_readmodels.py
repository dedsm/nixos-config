"""Fast tier: the read models of the brain space (design v21 §1.6–1.11): `pages`
and its filters, `links --to`, the meeting reads, the review and evidence reads,
`inbox`, and their parity with the commands that already compute the same
thing (`q`, `links --to`, `day`, `meet --prep`, `perf --json`, `inbox` lines)."""

from __future__ import annotations

import json
import unittest

from workload import SEED_SERIES, WorkloadCase, fm, task

OWED = '[tasks]\nowed_tag = "owed"\nwaiting_tag = "waiting"\n'
SID = SEED_SERIES


class Reads(WorkloadCase):
    def j(self, *args, extra=None, setup=None, code=0):
        got, out, err = self.inproc(*args, "--json", extra=extra, setup=setup)
        self.assertEqual(got, code, err)
        return json.loads(out) if code == 0 else err

    def text(self, *args, extra=None):
        code, out, err = self.inproc(*args, extra=extra)
        self.assertEqual(code, 0, err)
        return out


class Pages(Reads):
    def setUp(self):
        super().setUp()
        self.seed("full")

    def test_order_is_group_then_path_and_every_key_is_present(self):
        doc = self.j("pages")
        self.assertEqual(doc["filter"], None)
        order = [(doc["groups"].index(p["group"]), p["path"]) for p in doc["pages"]]
        self.assertEqual(order, sorted(order))
        self.assertEqual(doc["pages"][0]["path"], "areas/example-area.md")
        keys = {"path", "stem", "group", "title", "kind", "status", "attention", "parent", "tags",
                "with", "subject", "summary", "next", "due", "days_until", "sensitive",
                "activity", "quiet", "children", "dirty"}
        for p in doc["pages"]:
            self.assertEqual(set(p), keys, p["path"])

    def test_a_page_entry(self):
        px = next(p for p in self.j("pages")["pages"] if p["stem"] == "project-x")
        self.assertEqual(px["parent"], {"path": "goals/example-goal.md", "stem": "example-goal",
                                        "title": "Example goal", "sensitive": False})
        self.assertEqual((px["due"], px["days_until"], px["attention"], px["next"]),
                         ("2026-12-20", 11, "focus", "draft the plan"))
        self.assertEqual(px["activity"], {"date": "2026-12-01", "days": 8, "evidence": "created"})
        self.assertEqual(px["quiet"], {"days": 8, "threshold": px["quiet"]["threshold"],
                                       "over": False})
        self.assertIsInstance(px["quiet"]["threshold"], int)
        goal = next(p for p in self.j("pages")["pages"] if p["stem"] == "example-goal")
        self.assertEqual(goal["children"], 1)
        self.assertIsNone(goal["quiet"]["threshold"])
        book = next(p for p in self.j("pages")["pages"] if p["stem"] == "example-book")
        self.assertEqual((book["quiet"], book["due"], book["days_until"]), (None, None, None))
        self.assertEqual(book["tags"], ["book"])

    def test_people_and_sensitive_pages(self):
        pages = {p["stem"]: p for p in self.j("pages")["pages"]}
        self.assertTrue(pages[SID]["sensitive"])
        self.assertEqual([w["stem"] for w in pages[SID]["with"]], ["pat-doe"])
        self.assertFalse(pages["pat-doe"]["sensitive"])
        self.assertEqual(pages["review-example"]["subject"], None)

    def test_filters_are_echoed_and_select_like_q(self):
        doc = self.j("pages", "--tag", "person")
        self.assertEqual(doc["filter"], {"kind": None, "tag": "person", "under": None})
        self.assertEqual([p["stem"] for p in doc["pages"]], ["pat-doe", "sam-roe"])
        kinds = self.j("pages", "--kind", "project")["pages"]
        self.assertEqual([p["stem"] for p in kinds], ["project-x", "project-y"])
        under = self.j("pages", "--under", "example-area")
        self.assertEqual(under["filter"]["under"], "example-area")
        self.assertEqual([p["stem"] for p in under["pages"]], ["example-goal", "project-x"])

    def test_parity_with_q(self):
        got = {p["stem"]: p for p in self.j("pages")["pages"]}
        code, out, _ = self.inproc("q", "--json")
        self.assertEqual(code, 0)
        rows = json.loads(out)
        self.assertEqual(set(got), {r["slug"] for r in rows})
        for r in rows:
            p = got[r["slug"]]
            for mine, theirs in (("title", "title"), ("kind", "kind"), ("status", "status"),
                                 ("attention", "attention"), ("next", "next"), ("due", "due"),
                                 ("summary", "summary")):
                self.assertEqual(p[mine], r[theirs], (r["slug"], mine))
        code, out, _ = self.inproc("q", "--tag", "person", "--json")
        self.assertEqual({r["slug"] for r in json.loads(out)},
                         {p["stem"] for p in self.j("pages", "--tag", "person")["pages"]})

    def test_a_ciphertext_page_is_listed_unreadable(self):
        def locked_file(b):
            real = b._read_store

            def read(path, *a, **k):
                if str(path).endswith("sam-roe.md"):
                    raise b.StoreLocked(path)
                return real(path, *a, **k)
            b._read_store = read
        doc = self.j("pages", setup=locked_file)
        sam = next(p for p in doc["pages"] if p["stem"] == "sam-roe")
        self.assertIsNone(sam["title"])
        self.assertEqual(sam["unreadable"], "ciphertext: brain encrypt --unlock")
        self.assertNotIn("unreadable", next(p for p in doc["pages"] if p["stem"] == "pat-doe"))

    def test_dirty_is_null_when_git_cannot_say_never_false(self):
        def no_git(b):
            b._git_store = lambda *a, **k: b.RunResult("unavailable", "", "git failed")
            real = b._read_store

            def read(path, *a, **k):
                if str(path).endswith("sam-roe.md"):
                    raise b.StoreLocked(path)
                return real(path, *a, **k)
            b._read_store = read
        doc = self.j("pages", setup=no_git)
        self.assertTrue(doc["pages"])
        self.assertEqual({p["dirty"] for p in doc["pages"]}, {None})     # incl. the ciphertext page
        self.assertIsNone(self.j("page", "project-x", setup=no_git)["page"]["dirty"])

    def test_dirty_comes_from_git(self):
        doc = self.j("pages", setup=lambda b: setattr(
            b, "_dirty_paths", lambda: {"projects/project-x.md"}))
        self.assertEqual([p["stem"] for p in doc["pages"] if p["dirty"]], ["project-x"])

    def test_the_text_form_lists_pages(self):
        out = self.text("pages", "--tag", "person")
        self.assertIn("pat-doe", out)
        self.assertNotIn("project-x", out)

    def test_an_unknown_under_is_a_refusal(self):
        self.assertIn("no page matching", self.j("pages", "--under", "nope", code=1))


class Links(Reads):
    def test_backlinks_are_sorted_page_refs_and_match_the_text(self):
        self.seed("full")
        doc = self.j("links", "--to", "pat-doe")
        self.assertEqual(doc["to"]["stem"], "pat-doe")
        self.assertEqual([p["path"] for p in doc["from"]], [f"resources/{SID}.md"])
        self.assertTrue(doc["from"][0]["sensitive"])
        self.assertEqual(self.text("links", "--to", "pat-doe").strip(), SID)

    def test_page_backlinks_match_links_to(self):
        self.seed("full")
        for stem in ("example-goal", "pat-doe", "project-x"):
            page = self.j("page", stem)
            links = self.j("links", "--to", stem)
            self.assertEqual(page["backlinks"], links["from"], stem)

    def test_the_lint_json_is_unchanged(self):
        self.seed("full")
        self.assertEqual(set(self.j("links")), {"errors", "warnings"})


class Meetings(Reads):
    def setUp(self):
        super().setUp()
        self.seed("full")

    def test_series_entry(self):
        s = self.j("meet", "--series")["series"][0]
        self.assertEqual(s["stem"], SID)
        self.assertTrue(s["sensitive"])
        self.assertEqual([w["stem"] for w in s["with"]], ["pat-doe"])
        self.assertEqual((s["one_to_one"], s["cadence"], s["cadence_label"]),
                         (True, "1w", "every 1w"))
        self.assertEqual((s["last"], s["next"], s["days_until"], s["next_label"]),
                         ("2026-12-02", "2026-12-09", 0, "today"))
        self.assertEqual((s["overdue"], s["planned"]), (False, None))
        self.assertEqual([a["key"] for a in s["actions"]], ["start", "topic"])
        self.assertEqual((s["open_topics"], s["owe"], s["owed"], s["tasks_state"]),
                         (1, 0, 0, "ok"))

    def test_tasks_count_for_the_series_people(self):
        self.config(OWED)
        self.tasks([task("u1", ["owed", "pat-doe"]), task("u2", ["owed", "pat-doe"]),
                    task("u3", ["waiting", "pat-doe"]), task("u4", ["owed", "sam-roe"])])
        s = self.j("meet", "--series")["series"][0]
        self.assertEqual((s["owe"], s["owed"]), (2, 1))

    def test_order_is_next_date_then_path_and_archived_last(self):
        self.series("n-0000b2", "Standup", ("sam-roe",), cadence="1w", created="2026-12-05")
        self.series("n-0000c3", "Old sync", ("sam-roe",), cadence="1w", created="2026-11-01",
                    status="archived")
        stems = [s["stem"] for s in self.j("meet", "--series")["series"]]
        self.assertEqual(stems, [SID, "n-0000b2", "n-0000c3"])

    def test_a_person_page_links_the_meetings_they_are_in(self):
        """A 1:1: the person's page carries its series and every meeting of it, newest first, so the
        space can jump from the person to a meeting."""
        self.meeting(SID, "2026-12-16", status="planned")
        series = self.j("page", SID)
        person = self.j("page", "pat-doe")
        self.assertEqual(person["meetings"], series["meetings"])
        self.assertTrue(person["meetings"])
        self.assertEqual(person["meetings"][0]["date"], "2026-12-16")
        self.assertEqual(person["series"]["stem"], SID)
        self.assertIn("series", person["blocks"])
        self.assertIn("meetings", person["blocks"])

    def test_a_person_in_two_series_gets_both_series_meetings_and_no_single_series(self):
        self.series("n-0000b2", "Standup", ("pat-doe",), cadence="1w", created="2026-12-05")
        self.meeting("n-0000b2", "2026-12-08")
        person = self.j("page", "pat-doe")
        self.assertIsNone(person["series"])
        mine = person["meetings"]
        self.assertIn(f"2026-12-08-n-0000b2", [m["stem"] for m in mine])
        self.assertEqual([m["date"] for m in mine], sorted((m["date"] for m in mine), reverse=True))
        self.assertEqual(len(mine), len(self.j("page", SID)["meetings"]) + 1)

    def test_a_person_in_no_series_has_no_meetings_block(self):
        person = self.j("page", "sam-roe")
        self.assertEqual((person["series"], person["meetings"]), (None, []))
        self.assertNotIn("meetings", person["blocks"])

    def test_a_planned_meeting_is_the_next_one(self):
        self.meeting(SID, "2026-12-16", status="planned")
        s = self.j("meet", "--series")["series"][0]
        self.assertEqual((s["next"], s["days_until"], s["next_label"]), ("2026-12-16", 7, "in 7d"))
        self.assertEqual(s["planned"]["stem"], f"2026-12-16-{SID}")

    def test_series_agrees_with_days_meetings(self):
        self.meeting(SID, "2026-12-09", status="planned")
        day = self.j("day")
        item = next(i for i in day["sections"]["meetings"])
        s = self.j("meet", "--series")["series"][0]
        self.assertEqual((item["date"], item["days_until"], item["series"]["stem"]),
                         (s["next"], s["days_until"], s["stem"]))

    def test_overdue_agrees_with_day(self):
        extra = {"BRAIN_TODAY": "2026-12-30"}
        s = self.j("meet", "--series", extra=extra)["series"][0]
        item = self.j("day", extra=extra)["sections"]["overdue"][0]
        self.assertTrue(s["overdue"])
        self.assertEqual((item["type"], item["id"]), ("meeting", f"resources/{SID}.md@{s['next']}"))

    def test_prep(self):
        self.config(OWED)
        self.tasks([task("u1", ["owed", "pat-doe"], summary="send notes"),
                    task("u2", ["waiting", "pat-doe"], summary="their draft")])
        doc = self.j("meet", "pat-doe", "--prep")
        self.assertEqual(doc["series"]["stem"], SID)
        self.assertEqual([(t["text"], t["origin"], t["carried"]) for t in doc["topics"]],
                         [("agree the review date", "2026-12-02", False)])
        self.assertRegex(doc["topics"][0]["id"], r"^2026-12-02#")
        self.assertEqual(doc["promises"]["state"], "ok")
        self.assertEqual([t["summary"] for t in doc["promises"]["owe"]], ["send notes"])
        self.assertEqual([t["summary"] for t in doc["promises"]["owed"]], ["their draft"])
        self.assertEqual(doc["last_decisions"], {"date": "2026-12-02",
                                                 "path": f"resources/{SID}/2026-12-02-{SID}.md",
                                                 "lines": []})
        self.assertEqual(doc["notes"], [])
        self.assertEqual(doc["actions"], doc["series"]["actions"])

    def test_prep_agrees_with_the_text(self):
        text = self.text("meet", "pat-doe", "--prep")
        doc = self.j("meet", "pat-doe", "--prep")
        for t in doc["topics"]:
            self.assertIn(f"↩ {t['id']} — {t['text']}", text)
        self.assertIn(f"last {doc['series']['last']} · next {doc['series']['next']}", text)

    def test_prep_notes_a_meeting_without_topics(self):
        self.put(f"resources/{SID}/2026-12-02-{SID}.md",
                 fm("1:1 with Pat — 2026-12-02", "resource", "done", created="2026-12-02",
                    extra=f'parent: "[[{SID}]]"\n', tags=["event"]))
        doc = self.j("meet", SID, "--prep")
        self.assertEqual(doc["notes"], [f"no ## Topics section on resources/{SID}/2026-12-02-{SID}.md"])
        self.assertEqual(doc["topics"], [])

    def test_prep_does_not_claim_dstask_was_read_when_it_was_not(self):
        self.assertEqual(self.j("meet", "pat-doe", "--prep")["promises"]["state"], "ok")
        none = self.sb.root / "none"
        doc = self.j("meet", "pat-doe", "--prep", extra={"BRAIN_DIR": str(none)})
        self.assertEqual((doc["store"]["state"], doc["promises"]["state"]), ("off", "off"))

    def test_prep_with_dstask_unavailable_says_so(self):
        self.config(OWED)
        self.use_dstask("exit1")
        doc = self.j("meet", "pat-doe", "--prep")
        self.assertEqual(doc["promises"]["state"], "unavailable")
        self.assertEqual((doc["promises"]["owe"], doc["promises"]["owed"]), ([], []))
        self.assertIn("simulated failure", doc["promises"]["detail"])

    def test_meetings_list_newest_first_as_the_text(self):
        self.meeting(SID, "2026-12-16", status="planned")
        doc = self.j("meet", "pat-doe", "--list")
        self.assertEqual(doc["series"]["stem"], SID)
        self.assertEqual([(m["date"], m["status"]) for m in doc["meetings"]],
                         [("2026-12-16", "planned"), ("2026-12-02", "held")])
        self.assertEqual(doc["meetings"][0]["stem"], f"2026-12-16-{SID}")
        lines = self.text("meet", "pat-doe", "--list").splitlines()
        self.assertEqual([ln.split()[0] for ln in lines], [m["date"] for m in doc["meetings"]])

    def test_a_json_flag_needs_a_read_mode(self):
        self.assertIn("--json goes with", self.j("meet", "pat-doe", code=1))

    def test_series_needs_no_ref_and_the_other_modes_do(self):
        code, _, err = self.inproc("meet", "--prep", "--json")
        self.assertEqual(code, 1)
        self.assertIn("name a series", err)


class Reviews(Reads):
    def setUp(self):
        super().setUp()
        self.seed("full")

    def test_reviews_for_oneself(self):
        doc = self.j("perf", "--list")
        me = doc["subjects"][0]
        self.assertEqual((me["subject"], me["title"]), (None, "Me"))
        self.assertEqual(me["evidence"]["page"]["stem"], "evidence-self")
        self.assertEqual((me["evidence"]["count"], me["evidence"]["latest"]),
                         (2, {"date": "2026-11-20", "text": "shipped the kickoff notes"}))
        self.assertEqual([(r["stem"], r["due"], r["days_until"], r["status"])
                          for r in me["reviews"]], [("review-example", "2027-01-08", 30, "planned")])
        nxt = me["next"]
        self.assertEqual((nxt["stem"], nxt["window"]["to"], nxt["in_window"]),
                         ("review-example", "2027-01-08", 0))
        self.assertEqual(me["cycle"], None)
        self.assertEqual([a["handoff"]["key"] for a in me["actions"]], ["draft_review"])

    def test_in_window_agrees_with_perf_json(self):
        self.put("resources/evidence-self.md", self.read("resources/evidence-self.md").replace(
            "## Evidence\n\n", "## Evidence\n\n- 2026-12-05 — an event in the window\n"))
        me = self.j("perf", "--list")["subjects"][0]
        self.assertEqual(me["next"]["in_window"], 1)
        perf = self.j("perf", "review-example")
        self.assertEqual(me["next"]["in_window"], len(perf["evidence"]))
        self.assertEqual(perf["schema"], "brain.perf/1")

    def test_people_join_when_they_have_a_cycle_review_or_evidence(self):
        self.put("resources/pat-doe.md", fm("Pat Doe", "resource", "active", tags=["person"],
                                            extra='review_cycle: 6m\nreview_anchor: 2026-06-20\n'))
        doc = self.j("perf", "--list")
        self.assertEqual([s["title"] for s in doc["subjects"]], ["Me", "Pat Doe"])
        pat = doc["subjects"][1]
        self.assertEqual(pat["subject"]["stem"], "pat-doe")
        self.assertEqual((pat["evidence"], pat["reviews"], pat["next"]), (None, [], None))
        self.assertEqual(pat["cycle"], {"next_date": "2026-12-20", "missing": True})

    def test_the_evidence_read(self):
        doc = self.j("evidence", "--list")
        self.assertEqual((doc["subject"], doc["page"]["stem"]), (None, "evidence-self"))
        self.assertEqual([x["date"] for x in doc["lines"]], ["2026-11-20", "2026-11-10"])
        self.assertEqual(doc["lines"][0], {"date": "2026-11-20", "text": "shipped the kickoff notes",
                                           "page": None, "from": None})

    def test_evidence_lines_resolve_their_links(self):
        text = self.read("resources/evidence-self.md").replace(
            "- 2026-11-10 — reviewed the plan",
            "- 2026-11-10 — reviewed the plan — [[project-x]] (from [[sam-roe]])")
        self.put("resources/evidence-self.md", text)
        line = self.j("evidence", "--list")["lines"][1]
        self.assertEqual((line["page"]["stem"], line["from"]["stem"]), ("project-x", "sam-roe"))

    def test_evidence_for_a_person_without_a_page(self):
        doc = self.j("evidence", "pat-doe", "--list")
        self.assertEqual((doc["subject"]["stem"], doc["page"], doc["lines"]), ("pat-doe", None, []))

    def test_evidence_list_is_not_a_write(self):
        before = self.read("resources/evidence-self.md")
        self.j("evidence", "--list")
        self.assertEqual(self.read("resources/evidence-self.md"), before)

    def test_evidence_json_needs_list(self):
        code, _, err = self.inproc("evidence", "--json")
        self.assertEqual(code, 1)
        self.assertIn("--list", err)


class Inbox(Reads):
    def test_entries_and_captures(self):
        self.seed("full")
        self.put("raw/2026-12-05-notes.md", "some raw notes\n")
        self.put("raw/2026-12-01-done.md", "digested\n")
        self.put("resources/digest-done.md", fm("Digest", "resource", "active", tags=["digest"],
                                                extra="source: raw/2026-12-01-done.md\n"))
        doc = self.j("inbox")
        self.assertEqual(doc["path"], "raw/inbox")
        e = doc["entries"]
        self.assertEqual([x["stamp"] for x in e], ["2026-12-01 09:30", "2026-12-01 10:15"])
        self.assertEqual(e[0]["text"], "look into the backup schedule")
        self.assertEqual(e[0]["about"], [])
        self.assertEqual([a["stem"] for a in e[1]["about"]], ["project-x"])
        self.assertEqual(e[1]["text"], "ask when the first review is")
        self.assertRegex(e[0]["id"], r"^e-[0-9a-f]{8}$")
        self.assertEqual(e[0]["path"], f"raw/inbox/2026-12-01-0930-{e[0]['id']}.md")
        self.assertEqual((e[0]["item"], e[0]["from"], e[0]["module"]), (None, None, None))
        self.assertEqual((e[0]["committed"], e[0]["actions"]), (False, []))
        # the capture files are not "raw files nothing digests": only the others are
        self.assertEqual(doc["captures"], [{"path": "raw/2026-12-05-notes.md",
                                            "date": "2026-12-05", "digested": False}])

    def test_the_id_is_the_sha1_of_the_files_whole_content(self):
        import hashlib
        self.seed("full")
        for e in self.j("inbox")["entries"]:
            content = self.read(e["path"])
            self.assertEqual(e["id"], "e-" + hashlib.sha1(content.encode()).hexdigest()[:8])

    def test_entries_are_the_files_of_raw_inbox_oldest_first_then_by_path(self):
        self.seed("full")
        late = "---\ncaptured: 2026-12-01 09:30\n---\nsame minute, later name\n"
        sha = "e-" + __import__("hashlib").sha1(late.encode()).hexdigest()[:8]
        self.put(f"raw/inbox/2026-12-01-0930-{sha}.md", late)
        self.put("raw/inbox/2026-11-30-2359-e-00000000.md",
                 "---\ncaptured: 2026-11-30 23:59\nitem: dstask:abc\nfrom: today\n"
                 "module: reading-list\n---\nfirst\n")
        entries = self.j("inbox")["entries"]
        self.assertEqual(len(entries), 4)
        self.assertEqual([e["stamp"] for e in entries],
                         ["2026-11-30 23:59", "2026-12-01 09:30", "2026-12-01 09:30",
                          "2026-12-01 10:15"])
        first = entries[0]
        self.assertEqual((first["id"], first["item"], first["from"], first["module"]),
                         ("e-00000000", "dstask:abc", "today", "reading-list"))
        same_minute = [e["path"] for e in entries[1:3]]
        self.assertEqual(same_minute, sorted(same_minute))

    def test_a_file_without_frontmatter_or_stamp_is_all_text_with_no_stamp(self):
        self.put("raw/inbox/hand-written.md", "just a line\nand another\n")
        (e,) = self.j("inbox")["entries"]
        self.assertEqual((e["stamp"], e["text"], e["about"]), (None, "just a line\nand another", []))
        self.assertRegex(e["id"], r"^e-[0-9a-f]{8}$")

    def test_a_multi_line_text_is_one_entry_and_links_in_it_count_as_about(self):
        self.seed("full")
        self.ok("capture", "--about", "project-x", "see [[example-area]]\nand more")
        e = self.j("inbox")["entries"][-1]
        self.assertEqual(e["text"], "see [[example-area]]\nand more")
        self.assertEqual([a["stem"] for a in e["about"]], ["project-x", "example-area"])

    def test_committed_is_the_file_in_head(self):
        self.seed("full")
        first = self.j("inbox")["entries"][0]["path"].rsplit("/", 1)[1]

        def head(b):
            b._inbox_in_head = lambda: {first}
        e = self.j("inbox", setup=head)["entries"]
        self.assertEqual([x["committed"] for x in e], [True, False])

    def test_an_inbox_that_is_still_ciphertext_is_marked_not_an_error(self):
        self.seed("full")

        def cipher(b):
            real = b._read_store

            def read(path, *a, **k):
                if "/raw/inbox/" in str(path):
                    raise b.StoreLocked(path)
                return real(path, *a, **k)
            b._read_store = read
        doc = self.j("inbox", setup=cipher)
        self.assertEqual((doc["entries"], doc["unreadable"]),
                         ([], "ciphertext: brain encrypt --unlock"))
        self.assertNotIn("unreadable", self.j("inbox"))

    def test_a_store_without_an_inbox_or_raw(self):
        doc = self.j("inbox")
        self.assertEqual((doc["entries"], doc["captures"]), ([], []))

    def test_the_text_form(self):
        self.seed("full")
        self.ok("capture", "two\n   lines")
        out = self.text("inbox")
        self.assertIn("look into the backup schedule", out)
        self.assertIn("two lines", out)      # the list shows a capture on one line


if __name__ == "__main__":
    unittest.main()

"""Fast tier: the read models of the brain space (design v21 §1.6–1.11): `pages`
and its filters, `links --to`, the meeting reads, the review and evidence reads,
`inbox`, and their parity with the commands that already compute the same
thing (`q`, `links --to`, `day`, `meet --prep`, `perf --json`, `inbox` lines).
What a seed profile's documents hold (a page entry, a series entry, the
reviews, the evidence, the inbox entries) is in the goldens of
test_fast_contracts; the schemas say every key is present."""

from __future__ import annotations

import json
import unittest

from fixture import budget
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

    def test_a_ciphertext_page_is_listed_unreadable_and_dirty_is_null_when_git_cannot_say(self):
        def no_git(b):
            b._git_store = lambda *a, **k: b.RunResult("unavailable", "", "git failed")
            real = b._read_store

            def read(path, *a, **k):
                if str(path).endswith("sam-roe.md"):
                    raise b.StoreLocked(path)
                return real(path, *a, **k)
            b._read_store = read
        doc = self.j("pages", setup=no_git)
        sam = next(p for p in doc["pages"] if p["stem"] == "sam-roe")
        self.assertIsNone(sam["title"])
        self.assertEqual(sam["unreadable"], "ciphertext: brain encrypt --unlock")
        self.assertNotIn("unreadable", next(p for p in doc["pages"] if p["stem"] == "pat-doe"))
        # dirty is null, never false, when git cannot say (the ciphertext page too)
        self.assertEqual({p["dirty"] for p in doc["pages"]}, {None})
        self.assertIsNone(self.j("page", "project-x", setup=no_git)["page"]["dirty"])

    def test_dirty_comes_from_git(self):
        doc = self.j("pages", setup=lambda b: setattr(
            b, "_dirty_paths", lambda: {"projects/project-x.md"}))
        self.assertEqual([p["stem"] for p in doc["pages"] if p["dirty"]], ["project-x"])



class Links(Reads):
    @budget(0.6, "two pages, each read as a page and as links --to")
    def test_page_backlinks_match_links_to(self):
        self.seed("full")
        for stem in ("example-goal", "pat-doe"):     # (project-x has none: the goldens)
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

    def test_prep_promises_say_whether_dstask_was_read(self):
        """The promises of a prep come from dstask: read (what you owe and are owed),
        unavailable (said, with nothing listed), or off without a store (never "ok")."""
        self.config(OWED)
        self.tasks([task("u1", ["owed", "pat-doe"], summary="send notes"),
                    task("u2", ["waiting", "pat-doe"], summary="their draft")])
        with self.subTest("read"):
            promises = self.j("meet", "pat-doe", "--prep")["promises"]
            self.assertEqual(promises["state"], "ok")
            self.assertEqual([t["summary"] for t in promises["owe"]], ["send notes"])
            self.assertEqual([t["summary"] for t in promises["owed"]], ["their draft"])
        with self.subTest("no store"):
            none = self.sb.root / "none"
            doc = self.j("meet", "pat-doe", "--prep", extra={"BRAIN_DIR": str(none)})
            self.assertEqual((doc["store"]["state"], doc["promises"]["state"]), ("off", "off"))
        with self.subTest("dstask unavailable"):
            self.use_dstask("exit1")
            promises = self.j("meet", "pat-doe", "--prep")["promises"]
            self.assertEqual(promises["state"], "unavailable")
            self.assertEqual((promises["owe"], promises["owed"]), ([], []))
            self.assertIn("simulated failure", promises["detail"])

    def test_prep_notes_a_meeting_without_topics(self):
        self.put(f"resources/{SID}/2026-12-02-{SID}.md",
                 fm("1:1 with Pat — 2026-12-02", "resource", "done", created="2026-12-02",
                    extra=f'parent: "[[{SID}]]"\n', tags=["event"]))
        doc = self.j("meet", SID, "--prep")
        self.assertEqual(doc["notes"], [f"no ## Topics section on resources/{SID}/2026-12-02-{SID}.md"])
        self.assertEqual(doc["topics"], [])

    def test_meetings_list_newest_first_as_the_text(self):
        self.meeting(SID, "2026-12-16", status="planned")
        doc = self.j("meet", "pat-doe", "--list")
        self.assertEqual(doc["series"]["stem"], SID)
        self.assertEqual([(m["date"], m["status"]) for m in doc["meetings"]],
                         [("2026-12-16", "planned"), ("2026-12-02", "held")])
        self.assertEqual(doc["meetings"][0]["stem"], f"2026-12-16-{SID}")
        lines = self.text("meet", "pat-doe", "--list").splitlines()
        self.assertEqual([ln.split()[0] for ln in lines], [m["date"] for m in doc["meetings"]])



class Reviews(Reads):
    def setUp(self):
        super().setUp()
        self.seed("full")

    def test_in_window_agrees_with_perf_json(self):
        self.put("resources/evidence-self.md", self.read("resources/evidence-self.md").replace(
            "## Evidence\n\n", "## Evidence\n\n- 2026-12-05 — an event in the window\n"))
        me = self.j("perf", "--list")["subjects"][0]
        self.assertEqual(me["next"]["in_window"], 1)
        perf = self.j("perf", "review-example")
        self.assertEqual(me["next"]["in_window"], len(perf["evidence"]))

    def test_people_join_when_they_have_a_cycle_review_or_evidence(self):
        self.put("resources/pat-doe.md", fm("Pat Doe", "resource", "active", tags=["person"],
                                            extra='review_cycle: 6m\nreview_anchor: 2026-06-20\n'))
        doc = self.j("perf", "--list")
        self.assertEqual([s["title"] for s in doc["subjects"]], ["Me", "Pat Doe"])
        pat = doc["subjects"][1]
        self.assertEqual(pat["subject"]["stem"], "pat-doe")
        self.assertEqual((pat["evidence"], pat["reviews"], pat["next"]), (None, [], None))
        self.assertEqual(pat["cycle"], {"next_date": "2026-12-20", "missing": True})

    def test_evidence_lines_resolve_their_links_and_the_read_is_not_a_write(self):
        text = self.read("resources/evidence-self.md").replace(
            "- 2026-11-10 — reviewed the plan",
            "- 2026-11-10 — reviewed the plan — [[project-x]] (from [[sam-roe]])")
        self.put("resources/evidence-self.md", text)
        line = self.j("evidence", "--list")["lines"][1]
        self.assertEqual((line["page"]["stem"], line["from"]["stem"]), ("project-x", "sam-roe"))
        self.assertEqual(self.read("resources/evidence-self.md"), text, "evidence --list wrote")

    def test_evidence_for_a_person_without_a_page(self):
        doc = self.j("evidence", "pat-doe", "--list")
        self.assertEqual((doc["subject"]["stem"], doc["page"], doc["lines"]), ("pat-doe", None, []))



class Inbox(Reads):
    def test_captures_are_the_raw_files_nothing_digests(self):
        self.seed("full")
        self.put("raw/2026-12-05-notes.md", "some raw notes\n")
        self.put("raw/2026-12-01-done.md", "digested\n")
        self.put("resources/digest-done.md", fm("Digest", "resource", "active", tags=["digest"],
                                                extra="source: raw/2026-12-01-done.md\n"))
        doc = self.j("inbox")
        self.assertEqual(len(doc["entries"]), 2)     # the seed's entries: inbox.json (golden)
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




class Forms(Reads):
    """What the reads share: their argv refusals, and a text form that says what
    the document says."""

    def setUp(self):
        super().setUp()
        self.seed("full")

    def test_each_argv_refusal(self):
        for argv, needle in ((["pages", "--under", "nope", "--json"], "no page matching"),
                             (["meet", "pat-doe", "--json"], "--json goes with"),
                             (["meet", "--prep", "--json"], "name a series"),  # only --series needs none
                             (["evidence", "--json"], "--list")):
            with self.subTest(argv=argv):
                code, out, err = self.inproc(*argv)
                self.assertEqual((code, out), (1, ""))
                self.assertIn(needle, err)

    @budget(0.5, "a capture, then four reads each as text and as JSON")
    def test_the_text_form_says_what_the_document_says(self):
        self.ok("capture", "two\n   lines")

        def pages(text, doc):
            self.assertEqual([p["stem"] for p in doc["pages"]], ["pat-doe", "sam-roe"])
            self.assertIn("pat-doe", text)
            self.assertNotIn("project-x", text)

        def links(text, doc):
            # backlinks are sorted page refs, the sensitive flag carried
            self.assertEqual([p["path"] for p in doc["from"]], [f"resources/{SID}.md"])
            self.assertTrue(doc["from"][0]["sensitive"])
            self.assertEqual(doc["to"]["stem"], "pat-doe")
            self.assertEqual(text.strip(), SID)

        def prep(text, doc):
            self.assertTrue(doc["topics"])
            for t in doc["topics"]:
                self.assertIn(f"↩ {t['id']} — {t['text']}", text)
            self.assertIn(f"last {doc['series']['last']} · next {doc['series']['next']}", text)

        def inbox(text, doc):
            self.assertIn("look into the backup schedule", text)
            self.assertIn("two lines", text)      # the list shows a capture on one line

        for argv, check in ((["pages", "--tag", "person"], pages),
                            (["links", "--to", "pat-doe"], links),
                            (["meet", "pat-doe", "--prep"], prep),
                            (["inbox"], inbox)):
            with self.subTest(argv=argv):
                check(self.text(*argv), self.j(*argv))


if __name__ == "__main__":
    unittest.main()

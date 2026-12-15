"""Fast tier: the capture file brain composes (design v22): `raw/inbox/<date>-<HHMM>-<id>.md`,
frontmatter stamped by the clock (`captured`, then `about` as a link, `item`, `from`, `module`),
then the text exactly as typed. The id is `e-` and eight hex digits of the SHA-1 of the file's
whole content; the plain `capture` command writes the same file."""

from __future__ import annotations

import hashlib
import json
import unittest

from fixture import budget
from workload import SeriesCase, fm, task

STAMP = "captured: 2026-12-09 12:00\n"

# (behaviour, _capture_file's arguments, its frontmatter lines after `captured`, its text)
CONTENTS = [
    ("the plain capture is the stamp and the text",
     ("look into the backup schedule",), "", "look into the backup schedule\n"),
    ("the text is kept as typed with only its ends trimmed",
     ("\n\n  first   line\n\n\tsecond\tline  \n\n",), "", "first   line\n\n\tsecond\tline\n"),
    ("about is a link to the stem",
     ("ask when it is due", "project-x"), 'about: "[[project-x]]"\n', "ask when it is due\n"),
    ("about given as a path is still a link to the stem",
     ("same", "projects/project-x.md"), 'about: "[[project-x]]"\n', "same\n"),
    ("item and from are keys in that order",
     ("note", None, None, "projects/project-x.md#m-3", "today"),
     "item: projects/project-x.md#m-3\nfrom: today\n", "note\n"),
    ("item and from that need quoting are quoted",
     ("note", None, None, "dstask:6f1c", "module:reading-list"),
     'item: "dstask:6f1c"\nfrom: "module:reading-list"\n', "note\n"),
]


class CaptureFile(SeriesCase):
    def setUp(self):
        super().setUp()
        self.seed("full")

    def cap(self, text, about=None, module=None, item=None, from_view=None):
        return self.call("_capture_file", text, about, module, item, from_view)

    def test_the_file_content(self):
        for name, args, keys, text in CONTENTS:
            with self.subTest(name):
                c = self.cap(*args)
                self.assertEqual(c["content"], f"---\n{STAMP}{keys}---\n{text}")
                sha = hashlib.sha1(c["content"].encode("utf-8")).hexdigest()[:8]
                self.assertEqual(c["id"], f"e-{sha}")
                self.assertEqual(c["path"], f"raw/inbox/2026-12-09-1200-e-{sha}.md")
                self.assertEqual(c["stamp"], "2026-12-09 12:00")
        with self.subTest("a stem that is not unique is written as its path"):
            self.put("areas/project-x.md", fm("Project X area", "area", "active"))
            c = self.cap("x", "projects/project-x.md")
            self.assertIn('about: "[[projects/project-x]]"', c["content"])

    @budget(0.3, "five `_capture_file` calls, each loading brain.py afresh and reading the fake dstask's tasks")
    def test_a_dstask_item_is_about_its_projects_page(self):
        self.use_dstask("json")
        self.tasks([task("u-1", project="project-x", summary="draft"),
                    task("u-2", project="no-such-page", n=2),
                    task("u-3", n=3)])
        c = self.cap("call them", None, None, "dstask:u-1", "today")
        self.assertIn('about: "[[project-x]]"\nitem: "dstask:u-1"\n', c["content"])
        for uuid in ("u-2", "u-3", "gone"):
            with self.subTest(uuid):
                c = self.cap("call them", None, None, f"dstask:{uuid}")
                self.assertNotIn("about:", c["content"])
                self.assertIn(f'item: "dstask:{uuid}"', c["content"])
        with self.subTest("an explicit about wins over the task's project"):
            c = self.cap("call them", "project-y", None, "dstask:u-1")
            self.assertIn('about: "[[project-y]]"', c["content"])

    def test_refusals_carry_their_code(self):
        for kw, code in (({"text": "x", "about": "no-such-page"}, "not_found"),
                         ({"text": "  \n ", "about": None}, "invalid"),
                         ({"text": "x", "about": "project-x", "module": "m"}, "invalid"),
                         ({"text": "x", "item": " padded "}, "invalid"),
                         ({"text": "x", "item": "two\nlines"}, "invalid"),
                         ({"text": "x", "from_view": "a b"}, "invalid"),
                         ({"text": "x", "item": ""}, "invalid")):
            with self.subTest(kw):
                with self.assertRaises(SystemExit) as caught:
                    self.cap(**kw)
                self.assertEqual(caught.exception.refusal, code)

    def test_the_plain_command_writes_the_file_the_inbox_document_reads(self):
        r = self.ok("capture", "--about", "project-x", "--item", "projects/project-x.md",
                    "--from", "browse", "ask when it is due")
        self.assertRegex(r.stdout, r"^raw/inbox/2026-12-09-1200-e-[0-9a-f]{8}\.md ← entry e-"
                                   r"[0-9a-f]{8} \(3 pending\)\n$")
        name = r.stdout.split(" ")[0]
        self.assertEqual(self.read(name),
                         '---\ncaptured: 2026-12-09 12:00\nabout: "[[project-x]]"\n'
                         'item: projects/project-x.md\nfrom: browse\n---\n'
                         'ask when it is due\n')
        with self.subTest("the inbox document reads what the command wrote"):
            self.ok("capture", "--about", "project-x", "--item", "dstask:abc", "--from", "today",
                    "two\nlines")
            doc = json.loads(self.ok("inbox", "--json").stdout)
            mine = next(e for e in doc["entries"] if e["item"] == "dstask:abc")
            self.assertEqual((mine["text"], mine["item"], mine["from"], mine["module"]),
                             ("two\nlines", "dstask:abc", "today", None))
            self.assertEqual([p["stem"] for p in mine["about"]], ["project-x"])
            self.assertTrue(mine["path"].startswith("raw/inbox/2026-12-09-1200-e-"))
            self.assertEqual(mine["stamp"], "2026-12-09 12:00")

    def test_text_as_an_option_and_the_dash_form_both_work(self):
        self.ok("capture", "--text", "from an option")
        r = self.sb.brain("capture", "-", extra=self.env, input_text="from stdin\nline two\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        files = sorted((self.store / "raw/inbox").glob("2026-12-09-1200-*"))
        self.assertEqual(sorted(f.read_text(encoding="utf-8").split("---\n")[2] for f in files),
                         ["from an option\n", "from stdin\nline two\n"])
        with self.subTest("the same capture in the same minute is refused"):
            r = self.b("capture", "--text", "from an option")
            self.assertEqual(r.returncode, 1)
            self.assertIn("same capture in the same minute", r.stderr)

    def test_title_writes_a_named_raw_file_that_may_be_about_a_page(self):
        r = self.ok("capture", "--title", "notes", "--about", "project-x", "body\nof it")
        self.assertIn("wrote raw/2026-12-09-notes.md", r.stdout)
        self.assertEqual(self.read("raw/2026-12-09-notes.md"),
                         '---\nabout: "[[project-x]]"\n---\nbody\nof it\n')
        self.ok("capture", "--title", "plain", "just text")
        self.assertEqual(self.read("raw/2026-12-09-plain.md"), "just text\n")

    def test_argument_combinations_that_are_refused(self):
        """--title takes no inbox keys; --json needs --commit or --drop; --drop
        takes the id alone; the text comes once; and there must be some."""
        for argv in (["capture", "--title", "t2", "--item", "x", "x"],
                     ["capture", "--title", "t2", "--from", "today", "x"],
                     ["capture", "--title", "t2", "--module", "m", "x"],
                     ["capture", "x", "--json"], ["capture", "--drop", "e-00000000", "x"],
                     ["capture", "--drop", "e-00000000", "--commit"],
                     ["capture", "--drop", "e-00000000", "--item", "x"],
                     ["capture", "a", "--text", "b"], ["capture"]):
            with self.subTest(argv):
                self.assertEqual(self.b(*argv).returncode, 1)


if __name__ == "__main__":
    unittest.main()

"""Fast tier: the capture line brain composes (design v21 §4.1): one line,
whitespace collapsed, stamped by the clock, `re: [[<stem>]] — <text>` for
`--about`; the plain `capture` command takes the same line."""

from __future__ import annotations

import unittest

from workload import SeriesCase, fm


class CaptureLine(SeriesCase):
    def setUp(self):
        super().setUp()
        self.seed("full")

    def line(self, text, about=None):
        return self.call("_capture_line", text, about)

    def test_the_plain_line_is_stamped_and_collapsed_to_one_line(self):
        self.assertEqual(self.line("  look   into\nthe backup\tschedule  "),
                         "- 2026-12-09 12:00 — look into the backup schedule")

    def test_about_makes_the_re_form_with_the_stem(self):
        self.assertEqual(self.line("ask when it is due", "project-x"),
                         "- 2026-12-09 12:00 — re: [[project-x]] — ask when it is due")
        self.assertEqual(self.line("same", "projects/project-x.md"),
                         "- 2026-12-09 12:00 — re: [[project-x]] — same")

    def test_a_stem_that_is_not_unique_is_written_as_its_path(self):
        self.put("areas/project-x.md", fm("Project X area", "area", "active"))
        self.assertEqual(self.line("x", "projects/project-x.md"),
                         "- 2026-12-09 12:00 — re: [[projects/project-x]] — x")

    def test_an_unknown_ref_and_empty_text_refuse_with_their_code(self):
        for text, about, code in (("x", "no-such-page", "not_found"), ("  \n ", None, "invalid")):
            with self.subTest(text=text, about=about):
                with self.assertRaises(SystemExit) as caught:
                    self.line(text, about)
                self.assertEqual(caught.exception.refusal, code)

    def test_the_plain_command_writes_the_about_form(self):
        r = self.ok("capture", "--about", "project-x", "ask when it is due")
        self.assertIn("1 entry", r.stdout)
        inbox = self.read("raw/inbox.md")
        self.assertIn("re: [[project-x]] — ask when it is due", inbox)
        self.assertTrue(inbox.endswith("\n"))

    def test_text_as_an_option_and_the_dash_form_both_work(self):
        self.ok("capture", "--text", "from an option")
        self.assertIn("— from an option\n", self.read("raw/inbox.md"))
        r = self.sb.brain("capture", "-", extra=self.env, input_text="from stdin\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("— from stdin\n", self.read("raw/inbox.md"))

    def test_json_needs_commit_or_drop_and_drop_takes_the_id_alone(self):
        for argv in (["capture", "x", "--json"], ["capture", "--drop", "e-00000000", "x"],
                     ["capture", "--drop", "e-00000000", "--commit"],
                     ["capture", "a", "--text", "b"], ["capture"]):
            with self.subTest(argv):
                self.assertEqual(self.b(*argv).returncode, 1)


if __name__ == "__main__":
    unittest.main()

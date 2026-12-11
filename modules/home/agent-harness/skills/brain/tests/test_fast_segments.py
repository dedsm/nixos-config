"""Fast tier: the Markdown segments of `brain page --json` (design v21 §1.7).
Brain rewrites wikilinks to `brain:` links, strikes broken and ambiguous ones
and drops HTML comments, so the mod neither parses `[[…]]` nor indexes into the
body."""

from __future__ import annotations

import json
import unittest

from workload import WorkloadCase, fm


class Segments(WorkloadCase):
    def segments(self, body, ref="projects/notes-x.md"):
        head = fm("Notes X", "project", "active").removesuffix("\n# Notes X\n")
        self.put("projects/notes-x.md", head + body)
        self.put("resources/read-me.md", fm("Read me", "resource", "active"))
        self.put("resources/dup.md", fm("Dup one", "resource", "active"))
        self.put("mocs/dup.md", fm("Dup two", "moc", "active"))
        code, out, err = self.inproc("page", ref, "--json")
        self.assertEqual(code, 0, err)
        return json.loads(out)["segments"]

    def joined(self, segs):
        self.assertTrue(all(s["type"] == "markdown" for s in segs))
        return "".join(s["text"] for s in segs)

    def test_links_comments_and_non_ascii_text(self):
        body = ("\nSee [[read-me]] — an em dash, a non-BMP \U0001f600 and [[nowhere]] and "
                "[[dup]].<!-- hidden\nnote -->\nAfter. [[read-me|the label]] and "
                "[[resources/read-me]].\n")
        segs = self.segments(body)
        self.assertEqual(len(segs), 1)
        want = ("\nSee [Read me](brain:read-me) — an em dash, a non-BMP \U0001f600 and "
                "~~nowhere~~ and ~~dup~~.\nAfter. [the label](brain:read-me) and "
                "[Read me](brain:read-me).\n")
        self.assertEqual(self.joined(segs), want)

    def test_no_wikilink_and_no_comment_survives(self):
        text = self.joined(self.segments("\n[[read-me]] <!-- x --> <!-- [[read-me]] -->\n"))
        self.assertNotIn("[[", text)
        self.assertNotIn("<!--", text)

    def test_verbatim_regions_are_kept_as_written(self):
        body = "\n`[[read-me]]` and\n\n```\n[[read-me]] <!-- c -->\n```\n"
        self.assertEqual(self.joined(self.segments(body)), body)

    def test_generated_regions_are_content_only_their_markers_go(self):
        body = ("\n<!-- BEGIN generated: brain test — on 2026-12-09 -->\n- [[read-me]]\n"
                "<!-- END generated -->\n")
        self.assertEqual(self.joined(self.segments(body)), "\n\n- [Read me](brain:read-me)\n\n")

    def test_a_path_form_link_to_a_duplicated_stem_resolves_by_path(self):
        text = self.joined(self.segments("\n[[mocs/dup]]\n"))
        self.assertEqual(text, "\n[Dup two](brain:mocs/dup)\n")

    def test_brackets_in_a_label_are_escaped(self):
        text = self.joined(self.segments("\n[[read-me|a [b c]]\n"))
        self.assertEqual(text, "\n[a \\[b c](brain:read-me)\n")

    def test_an_empty_body_has_no_segments(self):
        self.put("projects/empty-x.md", fm("Empty X", "project", "active").split("\n# ")[0] + "\n")
        code, out, _ = self.inproc("page", "empty-x", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["segments"], [])
        self.assertNotIn("segments", json.loads(out)["blocks"])


if __name__ == "__main__":
    unittest.main()

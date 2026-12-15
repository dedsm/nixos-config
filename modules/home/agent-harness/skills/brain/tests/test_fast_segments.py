"""Fast tier: the Markdown segments of `brain page --json` (design v21 §1.7).
Brain rewrites wikilinks to `brain:` links, strikes broken and ambiguous ones
and drops HTML comments, so the mod neither parses `[[…]]` nor indexes into the
body."""

from __future__ import annotations

import json
import unittest

from fixture import budget
from workload import WorkloadCase, fm

# (behaviour, body, the joined text of its segments)
BODIES = [
    ("links, comments and non-ASCII text",
     "\nSee [[read-me]] — an em dash, a non-BMP \U0001f600 and [[nowhere]] and "
     "[[dup]].<!-- hidden\nnote -->\nAfter. [[read-me|the label]] and [[resources/read-me]].\n",
     "\nSee [Read me](brain:read-me) — an em dash, a non-BMP \U0001f600 and "
     "~~nowhere~~ and ~~dup~~.\nAfter. [the label](brain:read-me) and "
     "[Read me](brain:read-me).\n"),
    ("no wikilink and no comment survives, not even a link inside a comment",
     "\n[[read-me]] <!-- x --> <!-- [[read-me]] -->\n",
     "\n[Read me](brain:read-me)  \n"),
    ("verbatim regions are kept as written",
     "\n`[[read-me]]` and\n\n```\n[[read-me]] <!-- c -->\n```\n",
     "\n`[[read-me]]` and\n\n```\n[[read-me]] <!-- c -->\n```\n"),
    ("generated regions are content: only their markers go",
     "\n<!-- BEGIN generated: brain test — on 2026-12-09 -->\n- [[read-me]]\n"
     "<!-- END generated -->\n",
     "\n\n- [Read me](brain:read-me)\n\n"),
    ("a path-form link to a duplicated stem resolves by path",
     "\n[[mocs/dup]]\n", "\n[Dup two](brain:mocs/dup)\n"),
    ("brackets in a label are escaped",
     "\n[[read-me|a [b c]]\n", "\n[a \\[b c](brain:read-me)\n"),
]


class Segments(WorkloadCase):
    @budget(0.5, "six bodies, one in-process `page --json` each")
    def test_bodies(self):
        head = fm("Notes X", "project", "active").removesuffix("\n# Notes X\n")
        self.put("resources/read-me.md", fm("Read me", "resource", "active"))
        self.put("resources/dup.md", fm("Dup one", "resource", "active"))
        self.put("mocs/dup.md", fm("Dup two", "moc", "active"))
        for i, (name, body, want) in enumerate(BODIES):
            with self.subTest(name):
                self.put(f"projects/notes-{i}.md", head + body)
                code, out, err = self.inproc("page", f"projects/notes-{i}.md", "--json")
                self.assertEqual(code, 0, err)
                segs = json.loads(out)["segments"]
                self.assertEqual(len(segs), 1)
                self.assertEqual(segs[0]["type"], "markdown")
                self.assertEqual(segs[0]["text"], want)

    def test_an_empty_body_has_no_segments(self):
        self.put("projects/empty-x.md", fm("Empty X", "project", "active").split("\n# ")[0] + "\n")
        code, out, _ = self.inproc("page", "empty-x", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["segments"], [])
        self.assertNotIn("segments", json.loads(out)["blocks"])


if __name__ == "__main__":
    unittest.main()

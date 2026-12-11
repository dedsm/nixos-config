"""The Claude Code mod (skills/brain/mod): the checks a scan can make. Its own
tests (`claude plugin test skills/brain/mod`) run the hooks against a mocked
engine and need the claude binary, so the suite does not spawn them."""

from __future__ import annotations

import json
import re
import unittest

from fixture import HERE, SKILL

MOD = SKILL / "mod"
CODE = [MOD / "hooks" / "register.tsx", MOD / "hooks" / "view.tsx"]

# What the mod must never do to the document: the CLI sorts, filters, counts,
# thresholds and does the date arithmetic; the mod prints.
FORBIDDEN = [
    r"\.sort\(", r"\.toSorted\(", r"\.filter\(", r"\.reduce\(", r"\.find\(", r"\.some\(",
    r"(?<!clock)\.every\(", r"\bDate\b", r"Date\.now", r"\bMath\.", r"\bnew Intl\b",
    r"days_until", r"age_days", r"quiet_days", r"quiet_threshold", r"\.flags\b",
]


def strip_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$|(?<=\s)//\s.*$", "", src)


class Mod(unittest.TestCase):
    def test_manifest_and_hooks_file(self):
        manifest = json.loads((MOD / ".claude-plugin" / "plugin.json").read_text())
        self.assertEqual(manifest["name"], "brain-day")
        self.assertEqual(manifest["types"], "./types/index.d.ts")
        hooks = json.loads((MOD / "hooks" / "hooks.json").read_text())
        self.assertEqual(hooks, {"modules": ["./register.tsx"]})

    def test_no_logic_on_the_document(self):
        for path in CODE:
            src = strip_comments(path.read_text())
            for pat in FORBIDDEN:
                with self.subTest(file=path.name, pattern=pat):
                    self.assertIsNone(re.search(pat, src), f"{path.name} matches {pat}")

    def test_only_the_day_json_is_read(self):
        src = (MOD / "hooks" / "register.tsx").read_text()
        argvs = re.findall(r"process\.run\(\[([^\]]*)\]", src)
        self.assertEqual(sorted(set(argvs)), ["BRAIN, 'day'", "BRAIN, 'day', '--json'"])
        # The one line brain.nix rewrites to the CLI's store path (with
        # --replace-fail, so the build fails if it is gone).
        self.assertEqual(src.count("const BRAIN = 'brain'\n"), 1)

    def test_refresh_triggers(self):
        src = (MOD / "hooks" / "register.tsx").read_text()
        self.assertIn("600000", src)  # every 10 minutes
        self.assertIn("(brain|dstask)", src)
        self.assertIn("session.start", src)

    def test_fixtures_are_the_golden_documents(self):
        for name in ("day", "day-plain"):
            with self.subTest(name=name):
                ts = (MOD / "fixtures" / f"{name}.ts").read_text()
                body = ts.split("export default ", 1)[1]
                self.assertEqual(body, (HERE / "golden" / f"{name}.json").read_text())

    def test_snapshot_starts_with_the_golden_line(self):
        """Only `claude plugin test` compares the whole snapshot; this catches a
        golden change that left it behind."""
        ts = (MOD / "snapshots" / "day.pane.ts").read_text()
        snap = json.loads(ts.split("export default ", 1)[1])
        golden = json.loads((HERE / "golden" / "day.json").read_text())
        self.assertEqual(snap[:2], [golden["summary"]["line"],
                                    f"generated_at: {golden['generated_at']}"])


if __name__ == "__main__":
    unittest.main()

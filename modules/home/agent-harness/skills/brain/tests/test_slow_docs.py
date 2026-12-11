"""docs/brain-skill.md names every config key, page field and verb the registries
define, so a new key cannot ship undocumented. It is in the slow tier because the
CLI's own build sees only the skill directory, while checks.<system>.brain is given
the docs (BRAIN_DOCS_DIR); a checkout finds them beside the skill."""

from __future__ import annotations

import contextlib
import io
import re
import sys
import unittest
from pathlib import Path

from fixture import docs_dir, load_brain


class BrainSkillDoc(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        docs = docs_dir()
        path = docs / "brain-skill.md" if docs is not None else "docs/brain-skill.md"
        if docs is None or not path.is_file():
            raise AssertionError(f"{path} not found (set BRAIN_DOCS_DIR)")
        cls.text = path.read_text(encoding="utf-8")
        cls.b = load_brain()

    def test_every_config_key_is_named(self):
        missing = [ck.key for ck in self.b.ALL_CONFIG_KEYS if f"`{ck.key}`" not in self.text]
        self.assertEqual(missing, [], "docs/brain-skill.md must name each key in backticks")

    def test_every_page_field_a_store_may_add_is_named(self):
        missing = [f.name for f in self.b.SHAPE_FIELDS if f"`{f.name}`" not in self.text]
        self.assertEqual(missing, [])

    def test_the_new_verbs_and_files_are_named(self):
        for name in ("brain config", "brain tag", "`brain.toml`", "`local.toml`", "`PERSONAL.md`",
                     "--defaults", "--check", "--page"):
            self.assertIn(name, self.text, name)

    def test_the_day_verb_the_contracts_and_horizon_are_named(self):
        for name in ("brain day", "`brain.day/1`", "`brain.health/1`", "--due-within", "--horizon",
                     "`TOKEN_TABLE`", "show-open --", "`BRAIN_GIT`", "`BRAIN_DSTASK`", "`horizon`",
                     "--hook", "--notify", "--class"):
            self.assertIn(name, self.text, name)

    def test_the_activity_clock_is_described(self):
        for name in ("brain activity --warm", "`Brain-Mechanical: true`", "author date",
                     ".git/brain/activity-v", "`ACTIVITY_BUDGET`", "degraded", "brain config --page"):
            self.assertIn(name, self.text, name)
        self.assertNotIn("⚠ Nd", self.text)
        self.assertNotRegex(self.text, r"[Ss]taleness is judged on `verified`")

    def test_the_shape_tags_are_named(self):
        for tag in ("series", "perf-review", "evidence"):
            self.assertIn(f"`{tag}`", self.text, tag)

    def test_every_token_is_named(self):
        missing = [k for k in self.b.TOKEN_TABLE if f"`{k}`" not in self.text]
        self.assertEqual(missing, [], "docs/brain-skill.md must name each health token in backticks")

    def test_every_verb_is_named(self):
        verbs = re.search(r"\{([a-z,-]+)\}", self.help_text()).group(1).split(",")
        missing = [v for v in verbs if f"brain {v}" not in self.text]
        self.assertEqual(missing, [])

    def help_text(self) -> str:
        out = io.StringIO()
        old = sys.argv
        try:
            sys.argv = ["brain", "--help"]
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
                self.b.main()
        finally:
            sys.argv = old
        return out.getvalue()

    def test_the_conflict_procedure_is_described_and_the_move_is_history(self):
        for name in ("### Two machines", "encryption.md", "REBASE_HEAD",
                     "--paths-from-stdin", "rehearsal", "copy, move or back up the store"):
            self.assertIn(name, self.text, name)
        self.assertIn("### Moving a store, history", self.text)
        self.assertNotIn("brain-v19", self.text)
        self.assertNotRegex(self.text, r"\bone rollout\b")

    def test_v20_is_not_described_as_the_previous_release(self):
        self.assertNotIn("brain transfer", self.text.replace("no `brain transfer`", ""))
        self.assertNotIn("merge driver", self.text.replace("no merge driver", ""))
        self.assertNotRegex(self.text, r"the activation seeds")

    def test_no_stale_threshold_literals(self):
        """`--stale` no longer defaults to 21 days: each page answers to its own
        threshold, and the goal stall is a key."""
        self.assertNotRegex(self.text, r"GOAL_STALL_DAYS")
        self.assertNotRegex(self.text, r"--stale DAYS\W[^.]{0,40}default 21")


class BrainSpaceDocs(unittest.TestCase):
    """docs/brain-space.md says how the space is packaged and installed; brain-skill.md says
    what v21's bump and manual are. (The literals of the plan's last grep are built from pieces
    so this file does not hold them itself.)"""

    @classmethod
    def setUpClass(cls):
        docs = docs_dir()
        if docs is None:
            raise AssertionError("docs not found (set BRAIN_DOCS_DIR)")
        cls.docs = docs
        cls.space = (docs / "brain-space.md").read_text(encoding="utf-8")
        cls.skill = (docs / "brain-skill.md").read_text(encoding="utf-8")

    def test_the_packaging_is_described(self):
        for name in ("## Packaging", "`dedsm.herdr.brain.enable`", "modsPackage", "`herdrMod`",
                     "ctrl-shift-a", "ctrl-shift-i", "ctrl-shift-s", "mod.open:brain-open", "mod.open:brain-session",
                     "mod.open:brain-capture", "env BRAIN_DIR=", "brain-mod-<name>.source",
                     "`brain-store-*`", "brainActive", "checks.<system>.brain-herdr",
                     "herdr-hook", "herdrModTests", "`brainKeys`"):
            self.assertIn(name, self.space, name)
        self.assertNotIn("being built", self.space)

    def test_the_v21_and_v22_bumps_and_the_manual_are_described(self):
        for name in ("### v21 is a mechanical bump too", "`app.md`", "`modules/`", "(v20 → v21)",
                     "`V21Bump`", "`$STORE`", "hand-off", "### v22: one file per inbox capture",
                     "`V22Bump`", "(v21 → v22)", "`raw/inbox/<YYYY-MM-DD-HHMM>-<id>.md`"):
            self.assertIn(name, self.skill, name)

    def test_the_herdr_doc_covers_the_install_the_keys_and_the_resume(self):
        text = (self.docs / "herdr.md").read_text(encoding="utf-8")
        for name in ("## The brain space", "ctrl-shift-a", "ctrl-shift-i", "brain-mod-<name>.source",
                     "env BRAIN_DIR=<value> claude --resume", "CLAUDE_HERDR_TTY"):
            self.assertIn(name, text, name)

    def test_no_doc_or_source_names_the_retired_prototype(self):
        literals = ["brain" + "-proto", "raw/" + "imports", "brain " + "import",
                    "Capture & " + "process", "herdr" + "-brain"]
        here = Path(__file__).resolve().parent.parent
        files = [*self.docs.glob("*.md"), *(p for p in here.rglob("*")
                 if p.is_file() and p.suffix in {".py", ".md", ".js", ".json", ".toml", ".nix"}
                 and "snapshots" not in p.parts and p != Path(__file__).resolve())]
        hits = [f"{f}: {lit}" for f in files for lit in literals
                if lit in f.read_text(encoding="utf-8", errors="replace")]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()

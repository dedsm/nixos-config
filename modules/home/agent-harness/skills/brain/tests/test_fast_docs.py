"""The repository's docs describe what the CLI has: docs/brain-skill.md names
every config key, page field, health token and verb the registries define (so
a new one cannot ship undocumented), docs/brain-space.md how the space is
packaged and installed, docs/herdr.md the space's install, keys and resume.
One test per document, a subTest per name. The docs live outside the skill
directory: checks.<system>.brain and brain-fast hand them over through
BRAIN_DOCS_DIR, and a checkout finds them beside the skill; a run that finds
neither fails rather than skips."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from fixture import SandboxCase, docs_dir, load_brain


def doc(name: str) -> str:
    docs = docs_dir()
    path = docs / name if docs is not None else Path("docs") / name
    if docs is None or not path.is_file():
        raise AssertionError(f"{path} not found (set BRAIN_DOCS_DIR)")
    return path.read_text(encoding="utf-8")


class Docs(SandboxCase):
    def names(self, text, names, why=""):
        for name in names:
            with self.subTest(names=name):
                self.assertIn(name, text, why)

    def never(self, text, patterns):
        for pattern in patterns:
            with self.subTest(never=pattern):
                self.assertNotRegex(text, pattern)

    def test_brain_skill_md(self):
        text = doc("brain-skill.md")
        b = load_brain()
        help_text = self.sb.brain("--help").stdout
        verbs = re.search(r"\{([a-z,-]+)\}", help_text).group(1).split(",")
        self.names(text, [f"`{ck.key}`" for ck in b.ALL_CONFIG_KEYS],
                   "docs/brain-skill.md must name each config key in backticks")
        self.names(text, [f"`{f.name}`" for f in b.SHAPE_FIELDS],
                   "docs/brain-skill.md must name each page field a store may add")
        self.names(text, [f"`{k}`" for k in b.TOKEN_TABLE],
                   "docs/brain-skill.md must name each health token in backticks")
        self.names(text, [f"brain {v}" for v in verbs], "docs/brain-skill.md must name each verb")
        self.names(text, [
            # the config verbs and files
            "brain config", "brain tag", "`brain.toml`", "`local.toml`", "`PERSONAL.md`",
            "--defaults", "--check", "--page",
            # the day verb, the contracts and horizon
            "brain day", "`brain.day/1`", "`brain.health/1`", "--due-within", "--horizon",
            "`TOKEN_TABLE`", "show-open --", "`BRAIN_GIT`", "`BRAIN_DSTASK`", "`horizon`",
            "--hook", "--notify", "--class",
            # the activity clock
            "brain activity --warm", "`Brain-Mechanical: true`", "author date",
            ".git/brain/activity-v", "`ACTIVITY_BUDGET`", "degraded", "brain config --page",
            # the shape tags
            "`series`", "`perf-review`", "`evidence`",
            # the conflict procedure, and the move as history
            "### Two machines", "encryption.md", "REBASE_HEAD", "--paths-from-stdin", "rehearsal",
            "copy, move or back up the store", "### Moving a store, history",
            # the v21 and v22 bumps and the manual
            "### v21 is a mechanical bump too", "`app.md`", "`modules/`", "(v20 → v21)",
            "`$STORE`", "hand-off", "### v22: one file per inbox capture", "(v21 → v22)",
            "`raw/inbox/<YYYY-MM-DD-HHMM>-<id>.md`"])
        self.never(text, [
            "⚠ Nd", r"[Ss]taleness is judged on `verified`", "brain-v19", r"\bone rollout\b",
            r"the activation seeds",
            # `--stale` no longer defaults to 21 days, and the goal stall is a key
            "GOAL_STALL_DAYS", r"--stale DAYS\W[^.]{0,40}default 21"])
        # v20 is not described as the previous release
        self.never(text.replace("no `brain transfer`", "").replace("no merge driver", ""),
                   ["brain transfer", "merge driver"])

    def test_brain_space_md(self):
        text = doc("brain-space.md")
        self.names(text, [
            "## Packaging", "`dedsm.herdr.brain.enable`", "modsPackage", "`herdrMod`",
            "ctrl-shift-a", "ctrl-shift-i", "ctrl-shift-s", "mod.open:brain-open",
            "mod.open:brain-session", "mod.open:brain-capture", "env BRAIN_DIR=",
            "brain-mod-<name>.source", "`brain-store-*`", "brainActive",
            "checks.<system>.brain-herdr", "herdr-hook", "herdrModTests", "`brainKeys`"])
        self.never(text, ["being built"])

    def test_herdr_md(self):
        self.names(doc("herdr.md"), [
            "## The brain space", "ctrl-shift-a", "ctrl-shift-i", "brain-mod-<name>.source",
            "env BRAIN_DIR=<value> claude --resume", "CLAUDE_HERDR_TTY"])

    def test_no_doc_or_source_names_the_retired_prototype(self):
        # built from pieces so this file does not hold them itself
        literals = ["brain" + "-proto", "raw/" + "imports", "brain " + "import",
                    "Capture & " + "process", "herdr" + "-brain"]
        doc("brain-skill.md")                   # the docs are there (or this fails)
        here = Path(__file__).resolve().parent.parent
        files = [*docs_dir().glob("*.md"), *(p for p in here.rglob("*")
                 if p.is_file() and p.suffix in {".py", ".md", ".js", ".json", ".toml", ".nix"}
                 and "snapshots" not in p.parts and p != Path(__file__).resolve())]
        hits = [f"{f}: {lit}" for f in files for lit in literals
                if lit in f.read_text(encoding="utf-8", errors="replace")]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()

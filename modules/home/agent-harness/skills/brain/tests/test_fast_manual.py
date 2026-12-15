"""The manual that ships into stores (templates/AGENTS.md, templates/CLAUDE.md,
templates/.agents/rules/) and SKILL.md describe v22 as a whole: they name every
verb the CLI has, carry the version the CLI is at, stay within their size
budget (AGENTS.md is loaded in full every session, and Antigravity truncates
long rules files), hold no number a config key now owns, and say how to commit,
how to unlock and what to do when two machines changed one file. Placeholders
are test_fast_placeholders'; the procedures themselves are rehearsed by
test_slow_procedures, which runs the commands of the shipped files."""

from __future__ import annotations

import re
import unittest

from fixture import SKILL, TEMPLATES, SandboxCase, load_brain

RULES = TEMPLATES / ".agents" / "rules"
AGENTS = (TEMPLATES / "AGENTS.md").read_text(encoding="utf-8")
SKILL_MD = (SKILL / "SKILL.md").read_text(encoding="utf-8")
AGENTS_MAX = 22_000
RULES_MAX = 9_000


def rule(name: str) -> str:
    return (RULES / name).read_text(encoding="utf-8")


def rules_files() -> list:
    return sorted(RULES.glob("*.md"))


def whole_manual() -> str:
    return AGENTS + "".join(p.read_text(encoding="utf-8") for p in rules_files())


# What each shipped file must say (`IN`, matched with wrapped lines joined into
# one sentence) and must not (`OUT`), and the patterns it must (`RE`) and must
# not (`NOT_RE`) match, line breaks kept.
IN = {
    "AGENTS.md": [
        # how to commit, unlock and clone
        "Commit with `brain commit` and no `-m`", "`--log`", "never `--no-verify`",
        "never name a page in a dstask", "read-only until `brain encrypt --unlock`",
        "`brain clone`, never plain `git clone`", "`.agents/rules/encryption.md`",
        # the brain space, its capture convention, and the resolved store
        "`app.md`", "`raw/inbox/` is the one exception", "brain space", "`BRAIN_DIR`", "--store"],
    "SKILL.md": [
        # the v21 verbs an agent uses
        "brain ui", "brain pages", "brain page ", "brain module", "brain do", "brain capture",
        "--commit", "app.md", "BRAIN_DIR", "--store",
        # the procedure routes day and review
        "`brain day`", "`brain review`", "1:1", "perf", "brain tag", "brain clone",
        "`brain encrypt --unlock`", "never copy, move or back up", "owed", "waiting",
        "configured limits"],
    "encryption.md": ["## Two machines changed the same file", "REBASE_HEAD",
                      "--paths-from-stdin"],
    "config.md": ["local.toml", "brain config", "--page", "quiet_days", "`ui.order`",
                  "`ui.show`", "`ui.hide`", "`session.agent`",
                  "`session.agent` is `local.toml`'s alone"],
    "daily.md": [*(f"`{s}`" for s in ("overdue", "owed", "due_soon", "meetings", "prepare",
                                      "in_flight", "quiet", "waiting", "blocked", "horizon",
                                      "unscheduled")),
                 "schemas/brain.day.v1.json", "schemas/brain.health.v1.json", "sensitive"],
    "meetings-and-reviews.md": ["brain meet", "brain evidence", "brain perf", "mv", "--neutral",
                                "N1", "N2", "owed", "waiting", "never a judgment"],
    "app.md": ["herdr", "`brain ui`", "hand-off", "`file_entry`", "`brain inbox --json`",
               "raw/inbox/", "--item", "`process_inbox`", "[ui]", "modules/<name>.toml",
               "brain module", "brain do", "brain capture", "--commit", "--about", "brain pages",
               "brain page <ref>", "brain.write/1", "session.agent"],
}
OUT = {
    "AGENTS.md": ["moving-a-store"],
    "SKILL.md": ["moving-a-store", "no test suite", "v19's `tmp/`"],
    # what v21 did not build
    "app.md": ["snooze_until", "brain-view", "--recover", "brain undo", "new-page form",
               "store-shipped"],
}
RE = {
    "AGENTS.md": [r"brain-template v\d+", r"(?m)^brain mv .*--neutral",
                  # a tooling row for every v20 verb
                  *(rf"(?m)^brain {verb}\b" for verb in ("day", "config", "tag", "meet",
                                                         "evidence", "perf", "encrypt", "init",
                                                         "clone", "hooks"))],
    # locked and plain stores are handled before anything else
    "SKILL.md": [r"(?s)locked.{0,400}brain encrypt --unlock", r"(?s)plain.{0,400}`brain init`"],
    "config.md": [r"(?s)`\[ui\]`.*brain\.toml", r"(?i)precedence"],
}
# Every file an agent reads: no commit with a message, and no goal or focus
# count (the limits are `brain.toml`'s: the manual points at `brain config`).
EVERY_FILE = [r"brain commit -m\b", r"commit -m \"<", r"\b3[–-]5\b", r"\b1[–-]2 goals"]
NOT_RE = {
    "SKILL.md": [r"is extended with any template pattern"],
    # stalled is judged on activity, not on a day count
    "goals.md": [r"14 days", r"`verified` else `updated`"],
}


def shipped() -> dict:
    """{name: text} of every file the tables above may name."""
    files = {"AGENTS.md": AGENTS, "SKILL.md": SKILL_MD,
             "mocs/goals.md": (TEMPLATES / "mocs" / "goals.md").read_text(encoding="utf-8")}
    files.update({p.name: p.read_text(encoding="utf-8") for p in rules_files()})
    return files


class Version(unittest.TestCase):
    def test_the_manual_is_the_clis_version_and_that_is_v22(self):
        m = re.search(r"brain-template v(\d+)", AGENTS)
        self.assertIsNotNone(m, "AGENTS.md has no `brain-template vN` comment")
        self.assertEqual(int(m.group(1)), load_brain().TEMPLATE_VERSION)
        self.assertEqual(load_brain().TEMPLATE_VERSION, 22)


class Verbs(SandboxCase):
    def test_the_manual_names_every_verb(self):
        r = self.sb.brain("--help")
        m = re.search(r"\{([a-z,-]+)\}", r.stdout)
        self.assertIsNotNone(m, r.stdout)
        verbs = m.group(1).split(",")
        self.assertGreater(len(verbs), 30)
        manual = whole_manual()
        missing = [v for v in verbs if not re.search(rf"brain {re.escape(v)}(?![\w-])", manual)]
        self.assertEqual(missing, [], "the manual (AGENTS.md and the rules) must name each verb")


class Manual(unittest.TestCase):
    def test_no_shipped_file_runs_a_command_in_the_default_store(self):
        """A session started with BRAIN_DIR (or --store) on another store would pull, revert or
        merge in `~/brain`: the manual names the resolved store (`$STORE`, `<store>`) instead."""
        home_cmd = re.compile(r"(?:git -C|cd) ~/brain\b")
        files = [SKILL / "SKILL.md", TEMPLATES / "AGENTS.md", *rules_files()]
        found = {str(f.relative_to(SKILL)) for f in files
                 if home_cmd.search(f.read_text(encoding="utf-8"))}
        self.assertEqual(found, set())

    def test_the_size_budget(self):
        size = (TEMPLATES / "AGENTS.md").stat().st_size
        self.assertLessEqual(size, AGENTS_MAX, f"templates/AGENTS.md is {size} bytes")
        self.assertTrue(rules_files(), "no rules files found")
        for path in rules_files():
            with self.subTest(rule=path.name):
                size = path.stat().st_size
                self.assertLessEqual(size, RULES_MAX, f"{path.name} is {size} bytes")

    def test_the_topic_table_and_the_rules_files(self):
        names = [p.name for p in rules_files()]
        for name in ("config.md", "daily.md", "meetings-and-reviews.md", "encryption.md",
                     "app.md"):
            self.assertIn(name, names)
        self.assertNotIn("moving-a-store.md", names)
        with self.subTest("the topic table lists every rules file and only those"):
            table = AGENTS.split("## Topic rules")[1].split("## Guardrails")[0]
            named = set(re.findall(r"\|\s*`([a-z-]+\.md)`\s*\|\s*$", table, re.M))
            self.assertEqual(named, set(names))
        for p in rules_files():
            with self.subTest("a model_decision trigger and a real description", file=p.name):
                head = p.read_text(encoding="utf-8").split("---")[1]
                self.assertRegex(head, r"(?m)^trigger: model_decision$")
                self.assertRegex(head, r'(?m)^description: ".{40,}"$')
        with self.subTest("app.md's description says what the space is"):
            head = rule("app.md").split("---")[1]
            desc = re.search(r'(?m)^description: "(.{40,})"$', head).group(1)
            for word in ("brain space", "hand-off", "module"):
                self.assertIn(word, desc, word)

    def test_what_each_file_says(self):
        files = shipped()
        self.assertLessEqual({*IN, *OUT, *RE, *NOT_RE}, set(files), "a table names no file")
        for name, text in files.items():
            joined = " ".join(text.split())          # wrapped lines are one sentence
            for needle in IN.get(name, []):
                with self.subTest(file=name, says=needle):
                    self.assertIn(needle, joined)
            for needle in OUT.get(name, []):
                with self.subTest(file=name, never=needle):
                    self.assertNotIn(needle, joined)
            for pattern in RE.get(name, []):
                with self.subTest(file=name, matches=pattern):
                    self.assertRegex(text, pattern)
            for pattern in [*EVERY_FILE, *NOT_RE.get(name, [])]:
                with self.subTest(file=name, never_matches=pattern):
                    self.assertNotRegex(text, pattern)
        with self.subTest("the core points to PERSONAL.md in its first section"):
            self.assertIn("`PERSONAL.md`", AGENTS.split("## Systems of record")[0])
        with self.subTest("CLAUDE.md imports the manual, then PERSONAL.md"):
            text = (TEMPLATES / "CLAUDE.md").read_text(encoding="utf-8")
            self.assertEqual([ln for ln in text.splitlines() if ln.startswith("@")],
                             ["@AGENTS.md", "@PERSONAL.md"])
        with self.subTest("SKILL.md's step zero reads the manual, then PERSONAL.md"):
            proc = SKILL_MD.split("## Procedure")[1]
            self.assertLess(proc.index("AGENTS.md"), proc.index("PERSONAL.md"))
        with self.subTest("a stamp does not reset quiet"):
            self.assertIn("does not reset quiet", whole_manual())
        with self.subTest("the limits are named as configured"):
            self.assertIn("configured limits", AGENTS + SKILL_MD + files["goals.md"])
        with self.subTest("config.md covers every config table"):
            text = files["config.md"]
            tables = {ck.key.split(".")[0] for ck in load_brain().ALL_CONFIG_KEYS}
            self.assertEqual([t for t in sorted(tables)
                              if f"[{t}" not in text and f"`{t}." not in text], [])


if __name__ == "__main__":
    unittest.main()

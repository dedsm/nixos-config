"""The manual that ships into stores (templates/AGENTS.md, templates/CLAUDE.md,
templates/.agents/rules/) and SKILL.md describe v20 as a whole: they name every
verb the CLI has, carry the version the CLI is at, hold no number a config key
now owns, and say how to commit, how to unlock and what to do when two machines
changed one file. Size and placeholders are test_fast_manual_size and
test_fast_placeholders; the procedures themselves are rehearsed by
test_slow_procedures, which runs the commands of the shipped files."""

from __future__ import annotations

import re
import unittest

from fixture import SKILL, TEMPLATES, SandboxCase, load_brain

RULES = TEMPLATES / ".agents" / "rules"
AGENTS = (TEMPLATES / "AGENTS.md").read_text(encoding="utf-8")
SKILL_MD = (SKILL / "SKILL.md").read_text(encoding="utf-8")


def rule(name: str) -> str:
    return (RULES / name).read_text(encoding="utf-8")


def whole_manual() -> str:
    return AGENTS + "".join(p.read_text(encoding="utf-8") for p in sorted(RULES.glob("*.md")))


# What v21's packages add before the manual describes v21 as a whole: the
# manual changes only with the template bump (plan v21 WP11, which empties these).
PENDING_V21_VERBS = {"ui": "the brain space's handshake; the v21 manual (app.md) names it",
                     "pages": "the brain space's all-pages read; the v21 manual names it",
                     "inbox": "the brain space's inbox read; the v21 manual names it",
                     "do": "the brain space's write and commit in one step; the v21 manual names it",
                     "tick": "ticks a milestone or a topic by id; the v21 manual names it",
                     "edit": "edits a page in the editor, then gates and commits it; the v21 "
                             "manual names it",
                     "module": "the store's own views (modules/<name>.toml); the v21 manual "
                               "names it"}
PENDING_V21_TABLES = {"ui": "brain.toml [ui]; the v21 manual describes the views",
                      "session": "local.toml's session agent; the v21 manual describes it"}
# The shipped files that still run a command in the default store (`git -C
# ~/brain ...`, `cd ~/brain && ...`): a session started with BRAIN_DIR (or
# --store) on another store would pull, revert or merge in the default one. The
# v21 bump (WP11) names the resolved store instead and empties this set; a new
# file that gains one fails the test below.
PENDING_V21_HOME_COMMANDS = {
    "SKILL.md", "templates/AGENTS.md", "templates/.agents/rules/capture-and-query.md",
    "templates/.agents/rules/encryption.md", "templates/.agents/rules/moving-a-store.md",
    "templates/.agents/rules/review-and-lint.md", "templates/.agents/rules/tooling.md"}


class Version(unittest.TestCase):
    def test_the_manual_is_the_clis_version(self):
        m = re.search(r"brain-template v(\d+)", AGENTS)
        self.assertIsNotNone(m, "AGENTS.md has no `brain-template vN` comment")
        self.assertEqual(int(m.group(1)), load_brain().TEMPLATE_VERSION)

    def test_v20(self):
        self.assertEqual(load_brain().TEMPLATE_VERSION, 20)


class Verbs(SandboxCase):
    def verbs(self) -> list:
        r = self.sb.brain("--help")
        m = re.search(r"\{([a-z,-]+)\}", r.stdout)
        self.assertIsNotNone(m, r.stdout)
        return m.group(1).split(",")

    def test_the_manual_names_every_verb(self):
        manual = whole_manual()
        verbs = self.verbs()
        self.assertGreater(len(verbs), 30)
        missing = [v for v in verbs if not re.search(rf"brain {re.escape(v)}(?![\w-])", manual)
                   and v not in PENDING_V21_VERBS]
        self.assertEqual(missing, [], "the manual (AGENTS.md and the rules) must name each verb")

    def test_pending_v21_entries_are_still_missing_from_the_manual(self):
        """An entry the manual now covers must leave the allow-list."""
        manual = whole_manual()
        for verb in PENDING_V21_VERBS:
            self.assertIn(verb, self.verbs())
            self.assertNotRegex(manual, rf"brain {re.escape(verb)}(?![\w-])")
        text = rule("config.md")
        for t in PENDING_V21_TABLES:
            self.assertFalse(f"[{t}" in text or f"`{t}." in text, t)

    def test_commands_in_the_default_store_are_only_the_pending_ones(self):
        home_cmd = re.compile(r"(?:git -C|cd) ~/brain\b")
        files = [SKILL / "SKILL.md", TEMPLATES / "AGENTS.md", *sorted(RULES.glob("*.md"))]
        found = {str(f.relative_to(SKILL)) for f in files
                 if home_cmd.search(f.read_text(encoding="utf-8"))}
        self.assertEqual(found, PENDING_V21_HOME_COMMANDS)

    def test_the_core_has_a_tooling_row_for_every_v20_verb(self):
        for verb in ("day", "config", "tag", "meet", "evidence", "perf", "encrypt", "init",
                     "clone", "hooks"):
            with self.subTest(verb=verb):
                self.assertRegex(AGENTS, rf"(?m)^brain {verb}\b")
        self.assertRegex(AGENTS, r"(?m)^brain mv .*--neutral")


class Guardrails(unittest.TestCase):
    def test_the_core_says_how_to_commit_unlock_and_clone(self):
        core = " ".join(AGENTS.split())          # wrapped lines are one sentence
        for needle in ("Commit with `brain commit` and no `-m`", "`--log`", "never `--no-verify`",
                       "never name a page in a dstask", "read-only until `brain encrypt --unlock`",
                       "`brain clone`, never plain `git clone`", "`.agents/rules/encryption.md`"):
            with self.subTest(needle=needle):
                self.assertIn(needle, core)

    def test_the_core_points_to_personal_md_in_its_first_section(self):
        first = AGENTS.split("## Systems of record")[0]
        self.assertIn("`PERSONAL.md`", first)

    def test_no_manual_text_commits_with_a_message(self):
        for name, text in (("AGENTS.md", AGENTS), ("SKILL.md", SKILL_MD),
                           *((p.name, p.read_text(encoding="utf-8")) for p in RULES.glob("*.md"))):
            with self.subTest(file=name):
                self.assertNotRegex(text, r"brain commit -m\b")
                self.assertNotRegex(text, r"commit -m \"<")

    def test_a_stamp_does_not_reset_quiet(self):
        self.assertIn("does not reset quiet", whole_manual())

    def test_the_conflict_hint_and_both_procedures_are_findable(self):
        enc = rule("encryption.md")
        self.assertIn("## Two machines changed the same file", enc)
        self.assertIn("REBASE_HEAD", enc)
        self.assertIn("--paths-from-stdin", enc)
        moving = rule("moving-a-store.md")
        self.assertIn("# Moving a store", moving)
        self.assertIn("--paths-from-stdin", moving)
        self.assertIn("-x .gitkeep", moving)
        self.assertIn("encryption.md", AGENTS)
        self.assertIn("moving-a-store.md", AGENTS)


class NoFixedNumbers(unittest.TestCase):
    """The limits and thresholds are `brain.toml`'s: the manual points at
    `brain config` instead of repeating numbers a store may change."""

    FILES = (TEMPLATES / "AGENTS.md", TEMPLATES / "mocs" / "goals.md", SKILL / "SKILL.md")

    def texts(self):
        return [(p.name, p.read_text(encoding="utf-8")) for p in (*self.FILES, *RULES.glob("*.md"))]

    def test_no_goal_or_focus_count(self):
        for name, text in self.texts():
            with self.subTest(file=name):
                self.assertNotRegex(text, r"\b3[–-]5\b")
                self.assertNotRegex(text, r"\b1[–-]2 goals")

    def test_goals_rule_judges_stalled_on_activity_not_a_day_count(self):
        goals = rule("goals.md")
        self.assertNotRegex(goals, r"14 days")
        self.assertNotRegex(goals, r"`verified` else `updated`")
        self.assertIn("configured limits", AGENTS + SKILL_MD + goals)


class Rules(unittest.TestCase):
    def test_every_rules_file_has_a_trigger_and_a_description(self):
        files = sorted(RULES.glob("*.md"))
        for name in ("config.md", "daily.md", "meetings-and-reviews.md", "encryption.md",
                     "moving-a-store.md"):
            self.assertIn(name, [p.name for p in files])
        for p in files:
            with self.subTest(file=p.name):
                head = p.read_text(encoding="utf-8").split("---")[1]
                self.assertRegex(head, r"(?m)^trigger: model_decision$")
                self.assertRegex(head, r'(?m)^description: ".{40,}"$')

    def test_the_topic_table_lists_every_rules_file_and_only_those(self):
        table = AGENTS.split("## Topic rules")[1].split("## Guardrails")[0]
        named = set(re.findall(r"\|\s*`([a-z-]+\.md)`\s*\|\s*$", table, re.M))
        self.assertEqual(named, {p.name for p in RULES.glob("*.md")})

    def test_claude_md_imports_the_manual_then_personal(self):
        text = (TEMPLATES / "CLAUDE.md").read_text(encoding="utf-8")
        lines = [ln for ln in text.splitlines() if ln.startswith("@")]
        self.assertEqual(lines, ["@AGENTS.md", "@PERSONAL.md"])

    def test_config_md_covers_every_table_and_the_machine_file(self):
        text = rule("config.md")
        tables = {ck.key.split(".")[0] for ck in load_brain().ALL_CONFIG_KEYS}
        missing = [t for t in sorted(tables) if f"[{t}" not in text and f"`{t}." not in text
                   and t not in PENDING_V21_TABLES]
        self.assertEqual(missing, [])
        for needle in ("local.toml", "brain config", "--page", "quiet_days", "precedence"):
            self.assertIn(needle, text.lower() if needle == "precedence" else text)

    def test_daily_md_names_the_sections_and_the_contracts(self):
        text = rule("daily.md")
        for section in ("overdue", "owed", "due_soon", "meetings", "prepare", "in_flight",
                        "quiet", "waiting", "blocked", "horizon", "unscheduled"):
            self.assertIn(f"`{section}`", text, section)
        for needle in ("schemas/brain.day.v1.json", "schemas/brain.health.v1.json", "sensitive"):
            self.assertIn(needle, text)

    def test_meetings_md_names_the_shapes_and_the_neutral_rules(self):
        text = rule("meetings-and-reviews.md")
        for needle in ("brain meet", "brain evidence", "brain perf", "mv", "--neutral",
                       "N1", "N2", "owed", "waiting", "never a judgment"):
            self.assertIn(needle, text)


class Skill(unittest.TestCase):
    def test_step_zero_reads_the_manual_then_personal(self):
        proc = SKILL_MD.split("## Procedure")[1]
        self.assertLess(proc.index("AGENTS.md"), proc.index("PERSONAL.md"))

    def test_the_procedure_routes_day_and_review(self):
        for needle in ("`brain day`", "`brain review`", "1:1", "perf", "brain tag",
                       "brain clone", "`brain encrypt --unlock`", "moving-a-store.md",
                       "owed", "waiting", "configured limits"):
            with self.subTest(needle=needle):
                self.assertIn(needle, SKILL_MD)

    def test_locked_and_plain_stores_are_handled_before_anything_else(self):
        self.assertRegex(SKILL_MD, r"(?s)locked.{0,400}brain encrypt --unlock")
        self.assertRegex(SKILL_MD, r"(?s)plain.{0,400}moving-a-store\.md")

    def test_no_stale_claims(self):
        self.assertNotIn("no test suite", SKILL_MD)
        self.assertNotIn("v19's `tmp/`", SKILL_MD)
        self.assertNotRegex(SKILL_MD, r"is extended with any template pattern")


if __name__ == "__main__":
    unittest.main()

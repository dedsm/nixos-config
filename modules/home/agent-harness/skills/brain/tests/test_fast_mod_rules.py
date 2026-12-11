"""Fast tier: the herdr mod's source rules (design v21 §1.1, §2.9 (2), §8.3).

The mod renders what brain.py computes and runs brain commands; it decides
nothing. A scan of every `.js` under `herdr-mod/{common,brain,brain-open}`
enforces that, the way test_fast_suite_rules.py enforces the suite's rules:

- no `.sort(`, `.filter(`, `.reduce(` over items, no `Date`, no `daysBetween`;
- no literal for a status, kind, bucket, tag or view id, nor for a day's reason, flag or
  section word, or a topic's or promise's state, and no store path;
  view ids appear only in `registry.js`, which maps a view `kind` to its
  renderer (the registry names kinds, it is not a tab list);
- no `localStorage`, `readTextFile`, `writeTextFile`, `fs`, `require`, dynamic
  `import()`, and no import that leaves the mod folder;
- `exec` and `hc` are imported only by `data.js`, and `--force` appears nowhere; every `hc` call
  there that types (`send`) names `--if`, so a status that changed since the read makes hc refuse;
- `notify()` is called only by `notices.js`, whose texts take a stem or a commit message, never a title;
- the capture preview is built only from the forms brain sent: no source holds a line template;
- an action's key (`done`, `tick`, `drop`, a hand-off's template key …) is never a literal outside the
  tables of `handoffs.js`: labels, buttons and which hand-offs exist come from the documents;
- `shared`/`setShared` are called only by `state.js`, with the keys of the
  design's §8.3 list (the keys only: the shape of a value is enforced where it is stored, by
  `state.js` at run time, which refuses anything but an id);
- the contract majors `data.js` declares equal brain.py's `CONTRACTS` and each
  has a schema file; every contract the registry needs is declared.

An exception goes in ALLOW with its reason, and is marked in the source by a
`scan-allow-begin:<id>` / `scan-allow-end:<id>` comment pair around the lines
it covers; a marker with no entry, or an entry nothing uses, fails.
The scanner is itself tested on bad snippets, so a green scan is not vacuous."""

from __future__ import annotations

import json
import re
import unittest

from fixture import HERE, SKILL, docs_dir, load_brain

MOD = SKILL / "herdr-mod"
FOLDERS = ("common", "brain", "brain-open", "brain-capture", "brain-undo", "brain-session")
MODS = ("brain", "brain-open", "brain-capture", "brain-undo", "brain-session")

# (file name, marker id) -> why this part of the source may break a rule.
ALLOW = {
    ("data.js", "opencmd"): "`open` is the macOS command that opens a link, not a topic state",
    ("view.js", "command"): "`focus` is the command herdr sends a mod (nextCommand), not a day section",
    ("today.js", "label"): "the word 'quiet' in a label; the numbers in it came from brain",
    ("page.js", "label"): "the word 'quiet' in a pill's label; the number came from brain",
    ("meetings.js", "tone_key"): "names a colour in ui.js's table; the choice came from a flag brain computed (`overdue`)",
    ("page.js", "tone_key"): "names a colour in ui.js's table; the choice came from a flag brain computed (`overdue`)",
    ("module.js", "tone_key"): "names a colour in ui.js's table for an error line brain sent",
    ("reviews.js", "tone_key"): "names a colour in ui.js's table; the choice came from a flag brain computed (`missing`)",
    ("meetings.js", "dstask_state"): "brain says whether the tracker answered (`ok`); the mod draws the note or the lists",
    ("page.js", "dstask_state"): "brain says whether the tracker answered (`ok`); the mod draws the note or the lists",
    ("page.js", "topic_state"): "a topic's `open`/`struck` state picks its box and its dimming; display only",
    ("module.js", "calendar"): "places an item in the day cell whose date it carries: two ISO strings of "
                               "brain's, compared for equality, no date arithmetic",
    ("module.js", "board"): "puts a card in the column of its group: brain lists a group for every item "
                            "(`none` included), the mod compares keys for equality and invents no column",
    ("reviews.js", "verbs"): "the CLI verb `evidence` (brain's read of an evidence page) is also "
                             "the name of a page tag; here it only names a command to run",
    ("capture.js", "verbs"): "the CLI verb `inbox` (brain's read of the inbox) is also the name of a "
                             "view; here it only names a command to run",
    ("session.js", "agent_status"): "herdr's own agent states (idle, working, done, blocked) decide whether a "
                                    "hand-off may be typed: they are not a store's statuses",
    ("state.js", "clock"): "a wall-clock stamp for the entries of shared() that expire: when a copy "
                           "started making the session, when a capture was made; not a store date",
    ("flow.js", "input_types"): "the two input types of an action that pick from a page list "
                                "(`person` is an input type, not the person tag)",
    ("handoffs.js", "handoff_key"): "the template key of the session's own first message",
    ("ui.js", "rel"): "the word 'today' for days_until 0 is display text, not a view id",
    ("ui.js", "tone"): "colours are presentation (design §1.1: the mod owns colours): one "
                       "table from an enum value brain emits (a reason, status or flag) to a "
                       "theme colour; it decides nothing and renders nothing else",
}

STATUSES = {"idea", "planned", "active", "blocked", "done", "archived"}
KINDS = {"goal", "initiative", "project", "area", "resource", "moc"}
BUCKETS = {"index", "areas", "goals", "projects", "resources", "mocs", "raw", "archive"}
TAGS = {"person", "series", "evidence", "event", "perf-review"}
VIEW_IDS = {"today", "meetings", "reviews", "people", "inbox", "browse"}
# What brain's documents say in words the mod might be tempted to compute with: the day's reasons,
# flags and sections, a topic's and a promise's states.
DAY_WORDS = {"overdue", "owed_alert", "meeting_today", "due_soon", "due_lead", "owed", "focus", "quiet",
             "over_threshold", "over_limit", "orphaned", "workload", "held"}
STATES = {"open", "struck", "ok"}
LITERALS = STATUSES | KINDS | BUCKETS | TAGS | DAY_WORDS | STATES
STORE_PATH_PARTS = ("raw/", "projects/", "areas/", "goals/", "resources/", "mocs/", "archive/",
                    "brain.toml", "local.toml", ".brain-version", "modules/", "/Users/", "~/")
SHARED_KEYS = {"brain.space", "brain.tabs", "brain.focus", "brain.recent", "brain.opened",
               "brain.session.pending", "brain.watch", "brain.strip"}
# `<mod>.<command>` names the mod runs on itself (herdr delivers the command to a copy's nextCommand())
MOD_COMMANDS = {"brain.show"}
HERDR_IO = {"exec", "hc", "readTextFile", "writeTextFile"}
ALLOWED_PACKAGES = {"herdr", "gpui-kit", "gpui-base"}

CALL_RULES = [
    (r"\.(sort|toSorted|filter|reduce|reduceRight)\s*\(", "{} over items: brain sorts, filters and counts"),
    (r"\bDate\b", "Date: brain does the date arithmetic"),
    (r"\bdaysBetween\b", "daysBetween: brain does the date arithmetic"),
    (r"\blocalStorage\b", "localStorage: shared() holds ids only (§8.3)"),
    (r"\b(readTextFile|writeTextFile)\b", "reading or writing a store file: only brain reads the store"),
    (r"\brequire\s*\(", "require"),
    (r"\bimport\s*\(", "dynamic import"),
    (r"\b(eval|Function)\s*\(", "eval"),
]


_ACTION_KEYS: set = set()


def action_keys() -> set:
    """Every action key and hand-off template key brain.py can emit (design §3.1, §3.4): none may be a
    literal in the mod outside handoffs.js, which holds the two hand-offs the mod offers itself."""
    if not _ACTION_KEYS:
        text = (SKILL / "brain.py").read_text(encoding="utf-8")
        _ACTION_KEYS.update(re.findall(r'_action\(\s*"(\w+)"', text))
        _ACTION_KEYS.update(re.findall(r'_handoff_action\(\s*"(\w+)"', text))
        _ACTION_KEYS.update(load_brain().HANDOFFS)
    return _ACTION_KEYS


def lex(src: str):
    """(code, strings, comments). `code` is `src` with comments and the inside of
    string literals blanked (same offsets and lines); `strings` lists
    (offset, line, text) of every literal, a template literal's static parts
    included; `comments` lists (line, text)."""
    n = len(src)
    code = list(src)
    strings, comments = [], []
    line = 1

    def blank(a, b):
        for k in range(a, b):
            if code[k] != "\n":
                code[k] = " "

    def scan(i, until_brace):
        nonlocal line
        depth = 0
        while i < n:
            c = src[i]
            if c == "\n":
                line += 1
                i += 1
                continue
            two = src[i:i + 2]
            if two == "//":
                j = src.find("\n", i)
                j = n if j < 0 else j
                comments.append((line, src[i:j]))
                blank(i, j)
                i = j
                continue
            if two == "/*":
                j = src.find("*/", i + 2)
                j = n if j < 0 else j + 2
                comments.append((line, src[i:j]))
                blank(i, j)
                line += src[i:j].count("\n")
                i = j
                continue
            if c in "'\"":
                j = i + 1
                while j < n and src[j] != c:
                    j += 2 if src[j] == "\\" else 1
                strings.append((i + 1, line, src[i + 1:j]))
                blank(i + 1, j)
                i = j + 1
                continue
            if c == "`":
                i = template(i + 1)
                continue
            if until_brace:
                if c == "{":
                    depth += 1
                elif c == "}":
                    if depth == 0:
                        return i + 1
                    depth -= 1
            i += 1
        return i

    def template(i):
        nonlocal line
        start, start_line = i, line
        while i < n and src[i] != "`":
            if src[i] == "\\":
                i += 2
                continue
            if src[i:i + 2] == "${":
                strings.append((start, start_line, src[start:i]))
                blank(start, i)
                i = scan(i + 2, True)
                start, start_line = i, line
                continue
            if src[i] == "\n":
                line += 1
            i += 1
        strings.append((start, start_line, src[start:i]))
        blank(start, i)
        return i + 1

    scan(0, False)
    return "".join(code), strings, comments


def line_of(src: str, offset: int) -> int:
    return src.count("\n", 0, offset) + 1


def allowed_lines(name: str, comments, problems: list, used: set) -> set:
    """Lines covered by `scan-allow-begin/end:<id>` pairs the ALLOW table knows."""
    lines, open_ = set(), {}
    for ln, text in comments:
        m = re.search(r"scan-allow-(begin|end):(\w+)", text)
        if not m:
            continue
        kind, ident = m.groups()
        if (name, ident) not in ALLOW:
            problems.append(f"{name}:{ln}: scan-allow marker {ident!r} has no ALLOW entry")
        elif kind == "begin":
            open_[ident] = ln
        elif ident in open_:
            lines.update(range(open_.pop(ident), ln + 1))
            used.add((name, ident))
        else:
            problems.append(f"{name}:{ln}: scan-allow-end:{ident} without a begin")
    for ident, ln in open_.items():
        problems.append(f"{name}:{ln}: scan-allow-begin:{ident} is never closed")
    return lines


def scan_source(name: str, src: str, used: set | None = None) -> list:
    """Every rule violation of one mod source, as `name:line: what`."""
    used = used if used is not None else set()
    code, strings, comments = lex(src)
    problems: list = []
    ok = allowed_lines(name, comments, problems, used)
    found = []

    def add(ln, what):
        if ln not in ok:
            found.append(f"{name}:{ln}: {what}")

    for pat, what in CALL_RULES:
        for m in re.finditer(pat, code):
            add(line_of(src, m.start()), what.format(m.group(1) if m.groups() else ""))
    for off, ln, text in strings:
        t = text.strip()
        if t in LITERALS:
            add(ln, f"literal {t!r}: a status, kind, bucket or tag belongs to brain")
        if text in action_keys() and name != "handoffs.js":
            add(ln, f"action key {text!r}: buttons and hand-offs come from the documents")
        if (t in VIEW_IDS or t.startswith("module:")) and name != "registry.js":
            add(ln, f"view id {t!r} outside registry.js")
        for part in STORE_PATH_PARTS:
            if part in text:
                add(ln, f"store path {part!r} in {text!r}: only brain knows the store's layout")
                break
        if "--force" in text:
            add(ln, "--force: a hand-off never forces (§2.6)")
    for m in re.finditer(r"\bimport\b", code):
        stmt = re.compile(r"import\s*(?P<what>[^;'\"]*?)(?:from\s*)?(?P<q>['\"])(?P<mod>[^'\"]+)(?P=q)",
                          re.S).match(src, m.start())
        if not stmt:
            continue
        mod = stmt.group("mod")
        ln = line_of(src, m.start())
        if mod.startswith("./"):
            if ".." in mod:
                add(ln, f"import {mod!r} leaves the mod folder")
        elif mod not in ALLOWED_PACKAGES:
            add(ln, f"import {mod!r}: only herdr, gpui-kit, gpui-base and ./files")
        if mod == "herdr" and name != "data.js":
            names = set(re.findall(r"[A-Za-z_]\w*", stmt.group("what")))
            bad = sorted(names & HERDR_IO)
            if bad:
                add(ln, f"{', '.join(bad)} imported outside data.js")
    for m in re.finditer(r"\b(setShared|shared)\s*\(", code):
        ln = line_of(src, m.start())
        if name != "state.js" and not code[max(0, m.start() - 1):m.start()] == ".":
            add(ln, f"{m.group(1)}() outside state.js")
        arg = re.compile(r"\s*([\"'])([^\"']*)\1").match(src, m.end())
        if name == "state.js" and (not arg or arg.group(2) not in SHARED_KEYS):
            add(ln, f"{m.group(1)}() with a key that is not in the §8.3 list")
    return problems + found


def mod_sources() -> list:
    return sorted(p for d in FOLDERS for p in (MOD / d).glob("*.js"))


class Scanner(unittest.TestCase):
    """The scan finds what it claims to find."""

    def hits(self, src, name="x.js"):
        return scan_source(name, src)

    def test_each_call_rule_fires(self):
        for snippet in ("rows.sort((a, b) => 1);", "rows.filter(Boolean)", "rows.reduce(f, 0)",
                        "new Date()", "daysBetween(a, b)", "localStorage.getItem(k)",
                        "await readTextFile(p)", "require('x')", "import('./x.js')"):
            with self.subTest(snippet):
                self.assertTrue(self.hits(snippet), snippet)

    def test_strings_and_comments_do_not_trigger_call_rules(self):
        self.assertEqual(self.hits('const a = "rows.sort(x) and Date"; // .filter( Date\n'
                                   '/* localStorage */ const b = `Date ${1}`;'), [])

    def test_a_template_expression_is_code(self):
        self.assertTrue(self.hits("const a = `x ${rows.sort(f)} y`;"))

    def test_literals_for_statuses_tags_buckets_and_kinds(self):
        for lit in ("active", "blocked", "person", "series", "projects", "project", "archive",
                    "overdue", "owed_alert", "quiet", "open", "struck", "ok"):
            with self.subTest(lit):
                self.assertTrue(self.hits(f'const s = "{lit}";'))

    def test_view_ids_only_in_the_registry(self):
        self.assertTrue(self.hits('const v = "today";'))
        self.assertTrue(self.hits("const v = 'module:x';"))
        self.assertEqual(scan_source("registry.js", 'const v = "today";'), [])

    def test_store_paths(self):
        for text in ("raw/inbox.md", "~/brain", "/Users/x/brain", ".brain-version", "modules/a.toml"):
            self.assertTrue(self.hits(f'const p = "{text}";'), text)

    def test_imports(self):
        self.assertTrue(self.hits('import x from "../other/x.js";'))
        self.assertTrue(self.hits('import fs from "fs/promises";'))
        self.assertTrue(self.hits('import { exec } from "herdr";'))
        self.assertEqual(scan_source("data.js", 'import { exec } from "herdr";'), [])
        self.assertEqual(self.hits('import { div } from "gpui-kit";\nimport { a } from "./a.js";'), [])
        self.assertTrue(self.hits('import { hc as run } from "herdr";'))

    def test_force(self):
        self.assertTrue(self.hits('hc(["send", "--force", t, "x"])'))

    def test_shared_only_in_state_js_with_listed_keys(self):
        self.assertTrue(self.hits('setShared("brain.focus", x)'))
        self.assertEqual(scan_source("state.js", 'setShared("brain.focus", x); shared("brain.tabs")'), [])
        self.assertTrue(scan_source("state.js", 'setShared("brain.other", x)'))
        self.assertTrue(scan_source("state.js", "setShared(key, x)"))

    def test_the_allow_markers(self):
        body = ("// scan-allow-begin:tone\nconst t = { active: 1, x: \"blocked\" };\n"
                "// scan-allow-end:tone\nconst u = \"blocked\";")
        used: set = set()
        out = scan_source("ui.js", body, used)
        self.assertEqual([h.split(":")[1] for h in out], ["4"])
        self.assertEqual(used, {("ui.js", "tone")})
        self.assertTrue(scan_source("ui.js", "// scan-allow-begin:nope\n// scan-allow-end:nope\n"))
        self.assertTrue(scan_source("ui.js", "// scan-allow-begin:tone\n"))

    def test_the_lexer_keeps_offsets_and_lines(self):
        src = "a = 'x';\n/* c\n d */ b = `p${q.sort(1)}r`;\nc"
        code, strings, comments = lex(src)
        self.assertEqual(len(code), len(src))
        self.assertEqual(code.count("\n"), src.count("\n"))
        self.assertEqual([s[2] for s in strings], ["x", "p", "r"])
        self.assertEqual(scan_source("x.js", src)[0].split(":")[1], "3")


class ModSource(unittest.TestCase):
    def test_the_sources_exist(self):
        names = {p.name for p in mod_sources()}
        for need in ("data.js", "state.js", "registry.js", "view.js", "main.js", "plan.js"):
            self.assertIn(need, names)

    def test_no_source_breaks_a_rule(self):
        used: set = set()
        found = []
        for path in mod_sources():
            found += scan_source(path.name, path.read_text(encoding="utf-8"), used)
        self.assertEqual(found, [])
        self.assertEqual(used, set(ALLOW), "an ALLOW entry no source uses")

    def test_file_names_are_unique_across_the_mod_folders(self):
        """assemble.py puts common/ next to a mod's own files: no name may collide."""
        common = {p.name for p in (MOD / "common").glob("*.js")}
        for d in MODS:
            self.assertEqual(common & {p.name for p in (MOD / d).glob("*.js")}, set(), d)

    def test_every_mod_has_a_main_and_a_valid_mod_json(self):
        for d in MODS:
            self.assertTrue((MOD / d / "main.js").is_file(), d)
            meta = json.loads((MOD / d / "mod.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["place"], "none", d)
        brain = json.loads((MOD / "brain" / "mod.json").read_text(encoding="utf-8"))
        self.assertTrue(brain["focusable"])

    def test_the_palette_has_exactly_open_capture_and_session(self):
        """mod.json cannot be conditional, so no feature-specific entry (design §2.7); the lean build
        has three: open, capture and the session strip. Each runs mod.open on its own overlay mod, and
        nothing else has one."""
        entries = {}
        for d in MODS:
            meta = json.loads((MOD / d / "mod.json").read_text(encoding="utf-8"))
            for e in meta.get("palette", []):
                entries[d] = (e["command"], e["args"])
        self.assertEqual(entries, {"brain-open": ("mod.open", {"name": "brain-open"}),
                                   "brain-capture": ("mod.open", {"name": "brain-capture"}),
                                   "brain-session": ("mod.open", {"name": "brain-session"})})

    def test_the_mod_folders_are_the_ones_the_scan_covers(self):
        """A mod folder added without joining the scan would escape every rule above."""
        have = {p.name for p in MOD.iterdir() if p.is_dir() and (p / "main.js").is_file()}
        self.assertEqual(have, set(MODS))


def sends_without_if(src: str) -> list:
    """Every `hc([... "send" ...])` call of a source that does not name `--if` (a typed hand-off must
    refuse when the status changed since it was read)."""
    code, _strings, _comments = lex(src)
    bad = []
    for m in re.finditer(r"\bhc\s*\(\s*\[", code):
        end = src.index("]", m.end())
        args = src[m.end():end]
        if '"send"' in args and '"--if"' not in args:
            bad.append(line_of(src, m.start()))
    return bad


def string_literals(src: str) -> list:
    return [text for _off, _ln, text in lex(src)[1]]


class ActionRules(unittest.TestCase):
    """The actions package's rules (design v21 §2.6, §3.1, §4.1, §8.3)."""

    def sources(self):
        return {p.name: p.read_text(encoding="utf-8") for p in mod_sources()}

    def test_the_send_check_finds_what_it_claims(self):
        self.assertTrue(sends_without_if('hc(["send", t, text])'))
        self.assertEqual(sends_without_if('hc(["send", "--if", s, t, text])'), [])
        self.assertEqual(sends_without_if('hc(["label", t, pair])'), [])

    def test_hc_send_is_always_called_with_if(self):
        found = {name: sends_without_if(src) for name, src in self.sources().items()}
        self.assertEqual({k: v for k, v in found.items() if v}, {})
        self.assertIn('"send"', self.sources()["data.js"], "the one place that types is data.js")

    def test_notify_is_called_only_by_notices_and_never_reads_a_title(self):
        for name, src in self.sources().items():
            code = lex(src)[0]
            calls = re.findall(r"(?<![.\w])notify\s*\(", code)
            if name == "notices.js":
                self.assertTrue(calls)
                self.assertEqual(re.findall(r"\btitle\b(?!\s*:)", code), [], "notices.js reads a title")
            else:
                self.assertEqual(calls, [], f"{name} posts a notification itself")

    def test_no_source_holds_a_line_template(self):
        """The capture preview substitutes into the forms brain.ui sent (or a module's template): the
        only literals are the two placeholders, in capture.js."""
        for name, src in self.sources().items():
            for text in string_literals(src):
                self.assertNotIn("[[", text, f"{name}: a wikilink literal: {text!r}")
                if name != "capture.js":
                    for ph in ("{text}", "{stem}"):
                        self.assertNotIn(ph, text, f"{name}: {ph} outside the capture preview")
        used = [t for t in string_literals(self.sources()["capture.js"]) if "{" in t]
        self.assertEqual(sorted(set(used)), ["{stem}", "{text}"])

    def action_keys(self) -> set:
        text = (SKILL / "brain.py").read_text(encoding="utf-8")
        keys = set(re.findall(r'_action\(\s*"(\w+)"', text)) | set(re.findall(r'_handoff_action\(\s*"(\w+)"', text))
        keys |= set(load_brain().HANDOFFS)
        return keys

    def test_action_and_hand_off_keys_are_literals_only_in_handoffs_js(self):
        """Enforced by scan_source (so the allow markers apply); here, that it fires and that the set
        is the real one."""
        self.assertTrue({"done", "tick", "drop", "process_inbox", "open", "start"} <= action_keys())
        self.assertTrue(scan_source("view.js", 'const k = "tick";'))
        self.assertEqual(scan_source("handoffs.js", 'const k = "process_inbox";'), [])
        self.assertEqual(scan_source("view.js", 'const k = "next ";'), [])

    def test_every_hand_off_the_mod_names_is_a_brain_template(self):
        text = (MOD / "common" / "handoffs.js").read_text(encoding="utf-8")
        named = set(re.findall(r'key:\s*"(\w+)"', text)) | set(re.findall(r'OPEN_KEY\s*=\s*"(\w+)"', text))
        self.assertEqual(named - set(load_brain().HANDOFFS), set())

    def test_the_only_placeholder_an_argv_has_is_value(self):
        """flow.js fills `{value}` and nothing else: no other brace token in an action's argv."""
        text = (MOD / "common" / "flow.js").read_text(encoding="utf-8")
        self.assertEqual(sorted(set(re.findall(r'"(\{\w+\})"', text))), ["{value}"])

    def test_the_hand_off_placeholders_are_brains(self):
        text = (MOD / "common" / "handoffs.js").read_text(encoding="utf-8")
        m = re.search(r"/\\\{\((.*?)\)\\\}/g", text)
        self.assertTrue(m, "handoffs.js fills no placeholders")
        self.assertEqual(set(m.group(1).split("|")), set(load_brain().HANDOFF_PLACEHOLDERS))


class MinimalStore(unittest.TestCase):
    """A store without a feature has no action for it (design §3.1): the `minimal` fixture's documents
    carry no meeting, topic or review action, so the mod draws no Start button anywhere."""

    def test_no_meeting_review_or_hand_off_action_in_the_minimal_documents(self):
        found = set()

        def walk(node):
            if isinstance(node, dict):
                if "mnemonic" in node and "key" in node:
                    found.add(node["key"])
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)
        for name in ("day-minimal", "page-minimal", "pages-minimal", "ui-minimal"):
            walk(json.loads((HERE / "golden" / f"{name}.json").read_text(encoding="utf-8")))
        self.assertEqual(found & {"start", "topic", "draft"}, set())


class Contracts(unittest.TestCase):
    def majors(self):
        text = (MOD / "common" / "data.js").read_text(encoding="utf-8")
        m = re.search(r"export const MAJORS = (\{.*?\});", text, re.S)
        self.assertTrue(m, "data.js declares no MAJORS")
        return json.loads(re.sub(r",\s*\}", "}", m.group(1)))

    def test_declared_majors_equal_the_registry(self):
        registry = load_brain().CONTRACTS
        majors = self.majors()
        self.assertIn("brain.ui", majors)
        for name, major in majors.items():
            self.assertEqual(registry.get(name), major, name)

    def test_each_declared_contract_has_its_schema_file(self):
        for name, major in self.majors().items():
            self.assertTrue((SKILL / "schemas" / f"{name}.v{major}.json").is_file(), name)

    def test_every_contract_a_renderer_needs_is_declared(self):
        needed = set()
        for path in (MOD / "common").glob("*.js"):
            if path.name != "data.js":
                needed |= set(re.findall(r"[\"'](brain\.[a-z]+)[\"']", path.read_text(encoding="utf-8")))
        needed -= SHARED_KEYS | MOD_COMMANDS        # brain.space and the like are shared() keys; brain.show a command
        self.assertTrue(needed)
        self.assertEqual(needed - set(self.majors()), set())

    def test_the_mod_declares_every_contract_it_renders(self):
        renders = {"brain.ui", "brain.day", "brain.pages", "brain.page", "brain.series", "brain.prep",
                   "brain.meetings", "brain.reviews", "brain.perf", "brain.evidence",
                   "brain.inbox", "brain.module", "brain.write"}
        self.assertEqual(set(self.majors()), renders)


class LeakList(unittest.TestCase):
    """v21's fixed list of leaks from the prototype, over the mod and its docs
    (spelled in pieces, so this file does not trip its own scan)."""

    WORDS = ["brain" + "-proto", "raw/" + "imports", "brain " + "import", "Capture & " + "process",
             "herdr" + "-brain"]

    def files(self):
        files = [p for p in MOD.rglob("*") if p.is_file() and p.suffix in {".js", ".in", ".md", ".json", ".py"}]
        docs = docs_dir()
        if docs is not None and (docs / "brain-space.md").is_file():
            files.append(docs / "brain-space.md")
        return files

    def test_none_of_the_prototype_words_ships(self):
        hits = []
        for path in self.files():
            text = path.read_text(encoding="utf-8")
            for w in self.WORDS:
                if w in text:
                    hits.append(f"{path.name}: {w!r}")
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()

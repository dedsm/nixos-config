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
- `exec` and `hc` are imported only by `data.js`, and `--force` appears nowhere (a hand-off is typed
  whatever the session is doing, but never into a dialog);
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
    ("capture.js", "where_key"): "`inbox` is the key of brain's own `capture.where` sentence for a capture "
                                 "about nothing, not a view",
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
SHARED_KEYS = {"brain.space", "brain.tabs", "brain.focus", "brain.focus.item", "brain.recent", "brain.opened",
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
    """The scan finds what it claims to find: one snippet that breaks each rule and
    one that keeps it."""

    # (rule, file name, source, the lines it reports: [] for none, None for "some")
    SNIPPETS = [
        ("sort over items", "x.js", "rows.sort((a, b) => 1);", None),
        ("filter over items", "x.js", "rows.filter(Boolean)", None),
        ("reduce over items", "x.js", "rows.reduce(f, 0)", None),
        ("Date", "x.js", "new Date()", None),
        ("daysBetween", "x.js", "daysBetween(a, b)", None),
        ("localStorage", "x.js", "localStorage.getItem(k)", None),
        ("reading a store file", "x.js", "await readTextFile(p)", None),
        ("require", "x.js", "require('x')", None),
        ("dynamic import", "x.js", "import('./x.js')", None),
        ("eval", "x.js", "eval(src)", None),
        ("call rules skip strings and comments", "x.js",
         'const a = "rows.sort(x) and Date"; // .filter( Date\n'
         '/* localStorage */ const b = `Date ${1}`;', []),
        ("a template expression is code", "x.js", "const a = `x ${rows.sort(f)} y`;", None),
        *((f"literal {lit!r}", "x.js", f'const s = "{lit}";', None)
          for lit in ("active", "person", "projects", "project", "overdue", "open")),
        ("a word that is no literal", "x.js", 'const s = "next ";', []),
        ("a view id outside the registry", "x.js", 'const v = "today";', None),
        ("a module view id outside the registry", "x.js", "const v = 'module:x';", None),
        ("a view id in the registry", "registry.js", 'const v = "today";', []),
        *((f"store path {text!r}", "x.js", f'const p = "{text}";', None)
          for text in ("raw/inbox.md", "~/brain", "/Users/x/brain", ".brain-version",
                       "modules/a.toml")),
        ("an import that leaves the folder", "x.js", 'import x from "../other/x.js";', None),
        ("an import of another package", "x.js", 'import fs from "fs/promises";', None),
        ("herdr's exec outside data.js", "x.js", 'import { exec } from "herdr";', None),
        ("herdr's hc renamed outside data.js", "x.js", 'import { hc as run } from "herdr";', None),
        ("herdr's exec in data.js", "data.js", 'import { exec } from "herdr";', []),
        ("the allowed imports", "x.js",
         'import { div } from "gpui-kit";\nimport { a } from "./a.js";', []),
        ("--force", "x.js", 'hc(["send", "--force", t, "x"])', None),
        ("setShared outside state.js", "x.js", 'setShared("brain.focus", x)', None),
        ("the listed shared keys in state.js", "state.js",
         'setShared("brain.focus", x); shared("brain.tabs")', []),
        ("an unlisted shared key", "state.js", 'setShared("brain.other", x)', None),
        ("a shared key that is not a literal", "state.js", "setShared(key, x)", None),
        ("an action key outside handoffs.js", "view.js", 'const k = "tick";', None),
        ("an action key in handoffs.js", "handoffs.js", 'const k = "process_inbox";', []),
        ("the allow markers cover their lines only", "ui.js",
         '// scan-allow-begin:tone\nconst t = { active: 1, x: "blocked" };\n'
         '// scan-allow-end:tone\nconst u = "blocked";', [4]),
        ("a marker with no ALLOW entry", "ui.js",
         "// scan-allow-begin:nope\n// scan-allow-end:nope\n", None),
        ("a marker never closed", "ui.js", "// scan-allow-begin:tone\n", None),
        ("the line of a hit after a comment and a template", "x.js",
         "a = 'x';\n/* c\n d */ b = `p${q.sort(1)}r`;\nc", [3]),
    ]

    def test_each_rule_on_a_snippet_that_breaks_it_and_one_that_keeps_it(self):
        for rule, name, src, lines in self.SNIPPETS:
            with self.subTest(rule):
                hits = scan_source(name, src)
                if lines is None:
                    self.assertTrue(hits, f"{rule}: no hit in {src!r}")
                else:
                    self.assertEqual([int(h.split(":")[1]) for h in hits], lines, hits)

    def test_the_lexer_keeps_offsets_and_lines_and_the_markers_count_as_used(self):
        src = "a = 'x';\n/* c\n d */ b = `p${q.sort(1)}r`;\nc"
        code, strings, comments = lex(src)
        self.assertEqual(len(code), len(src))
        self.assertEqual(code.count("\n"), src.count("\n"))
        self.assertEqual([s[2] for s in strings], ["x", "p", "r"])
        used: set = set()
        scan_source("ui.js", "// scan-allow-begin:tone\nconst t = 1;\n// scan-allow-end:tone\n",
                    used)
        self.assertEqual(used, {("ui.js", "tone")})


class ModSource(unittest.TestCase):
    def test_no_source_breaks_a_rule(self):
        used: set = set()
        found = []
        for path in mod_sources():
            found += scan_source(path.name, path.read_text(encoding="utf-8"), used)
        self.assertEqual(found, [])
        self.assertEqual(used, set(ALLOW), "an ALLOW entry no source uses")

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
        with self.subTest("a mod folder added without joining the scan would escape every rule"):
            have = {p.name for p in MOD.iterdir() if p.is_dir() and (p / "main.js").is_file()}
            self.assertEqual(have, set(MODS))
        with self.subTest("the sources exist"):
            names = {p.name for p in mod_sources()}
            for need in ("data.js", "state.js", "registry.js", "view.js", "main.js", "plan.js"):
                self.assertIn(need, names)
        with self.subTest("file names are unique across the mod folders"):
            # assemble.py puts common/ next to a mod's own files: no name may collide
            common = {p.name for p in (MOD / "common").glob("*.js")}
            for d in MODS:
                self.assertEqual(common & {p.name for p in (MOD / d).glob("*.js")}, set(), d)
        with self.subTest("every mod has a main and a valid mod.json"):
            for d in MODS:
                self.assertTrue((MOD / d / "main.js").is_file(), d)
                meta = json.loads((MOD / d / "mod.json").read_text(encoding="utf-8"))
                self.assertEqual(meta["place"], "none", d)
            brain = json.loads((MOD / "brain" / "mod.json").read_text(encoding="utf-8"))
            self.assertTrue(brain["focusable"])

def string_literals(src: str) -> list:
    return [text for _off, _ln, text in lex(src)[1]]


class ActionRules(unittest.TestCase):
    """The actions package's rules (design v21 §2.6, §3.1, §4.1, §8.3)."""

    def sources(self):
        return {p.name: p.read_text(encoding="utf-8") for p in mod_sources()}

    def test_hc_send_is_never_forced(self):
        """A hand-off is typed whatever the session is doing (a busy agent queues it), but never with
        --force: hc refuses a program blocked on a dialog, and a hand-off must not answer one."""
        for name, src in self.sources().items():
            self.assertNotIn("--force", src, name)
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
        """capture.js shows a module's template filled with the text, and brain's `capture.where` sentence
        with a title or module name put in: the only placeholders in any literal."""
        for name, src in self.sources().items():
            for text in string_literals(src):
                self.assertNotIn("[[", text, f"{name}: a wikilink literal: {text!r}")
                if name != "capture.js":
                    for ph in ("{text}", "{title}", "{module}"):
                        self.assertNotIn(ph, text, f"{name}: {ph} outside the capture dialog")
        used = [t for t in string_literals(self.sources()["capture.js"]) if "{" in t]
        self.assertEqual(sorted(set(used)), ["{module}", "{text}", "{title}"])

    def test_action_and_hand_off_keys_are_literals_only_in_handoffs_js(self):
        """Enforced by scan_source (so the allow markers apply; Scanner shows it fires); here, that
        the set is the real one."""
        self.assertTrue({"done", "tick", "drop", "process_inbox", "open", "start"} <= action_keys())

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

#!/usr/bin/env python3
"""brain — deterministic frontmatter tooling for the ~/brain tracking store.

This is the single source of truth for the store's schema and the only thing
that should ever write page frontmatter. It is Nix-managed and shipped from
nixos-config alongside the brain skill; do NOT edit the deployed copy. See the
governance note in ~/brain/AGENTS.md before changing any rule here.

Subcommands:
  check     validate frontmatter + internal links + state readings (exits
            non-zero on errors; --staged gates only the lines a commit adds)
  reindex   regenerate index.md's generated region and the people/orgs
            directories' generated "Where they appear" column from the pages
  q         structured query over frontmatter (status/overdue/stale/tag/kind,
            --under PAGE for everything below a page through `parent`)
  links     lint internal links (broken/ambiguous wikilinks are errors, relative
            markdown paths warn); --to PAGE lists the pages linking to PAGE
  mv        move/rename a page and rewrite [[references]] across the store
            (--event adopts an authored note filed in raw/ as an event page)
  review    read-only briefing: goals, focus, attention, blocked, overdue, unverified, dstask
  new       create a schema-perfect page in the right bucket
  set       set one frontmatter field (validated), stamping dates
  unset     remove one optional frontmatter field (never a required one)
  done      mark a page done (status=done, finished=today)
  normalize repair-on-drift: canonicalise status/kind/tags in place
  capture   append a timestamped entry to raw/inbox.md (or a raw file from stdin)
  log       prepend a dated activity entry to log.md (date from the system clock)
  rotate-log  move log.md's older tail into log-archive/YYYY.md (mechanical)
  health    one-line store vitals; exits non-zero when something needs attention
  sync      mechanical template refresh + stamp (stops before stamping when a
            registered judgment migration is pending — finish via /brain --sync)
  version   print CLI/store template version; --stamp writes .brain-version
  today     print today's date from the system clock (never infer it from the corpus)
  where     which page a directory's project belongs to (tracked / ignored /
            snoozed / undecided); --hook prints what a session should be told
  track     claim the current repo/directory for a page (`repos:` frontmatter)
  ignore    never ask about this repo/directory again (workspaces.md)
  snooze    ask again about this repo/directory in N days (workspaces.md)
  commit    commit ONLY the given paths (+ this session's log entry) — several
            agent sessions may be editing the store at once; the message is
            generated from the staged paths unless -m is given
  hooks     install (--install) or verify (--check) the store's commit hooks
  hook      what git's hooks run: `brain hook pre-commit | post-commit`
  init      scaffold a store from the template (never commits)

The commit hooks (pre-commit gate + post-commit auto-push) are shims written by
`brain hooks --install`, each calling `brain hook <name>`: the logic lives here, and
the nixos-config activation re-installs the shims on every rebuild so they name the
current CLI.

All dates come from the system clock, never from page/log content: the writers stamp
created/updated/started/finished automatically, `log` dates entries, and `today` is the
authoritative "now" for any date a caller must supply by hand. Tests move the clock with
BRAIN_TODAY/BRAIN_NOW, honoured only with BRAIN_TEST=1 (see _clock); the gate and
`commit` refuse while a test clock is set.

Stdlib only, on purpose: no runtime dependencies to wire through Nix.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import io
import os
import re
import shlex
import shutil
import string
import subprocess
import sys
import tempfile
from pathlib import Path

# --------------------------------------------------------------------------
# Schema — the machine-readable source of truth (Layer 1).
# The prose mirror lives in ~/brain/AGENTS.md; both change together, via the
# Nix skill only. See the governance note there.
# --------------------------------------------------------------------------

TEMPLATE_VERSION = 19     # bump with templates/AGENTS.md; `.brain-version` mirrors it
VERSION_FILE = ".brain-version"

# `goal` is the quarterly outcomes layer: 3-5 live at a time, due = quarter
# end, children linked via the existing `parent` field. Deliberately no new
# fields or verbs — goals ride the schema as-is, and review/health derive the
# rollup (milestones, orphaned/stalled) at read time.
KINDS = ["goal", "initiative", "project", "area", "resource", "moc"]
STATUSES = ["idea", "planned", "active", "blocked", "done", "archived"]
# Deliberately three states, not a priority ladder: `focus` = hands-on now,
# `tracking` = watching someone else's work, absent = ordinary active work.
# A four-value ladder rots faster than it informs.
ATTENTIONS = ["focus", "tracking"]
REQUIRED = ["title", "kind", "status", "created", "updated"]
DATE_FIELDS = ["created", "updated", "started", "finished", "due", "verified"]
LIST_FIELDS = ["tags", "links", "repos"]
# Canonical serialisation order. Unknown keys are preserved and emitted after.
FIELD_ORDER = [
    "title", "kind", "status", "attention", "progress", "next", "owner",
    "created", "updated", "verified", "started", "finished", "due",
    "summary", "parent", "source", "sha256", "repos", "tags", "links",
]

# Kinds with a timeline: only these warn about missing started/finished. An
# `area`/`moc`/`resource` is active without ever having "started".
TIMELINE_KINDS = {"goal", "initiative", "project"}
# Kinds that carry work, and so can be stale, blocked, overdue or unverified.
WORK_KINDS = {"goal", "initiative", "project", "area"}
# Statuses that imply motion — the only ones staleness/verification apply to.
LIVE_STATUSES = {"active", "blocked"}
# Pages tagged this are cataloged by the people MOC, not by index.md — see the
# People section of AGENTS.md. They are still validated and still queryable.
PERSON_TAG = "person"
# v16: the same treatment for three more page shapes, each a `kind: resource`
# with a tag and its own skeleton (`brain new resource <slug> --<shape>`):
#   org     a company/organisation — cataloged by mocs/orgs.md, whose "Where
#           they appear" column is generated exactly like people.md's;
#   event   a dated, point-in-time note you wrote for yourself (a call script,
#           meeting notes, negotiation prep) — reached from its `parent`, never
#           from the index;
#   digest  the compiled reading of one heavy raw/ file, pinned to it by
#           `source` + `sha256`, so the agent reads a page instead of 190 KB.
# All four are out of index.md (it would otherwise grow by one line per
# person, company, call and document) and remain validated and queryable.
ORG_TAG = "org"
EVENT_TAG = "event"
DIGEST_TAG = "digest"
CATALOGUED_ELSEWHERE = {PERSON_TAG, ORG_TAG, EVENT_TAG, DIGEST_TAG}
# A raw/ markdown file at least this big wants a digest page: below it, reading
# the source is cheaper than maintaining a second copy of its meaning.
DIGEST_MIN_BYTES = 16 * 1024
# `summary` is a one-line catalog description; past this it has become a changelog.
SUMMARY_MAX = 200
# Scaffold pages ship from the Nix template with this sentinel where a real date
# belongs (the template is a static copy — it can't know the seeding date).
# `normalize` restamps it, and `brain init` runs normalize right after copying
# the template.
SCAFFOLD_DATE = "1970-01-01"

# kind -> bucket directory used by `new` and for scope.
KIND_BUCKET = {
    "goal": "goals",
    "initiative": "projects",
    "project": "projects",
    "area": "areas",
    "resource": "resources",
    "moc": "mocs",
}

# Buckets whose top-level .md pages MUST carry valid frontmatter.
REQUIRED_BUCKETS = ["goals", "projects", "areas", "mocs", "archive"]
# Buckets where frontmatter is validated only if present (mixed reference material).
OPTIONAL_BUCKETS = ["resources"]

# status synonyms mapped to canonical values by `normalize`.
STATUS_SYNONYMS = {
    "in-progress": "active", "in_progress": "active", "wip": "active",
    "todo": "planned", "to-do": "planned", "backlog": "planned",
    "complete": "done", "completed": "done", "finished": "done",
    "cancelled": "archived", "canceled": "archived", "dormant": "archived",
}
# A tracked decision is a project page: the decision text itself belongs in
# its external system of record; the brain page follows the rollout.
KIND_SYNONYMS = {"decision": "project", "note": "resource", "reference": "resource"}

# --------------------------------------------------------------------------
# Tracker links — what makes a page "the tracker also holds this".
#
# The manual is deliberately workspace-agnostic about WHICH tracker (that
# follows the active workspace's rules), but `progress` has to know whether a
# system of record exists for the page's standings, so the CLI needs a
# concrete test. Two signals, either one sufficient:
#   * a `links:` URL on a pure tracker host — anything there is an issue view;
#   * a `links:` URL on a forge, but only on an issue/PR/milestone path (a bare
#     repo link is a code pointer, not a tracker reference);
#   * a `links:` entry written in the manual's documented issue-key form
#     ("ISSUE-123 https://…"), which covers a tracker not listed here.
# Extend TRACKER_HOSTS rather than loosening the forge paths.
# --------------------------------------------------------------------------
TRACKER_HOSTS = ("linear.app", "atlassian.net", "app.asana.com",
                 "app.shortcut.com", "trello.com", "youtrack.cloud")
FORGE_HOSTS = ("github.com", "gitlab.com", "codeberg.org")
FORGE_ISSUE_PATH = re.compile(r"/(?:issues|pull|merge_requests|milestone)s?/")
ISSUE_KEY_ENTRY = re.compile(r"^[A-Z]{2,5}-\d{1,5}\b")

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
GEN_BEGIN = "<!-- BEGIN generated: run `brain reindex` — hand edits here are overwritten -->"
GEN_END = "<!-- END generated -->"


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def brain_dir() -> Path:
    return Path(os.environ.get("BRAIN_DIR", str(Path.home() / "brain")))


# --------------------------------------------------------------------------
# The clock, the random source and the subprocess wrapper — one of each.
#
# Every date the CLI writes or compares comes from _today()/_now(); nothing
# else reads the system clock (a test enforces it). Tests pin the clock with
# BRAIN_TODAY (YYYY-MM-DD) and/or BRAIN_NOW (ISO date-time), and seed the one
# random source with BRAIN_TEST_SEED — all three honoured ONLY with
# BRAIN_TEST=1, because a writer would otherwise stamp a fake date into a
# file committed later. For the same reason every commit the CLI makes
# refuses while any of them is set (TEST_CLOCK_VARS), unless the fixture also
# sets BRAIN_TEST_ALLOW_COMMIT=1: the gate (`check --staged`), `brain sync`
# before it writes anything, and `_run` itself for any git verb that records
# a commit (GIT_COMMIT_VERBS), so no later verb can slip past.
# --------------------------------------------------------------------------

TEST_CLOCK_VARS = ("BRAIN_TEST", "BRAIN_TODAY", "BRAIN_NOW", "BRAIN_TEST_SEED")
# git subcommands that create commits; `_run` refuses them under a test clock.
GIT_COMMIT_VERBS = frozenset({"commit", "commit-tree", "merge", "cherry-pick", "revert",
                              "rebase", "pull", "am"})
# The time of day `_now()` reports when only BRAIN_TODAY is set: fixed, so
# every time-of-day value under the test clock is deterministic.
TEST_TIME_OF_DAY = datetime.time(12, 0)
_CLOCK: dict | None = None
_RANDOM = None


def _clock() -> dict:
    """The override in force, worked out once per process: {"today": date |
    None, "now": datetime | None}. Warns about ignored variables, announces an
    active override on stderr once, and dies on a malformed or inconsistent one."""
    global _CLOCK
    if _CLOCK is not None:
        return _CLOCK
    clock = {"today": None, "now": None}
    if os.environ.get("BRAIN_TEST") != "1":
        for var in ("BRAIN_TODAY", "BRAIN_NOW", "BRAIN_TEST_SEED"):
            if os.environ.get(var):
                print(f"brain: {var} ignored (set BRAIN_TEST=1)", file=sys.stderr)
        _CLOCK = clock
        return clock
    raw_today = os.environ.get("BRAIN_TODAY")
    raw_now = os.environ.get("BRAIN_NOW")
    if raw_today:
        if not is_valid_date(raw_today):
            die(f"BRAIN_TODAY={raw_today!r} is not a YYYY-MM-DD date")
        clock["today"] = datetime.date.fromisoformat(raw_today)
    if raw_now:
        try:
            now = datetime.datetime.fromisoformat(raw_now)
        except ValueError:
            die(f"BRAIN_NOW={raw_now!r} is not an ISO date-time (YYYY-MM-DDTHH:MM)")
        if now.tzinfo is not None:  # the CLI works in local time
            now = now.astimezone().replace(tzinfo=None)
        clock["now"] = now
    if clock["today"] and clock["now"] and clock["now"].date() != clock["today"]:
        die(f"BRAIN_TODAY and BRAIN_NOW disagree ({clock['today'].isoformat()} vs "
            f"{clock['now'].date().isoformat()})")
    _CLOCK = clock
    if clock["today"] or clock["now"]:
        shown = (clock["today"] or clock["now"].date()).isoformat()
        print(f"brain: clock overridden (BRAIN_TEST=1, today = {shown})", file=sys.stderr)
    return clock


def _now() -> datetime.datetime:
    """Local date and time. BRAIN_NOW under BRAIN_TEST=1; with only BRAIN_TODAY
    set, that date at a fixed 12:00 (TEST_TIME_OF_DAY), never the real time."""
    clock = _clock()
    if clock["now"] is not None:
        return clock["now"]
    if clock["today"] is not None:
        return datetime.datetime.combine(clock["today"], TEST_TIME_OF_DAY)
    return datetime.datetime.now()


def _today() -> datetime.date:
    clock = _clock()
    return clock["today"] if clock["today"] is not None else _now().date()


def today() -> str:
    return _today().isoformat()


def _random():
    """The one random source (WP7's neutral IDs draw from it): `secrets`, or a
    seeded generator under BRAIN_TEST=1 with BRAIN_TEST_SEED."""
    global _RANDOM
    if _RANDOM is None:
        seed = os.environ.get("BRAIN_TEST_SEED") if os.environ.get("BRAIN_TEST") == "1" else None
        if seed:
            import random  # noqa: PLC0415
            _RANDOM = random.Random(seed)
        else:
            import secrets  # noqa: PLC0415
            _RANDOM = secrets.SystemRandom()
    return _RANDOM


def _refuse_test_clock() -> None:
    """No commit is recorded under a test clock or seed (see the block above)."""
    found = [v for v in TEST_CLOCK_VARS if os.environ.get(v)]
    if found and os.environ.get("BRAIN_TEST_ALLOW_COMMIT") != "1":
        die(f"test clock set: refusing to commit ({', '.join(found)} set; unset "
            f"{'it' if len(found) == 1 else 'them'} — only test fixtures add "
            "BRAIN_TEST_ALLOW_COMMIT=1)")


class RunResult:
    """What _run returns: unpacks as (state, stdout, detail) — state `ok`,
    `unavailable` (missing binary, OS error, non-zero exit) or `timeout` — and
    also carries `returncode` (None unless the process exited) and `stderr`
    for the git callers that need them."""

    __slots__ = ("state", "stdout", "detail", "returncode", "stderr")

    def __init__(self, state, stdout, detail, returncode=None, stderr=""):
        self.state, self.stdout, self.detail = state, stdout, detail
        self.returncode, self.stderr = returncode, stderr

    def __iter__(self):
        return iter((self.state, self.stdout, self.detail))

    def __repr__(self):
        return f"RunResult({self.state!r}, rc={self.returncode!r}, detail={self.detail!r})"


def _git_verb(cmd: list) -> str | None:
    """The subcommand of a git command line (`git -C d -c k=v commit …` →
    `commit`); None when `cmd` is not git."""
    if not cmd or Path(str(cmd[0])).name != "git":
        return None
    args = iter(cmd[1:])
    for a in args:
        a = str(a)
        if a in ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"):
            next(args, None)
        elif not a.startswith("-"):
            return a
    return None


def _run(cmd: list, timeout: float | None = None, *, input_text: str | None = None,
         env: dict | None = None) -> RunResult:
    """The one subprocess call in the CLI (a test enforces it). A timeout is
    reported as `timeout`, never as empty output. Every git verb that records
    a commit passes here, so this is where the test clock is refused."""
    if _git_verb(cmd) in GIT_COMMIT_VERBS:
        _refuse_test_clock()
    try:
        p = subprocess.run(cmd, input=input_text, capture_output=True, text=True,
                           timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return RunResult("timeout", "", f"{cmd[0]}: timed out after {timeout}s")
    except (FileNotFoundError, NotADirectoryError):
        return RunResult("unavailable", "", f"{cmd[0]}: not found")
    except OSError as e:
        return RunResult("unavailable", "", f"{cmd[0]}: {e.strerror or e}")
    if p.returncode == 0:
        return RunResult("ok", p.stdout, "", 0, p.stderr)
    first = next((ln.strip() for ln in p.stderr.splitlines() if ln.strip()), "")
    return RunResult("unavailable", p.stdout, first or f"{cmd[0]}: exit {p.returncode}",
                     p.returncode, p.stderr)


def is_valid_date(value: str) -> bool:
    if not DATE_RE.match(value):
        return False
    try:
        datetime.date.fromisoformat(value)
        return True
    except ValueError:
        return False


def slug_of(path: Path) -> str:
    return path.stem


def rel(path: Path) -> str:
    """Path relative to the store, tolerant of symlinked/relative inputs."""
    try:
        return str(path.resolve().relative_to(brain_dir().resolve()))
    except ValueError:
        return str(path)


# --------------------------------------------------------------------------
# Frontmatter parse / serialise
# --------------------------------------------------------------------------

class Page:
    """A markdown page: ordered frontmatter fields + the body after it."""

    def __init__(self, path: Path, fields: dict, order: list, body: str, has_fm: bool):
        self.path = path
        self.fields = fields      # key -> str | list[str]
        self.order = order        # original key order (for unknown-key stability)
        self.body = body          # everything after the closing ---
        self.has_fm = has_fm

    @property
    def slug(self) -> str:
        return slug_of(self.path)


def parse_page(path: Path, text: str | None = None) -> Page:
    """`text` overrides the file's content — the gate passes the staged blob."""
    if text is None:
        text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return Page(path, {}, [], text, has_fm=False)
    end = text.find("\n---", 3)
    if end == -1:
        return Page(path, {}, [], text, has_fm=False)
    fm = text[4:end]
    # body starts after the closing '---' line
    rest = text[end + 4:]
    if rest.startswith("\n"):
        rest = rest[1:]

    fields: dict = {}
    order: list = []
    lines = fm.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        m = re.match(r"^([A-Za-z0-9_]+):\s?(.*)$", line)
        if not m:
            i += 1
            continue
        key, val = m.group(1), m.group(2)
        if val == "" and i + 1 < len(lines) and re.match(r"^\s*-\s+", lines[i + 1]):
            # block list
            items = []
            i += 1
            while i < len(lines) and re.match(r"^\s*-\s+", lines[i]):
                items.append(_unquote(lines[i].split("-", 1)[1].strip()))
                i += 1
            fields[key] = items
            order.append(key)
            continue
        if val.startswith("[") and val.endswith("]"):
            inner = val[1:-1].strip()
            items = [_unquote(x.strip()) for x in inner.split(",")] if inner else []
            fields[key] = items
        else:
            fields[key] = _unquote(val.strip())
        order.append(key)
        i += 1
    return Page(path, fields, order, rest, has_fm=True)


def _unquote(s: str) -> str:
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        return s[1:-1]
    return s


def _needs_quote(s: str) -> bool:
    return bool(s) and (s[0] in "\"'#[]{}>|*&!%@`" or ":" in s or s.strip() != s)


def _emit_scalar(s: str) -> str:
    return f'"{s}"' if _needs_quote(s) else s


def serialize(page: Page) -> str:
    keys = [k for k in FIELD_ORDER if k in page.fields]
    keys += [k for k in page.order if k not in keys and k in page.fields]
    out = ["---"]
    for k in keys:
        v = page.fields[k]
        if isinstance(v, list):
            if k == "tags":
                out.append(f"{k}: [{', '.join(_emit_scalar(x) for x in v)}]")
            elif not v:
                # Empty block-list → inline "[]" so it round-trips as a list
                # (a bare "links:" reads back as a non-list and check() rejects it).
                out.append(f"{k}: []")
            else:
                out.append(f"{k}:")
                for item in v:
                    out.append(f'  - "{item}"' if _needs_quote(item) else f"  - {item}")
        else:
            out.append(f"{k}: {_emit_scalar(v)}")
    out.append("---")
    body = page.body
    return "\n".join(out) + "\n" + ("" if body.startswith("\n") else "\n") + body


def write_page(page: Page) -> None:
    page.path.write_text(serialize(page), encoding="utf-8")


# --------------------------------------------------------------------------
# Page discovery
# --------------------------------------------------------------------------

def bucket_pages(bucket: str) -> list:
    # Recursive: nested material (e.g. resources/scripts/README.md) carries
    # frontmatter too, and used to sit outside the gate entirely — invisible to
    # check, q and reindex, which is why stores grew hand-maintained file lists.
    d = brain_dir() / bucket
    if not d.is_dir():
        return []
    return sorted(p for p in d.rglob("*.md") if p.is_file())


def all_pages(require_only: bool = False) -> list:
    buckets = REQUIRED_BUCKETS + ([] if require_only else OPTIONAL_BUCKETS)
    out = []
    for b in buckets:
        out.extend(bucket_pages(b))
    return out


class StagedTreeError(Exception):
    """The git index could not be read. Whatever reads it to gate or rewrite
    the store fails closed on this: an empty list would lint nothing and pass."""


def _git_failure(verb: str, r: RunResult) -> str:
    """One line naming a failed git call: its last stderr line (git puts the
    `fatal:` summary last), else the run's own detail."""
    last = next((ln.strip() for ln in reversed(r.stderr.splitlines()) if ln.strip()), "")
    return f"git {verb}: {last or r.detail}"


def _tracked_files(*buckets: str) -> list:
    """Store-relative `.md` paths the git index holds under the given
    directories (the page buckets by default). Raises StagedTreeError on git
    trouble: [] would look like an empty store."""
    r = _git_store("ls-files", "--cached", "-z", "--",
                   *(buckets or REQUIRED_BUCKETS + OPTIONAL_BUCKETS))
    if r.state != "ok":
        raise StagedTreeError(_git_failure("ls-files", r))
    return sorted(x for x in r.stdout.split("\0") if x.endswith(".md"))


def _pages_at(source: str = "worktree") -> list:
    """Every page in the buckets, parsed, from the working tree or from the git
    index (`source="index"`: what a commit would record; untracked drafts are
    out, unstaged edits are not seen). Each Page's `path` is its place in the
    store either way, so `rel(page.path)` is the store-relative path.

    Working tree: an unreadable file is skipped, as health/check report it.
    Index: the gate reads it, so any failure (git, a smudge filter, a page that
    cannot be read or decoded) raises StagedTreeError rather than dropping
    pages from the lint. WP8: this is the second `checkout-index` writer next
    to _reindex_staged; both put smudged plaintext under .git/, and both must
    move to the in-memory staged blobs before encryption lands."""
    out = []
    if source == "worktree":
        for path in all_pages():
            try:
                out.append(parse_page(path))
            except (OSError, UnicodeDecodeError):
                continue
        return out
    if source != "index":
        raise ValueError(f"unknown page source: {source}")
    relps = _tracked_files()
    if not relps:
        return out
    store = brain_dir()
    tmp = Path(tempfile.mkdtemp(prefix="brain-pages-", dir=store / ".git"))
    try:
        r = _git_store("checkout-index", "-z", "--stdin", f"--prefix={tmp}/",
                       input_text="\0".join(relps) + "\0")
        if r.state != "ok":
            raise StagedTreeError(_git_failure("checkout-index", r))
        for relp in relps:
            try:
                out.append(parse_page(store / relp, (tmp / relp).read_text(encoding="utf-8")))
            except (OSError, UnicodeDecodeError) as e:
                raise StagedTreeError(f"{relp}: {e}") from e
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def page_ref(page: "Page", ambiguous: frozenset = frozenset()) -> str:
    """Wikilink target: bare slug for a top-level page, path for a nested one.
    `ambiguous` (duplicated stems, see _dup_stems) forces the path form — a
    generated file must never emit a bare link the gate would then reject."""
    r = rel(page.path)
    parts = Path(r).parts
    if len(parts) <= 2 and page.slug not in ambiguous:
        return page.slug
    return r[: -len(".md")]


def _dup_stems() -> frozenset:
    """Filename stems shared by more than one store file. `new` and `mv`
    refuse to mint these, but a hand-created file or a two-machine merge still
    can — and the generators must stay unambiguous regardless."""
    seen: dict = {}
    for p in _store_md_files():
        seen[p.stem] = seen.get(p.stem, 0) + 1
    return frozenset(s for s, n in seen.items() if n > 1)


def has_tag(page: "Page", tag: str) -> bool:
    return tag in (page.fields.get("tags") or [])


def is_catalogued_elsewhere(page: "Page") -> bool:
    """Person, org, event and digest pages: out of index.md, see CATALOGUED_ELSEWHERE."""
    return bool(CATALOGUED_ELSEWHERE & set(page.fields.get("tags") or []))


def _ref_target(value: str) -> str:
    """The target of a single-reference field ("[[x]]", "[[a/b|label]]", bare)."""
    v = str(value or "").strip().strip("[]").strip()
    return v.split("#")[0].split("|")[0].strip()


def _raw_file(ref: str) -> Path | None:
    """The raw/ markdown file a `source` ref names, or None. Path form
    ("raw/2026-11-03-x") or a bare stem looked up inside raw/ only."""
    t = _ref_target(ref).removesuffix(".md")
    if not t:
        return None
    raw = brain_dir() / "raw"
    if "/" in t:
        cand = brain_dir() / (t + ".md")
        try:
            cand.resolve().relative_to(raw.resolve())
        except ValueError:
            return None
        return cand if cand.is_file() else None
    hits = [p for p in raw.rglob(f"{t}.md") if p.is_file()] if raw.is_dir() else []
    return hits[0] if len(hits) == 1 else None


def sha256_of(path: Path) -> str:
    import hashlib  # noqa: PLC0415 — only the digest paths pay the import
    return hashlib.sha256(path.read_bytes()).hexdigest()


def days_since(iso: str) -> int | None:
    if not iso or not is_valid_date(str(iso)):
        return None
    return (_today() - datetime.date.fromisoformat(str(iso))).days


def resolve_page(ref: str) -> Path:
    """Resolve a page by slug, relative path, or absolute path. Files only —
    a directory is never a page (and half the verbs would corrupt one)."""
    p = Path(ref)
    if p.is_absolute() and p.is_file():
        return p
    cand = brain_dir() / ref
    if cand.is_file():
        return cand
    if not ref.endswith(".md"):
        cand = brain_dir() / (ref + ".md")
        if cand.is_file():
            return cand
    matches = [pg for pg in all_pages() if pg.stem == slug_of(Path(ref))]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        die(f"no page matching '{ref}'")
    die(f"ambiguous ref '{ref}': {', '.join(str(m.relative_to(brain_dir())) for m in matches)}")


def die(msg: str, code: int = 1):
    print(f"brain: {msg}", file=sys.stderr)
    sys.exit(code)


# --------------------------------------------------------------------------
# Links — the store's link model
#
# Internal vs external is the load-bearing distinction:
#   internal — [[wikilinks]]: bare slug (resolved store-wide by filename) or
#              store-relative path ([[resources/scripts/deploy]]). The one
#              sanctioned internal form, therefore checkable and checked: a
#              broken or ambiguous one is an ERROR (gate-blocking via check).
#   external — anything with a scheme (https://…, mailto:, dstask:6, …).
#              Never resolved, never rewritten, never an error.
# A relative markdown path ([text](../repo/doc.md)) is neither: it silently
# breaks when either side moves and the linter can't vouch for it. Always a
# WARNING — make it a [[wikilink]] (internal) or a full URL (external).
# --------------------------------------------------------------------------

# Wikilink target; the anchor (#…) and label (|…) are consumed but not captured.
WIKILINK_RE = re.compile(r"\[\[([^\]|\n#]+)(?:#[^\]|\n]*)?(?:\|[^\]\n]*)?\]\]")
# Markdown link target; (?<!!) skips images.
MD_LINK_RE = re.compile(r"(?<!!)\[[^\]\n]*\]\(<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\)")
SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")

# Sources the linter never reads: the manual and README carry intentional
# example links ([[page]], [[hub]]); log*.md is append-only history whose links
# may legitimately outlive their targets; raw/ is immutable by definition.
_LINT_EXEMPT_FILES = {"AGENTS.md", "CLAUDE.md", "README.md", "log.md"}
_LINT_EXEMPT_DIRS = ("raw", "log-archive")


def _verbatim_spans(text: str) -> list:
    """(start, end) spans of code fences, HTML comments and inline code — the
    regions that are never links. The linter and mv's rewriter share this, so
    a quoted example neither lints nor gets rewritten. Fences follow
    CommonMark: ``` or ~~~, closer same char and at least as long with nothing
    after it, an unclosed fence runs to EOF."""
    spans = []
    pos, fence, fence_start = 0, None, 0
    for line in text.split("\n"):
        m = re.match(r" {0,3}(`{3,}|~{3,})", line)
        if fence is None:
            if m:
                fence = (m.group(1)[0], len(m.group(1)))
                fence_start = pos
        elif m and m.group(1)[0] == fence[0] and len(m.group(1)) >= fence[1] \
                and not line[m.end():].strip():
            spans.append((fence_start, pos + len(line)))
            fence = None
        pos += len(line) + 1
    if fence is not None:
        spans.append((fence_start, len(text)))

    def outside(i):
        return not any(s <= i < e for s, e in spans)

    for pat, flags in ((r"<!--.*?-->", re.S), (r"`[^`\n]*`", 0)):
        for m in re.finditer(pat, text, flags=flags):
            if outside(m.start()):
                spans.append(m.span())
    return sorted(spans)


def _lintable(text: str) -> str:
    """Body text with the verbatim regions blanked (newlines kept, so nothing
    shifts): an example `[[link]]` in code or a comment never counts."""
    out = list(text)
    for s, e in _verbatim_spans(text):
        for i in range(s, e):
            if out[i] != "\n":
                out[i] = " "
    return "".join(out)


def _sub_outside_verbatim(pat, repl: str, text: str) -> tuple:
    """pat.subn over text, skipping the verbatim regions — returns
    (new_text, count). What the linter promises isn't a link, mv won't touch."""
    out, n, last = [], 0, 0
    for s, e in _verbatim_spans(text):
        s = max(s, last)
        if e <= last:
            continue
        seg, k = pat.subn(repl, text[last:s])
        out.append(seg)
        n += k
        out.append(text[s:e])
        last = e
    seg, k = pat.subn(repl, text[last:])
    out.append(seg)
    n += k
    return "".join(out), n


def _page_wiki_targets(page: Page) -> set:
    """Every wikilink target a page carries: `parent`, `source`, `links`
    items, body."""
    parent = str(page.fields.get("parent") or "").strip()
    text = parent + "\n" + str(page.fields.get("source") or "") + "\n"
    text += "\n".join(str(x) for x in (page.fields.get("links") or []))
    text += "\n" + _lintable(page.body)
    targets = {t for m in WIKILINK_RE.finditer(text) if (t := m.group(1).strip())}
    # A hand-written bare `parent: hub` (no brackets) is still a reference —
    # reindex honours it for nesting, so the gate must see it too. The writers
    # and normalize wrap it in [[ ]]; this covers a page they haven't touched.
    if parent and "[[" not in parent:
        targets.add(parent)
    return targets


def _store_md_files() -> list:
    """Every markdown file in the store — the wikilink resolution universe.
    Hidden directories are out: .git, .obsidian, and Obsidian's .trash (a
    deleted page must not keep satisfying the linter from the trash)."""
    root = brain_dir()
    return [p for p in root.rglob("*.md")
            if p.is_file()
            and not any(part.startswith(".")
                        for part in p.relative_to(root).parts[:-1])]


def _lint_sources(source: str = "worktree") -> list:
    """The pages whose outgoing links are linted: all pages, plus index.md,
    parsed from the working tree or (`source="index"`) from the git index —
    what a commit will record, so an uncommitted page linking to another
    uncommitted page cannot fail a commit that contains neither."""
    sources = _pages_at(source)
    if source == "index":
        text = _staged_blob("index.md")
        if text is not None:
            sources.append(parse_page(brain_dir() / "index.md", text))
        return sources
    index = brain_dir() / "index.md"
    if index.exists():
        try:
            sources.append(parse_page(index))
        except (OSError, UnicodeDecodeError):
            pass
    return sources


def _staged_universe() -> list | None:
    """Store-relative .md paths of the tree a pre-commit run is about to
    record: the git index — staged additions in, untracked drafts out. A link
    satisfied only by an uncommitted file must fail the gate, or the commit
    ships a broken link to every other machine. None on git trouble (caller
    falls back to the on-disk universe)."""
    r = _git_store("ls-files", "--cached", "--", "*.md")
    if r.state != "ok":
        return None
    out = r.stdout
    # Same universe as _store_md_files: hidden directories (.agents/rules — the
    # manual's topic files, v18 — .obsidian, .trash) are not pages. Without
    # this, .agents/rules/goals.md made every [[goals]] ambiguous at commit
    # time while the working-tree check stayed clean.
    return [ln for ln in out.splitlines()
            if ln and not any(part.startswith(".") for part in ln.split("/")[:-1])]


def _has_tracker_link(fields: dict) -> bool:
    """True when this page's `links:` name an external issue tracker — i.e.
    when a system of record exists for its standings. See TRACKER_HOSTS."""
    for item in (fields.get("links") or []):
        s = str(item).strip()
        if ISSUE_KEY_ENTRY.match(s):
            return True
        for m in re.finditer(r"https?://([^/\s\"'>)]+)(/[^\s\"'>)]*)?", s):
            host, path = m.group(1).lower(), m.group(2) or ""
            if any(host == h or host.endswith("." + h) for h in TRACKER_HOSTS):
                return True
            if any(host == h or host.endswith("." + h) for h in FORGE_HOSTS) \
                    and FORGE_ISSUE_PATH.search(path):
                return True
    return False


# --------------------------------------------------------------------------
# The state-reading lint (v14) — "pages hold the design; the tracker holds the
# standings".
#
# Not a new rule: the manual has said it in three places since v8 ("link the
# document, don't restate it"; "no reason left to hand-maintain a copy";
# LINT step 2). It had simply never been enforced, so it rotted — one tracker
# reorganisation invalidated a dozen verified readings across six pages in an
# afternoon, and a fresh `verified:` stamp on such a page makes it MORE
# dangerous, not less, because the stamp invites trust.
#
# Mechanical, not agent-driven, BECAUSE OF WHERE IT RUNS. In a pre-commit hook
# a model is slow, non-deterministic, costs money per commit, needs network and
# fails open offline — and a gate that passes for unreproducible reasons is
# worse than no gate, because it still looks green. Agent judgment belongs in
# the periodic LINT sweep, which is already agent-driven.
#
# BLIND SPOT — state it, don't hide it: this catches TOKENS, NOT CLAIMS. Prose
# that restates a tracker without an issue key, a PR number, a status word or a
# tally ("the kit is filed and the platform team has picked it up") passes by
# construction. That class is the LINT/REVIEW pass's job. It also reads BODIES
# ONLY: `next` legitimately names an issue key ("start STO-496"), `summary` is
# policed by its length warning, and `progress` has its own rule above.
#
# Scope is the other half of the design: under --staged it judges only the
# ADDED lines of the staged diff. There is a real backlog of pre-existing hits;
# a whole-file gate would block every commit until the backlog was cleared and
# would be switched off within a day. Catch the regression, not the backlog —
# the whole-store view is a WARNING, which `check --strict` promotes for the
# LINT pass to work down.
# --------------------------------------------------------------------------

_SL_KEY = r"\b[A-Z]{2,5}-\d{1,5}\b"
_SL_STATUS = (r"\b(?:Backlog|In Progress|In Review|Done|Canceled|Cancelled|"
              r"Planned|Completed|Todo|Triage)\b")
_SL_PRREF = r"(?:^|\s)#\d{1,5}\b"
_SL_PRSTATE = r"\b(?:merged|closed|approved|open|reopened|conflicting|draft)\b"

# (rule, left, right, max gap, what it means) — matched in either order.
_SL_NEAR = [
    ("key-near-status", re.compile(_SL_KEY), re.compile(_SL_STATUS), 60,
     "an issue key next to a tracker status"),
    ("pr-ledger", re.compile(_SL_PRREF), re.compile(_SL_PRSTATE), 40,
     "a PR number next to a PR state"),
]
_SL_SINGLE = [
    ("issue-tally", re.compile(
        r"\b\d+\s+(?:done|in progress|backlog|of\s+\d+\s+(?:stories|issues|PRs))\b",
        re.I), "a count of issues by state"),
    ("ratio", re.compile(
        r"\b\d+\s*(?:of|/)\s*\d+\s+(?:stories|issues|PRs|done)\b", re.I),
     "a progress ratio"),
    ("project-status", re.compile(r"\(?status\s+\*{0,2}" + _SL_STATUS, re.I),
     "a project's tracker status"),
]

# Sections where naming a status is the POINT, so the rules stand down:
#   Decisions      the supersession trail — a superseded decision keeps its
#                  original wording, struck through, forever.
#   Drift          the record of where the doc, the tracker and the code
#                  DISAGREE; it cannot be written without quoting both.
#   Tracker        the sanctioned home for tracker references (ids + links).
#   Execution log  the dated record of operations actually performed — a past
#                  action, not a present reading, and never rewritten.
#   Wins           (v16, area pages) dated things you delivered, with their
#                  evidence — "merged PR #812" IS the record, not a reading.
# All five are documented in the manual. Adding a name here without adding it
# there would be an undocumented escape hatch, which is worse than no gate.
_SL_EXEMPT_SECTIONS = {"decisions", "drift", "tracker", "execution log", "wins"}
# The struck-through supersession trail the manual explicitly wants kept.
_SL_STRIKETHROUGH = "~~"
# Per-line escape for a genuine citation the rules misread (a third-party
# issue, a PR cited as evidence for a design claim). A blocking gate with no
# escape is a gate that gets disabled; this one is greppable, so the LINT pass
# can audit every use. Documented in the manual beside the rule.
_SL_ESCAPE = "<!-- state-ok -->"
_SL_HEADING = re.compile(r"^##(?!#)\s+(.*?)\s*$")


def _sl_section(heading: str) -> str:
    """The comparable name of a section heading: everything before a dash-set
    subtitle or a parenthetical, folded. `## Status — production-capable
    (verified 2026-08-17)` and `## Status` are the same section."""
    return re.split(r"\s+[—–-]\s+|\s*\(", heading, maxsplit=1)[0].strip().lower()


def _state_lint(text: str, only_lines: set | None = None) -> list:
    """(line_no, rule, evidence, why) for every state reading in a page's BODY.

    Line numbers are absolute in `text` (a whole file, frontmatter included),
    so they match a git diff's new-side numbering. `only_lines` restricts the
    verdict to those absolute line numbers — the staged diff's added lines."""
    body_start = 1
    if text.startswith("---\n"):
        end = text.find("\n---", 3)
        if end != -1:
            body_start = text[:end + 4].count("\n") + 2
    raw = text.split("\n")
    # Verbatim regions blanked: a tracker dump pasted into a fenced block, an
    # example in inline code and an HTML comment are all quotation, not claims.
    clean = _lintable(text).split("\n")

    hits, section = [], ""
    for n, (raw_line, line) in enumerate(zip(raw, clean), 1):
        m = _SL_HEADING.match(line)
        if m:
            section = _sl_section(m.group(1))
            continue
        if n < body_start or (only_lines is not None and n not in only_lines):
            continue
        if section in _SL_EXEMPT_SECTIONS or _SL_STRIKETHROUGH in raw_line \
                or _SL_ESCAPE in raw_line:
            continue
        for rule, left, right, gap, why in _SL_NEAR:
            found = None
            for a in left.finditer(line):
                for b in right.finditer(line):
                    if a.span() != b.span() and \
                            max(a.start(), b.start()) - min(a.end(), b.end()) <= gap:
                        found = f"{a.group(0).strip()} … {b.group(0).strip()}"
                        break
                if found:
                    break
            if found:
                hits.append((n, rule, found, why))
        for rule, pat, why in _SL_SINGLE:
            m2 = pat.search(line)
            if m2:
                hits.append((n, rule, m2.group(0).strip(), why))
    return hits


def _staged_added_lines(relp: str) -> set:
    """New-side line numbers the staged diff ADDS to `relp`. Empty set on git
    trouble — the caller then has nothing to judge, which is the safe way to
    fail for a gate scoped to regressions."""
    r = _git_store("diff", "--cached", "-U0", "--", relp)
    if r.state != "ok":
        return set()
    out = r.stdout
    added = set()
    for m in re.finditer(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", out, re.M):
        start = int(m.group(1))
        count = int(m.group(2)) if m.group(2) is not None else 1
        added.update(range(start, start + count))
    return added


def _staged_blob(relp: str) -> str | None:
    """The page as the commit will record it. The diff's line numbers refer to
    THIS, not to the worktree, which may have moved on since `git add`."""
    r = _git_store("show", f":{relp}")
    return r.stdout if r.state == "ok" else None


def _state_lint_page(path: Path, staged: bool) -> list:
    """Formatted findings for one page. Under `staged`, only what this commit
    ADDS; otherwise the whole body."""
    r = rel(path)
    if staged:
        added = _staged_added_lines(r)
        if not added:
            return []
        text = _staged_blob(r)
        if text is None:
            return []
        hits = _state_lint(text, only_lines=added)
    else:
        try:
            hits = _state_lint(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            return []
    return [f"{r}:{n}: state reading [{rule}] — {why}: {ev!r}. The tracker "
            f"holds the standings; this page holds the design. Cite the id "
            f"without the status, move it under `## Tracker`, or mark a "
            f"genuine citation with {_SL_ESCAPE}"
            for n, rule, ev, why in hits]


def _link_lint(universe: list | None = None, source: str = "worktree") -> tuple:
    """(errors, warnings) across the store. Deterministic and whole-store:
    inbound links break when a *different* file is deleted or renamed, so
    linting a subset can never vouch for anything. `universe` overrides what
    counts as existing (store-relative paths) — the gate passes the git index,
    and `source="index"` to lint the links of the pages the index holds."""
    if universe is None:
        universe = [rel(p) for p in _store_md_files()]
    stems: dict = {}
    path_refs = set()
    for r in universe:
        if not r.endswith(".md"):
            continue
        path_refs.add(r[: -len(".md")])
        stems.setdefault(Path(r).stem, []).append(r)

    errors, warnings = [], []
    for page in _lint_sources(source):
        r = rel(page.path)
        if r in _LINT_EXEMPT_FILES or r.startswith(tuple(d + "/" for d in _LINT_EXEMPT_DIRS)):
            continue
        for target in sorted(_page_wiki_targets(page)):
            if "/" in target:
                if target not in path_refs:
                    errors.append(f"{r}: broken link [[{target}]] — no such page")
            else:
                hits = stems.get(target, [])
                if not hits:
                    errors.append(f"{r}: broken link [[{target}]] — no such page")
                elif len(hits) > 1:
                    errors.append(f"{r}: ambiguous link [[{target}]] — matches "
                                  f"{', '.join(sorted(hits))}; use the path form")
        for m in MD_LINK_RE.finditer(_lintable(page.body)):
            target = m.group(1)
            if SCHEME_RE.match(target) or target.startswith("#"):
                continue  # external / in-page anchor — not ours to check
            warnings.append(
                f"{r}: relative markdown link ({target}) — internal links are "
                f"[[wikilinks]], external ones full URLs; a relative path "
                f"breaks silently when either side moves")
    return errors, warnings


def cmd_links(args) -> int:
    if args.to:
        # Backlinks: who references this page. Powers the people directory's
        # generated column too (reindex) — this is the on-demand form.
        path = resolve_page(args.to)
        stem, ref = path.stem, rel(path)[: -len(".md")]
        hits = []
        for p in all_pages():
            if p.resolve() == path.resolve():
                continue
            try:
                pg = parse_page(p)
            except (OSError, UnicodeDecodeError):
                continue  # health/check already surface unreadable pages
            if {stem, ref} & _page_wiki_targets(pg):
                hits.append(page_ref(pg))
        print("\n".join(sorted(hits)) or f"(no pages link to {stem})")
        return 0

    errors, warnings = _link_lint()
    if args.json:
        import json  # noqa: PLC0415 — only the JSON paths pay the import
        print(json.dumps({"errors": errors, "warnings": warnings}, indent=2))
    else:
        for w in warnings:
            print(f"warning: {w}", file=sys.stderr)
        for e in errors:
            print(f"error: {e}", file=sys.stderr)
        if errors:
            print(f"brain links: {len(errors)} broken/ambiguous internal link(s)",
                  file=sys.stderr)
        elif not warnings:
            print("links ok")
    return 1 if errors or (args.strict and warnings) else 0


# --------------------------------------------------------------------------
# check (Layer 2 — the gate)
# --------------------------------------------------------------------------

def validate_page(page: Page, required_fm: bool) -> tuple:
    """Return (errors, warnings) for one page."""
    errors, warnings = [], []
    r = rel(page.path)
    if not page.has_fm:
        if required_fm:
            errors.append(f"{r}: missing YAML frontmatter block")
        return errors, warnings

    f = page.fields
    for req in REQUIRED:
        if not f.get(req):
            errors.append(f"{r}: missing required field '{req}'")
    if "kind" in f and f["kind"] not in KINDS:
        errors.append(f"{r}: kind '{f['kind']}' not in {KINDS}")
    if "status" in f and f["status"] not in STATUSES:
        errors.append(f"{r}: status '{f['status']}' not in {STATUSES}")
    if f.get("attention") and f["attention"] not in ATTENTIONS:
        errors.append(f"{r}: attention '{f['attention']}' not in {ATTENTIONS}")
    for d in DATE_FIELDS:
        if d in f and f[d] and not is_valid_date(str(f[d])):
            errors.append(f"{r}: {d} '{f[d]}' is not an ISO YYYY-MM-DD date")
    for lf in LIST_FIELDS:
        if lf in f and not isinstance(f[lf], list):
            errors.append(f"{r}: {lf} must be a list")
    for claim in (f.get("repos") or []) if isinstance(f.get("repos"), list) else []:
        why = _claim_problem(str(claim))
        if why:
            errors.append(f"{r}: repos entry '{claim}' {why}")
    # v14: `progress` is the one field that is pure state reading, and on a page
    # whose `links:` name a tracker it is a hand-maintained copy of a number
    # the tracker already owns — wrong from the next merge onward. A page with
    # no system of record for its standings may still carry one.
    if f.get("progress") and _has_tracker_link(f):
        errors.append(
            f"{r}: 'progress' on a tracker-linked page (v14) — the tracker "
            f"holds the standings. Lift anything that is judgment rather than "
            f"a reading into the body or `next`, then "
            f"`brain unset {slug_of(page.path)} progress`")

    # Semantic niceties — warnings only (never block a commit).
    # started/finished only mean something for kinds with a timeline: an area,
    # MOC or resource is `active` without ever having "started", and warning on
    # those made `check --strict` permanently red (so the lint pass never ran).
    timeline = f.get("kind") in TIMELINE_KINDS
    if timeline and f.get("status") == "done" and not f.get("finished"):
        warnings.append(f"{r}: status done but no 'finished' date")
    if timeline and f.get("status") == "active" and not f.get("started"):
        warnings.append(f"{r}: status active but no 'started' date")
    if f.get("kind") == "goal" and f.get("status") in LIVE_STATUSES and not f.get("due"):
        warnings.append(f"{r}: live goal with no 'due' — a goal is a quarterly "
                        f"outcome; due is the quarter end")
    # v16: areas are the durable layer above goals. A goal that names no area
    # can't be found by `brain q --under <area>` — which is how leaving a job
    # or dropping a responsibility becomes one query instead of a hunt.
    if f.get("kind") == "goal" and f.get("status") in LIVE_STATUSES and not f.get("parent"):
        warnings.append(f"{r}: live goal with no 'parent' — name the area it "
                        f"serves (brain set {slug_of(page.path)} parent <area>)")
    # v16: a digest is pinned to the raw file it compiles. The pin is schema
    # (errors); a source that changed after digesting is drift (a warning —
    # raw/ is immutable and the gate refuses edits there, so this only fires
    # after a --no-verify or a hand edit outside git).
    tags = set(f.get("tags") or [])
    if DIGEST_TAG in tags:
        src = _raw_file(str(f.get("source") or ""))
        if not f.get("source"):
            errors.append(f"{r}: digest without 'source' — the raw/ file it compiles")
        elif src is None:
            errors.append(f"{r}: digest source {f['source']} is not a raw/ markdown file")
        digest = str(f.get("sha256") or "")
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            errors.append(f"{r}: digest without a valid 'sha256' of its source")
        elif src is not None and sha256_of(src) != digest:
            warnings.append(f"{r}: {rel(src)} changed since it was digested — raw/ "
                            f"is immutable: restore it from git, or capture the new "
                            f"version as its own raw file and digest that")
    if tags & {DIGEST_TAG, EVENT_TAG} and not f.get("parent"):
        warnings.append(f"{r}: {'digest' if DIGEST_TAG in tags else 'event'} with no "
                        f"'parent' — it is out of index.md, so its parent is the only "
                        f"way to reach it")
    summary = str(f.get("summary") or "")
    if len(summary) > SUMMARY_MAX:
        warnings.append(f"{r}: summary is {len(summary)} chars (>{SUMMARY_MAX}) — "
                        f"it has become a changelog; move detail to the body, "
                        f"the next move to 'next', and progress to 'progress'")
    if f.get("created") and f.get("updated") and is_valid_date(str(f["created"])) \
            and is_valid_date(str(f["updated"])) and f["updated"] < f["created"]:
        warnings.append(f"{r}: updated {f['updated']} precedes created {f['created']}")
    return errors, warnings


def cmd_check(args) -> int:
    if args.staged:
        _refuse_test_clock()
        paths = _staged_pages()
    elif args.paths:
        paths = [Path(p) for p in args.paths]
    else:
        paths = all_pages()

    required_buckets = set(REQUIRED_BUCKETS)
    synced = store_version() == TEMPLATE_VERSION
    all_errors, all_warnings = [], []
    # A CLI older than the store it gates fails closed: judged by the highest
    # stamp in sight (HEAD, the index, the working file), so deleting or
    # garbling the stamp in the same commit cannot hide a newer store.
    if args.staged:
        skew = _skew_error(_visible_store_version())
        if skew:
            all_errors.append(skew)
        dropped = _stamp_drop_error()
        if dropped:
            all_errors.append(dropped)
    for path in paths:
        if not path.exists():
            continue
        try:
            relp = path.resolve().relative_to(brain_dir().resolve())
        except ValueError:
            relp = path
        bucket = relp.parts[0] if len(relp.parts) > 1 else ""
        # Only enforce frontmatter for pages directly in a tracked bucket.
        if bucket not in required_buckets and bucket not in OPTIONAL_BUCKETS:
            continue
        # Nested material (resources/scripts/README.md) is validated when it has
        # frontmatter, but never required to — a subdirectory may hold non-pages.
        nested = len(relp.parts) != 2
        # Under --staged, judge what the commit records, not the working file
        # (which another session may have moved on since it was staged).
        blob = _staged_blob(str(relp)) if args.staged else None
        page = parse_page(path, blob)
        errs, warns = validate_page(
            page, required_fm=(bucket in required_buckets and not nested))
        # Errors a pending migration is *about* demote to warnings until the
        # store is stamped current — otherwise sync's own mechanical commit
        # could never pass the gate (normalize rewrites the frontmatter block,
        # so a v13 `progress:` line lands in the staged diff as an addition).
        # A stale `kind` is the v12 case; `progress` and the state readings are
        # the v14 one. Link errors deliberately do NOT defer: every store is
        # link-clean, so they gate hard in the rebuild→sync window too.
        if not synced:
            marks = (": kind '", ": 'progress' on a tracker-linked",
                     ": state reading [")
            deferred = [e for e in errs if any(m in e for m in marks)]
            if deferred:
                errs = [e for e in errs if e not in deferred]
                warns = warns + [e + "  [deferred until the store is synced]"
                                 for e in deferred]
        # The state-reading lint. Under --staged it judges only the lines this
        # commit ADDS and those are errors (the regression is what the gate is
        # for); everywhere else it reports the whole body as warnings, which
        # `--strict` promotes so the LINT pass can work the backlog down.
        state = _state_lint_page(path, staged=bool(args.staged))
        if args.staged:
            errs = errs + state
        else:
            warns = warns + state
        all_errors += errs
        all_warnings += warns

    # v16: raw/ is immutable — the manual said so from the start, and nothing
    # enforced it. In-place modification is refused; adding a capture and
    # moving a mis-filed note OUT (brain mv … --event: a delete here) are not.
    # raw/inbox.md is the documented exception (lines are deleted as processed).
    if args.staged:
        all_errors += [
            f"{m}: raw/ is immutable — captured inputs are never edited. Restore "
            f"it (git -C ~/brain restore --staged --worktree {m}) and record the "
            f"correction on the page that compiles it"
            for m in _staged_raw_modifications()]
    # Link integrity rides the same gate. Always whole-store (even --staged):
    # a staged deletion or rename breaks OTHER files' inbound links, so a
    # staged-only pass could never vouch for anything. Skipped only when the
    # caller asked about specific paths. Broken/ambiguous wikilinks are
    # errors; relative markdown paths warn — see the link model in `links`.
    # Under --staged, links must resolve against the git index, not the
    # worktree: an untracked draft satisfying a link would commit a broken
    # store and auto-push it to every other machine.
    # A staged tree that cannot be read is an error, never an empty lint.
    if not args.paths:
        try:
            universe = None
            if args.staged:
                universe = _staged_universe()
                if universe is None:
                    raise StagedTreeError("git ls-files failed")
            lerrs, lwarns = _link_lint(universe,
                                       source="index" if args.staged else "worktree")
            all_errors += lerrs
            all_warnings += lwarns
            # v17: one workspace, one page — otherwise `brain where` would have
            # to guess which page a session belongs to. Under --staged the
            # claims are those the commit records: another session's unsaved
            # `repos:` edit is not this commit's conflict.
            claimed = _claims([pg for pg in _pages_at("index" if args.staged else "worktree")
                               if pg.has_fm])
            for key, owners in sorted(claimed.items()):
                if len(owners) > 1:
                    all_errors.append(
                        f"repos: '{key}' is claimed by {', '.join(page_ref(o) for o in owners)} — "
                        f"one live page per workspace (an area can claim a repo several "
                        f"projects share; a project can claim a subfolder with //path)")
        except StagedTreeError as e:
            all_errors.append(f"cannot read the staged tree: {e}")

    for w in all_warnings:
        print(f"warning: {w}", file=sys.stderr)
    for e in all_errors:
        print(f"error: {e}", file=sys.stderr)

    # Version drift is a note, never an error: a rebuild ships a new CLI before
    # `brain sync` runs, and the pre-commit gate must not block in that window.
    sv = store_version(staged=bool(args.staged))
    if sv != TEMPLATE_VERSION:
        seen = "unstamped" if sv is None else f"v{sv}"
        remedy = ("rebuild this machine" if sv is not None and sv > TEMPLATE_VERSION
                  else "run `brain sync`")
        print(f"note: store is {seen}, CLI expects v{TEMPLATE_VERSION} — {remedy}",
              file=sys.stderr)

    if args.strict and all_warnings:
        all_errors = all_errors + all_warnings
    if all_errors:
        print(f"brain check: {len(all_errors)} error(s)", file=sys.stderr)
        return 1
    return 0


def _parse_version(text: str | None) -> int | None:
    if text is None:
        return None
    try:
        return int(text.strip())
    except ValueError:
        return None


def store_version(staged: bool = False) -> int | None:
    """The store's template version, or None if never stamped. `staged` reads
    the blob in the git index instead of the working file."""
    if staged:
        text = _staged_blob(VERSION_FILE)
    else:
        f = brain_dir() / VERSION_FILE
        try:
            text = f.read_text(encoding="utf-8") if f.exists() else None
        except (OSError, UnicodeDecodeError):
            text = None
    return _parse_version(text)


def _head_store_version() -> int | None:
    """The stamp HEAD records (None before the first commit or when unstamped)."""
    r = _git_store("show", f"HEAD:{VERSION_FILE}")
    return _parse_version(r.stdout if r.state == "ok" else None)


def _visible_store_version() -> int | None:
    """The highest stamp in HEAD, the index and the working file: the version
    the skew guard judges, so no one copy can be removed or garbled to pass."""
    return max((v for v in (_head_store_version(), store_version(staged=True),
                            store_version()) if v is not None), default=None)


def _stamp_drop_error() -> str | None:
    """The refusal for a commit that would leave a stamped store with a missing
    or unparsable stamp (the store would read as unstamped afterwards)."""
    head = _head_store_version()
    if head is None or store_version(staged=True) is not None:
        return None
    return (f"{VERSION_FILE}: the commit would drop the store's stamp (HEAD has v{head}): "
            f"restore it (git -C ~/brain restore --staged --worktree {VERSION_FILE})")


def _skew_error(store_v: int | None, cli_v: int | None = None) -> str | None:
    """The refusal for a store newer than this CLI, or None. An older CLI does
    not know the newer store's rules, so it must not commit to it (a machine
    that has not been rebuilt would otherwise bypass every one of them); a
    store behind the CLI only gets a note."""
    cli_v = TEMPLATE_VERSION if cli_v is None else cli_v
    if store_v is not None and store_v > cli_v:
        return f"store v{store_v} is newer than this CLI (v{cli_v}): rebuild before committing"
    return None


def cmd_version(args) -> int:
    # The stamp is written LAST by a migration, after the pages are migrated —
    # so an interrupted sync leaves the store visibly behind rather than
    # silently claiming to be current (which would make the next sync skip it).
    if args.stamp:
        (brain_dir() / VERSION_FILE).write_text(f"{TEMPLATE_VERSION}\n", encoding="utf-8")
        print(f"stamped {VERSION_FILE} = v{TEMPLATE_VERSION}")
        return 0
    sv = store_version()
    print(f"cli v{TEMPLATE_VERSION}, store {'unstamped' if sv is None else f'v{sv}'}")
    return 0 if sv == TEMPLATE_VERSION else 1


def _staged_raw_modifications() -> list:
    """Store-relative raw/ paths the staged diff modifies in place."""
    r = _git_store("diff", "--cached", "--name-only", "--diff-filter=M", "--", "raw/")
    if r.state != "ok":
        return []
    return [ln for ln in r.stdout.splitlines() if ln and ln != "raw/inbox.md"]


def _staged_pages() -> list:
    r = _git_store("diff", "--cached", "--name-only", "--diff-filter=ACM")
    if r.state != "ok":
        return all_pages()
    return [brain_dir() / line for line in r.stdout.splitlines() if line.endswith(".md")]


# --------------------------------------------------------------------------
# reindex
# --------------------------------------------------------------------------

STALE_DAYS = 21           # default "gone quiet" threshold for live work
# Two weeks of no movement across a goal AND every live child stalls it — the
# week-plan threshold: one touched page anywhere in the tree clears the flag.
GOAL_STALL_DAYS = 14

SECTIONS = [
    ("Goals (this quarter)", ["goals"], ["idea", "planned", "active", "blocked"]),
    ("Areas (ongoing)", ["areas"], None),
    ("Projects (end-stated)", ["projects"], ["idea", "planned", "active", "blocked"]),
    ("Maps of Content", ["mocs"], None),
    ("Resources", ["resources"], None),
    # archive/ pages belong here whatever their status says (`mv` warns on the
    # mismatch; a page that is invisible in every section would be worse).
    ("Archive", ["goals", "projects", "areas", "mocs", "resources", "archive"],
     ["done", "archived"]),
]


def _parent_slug(page: Page) -> str:
    """The bare slug of a page's `parent` ref, whatever form it carries:
    "[[hub]]", "[[bucket/dir/hub]]" (mv's rewrite), padded, or bare."""
    v = str(page.fields.get("parent") or "").strip().strip("[]").strip()
    return v.split("#")[0].split("|")[0].rsplit("/", 1)[-1].strip()


def _index_line(page: Page, indent: int = 0,
                ambiguous: frozenset = frozenset()) -> str:
    f = page.fields
    status = f.get("status", "")
    att = f.get("attention")
    mark = f" · `{att}`" if att else ""
    summary = f.get("summary") or f.get("title") or page.slug
    stale = ""
    if f.get("status") in LIVE_STATUSES and f.get("kind") in WORK_KINDS:
        d = days_since(f.get("verified") or f.get("updated") or "")
        if d is not None and d > STALE_DAYS:
            stale = f"  ⚠ {d}d"
    pad = "  " * indent
    return f"{pad}- [[{page_ref(page, ambiguous)}]] — `{status}`{mark} — {summary}{stale}"


def cmd_reindex(args) -> int:
    if getattr(args, "staged", False):
        return _reindex_staged()
    index = brain_dir() / "index.md"
    pages_by_bucket = {b: [parse_page(p) for p in bucket_pages(b)] for b in
                       REQUIRED_BUCKETS + OPTIONAL_BUCKETS}
    missing_summary = []

    def in_section(page, statuses, bucket):
        if not page.has_fm:
            return False
        # Person and org pages are cataloged by their directory MOC, events and
        # digests by their parent — so the index stays one line long whether
        # you know 2 people or 200. They remain fully in the system: `check`
        # validates them, `q --tag person|org|event|digest` finds them.
        if is_catalogued_elsewhere(page):
            return False
        st = page.fields.get("status", "")
        if statuses is not None:
            # The archive/ bucket only appears in the Archive section's bucket
            # list, and a page filed there is archived by location.
            return bucket == "archive" or st in statuses
        return st not in ("done", "archived")  # non-archive sections exclude done/archived

    dup = _dup_stems()
    blocks = []
    for title, buckets, statuses in SECTIONS:
        lines = [f"## {title}", ""]
        # Candidate pages for this section, and the set of slugs present, so a
        # child whose parent is filtered out still appears (as a top-level line).
        candidates = [pg for b in buckets for pg in pages_by_bucket.get(b, [])
                      if in_section(pg, statuses, b)]
        present = {pg.slug for pg in candidates}
        for page in candidates:
            if not page.fields.get("summary"):
                missing_summary.append(page.slug)
        emitted = 0
        for page in candidates:
            parent = _parent_slug(page)
            if parent and parent in present:
                continue  # emitted under its parent below
            lines.append(_index_line(page, ambiguous=dup))
            emitted += 1
            for child in candidates:
                if _parent_slug(child) == page.slug:
                    lines.append(_index_line(child, indent=1, ambiguous=dup))
        if emitted == 0:
            lines.append("_(none)_")
        blocks.append("\n".join(lines))

    generated = f"{GEN_BEGIN}\n\n" + "\n\n".join(blocks) + f"\n\n{GEN_END}"

    if index.exists():
        text = index.read_text(encoding="utf-8")
    else:
        text = "# Index — Brain Store\n\nMaster catalog. One line per page.\n\n**▶ Current focus:** [[now]]\n\n"

    if GEN_BEGIN in text and GEN_END in text:
        pre = text.split(GEN_BEGIN)[0].rstrip("\n")
        post = text.split(GEN_END, 1)[1].lstrip("\n")
        new = pre + "\n\n" + generated + ("\n\n" + post if post.strip() else "\n")
    else:
        new = text.rstrip("\n") + "\n\n" + generated + "\n"

    all_parsed = [pg for pages in pages_by_bucket.values() for pg in pages]
    directories = [d for moc, tag in DIRECTORIES
                   if (d := _directory_render(all_parsed, moc, tag, dup))
                   and d[1] != d[2]]

    if args.check:
        stale = []
        if not (index.exists() and index.read_text(encoding="utf-8") == new):
            stale.append("index.md")
        stale += [rel(d[0]) for d in directories]
        if not stale:
            print("index.md is up to date")
            return 0
        print(f"brain reindex --check: {', '.join(stale)} stale (run `brain reindex`)",
              file=sys.stderr)
        return 1

    index.write_text(new, encoding="utf-8")
    print(f"reindexed {rel(index)}")
    for path, text, _ in directories:
        path.write_text(text, encoding="utf-8")
        print(f"refreshed 'Where they appear' in {rel(path)}")
    if missing_summary:
        print(f"note: {len(missing_summary)} page(s) have no 'summary' "
              f"(used title as fallback): {', '.join(sorted(set(missing_summary)))}",
              file=sys.stderr)
    return 0


# --------------------------------------------------------------------------
# people.md / orgs.md — the generated half of each directory
#
# The table itself is judgment (who's listed, their role, how to reach them);
# the "Where they appear" column is a pure projection of the link graph, and
# hand-maintained reverse indexes rot. `reindex` regenerates that one column
# for every row whose first cell is a [[page]] link to a page carrying the
# directory's tag — a row without a page keeps whatever is typed (there is no
# page to compute from). v16 added orgs.md; the mechanism is shared.
# --------------------------------------------------------------------------

# (directory MOC, tag its rows' pages carry). The pre-commit hook stages exactly
# these files (`_generated_files`), so adding a directory here is all it takes.
DIRECTORIES = (("mocs/people.md", PERSON_TAG), ("mocs/orgs.md", ORG_TAG))

PEOPLE_COL_RE = re.compile(r"where\s+they\s+appear", re.I)
_TABLE_SEP_RE = re.compile(r"^[\s|:-]+$")


def _table_cells(row: str) -> list:
    """Split a table row on pipes, tolerating pipes inside [[wiki|links]] and
    markdown's escaped pipe (\\|) — both must round-trip through the join."""
    masked = row.replace("\\|", "\x01")
    masked = re.sub(r"\[\[[^\]\n]*\]\]",
                    lambda m: m.group(0).replace("|", "\x00"), masked)
    return [c.replace("\x00", "|").replace("\x01", "\\|")
            for c in masked.split("|")]


def _directory_render(pages: list, moc: str, tag: str,
                      ambiguous: frozenset = frozenset()) -> tuple | None:
    """(path, new_text, old_text) for a directory MOC with the 'Where they
    appear' column recomputed — in EVERY table that carries one, since the
    manual sanctions grouping entries into several tables. None when there is
    nothing to do (no such file, no such column, or an unreadable file)."""
    ppath = brain_dir() / moc
    try:
        old = ppath.read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeDecodeError, OSError):
        return None
    lines = old.split("\n")

    # Person pages keyed by path ref; a bare row link resolves only when its
    # stem is unique among them (same rule the linter applies store-wide).
    persons: dict = {}
    by_stem: dict = {}
    for p in pages:
        if has_tag(p, tag):
            ref = rel(p.path)[: -len(".md")]
            persons[ref] = p
            by_stem.setdefault(p.slug, []).append(ref)
    # No directory counts as an appearance in any directory: each one's
    # generated column links the pages of the other's entries (a company's row in
    # orgs.md lists its people's pages), so counting it would put [[orgs]] in every
    # person's row — one projection feeding another, not a real appearance.
    directory_mocs = {m for m, _ in DIRECTORIES}
    sources = [q for q in pages if rel(q.path) not in directory_mocs]
    targets = [(q, _page_wiki_targets(q)) for q in sources]
    appearances = {
        ref: sorted(page_ref(q, ambiguous) for q, ts in targets
                    if q.path != p.path and {p.slug, ref} & ts)
        for ref, p in persons.items()}

    found = False
    col_i = None  # the appearances column of the table we're inside, if any
    for i, ln in enumerate(lines):
        if not ln.lstrip().startswith("|"):
            col_i = None  # the current table (if any) ended
            continue
        cells = _table_cells(ln)
        if col_i is None:
            for j, cell in enumerate(cells):
                if PEOPLE_COL_RE.search(cell):
                    col_i, found = j, True
                    break
            continue  # a header, or a row of a table without the column
        if _TABLE_SEP_RE.match(ln) or col_i >= len(cells) or len(cells) < 2:
            continue
        m = WIKILINK_RE.search(cells[1])  # cells[0] is before the leading |
        if not m:
            continue  # a row without a page stays hand-maintained
        target = m.group(1).strip()
        if "/" in target:
            ref = target if target in persons else None
        else:
            candidates = by_stem.get(target, [])
            ref = candidates[0] if len(candidates) == 1 else None
        if ref is None:
            continue
        refs = appearances[ref]
        cells[col_i] = " " + (", ".join(f"[[{r}]]" for r in refs) or "—") + " "
        lines[i] = "|".join(cells)
    if not found:
        return None
    return ppath, "\n".join(lines), old


# --------------------------------------------------------------------------
# query
# --------------------------------------------------------------------------

def page_json(p: Page) -> dict:
    f = p.fields
    return {
        "ref": page_ref(p), "slug": p.slug, "title": f.get("title"),
        "kind": f.get("kind"), "status": f.get("status"),
        "attention": f.get("attention"), "progress": f.get("progress"),
        "next": f.get("next"), "due": f.get("due"),
        "updated": f.get("updated"), "verified": f.get("verified"),
        "summary": f.get("summary") or f.get("title"),
    }


def is_live_work(page: Page) -> bool:
    """A page that can go stale: work-bearing kind, in a status that implies motion."""
    f = page.fields
    return f.get("kind") in WORK_KINDS and f.get("status") in LIVE_STATUSES


def cmd_query(args) -> int:
    now = today()
    stale_before = None
    if args.stale is not None:
        cutoff = datetime.date.fromisoformat(now) - datetime.timedelta(days=args.stale)
        stale_before = cutoff.isoformat()

    under = None
    if args.under:
        root = parse_page(resolve_page(args.under))
        parsed = [pg for pg in (parse_page(x) for x in all_pages()) if pg.has_fm]
        under = {pg.path for pg in _descendants(root, parsed)}

    rows = []
    for path in all_pages():
        if under is not None and path not in under:
            continue
        page = parse_page(path)
        if not page.has_fm:
            continue
        f = page.fields
        if args.status and f.get("status") != args.status:
            continue
        if args.kind and f.get("kind") != args.kind:
            continue
        if args.tag and args.tag not in (f.get("tags") or []):
            continue
        if args.overdue:
            due = f.get("due")
            if not (due and is_valid_date(str(due)) and due < now
                    and f.get("status") not in ("done", "archived")):
                continue
        if args.due_before:
            due = f.get("due")
            if not (due and is_valid_date(str(due)) and due < args.due_before
                    and f.get("status") not in ("done", "archived")):
                continue
        if args.attention and f.get("attention") != args.attention:
            continue
        if args.unverified is not None:
            if not is_live_work(page):
                continue
            d = days_since(f.get("verified") or "")
            if d is not None and d <= args.unverified:
                continue
        if stale_before is not None:
            # Staleness only means something for live work. Without this a
            # `done` page and a people directory dominate the results, which is
            # how --stale came to return 2/3 noise.
            if not (args.all or is_live_work(page)):
                continue
            upd = f.get("updated")
            if not (upd and is_valid_date(str(upd)) and upd < stale_before):
                continue
        rows.append(page)

    rows.sort(key=lambda p: (p.fields.get("due") or "9999-99-99", p.slug))
    if args.json:
        import json  # noqa: PLC0415 — only the JSON paths pay the import
        print(json.dumps([page_json(p) for p in rows], indent=2))
        return 0
    for p in rows:
        f = p.fields
        due = f"due {f['due']}" if f.get("due") else ""
        print(f"{f.get('status',''):8} {due:14} {page_ref(p)} — "
              f"{f.get('summary') or f.get('title') or ''}")
    if not rows:
        print("(no matches)")
    return 0


# --------------------------------------------------------------------------
# Body skeletons
#
# Drawn from what the good pages in real stores already do. Each section says
# whether it is REWRITTEN in place or APPENDED to — that distinction is the
# point. Without it, "current state" sections accumulate (a page ends up with
# both "Where it stands (June)" and "Where it stands (July)") and pages grow
# without bound. Optional sections are marked; deleting is easier than
# remembering to add.
# --------------------------------------------------------------------------

_PROJECT_BODY = """
<!-- 2-4 lines: what this is, why it matters now, and what "done" looks like. REWRITE. -->
<!-- TODO: fill -->

**Next:** <!-- one concrete action; mirror it into the `next` field -->

## Why this exists

<!-- The rationale, written once so it isn't re-litigated. Touch only if the premise changes. -->

## Current state

<!-- REWRITE IN PLACE. Never add a second dated "where it stands" section.
     Stamp what you actually checked: "verified against the code 2026-07-26",
     and mirror that date into the `verified` field. -->

## Decisions

<!-- APPEND. `### <decision> — <date>`, each with why + consequences.
     Superseded ones stay, struck through, pointing at what replaced them. -->

## Open

<!-- Questions, risks, blockers. Delete lines as they close — this section should SHRINK. -->

## Tracker

<!-- Optional. One line per external issue, locally annotated. Link, don't duplicate. -->

## Drift

<!-- Optional. Where the design doc, the tracker and the code disagree. Stamp the check date. -->

## Links & sources
"""

_GOAL_BODY = """
<!-- 2-4 lines: the quarterly outcome, and why it earns one of the 3-5 slots. REWRITE. -->
<!-- TODO: fill -->

**Next:** <!-- one concrete action; mirror it into the `next` field -->

## Why this goal

<!-- The rationale, written once so it isn't re-litigated. Touch only if the premise changes. -->

## Success criteria

<!-- REWRITE IN PLACE. Falsifiable — each line checkable true/false at quarter
     end: "shipped X", "p95 under Y", not "made progress on X". -->

## Milestones

<!-- APPEND, then check off. `- [ ]` checkbox lines: review counts checked vs
     total from here at read time — never store a percentage anywhere. -->

## Decisions

<!-- APPEND. `### <decision> — <date>`, each with why + consequences.
     Superseded ones stay, struck through, pointing at what replaced them. -->

## Open

<!-- Questions, risks, blockers. Delete lines as they close — this section should SHRINK. -->
"""

_AREA_BODY = """
<!-- 2-4 lines: the responsibility, and what "healthy" looks like.
     No end state — if it has one, it's a project, not an area. -->
<!-- TODO: fill -->

## The line I hold

<!-- The position you defend. Rewriting this is rare and deserves a log entry. -->

## Current state

<!-- REWRITE IN PLACE. Where adoption/health actually is, and when you last checked. -->

## Live threads

<!-- `### <thread> — <date>` per open debate: positions, who holds what, where it stands.
     Close one by moving its outcome into Decisions, then DELETE it here. -->

## Decisions

<!-- APPEND. -->

## Wins

<!-- Optional (a career area, say). APPEND: `- <date> — <what you delivered> — <evidence link>`.
     The proof you'll want at review or negotiation time, written while it's fresh. -->

## Links & sources
"""

_MOC_BODY = """
<!-- What this map is for, and the rule for what belongs in it. -->
<!-- TODO: fill -->

<!-- If entries need a legend or grouping convention, state it in one line. -->

## Pages

<!-- One line per member: `- [[page]] — <its role in THIS map>` (index.md
     already carries the summary; the role is what this map adds). A real
     [[link]] only — the gate rejects links to pages that don't exist. -->

## Not here (and why)

<!-- Optional. Near-misses, so the boundary of the map is explicit. -->
"""

_RESOURCE_BODY = """
<!-- What this is, where it came from, and what it's useful FOR. -->
<!-- TODO: fill -->

**As of:** <date>
<!-- Reference material goes stale silently — stamp it, and mirror into `verified`. -->

## Takeaway

<!-- The compiled version. If a verbatim artifact exists, point at it; don't paraphrase it away. -->

## Relevance

<!-- Which pages consume this, and why. -->

## Source

<!-- Verbatim URL or artifact path. Never paraphrased. -->
"""

# A person is a resource by kind (no bucket of their own) but wants a different
# shape — see the People section of AGENTS.md. Reached via `new resource --person`.
_PERSON_BODY = """
<!-- Who they are, in one line, and how you know them. -->
<!-- TODO: fill -->

- Contact: <!-- handle / email / phone — whatever exists; omit what doesn't -->

## Context

<!-- What they own, positions they hold, history worth not re-deriving.
     Keep to what you need to work with them — no PII you don't need. -->

## Where we overlap

<!-- Pages in this brain that involve them. -->

Part of [[people]].
"""

# An organisation: same idea as a person page, cataloged by mocs/orgs.md.
_ORG_BODY = """
<!-- Who they are in one line, and your relationship (employer, client, vendor, counterparty). -->
<!-- TODO: fill -->

## Context

<!-- The facts you keep re-deriving: what they do, legal entity, size, how
     they're organised, key people ([[person]] links). REWRITE IN PLACE. -->

## Relationship

<!-- REWRITE IN PLACE. Your current terms with them, and since when. -->

## History

<!-- APPEND. `- <date> — <event> — [[page]]`, one line each; the page holds the detail. -->

Part of [[orgs]].
"""

# A dated note you wrote for yourself about one occasion. Frozen once the occasion is over.
_EVENT_BODY = """
<!-- One line: what this occasion is, when, with whom — and what it serves (the `parent`). -->
<!-- TODO: fill -->

## Before

<!-- Optional. Prep: the questions, the script, the positions going in. -->

## What happened

<!-- What was said and decided, as recorded at the time. Don't rewrite the record later —
     a correction gets its own dated line. -->

## Follow-ups

<!-- Actions → dstask; decisions → the parent's ## Decisions. Delete each line once it has moved. -->
"""

# The compiled reading of one raw/ file, pinned to it by `source` + `sha256`.
_DIGEST_BODY = """
<!-- What the source is, who produced it, and why it was kept. -->
<!-- TODO: fill -->

## Key facts

<!-- The load-bearing content with locators (§, page, clause, timestamp), so any claim can be
     checked against the source without reading all of it. Numbers, dates and terms verbatim. -->

## What it means here

<!-- How it bears on the parent page: the judgment the source itself doesn't hold. -->

## Not covered

<!-- Optional. What the source is silent on, so nobody assumes it answered. -->
"""

# tag -> skeleton for the tagged resource shapes (`new resource --person` etc.)
TAG_TEMPLATES = {
    PERSON_TAG: _PERSON_BODY,
    ORG_TAG: _ORG_BODY,
    EVENT_TAG: _EVENT_BODY,
    DIGEST_TAG: _DIGEST_BODY,
}

BODY_TEMPLATES = {
    "goal": _GOAL_BODY,
    "project": _PROJECT_BODY,
    "initiative": _PROJECT_BODY,
    "area": _AREA_BODY,
    "moc": _MOC_BODY,
    "resource": _RESOURCE_BODY,
}


# --------------------------------------------------------------------------
# writers (Layer 3) — new / set / done
# --------------------------------------------------------------------------

def cmd_new(args) -> int:
    kind = args.kind
    if kind not in KINDS:
        die(f"kind must be one of {KINDS}")
    # An event note is usually written about something that already happened;
    # prep for an upcoming one passes --status planned.
    status = args.status or ("done" if getattr(args, "event", False) else "idea")
    if status not in STATUSES:
        die(f"status must be one of {STATUSES}")
    bucket = KIND_BUCKET[kind]
    # A slug may carry subdirectory components (`new resource scripts/deploy`),
    # matching what the store already grows organically (nested resources are
    # discovered by rglob, validated, and indexed by path) — without this, the
    # constrained writer couldn't create the very pages the gate covers.
    if not args.slug or Path(args.slug).is_absolute():
        die(f"invalid slug '{args.slug}'")
    slug = args.slug.strip("/")
    parts = Path(slug).parts
    # Component whitelist rather than a ".."-blacklist: pathlib normalises "."
    # away entirely (Path(".").parts == ()), and backslashes, spaces or hidden
    # files should never become page filenames either.
    if not parts or not all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", s) for s in parts):
        die(f"invalid slug '{args.slug}'")
    # Event notes are point-in-time, so their filename carries the date (from
    # the clock): a living page's name must not, or the date would read as its
    # freshness. A slug already dated is kept as given.
    if getattr(args, "event", False) and not re.match(r"\d{4}-\d{2}-\d{2}-", parts[-1]):
        parts = parts[:-1] + (f"{today()}-{parts[-1]}",)
        slug = "/".join(parts)
    path = brain_dir() / bucket / f"{slug}.md"
    if path.exists():
        die(f"page already exists: {path.relative_to(brain_dir())}")
    # Filename stems are store-unique — same invariant mv enforces on rename.
    # A duplicate would make bare [[slug]] links ambiguous, and reindex would
    # then have to emit path-form links for both forever.
    if brain_dir().is_dir():
        clash = sorted(rel(p) for p in _store_md_files() if p.stem == parts[-1])
        if clash:
            die(f"a page named '{parts[-1]}' already exists "
                f"({', '.join(clash)}) — bare [[{parts[-1]}]] links would be "
                f"ambiguous; pick another slug, or `brain mv` the old page first")
    path.parent.mkdir(parents=True, exist_ok=True)
    # The date prefix an event slug carries is the filename's job, not the title's.
    title = args.title or re.sub(r"^\d{4}-\d{2}-\d{2}-", "", parts[-1]).replace("-", " ").title()
    fields = {
        "title": title, "kind": kind, "status": status, "owner": "me",
        "created": today(), "updated": today(),
    }
    if status == "active":
        fields["started"] = today()
    if status == "done":
        fields["finished"] = today()
    for opt in ("summary", "due", "parent"):
        v = getattr(args, opt, None)
        if v:
            if opt == "parent" and "[[" not in v:
                v = f"[[{v}]]"  # a parent is a reference — the gate must see it
            fields[opt] = v
    tags = [t.strip() for t in (args.tags or "").split(",") if t.strip()]
    shape = next((t for t, on in ((PERSON_TAG, getattr(args, "person", False)),
                                  (ORG_TAG, getattr(args, "org", False)),
                                  (EVENT_TAG, getattr(args, "event", False)),
                                  (DIGEST_TAG, bool(getattr(args, "digest_of", None))))
                  if on), None)
    if shape:
        flag = "--digest-of" if shape == DIGEST_TAG else f"--{shape}"
        if kind != "resource":
            die(f"{flag} applies to `new resource` (a{'n' if shape[0] in 'aeiou' else ''} "
                f"{shape} page is a resource)")
        if shape not in tags:
            tags.append(shape)
    if shape == DIGEST_TAG:
        src = _raw_file(args.digest_of)
        if src is not None and src.name == "inbox.md":
            die("raw/inbox.md is a queue, not a source — process its lines instead")
        if src is None:
            die(f"--digest-of '{args.digest_of}': not a raw/ markdown file "
                f"(a PDF is digested through its -fulltext.md sibling)")
        fields["source"] = f"[[{rel(src)[: -len('.md')]}]]"
        fields["sha256"] = sha256_of(src)
    if getattr(args, "attention", None):
        if args.attention not in ATTENTIONS:
            die(f"attention must be one of {ATTENTIONS}")
        fields["attention"] = args.attention
    if args.next:
        fields["next"] = args.next
    if tags:
        fields["tags"] = sorted(dict.fromkeys(tags))
    # `--tags person` without the flag still gets the person shape, as before v16.
    shaped = shape or next((t for t in (PERSON_TAG, ORG_TAG, EVENT_TAG) if t in tags), None)
    skeleton = TAG_TEMPLATES.get(shaped) or BODY_TEMPLATES.get(kind, "\n<!-- TODO: fill -->\n")
    body = f"# {title}\n{skeleton}"
    page = Page(path, fields, list(fields.keys()), body, has_fm=True)
    errs, _ = validate_page(page, required_fm=True)
    if errs:
        die("refusing to write invalid page:\n  " + "\n  ".join(errs))
    write_page(page)
    print(rel(path))
    return 0


SETTABLE = {"title", "status", "attention", "progress", "next",
            "summary", "due", "parent", "owner", "verified"}


def cmd_set(args) -> int:
    field, value = args.field, args.value
    if field not in SETTABLE and field not in ("started", "finished"):
        die(f"field '{field}' is not settable via `set` "
            f"(settable: {sorted(SETTABLE | {'started', 'finished'})})")
    # An empty value is never a valid field — it would write `next: ` and exit 0,
    # leaving a key that reads as set to every query. Removal is `unset`'s job.
    if value.strip() == "":
        die(f"empty value for '{field}' — use `brain unset {args.page} {field}` to remove it")
    path = resolve_page(args.page)
    page = parse_page(path)
    if not page.has_fm:
        die(f"{path} has no frontmatter")

    if field == "status":
        if value not in STATUSES:
            die(f"status must be one of {STATUSES}")
        previous = page.fields.get("status")
        page.fields["status"] = value
        # Stamp only when the status actually *crosses* into active/done. Setting
        # a status to the value the page already carries is a no-op, not a
        # lifecycle event — without this guard, re-setting `status active` on a
        # long-running page that has no `started` (an area or moc, which never
        # gets one) invents a start date of today.
        if value != previous:
            if value == "active" and not page.fields.get("started"):
                page.fields["started"] = today()
            if value == "done" and not page.fields.get("finished"):
                page.fields["finished"] = today()
    elif field == "attention":
        if value not in ATTENTIONS:
            die(f"attention must be one of {ATTENTIONS} (unset it for ordinary work)")
        page.fields["attention"] = value
    elif field in DATE_FIELDS:
        # `today` is accepted as a convenience so callers never hand-type a date
        # (and so can't accidentally copy one out of the corpus).
        if value == "today":
            value = today()
        if not is_valid_date(value):
            die(f"{field} must be an ISO YYYY-MM-DD date (or 'today')")
        page.fields[field] = value
    else:
        if field == "parent" and value and "[[" not in value:
            value = f"[[{value}]]"  # a parent is a reference — gate-visible
        page.fields[field] = value

    page.fields["updated"] = today()
    errs, _ = validate_page(page, required_fm=True)
    if errs:
        die("refusing to write invalid page:\n  " + "\n  ".join(errs))
    write_page(page)
    print(f"{rel(path)}: {field} = {value}")
    return 0


def cmd_unset(args) -> int:
    # Remove an optional field. Required fields are refused (deleting one would
    # produce an invalid page); the write is re-validated regardless.
    field = args.field
    if field in REQUIRED:
        die(f"cannot unset required field '{field}' (required: {REQUIRED})")
    path = resolve_page(args.page)
    page = parse_page(path)
    if not page.has_fm:
        die(f"{path} has no frontmatter")
    if field not in page.fields:
        print(f"{rel(path)}: {field} already unset")
        return 0
    del page.fields[field]
    if field in page.order:
        page.order.remove(field)
    page.fields["updated"] = today()
    errs, _ = validate_page(page, required_fm=True)
    if errs:
        die("refusing to write invalid page:\n  " + "\n  ".join(errs))
    write_page(page)
    print(f"{rel(path)}: {field} unset")
    return 0


def cmd_done(args) -> int:
    path = resolve_page(args.page)
    page = parse_page(path)
    if not page.has_fm:
        die(f"{path} has no frontmatter")
    page.fields["status"] = "done"
    if not page.fields.get("finished"):
        page.fields["finished"] = today()
    page.fields["updated"] = today()
    errs, _ = validate_page(page, required_fm=True)
    if errs:
        # The problems necessarily pre-date this command (done only touches
        # status/finished/updated) — point at the remedy, not just the refusal.
        die("refusing to write invalid page — these problems pre-date `done`; "
            "fix the listed fields (or run /brain --sync) and retry:\n  "
            + "\n  ".join(errs))
    write_page(page)
    print(f"{rel(path)}: done ({page.fields['finished']})")
    return 0


def _normalize_paths(paths: list) -> list:
    """The repair-on-drift pass; returns the store-relative paths it changed."""
    changed = []
    for path in paths:
        if not path.exists():
            continue
        page = parse_page(path)
        if not page.has_fm:
            continue
        before = serialize(page)
        st = str(page.fields.get("status", "")).lower()
        page.fields["status"] = STATUS_SYNONYMS.get(st, st)
        kd = str(page.fields.get("kind", "")).lower()
        page.fields["kind"] = KIND_SYNONYMS.get(kd, kd)
        if isinstance(page.fields.get("tags"), list):
            page.fields["tags"] = sorted(dict.fromkeys(page.fields["tags"]))
        if not page.fields.get("owner"):
            page.fields["owner"] = "me"
        # A bare `parent: hub` predating the writers' wrapping: make it the
        # wikilink the gate and mv both understand.
        pv = str(page.fields.get("parent") or "").strip()
        if pv and "[[" not in pv:
            page.fields["parent"] = f"[[{pv}]]"
        # Freshly-seeded scaffold pages carry the sentinel date; stamp them for real.
        for df in ("created", "updated"):
            if page.fields.get(df) == SCAFFOLD_DATE:
                page.fields[df] = today()
        after = serialize(page)
        if before != after:
            write_page(page)
            changed.append(rel(path))
    return changed


def cmd_normalize(args) -> int:
    paths = ([Path(p).resolve() for p in args.paths] if args.paths else all_pages())
    changed = _normalize_paths(paths)
    for c in changed:
        print(f"normalized {c}")
    if not changed:
        print("nothing to normalize")
    return 0


# --------------------------------------------------------------------------
# mv — move/rename a page, rewriting [[references]] across the store
#
# The mechanical half of the archive lifecycle (and of any rename): without
# it, moving a page silently breaks every path-qualified [[bucket/slug]] link
# pointing at it, and renaming breaks the bare ones too. Judgment stays with
# the caller: mv never changes status/kind — it warns on the mismatch instead.
# --------------------------------------------------------------------------

def _adopt_event(page: Page, parent: str | None) -> None:
    """Give a note moved out of raw/ the event shape's frontmatter. Its date is
    the capture date in its filename (the day it was written), else today;
    an existing frontmatter block keeps its fields and gains the tag."""
    m = re.match(r"(\d{4}-\d{2}-\d{2})-", page.slug)
    written = m.group(1) if m and is_valid_date(m.group(1)) else today()
    if not page.has_fm:
        h1 = re.search(r"^#\s+(.+?)\s*$", page.body, re.M)
        page.fields = {
            "title": h1.group(1) if h1 else page.slug.replace("-", " ").title(),
            "kind": "resource", "status": "done", "owner": "me",
            "created": written, "updated": today(),
        }
        page.order = list(page.fields)
        page.has_fm = True
    tags = list(page.fields.get("tags") or [])
    page.fields["tags"] = sorted(dict.fromkeys(tags + [EVENT_TAG]))
    if parent:
        page.fields["parent"] = parent if "[[" in parent else f"[[{parent}]]"
    errs, _ = validate_page(page, required_fm=True)
    if errs:
        die(f"moved, but the adopted frontmatter is invalid (fix by hand, then "
            f"brain check):\n  " + "\n  ".join(errs))
    write_page(page)


def cmd_mv(args) -> int:
    buckets = REQUIRED_BUCKETS + OPTIONAL_BUCKETS
    src = resolve_page(args.page)
    srel = rel(src)
    # v16: the one way out of raw/. raw/ holds what was EXCHANGED (received,
    # or sent and frozen as sent); a note you wrote for yourself (prep, a call
    # script) filed there by mistake is adopted as an event page: moved to
    # resources/, links rewritten, frontmatter stamped. Exchanged documents
    # never leave raw/.
    adopting = srel.startswith("raw/")
    if adopting:
        if not args.event:
            die(f"'{srel}' is in raw/, which is immutable — only a note you wrote "
                f"for yourself may leave it, as an event page: add --event")
        if srel == "raw/inbox.md":
            die("raw/inbox.md stays put — process its lines instead")
    elif args.event or args.parent:
        die("--event/--parent apply only when moving a note out of raw/ "
            "(use `brain set <page> parent …` on a page that is already one)")
    if not adopting and (len(Path(srel).parts) < 2 or Path(srel).parts[0] not in buckets):
        die(f"'{srel}' is not a bucket page — only pages under "
            f"{'/'.join(sorted(buckets))} can move (index/log/raw stay put)")

    dest = args.dest.strip("/")
    if dest.endswith(".md"):
        dest = dest[: -len(".md")]
    dparts = Path(dest).parts
    # Same component whitelist as `new` — mv must not mint paths new couldn't.
    if Path(args.dest).is_absolute() or len(dparts) < 2 or \
            not all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", s) for s in dparts):
        die(f"invalid destination '{args.dest}' — use <bucket>/<slug>, "
            f"e.g. archive/{src.stem}")
    if dparts[0] not in buckets:
        die(f"destination bucket '{dparts[0]}' must be one of {sorted(buckets)}")
    if adopting and dparts[0] != "resources":
        die("an event page lives in resources/ — use resources/<slug>")
    dst = brain_dir() / (dest + ".md")
    if dst.exists():
        die(f"destination already exists: {dest}.md")

    old_slug, new_slug = src.stem, dst.stem
    old_ref = srel[: -len(".md")]
    if new_slug != old_slug:
        clash = [rel(p) for p in _store_md_files()
                 if p.stem == new_slug and p.resolve() != src.resolve()]
        if clash:
            die(f"renaming to '{new_slug}' would make bare [[{new_slug}]] links "
                f"ambiguous with {', '.join(sorted(clash))} — pick another slug")
        # And the old bare form must be unambiguous too, or the rewrite would
        # steal links that mean the OTHER same-stem page — silently, since
        # retargeting also removes the lint error that would have flagged it.
        shared = [rel(p) for p in _store_md_files()
                  if p.stem == old_slug and p.resolve() != src.resolve()]
        if shared:
            die(f"bare [[{old_slug}]] links are ambiguous with "
                f"{', '.join(sorted(shared))} — fix them to the path form first "
                f"(brain links shows them)")

    dst.parent.mkdir(parents=True, exist_ok=True)
    src.rename(dst)
    # Bare slug at bucket top level, path otherwise — path also when the stem
    # is shared with another file, so the rewrite never mints an ambiguous ref.
    new_ref = page_ref(parse_page(dst), _dup_stems())

    # Reference rewrite: textual and store-wide, including log*.md — mechanically
    # retargeting a link preserves what an entry says, the same way rotate-log
    # moves entries verbatim. raw/ is immutable and the manual/README carry
    # example links, so those never change; code fences, comments and inline
    # code are skipped (what the linter says isn't a link, mv must not touch).
    # Bare [[slug]] links resolve by filename wherever the page lives, so they
    # are rewritten only on a rename. Padding ([[ slug ]]) is tolerated the
    # same way the linter tolerates it, and normalized away by the rewrite.
    pats = [(re.compile(r"\[\[[ \t]*" + re.escape(old_ref) + r"[ \t]*([\]|#])"),
             f"[[{new_ref}\\1")]
    if new_slug != old_slug:
        pats.append((re.compile(r"\[\[[ \t]*" + re.escape(old_slug) + r"[ \t]*([\]|#])"),
                     f"[[{new_ref}\\1"))
    rewritten, total = [], 0
    for f in _store_md_files():
        fr = rel(f)
        if fr in ("AGENTS.md", "CLAUDE.md", "README.md") or fr.startswith("raw/"):
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        n = 0
        for pat, repl in pats:
            text, k = _sub_outside_verbatim(pat, repl, text)
            n += k
        if n:
            f.write_text(text, encoding="utf-8")
            rewritten.append(fr)
            total += n

    moved = parse_page(dst)
    if adopting:
        _adopt_event(moved, args.parent)
        moved = parse_page(dst)
    if moved.has_fm:
        moved.fields["updated"] = today()
        write_page(moved)
        fld = moved.fields
        if dparts[0] == "archive" and fld.get("status") not in ("done", "archived"):
            print(f"note: status is '{fld.get('status')}' — archive/ holds finished "
                  f"work; brain set {new_ref} status archived", file=sys.stderr)
        elif dparts[0] != "archive" and fld.get("kind") \
                and KIND_BUCKET.get(fld["kind"]) != dparts[0]:
            print(f"note: kind '{fld['kind']}' pages normally live in "
                  f"{KIND_BUCKET.get(fld['kind'])}/ — moved anyway", file=sys.stderr)

    print(f"moved {srel} → {dest}.md"
          + (f" ({total} link(s) rewritten in {len(rewritten)} file(s): "
             f"{', '.join(rewritten)})" if rewritten else " (no links to rewrite)"))
    cmd_reindex(argparse.Namespace(check=False))
    return 0


# --------------------------------------------------------------------------
# review — the read-only briefing
#
# Writes NOTHING. It is the generated half of a "now" page: the goals rollup,
# what's in focus, what's gone quiet, what's blocked or overdue, what the
# clock says. The judgment half (why this ordering, what you're deliberately
# not doing) stays in mocs/now.md, which no command may rewrite.
# --------------------------------------------------------------------------

OVERSIZE_LINES = 300      # a page past this wants splitting
NOW_MAX_LINES = 60        # a `now` page with more *content* lines than this is
                          # holding generated content (see _now_content_lines:
                          # frontmatter, comments and blanks don't count)


def _read_focus() -> str | None:
    index = brain_dir() / "index.md"
    try:
        text = index.read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeDecodeError, OSError):
        return None
    m = re.search(r"^\*\*▶ Current focus:\*\*\s*(.+)$", text, re.M)
    return m.group(1).strip() if m else None


def _recent_log(limit: int) -> list:
    log = brain_dir() / "log.md"
    try:
        text = log.read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeDecodeError, OSError):
        return []
    return [ln for ln in text.splitlines() if ln.startswith("- ")][:limit]


def _log_dates() -> list:
    return [m.group(1) for ln in _recent_log(10_000)
            if (m := re.match(r"^- (\d{4}-\d{2}-\d{2}) ", ln))]


def _dstask_open() -> list:
    """Open dstask tasks. dstask emits JSON when stdout isn't a TTY."""
    state, out, _ = _run(["dstask"], 10)
    if state != "ok":
        return []
    try:
        import json
        data = json.loads(out)
    except ValueError:
        return []
    return [t for t in data if t.get("status") in ("pending", "active")]


def _inbox_count() -> int:
    inbox = brain_dir() / "raw" / "inbox.md"
    try:
        text = inbox.read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeDecodeError, OSError):
        return 0
    return sum(1 for ln in text.splitlines() if ln.startswith("- "))


def _page_lines(page: Page) -> int:
    try:
        return len(page.path.read_text(encoding="utf-8").splitlines())
    except (OSError, UnicodeDecodeError):
        return 0


def _quiet_days(p: Page) -> int | None:
    # `verified` is the real signal — when the page's claims were last
    # checked against reality. `updated` moves on a typo fix, so it is only
    # the fallback for pages that have never been verified.
    return days_since(p.fields.get("verified") or p.fields.get("updated") or "")


_CHECKBOX_RE = re.compile(r"^\s*[-*]\s+\[([ xX])\]", re.M)


def _milestones(page: Page) -> tuple | None:
    """(done, total) over the checkbox lines under the body's '## Milestones'
    heading, or None when the section or its checkboxes don't exist — so
    callers omit the figure rather than print 0/0. Counted at read time and
    never written back: a stored percentage is a second copy that rots.
    Verbatim regions are blanked first, so an example checkbox in a comment
    or code fence is not a milestone."""
    body = _lintable(page.body)
    m = re.search(r"^##\s+Milestones\s*$", body, re.M)
    if m is None:
        return None
    section = body[m.end():]
    nxt = re.search(r"^#{1,2}\s", section, re.M)  # ### subsections stay inside
    if nxt:
        section = section[: nxt.start()]
    boxes = _CHECKBOX_RE.findall(section)
    if not boxes:
        return None
    return sum(1 for b in boxes if b.strip()), len(boxes)


def _parent_match(child, page) -> bool:
    """Whether `child`'s `parent` names `page`. A bare ref matches by stem,
    but a path-form ref (mv's rewrite) must match the page's real path: stems
    collide across buckets, and a goals/x page must not claim work pointed at
    areas/x."""
    v = _ref_target(str(child.fields.get("parent") or ""))
    if "/" in v:
        return v.removesuffix(".md") == rel(page.path).removesuffix(".md")
    return v == page.slug


def _descendants(root, pages: list) -> list:
    """Every page whose `parent` chain reaches `root` — the area → goal →
    project → event/digest tree, walked breadth-first. Cycle-safe."""
    seen, out, frontier = {root.path}, [], [root]
    while frontier:
        nxt = [p for p in pages if p.path not in seen
               and any(_parent_match(p, f) for f in frontier)]
        for p in nxt:
            seen.add(p.path)
        out += nxt
        frontier = nxt
    return out


def _goal_rollup(pages: list) -> list:
    """The goals layer, derived entirely at read time. Per live goal: its live
    children (WORK_KINDS pages whose `parent` names it), milestone counts and
    the two week-plan flags — ORPHANED (no live child to move it) and STALLED
    (the goal and every live child quiet beyond GOAL_STALL_DAYS; one touched
    page anywhere in the tree clears it)."""
    live = [p for p in pages if p.fields.get("status") in LIVE_STATUSES]
    out = []
    for g in (p for p in live if p.fields.get("kind") == "goal"):
        children = [c for c in live
                    if c is not g and c.fields.get("kind") in WORK_KINDS
                    and _parent_match(c, g)]
        # A page without a usable date can't vouch for movement, so it counts
        # as untouched rather than shielding the goal from the flag.
        stalled = all((q := _quiet_days(p)) is None or q > GOAL_STALL_DAYS
                      for p in [g, *children])
        out.append({
            "page": g, "children": children, "quiet": _quiet_days(g),
            "milestones": _milestones(g),
            "orphaned": not children, "stalled": stalled,
        })
    return out


def _goal_json(g: dict) -> dict:
    ms = g["milestones"]
    return dict(
        page_json(g["page"]), quiet_days=g["quiet"],
        milestones=None if ms is None else {"done": ms[0], "total": ms[1]},
        orphaned=g["orphaned"], stalled=g["stalled"],
        children=[dict(page_json(c), quiet_days=_quiet_days(c))
                  for c in g["children"]])


def _raw_digests(pages: list) -> tuple:
    """(undigested, drifted). `undigested`: (raw path, KiB, days since its
    filename's capture date or None) for each raw/ markdown file of at least
    DIGEST_MIN_BYTES that no digest page's `source` names. `drifted`: digest
    pages whose source no longer matches the pinned sha256."""
    digested, drifted = set(), []
    for p in pages:
        if not has_tag(p, DIGEST_TAG):
            continue
        src = _raw_file(str(p.fields.get("source") or ""))
        if src is None:
            continue
        digested.add(src.resolve())
        if p.fields.get("sha256") and sha256_of(src) != p.fields["sha256"]:
            drifted.append(p)
    raw = brain_dir() / "raw"
    undigested = []
    for f in sorted(raw.rglob("*.md")) if raw.is_dir() else []:
        if f.name == "inbox.md" or f.resolve() in digested:
            continue
        size = f.stat().st_size
        if size < DIGEST_MIN_BYTES:
            continue
        m = re.match(r"(\d{4}-\d{2}-\d{2})-", f.name)
        undigested.append((rel(f), size // 1024, days_since(m.group(1)) if m else None))
    return undigested, drifted


def _collect(stale_days: int) -> dict:
    # One unreadable file (a non-UTF-8 export dropped into resources/, say)
    # must not take review/health down with a traceback: health runs
    # unattended, and a crash there silently blanks ALL vitals. The gate
    # (check) still hard-fails on such files; here they become a signal.
    pages, unreadable = [], []
    for path in all_pages():
        try:
            pg = parse_page(path)
        except (UnicodeDecodeError, OSError):
            unreadable.append(rel(path))
            continue
        if pg.has_fm:
            pages.append(pg)
    live = [p for p in pages if is_live_work(p)]
    now = today()
    undigested, drifted = _raw_digests(pages)

    return {
        "undigested": undigested,
        "digest_drift": drifted,
        "focus_pointer": _read_focus(),
        "goals": _goal_rollup(pages),
        "focus": [p for p in live if p.fields.get("attention") == "focus"],
        "working": [p for p in live if not p.fields.get("attention")],
        "tracking": [p for p in live if p.fields.get("attention") == "tracking"],
        "blocked": [p for p in pages if p.fields.get("status") == "blocked"],
        "overdue": [p for p in pages
                    if (d := p.fields.get("due")) and is_valid_date(str(d))
                    and d < now and p.fields.get("status") not in ("done", "archived")],
        "quiet": sorted(((p, q) for p in live if (q := _quiet_days(p)) is not None
                         and q > stale_days), key=lambda t: -t[1]),
        "unverified": [p for p in live if not p.fields.get("verified")],
        "oversized": sorted(((p, n) for p in pages
                             if (n := _page_lines(p)) > OVERSIZE_LINES),
                            key=lambda t: -t[1]),
        "unreadable": unreadable,
        "pages": pages,
    }


_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)


def _now_content_lines(body: str) -> int:
    """Count what a `now` page actually says, not how long its file is.

    Measuring the whole file charged the template's own scaffold against the
    budget: frontmatter, the `<!-- REWRITE … -->` instructions and markdown
    spacing come to ~36 lines before a word of judgment is written, so a page
    holding no generated content at all could still trip NOW_MAX_LINES. The
    threshold is about content volume, so only content is counted — frontmatter
    never reaches here (`Page.body` starts after the closing `---`), and HTML
    comments and blank lines are dropped.
    """
    stripped = _HTML_COMMENT_RE.sub("", body)
    unterminated = stripped.find("<!--")   # malformed comment: ignore the rest
    if unterminated != -1:
        stripped = stripped[:unterminated]
    return sum(1 for line in stripped.splitlines() if line.strip())


NOW_STALE_DAYS = 14       # `now` judgment this far behind the log has been overtaken


def _now_signals() -> tuple[int, int | None] | None:
    """`(content lines, days behind the newest log entry)` for `mocs/now.md`.

    None when the page is missing or unreadable; `behind` is None when it can't
    be derived. Both detector arms read this, so the thresholds live in one
    place and `review` and `health` can never disagree about which one fired.
    """
    now_page = brain_dir() / "mocs" / "now.md"
    if not now_page.exists():
        return None
    try:
        page = parse_page(now_page)
    except (UnicodeDecodeError, OSError):
        return None
    upd = page.fields.get("updated") if page.has_fm else None
    dates = _log_dates()
    behind = None
    if upd and dates and is_valid_date(str(upd)) and is_valid_date(dates[0]):
        behind = (datetime.date.fromisoformat(dates[0])
                  - datetime.date.fromisoformat(str(upd))).days
    return _now_content_lines(page.body), behind


def _now_faults() -> tuple[int, int | None, bool, bool] | None:
    """The signals plus which arm each trips. None when the page is fine.

    The two faults are independent and unrelated: a page can be too long, too
    stale, or both, and each wants different advice — trimming a page that is
    merely stale is the wrong move.
    """
    signals = _now_signals()
    if signals is None:
        return None
    lines, behind = signals
    oversized = lines > NOW_MAX_LINES
    stale = behind is not None and behind > NOW_STALE_DAYS
    if not (oversized or stale):
        return None
    return lines, behind, oversized, stale


def _now_warning() -> str | None:
    """`review`'s detail block: what is wrong, and what to do about it."""
    faults = _now_faults()
    if faults is None:
        return None
    lines, behind, oversized, stale = faults
    head = f"now.md — {lines} lines of content"
    if stale:
        head += f", {behind}d behind the newest log entry"
    notes = []
    if oversized:
        notes.append("⚠ likely holds content `brain review` now generates; keep only "
                     "why this ordering and what you're deliberately not doing")
    if stale:
        notes.append("⚠ the work moved on without it — re-read it, rewrite the judgment "
                     "that changed, and delete what has been settled")
    return "\n".join([head] + [f"   {n}" for n in notes])


def _now_health() -> str | None:
    """`health`'s one-liner, naming the fault that actually fired."""
    faults = _now_faults()
    if faults is None:
        return None
    _, behind, oversized, stale = faults
    if oversized and stale:
        return f"now.md needs trimming and is {behind}d stale (see brain review)"
    if oversized:
        return "now.md needs trimming (see brain review)"
    return f"now.md is {behind}d behind the log (see brain review)"


def _fmt(p: Page, width: int) -> str:
    f = p.fields
    bits = f"{page_ref(p):{width}} {f.get('status',''):8}"
    q = _quiet_days(p)
    seen = "verified" if f.get("verified") else "updated"
    bits += f" {seen} {q}d" if q is not None else ""
    if f.get("due"):
        bits += f" · due {f['due']}"
    if f.get("progress"):
        bits += f" · {f['progress']}"
    line = bits.rstrip()
    if f.get("next"):
        line += f"\n{' ' * 4}→ {f['next']}"
    return line


def _fmt_goal(g: dict, width: int) -> str:
    """One goal's rollup block: the goal line (flags ride it), its next move,
    then each live child one level deeper."""
    p = g["page"]
    f = p.fields
    bits = f"{page_ref(p):{width}} {f.get('status',''):8}"
    if f.get("attention"):
        bits += f" · `{f['attention']}`"
    if f.get("parent"):
        bits += f" · ↑ {_ref_target(f['parent']).rsplit('/', 1)[-1]}"
    if f.get("due"):
        bits += f" · due {f['due']}"
    q = g["quiet"]
    if q is not None:
        bits += f" · {'verified' if f.get('verified') else 'updated'} {q}d"
    if g["milestones"]:
        done, total = g["milestones"]
        bits += f" · milestones {done}/{total}"
    if g["orphaned"]:
        bits += "  ⚠ ORPHANED"
    if g["stalled"]:
        bits += "  ⚠ STALLED"
    lines = [bits.rstrip()]
    if f.get("next"):
        lines.append(f"{' ' * 4}→ {f['next']}")
    for c in g["children"]:
        cf = c.fields
        cq = _quiet_days(c)
        cage = f" {'verified' if cf.get('verified') else 'updated'} {cq}d" \
            if cq is not None else ""
        lines.append(f"    {page_ref(c):{width}} {cf.get('status',''):8}{cage}".rstrip())
    return "\n".join(lines)


def cmd_review(args) -> int:
    if args.since is not None:
        return _review_window(args)
    d = _collect(args.stale)
    if args.json:
        import json
        print(json.dumps({
            "date": today(),
            "focus_pointer": d["focus_pointer"],
            "goals": [_goal_json(g) for g in d["goals"]],
            **{k: [page_json(p) for p in d[k]]
               for k in ("focus", "working", "tracking", "blocked", "overdue",
                         "unverified")},
            "quiet": [dict(page_json(p), quiet_days=n) for p, n in d["quiet"]],
            "oversized": [dict(page_json(p), lines=n) for p, n in d["oversized"]],
            "unreadable": d["unreadable"],
            "undigested": [{"path": r, "kib": k, "age_days": a}
                           for r, k, a in d["undigested"]],
            "digest_drift": [page_json(p) for p in d["digest_drift"]],
            "dstask_open": len(_dstask_open()),
            "inbox_pending": _inbox_count(),
        }, indent=2))
        return 0

    refs = [page_ref(p) for p in d["pages"]] or [""]
    w = min(max(len(r) for r in refs), 34)
    out = [f"brain — {today()}"]
    if d["focus_pointer"]:
        out += ["", f"▶ Focus  {d['focus_pointer']}"]

    if d["goals"]:
        out += ["", f"Goals ({len(d['goals'])})"]
        out += [f"  {_fmt_goal(g, w)}" for g in d["goals"]]

    for title, key in (("Focus", "focus"), ("Working", "working"),
                       ("Tracking", "tracking")):
        if d[key]:
            out += ["", f"{title} ({len(d[key])})"]
            out += [f"  {_fmt(p, w)}" for p in d[key]]

    for title, key in (("Blocked", "blocked"), ("Overdue", "overdue")):
        out += ["", f"{title} ({len(d[key])})"]
        out += [f"  {_fmt(p, w)}" for p in d[key]] or ["  (none)"]

    out += ["", f"Gone quiet > {args.stale}d ({len(d['quiet'])})"]
    out += [f"  {_fmt(p, w)}" for p, _ in d["quiet"]] or ["  (none)"]

    if d["unverified"]:
        shown = [page_ref(p) for p in d["unverified"][:8]]
        more = len(d["unverified"]) - len(shown)
        out += ["", f"Never verified ({len(d['unverified'])})",
                "  " + ", ".join(shown) + (f", … {more} more" if more else "")]
    if d["oversized"]:
        out += ["", f"Oversized > {OVERSIZE_LINES} lines ({len(d['oversized'])})"]
        out += [f"  {page_ref(p):{w}} {n} lines" for p, n in d["oversized"]]
    if d["unreadable"]:
        out += ["", f"Unreadable ({len(d['unreadable'])})",
                "  " + ", ".join(d["unreadable"])]
    if d["undigested"]:
        out += ["", f"Undigested raw ≥ {DIGEST_MIN_BYTES // 1024} KiB "
                    f"({len(d['undigested'])}) — brain new resource <slug> "
                    f"--digest-of <file> --parent <page>"]
        out += [f"  {r} ({k} KiB)" for r, k, _ in d["undigested"]]
    if d["digest_drift"]:
        out += ["", f"Digest source changed ({len(d['digest_drift'])}) — raw/ is "
                    f"immutable; see brain check"]
        out += [f"  {page_ref(p)}" for p in d["digest_drift"]]

    nw = _now_warning()
    if nw:
        out += ["", nw]

    recent = _recent_log(args.log)
    if recent:
        out += ["", f"Log (last {len(recent)})"] + [f"  {ln[2:]}" for ln in recent]

    tasks = _dstask_open()
    if tasks:
        out += ["", f"dstask ({len(tasks)} open)"]
        out += [f"  {t.get('id'):>3}  {'+' + ' +'.join(t.get('tags') or []):16} "
                f"{t.get('summary','')}" for t in tasks[:10]]
        if len(tasks) > 10:
            out.append(f"  … {len(tasks) - 10} more")

    pending = _inbox_count()
    if pending:
        out += ["", f"Inbox: {pending} pending — process with /brain"]

    print("\n".join(out))
    return 0


def _review_window(args) -> int:
    """The weekly cut: what moved inside a window, and what didn't."""
    cutoff = (_today() - datetime.timedelta(days=args.since)).isoformat()
    pages = [p for p in (parse_page(x) for x in all_pages()) if p.has_fm]

    def within(field):
        return [p for p in pages if (v := p.fields.get(field))
                and is_valid_date(str(v)) and str(v) >= cutoff]

    started, finished = within("started"), within("finished")
    touched = within("updated")
    entries = [ln for ln in _recent_log(10_000)
               if (m := re.match(r"^- (\d{4}-\d{2}-\d{2}) ", ln)) and m.group(1) >= cutoff]
    untouched = [p for p in pages if is_live_work(p) and p not in touched]

    if args.json:
        import json
        print(json.dumps({
            "window_start": cutoff, "window_end": today(),
            "started": [page_json(p) for p in started],
            "finished": [page_json(p) for p in finished],
            "touched": [page_json(p) for p in touched],
            "untouched_live": [page_json(p) for p in untouched],
            "log_entries": len(entries),
        }, indent=2))
        return 0

    def names(ps):
        return ", ".join(page_ref(p) for p in ps) or "(none)"

    untouched_lines = [f"  {page_ref(p)}" for p in untouched] or ["  (none)"]
    print("\n".join([
        f"Window {cutoff} → {today()}",
        "",
        f"Started ({len(started)})    {names(started)}",
        f"Finished ({len(finished)})   {names(finished)}",
        f"Touched ({len(touched)})    {names(touched)}",
        f"Log entries  {len(entries)}",
        "",
        f"Live but untouched in window ({len(untouched)})",
        *untouched_lines,
    ]))
    return 0


# --------------------------------------------------------------------------
# capture — the zero-friction inbox
# --------------------------------------------------------------------------

def cmd_capture(args) -> int:
    text = sys.stdin.read() if args.text == "-" else args.text
    if not text.strip():
        die("nothing to capture (empty input)")
    raw = brain_dir() / "raw"
    raw.mkdir(parents=True, exist_ok=True)

    if args.title:
        # Substantial source material: its own immutable raw file, never edited.
        path = raw / f"{today()}-{args.title}.md"
        if path.exists():
            die(f"{rel(path)} already exists (raw captures are immutable)")
        path.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
        print(f"wrote {rel(path)} ({len(text)} bytes)")
        return 0

    # Time comes from the clock like every other date in this store.
    stamp = _now().strftime("%Y-%m-%d %H:%M")
    entry = f"- {stamp} — {' '.join(text.split())}"
    inbox = raw / "inbox.md"
    if not inbox.exists():
        inbox.write_text(
            "# Inbox\n\nUnprocessed captures. Compile into pages, then delete the "
            "line.\n\n" + entry + "\n", encoding="utf-8")
    else:
        body = inbox.read_text(encoding="utf-8").rstrip("\n")
        inbox.write_text(body + "\n" + entry + "\n", encoding="utf-8")
    print(f"raw/inbox.md ← 1 entry ({_inbox_count()} pending)")
    return 0


def cmd_today(args) -> int:
    # Authoritative "now" from the system clock — so callers never infer the
    # date from corpus content (log.md / page dates are data, not "today").
    # The test clock (BRAIN_TEST=1 + BRAIN_TODAY/BRAIN_NOW) applies here too.
    print(today())
    return 0


def _log_insert(text: str | None, entry: str) -> str:
    """log.md's text with `entry` placed newest-first. Pure, so `brain commit`
    can apply the same entry to the working file AND to the staged version —
    which is what keeps another session's uncommitted entries out of a commit."""
    if text is None:
        return f"# Log\n\nAppend-only activity log. Newest first.\n\n{entry}\n"
    lines = text.splitlines()
    idx = next((i for i, ln in enumerate(lines) if ln.startswith("- ")), None)
    if idx is None:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ["", entry]
    else:
        lines.insert(idx, entry)  # newest first, above existing entries
    return "\n".join(lines) + "\n"


def _append_log_entry(message: str) -> str:
    """Prepend a dated entry (newest first), dating it from the system clock."""
    log = brain_dir() / "log.md"
    entry = f"- {today()} — {message}"
    old = log.read_text(encoding="utf-8") if log.exists() else None
    log.write_text(_log_insert(old, entry), encoding="utf-8")
    return entry


def cmd_log(args) -> int:
    log = brain_dir() / "log.md"

    if args.for_page:
        # This page's slice of the timeline, so page bodies don't need to
        # re-narrate what log.md already records.
        ref = resolve_page(args.for_page)
        slug = slug_of(ref)
        hits = [ln for ln in _recent_log(10_000)
                if f"[[{slug}]]" in ln or f"[[{rel(ref)[:-3]}]]" in ln]
        for extra in (brain_dir() / "log-archive").glob("*.md") \
                if (brain_dir() / "log-archive").is_dir() else []:
            hits += [ln for ln in extra.read_text(encoding="utf-8").splitlines()
                     if ln.startswith("- ") and f"[[{slug}]]" in ln]
        print("\n".join(sorted(set(hits), reverse=True)) or f"(no log entries for {slug})")
        return 0

    if not args.message:
        die("log needs a message (or --for <page> to read a page's entries)")
    # The date comes from the system clock so it is never hand-typed (and thus
    # never inferred from the corpus).
    print(_append_log_entry(args.message))
    return 0


# --------------------------------------------------------------------------
# rotate-log — mechanical rotation of log.md's tail into log-archive/
#
# Pure mechanics, no judgment: entries move verbatim, newest-first order is
# preserved everywhere, and nothing is summarised — so the agent runs it the
# moment `health`/`review` flags the log as oversized, without asking.
# --------------------------------------------------------------------------

LOG_MAX_LINES = 400       # log.md past this wants rotating (mirrored in AGENTS.md)
LOG_KEEP_ENTRIES = 150    # newest entries kept hot in log.md by rotate-log


def _log_entry_groups(lines: list) -> tuple:
    """Split log lines into (head, groups, tail). `head` is everything before
    the first dated entry; each group is one `- YYYY-MM-DD …` entry plus its
    continuation lines (blank or indented — they move with the entry so
    nothing is orphaned); `tail` starts at the first non-indented line that is
    not a dated entry (trailing free text someone appended), and stays in
    log.md rather than being mis-filed into an archive as a continuation."""
    first = next((i for i, ln in enumerate(lines)
                  if re.match(r"^- \d{4}-\d{2}-\d{2}", ln)), None)
    if first is None:
        return lines, [], []
    head, groups, cur, tail = lines[:first], [], [], []
    for idx in range(first, len(lines)):
        ln = lines[idx]
        if re.match(r"^- \d{4}-\d{2}-\d{2}", ln):
            if cur:
                groups.append(cur)
            cur = [ln]
        elif not ln.strip() or ln.startswith((" ", "\t")):
            cur.append(ln)
        else:
            tail = lines[idx:]
            break
    if cur:
        groups.append(cur)
    return head, groups, tail


def cmd_rotate_log(args) -> int:
    log = brain_dir() / "log.md"
    if not log.exists():
        print("no log.md")
        return 0
    lines = log.read_text(encoding="utf-8").splitlines()
    if len(lines) <= args.threshold and not args.force:
        print(f"log.md is {len(lines)} lines (<= {args.threshold}) — nothing to rotate")
        return 0
    head, groups, tail = _log_entry_groups(lines)
    hot, cold = groups[:args.keep], groups[args.keep:]  # newest-first: tail = oldest
    # health flags on LINES while we keep by ENTRIES; when entries run long
    # (continuation lines), shrink the hot window further until the log fits
    # the threshold — never below a small floor — so the health-flag →
    # rotate-log loop converges instead of nagging forever with a no-op remedy.
    floor = min(20, len(groups))
    while len(hot) > floor and \
            len(head) + len(tail) + sum(len(g) for g in hot) > args.threshold:
        cold.insert(0, hot.pop())
    if not cold:
        print(f"log.md has only {len(groups)} entries — nothing to rotate")
        return 0
    archive_dir = brain_dir() / "log-archive"
    archive_dir.mkdir(exist_ok=True)

    # The rotated tail goes to one file per year. Within a file newest stays
    # first, and entries from a later rotation are newer than anything already
    # archived for that year — so they are inserted above the existing entries.
    by_year: dict = {}
    for g in cold:
        by_year.setdefault(g[0][2:6], []).append(g)
    for year in sorted(by_year):
        f = archive_dir / f"{year}.md"
        moved = [ln for g in by_year[year] for ln in g]
        if f.exists():
            ohead, ogroups, otail = _log_entry_groups(f.read_text(encoding="utf-8").splitlines())
            body = ohead + moved + [ln for g in ogroups for ln in g] + otail
        else:
            body = [f"# Log archive {year}", "",
                    "Rotated out of log.md by `brain rotate-log`. Newest first.", ""] + moved
        f.write_text("\n".join(body).rstrip("\n") + "\n", encoding="utf-8")

    new_lines = head + [ln for g in hot for ln in g] + tail
    log.write_text("\n".join(new_lines).rstrip("\n") + "\n", encoding="utf-8")
    dest = ", ".join(f"log-archive/{y}.md" for y in sorted(by_year))
    print(f"rotated {len(cold)} entries → {dest}; log.md now "
          f"{len(new_lines)} lines ({len(hot)} entries)")
    print("commit with: brain commit -m "
          + shlex.quote(msg_rotate_log(len(cold))) + " log.md "
          + " ".join(f"log-archive/{y}.md" for y in sorted(by_year)))
    return 0


# --------------------------------------------------------------------------
# health — one line of store vitals, built to be surfaced ambiently
#
# Everything here is a pull-only signal somewhere else (review, check, the
# version note); health exists because none of those are seen unless someone
# runs them. It is read-only, deterministic, SILENT when the store is clean
# (so ambient consumers have nothing to relay), and exits non-zero on any
# breach so a timer can turn it into a notification.
# --------------------------------------------------------------------------

HEALTH_LOG_QUIET_DAYS = 7   # days without a log entry before health mentions it
HEALTH_INBOX_AGE_DAYS = 3   # a pending capture older than this is a breach
HEALTH_DIGEST_AGE_DAYS = 7  # a heavy raw file undigested longer than this is flagged


def _inbox_oldest_days() -> int | None:
    inbox = brain_dir() / "raw" / "inbox.md"
    try:
        text = inbox.read_text(encoding="utf-8")
    except (FileNotFoundError, UnicodeDecodeError, OSError):
        return None
    ages = [d for ln in text.splitlines()
            if (m := re.match(r"^- (\d{4}-\d{2}-\d{2})", ln))
            and (d := days_since(m.group(1))) is not None]
    return max(ages, default=None)


def _remote_state(fetch: bool) -> dict | None:
    """Ahead/behind counts vs origin. Fail-soft by design: any git or network
    problem returns None — health must never error on an offline laptop."""
    d = str(brain_dir())
    # Respect an existing GIT_SSH_COMMAND (it may carry keys/config the push
    # depends on); the subprocess timeout is the real hang protection anyway.
    env = dict(os.environ)
    env.setdefault("GIT_SSH_COMMAND", "ssh -oBatchMode=yes")
    # Parsed defensively OUTSIDE the git try-block: a malformed value must not
    # silently disable the whole remote check via the ValueError handler below.
    try:
        fetch_timeout = int(os.environ.get("BRAIN_FETCH_TIMEOUT", "4"))
    except ValueError:
        fetch_timeout = 4

    def git(*a, timeout=5):
        return _run(["git", "-C", d, *a], timeout, env=env)

    if git("remote", "get-url", "origin").state != "ok":
        return None
    branch_p = git("symbolic-ref", "--short", "HEAD")
    if branch_p.state != "ok":
        return None
    branch = branch_p.stdout.strip()
    if fetch:
        # Offline/slow (a timeout or an error): fall back to the last-fetched state.
        git("fetch", "--quiet", "origin", branch, timeout=fetch_timeout)
    if git("rev-parse", "--verify", "--quiet", f"origin/{branch}").state != "ok":
        return None
    ahead = git("rev-list", "--count", f"origin/{branch}..HEAD")
    behind = git("rev-list", "--count", f"HEAD..origin/{branch}")
    if ahead.state != "ok" or behind.state != "ok":
        return None
    try:
        return {"ahead": int(ahead.stdout.strip()), "behind": int(behind.stdout.strip())}
    except ValueError:
        return None


def cmd_health(args) -> int:
    if not brain_dir().is_dir():
        return 0  # no store on this machine — never nag, never fail

    issues = []  # (key, one human-readable segment)

    sv = store_version()
    if sv != TEMPLATE_VERSION:
        seen = "unstamped" if sv is None else f"v{sv}"
        issues.append(("version_drift",
                       f"store {seen} < cli v{TEMPLATE_VERSION} — run brain sync"))

    if (brain_dir() / ".git").is_dir() and _hooks_problems():
        issues.append(("hooks", "commit gate not installed — run brain hooks --install"))

    d = _collect(args.stale)
    if d["overdue"]:
        issues.append(("overdue", f"{len(d['overdue'])} overdue"))
    if d["quiet"]:
        issues.append(("quiet", f"{len(d['quiet'])} gone quiet >{args.stale}d"))
    if d["unverified"]:
        issues.append(("unverified", f"{len(d['unverified'])} never verified"))

    stalled = sum(1 for g in d["goals"] if g["stalled"])
    orphaned = sum(1 for g in d["goals"] if g["orphaned"])
    if stalled or orphaned:
        parts = [f"{stalled} goal(s) stalled"] if stalled else []
        if orphaned:
            parts.append(f"{orphaned} orphaned" if stalled
                         else f"{orphaned} goal(s) orphaned")
        issues.append(("goals", ", ".join(parts)))

    pending, oldest = _inbox_count(), _inbox_oldest_days()
    # An undated pending line (hand-added, not via `capture`) can't age-gate —
    # flag it rather than letting it hide behind the missing timestamp.
    if pending and (oldest is None or oldest >= HEALTH_INBOX_AGE_DAYS):
        age = f"oldest {oldest}d" if oldest is not None else "age unknown"
        issues.append(("inbox", f"inbox {pending} pending ({age})"))

    dates = _log_dates()
    last_log = days_since(dates[0]) if dates else None
    if last_log is not None and last_log > HEALTH_LOG_QUIET_DAYS:
        issues.append(("log_quiet", f"last log entry {last_log}d ago"))

    log = brain_dir() / "log.md"
    try:
        loglines = log.read_text(encoding="utf-8").splitlines()
    except (FileNotFoundError, UnicodeDecodeError, OSError):
        loglines = []
    if len(loglines) > LOG_MAX_LINES:
        _, groups, _ = _log_entry_groups(loglines)
        # Only nag when rotate-log can actually act (it keeps a floor of ~20
        # entries) — otherwise the flag would loop forever with a no-op remedy.
        if len(groups) > 20:
            issues.append(("log_size",
                           f"log.md {len(loglines)} lines — run brain rotate-log"))

    # Fresh captures get a week to be digested, like the inbox gets three days:
    # the flag is for material that is being re-read raw, not for today's paste.
    old_raw = [r for r, _, age in d["undigested"]
               if age is None or age > HEALTH_DIGEST_AGE_DAYS]
    if old_raw:
        issues.append(("undigested", f"{len(old_raw)} heavy raw file(s) undigested "
                                     f"(see brain review)"))
    if d["digest_drift"]:
        issues.append(("digest_drift",
                       f"{len(d['digest_drift'])} digest source(s) changed — run brain check"))

    if d["unreadable"]:
        issues.append(("unreadable",
                       f"{len(d['unreadable'])} unreadable page(s): "
                       + ", ".join(d["unreadable"][:3])))

    # The gate blocks NEW broken links at commit time; this catches the ones
    # that predate the gate, or slipped in past a --no-verify it can't stop.
    lerrs, _ = _link_lint()
    if lerrs:
        issues.append(("links", f"{len(lerrs)} broken link(s) — run brain links"))

    now_fault = _now_health()
    if now_fault:
        issues.append(("now_rot", now_fault))

    remote = _remote_state(fetch=not args.no_fetch)
    if remote:
        if remote["behind"]:
            issues.append(("behind",
                           f"{remote['behind']} commit(s) behind remote — "
                           f"git -C ~/brain pull --rebase before writing"))
        if remote["ahead"]:
            issues.append(("ahead", f"{remote['ahead']} unpushed commit(s)"))

    if args.json:
        import json
        print(json.dumps({
            "date": today(), "ok": not issues,
            "issues": [{"key": k, "detail": s} for k, s in issues],
        }, indent=2))
        return 1 if issues else 0
    if issues:
        print(" | ".join(s for _, s in issues))
        return 1
    return 0  # clean: print nothing, so ambient consumers stay silent


# --------------------------------------------------------------------------
# commit (v17) — concurrent sessions
#
# Several agent sessions (any harness, any machine's clone) can be writing to
# the store at once, so "commit everything" means committing someone else's
# half-done work — and auto-pushing it. Three leaks, three fixes:
#   * `git add -A` stages every session's files  → `brain commit` stages only
#     the paths it is given, and refuses when foreign paths are already staged;
#   * log.md is shared: every session prepends to it → the session's entry is
#     passed as --log and written into the STAGED log.md as well as the
#     working one, so other sessions' uncommitted entries stay uncommitted;
#   * index.md and the directories are regenerated from the working tree,
#     which includes other sessions' unsaved pages → `reindex --staged`
#     (the pre-commit hook) regenerates them from the staged tree instead.
# --------------------------------------------------------------------------

# Regenerated from the staged tree by the pre-commit hook, so they may be
# staged without anyone having asked.
def _generated_files() -> set:
    return {"index.md"} | {m for m, _ in DIRECTORIES}


def _git_store(*args, input_text: str | None = None, check: bool = False) -> RunResult:
    """git in the store, through _run (no timeout: local operations, and a
    commit runs the gate). `check` raises CalledProcessError like subprocess."""
    cmd = ["git", "-C", str(brain_dir()), *args]
    r = _run(cmd, input_text=input_text)
    if check and r.state != "ok":
        raise subprocess.CalledProcessError(r.returncode if r.returncode is not None else -1,
                                            cmd, r.stdout, r.stderr or r.detail)
    return r


def _store_relpath(raw: str, cwd=None) -> str:
    """The store-relative form of a path argument. A bare relative path is
    ALWAYS store-relative, whatever the cwd: an agent in another repo names
    `projects/x.md` and means the store's. Only `./` and `../` resolve against
    the cwd (a shell user in a subdirectory), and every form must land inside
    the store."""
    store = brain_dir().resolve()
    p = Path(raw).expanduser()
    if p.is_absolute():
        base = p
    elif raw in (".", "..") or raw.startswith(("./", "../")):
        base = Path(cwd if cwd is not None else Path.cwd()) / p
    else:
        base = store / p
    try:
        relp = base.resolve().relative_to(store)
    except ValueError:
        die(f"{raw} is outside {store}")
    if str(relp) == ".":
        die(f"{raw} is the whole store — name the files to commit")
    return str(relp)


def _classify_path(relp: str) -> str:
    """Where a store-relative path exists: `tree` (the working tree, so
    `git add -A` stages its content or its deletion), `index` (tracked, gone
    from the tree: a deletion `git add -A` stages), `head` (only in the last
    commit, so already a staged deletion: nothing to add) or `none`."""
    wt = brain_dir() / relp
    if wt.exists() or wt.is_symlink():
        return "tree"
    if _git_store("ls-files", "--error-unmatch", "--", relp).returncode == 0:
        return "index"
    if _git_store("cat-file", "-e", f"HEAD:{relp}").returncode == 0:
        return "head"
    return "none"


def _stageable(paths: list, optional=()) -> list:
    """The subset of `paths` (store-relative) that `git add -A` can stage,
    after classifying every one: a path that exists nowhere is an error before
    anything is staged (a typo must not become a half-staged commit), and a
    HEAD-only path is already a staged deletion, so it is skipped."""
    todo, unknown = [], []
    for relp in paths:
        kind = _classify_path(relp)
        if kind in ("tree", "index"):
            todo.append(relp)
        elif kind == "none" and relp not in optional:
            unknown.append(relp)
    if unknown:
        die("\n".join(f"{p}: no such path in the working tree, the index or HEAD"
                      for p in unknown))
    return todo


def _git_add(todo: list) -> None:
    """`git add -A` of already-classified paths; git's refusal is an error."""
    if todo:
        r = _git_store("add", "-A", "--", *todo)
        if r.returncode != 0:
            die("staging failed:\n" + (r.stderr or r.stdout or r.detail).strip())


def _stage_paths(paths: list, optional=()) -> None:
    _git_add(_stageable(paths, optional))


def _stage_text(relp: str, text: str) -> None:
    sha = _git_store("hash-object", "-w", "--stdin", input_text=text, check=True).stdout.strip()
    _git_store("update-index", "--add", "--cacheinfo", f"100644,{sha},{relp}", check=True)


# --------------------------------------------------------------------------
# Commit messages the CLI writes — and the one grammar they all share.
#
# `brain commit` without -m names no page: just how many files changed in
# which bucket. Every message a writer produces is built from the format
# strings below, and GENERATED_MESSAGES is compiled from the SAME strings, so a
# changed format cannot silently fall out of the exemption the message rules
# give these messages (a generated message holds grammar words and integers
# only, whoever typed it, so it can never name a page).
# --------------------------------------------------------------------------

MECHANICAL_TRAILER = "Brain-Mechanical: true"
# Directories whose files count under their own name in a generated message,
# in the order the parts appear; every other path counts under `store`.
MESSAGE_BUCKETS = ("goals", "projects", "areas", "resources", "mocs", "archive",
                   "raw", "log-archive")
STORE_BUCKET = "store"
MSG_PART = "{bucket}: {n} file{s}"
MSG_PART_SEP = "; "
MSG_LOG_SUFFIX = ", log"
MSG_LOG_ONLY = "log"
MSG_STAMP = "brain sync: stamp v{version}"
MSG_REFRESH = "brain sync: mechanical refresh (v{old} → v{new})"
MSG_REINDEX = "brain sync: reindex after rebase"
MSG_ROTATE = "brain rotate-log: {n} entries"
MSG_TRANSFER = ("brain transfer: content of a v{version} store ({pages} pages, "
                "{raw} raw files, {renamed} renamed to neutral IDs)")


def msg_stamp(version: int) -> str:
    return MSG_STAMP.format(version=version)


def msg_refresh(old: int | None, new: int) -> str:
    return MSG_REFRESH.format(old="?" if old is None else old, new=new)


def msg_reindex_after_rebase() -> str:
    return MSG_REINDEX


def msg_rotate_log(n: int) -> str:
    return MSG_ROTATE.format(n=n)


def msg_transfer(version: int, pages: int, raw: int, renamed: int) -> str:
    return MSG_TRANSFER.format(version=version, pages=pages, raw=raw, renamed=renamed)


def mechanical(message: str) -> str:
    """`message` with the trailer that marks a mechanical commit."""
    return f"{message}\n\n{MECHANICAL_TRAILER}"


def _commit_message(paths: list, with_log: bool) -> str:
    """The generated message for these staged store-relative paths: one
    `<bucket>: N file(s)` part per bucket in the fixed order, joined by `; `,
    then `, log` when the commit adds a log entry. log.md itself is the log
    part, never a file of `store`; a commit holding only a log entry is `log`."""
    counts: dict = {}
    for p in paths:
        if p == "log.md":
            with_log = True
            continue
        top = p.split("/", 1)[0] if "/" in p else None
        bucket = top if top in MESSAGE_BUCKETS else STORE_BUCKET
        counts[bucket] = counts.get(bucket, 0) + 1
    parts = [MSG_PART.format(bucket=b, n=counts[b], s="" if counts[b] == 1 else "s")
             for b in MESSAGE_BUCKETS + (STORE_BUCKET,) if b in counts]
    if not parts and not with_log:
        raise ValueError("nothing to describe")
    if not with_log:
        return MSG_PART_SEP.join(parts)
    return MSG_PART_SEP.join(parts) + MSG_LOG_SUFFIX if parts else MSG_LOG_ONLY


def _fmt_regex(fmt: str, **fields) -> str:
    """A regex for a format string: its literal text escaped, each field
    replaced by the pattern named for it."""
    out = []
    for literal, name, _, _ in string.Formatter().parse(fmt):
        out.append(re.escape(literal))
        if name is not None:
            out.append(f"(?:{fields[name]})")
    return "".join(out)


def _generated_message_regexes() -> list:
    num = r"\d+"
    part = _fmt_regex(MSG_PART, bucket="|".join(map(re.escape, MESSAGE_BUCKETS + (STORE_BUCKET,))),
                      n=num, s="s?")
    bucket_form = (f"(?:{part}(?:{re.escape(MSG_PART_SEP)}{part})*(?:{re.escape(MSG_LOG_SUFFIX)})?"
                   f"|{re.escape(MSG_LOG_ONLY)})")
    cores = [
        bucket_form,
        _fmt_regex(MSG_STAMP, version=num),
        _fmt_regex(MSG_REFRESH, old=num + r"|\?", new=num),
        re.escape(MSG_REINDEX),
        _fmt_regex(MSG_ROTATE, n=num),
        _fmt_regex(MSG_TRANSFER, version=num, pages=num, raw=num, renamed=num),
    ]
    trailer = rf"(?:\n\n{re.escape(MECHANICAL_TRAILER)})?\n*"
    return [re.compile(core + trailer) for core in cores]


# Full-match patterns of every message the CLI writes (each optionally followed
# by the Brain-Mechanical trailer). A message that full-matches names nothing
# of the store's content; the message rules exempt it.
GENERATED_MESSAGES = _generated_message_regexes()


def is_generated_message(text: str) -> bool:
    return any(rx.fullmatch(text) for rx in GENERATED_MESSAGES)


def _covered(staged: str, paths: list) -> bool:
    """True when a staged path is one of `paths` or lies under a directory path."""
    return any(staged == p or staged.startswith(p + "/") for p in paths)


def cmd_commit(args) -> int:
    _refuse_test_clock()
    store = brain_dir()
    if not (store / ".git").is_dir():
        die(f"{store} is not a git repository")
    _require_hooks()
    # The store may be newer than this CLI (another machine already synced):
    # an old CLI does not know its rules, so it must not commit to it. HEAD,
    # the staged stamp and the working one all count: removing one copy must
    # not hide the others.
    skew = _skew_error(_visible_store_version())
    if skew:
        die(skew)
    paths = sorted(dict.fromkeys(_store_relpath(x) for x in args.paths))
    if "log.md" in paths and args.log:
        die("pass log.md OR --log, not both")
    # Classify before touching the index: a typo must not leave a half-staged commit.
    todo = _stageable(paths)
    staged = [ln for ln in _git_store("diff", "--cached", "--name-only").stdout.splitlines() if ln]
    foreign = [f for f in staged if not _covered(f, paths) and f not in _generated_files()]
    if foreign:
        die("other changes are already staged — most likely another session's, so they "
            "are not yours to commit:\n  " + "\n  ".join(foreign) + "\nLeave them alone; "
            "tell the user, and commit once that session has committed (or with their go-ahead).")
    _git_add(todo)
    if args.log:
        entry = f"- {today()} — {args.log}"
        wt = store / "log.md"
        wt.write_text(_log_insert(wt.read_text(encoding="utf-8") if wt.exists() else None,
                                  entry), encoding="utf-8")
        cur = _git_store("show", ":log.md")
        _stage_text("log.md", _log_insert(cur.stdout if cur.returncode == 0 else None, entry))
    if _git_store("diff", "--cached", "--quiet").returncode == 0:
        die("nothing to commit — none of the given paths changed")
    message = args.message
    if not message:
        names = [ln for ln in _git_store("diff", "--cached", "--name-only", "--no-renames")
                 .stdout.splitlines() if ln]
        # index.md and the directories are regenerated by the hook, not content
        content = [n for n in names if n not in _generated_files()] or names
        message = _commit_message(content, bool(args.log))
    r = _git_store("commit", "-m", message)
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    if r.returncode != 0:
        # Leave the session's own paths staged for the retry; nothing else was touched.
        die("commit failed (pre-commit gate?) — fix and rerun `brain commit`", r.returncode)
    return 0


def _reindex_staged() -> int:
    """The pre-commit hook's reindex: regenerate index.md and the directory
    columns from the STAGED tree, stage the results, and update a working copy
    only where it had no unstaged edits. Another session's unsaved page can
    then neither appear in this commit's catalog nor trip its link gate."""
    store = brain_dir()
    tmp = Path(tempfile.mkdtemp(prefix="brain-reindex-", dir=store / ".git"))
    try:
        # WP8: smudged plaintext under .git/, like _pages_at("index"); both move
        # to the in-memory staged blobs before encryption lands.
        _git_store("checkout-index", "--all", f"--prefix={tmp}/", check=True)
        before = os.environ.get("BRAIN_DIR")
        os.environ["BRAIN_DIR"] = str(tmp)
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                cmd_reindex(argparse.Namespace(check=False, staged=False))
        finally:
            if before is None:
                os.environ.pop("BRAIN_DIR", None)
            else:
                os.environ["BRAIN_DIR"] = before
        for relp in sorted(_generated_files()):
            gen = tmp / relp
            if not gen.exists():
                continue
            new = gen.read_text(encoding="utf-8")
            cur = _git_store("show", f":{relp}")
            staged_text = cur.stdout if cur.returncode == 0 else None
            if staged_text == new:
                continue
            _stage_text(relp, new)
            wt = store / relp
            wt_text = wt.read_text(encoding="utf-8") if wt.exists() else None
            if wt_text == staged_text:
                wt.write_text(new, encoding="utf-8")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


# --------------------------------------------------------------------------
# hooks — the commit gate and the auto-push, as shims into this CLI
#
# `brain hooks --install` writes a three-line shim per hook into the store's
# hooks directory and pins the store's LOCAL core.hooksPath to it (a global
# core.hooksPath would otherwise divert git to another directory, silently
# dropping the gate). The shim only names this CLI; the logic is
# `brain hook <name>` below, so a fix ships with the CLI and nothing else holds
# a copy. Nix substitutes its own path for the placeholder and the activation
# re-installs the shims on every switch, so they always name a live build;
# outside Nix (tests, a checkout) the shim runs this interpreter on this file.
# The `hooks` check (health token, and the gate of `commit` and `sync`) says
# whether git will in fact run them.
# --------------------------------------------------------------------------

_SELF = "@self@"  # substituted with this CLI's own path at build
HOOK_VERSION = 1


def _self_command() -> list:
    if not _SELF.startswith("@"):
        return [_SELF]
    return [sys.executable, str(Path(__file__).resolve())]


def _hook_marker(name: str) -> str:
    return f"# brain-hook {name} v{HOOK_VERSION}"


def _hook_shim(name: str) -> str:
    if name not in HOOKS:
        raise KeyError(name)
    cmd = " ".join(shlex.quote(w) for w in _self_command())
    return f'#!/bin/sh\n{_hook_marker(name)}\nexec {cmd} hook {name} "$@"\n'


def _shim_target(text: str) -> list | None:
    """The words a shim runs before `hook` (the CLI's own command), or None
    when it has no `exec … hook …` line."""
    for line in text.splitlines():
        if line.startswith("exec "):
            try:
                words = shlex.split(line[len("exec "):])
            except ValueError:
                return None
            return words[:words.index("hook")] if "hook" in words else None
    return None


def _hooks_dir() -> Path:
    return brain_dir().resolve() / ".git" / "hooks"


def _hooks_problems() -> list:
    """Why git would not run this store's hooks (empty when it would): a file
    missing, not executable, without its marker, or whose target is gone, or
    git looking in another directory (a global core.hooksPath)."""
    problems = []
    d = _hooks_dir()
    for name in HOOKS:
        f = d / name
        if not f.is_file():
            problems.append(f"{name}: missing")
            continue
        if not os.access(f, os.X_OK):
            problems.append(f"{name}: not executable")
        try:
            text = f.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            problems.append(f"{name}: unreadable")
            continue
        if _hook_marker(name) not in text.splitlines()[:3]:
            problems.append(f"{name}: no `{_hook_marker(name)}` marker")
            continue
        target = _shim_target(text)
        if target is None:
            problems.append(f"{name}: no `exec … hook {name}` line")
        else:
            problems += [f"{name}: {w} does not exist" for w in target if not os.path.exists(w)]
    r = _git_store("rev-parse", "--git-path", "hooks")
    if r.state != "ok":
        problems.append("git cannot say where it runs hooks from: " + (r.detail or "no answer"))
    else:
        actual = os.path.realpath(os.path.join(brain_dir(), r.stdout.strip()))
        if actual != os.path.realpath(d):
            problems.append(f"git runs hooks from {actual}, not {d} — core.hooksPath is set "
                            f"elsewhere (`brain hooks --install` pins it for this store)")
    return problems


def _require_hooks() -> None:
    problems = _hooks_problems()
    if problems:
        die("commit gate not installed: run `brain hooks --install`\n  "
            + "\n  ".join(problems))


def _install_hooks() -> None:
    d = _hooks_dir()
    d.mkdir(parents=True, exist_ok=True)
    for name in HOOKS:
        f = d / name
        shim = _hook_shim(name)
        if not f.is_file() or f.read_text(encoding="utf-8") != shim:
            f.write_text(shim, encoding="utf-8")
        f.chmod(0o755)
    r = _git_store("config", "--local", "core.hooksPath", str(d))
    if r.returncode != 0:
        die("could not pin core.hooksPath:\n" + (r.stderr or r.detail).strip())


def cmd_hooks(args) -> int:
    store = brain_dir()
    if not (store / ".git").is_dir():
        die(f"{store} is not a git repository")
    if args.install:
        _install_hooks()
        print(f"installed {', '.join(HOOKS)} in {_hooks_dir()}")
    problems = _hooks_problems()
    if problems:
        print("brain hooks: commit gate not installed — `brain hooks --install`:",
              file=sys.stderr)
        for pr in problems:
            print(f"  {pr}", file=sys.stderr)
        return 1
    if not args.install:
        print("hooks: installed")
    return 0


def _hook_pre_commit(rest: list) -> int:
    # Regenerate index.md and the directories from the STAGED tree (never the
    # working tree: another session's unsaved pages are not this commit's),
    # then validate what is staged. A regeneration failure is not the gate's
    # verdict: the check below still judges the tree.
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            _reindex_staged()
    except (Exception, SystemExit):
        pass
    return cmd_check(argparse.Namespace(staged=True, paths=[], strict=False))


def _hook_post_commit(rest: list) -> int:
    """Back the store up to its remote after a commit, so a commit is also a
    backup and a multi-machine sync. If the remote has moved (another machine
    pushed first) it reconciles: rebase our commits on top, push again. Rebasing
    needs a clean tree, and uncommitted changes are usually ANOTHER session's
    work in progress: never stashed or touched, the commit waits for a later
    push. A rebase that hits real conflicts is aborted (the store is left as
    committed) with a reconcile hint. Non-fatal by design (the commit already
    happened), never force-pushes, and BatchMode keeps it off ssh prompts. The
    push's own stderr is kept and shown when the push does not go through."""
    # git exports these to hooks, and they would break the nested pull
    for var in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        os.environ.pop(var, None)
    # Recursion stop: git runs post-commit again for commits the rebase below
    # replays. During a rebase HEAD is detached, so the symbolic-ref check
    # already exits those inner runs; the env guard is belt and braces.
    if os.environ.get("BRAIN_AUTOPUSH"):
        return 0
    os.environ["BRAIN_AUTOPUSH"] = "1"
    if not os.environ.get("GIT_SSH_COMMAND"):
        os.environ["GIT_SSH_COMMAND"] = "ssh -oBatchMode=yes"
    if _git_store("remote", "get-url", "origin").state != "ok":
        return 0
    head = _git_store("symbolic-ref", "--short", "HEAD")
    if head.state != "ok":
        return 0
    branch = head.stdout.strip()

    def detail(r) -> str:
        text = (r.stderr or r.detail or "").strip()
        return ("\n" + "\n".join("  " + ln for ln in text.splitlines())) if text else ""

    push = _git_store("push", "--quiet", "origin", branch)
    if push.state == "ok":
        return 0
    # Push rejected: the remote likely moved.
    clean = (_git_store("diff", "--quiet").returncode == 0
             and _git_store("diff", "--cached", "--quiet").returncode == 0)
    if not clean:
        print("brain: not pushed — the remote moved, and the store has other uncommitted "
              "changes (another session?). The next commit made with a clean tree pushes it; "
              "`brain health` shows it as unpushed meanwhile." + detail(push), file=sys.stderr)
        return 0
    pull = _git_store("pull", "--rebase", "--quiet", "origin", branch)
    if pull.state == "ok":
        push = _git_store("push", "--quiet", "origin", branch)
        if push.state == "ok":
            print("brain: remote had moved — rebased local commit(s) on top and pushed.",
                  file=sys.stderr)
            return 0
        failure = push
    else:
        failure = pull
    _git_store("rebase", "--abort")
    print("brain: auto-push failed (real conflicts, or remote unreachable). Reconcile with "
          "`git -C ~/brain pull --rebase`, resolve, then push — never force."
          + detail(failure), file=sys.stderr)
    return 0


# name -> what `brain hook <name>` runs. Each name gets a shim.
HOOKS = {"pre-commit": _hook_pre_commit, "post-commit": _hook_post_commit}


def cmd_hook(args) -> int:
    if args.name not in HOOKS:
        die(f"unknown hook '{args.name}' (hooks: {', '.join(HOOKS)})")
    # A hook checks the repository it runs in, whatever BRAIN_DIR says.
    top = _run(["git", "rev-parse", "--show-toplevel"])
    if top.state == "ok" and top.stdout.strip():
        os.environ["BRAIN_DIR"] = top.stdout.strip()
    return HOOKS[args.name](list(args.rest))


def cmd_init(args) -> int:
    """Scaffold a store: the template, a git repository on `main`, the schema
    stamp and the hooks. Never commits (the first commit is the caller's)."""
    dest = Path(args.dir).expanduser() if args.dir else brain_dir()
    tpl = template_dir()
    if tpl is None or not all((tpl / m).is_file() for m in MANUAL_FILES):
        die("canonical template not found — rebuild this machine, or set BRAIN_TEMPLATE_DIR")
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        die(f"{dest} exists and is not empty — init only scaffolds a new store")
    shutil.copytree(tpl, dest, dirs_exist_ok=True)
    for f in [dest, *dest.rglob("*")]:
        f.chmod(f.stat().st_mode | 0o200)       # templates come out of the read-only Nix store
    # `-b main` explicitly, whatever init.defaultBranch says: the rest of the
    # tooling and the manual speak of `main`.
    r = _run(["git", "init", "-q", "-b", "main", str(dest)])
    if r.state != "ok":
        die("git init failed: " + (r.stderr or r.detail).strip())
    os.environ["BRAIN_DIR"] = str(dest)
    with contextlib.redirect_stdout(io.StringIO()):
        cmd_normalize(argparse.Namespace(paths=[]))   # restamps the scaffold's sentinel dates
        cmd_version(argparse.Namespace(stamp=True))
    _install_hooks()
    print(f"initialised {dest} (branch main, v{TEMPLATE_VERSION}, hooks installed); "
          "nothing is committed yet")
    return 0


# --------------------------------------------------------------------------
# workspaces (v17) — which repo or directory belongs to which page
#
# A session starts in a directory; this answers "which page is that work
# about?" so the agent can offer brain updates at the right place, ask once
# about a project the brain doesn't know, and stay silent where told to.
#
# Identity is machine-independent on purpose — the store syncs between
# machines whose home directories differ (/home/<user> vs /Users/…), and every
# worktree of a repo must resolve to the same project:
#   git repo with a remote   the normalised remote URL   github.com/owner/repo
#   git repo, no remote      its root commit's hash      git:3f9c2a1b0c4d
#   anything else            the path relative to $HOME  ~/Documents/taxes
# A claim may add a subfolder (github.com/x/mono//services/api) and the most
# specific claim wins, which is how one repo can hold several projects.
#
# Tracked = a live page lists the identity in `repos:` (so archiving the page
# releases it). Ignored / snoozed = workspaces.md, written by `brain ignore` /
# `brain snooze`. Everything else is undecided, and the agent asks once.
# All of it is plain text the store already syncs; no harness is assumed —
# each harness's SessionStart wrapper only passes a directory in and wraps
# `brain where --hook`'s text in its own format.
# --------------------------------------------------------------------------

WORKSPACES_FILE = "workspaces.md"
SNOOZE_DAYS = 30
_WS_SECTIONS = ("Ignored", "Snoozed")
_WS_ITEM = re.compile(r"^- `([^`]+)`(?:.*?(\d{4}-\d{2}-\d{2}))?")
_WS_SCAFFOLD = """# Workspaces

Which repositories and directories this brain tracks, ignores, or will ask about
later — see `.agents/rules/workspaces.md`. Tracked ones are not listed here: a
page claims a workspace in its `repos:` frontmatter (`brain track <page>`), and
`brain where --all` prints every claim. The two sections below are written by
`brain ignore` and `brain snooze`; keep them last and edit them only through the CLI.
"""


def _git(d, *args) -> str | None:
    state, out, _ = _run(["git", "-C", str(d), *args], 5)
    return out.strip() if state == "ok" else None


def normalize_remote(url: str) -> str | None:
    """git@github.com:x/y.git, https://github.com/x/y, ssh://git@host:22/x/y.git
    → host/x/y. None for a local-path remote, which names a place on one
    machine rather than a project."""
    u = url.strip()
    if re.match(r"^(file://|/|\.|~)", u):
        return None
    u = re.sub(r"^[A-Za-z][A-Za-z0-9+.-]*://", "", u)   # scheme
    u = re.sub(r"^[^@/]+@", "", u)                         # user@
    u = re.sub(r"^([^/:]+):\d+/", r"\1/", u)               # host:port/
    m = re.match(r"^([^/:]+):(.+)$", u)                    # scp-like host:path
    if m:
        u = f"{m.group(1)}/{m.group(2)}"
    u = u.rstrip("/").removesuffix(".git").rstrip("/")
    host, _, path = u.partition("/")
    return f"{host.lower()}/{path}" if host and path else None


def workspace_of(d: Path) -> dict:
    """{key, sub, root, kind} for a directory — see the section comment."""
    d = d.expanduser().resolve()
    top = _git(d, "rev-parse", "--show-toplevel")
    # A bare-repo-plus-worktrees layout (repo/ is the bare repository, its
    # worktrees live in repo/work/*) has no toplevel at repo/ itself, but it is
    # still that repo: identify it by the git dir so the remote lookup runs.
    if not top and _git(d, "rev-parse", "--is-bare-repository") == "true":
        top = _git(d, "rev-parse", "--absolute-git-dir")
    if top:
        root = Path(top).resolve()
        sub = "" if d == root else str(d.relative_to(root)) if d.is_relative_to(root) else ""
        remotes = (_git(d, "remote") or "").split()
        key = None
        for name in sorted(remotes, key=lambda n: (n != "origin", n)):
            key = normalize_remote(_git(d, "remote", "get-url", name) or "")
            if key:
                break
        if key is None:
            roots = sorted((_git(d, "rev-list", "--max-parents=0", "HEAD") or "").split())
            if roots:
                key = "git:" + roots[0][:12]
        if key:
            return {"key": key, "sub": sub, "root": str(root), "kind": "git"}
    home = Path.home().resolve()
    if d == home:
        key = "~"
    elif d.is_relative_to(home):
        key = "~/" + str(d.relative_to(home))
    else:
        key = str(d)
    return {"key": key, "sub": "", "root": str(d), "kind": "path"}


def _ws_candidates(ws: dict) -> list:
    """Claim keys that would cover this workspace, most specific first."""
    if ws["kind"] == "git":
        parts = Path(ws["sub"]).parts if ws["sub"] else ()
        return [ws["key"] + "//" + "/".join(parts[:i])
                for i in range(len(parts), 0, -1)] + [ws["key"]]
    out, p = [], ws["key"]
    while p not in ("~", "/", ".", ""):
        out.append(p)
        p = str(Path(p).parent)
    return out


def _claim_problem(claim: str) -> str | None:
    """Why a `repos:` entry is malformed, or None. Absolute paths are refused
    because they name a place on one machine — the store is shared."""
    c = claim.strip()
    if c.startswith("/"):
        return "is an absolute path, which only means something on one machine — use ~/…"
    if re.fullmatch(r"~(/[^/].*)?", c) or re.fullmatch(r"git:[0-9a-f]{7,40}(//.+)?", c) \
            or re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+/[^/\s].*", c):
        return None
    return ("is not a workspace identity — use host/owner/repo, git:<root-commit>, "
            "or ~/path (`brain track` writes the right form)")


def _claims(pages: list) -> dict:
    """identity -> [live pages claiming it]. Done/archived pages and anything
    under archive/ claim nothing: finishing a project releases its repo."""
    out: dict = {}
    for p in pages:
        if p.fields.get("status") in ("done", "archived") or rel(p.path).startswith("archive/"):
            continue
        repos = p.fields.get("repos")
        for k in repos if isinstance(repos, list) else []:
            out.setdefault(str(k).strip().rstrip("/"), []).append(p)
    return out


def _ws_read() -> tuple:
    """(text, {section: {key: date}}) of workspaces.md; scaffold if missing."""
    path = brain_dir() / WORKSPACES_FILE
    try:
        text = path.read_text(encoding="utf-8")
    except (FileNotFoundError, OSError, UnicodeDecodeError):
        text = _WS_SCAFFOLD
    lists, section = {s: {} for s in _WS_SECTIONS}, None
    for line in text.splitlines():
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            section = m.group(1) if m.group(1) in _WS_SECTIONS else None
            continue
        m = _WS_ITEM.match(line)
        if section and m:
            lists[section][m.group(1)] = m.group(2) or ""
    return text, lists


def _ws_write(text: str, lists: dict) -> None:
    """Rewrite the Ignored/Snoozed sections in place (appending any that are
    missing); everything else in the file is kept verbatim."""
    def body(name):
        items = lists[name]
        if not items:
            return ["", "_(none)_", ""]
        fmt = (lambda k, d: f"- `{k}` — until {d}") if name == "Snoozed" \
            else (lambda k, d: f"- `{k}` — {d}" if d else f"- `{k}`")
        return [""] + [fmt(k, d) for k, d in sorted(items.items())] + [""]
    out, skipping, seen = [], False, set()
    for line in text.rstrip("\n").split("\n"):
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m:
            skipping = m.group(1) in _WS_SECTIONS
            if skipping:
                seen.add(m.group(1))
                out += [line] + body(m.group(1))
                continue
        if not skipping:
            out.append(line)
    for name in _WS_SECTIONS:
        if name not in seen:
            out += ["", f"## {name}"] + body(name)
    (brain_dir() / WORKSPACES_FILE).write_text(
        re.sub(r"\n{3,}", "\n\n", "\n".join(out)).rstrip("\n") + "\n", encoding="utf-8")


def _ws_suggest(ws: dict, pages: list) -> list:
    """Live pages that look like the workspace's home, best first: the repo's
    name in the slug or title beats it in `links:`, which beats the body."""
    base = ws["key"].split("//")[0].rstrip("/").rsplit("/", 1)[-1]
    if ws["kind"] == "git" and ws["key"].startswith("git:"):
        base = Path(ws["root"]).name
    base = base.lower()
    if len(base) < 3:
        return []
    word = re.compile(r"(?<![a-z0-9])" + re.escape(base) + r"(?![a-z0-9])", re.I)
    scored = []
    for p in pages:
        f = p.fields
        if f.get("status") in ("done", "archived") or rel(p.path).startswith("archive/") \
                or is_catalogued_elsewhere(p) or f.get("kind") == "moc":
            continue
        score = 0
        if word.search(p.slug) or word.search(str(f.get("title") or "")):
            score += 10
        if any(word.search(str(x)) or ws["key"] in str(x) for x in (f.get("links") or [])):
            score += 5
        score += min(len(word.findall(p.body)), 4)
        if score >= 2:  # one passing mention of a common word is not a lead
            scored.append((-score, page_ref(p)))
    return [r for _, r in sorted(scored)[:5]]


def _where(d: Path) -> dict:
    d = d.expanduser().resolve()
    store = brain_dir().resolve()
    if d == store or d.is_relative_to(store):
        return {"state": "store", "dir": str(d)}
    ws = workspace_of(d)
    pages = [pg for pg in (parse_page(x) for x in all_pages()) if pg.has_fm]
    cands = _ws_candidates(ws)
    res = {"dir": str(d), "workspace": ws["key"], "sub": ws["sub"],
           "kind": ws["kind"], "root": ws["root"]}
    claims = _claims(pages)
    for c in cands:
        if c in claims:
            owner = claims[c][0]
            f = owner.fields
            return dict(res, state="tracked", claim=c, page=page_ref(owner),
                        status=f.get("status"), next=f.get("next"),
                        others=[page_ref(o) for o in claims[c][1:]])
    _, lists = _ws_read()
    for c in cands:
        if c in lists["Ignored"]:
            return dict(res, state="ignored", claim=c)
        until = lists["Snoozed"].get(c)
        if until and is_valid_date(until) and until >= today():
            return dict(res, state="snoozed", claim=c, until=until)
    areas = [page_ref(p) for p in pages if p.fields.get("kind") == "area"
             and p.fields.get("status") in LIVE_STATUSES]
    return dict(res, state="undecided", candidates=_ws_suggest(ws, pages), areas=areas)


def _where_hook(res: dict, session: str | None) -> str:
    """What a session in this workspace should be told — or "" for nothing.
    Plain text: each harness's wrapper puts it in that harness's channel."""
    st = res["state"]
    if st in ("store", "ignored", "snoozed"):
        return ""
    ref = f"\nSession reference, for filing this session later: {session}" if session else ""
    filing = ("If the user asks to put this session in the brain, follow "
              "~/brain/.agents/rules/file-a-session.md: find where it belongs, propose a "
              "filing plan, discuss it, and write only what they agree to.")
    if st == "tracked":
        nxt = f"; next: {res['next']}" if res.get("next") else ""
        return (f"~/brain: this workspace ({res['claim']}) is tracked by [[{res['page']}]] "
                f"({res['status']}{nxt}). At natural checkpoints — a commit, a PR, a "
                f"decision, the end of a task — offer the user a one-line brain update "
                f"(a `brain log` entry, a new `next`, `verified today`, a decision for "
                f"the page) and write it only if they say yes. Never mid-task, never "
                f"unasked, at most once per checkpoint. " + filing + ref)
    cands = ", ".join(f"[[{c}]]" for c in res.get("candidates") or []) or "none found"
    areas = ", ".join(f"[[{a}]]" for a in res.get("areas") or []) or "none"
    return (f"~/brain: this workspace ({res['workspace']}) is not tracked yet. Once, at "
            f"the first natural pause after the user's request is handled (never "
            f"before), ask whether the brain should track it: under which page (likely "
            f"pages: {cands}; areas: {areas}; or a new project), ignore it for good, or "
            f"decide later. Record the answer with `brain track <page>`, `brain ignore` "
            f"or `brain snooze` (asks again in {SNOOZE_DAYS} days) and commit ~/brain. "
            f"If they don't answer, drop it for this session. " + filing + ref)


def cmd_where(args) -> int:
    if not brain_dir().is_dir():
        return 0  # no store on this machine: say nothing, fail nothing
    if args.all:
        pages = [pg for pg in (parse_page(x) for x in all_pages()) if pg.has_fm]
        for key, owners in sorted(_claims(pages).items()):
            print(f"tracked   {key}  → {', '.join(page_ref(o) for o in owners)}")
        _, lists = _ws_read()
        for key, d in sorted(lists["Ignored"].items()):
            print(f"ignored   {key}" + (f"  (since {d})" if d else ""))
        for key, d in sorted(lists["Snoozed"].items()):
            print(f"snoozed   {key}  until {d}")
        return 0
    d = Path(args.dir or os.getcwd())
    if not d.is_dir():
        return 0
    try:
        res = _where(d)
    except Exception:  # noqa: BLE001 — a hook must never break a session
        if args.hook:
            return 0
        raise
    if args.hook:
        text = _where_hook(res, args.session)
        if text:
            print(text)
        return 0
    if args.json:
        import json  # noqa: PLC0415
        print(json.dumps(res, indent=2))
        return 0
    if res["state"] == "store":
        print("inside ~/brain itself")
        return 0
    print(f"workspace  {res['workspace']}" + (f"  (subfolder {res['sub']})" if res["sub"] else ""))
    st = res["state"]
    if st == "tracked":
        print(f"tracked    by {res['page']} ({res['status']}) via '{res['claim']}'")
    elif st == "ignored":
        print(f"ignored    via '{res['claim']}' (workspaces.md)")
    elif st == "snoozed":
        print(f"snoozed    until {res['until']} via '{res['claim']}'")
    else:
        print("undecided  — brain track <page> | brain ignore | brain snooze")
        if res["candidates"]:
            print(f"likely     {', '.join(res['candidates'])}")
    return 0


def _ws_key(args) -> tuple:
    d = Path(args.dir or os.getcwd())
    if not d.is_dir():
        die(f"not a directory: {d}")
    ws = workspace_of(d)
    if getattr(args, "subdir", False):
        if ws["kind"] != "git" or not ws["sub"]:
            die("--subdir needs to be run from a subfolder of a git repo")
        return ws["key"] + "//" + ws["sub"], ws
    return ws["key"], ws


def _ws_forget(lists: dict, key: str) -> None:
    for name in _WS_SECTIONS:
        lists[name].pop(key, None)


def cmd_track(args) -> int:
    key, _ = _ws_key(args)
    path = resolve_page(args.page)
    page = parse_page(path)
    if not page.has_fm:
        die(f"{rel(path)} has no frontmatter")
    if page.fields.get("status") in ("done", "archived") or rel(path).startswith("archive/"):
        die(f"{rel(path)} is {page.fields.get('status')} — a finished page claims nothing")
    others = [pg for pg in (parse_page(x) for x in all_pages())
              if pg.has_fm and pg.path.resolve() != path.resolve()]
    owner = _claims(others).get(key)
    if owner:
        die(f"'{key}' is already claimed by {page_ref(owner[0])} — one page per "
            f"workspace; claim a subfolder with --subdir, or move the claim")
    repos = list(page.fields.get("repos") or [])
    if key in repos:
        print(f"{rel(path)}: already claims {key}")
        return 0
    page.fields["repos"] = repos + [key]
    page.fields["updated"] = today()
    errs, _ = validate_page(page, required_fm=True)
    if errs:
        die("refusing to write invalid page:\n  " + "\n  ".join(errs))
    write_page(page)
    text, lists = _ws_read()
    if any(key in lists[n] for n in _WS_SECTIONS):
        _ws_forget(lists, key)
        _ws_write(text, lists)
    print(f"{rel(path)}: repos += {key}")
    return 0


def cmd_ignore(args) -> int:
    key, _ = _ws_key(args)
    pages = [pg for pg in (parse_page(x) for x in all_pages()) if pg.has_fm]
    owner = _claims(pages).get(key)
    if owner:
        die(f"'{key}' is tracked by {page_ref(owner[0])} — remove it from that "
            f"page's `repos:` first")
    text, lists = _ws_read()
    _ws_forget(lists, key)
    lists["Ignored"][key] = today()
    _ws_write(text, lists)
    print(f"{WORKSPACES_FILE}: ignoring {key}")
    return 0


def cmd_snooze(args) -> int:
    key, _ = _ws_key(args)
    if args.days < 1:
        die("--days must be at least 1")
    until = (_today() + datetime.timedelta(days=args.days)).isoformat()
    text, lists = _ws_read()
    _ws_forget(lists, key)
    lists["Snoozed"][key] = until
    _ws_write(text, lists)
    print(f"{WORKSPACES_FILE}: {key} snoozed until {until}")
    return 0


# --------------------------------------------------------------------------
# sync — THE migration behavior: mechanical refresh, then stamp when safe
#
# The original design kept every migration a model-executed procedure ("no
# migration script, deliberately"); the measured cost was stores sitting a
# version behind for weeks, because even the judgment-free phase needed a
# supervised session. `sync` executes that phase directly — replace the
# canonical manual, create missing scaffold (never overwriting), normalize,
# reindex, untrack newly-ignored — in one tight commit, then stamps in a
# second, UNLESS the version gap crosses an entry in JUDGMENT_MIGRATIONS.
# Those still need a model + human (diff-and-ask backfill per SKILL.md), and
# the CLI must never stamp across work it didn't do: stamp-last survives.
# --------------------------------------------------------------------------

_TEMPLATE_DIR = "@brainTemplateDir@"  # substituted with the Nix store path at build

# The operating manual: AGENTS.md is the always-loaded core every harness
# reads; CLAUDE.md is a one-line `@AGENTS.md` import, because Claude Code reads
# only CLAUDE.md. Since v18 the rest of the manual is topic files in
# .agents/rules/ (Antigravity's rules convention: `trigger: model_decision`,
# loaded when the description matches; other harnesses follow the core's index).
# That directory is canonical as a whole: sync replaces what differs, adds
# what's new, and deletes rule files the template no longer has.
# Both are canonical, so sync replaces either whenever it differs.
MANUAL_FILES = ("AGENTS.md", "CLAUDE.md")
MANUAL_DIRS = (".agents/rules",)


def _is_manual(relp: str) -> bool:
    return relp in MANUAL_FILES or any(relp.startswith(d + "/") for d in MANUAL_DIRS)


def _gitignore_missing(src: Path, dst: Path) -> str:
    """The template .gitignore's patterns the store's copy lacks, each group led
    by its template comment, as text to append ("" when nothing is missing).
    The store's own lines are never touched: a store may ignore more than the
    template, never less."""
    have = {ln.strip() for ln in dst.read_text(encoding="utf-8").splitlines()}
    out, comment = [], []
    for ln in src.read_text(encoding="utf-8").splitlines():
        s = ln.strip()
        if not s:
            comment = []
        elif s.startswith("#"):
            comment.append(ln)
        elif s not in have:
            if comment and out:
                out.append("")
            out += comment + [ln]
            comment = []
    return "\n".join(out)

# Versions whose upgrade needs judgment — a model-executed, diff-and-ask
# backfill per the skill's sync procedure. `sync` stops before stamping when
# the store's gap crosses one of these. Purely additive bumps don't register.
JUDGMENT_MIGRATIONS = {
    8: "backfill `verified`/`attention`/`next`/`progress` from prose, split "
       "over-long summaries, re-file adr pages whose decision lives in a repo "
       "doc, tag person pages (see the skill's v8 notes)",
    11: "people.md's 'Where they appear' column is now generated from the link "
        "graph — appearances recorded as bare name-mentions vanish from it. "
        "Diff the column against the pre-sync cells (git history has them) and "
        "add [[person-page]] links to pages where the appearance matters; fix "
        "any pre-existing `brain links` errors (see the skill's v11 notes)",
    12: "the adr kind is gone — the store keeps personal notes about a "
        "decision, never the decision record itself. Re-file each kind: adr "
        "page: move the decision text to its external system of record and "
        "keep a kind: project page tracking the rollout. Then wire the goals "
        "layer if adopting it: create goal pages in goals/ and set `parent` "
        "on the live projects/initiatives each one covers (see the skill's "
        "v12 notes)",
    14: "pages hold the design, the tracker holds the standings. Two "
        "backfills (see the skill's v14 notes): (a) `progress` is now an "
        "error on any page whose `links:` name a tracker — show each value, "
        "lift whatever is judgment rather than a reading into the body or "
        "`next`, then `brain unset <page> progress`; most are pure readings "
        "and simply go. (b) `brain check --strict` now warns on state "
        "readings in page bodies — work that backlog down in a LINT pass. "
        "The gate itself blocks only NEW ones, so (b) need not finish before "
        "the stamp; (a) must",
    17: "workspaces (see the skill's v17 notes): for each live project or "
        "area whose work happens in a repo or directory, propose the claim — "
        "`brain track <page> --dir <repo>` (an area when several projects share "
        "one repo, or --subdir for a project that owns a subfolder) — show the "
        "list, ask, then apply. Repos the user says to ignore get `brain ignore "
        "--dir <repo>`. Nothing has to be claimed for the stamp; the proposal "
        "and the user's answer do",
    16: "the organisation pass (see the skill's v16 notes). Propose, ask, then "
        "apply: (a) areas — create the store's durable areas, set every live "
        "goal's `parent` to its area and every live project's to a goal or, "
        "when no goal covers it, an area; (b) orgs — an --org page for each "
        "company that recurs across pages, linked from where it appears, rows "
        "in mocs/orgs.md; (c) events — `brain mv raw/<file> resources/<slug> "
        "--event --parent <page>` for each raw/ file that is a note written "
        "for yourself (prep, call scripts, meeting notes) — what was received "
        "or sent stays. (a)-(c) must land "
        "before the stamp. Digests of heavy raw files (`brain review` lists "
        "them) and splitting oversized projects into child projects can be "
        "worked down over later passes",
}


def template_dir() -> Path | None:
    env = os.environ.get("BRAIN_TEMPLATE_DIR")
    if env:
        return Path(env)
    if not _TEMPLATE_DIR.startswith("@"):  # substituted by the Nix build
        return Path(_TEMPLATE_DIR)
    # Running straight from the repo (uninstalled): the template beside it.
    fallback = Path(__file__).resolve().parent / "templates"
    return fallback if fallback.is_dir() else None


def cmd_sync(args) -> int:
    store = brain_dir()
    if not (store / ".git").is_dir():
        die(f"{store} is not a git repository")
    tpl = template_dir()
    if tpl is None or not all((tpl / m).is_file() for m in MANUAL_FILES):
        die("canonical template not found — rebuild this machine, or set BRAIN_TEMPLATE_DIR")

    def git(*a):
        return _git_store(*a)

    sv = store_version()
    if sv is not None and sv > TEMPLATE_VERSION:
        die(f"store is v{sv}, ahead of cli v{TEMPLATE_VERSION} — rebuild this machine first")
    gap = f"v{'?' if sv is None else sv} → v{TEMPLATE_VERSION}"

    # Plan: the manual files are canonical (always replaced when they differ);
    # everything else in the template is create-if-missing, never overwritten.
    plan = []
    for src in sorted(tpl.rglob("*")):
        relp = src.relative_to(tpl)
        dst = store / relp
        if src.is_dir():
            if not dst.is_dir():
                plan.append(("mkdir", str(relp)))
        elif _is_manual(str(relp)):
            if not dst.exists():
                plan.append(("create", str(relp)))
            elif dst.read_bytes() != src.read_bytes():
                plan.append(("replace", str(relp)))
        elif not dst.exists():
            plan.append(("create", str(relp)))
        elif str(relp) == ".gitignore" and _gitignore_missing(src, dst):
            plan.append(("extend", str(relp)))
    for d in MANUAL_DIRS:
        if (store / d).is_dir():
            for old in sorted((store / d).rglob("*")):
                if old.is_file() and not (tpl / old.relative_to(store)).exists():
                    plan.append(("remove", str(old.relative_to(store))))

    if args.dry_run:
        print(f"brain sync (dry run, {gap}):")
        for action, relp in plan or [("noop", "template files all present and current")]:
            print(f"  {action:8} {relp}")
        print("  then: normalize, reindex, untrack newly-ignored, commit; "
              "stamp unless a judgment migration is pending")
        return 0
    # Every sync commits: refuse a test clock before anything is written, and
    # a store whose gate is not installed (the commits would skip it).
    _refuse_test_clock()
    _require_hooks()

    # Tight, revertible commits need a clean start (untracked files are fine —
    # they are never staged here and stay untouched).
    dirty = [ln for ln in git("status", "--porcelain").stdout.splitlines()
             if ln and not ln.startswith("??")]
    if dirty:
        die("store has uncommitted changes — commit yours first (brain commit) so the "
            "sync commits stay tight and revertible; if they belong to another session, "
            "wait for it to commit:\n  " + "\n  ".join(dirty))

    changed = []
    for action, relp in plan:
        dst = store / relp
        if action == "mkdir":
            dst.mkdir(parents=True, exist_ok=True)
        elif action == "remove":
            dst.unlink()
            changed.append(relp)
        elif action == "extend":
            # A store scaffolded by copying from the Nix store can hold this
            # file read-only (0444); it is the store's own file, so take write.
            dst.chmod(dst.stat().st_mode | 0o200)
            text = dst.read_text(encoding="utf-8")
            sep = "" if not text or text.endswith("\n") else "\n"
            dst.write_text(text + sep + "\n"
                           + _gitignore_missing(tpl / relp, dst) + "\n", encoding="utf-8")
            changed.append(relp)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes((tpl / relp).read_bytes())
            changed.append(relp)
    # Only what git tracks: an untracked draft is someone's work in progress,
    # and sync neither rewrites nor stages it.
    try:
        tracked = _tracked_files()
    except StagedTreeError as e:
        die(f"cannot read the git index: {e}")
    changed += _normalize_paths([store / x for x in tracked])
    # Untrack anything the (possibly just-created) .gitignore now covers.
    ignored = [ln for ln in
               git("ls-files", "-ci", "--exclude-standard").stdout.splitlines() if ln]
    for f in ignored:
        git("rm", "-r", "--cached", "-q", "--", f)
    _stage_paths(changed)
    # index.md and the directories' generated column, from the STAGED tree: a
    # working-tree reindex would list the untracked drafts and leave the
    # store dirty whenever nothing else changed.
    _reindex_staged()

    if plan or changed or ignored or git("diff", "--cached", "--quiet").returncode != 0:
        _append_log_entry(f"brain sync: mechanical refresh, {gap}")
        _stage_paths(["log.md"])
        r = git("commit", "-m", mechanical(msg_refresh(sv, TEMPLATE_VERSION)))
        if r.returncode != 0:
            die("mechanical commit failed (pre-commit gate?):\n"
                + (r.stderr or r.stdout).strip())
        print(f"committed mechanical refresh: {len(plan)} template action(s), "
              f"{len(changed)} file(s), {len(ignored)} untracked")
    else:
        print("mechanical phase: nothing to do")

    # Stamp only when the CLI can vouch for the whole gap. An unstamped store
    # has unknown provenance, and a gap crossing JUDGMENT_MIGRATIONS carries
    # work the CLI didn't do — both stay visibly behind until /brain --sync.
    pending = None if sv is None else {
        v: JUDGMENT_MIGRATIONS[v]
        for v in range(sv + 1, TEMPLATE_VERSION + 1) if v in JUDGMENT_MIGRATIONS}
    if pending == {}:
        if sv == TEMPLATE_VERSION:
            print(f"store already stamped v{TEMPLATE_VERSION}")
            return 0
        (store / VERSION_FILE).write_text(f"{TEMPLATE_VERSION}\n", encoding="utf-8")
        _stage_paths([VERSION_FILE])
        r = git("commit", "-m", mechanical(msg_stamp(TEMPLATE_VERSION)))
        if r.returncode != 0:
            die("stamp commit failed:\n" + (r.stderr or r.stdout).strip())
        print(f"stamped v{TEMPLATE_VERSION} — store is current")
        return 0
    why = ("the store has never been stamped — its schema state is unknown"
           if pending is None
           else "\n".join(f"  v{v}: {note}" for v, note in pending.items()))
    print("NOT stamped — judgment migration(s) pending; finish via /brain --sync, "
          f"then `brain version --stamp`:\n{why}", file=sys.stderr)
    return 1


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main() -> int:
    p = argparse.ArgumentParser(prog="brain", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check", help="validate frontmatter (the gate)")
    c.add_argument("paths", nargs="*")
    c.add_argument("--staged", action="store_true", help="only git-staged pages")
    c.add_argument("--strict", action="store_true",
                   help="treat warnings as errors — including the whole-store "
                        "state-reading report the gate only applies to new lines")
    c.set_defaults(func=cmd_check)

    r = sub.add_parser("reindex", help="regenerate index.md's generated region "
                                       "+ people.md's generated column")
    r.add_argument("--check", action="store_true", help="exit non-zero if stale, don't write")
    r.add_argument("--staged", action="store_true",
                   help="regenerate from the staged tree and stage the result (the "
                        "pre-commit hook; keeps other sessions' unsaved pages out)")
    r.set_defaults(func=cmd_reindex)

    lk = sub.add_parser("links", help="lint internal links; --to lists backlinks")
    lk.add_argument("--to", metavar="PAGE",
                    help="list the pages linking to PAGE instead of linting")
    lk.add_argument("--strict", action="store_true",
                    help="relative-markdown-path warnings are fatal too")
    lk.add_argument("--json", action="store_true")
    lk.set_defaults(func=cmd_links)

    mv = sub.add_parser("mv", help="move/rename a page, rewriting [[links]] store-wide")
    mv.add_argument("page")
    mv.add_argument("dest", help="<bucket>/<slug> (e.g. archive/foo); .md optional")
    mv.add_argument("--event", action="store_true",
                    help="adopt a note you wrote for yourself, mis-filed in raw/, as an event page")
    mv.add_argument("--parent", help="with --event: the page it serves")
    mv.set_defaults(func=cmd_mv)

    q = sub.add_parser("q", help="structured query over frontmatter")
    q.add_argument("--status", choices=STATUSES)
    q.add_argument("--kind", choices=KINDS)
    q.add_argument("--tag")
    q.add_argument("--overdue", action="store_true", help="due before today and not done")
    q.add_argument("--due-before", metavar="YYYY-MM-DD")
    q.add_argument("--attention", choices=ATTENTIONS)
    q.add_argument("--stale", type=int, metavar="DAYS",
                   help="live work updated more than DAYS ago (add --all for every kind)")
    q.add_argument("--unverified", type=int, nargs="?", const=0, metavar="DAYS",
                   help="live work not verified within DAYS (default: ever)")
    q.add_argument("--all", action="store_true",
                   help="with --stale, don't restrict to live work")
    q.add_argument("--under", metavar="PAGE",
                   help="only pages whose parent chain reaches PAGE (an area's "
                        "goals, their projects, and those projects' children)")
    q.add_argument("--json", action="store_true")
    q.set_defaults(func=cmd_query)

    rv = sub.add_parser("review", help="read-only briefing (writes nothing)")
    rv.add_argument("--since", type=int, metavar="DAYS",
                    help="window mode: what moved in the last DAYS")
    rv.add_argument("--stale", type=int, default=STALE_DAYS, metavar="DAYS",
                    help=f"gone-quiet threshold (default {STALE_DAYS})")
    rv.add_argument("--log", type=int, default=5, metavar="N",
                    help="how many log entries to show (default 5)")
    rv.add_argument("--json", action="store_true")
    rv.set_defaults(func=cmd_review)

    n = sub.add_parser("new", help="create a schema-perfect page")
    n.add_argument("kind", choices=KINDS)
    n.add_argument("slug", help="page slug; may carry subdirectories (scripts/deploy)")
    n.add_argument("--title")
    n.add_argument("--status", choices=STATUSES)
    n.add_argument("--attention", choices=ATTENTIONS)
    n.add_argument("--summary")
    n.add_argument("--next", help="the single next concrete move")
    n.add_argument("--due")
    n.add_argument("--parent")
    n.add_argument("--tags", help="comma-separated")
    shape = n.add_mutually_exclusive_group()
    shape.add_argument("--person", action="store_true",
                       help="a person page (resource + tags:[person], person skeleton)")
    shape.add_argument("--org", action="store_true",
                       help="an organisation page (resource + tags:[org]; mocs/orgs.md)")
    shape.add_argument("--event", action="store_true",
                       help="a dated note you wrote for yourself (resource + "
                            "tags:[event]; filename gets today's date; default status done)")
    shape.add_argument("--digest-of", metavar="RAW_FILE",
                       help="the compiled reading of a raw/ file (resource + "
                            "tags:[digest], source + sha256 pinned)")
    n.set_defaults(func=cmd_new)

    s = sub.add_parser("set", help="set one frontmatter field (validated)")
    s.add_argument("page")
    s.add_argument("field")
    s.add_argument("value")
    s.set_defaults(func=cmd_set)

    u = sub.add_parser("unset", help="remove one optional frontmatter field")
    u.add_argument("page")
    u.add_argument("field")
    u.set_defaults(func=cmd_unset)

    d = sub.add_parser("done", help="mark a page done")
    d.add_argument("page")
    d.set_defaults(func=cmd_done)

    nm = sub.add_parser("normalize", help="repair-on-drift in place")
    nm.add_argument("paths", nargs="*")
    nm.set_defaults(func=cmd_normalize)

    cp = sub.add_parser("capture", help="append to raw/inbox.md (or '-' from stdin)")
    cp.add_argument("text", help="the capture, or '-' to read stdin")
    cp.add_argument("--title", metavar="SLUG",
                    help="write raw/YYYY-MM-DD-SLUG.md instead of an inbox line")
    cp.set_defaults(func=cmd_capture)

    lg = sub.add_parser("log", help="prepend a dated activity entry (date from the clock)")
    lg.add_argument("message", nargs="?")
    lg.add_argument("--for", dest="for_page", metavar="PAGE",
                    help="read this page's log entries instead of writing one")
    lg.set_defaults(func=cmd_log)

    rl = sub.add_parser("rotate-log",
                        help="move log.md's older tail into log-archive/ (mechanical)")
    rl.add_argument("--threshold", type=int, default=LOG_MAX_LINES, metavar="LINES",
                    help=f"only rotate past this many lines (default {LOG_MAX_LINES})")
    rl.add_argument("--keep", type=int, default=LOG_KEEP_ENTRIES, metavar="N",
                    help=f"newest entries to keep hot (default {LOG_KEEP_ENTRIES})")
    rl.add_argument("--force", action="store_true", help="rotate even under the threshold")
    rl.set_defaults(func=cmd_rotate_log)

    h = sub.add_parser("health",
                       help="one-line store vitals; exit 1 when something needs attention")
    h.add_argument("--stale", type=int, default=STALE_DAYS, metavar="DAYS",
                   help=f"gone-quiet threshold (default {STALE_DAYS})")
    h.add_argument("--no-fetch", action="store_true",
                   help="skip the remote ahead/behind check's fetch")
    h.add_argument("--json", action="store_true")
    h.set_defaults(func=cmd_health)

    sy = sub.add_parser("sync",
                        help="mechanical template refresh; stamps unless a "
                             "judgment migration is pending")
    sy.add_argument("--dry-run", action="store_true",
                    help="print the plan, change nothing")
    sy.set_defaults(func=cmd_sync)

    vs = sub.add_parser("version", help="CLI/store template version")
    vs.add_argument("--stamp", action="store_true",
                    help="write .brain-version (do this LAST in a migration)")
    vs.set_defaults(func=cmd_version)

    td = sub.add_parser("today", help="print today's date (system clock) — don't infer it")
    td.set_defaults(func=cmd_today)

    cm = sub.add_parser("commit", help="commit only the given paths (+ --log entry)")
    cm.add_argument("-m", "--message",
                    help="the commit message; without it one is generated from the staged "
                         "paths (`projects: 2 files, log`), naming no page")
    cm.add_argument("--log", metavar="ENTRY",
                    help="this session's log.md entry (dated from the clock), committed "
                         "without anyone else's uncommitted entries")
    cm.add_argument("paths", nargs="*",
                    help="the files this session wrote or moved (both sides of a move)")
    cm.set_defaults(func=cmd_commit)

    hk = sub.add_parser("hooks", help="install or verify the store's commit hooks")
    hk.add_argument("--install", action="store_true",
                    help="write the hook shims and pin the store's core.hooksPath")
    hk.add_argument("--check", action="store_true",
                    help="verify only (the default): exit 1 when git would not run them")
    hk.set_defaults(func=cmd_hooks)

    ho = sub.add_parser("hook", help="what git's hooks run (called by the installed shims)")
    ho.add_argument("name", help="pre-commit or post-commit")
    ho.add_argument("rest", nargs="*", help="the hook's own arguments from git")
    ho.set_defaults(func=cmd_hook)

    ini = sub.add_parser("init", help="scaffold a new store from the template (no commit)")
    ini.add_argument("dir", nargs="?", help="where (default: $BRAIN_DIR or ~/brain)")
    ini.set_defaults(func=cmd_init)

    wh = sub.add_parser("where", help="which page this directory's project belongs to")
    wh.add_argument("--dir", help="directory to resolve (default: the current one)")
    wh.add_argument("--json", action="store_true")
    wh.add_argument("--hook", action="store_true",
                    help="print what a session here should be told, or nothing "
                         "(for harness SessionStart wrappers; never fails)")
    wh.add_argument("--session", metavar="HARNESS:ID",
                    help="with --hook: the session's reference, for filing it later")
    wh.add_argument("--all", action="store_true",
                    help="list every tracked, ignored and snoozed workspace")
    wh.set_defaults(func=cmd_where)

    tr = sub.add_parser("track", help="claim this repo/directory for a page")
    tr.add_argument("page")
    tr.add_argument("--dir", help="directory to resolve (default: the current one)")
    tr.add_argument("--subdir", action="store_true",
                    help="claim only this subfolder of the repo (repo//path)")
    tr.set_defaults(func=cmd_track)

    ig = sub.add_parser("ignore", help="never ask about this repo/directory again")
    ig.add_argument("--dir")
    ig.add_argument("--subdir", action="store_true")
    ig.set_defaults(func=cmd_ignore)

    sn = sub.add_parser("snooze", help="ask about this repo/directory again later")
    sn.add_argument("--dir")
    sn.add_argument("--subdir", action="store_true")
    sn.add_argument("--days", type=int, default=SNOOZE_DAYS,
                    help=f"how long until the agent asks again (default {SNOOZE_DAYS})")
    sn.set_defaults(func=cmd_snooze)

    args = p.parse_args()
    _clock()  # validate the test clock and announce an override once, up front
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

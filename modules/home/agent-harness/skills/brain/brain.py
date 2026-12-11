#!/usr/bin/env python3
"""brain — deterministic frontmatter tooling for a brain tracking store.

This is the single source of truth for the store's schema and the only thing
that should ever write page frontmatter. It is Nix-managed and shipped from
nixos-config alongside the brain skill; do NOT edit the deployed copy. See the
governance note in the store's AGENTS.md before changing any rule here.

The store is the one `--store PATH` names (before the verb), else $BRAIN_DIR, else
the folder `brain` in your home directory (the default store).

Subcommands:
  check     validate frontmatter + internal links + state readings + brain.toml
            + PERSONAL.md (exits non-zero on errors; --staged gates what a commit adds)
  reindex   regenerate index.md's generated region and the people/orgs
            directories' generated "Where they appear" column from the pages
  q         structured query over frontmatter (status/overdue/tag/kind, --stale N on
            the activity clock, --due-within N, --under PAGE for everything below a
            page through `parent`)
  links     lint internal links (broken/ambiguous wikilinks are errors, relative
            markdown paths warn); --to PAGE lists the pages linking to PAGE
  mv        move/rename a page and rewrite [[references]] across the store
            (--event adopts an authored note filed in raw/ as an event page;
            --neutral gives a sensitive page a neutral ID)
  review    read-only briefing: goals, horizon, focus, attention, blocked, overdue, unverified, dstask
  day       the daily view: a ranked pick list, limits, owed and due-soon work (--json:
            brain.day/1; never fetches, never writes)
  ui        the handshake of the brain space (herdr): this store's views, the session's
            argv, hand-off texts, reserved keys, watch patterns (--json: brain.ui/1)
  pages     every page in Browse order, filtered like q (--kind, --tag, --under; --json:
            brain.pages/1); page PAGE is one page's working view (--json: brain.page/1);
            inbox lists the files of raw/inbox/ and the raw captures nothing digests
            (--json: brain.inbox/1). Read only; --json answers a locked store with state: locked
  new       create a schema-perfect page in the right bucket
  set       set one frontmatter field (validated), stamping dates
  unset     remove one optional frontmatter field (never a required one)
  tick      tick a dated milestone or a meeting topic by the id day, page and meet --prep give
  do        a write and its commit as one step (set, unset, done, tick, meet): the write set
            is planned first, refused when another session has touched any of it, committed
            alone with a generated message, put back on any refusal (--json: brain.write/1)
  edit      edit a page in your editor, then gate and commit it
  tag       add and remove tags: brain tag PAGE +a -b
  meet      a 1:1 or group meeting of a series: create or refresh its page, carry the open
            topics, list the promises (--prep, --list read only; --series lists every
            series, --json on the reads: brain.series/prep/meetings; --topic adds a topic
            to the next meeting)
  evidence  prepend one evidence line to a person's (or your own) evidence page
            (--list [--json]: read a subject's evidence, brain.evidence/1)
  perf      assemble a performance review's evidence (--write, --json) or create the next
            review page (--new); --list [--json] every subject's reviews (brain.reviews/1)
  config    the effective settings (brain.toml, local.toml) and where each comes
            from; --page for one page's resolution chain and activity, --check to validate
  activity  each page's last activity (a body or status change, or a log line naming
            it; never a stamp) and its evidence; --warm builds the cache in full
  done      mark a page done (status=done, finished=today)
  normalize repair-on-drift: canonicalise status/kind/tags in place
  capture   write one file under raw/inbox/ (or a named raw file with --title); --about,
            --item and --from say what it is about, --commit commits that file alone, --drop
            deletes a committed one
  log       prepend a dated activity entry to log.md (date from the system clock)
  rotate-log  move log.md's older tail into log-archive/YYYY.md (mechanical)
  health    store vitals and workload tokens; exits non-zero when something needs attention
            (--json: brain.health/1; --hook: the SessionStart text; --notify; --class)
  notify    store-driven notification schedule: --claim (exit 0 due and claimed, 3 not
            due or disabled, 1 error), --status; the timer only asks, the store decides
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
            generated from the staged paths (-m takes a generated form only)
  hooks     install (--install) or verify (--check) the store's commit hooks
  hook      what git's hooks run: `brain hook pre-commit | commit-msg | pre-push |
            post-commit`
  init      create an encrypted store from the template (never commits)
  clone     clone a store, install its hooks, unlock it (--key-file) or say how
  encrypt   the store's encryption: --status, --unlock, --lock, --verify-key, --repoint

The store is encrypted with git-crypt: every file but .gitattributes, .gitignore and
.git-crypt/. The four commit hooks (pre-commit gate, commit-msg generated-message
check, pre-push check, post-commit auto-push and activity warm) are shims written by
`brain hooks --install`, each calling `brain hook <name>`: the logic lives here, and
the nixos-config activation re-installs the shims (and re-points the git-crypt
filter) on every rebuild so they name the current CLI.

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
import difflib
import io
import os
import re
import shlex
import shutil
import string
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable, NamedTuple

# --------------------------------------------------------------------------
# Schema — the machine-readable source of truth (Layer 1).
# The prose mirror lives in ~/brain/AGENTS.md; both change together, via the
# Nix skill only. See the governance note there.
# --------------------------------------------------------------------------

TEMPLATE_VERSION = 22     # bump with templates/AGENTS.md; `.brain-version` mirrors it
VERSION_FILE = ".brain-version"

# The contract registry: every JSON document this CLI emits, by name and major
# (`schema` is "<name>/<major>"). Each has schemas/<name>.v<major>.json and a
# golden document under tests/golden/; `brain ui --json` publishes this table so
# a consumer (the brain space) can refuse a major it does not render. Adding keys
# or enum values stays within a major; a major changes only together with the
# consumers' declared majors.
CONTRACTS = {"brain.day": 1, "brain.health": 1, "brain.ui": 1, "brain.pages": 1,
             "brain.page": 1, "brain.links": 1, "brain.series": 1, "brain.prep": 1,
             "brain.meetings": 1, "brain.reviews": 1, "brain.perf": 1, "brain.evidence": 1,
             "brain.inbox": 1, "brain.write": 1, "brain.modules": 1, "brain.module": 1}


def _contract(name: str) -> str:
    return f"{name}/{CONTRACTS[name]}"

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
# v20: three more shapes, again a `kind: resource` with a tag. A series is a
# recurring one-to-one or group meeting (it names who it is with); a perf-review
# and its evidence pages are about one person (or `me`). Their fields are only
# legal on the matching tag (FIELDS below); the pages themselves arrive with the
# verbs that create them.
SERIES_TAG = "series"
PERF_REVIEW_TAG = "perf-review"
EVIDENCE_TAG = "evidence"
SHAPE_TAGS = (PERSON_TAG, ORG_TAG, EVENT_TAG, DIGEST_TAG, SERIES_TAG, PERF_REVIEW_TAG,
              EVIDENCE_TAG)
# A series is listed by `mocs/meetings.md` (its meetings are events, reached from it).
CATALOGUED_ELSEWHERE = CATALOGUED_ELSEWHERE | {SERIES_TAG}
# A neutral ID: `n-` and six Crockford base32 characters, drawn at random (the file name of
# a sensitive page says nothing about who it is about; see "Neutral IDs" below).
NEUTRAL_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"
NEUTRAL_RE = re.compile(r"n-[0-9a-hjkmnp-tv-z]{6}")
MEETINGS_MOC = "mocs/meetings.md"
# A tag, as `brain tag` writes it.
TAG_RE = re.compile(r"[a-z][a-z0-9-]*")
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



# --------------------------------------------------------------------------
# Page fields — the one registry (v20, design M3)
#
# Every frontmatter field the CLI knows, in canonical serialisation order. It
# drives validate_page (type, range, shapes, references), `set` (typed
# branches), `unset`, the unknown-key check, `serialize` and the reference
# fields' share of _page_wiki_targets. `core` rows are the schema every store
# has had since v8: validate_page checks those by hand; the others are checked
# from their row. A key in neither this list nor `schema.extra_fields` is
# unknown (a warning; an error in the gate when a commit adds it).
#
# `shapes`/`kinds`: where the field may appear (a page tag from `shapes`, OR a
# `kind` from `kinds`; neither set = anywhere). `inherits`: a page without the
# field takes the nearest ancestor's (see _resolve_field for the one exception).
# --------------------------------------------------------------------------

class Field(NamedTuple):
    name: str
    type: str = "text"      # text|enum|int|date|list|ref|refs|pattern
    core: bool = False
    shapes: tuple = ()
    kinds: tuple = ()
    inherits: bool = False
    settable: bool = False
    lo: int = 0
    hi: int = 0
    choices: tuple = ()
    pattern: str = ""
    ref: str = ""           # tag a referenced page must carry
    doc: str = ""


FIELDS = (
    Field("title", core=True, settable=True),
    Field("kind", "enum", core=True),
    Field("status", "enum", core=True, settable=True),
    Field("attention", "enum", core=True, settable=True),
    Field("progress", core=True, settable=True),
    Field("next", core=True, settable=True),
    Field("owner", core=True, settable=True),
    Field("created", "date", core=True),
    Field("updated", "date", core=True),
    Field("verified", "date", core=True, settable=True),
    Field("started", "date", core=True, settable=True),
    Field("finished", "date", core=True, settable=True),
    Field("due", "date", core=True, settable=True),
    Field("lead_days", "int", inherits=True, settable=True, lo=0, hi=180,
          doc="days before `due` (or a dated milestone) that the page counts as due soon"),
    Field("horizon", "enum", kinds=("goal",), settable=True,
          choices=("quarter", "half", "year"), doc="how far ahead a goal reaches"),
    Field("quiet_days", "int", kinds=("project", "initiative", "area"), inherits=True,
          settable=True, lo=0, hi=365,
          doc="days without activity before the page counts as quiet; 0 = never quiet"),
    Field("owed_alert_days", "int", shapes=(PERSON_TAG,), settable=True, lo=0, hi=90,
          doc="days an open task owed to this person may age before it alerts; 0 = never"),
    Field("with", "refs", shapes=(SERIES_TAG,), settable=True, ref=PERSON_TAG,
          doc="the people a series is with (person pages, at least one)"),
    Field("cadence", "pattern", shapes=(SERIES_TAG,), settable=True, pattern=r"[1-9]\d*[dwm]",
          doc="how often a series meets: Nd, Nw or Nm (N at least 1); absent = ad hoc"),
    Field("grace_days", "int", shapes=(SERIES_TAG,), settable=True, lo=0, hi=30,
          doc="days a series may run past its next meeting before it is overdue"),
    Field("subject", "ref", shapes=(PERF_REVIEW_TAG, EVIDENCE_TAG), settable=True,
          ref=PERSON_TAG, doc="who a review or its evidence is about: `me` or a person page"),
    Field("dstask_tag", "pattern", shapes=(PERSON_TAG, SERIES_TAG), settable=True,
          pattern=r"[A-Za-z0-9_.-]+", doc="the dstask tag whose tasks belong to this page"),
    Field("review_cycle", "pattern", shapes=(PERSON_TAG,), settable=True,
          pattern=r"[1-9]\d*[dwm]", doc="how often this person is reviewed: Nd, Nw or Nm (N at least 1)"),
    Field("review_anchor", "date", shapes=(PERSON_TAG,), settable=True,
          doc="the date a review cycle counts from"),
    Field("summary", core=True, settable=True),
    Field("parent", "ref", core=True, settable=True),
    Field("source", core=True),
    Field("sha256", core=True),
    Field("repos", "list", core=True),
    Field("tags", "list", core=True),
    Field("links", "list", core=True),
)
FIELDS_BY_NAME = {f.name: f for f in FIELDS}
# Canonical serialisation order. Unknown keys are preserved and emitted after.
FIELD_ORDER = [f.name for f in FIELDS]
# Fields beyond the v8 schema: checked from their registry row.
SHAPE_FIELDS = tuple(f for f in FIELDS if not f.core)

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
# A generated region: `<!-- BEGIN generated: <what> -->` … `<!-- END generated -->`. The
# index's own marker fits it. The state lint and the milestone reader skip regions (their
# text is the CLI's, not the author's); the link lint still reads them.
GEN_REGION_RE = re.compile(r"<!-- BEGIN generated:[^\n]*?-->.*?<!-- END generated -->", re.DOTALL)
# The activity clock (see "The activity clock" below): its rule version, which
# names its cache file, and the seconds `day`, `health` and the hooks give it.
ACTIVITY_ALGO = 2          # bump when a rule changes: older caches are then ignored
ACTIVITY_BUDGET = 2.0


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def default_store() -> Path:
    """The store a run reaches when neither `--store` nor BRAIN_DIR names one."""
    return Path.home() / "brain"


def brain_dir() -> Path:
    """The store of this run: `--store PATH` (main() puts it in BRAIN_DIR, so a
    child process such as a git hook sees the same store), else BRAIN_DIR, else
    the default store."""
    return Path(os.environ.get("BRAIN_DIR") or str(default_store()))


def resolved_store() -> str:
    """The store as an absolute path with symlinks resolved: what the session
    argv, the hooks' `store:` line and local.toml's tables name."""
    return _store_key(os.path.abspath(brain_dir()))


def is_default_store() -> bool:
    return resolved_store() == _store_key(str(default_store()))


def _store_arg() -> str:
    """The resolved store, quoted for a command line a remedy prints: remedies
    name a `brain` command or this path, never a fixed default."""
    return shlex.quote(resolved_store())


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
        for var in ("BRAIN_TODAY", "BRAIN_NOW", "BRAIN_TEST_SEED", "BRAIN_TEST_CLOCK_BUDGET",
                    "BRAIN_TEST_PINENTRY", "BRAIN_TEST_WARM"):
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


def _clock_budget(budget: float | None) -> float | None:
    """The seconds the activity clock gets for a read given `budget` (None: no
    limit). Under BRAIN_TEST=1 a limit is the machine's speed leaking into a
    result, so it is lifted, unless BRAIN_TEST_CLOCK_BUDGET names one (seconds):
    the test of the budget sets a small one. Never set: the full builds."""
    if budget is None or os.environ.get("BRAIN_TEST") != "1":
        return budget
    raw = os.environ.get("BRAIN_TEST_CLOCK_BUDGET")
    if not raw:
        return None
    try:
        seconds = float(raw)
    except ValueError:
        seconds = -1.0
    if not seconds > 0:
        die(f"BRAIN_TEST_CLOCK_BUDGET={raw!r} is not a positive number of seconds")
    return seconds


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


# The tools the CLI runs by bare name. Each resolves as its environment override
# (BRAIN_GIT, BRAIN_DSTASK), then the path the Nix build bakes in, then PATH: an
# agent's hook has none of the user's profile, and a placeholder the build did not
# substitute counts as absent.
_GIT = "@git@"
_DSTASK = "@dstask@"
_BAKED_TOOLS = {"git": "_GIT", "dstask": "_DSTASK"}


def _tool(name: str) -> str:
    """The command that runs `name` (git or dstask)."""
    override = os.environ.get(f"BRAIN_{name.upper()}")
    if override:
        return override
    baked = globals()[_BAKED_TOOLS[name]]
    return baked if not baked.startswith("@") else name


def _run(cmd: list, timeout: float | None = None, *, input_text: str | None = None,
         env: dict | None = None, binary: bool = False, input_bytes: bytes | None = None,
         detach: bool = False, cwd: str | None = None, inherit: bool = False) -> RunResult:
    """The one subprocess call in the CLI (a test enforces it). A timeout is
    reported as `timeout`, never as empty output. Every git verb that records
    a commit passes here, so this is where the test clock is refused. A bare
    `git` or `dstask` runs the tool `_tool` resolves. `binary` passes
    `input_bytes` and returns stdout as bytes (the clock's blob and history
    reads); `detach` starts the command in its own session with no pipes and
    returns at once (the post-commit hook's background warm); `inherit` runs it
    on this process's own terminal, nothing captured (the editor `brain edit`
    opens)."""
    if _git_verb(cmd) in GIT_COMMIT_VERBS:
        _refuse_test_clock()
    if cmd and cmd[0] in _BAKED_TOOLS:
        cmd = [_tool(cmd[0]), *cmd[1:]]
    if detach:
        try:
            subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True, env=env)
        except OSError as e:
            return RunResult("unavailable", "", f"{cmd[0]}: {e.strerror or e}")
        return RunResult("ok", "", "")
    empty = b"" if binary else ""
    try:
        p = subprocess.run(cmd, input=input_bytes if binary else input_text,
                           capture_output=not inherit, text=not binary, timeout=timeout,
                           env=env, cwd=cwd)
    except subprocess.TimeoutExpired:
        return RunResult("timeout", empty, f"{cmd[0]}: timed out after {timeout}s")
    except (FileNotFoundError, NotADirectoryError):
        return RunResult("unavailable", empty, f"{cmd[0]}: not found")
    except OSError as e:
        return RunResult("unavailable", empty, f"{cmd[0]}: {e.strerror or e}")
    if inherit:
        stdout, stderr = empty, ""
    else:
        stdout = p.stdout
        stderr = p.stderr.decode("utf-8", "replace") if binary else p.stderr
    if p.returncode == 0:
        return RunResult("ok", stdout, "", 0, stderr)
    first = next((ln.strip() for ln in stderr.splitlines() if ln.strip()), "")
    return RunResult("unavailable", stdout, first or f"{cmd[0]}: exit {p.returncode}",
                     p.returncode, stderr)


def is_valid_date(value: str) -> bool:
    if not DATE_RE.match(value):
        return False
    try:
        datetime.date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _add_months(d: datetime.date, n: int) -> datetime.date:
    """`d` plus `n` months, the day clamped to the target month's last day
    (Jan 31 + 1 month = Feb 28 or 29)."""
    index = d.year * 12 + (d.month - 1) + n
    year, month = divmod(index, 12)
    month += 1
    last = (datetime.date(year + (month == 12), month % 12 + 1, 1)
            - datetime.timedelta(days=1)).day
    return datetime.date(year, month, min(d.day, last))


def _add_cadence(d: datetime.date, spec: str) -> datetime.date:
    """`d` plus a cadence: `Nd`, `Nw` or `Nm` with N at least 1 (months clamp to
    the month end). ValueError for anything else, a zero count included: it
    would never move a date on."""
    m = re.fullmatch(r"([1-9]\d*)([dwm])", spec or "")
    if not m:
        raise ValueError(f"'{spec}' is not a cadence (Nd, Nw or Nm, N at least 1)")
    n, unit = int(m.group(1)), m.group(2)
    if unit == "m":
        return _add_months(d, n)
    return d + datetime.timedelta(days=n * (7 if unit == "w" else 1))


def slug_of(path: Path) -> str:
    return path.stem


def rel(path: Path) -> str:
    """Path relative to the store, tolerant of symlinked/relative inputs."""
    try:
        return str(path.resolve().relative_to(brain_dir().resolve()))
    except ValueError:
        return str(path)


# --------------------------------------------------------------------------
# Store config — brain.toml, local.toml and the one registry behind both
#
# CONFIG_KEYS is the single source of every tunable value: its defaults, its
# validation, `brain config`, `brain config --defaults` (which is byte-for-byte
# templates/brain.toml) and the docs test all come from it, and no other code
# holds a literal for these values. Precedence, lowest to highest: the built-in
# default < brain.toml < local.toml (machine keys only) < the nearest ancestor's
# page field < the page's own field < a command-line flag (one run).
#
# brain.toml is tracked (encrypted like every page, decrypted in the working
# tree of an unlocked store; `_read_store` refuses it as ciphertext in a locked
# one) and is read with `tomllib`, imported
# lazily so `brain version` still runs on a Python without it. A file that
# cannot be read is a loud error, never a silent fall back to defaults; a file
# that parses but is invalid contributes nothing (the run then uses the
# built-in values and `brain health` says so with the `config` token).
# --------------------------------------------------------------------------

class ConfigKey(NamedTuple):
    key: str
    type: str                 # int | bool | str | list | date
    default: object
    valid: dict               # lo/hi, choices, pattern, subset, nonempty, item_pattern,
    #                           nonblank_items
    overridable_by: str       # "" or what overrides it below the flag
    doc: str


def _ck(key: str, type_: str, default, doc: str, over: str = "", **valid) -> ConfigKey:
    return ConfigKey(key, type_, default, valid, over, doc)


_WORK_KINDS_LIST = ["goal", "initiative", "project", "area"]
_LIMIT_DOC = {
    "max": "most pages this group may hold at once; 0 = no limit",
    "kinds": "which kinds of page count toward it",
    "statuses": "which statuses count",
    "attentions": "which `attention` values count (`none` = no attention set)",
    "owner": "whose pages count: any, me, or other",
}


def _limit_keys(group: str, kinds: list, statuses: list, attentions: list) -> list:
    return [
        _ck(f"limits.{group}.max", "int", 0, _LIMIT_DOC["max"], lo=0, hi=50),
        _ck(f"limits.{group}.kinds", "list", kinds, _LIMIT_DOC["kinds"],
            subset=_WORK_KINDS_LIST, nonempty=True),
        _ck(f"limits.{group}.statuses", "list", statuses, _LIMIT_DOC["statuses"],
            subset=["active", "blocked"], nonempty=True),
        _ck(f"limits.{group}.attentions", "list", attentions, _LIMIT_DOC["attentions"],
            subset=["focus", "tracking", "none"], nonempty=True),
        _ck(f"limits.{group}.owner", "str", "any", _LIMIT_DOC["owner"],
            choices=["any", "me", "other"]),
    ]


_QUIET_OVER = "page or ancestor `quiet_days`"
_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
_TAG_PAT = r"[A-Za-z0-9_.-]+"
_CADENCE_PAT = r"[1-9]\d*[dwm]"    # a zero count never moves a date on: refused

# The brain space's views (`brain ui`, design v21 §2.1): the standard ids, in
# their default order, and the three every store has. A store module's view is
# `module:<name>`.
VIEW_IDS = ("today", "meetings", "reviews", "people", "inbox", "browse")
ALWAYS_VIEWS = ("today", "inbox", "browse")
MODULE_VIEW_RE = re.compile(r"module:[a-z0-9-]{1,40}")
_VIEW_NOTE = "view ids: " + ", ".join(VIEW_IDS) + ", module:<name>"

CONFIG_KEYS = tuple(
    _limit_keys("focus", ["goal", "initiative", "project"], ["active", "blocked"], ["focus"])
    + _limit_keys("active", ["initiative", "project"], ["active"], ["focus", "none"])
    + _limit_keys("tracking", ["goal", "initiative", "project"], ["active", "blocked"],
                  ["tracking"])
    + [
        _ck("quiet.focus", "int", 21, "days without activity before `focus` work is quiet; 0 = never",
            _QUIET_OVER, lo=0, hi=365),
        _ck("quiet.ordinary", "int", 21, "the same for work with no `attention`; 0 = never",
            _QUIET_OVER, lo=0, hi=365),
        _ck("quiet.tracking", "int", 21, "the same for `tracking` work; 0 = never",
            _QUIET_OVER, lo=0, hi=365),
        _ck("quiet.blocked", "int", 0, "the same for blocked pages; 0 = blocked pages are never quiet",
            lo=0, hi=365),
        _ck("quiet.goal_stall", "int", 14,
            "days a goal and all its live children may sit still before the goal is stalled",
            lo=1, hi=365),
        _ck("due.window_days", "int", 14, "how far ahead the dated-items window looks",
            lo=0, hi=365),
        _ck("due.lead_days", "int", 0, "days before a due date that a page counts as due soon; 0 = off",
            "page or ancestor `lead_days`", lo=0, hi=180),
        _ck("tasks.owed_tag", "str", "", "dstask tag marking a task you owe someone; empty = off",
            pattern=_TAG_PAT, allow_empty=True, note="letters, digits, _ . -"),
        _ck("tasks.owed_alert_days", "int", 3,
            "days an owed task may age before it alerts; 0 = never alert",
            "person `owed_alert_days`", lo=0, hi=90),
        _ck("tasks.waiting_tag", "str", "", "dstask tag marking a task you wait on; empty = off",
            pattern=_TAG_PAT, allow_empty=True, note="letters, digits, _ . -"),
        _ck("tasks.timeout_seconds", "int", 3, "how long a dstask call may take", lo=1, hi=10),
        _ck("verify.grace_days", "int", 0,
            "days after `created` before live work never verified is flagged; 0 = at once",
            lo=0, hi=90),
        _ck("notify.enabled", "bool", True, "send the periodic desktop notification",
            "local.toml"),
        _ck("notify.days", "list", ["mon"], "weekdays the notification may fire", "local.toml",
            subset=_DAYS, nonempty=True),
        _ck("notify.at", "str", "10:00", "time of day it fires (HH:MM, local time)", "local.toml",
            pattern=r"(?:[01]\d|2[0-3]):[0-5]\d", note="HH:MM"),
        _ck("notify.repeat", "str", "always",
            "`always` sends every slot with something to say; `change` only when it changed",
            "local.toml", choices=["always", "change"]),
        _ck("meetings.grace_days", "int", 0,
            "days a series may run past its next meeting before it is overdue",
            "series `grace_days`", lo=0, hi=30),
        _ck("meetings.lead_days", "int", 1, "days before a planned meeting that it shows as upcoming",
            lo=0, hi=30),
        _ck("reviews.lead_days", "int", 14, "days before a review that preparing it is flagged",
            lo=0, hi=90),
        _ck("reviews.cycle", "str", "", "how often your own review comes round (Nd, Nw, Nm); empty = off",
            "person `review_cycle`", pattern=_CADENCE_PAT, allow_empty=True, note="Nd, Nw or Nm, N at least 1"),
        _ck("reviews.anchor", "date", None, "the date your own review cycle counts from (set with `cycle`)",
            "person `review_anchor`"),
        _ck("schema.extra_fields", "list", [],
            "frontmatter keys this store adds to the built-in fields",
            item_pattern=r"[a-z][a-z0-9_]*", note="lowercase names, not built-in fields"),
        _ck("day.pick_max", "int", 7, "most items in the day view's pick list", lo=1, hi=20),
        _ck("day.focus_reserve", "int", 2,
            "pick-list places kept for `focus` work (at most `pick_max`)", lo=0, hi=5),
        _ck("ui.order", "list", [],
            "the brain space's tab order: these views first, the rest in the default order",
            view_ids=True, note=_VIEW_NOTE),
        _ck("ui.show", "list", [], "views shown even when the store has no content for them",
            view_ids=True, note=_VIEW_NOTE),
        _ck("ui.hide", "list", [],
            "views hidden even when detected (today, inbox and browse are always shown)",
            view_ids=True, note=_VIEW_NOTE),
    ]
)
# Per-machine only: valid in local.toml, refused in brain.toml.
LOCAL_ONLY_KEYS = ("tasks.enabled", "session.agent")
_TASKS_ENABLED = _ck("tasks.enabled", "bool", True,
                     "read dstask on this machine (false = the task source is off here)",
                     "local.toml only")
_SESSION_AGENT = _ck("session.agent", "list", ["claude"],
                     "the agent command the brain space's session tab runs, with BRAIN_DIR "
                     "set to this store", "local.toml only", nonempty=True,
                     nonblank_items=True, note="a command and its arguments, none blank")
ALL_CONFIG_KEYS = CONFIG_KEYS + (_TASKS_ENABLED, _SESSION_AGENT)
CONFIG_BY_KEY = {k.key: k for k in ALL_CONFIG_KEYS}
# The keys a store's table in local.toml may hold.
MACHINE_KEYS = frozenset(k.key for k in CONFIG_KEYS if k.key.startswith("notify.")) \
    | frozenset(LOCAL_ONLY_KEYS)
BRAIN_TOML = "brain.toml"
PERSONAL_FILE = "PERSONAL.md"
PERSONAL_MAX_BYTES = 8 * 1024


def _toml_type(v) -> str:
    return {bool: "boolean", int: "integer", float: "float", str: "string", list: "array",
            dict: "table", datetime.date: "date", datetime.datetime: "datetime",
            datetime.time: "time"}.get(type(v), type(v).__name__)


def _fmt_default(v) -> str:
    """A value as TOML source (and as `brain config` prints a list)."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(v, list):
        return "[" + ", ".join(_fmt_default(x) for x in v) + "]"
    if isinstance(v, datetime.date):
        return v.isoformat()
    return str(v)


def _fmt_value(v) -> str:
    """A value as `brain config` shows it: strings bare, the rest as TOML."""
    if v is None:
        return "(unset)"
    return v if isinstance(v, str) and v else _fmt_default(v)


def _describe_valid(ck: ConfigKey) -> str:
    v = ck.valid
    if "note" in v:
        return v["note"]
    if "lo" in v:
        return f"{v['lo']}–{v['hi']}"
    if "choices" in v:
        return "one of " + ", ".join(v["choices"])
    if "subset" in v:
        return "any of " + ", ".join(v["subset"])
    if ck.type == "date":
        return "a TOML date"
    if ck.type == "bool":
        return "true or false"
    if "pattern" in v:
        return "matching " + v["pattern"]
    if "item_pattern" in v:
        return "each matching " + v["item_pattern"]
    return ""


def _check_value(ck: ConfigKey, v) -> str | None:
    """Why `v` is not a valid value for `ck`, or None. `type(v) is int`, so a
    boolean never passes for a number."""
    spec = ck.valid
    if ck.type == "int":
        if type(v) is not int:
            return f"expected integer, got {_toml_type(v)}"
        if not spec["lo"] <= v <= spec["hi"]:
            return f"must be between {spec['lo']} and {spec['hi']}, got {v}"
    elif ck.type == "bool":
        if type(v) is not bool:
            return f"expected boolean, got {_toml_type(v)}"
    elif ck.type == "str":
        if type(v) is not str:
            return f"expected string, got {_toml_type(v)}"
        if "choices" in spec and v not in spec["choices"]:
            return "must be one of " + ", ".join(f'"{c}"' for c in spec["choices"]) \
                + f', got "{v}"'
        if "pattern" in spec and not (spec.get("allow_empty") and v == "") \
                and not re.fullmatch(spec["pattern"], v):
            return f'"{v}" does not match {spec["pattern"]}'
    elif ck.type == "date":
        if v is not None and type(v) is not datetime.date:
            return f"expected a TOML date (YYYY-MM-DD, not quoted), got {_toml_type(v)}"
    elif ck.type == "list":
        if type(v) is not list:
            return f"expected array, got {_toml_type(v)}"
        if spec.get("nonempty") and not v:
            return "must not be empty"
        for i, item in enumerate(v):
            if type(item) is not str:
                return f"item {i + 1}: expected string, got {_toml_type(item)}"
            if spec.get("nonblank_items") and not item.strip():
                return f"item {i + 1}: must not be blank"
            if "subset" in spec and item not in spec["subset"]:
                return f'item "{item}" is not one of ' + ", ".join(spec["subset"])
            if "item_pattern" in spec and not re.fullmatch(spec["item_pattern"], item):
                return f'item "{item}" does not match {spec["item_pattern"]}'
            if spec.get("view_ids") and item not in VIEW_IDS \
                    and not MODULE_VIEW_RE.fullmatch(item):
                return f'item "{item}" is not a view ({_VIEW_NOTE})'
            if ck.key == "schema.extra_fields" and item in FIELDS_BY_NAME:
                return f'"{item}" is already a built-in field'
    return None


class ConfigUnavailable(Exception):
    """brain.toml or local.toml exists but cannot be read at all (no tomllib):
    never a reason to fall back to defaults."""


class Config:
    """The effective values and where each came from, plus what was wrong with
    the files. `errors` are brain.toml's; `local_errors` are the machine
    file's, which never block a commit (a machine's own file must not stop
    every other machine's commits, or its own, from landing)."""

    def __init__(self):
        self.values = {k.key: k.default for k in ALL_CONFIG_KEYS}
        self.sources = {k.key: "default" for k in ALL_CONFIG_KEYS}
        self.errors: list = []
        self.local_errors: list = []
        self.warnings: list = []
        # Shown by `brain config` only: a machine may hold a local.toml for
        # one store and not another, which is no reason to warn on every check.
        self.notes: list = []

    def __getitem__(self, key: str):
        return self.values[key]

    def source(self, key: str) -> str:
        return self.sources[key]

    @property
    def ok(self) -> bool:
        return not self.errors and not self.local_errors


def _default_config() -> Config:
    return Config()


def _import_tomllib():
    try:
        import tomllib  # noqa: PLC0415 — lazy: only a store with a config file needs it
    except ImportError as e:
        raise ConfigUnavailable(
            f"{BRAIN_TOML}: cannot be read: tomllib is not importable (it needs Python 3.11 "
            f"or newer; this is {sys.version.split()[0]}) — run the brain CLI the nix build "
            f"installs, not a system python") from e
    return tomllib


def _toml_error_position(text: str, e: Exception) -> tuple:
    """(line, column, message) of a TOML parse error. An error at the end of
    the document is reported at the end of the last line that has content, which
    is where the text stopped making sense."""
    msg = str(e)
    m = re.search(r"\s*\(at (?:line (\d+), column (\d+)|end of document)\)$", msg)
    line = col = None
    if m:
        msg = msg[:m.start()]
        if m.group(1):
            line, col = int(m.group(1)), int(m.group(2))
    lines = text.split("\n")
    last = max((i for i, ln in enumerate(lines) if ln.strip()), default=0)
    if line is None or line > last + 1 or (line == last + 1 and col == 1):
        line, col = last + 1, len(lines[last]) + 1
    return line, col, msg


def _config_children(prefix: str) -> set:
    cut = len(prefix) + 1 if prefix else 0
    return {k.key[cut:].split(".")[0] for k in ALL_CONFIG_KEYS
            if not prefix or k.key.startswith(prefix + ".")}


def _flatten_config(tbl: dict, prefix: str, tag: str, errors: list) -> dict:
    """The leaf keys of a parsed TOML table as {dotted key: value}, with an
    error (and a suggestion) for every table or key the registry lacks."""
    out = {}
    children = _config_children(prefix)
    for name, val in tbl.items():
        path = f"{prefix}.{name}" if prefix else name
        if name not in children:
            kind = "table" if isinstance(val, dict) else "key"
            near = difflib.get_close_matches(name, sorted(children), n=1, cutoff=0.6)
            hint = ""
            if near:
                hint = f" — did you mean '{(prefix + '.' if prefix else '') + near[0]}'?"
            errors.append(f"{tag}{path}: unknown {kind}{hint}")
        elif path in CONFIG_BY_KEY:
            out[path] = val
        elif isinstance(val, dict):
            out.update(_flatten_config(val, path, tag, errors))
        else:
            errors.append(f"{tag}{path}: expected a table, got {_toml_type(val)}")
    return out


def _validate_config_values(flat: dict, tag: str, errors: list, allowed=None) -> dict:
    good = {}
    for key, val in flat.items():
        if allowed is not None and key not in allowed:
            errors.append(f"{tag}{key}: not a machine key — a store's table in local.toml "
                          f"holds only {', '.join(LOCAL_ONLY_KEYS)} and notify.*")
            continue
        why = _check_value(CONFIG_BY_KEY[key], val)
        if why:
            errors.append(f"{tag}{key}: {why}")
        else:
            good[key] = val
    return good


def _cross_key_errors(values: dict, tag: str) -> list:
    errs = []
    owed, waiting = values["tasks.owed_tag"], values["tasks.waiting_tag"]
    if owed and owed == waiting:
        errs.append(f"{tag}tasks.owed_tag: must differ from tasks.waiting_tag (both are "
                    f'"{owed}")')
    if (values["reviews.anchor"] is None) != (values["reviews.cycle"] == ""):
        errs.append(f"{tag}reviews.anchor: set it if and only if reviews.cycle is set")
    if values["day.focus_reserve"] > values["day.pick_max"]:
        errs.append(f"{tag}day.focus_reserve: must not exceed day.pick_max "
                    f"({values['day.focus_reserve']} > {values['day.pick_max']})")
    for view in values["ui.hide"]:
        if view in ALWAYS_VIEWS:
            errs.append(f'{tag}ui.hide: "{view}" is always shown — '
                        f'{", ".join(ALWAYS_VIEWS[:-1])} and {ALWAYS_VIEWS[-1]} cannot be hidden')
    for view in values["ui.show"]:
        if view in values["ui.hide"]:
            errs.append(f'{tag}ui.show: "{view}" is in both ui.show and ui.hide')
    return errs


def _parse_toml(text: str, label: str, errors: list):
    """The parsed table, or None after appending `label:line:col: message`."""
    tomllib = _import_tomllib()
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        line, col, msg = _toml_error_position(text, e)
        errors.append(f"{label}:{line}:{col}: {msg}")
        return None


def _config_from_texts(brain_text: str | None, local_text: str | None = None,
                       store: str = "") -> Config:
    """The effective config from the two files' text (None = no such file).
    Pure but for the lazy tomllib import: the file readers sit around it."""
    cfg = Config()
    if brain_text is not None:
        data = _parse_toml(brain_text, BRAIN_TOML, cfg.errors)
        if data is not None:
            errs: list = []
            flat = _flatten_config(data, "", f"{BRAIN_TOML}: ", errs)
            for key in LOCAL_ONLY_KEYS:
                if key in flat:
                    del flat[key]
                    errs.append(f"{BRAIN_TOML}: {key}: not a store key — it is per machine: "
                                f'set it under [stores."<path>".{key.rpartition(".")[0]}] '
                                f"in local.toml")
            good = _validate_config_values(flat, f"{BRAIN_TOML}: ", errs)
            merged = {**{k.key: k.default for k in ALL_CONFIG_KEYS}, **good}
            if not errs:
                errs += _cross_key_errors(merged, f"{BRAIN_TOML}: ")
            cfg.errors += errs
            if not errs:
                for key, val in good.items():
                    cfg.values[key], cfg.sources[key] = val, BRAIN_TOML
    if local_text is not None:
        errs = []
        data = _parse_toml(local_text, "local.toml", errs)
        if data is not None:
            tag = "local.toml: "
            for name in data:
                if name != "stores":
                    errs.append(f"{tag}{name}: unknown table — local.toml holds "
                                f'[stores."<absolute store path>"] tables')
            stores = data.get("stores", {})
            mine, seen = None, {}
            if not isinstance(stores, dict):
                errs.append(f"{tag}stores: expected a table, got {_toml_type(stores)}")
                stores = {}
            here = _store_key(store) if store else None
            # Every table is validated, not only this store's: a mistyped
            # path or value must be reported on every machine that reads the
            # file, never silently dropped. Only a problem in this store's own
            # table (or a second table naming it) discards that table, though:
            # a typo under another store's path must not switch this one's
            # machine settings (notify.enabled = false above all) back to the
            # defaults.
            own_errs = False
            for path, tbl in stores.items():
                ttag = f'{tag}stores."{path}": '
                if not isinstance(tbl, dict):
                    errs.append(f"{ttag}expected a table, got {_toml_type(tbl)}")
                    continue
                key = None
                if not path.startswith("/"):
                    errs.append(f"{ttag}not an absolute path — name the store by its "
                                f"absolute path (no ~, no relative path)")
                else:
                    key = _store_key(path)
                    if key in seen:
                        errs.append(f'{ttag}names the same store as stores."{seen[key]}"')
                        own_errs = own_errs or key == here
                        continue
                    seen[key] = path
                if key is not None and key == here:
                    ttag = tag             # this store's own table: the short form
                before = len(errs)
                flat = _flatten_config(tbl, "", ttag, errs)
                good = _validate_config_values(flat, ttag, errs, allowed=MACHINE_KEYS)
                if key == here:
                    mine = good
                    own_errs = own_errs or len(errs) > before
            if mine is None and here is not None:
                named = f" (it names {', '.join(sorted(map(str, stores)))})" if stores else ""
                cfg.notes.append(
                    f'local.toml: no [stores."{store}"] table matches this store, so its '
                    f"machine keys keep their defaults{named}")
            if mine is not None and not own_errs:
                for key, val in mine.items():
                    cfg.values[key], cfg.sources[key] = val, "local.toml"
        cfg.local_errors += errs
    return cfg


def _store_key(path: str) -> str:
    """A store path as local.toml matches it: trailing slashes dropped and
    symlinks resolved, so `/a/brain/` and a symlinked `/a/brain` both match."""
    trimmed = path.rstrip("/") or "/"
    try:
        return str(Path(trimmed).resolve())
    except (OSError, RuntimeError):
        return trimmed


def _local_config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "brain" / "local.toml"


def _read_text_or_none(path: Path) -> str | None:
    try:
        return _read_store(path)
    except FileNotFoundError:
        return None
    except StoreLocked:
        raise ConfigUnavailable(f"{path.name}: still ciphertext — run `brain encrypt "
                                f"--unlock`") from None
    except (OSError, UnicodeDecodeError) as e:
        raise ConfigUnavailable(f"{path.name}: cannot be read: {e}") from e


# One snapshot of the index and of HEAD's tree per state of both: the gate and
# the regeneration ask for staged texts a dozen times in one run, and each ask
# used to list both again. Keyed by the index file's identity (git replaces
# the file on every write) and HEAD's id, so a write in this process, or by
# another one, is seen.
_SNAP: dict = {}


def _stat_key(path: str):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_ino, st.st_mtime_ns, st.st_size)


def _quick_key():
    """The snapshot's key from stat calls alone, once git has named the
    directories: the index file, HEAD, the ref HEAD names, packed-refs. None
    when it cannot be built (then git is asked)."""
    dirs = _SNAP.get("dirs")
    if not dirs or dirs[0] != str(brain_dir()):
        return None
    _, gitdir, common = dirs
    try:
        with open(os.path.join(gitdir, "HEAD"), encoding="utf-8") as f:   # git's file
            head = f.read().strip()
    except OSError:
        return None
    ref = head[5:].strip() if head.startswith("ref: ") else None
    return (_stat_key(os.path.join(gitdir, "index")), head,
            _stat_key(os.path.join(common, ref)) if ref else None,
            _stat_key(os.path.join(common, "packed-refs")))


def _snapshot() -> tuple:
    """({path: (mode, blob id)} of the index, {unmerged path}, {path: blob id}
    of HEAD's tree ({} before the first commit)). StagedTreeError when git
    cannot say."""
    quick = _quick_key()
    if quick is not None and _SNAP.get("quick") == quick:
        return _SNAP["idx"], _SNAP["unmerged"], _SNAP["head"]
    r = _git_store("rev-parse", "--absolute-git-dir", "--path-format=absolute",
                   "--git-common-dir", "--verify", "-q", "HEAD")
    lines = r.stdout.split("\n") if r.stdout else []
    gitdir = lines[0].strip() if lines and lines[0].strip() else None
    common = lines[1].strip() if len(lines) > 1 and lines[1].strip() else None
    head_id = lines[2].strip() if len(lines) > 2 and lines[2].strip() else None
    if gitdir is None or common is None:
        raise StagedTreeError(_git_failure("rev-parse", r))
    dirs = (str(brain_dir()), gitdir, common)
    if _SNAP.get("dirs") != dirs:
        _SNAP.clear()
        _SNAP["dirs"] = dirs
    quick = _quick_key()            # before the reads: a change during them is seen next time
    try:
        st = os.stat(os.path.join(gitdir, "index"))
        key = (gitdir, st.st_ino, st.st_mtime_ns, st.st_size, head_id)
    except OSError:
        key = (gitdir, None, None, None, head_id)
    if _SNAP.get("key") == key:
        _SNAP["quick"] = quick
        return _SNAP["idx"], _SNAP["unmerged"], _SNAP["head"]
    r = _git_store("ls-files", "-s", "-z")
    if r.state != "ok":
        raise StagedTreeError(_git_failure("ls-files", r))
    idx, unmerged = {}, set()
    for rec in r.stdout.split("\0"):
        meta, _, path = rec.partition("\t")
        parts = meta.split()
        if path and len(parts) == 3:
            if parts[2] != "0":
                # an unmerged entry (a conflict in progress): stages 1-3 are not
                # what a commit records
                unmerged.add(path)
            else:
                idx[path] = (parts[0], parts[1])
    head: dict = {}
    if head_id:
        r = _git_store("ls-tree", "-r", "-z", head_id)
        if r.state != "ok":
            raise StagedTreeError(_git_failure("ls-tree", r))
        for rec in r.stdout.split("\0"):
            meta, _, path = rec.partition("\t")
            parts = meta.split()
            if path and len(parts) == 3 and parts[1] == "blob":
                head[path] = parts[2]
    _SNAP.clear()
    _SNAP.update(key=key, idx=idx, unmerged=unmerged, head=head, dirs=dirs, quick=quick)
    return idx, unmerged, head


def _index_entries(paths=None) -> dict:
    """{path: (mode, blob id)} of the git index: every entry, or the entries
    at exactly the paths named. StagedTreeError when git cannot say, or when
    an entry asked for (any, with no paths) is unmerged."""
    idx, unmerged, _ = _snapshot()
    want = None if paths is None else set(paths)
    bad = sorted(unmerged if want is None else unmerged & want)
    if bad:
        raise StagedTreeError(f"{bad[0]}: unmerged (resolve the conflict first)")
    return dict(idx) if want is None else {p: idx[p] for p in want if p in idx}


def _head_entries(paths) -> dict:
    """{path: blob id} of HEAD at exactly the paths named ({} before the first
    commit). StagedTreeError when git cannot say."""
    if not paths:
        return {}
    head = _snapshot()[2]
    return {p: head[p] for p in paths if p in head}


def _worktree_differs(paths) -> set:
    """The paths among `paths` whose working file git does not know to equal
    the index (`diff-files`: never refreshes the index, so a stat-dirty file
    counts as different, which only costs a decrypting read)."""
    if not paths:
        return set()
    r = _git_store("--no-optional-locks", "--literal-pathspecs", "diff-files", "--name-only",
                   "-z", "--", *paths)
    if r.state != "ok":
        raise StagedTreeError(_git_failure("diff-files", r))
    return {p for p in r.stdout.split("\0") if p}


def _staged_texts(paths) -> dict:
    """{path: text, or None when the index has no such path} as the commit
    would record each path, decrypted (§D7 "Reading ciphertext"). An entry the
    commit changes (index ≠ HEAD) comes from its staged blob through `_blobs`
    (the gate's G3 has already decrypted it); an unchanged one from the working
    copy when git lists no difference, before and after the read, else from
    its blob. Never a working file for anything the commit changes. Any
    failure raises StagedTreeError: a gate never reads "nothing"."""
    paths = list(dict.fromkeys(paths))
    if not paths:
        return {}
    idx = _index_entries(paths)
    head = _head_entries(list(idx))
    key = _SNAP.get("key")
    out: dict = {p: None for p in paths if p not in idx}
    # Texts read before in this process, for the same index and HEAD, and (for
    # one read from the working tree) the same working file.
    for p in list(idx):
        hit = _TEXTS.get((key, p))
        if hit is not None and (hit[0] is None or hit[0] == _wstat(p)):
            out[p] = hit[1]
            del idx[p]
    if not idx:
        return out
    changed = [p for p in idx if head.get(p) != idx[p][1]]
    same = [p for p in idx if head.get(p) == idx[p][1]]
    differs = _worktree_differs(same)
    via_blob = list(changed) + [p for p in same if p in differs]
    texts: dict = {}
    for p in same:
        if p in differs:
            continue
        try:
            texts[p] = _read_store(brain_dir() / p, binary=True)
        except (OSError, StoreLocked):
            via_blob.append(p)
    for p in _worktree_differs(list(texts)):
        texts.pop(p, None)
        via_blob.append(p)
    try:
        data = _blobs([(idx[p][1], p) for p in via_blob])
    except GitReadError as e:
        raise StagedTreeError(str(e)) from None
    for p in via_blob:
        texts[p] = data[idx[p][1]]
    for p, raw in texts.items():
        if raw.startswith(CRYPT_HEADER):
            raise StagedTreeError(f"{p}: the staged copy is still ciphertext")
        try:
            out[p] = raw.decode("utf-8")
        except UnicodeDecodeError as e:
            raise StagedTreeError(f"{p}: not UTF-8 ({e})") from None
        _TEXTS[(key, p)] = (None if p in via_blob else _wstat(p), out[p])
    return out


# (snapshot key, path) -> (working file's stat when read from it, else None; text)
_TEXTS: dict = {}


def _wstat(relp: str):
    try:
        st = os.stat(brain_dir() / relp)
    except OSError:
        return ("gone",)
    return (st.st_ino, st.st_mtime_ns, st.st_size)


def _staged_text(relp: str) -> str | None:
    """One path as the commit records it (see _staged_texts)."""
    return _staged_texts([relp])[relp]


def _load_config(source: str = "worktree") -> Config:
    """The effective config of the store at `brain_dir()`: brain.toml from the
    working tree, or (`source="index"`) the blob a commit would record, plus the
    machine's local.toml. Raises ConfigUnavailable when a file exists that
    cannot be parsed at all (no tomllib), and StagedTreeError when the index
    cannot be read."""
    if source == "index":
        brain_text = _staged_text(BRAIN_TOML)
    elif source == "worktree":
        brain_text = _read_text_or_none(brain_dir() / BRAIN_TOML)
    else:
        raise ValueError(f"unknown config source: {source}")
    local_text = _read_text_or_none(_local_config_path())
    return _config_from_texts(brain_text, local_text, str(brain_dir()))


def _config_or_defaults(source: str = "worktree") -> Config:
    """For commands that merely consume thresholds: an unreadable file stops
    them (never defaults); an invalid one is reported and contributes nothing,
    so the built-in values apply, as `brain health` does."""
    try:
        cfg = _load_config(source)
    except ConfigUnavailable as e:
        die(str(e))
    except StagedTreeError as e:
        die(f"cannot read the staged tree: {e}")
    for err in cfg.errors + cfg.local_errors:
        print(f"warning: {err} — that file is ignored (see `brain config --check`)",
              file=sys.stderr)
    return cfg


def _scaffold_text() -> str:
    """templates/brain.toml, generated: every key, its default and one line of
    doc, all commented out so a fresh store behaves exactly as no file would."""
    out = [
        "# brain.toml — this store's settings, read by every brain command.",
        "# Every line below is commented out: a key left alone keeps the default shown, so",
        "# a store with no brain.toml behaves exactly like this one. Uncomment and edit a",
        "# line to change it. `brain config` shows each value in force and where it came",
        "# from; `brain check` validates this file (the pre-commit gate included).",
    ]
    table = None
    for ck in CONFIG_KEYS:
        tbl, _, name = ck.key.rpartition(".")
        if tbl != table:
            out += ["", f"# [{tbl}]"]
            table = tbl
        valid = _describe_valid(ck)
        out.append(f"# {ck.doc}" + (f" ({valid})" if valid else ""))
        out.append(f"# {name} = " + ("(unset)" if ck.default is None else _fmt_default(ck.default)))
    return "\n".join(out) + "\n"


# Rules compiled into the CLI that `brain config` lists but no file can change.
def _builtin_rules() -> list:
    return [
        ("log.max_lines / log.keep_entries", f"{LOG_MAX_LINES} / {LOG_KEEP_ENTRIES}"),
        ("inbox.age_days", str(HEALTH_INBOX_AGE_DAYS)),
        ("log.quiet_days", str(HEALTH_LOG_QUIET_DAYS)),
        ("digest.age_days / digest.min_size", f"{HEALTH_DIGEST_AGE_DAYS} / "
                                              f"{DIGEST_MIN_BYTES // 1024} KiB"),
        ("page.oversize_lines", str(OVERSIZE_LINES)),
        ("now.max_lines / now.stale_days", f"{NOW_MAX_LINES} / {NOW_STALE_DAYS}"),
        ("snooze.days", str(SNOOZE_DAYS)),
        ("shape tags", ", ".join(SHAPE_TAGS)),
        ("encryption scope", f"every file but {', '.join(FIXED_FILES)}, {CRYPT_DIR}/"),
    ]


def _chain_text(chain: list) -> str:
    return "; ".join(f"{label} {val}" + (" ←" if hit else "") for label, val, hit in chain)


# --------------------------------------------------------------------------
# Frontmatter parse / serialise
# --------------------------------------------------------------------------

class Page:
    """A markdown page: ordered frontmatter fields + the body after it."""

    def __init__(self, path: Path, fields: dict, order: list, body: str, has_fm: bool,
                 key_lines: dict | None = None, rejects: list | None = None):
        self.path = path
        self.fields = fields      # key -> str | list[str]
        self.order = order        # original key order (for unknown-key stability)
        self.body = body          # everything after the closing ---
        self.has_fm = has_fm
        self.key_lines = key_lines or {}   # key -> 1-based line of its `key:` in the file
        self.rejects = rejects or []       # (line, text) of frontmatter lines nothing parsed

    @property
    def slug(self) -> str:
        return slug_of(self.path)


def parse_page(path: Path, text: str | None = None) -> Page:
    """`text` overrides the file's content — the gate passes the staged blob."""
    if text is None:
        text = _read_store(path)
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
    key_lines: dict = {}
    rejects: list = []
    lines = fm.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        m = re.match(r"^([A-Za-z0-9_-]+):\s?(.*)$", line)
        if not m:
            rejects.append((i + 2, line))   # line 1 is the opening ---
            i += 1
            continue
        key, val = m.group(1), m.group(2)
        key_lines.setdefault(key, i + 2)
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
    return Page(path, fields, order, rest, has_fm=True, key_lines=key_lines, rejects=rejects)


def _frontmatter_rejects(text: str) -> list:
    """(line, text) of every frontmatter line parse_page could not read — a
    line that is neither `key: value`, a comment, nor an item of the block list
    above it. parse_page drops these silently, so without this a typo'd line
    (or a value continued onto a second line) vanishes on the next write."""
    return parse_page(Path("<text>"), text).rejects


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

    Working tree: an unreadable file (ciphertext included) is skipped, as
    health/check report it. Index: the gate reads it, so any failure (git, a
    blob that does not decrypt, a page that cannot be decoded) raises
    StagedTreeError rather than dropping pages from the lint. The staged texts
    are read in memory (`_staged_texts`): nothing is written under .git."""
    out = []
    if source == "worktree":
        for path in all_pages():
            try:
                out.append(parse_page(path))
            except (OSError, UnicodeDecodeError, StoreLocked):
                continue
        return out
    if source != "index":
        raise ValueError(f"unknown page source: {source}")
    relps = _tracked_files()
    store = brain_dir()
    texts = _staged_texts(relps)
    for relp in relps:
        if texts[relp] is not None:
            out.append(parse_page(store / relp, texts[relp]))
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
    return hashlib.sha256(_read_store(path, binary=True)).hexdigest()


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
        die(f"no page matching '{ref}'", refusal="not_found")
    die(f"ambiguous ref '{ref}': {', '.join(str(m.relative_to(brain_dir())) for m in matches)}",
        refusal="ambiguous")


class BrainExit(SystemExit):
    """What `die` raises: a SystemExit that also carries the message and, for a
    writer that `brain do` runs, the refusal code it maps to."""

    def __init__(self, code: int, message: str, refusal: str | None = None):
        super().__init__(code)
        self.message = message
        self.refusal = refusal


def die(msg: str, code: int = 1, refusal: str | None = None):
    print(f"brain: {msg}", file=sys.stderr)
    raise BrainExit(code, msg, refusal)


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


def _ref_values(v) -> list:
    """The strings of a reference field's value, whether it is a list or a
    single value (a hand-written scalar `with: [[x]]` still counts as a link)."""
    if isinstance(v, list):
        return [str(x) for x in v]
    return [str(v)] if v else []


def _page_wiki_targets(page: Page) -> set:
    """Every wikilink target a page carries: `parent`, `source`, `links`
    items, body."""
    parent = str(page.fields.get("parent") or "").strip()
    text = parent + "\n" + str(page.fields.get("source") or "") + "\n"
    text += "\n".join(str(x) for x in (page.fields.get("links") or []))
    # v20 reference fields: a series' `with` and a review's `subject` are links
    # like `parent`, so they are linted, counted as backlinks and rewritten by mv.
    text += "\n" + "\n".join(_ref_values(page.fields.get("with")))
    text += "\n" + "\n".join(_ref_values(page.fields.get("subject")))
    text += "\n" + _lintable(page.body)
    targets = {t for m in WIKILINK_RE.finditer(text) if (t := m.group(1).strip())}
    # A hand-written bare `parent: hub` (no brackets) is still a reference —
    # reindex honours it for nesting, so the gate must see it too. The writers
    # and normalize wrap it in [[ ]]; this covers a page they haven't touched.
    if parent and "[[" not in parent:
        targets.add(parent)
    return targets


def _not_a_page_dir(parts) -> bool:
    """Directories whose markdown is not part of the store: hidden ones (.git,
    .obsidian, Obsidian's .trash: a deleted page must not keep satisfying the
    linter from the trash) and the git-ignored scratch folder tmp/, which
    reserves no slug, satisfies no link and is not checked."""
    return parts[:1] == ("tmp",) or any(part.startswith(".") for part in parts)


def _store_md_files() -> list:
    """Every markdown file in the store — the wikilink resolution universe.
    In a git store that is what git sees: tracked files plus untracked ones
    that are not ignored (.gitignore, info/exclude, the global excludes), so
    an ignored draft reserves no slug, satisfies no link and is not checked.
    Without git (a folder before `brain init`, or git failing) it is a walk
    of the folder. Either way hidden directories and tmp/ are out."""
    root = brain_dir()
    names = None
    if (root / ".git").exists():
        r = _git_store("ls-files", "--cached", "--others", "--exclude-standard", "-z",
                       "--", "*.md")
        if r.state == "ok":
            names = sorted(set(_nul_names(r.stdout)))
    if names is None:
        paths = sorted(p for p in root.rglob("*.md"))
    else:
        paths = [root / n for n in names]
    return [p for p in paths
            if p.is_file() and not _not_a_page_dir(p.relative_to(root).parts[:-1])]


def _lint_sources(source: str = "worktree") -> list:
    """The pages whose outgoing links are linted: all pages, plus index.md and
    PERSONAL.md (the owner's instructions link to fact pages), parsed from the
    working tree or (`source="index"`) from the git index — what a commit will
    record, so an uncommitted page linking to another uncommitted page cannot
    fail a commit that contains neither."""
    sources = _pages_at(source)
    if source == "index":
        # Strict: a failed read raises StagedTreeError (an error in cmd_check),
        # never "no such file", which would skip the file's links unseen.
        for name in ("index.md", PERSONAL_FILE):
            text = _staged_text(name)
            if text is not None:
                sources.append(parse_page(brain_dir() / name, text))
        return sources
    for name in ("index.md", PERSONAL_FILE):
        extra = brain_dir() / name
        if extra.exists():
            try:
                sources.append(parse_page(extra))
            except (OSError, UnicodeDecodeError):
                pass
    return sources


def _staged_universe() -> list | None:
    """Store-relative .md paths of the tree a pre-commit run is about to
    record: the git index — staged additions in, untracked drafts out. A link
    satisfied only by an uncommitted file must fail the gate, or the commit
    ships a broken link to every other machine. None on git trouble (caller
    falls back to the on-disk universe)."""
    r = _git_store("ls-files", "--cached", "-z", "--", "*.md")
    if r.state != "ok":
        return None
    # Same universe as _store_md_files: hidden directories (.agents/rules — the
    # manual's topic files, v18 — .obsidian, .trash) are not pages. Without
    # this, .agents/rules/goals.md made every [[goals]] ambiguous at commit
    # time while the working-tree check stayed clean.
    return [ln for ln in _nul_names(r.stdout)
            if not _not_a_page_dir(tuple(ln.split("/")[:-1]))]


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
    # Generated regions too: their text is the CLI's, not the author's.
    clean = _lintable(_blank_generated(text)).split("\n")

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


# {path: added line numbers} of this run's staged diff (cleared by each gate run).
_ADDED_CACHE: dict = {}


def _staged_added_lines(relp: str) -> set:
    """New-side line numbers the staged diff ADDS to the text page `relp`
    (`*.md` only: every other file is covered by G2 and G3). Read with
    `git diff --cached -U0 --textconv`, so an encrypted page gives plaintext
    hunks; before the first commit every staged line is added. Fails closed:
    a git error, a timeout, or a `Binary files … differ` line (textconv did not
    run) raises StagedTreeError — an unreadable diff is never "no lines"."""
    if not relp.endswith(".md"):
        raise ValueError(f"{relp}: the added-lines check reads text pages (*.md) only")
    if relp in _ADDED_CACHE:
        return _ADDED_CACHE[relp]
    _prefetch_added_lines([relp])
    return _ADDED_CACHE[relp]


def _hunk_lines(out: str) -> set:
    added = set()
    for m in re.finditer(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", out, re.M):
        start = int(m.group(1))
        count = int(m.group(2)) if m.group(2) is not None else 1
        added.update(range(start, start + count))
    return added


def _prefetch_added_lines(paths: list) -> None:
    """`_staged_added_lines` for many pages from one `git diff` per chunk (each
    page's diff runs git-crypt's textconv twice: a commit of many pages must
    not pay a git process per page on top). Fills _ADDED_CACHE for every path,
    or raises StagedTreeError naming the first page whose diff git cannot give."""
    todo = [p for p in dict.fromkeys(paths) if p not in _ADDED_CACHE]
    if not todo:
        return
    # A page HEAD does not have (or every page, before the first commit) adds
    # every line it holds: its staged text says which, with no diff to run.
    head = _head_entries(todo) if _has_head() else {}
    new = [p for p in todo if p not in head]
    if new:
        texts = _staged_texts(new)
        for relp in new:
            text = texts.get(relp)
            _ADDED_CACHE[relp] = set(range(1, len(text.split("\n")) + 1)) if text else set()
    todo = [p for p in todo if p in head]
    for i in range(0, len(todo), 200):
        chunk = todo[i:i + 200]
        r = _run(["git", "-C", str(brain_dir()), "--literal-pathspecs", "diff", "--cached",
                  "-U0", "--textconv", "--no-color", "--no-renames", "--no-ext-diff",
                  "--src-prefix=a/", "--dst-prefix=b/", "--", *chunk], 120)
        if r.state != "ok":
            raise StagedTreeError(f"cannot read the staged diff of {chunk[0]}: "
                                  + _git_failure("diff --cached --textconv", r))
        if re.search(r"^Binary files .* differ$", r.stdout, re.M):
            raise StagedTreeError(f"cannot read the staged diff of {chunk[0]}: git shows a page "
                                  f"as binary (the git-crypt textconv did not run)")
        # One section per file, named by its `+++ b/<path>` line (C-quoted when
        # the path needs it).
        sections: dict = {}
        for sec in re.split(r"(?m)^(?=diff --git )", r.stdout):
            m = re.search(r"^\+\+\+ (.*)$", sec, re.M)
            if m:
                # git ends the line with a tab when the path holds a space
                name = _git_unquote(m.group(1).rstrip("\t"))
                if name.startswith("b/"):
                    sections[name[2:]] = sec
        for relp in chunk:
            if relp in sections:
                _ADDED_CACHE[relp] = _hunk_lines(sections[relp])
                continue
            # No `+++` line: no text change git can show (a mode change, say),
            # or a name this parse missed. Ask git for that page alone, where
            # whatever it prints belongs to it.
            one = _run(["git", "-C", str(brain_dir()), "--literal-pathspecs", "diff", "--cached",
                        "-U0", "--textconv", "--no-color", "--no-renames", "--no-ext-diff",
                        "--", relp], 120)
            if one.state != "ok":
                raise StagedTreeError(f"cannot read the staged diff of {relp}: "
                                      + _git_failure("diff --cached --textconv", one))
            if re.search(r"^Binary files .* differ$", one.stdout, re.M):
                raise StagedTreeError(f"cannot read the staged diff of {relp}: git shows it as "
                                      f"binary (the git-crypt textconv did not run)")
            _ADDED_CACHE[relp] = _hunk_lines(one.stdout)


def _git_unquote(name: str) -> str:
    """A path as git prints it in a diff header: as is, or in C quotes with
    backslash escapes and octal bytes."""
    if not (len(name) >= 2 and name[0] == '"' and name[-1] == '"'):
        return name
    out, body, i = bytearray(), name[1:-1], 0
    esc = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}
    while i < len(body):
        c = body[i]
        if c == "\\" and i + 1 < len(body):
            nxt = body[i + 1]
            if nxt in esc:
                out.append(esc[nxt])
                i += 2
                continue
            if re.match(r"[0-7]{3}", body[i + 1:i + 4]):
                out.append(int(body[i + 1:i + 4], 8))
                i += 4
                continue
        out += c.encode("utf-8")
        i += 1
    return out.decode("utf-8", "replace")


def _state_lint_page(path: Path, staged: bool) -> list:
    """Formatted findings for one page. Under `staged`, only what this commit
    ADDS; otherwise the whole body."""
    r = rel(path)
    if staged:
        added = _staged_added_lines(r)
        if not added:
            return []
        text = _staged_text(r)
        if text is None:
            return []
        hits = _state_lint(text, only_lines=added)
    else:
        try:
            hits = _state_lint(_read_store(path))
        except (OSError, UnicodeDecodeError, StoreLocked):
            return []
    return [f"{r}:{n}: state reading [{rule}] — {why}: {ev!r}. The tracker "
            f"holds the standings; this page holds the design. Cite the id "
            f"without the status, move it under `## Tracker`, or mark a "
            f"genuine citation with {_SL_ESCAPE}"
            for n, rule, ev, why in hits]


def _link_universe(universe: list | None = None) -> tuple:
    """(stems, path_refs) of the files a link may name: `universe` (store-
    relative paths) or the store's markdown files."""
    if universe is None:
        universe = [rel(p) for p in _store_md_files()]
    stems: dict = {}
    path_refs = set()
    for r in universe:
        if not r.endswith(".md"):
            continue
        path_refs.add(r[: -len(".md")])
        stems.setdefault(Path(r).stem, []).append(r)
    return stems, path_refs


def _link_problem(target: str, stems: dict, path_refs: set) -> str | None:
    """Why `[[target]]` does not resolve (broken, or ambiguous by stem), or None."""
    if "/" in target:
        if target not in path_refs:
            return f"broken link [[{target}]] — no such page"
        return None
    hits = stems.get(target, [])
    if not hits:
        return f"broken link [[{target}]] — no such page"
    if len(hits) > 1:
        return (f"ambiguous link [[{target}]] — matches {', '.join(sorted(hits))}; "
                f"use the path form")
    return None


def _link_lint(universe: list | None = None, source: str = "worktree") -> tuple:
    """(errors, warnings) across the store. Deterministic and whole-store:
    inbound links break when a *different* file is deleted or renamed, so
    linting a subset can never vouch for anything. `universe` overrides what
    counts as existing (store-relative paths) — the gate passes the git index,
    and `source="index"` to lint the links of the pages the index holds."""
    stems, path_refs = _link_universe(universe)
    errors, warnings = [], []
    for page in _lint_sources(source):
        r = rel(page.path)
        if r in _LINT_EXEMPT_FILES or r.startswith(tuple(d + "/" for d in _LINT_EXEMPT_DIRS)):
            continue
        for target in sorted(_page_wiki_targets(page)):
            problem = _link_problem(target, stems, path_refs)
            if problem:
                errors.append(f"{r}: {problem}")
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
    if args.to and args.json:
        return _run_read("links", lambda: _links_doc(args.to), lambda d: "", args)
    if args.to:
        # Backlinks: who references this page. Powers the people directory's
        # generated column too (reindex) — this is the on-demand form.
        path = resolve_page(args.to)
        hits = [page_ref(pg) for pg in _backlink_pages(path)]
        print("\n".join(sorted(hits)) or f"(no pages link to {path.stem})")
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
# References between pages: ancestors, cycles and the resolved value of a
# field that has a store-wide default (design M3)
# --------------------------------------------------------------------------

class _RefIndex:
    """Resolves a reference to a page the way the link linter does: a bare
    slug by its (unique) stem, a path form by the path. Ambiguous or missing
    resolves to None, so an ancestor walk stops where a link would be an error."""

    def __init__(self, pages: list):
        self.by_path: dict = {}
        self.by_stem: dict = {}
        for pg in pages:
            self.by_path[rel(pg.path)[: -len(".md")]] = pg
            self.by_stem.setdefault(pg.slug, []).append(pg)

    def resolve(self, ref) -> "Page | None":
        t = _ref_target(str(ref or "")).removesuffix(".md")
        if not t:
            return None
        if "/" in t:
            return self.by_path.get(t)
        hits = self.by_stem.get(t, [])
        return hits[0] if len(hits) == 1 else None

    def parent_of(self, page: "Page") -> "Page | None":
        return self.resolve(page.fields.get("parent"))


def _ancestors(page: "Page", index: _RefIndex) -> list:
    """The pages above `page` through `parent`, nearest first. Cycle-safe: the
    walk stops where it would revisit a page, where `parent` names no page, and
    where its name is ambiguous."""
    chain, seen, cur = [], {page.path}, page
    while True:
        up = index.parent_of(cur)
        if up is None or up.path in seen:
            return chain
        chain.append(up)
        seen.add(up.path)
        cur = up


def _parent_cycles(pages: list) -> list:
    """Every loop in the `parent` graph, each once, as a list of pages starting
    at the loop's smallest path."""
    index = _RefIndex(pages)
    found, reported = [], set()
    for pg in pages:
        pos: dict = {}
        path: list = []
        cur = pg
        while cur is not None and cur.path not in pos:
            pos[cur.path] = len(path)
            path.append(cur)
            cur = index.parent_of(cur)
        if cur is None:
            continue
        loop = path[pos[cur.path]:]
        key = frozenset(p.path for p in loop)
        if key in reported:
            continue
        reported.add(key)
        start = min(range(len(loop)), key=lambda i: rel(loop[i].path))
        found.append(loop[start:] + loop[:start])
    return sorted(found, key=lambda lp: rel(lp[0].path))


def _cycle_errors(pages: list) -> list:
    out = []
    for loop in _parent_cycles(pages):
        names = " → ".join(page_ref(p) for p in loop + [loop[0]])
        out.append(f"{rel(loop[0].path)}: parent cycle: {names} — break it with "
                   f"`brain unset <page> parent`")
    return out


class Resolved(NamedTuple):
    value: object
    source: str         # "default <key>", "brain.toml <key>", "local.toml <key>",
                        # "ancestor <path>", "page" or "flag"
    chain: list         # (label, value text, applies) from the lowest layer up

    @property
    def never(self) -> bool:
        """A 0 from config or a page means "never"; only a flag's 0 is literal."""
        return self.value == 0 and self.source != "flag"


# field -> the config key its default comes from (quiet_days chooses per page)
_FIELD_CONFIG_KEY = {"lead_days": "due.lead_days", "owed_alert_days": "tasks.owed_alert_days",
                     "grace_days": "meetings.grace_days", "review_cycle": "reviews.cycle",
                     "review_anchor": "reviews.anchor"}


def _quiet_config_key(page: "Page") -> str:
    """Which `quiet.*` key governs this page: its status first (blocked pages
    have their own, and nothing overrides it), then its attention."""
    if page.fields.get("status") == "blocked":
        return "quiet.blocked"
    return {"focus": "quiet.focus", "tracking": "quiet.tracking"}.get(
        str(page.fields.get("attention") or ""), "quiet.ordinary")


def _own_field(page: "Page", name: str):
    """The page's own value of a registry field, typed, or None when it is
    absent or malformed (validate_page reports a malformed one)."""
    f = FIELDS_BY_NAME[name]
    v = page.fields.get(name)
    if v is None or isinstance(v, list) or _bad_value(f, v):
        return None
    return int(v) if f.type == "int" else v


def _resolve_field(page: "Page", name: str, cfg: Config, index: _RefIndex,
                   flag=None) -> Resolved:
    """The value in force for `name` on `page` and where it comes from: the
    built-in default, brain.toml, local.toml, the nearest ancestor, the page,
    then a flag, each overriding the one before. The worked cases are in the
    design (M3): an ancestor's `quiet_days` reaches only pages with no
    `attention`, and a blocked page answers to `quiet.blocked` alone."""
    spec = FIELDS_BY_NAME[name]
    chain: list = []
    if name == "quiet_days":
        key = _quiet_config_key(page)
        overridable = key != "quiet.blocked"
        inherit = overridable and not page.fields.get("attention")
    else:
        key = _FIELD_CONFIG_KEY[name]
        overridable, inherit = True, spec.inherits
    layers = [(f"{cfg.source(key)} {key}", cfg[key], cfg.source(key) + " " + key)]
    if inherit:
        for anc in reversed(_ancestors(page, index)):       # farthest first, nearest wins
            v = _own_field(anc, name)
            if v is not None:
                layers.append((f"ancestor {rel(anc.path)}", v, f"ancestor {rel(anc.path)}"))
    if overridable:
        v = _own_field(page, name)
        if v is not None and _field_allowed(spec, page):
            layers.append(("page", v, "page"))
    if flag is not None:
        layers.append(("flag", flag, "flag"))
    win = len(layers) - 1
    for i, (label, val, _) in enumerate(layers):
        chain.append((label, _fmt_value(val), i == win))
    return Resolved(layers[win][1], layers[win][2], chain)


def _label(names: tuple) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


def _field_allowed(f: Field, page: "Page") -> bool:
    """Whether `f` may appear on `page`: its shape tag or its kind."""
    if not f.shapes and not f.kinds:
        return True
    tags = page.fields.get("tags")
    return bool(set(tags if isinstance(tags, list) else []) & set(f.shapes)) \
        or page.fields.get("kind") in f.kinds


def _bad_value(f: Field, v) -> str | None:
    """Why `v` (a parsed frontmatter value) is no good for registry field `f`,
    or None. `me` is the one non-link a reference field accepts, on `subject`."""
    if f.type == "refs":
        if not isinstance(v, list):
            return "must be a list of [[page]] links"
        bad = [x for x in v if not re.fullmatch(r"\[\[[^\]]+\]\]", str(x).strip())]
        return f"item '{bad[0]}' is not a [[wikilink]]" if bad else None
    if isinstance(v, list):
        return "must be a single value, not a list"
    v = str(v)
    if f.type == "int":
        if not re.fullmatch(r"\d+", v) or not f.lo <= int(v) <= f.hi:
            return f"'{v}' is not an integer {f.lo}–{f.hi}"
    elif f.type == "enum":
        if v not in f.choices:
            return f"'{v}' is not one of {list(f.choices)}"
    elif f.type == "pattern":
        if not re.fullmatch(f.pattern, v):
            return f"'{v}' does not match {f.pattern}"
    elif f.type == "date":
        if not is_valid_date(v):
            return f"'{v}' is not an ISO YYYY-MM-DD date"
    elif f.type == "ref":
        if v != "me" and not re.fullmatch(r"\[\[[^\]]+\]\]", v.strip()):
            return f"'{v}' is neither `me` nor a [[wikilink]]"
    return None


def _near_miss(key: str) -> str | None:
    """The registered field a key is probably a typo of: its hyphen form, or a
    close spelling."""
    if "-" in key and key.replace("-", "_") in FIELDS_BY_NAME:
        return key.replace("-", "_")
    near = difflib.get_close_matches(key, list(FIELDS_BY_NAME), n=1, cutoff=0.8)
    return near[0] if near else None


def _field_findings(page: "Page", extra: frozenset, added: set | None,
                    incomplete_ok: bool) -> tuple:
    """(errors, warnings) from the field registry for one page: shape fields on
    the wrong shape or malformed, a series without `with`, a perf-review
    without `due`, near-miss and
    unknown keys, and frontmatter lines nothing could read. `added` is the set
    of new-side line numbers a staged commit adds (None outside the gate): an
    unknown key or an unreadable line is an error only on those lines."""
    errors, warnings = [], []
    r = rel(page.path)
    f = page.fields
    for spec in SHAPE_FIELDS:
        if spec.name not in f:
            continue
        if not _field_allowed(spec, page):
            where = _label(spec.shapes) if spec.shapes else _label(spec.kinds)
            if spec.shapes and spec.kinds:
                where = _label(spec.shapes + spec.kinds)
            errors.append(f"{r}: '{spec.name}' is allowed only on {where} pages")
            continue
        why = _bad_value(spec, f[spec.name])
        if why:
            errors.append(f"{r}: {spec.name} {why}")
    tags = f.get("tags") if isinstance(f.get("tags"), list) else []
    if SERIES_TAG in tags and not incomplete_ok and not f.get("with"):
        errors.append(f"{r}: series without 'with' — a series names the people it is with "
                      f"(brain set {page.slug} with <person>)")
    if PERF_REVIEW_TAG in tags and not incomplete_ok and not f.get("due"):
        errors.append(f"{r}: perf-review without 'due' — a review page is one per review date "
                      f"(brain set {page.slug} due YYYY-MM-DD)")
    for key in page.order:
        if key in FIELDS_BY_NAME or key in extra:
            continue
        near = _near_miss(key)
        if near:
            errors.append(f"{r}: key '{key}' looks like the field '{near}' — did you mean "
                          f"'{near}'? (rename it; a genuinely different field is declared "
                          f"under schema.extra_fields in brain.toml)")
        elif added is not None and page.key_lines.get(key) in added:
            errors.append(f"{r}: unknown key '{key}' — declare it under [schema] "
                          f"extra_fields in brain.toml, or remove it")
        else:
            warnings.append(f"{r}: unknown key '{key}' — declare it under [schema] "
                            f"extra_fields in brain.toml, or remove it")
    for n, text in page.rejects:
        msg = f"{r}:{n}: frontmatter line not understood: {text.strip()!r} (a `key: value` " \
              f"pair, a `- item` under a list key, or a comment)"
        (errors if added is not None and n in added else warnings).append(msg)
    return errors, warnings


def _ref_findings(pages: list, only: str | None = None) -> list:
    """Errors for `with`/`subject` references that resolve to a page that is
    not a person (a missing or ambiguous target is the link lint's error).
    `only`: judge just the page at that store-relative path."""
    index = _RefIndex(pages)
    out = []
    for pg in pages:
        if only is not None and rel(pg.path) != only:
            continue
        for name in ("with", "subject"):
            spec = FIELDS_BY_NAME[name]
            for ref in _ref_values(pg.fields.get(name)):
                if ref.strip() == "me":
                    continue
                target = index.resolve(ref)
                if target is not None and spec.ref not in (target.fields.get("tags") or []):
                    out.append(f"{rel(pg.path)}: '{name}' names [[{_ref_target(ref)}]], "
                               f"which is not a {spec.ref} page (tag {spec.ref})")
    return out


def _extra_fields(cfg: Config | None = None) -> frozenset:
    """The store's `schema.extra_fields`. Writers pass no config: it is read
    from the working tree, quietly (an invalid file means no extras)."""
    if cfg is None:
        try:
            cfg = _load_config()
        except (ConfigUnavailable, StagedTreeError):
            return frozenset()
    return frozenset(cfg["schema.extra_fields"])


# --------------------------------------------------------------------------
# check (Layer 2 — the gate)
# --------------------------------------------------------------------------

def validate_page(page: Page, required_fm: bool, extra: frozenset | None = None,
                  added: set | None = None, incomplete_ok: bool = False) -> tuple:
    """Return (errors, warnings) for one page. `extra` is the store's declared
    extra fields (default: read from brain.toml); `added` the new-side lines a
    staged commit adds, which make unknown keys and unreadable lines errors;
    `incomplete_ok` lets `brain tag` write a series before it has its `with`."""
    errors, warnings = [], []
    r = rel(page.path)
    if not page.has_fm:
        if required_fm:
            errors.append(f"{r}: missing YAML frontmatter block")
        return errors, warnings

    f = page.fields
    fe, fw = _field_findings(page, _extra_fields() if extra is None else extra, added,
                             incomplete_ok)
    errors += fe
    warnings += fw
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
        warnings.append(f"{r}: live goal with no 'due' — due is the end of its "
                        f"horizon (the quarter, half or year)")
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


def _personal_findings(source: str, pages: list) -> tuple:
    """(errors, warnings) for PERSONAL.md, the owner's standing instructions:
    present, small (it is always loaded), no frontmatter. Its links are checked
    with every other page's (_lint_sources). `source` is the tree judged."""
    if source == "index":
        # Strict: a git failure must not pass for "missing" (raises
        # StagedTreeError, which cmd_check reports as an error).
        text = _staged_text(PERSONAL_FILE)
    else:
        try:
            text = _read_store((brain_dir() / PERSONAL_FILE))
        except FileNotFoundError:
            text = None
        except (OSError, UnicodeDecodeError, StoreLocked) as e:
            return [f"{PERSONAL_FILE}: cannot be read: {e}"], []
    if text is None:
        return [], [f"{PERSONAL_FILE}: missing — `brain sync` creates it from the template; "
                    f"it holds your own standing instructions to agents"]
    errors, warnings = [], []
    size = len(text.encode("utf-8"))
    if size > PERSONAL_MAX_BYTES:
        warnings.append(f"{PERSONAL_FILE}: {size} bytes (> {PERSONAL_MAX_BYTES}) — it is "
                        f"loaded in every session; keep the instructions short and link "
                        f"to pages for facts")
    if text.startswith("---\n"):
        errors.append(f"{PERSONAL_FILE}: has YAML frontmatter — it is instructions, not a "
                      f"page: remove the block")
    return errors, warnings


def _config_tracking_warning() -> str | None:
    """A brain.toml that exists but git would not carry to other machines."""
    if not (brain_dir() / BRAIN_TOML).is_file() or not (brain_dir() / ".git").exists():
        return None
    if _git_store("ls-files", "--error-unmatch", "--", BRAIN_TOML).returncode == 0:
        return None
    ignored = _git_store("check-ignore", "-q", "--", BRAIN_TOML).returncode == 0
    return (f"{BRAIN_TOML}: {'ignored by .gitignore' if ignored else 'untracked'} — commit it "
            f"(brain commit {BRAIN_TOML}), or other machines keep the defaults")


# --------------------------------------------------------------------------
# The encryption rules (§D7 "The rules"): G1–G7 in the gate, P1 at push,
# `encrypt --status --deep` over a whole repository. Every refusal names the
# path or the source; every check fails closed.
# --------------------------------------------------------------------------

G2_PLAINTEXT = ("staged in plaintext — every file but .gitattributes, .gitignore and "
                ".git-crypt/ is encrypted")
G2_MODE = "not a regular file (symlinks and submodules are not stored)"
G3_FAILS = "does not decrypt (tampered, or written by a locked checkout)"
G3_TWICE = "encrypted twice — run `brain encrypt --unlock`, then add it again"
# git takes a zero-byte working file whose blob is not the empty blob (an
# encrypted empty file is 22 bytes) as changed on every look: `git stash
# create`, and with it every true `git merge`, then fails.
G3_EMPTY = ("empty — an encrypted empty file looks changed to git forever (and breaks `git "
            "merge`): give it a line (`brain normalize` fills an empty `.gitkeep`)")
G4_FIXED = "must equal the bytes brain writes — run `brain sync`"
G6_MESSAGE = ("commit messages are generated: run `brain commit` without -m; the narrative "
              "goes in --log")
G7_MARKERS = "unresolved conflict markers"
CONFLICT_MARKERS = ("<<<<<<< ", ">>>>>>> ")
_REGULAR = ("100644", "100755")


def _decrypt_problems(pairs: list) -> dict:
    """{(oid, path): G3 message} for each (oid, path) of an encrypted blob that does
    not decrypt, decrypts to ciphertext (encrypted twice) or to nothing. Up to
    _DECRYPT_WORKERS at a time; the ones that do decrypt are cached."""
    def one(oid, path):
        try:
            return None if _decrypt(oid, path, None) else G3_EMPTY
        except BlobError as e:
            return G3_TWICE if "still ciphertext" in str(e) else G3_FAILS
    out = {}
    if not pairs:
        return out
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415
    with ThreadPoolExecutor(max_workers=min(_DECRYPT_WORKERS, len(pairs))) as pool:
        results = list(pool.map(lambda pr: one(*pr), pairs))
    for pair, why in zip(pairs, results):
        if why:
            out[pair] = why
    return out


def _fixed_problems(entries: dict, raw: dict) -> list:
    """G4 over the index: `.gitattributes` and `.gitignore` staged with
    today's fixed bytes; `.git-crypt/` holding only git-crypt's
    `.gitattributes` and `keys/default/0/<40 hex>.gpg` OpenPGP messages."""
    errs = []
    try:
        expected = {".gitattributes": GITATTRIBUTES.encode("utf-8"),
                    ".gitignore": _fixed_gitignore()}
    except ConfigUnavailable as e:
        return [str(e)]
    for path, want in expected.items():
        ent = entries.get(path)
        if ent is None or ent[0] not in _REGULAR or raw.get(ent[1]) != want:
            errs.append(f"{path}: {G4_FIXED}")
    for path, (mode, oid) in sorted(entries.items()):
        if not path.startswith(CRYPT_DIR + "/"):
            continue
        data = raw.get(oid, b"")
        if path == f"{CRYPT_DIR}/.gitattributes":
            if data != GITCRYPT_ATTRIBUTES:
                errs.append(f"{path}: {G4_FIXED}")
        elif not _KEY_FILE_RE.fullmatch(path) or mode not in _REGULAR:
            errs.append(f"{path}: .git-crypt/ holds only git-crypt's .gitattributes and "
                        f"keys/default/0/<fingerprint>.gpg — remove it (git rm --cached)")
        elif not data or data[0] < 0x80:
            errs.append(f"{path}: not an OpenPGP message (a key file git-crypt writes starts "
                        f"with an OpenPGP packet) — remove it (git rm --cached)")
    return errs


def _attribute_sources() -> list:
    """G5: every attribute source besides the root `.gitattributes` and
    `.git-crypt/.gitattributes` that git would read — another `.gitattributes`
    in the index or the working tree (names compared case-folded: a
    case-insensitive filesystem reads `sub/.GitAttributes` too), an attribute
    line in info/attributes, `attr.tree`, `GIT_ATTR_SOURCE`. Each finding names
    its source."""
    found = []
    allowed = {".gitattributes", f"{CRYPT_DIR}/.gitattributes"}
    name = ".gitattributes"

    def other(relp: str) -> bool:
        head, _, base = relp.rpartition("/")
        return base.casefold() == name and f"{head}/{name}".lstrip("/") not in allowed

    seen = set()
    r = _git_store("ls-files", "-z", "--cached")
    if r.state != "ok":
        found.append(f"cannot list the index to look for attribute sources: "
                     f"{_git_failure('ls-files', r)}")
    for relp in r.stdout.split("\0") if r.state == "ok" else ():
        if relp and other(relp):
            seen.add(relp)
            found.append(f"{relp}: an attribute file besides the root .gitattributes (in the "
                         f"index) — it can switch encryption off; remove it")
    store = brain_dir()
    for root, dirs, files in os.walk(store):
        dirs[:] = [d for d in dirs if not (root == str(store) and d == ".git")]
        for f in files:
            relp = os.path.relpath(os.path.join(root, f), store).replace(os.sep, "/")
            if other(relp) and relp not in seen:
                found.append(f"{relp}: an attribute file besides the root .gitattributes (in the "
                             f"working tree) — it can switch encryption off; remove it")
    r = _git_store("rev-parse", "--git-path", "info/attributes")
    if r.state != "ok":
        found.append(f"cannot locate info/attributes: {_git_failure('rev-parse', r)}")
    else:
        info = Path(r.stdout.strip())
        info = info if info.is_absolute() else store / info
        try:
            lines = info.read_text(encoding="utf-8", errors="replace").splitlines()
        except FileNotFoundError:
            lines = []
        except OSError as e:
            lines = [f"(unreadable: {e})"]
        if any(ln.strip() and not ln.lstrip().startswith("#") for ln in lines):
            found.append(f"{info}: info/attributes holds an attribute line — it can switch "
                         f"encryption off; empty it (comments only)")
    r = _git_store("config", "--get", "attr.tree")
    if r.returncode == 0:
        found.append(f"attr.tree is set ({r.stdout.strip()}) — it makes git read attributes "
                     f"from another tree; unset it (git config --unset attr.tree)")
    elif r.returncode != 1:
        found.append(f"cannot tell whether attr.tree is set: {_git_failure('config', r)}")
    if os.environ.get("GIT_ATTR_SOURCE"):
        found.append("GIT_ATTR_SOURCE is set — it makes git read attributes from another tree; "
                     "unset it")
    return found


def _gate_encryption() -> list:
    """G2–G5 on the index, from raw bytes and `_blobs` (G1, the state, is the
    caller's). An empty list means every rule holds."""
    try:
        entries = _index_entries()
    except StagedTreeError as e:
        return [f"cannot read the index: {e}"]
    regular = [(oid, p) for p, (mode, oid) in entries.items() if mode in _REGULAR]
    try:
        raw = _raw_blobs(regular)
    except GitReadError as e:
        return [f"cannot read the staged blobs: {e}"]
    errs = []
    for path, (mode, oid) in sorted(entries.items()):
        if mode not in _REGULAR:
            errs.append(f"{path}: {G2_MODE}")
        elif not _is_plaintext_path(path) and not raw[oid].startswith(CRYPT_HEADER):
            errs.append(f"{path}: {G2_PLAINTEXT}")
    try:
        head = _head_entries(list(entries))
    except StagedTreeError as e:
        return errs + [f"cannot read HEAD: {e}"]
    changed = [(oid, path) for path, (mode, oid) in sorted(entries.items())
               if mode in _REGULAR and not _is_plaintext_path(path)
               and head.get(path) != oid and raw[oid].startswith(CRYPT_HEADER)]
    for (_, path), why in sorted(_decrypt_problems(changed).items(), key=lambda kv: kv[0][1]):
        errs.append(f"{path}: {why}")
    errs += _fixed_problems(entries, raw)
    errs += _attribute_sources()
    return errs


def _marker_findings(relp: str, text: str, lines=None) -> bool:
    """True when a line of `text` (only the 1-based `lines`, when given)
    starts with a conflict marker. Split on `\n` only, as git numbers lines:
    `str.splitlines` also breaks at U+2028, form feed and the like, which
    would shift git's numbers past the marker."""
    split = text.split("\n")
    nums = range(1, len(split) + 1) if lines is None else lines
    return any(0 < n <= len(split) and split[n - 1].startswith(CONFLICT_MARKERS) for n in nums)


def _staged_marker_errors() -> list:
    """G7 on a commit: the added lines of every staged text page (`*.md`)."""
    errs = []
    pages = [relp for relp, status in sorted(_staged_changes().items())
             if status in "AMT" and relp.endswith(".md")]
    _prefetch_added_lines(pages)
    texts = _staged_texts(pages)
    for relp in pages:
        text = texts.get(relp)
        if text is not None and _marker_findings(relp, text, _staged_added_lines(relp)):
            errs.append(f"{relp}: {G7_MARKERS}")
    return errs


def _worktree_marker_errors() -> list:
    """G7 in `brain check`: whole pages."""
    errs = []
    for path in _store_md_files():
        try:
            text = _read_store(path)
        except (OSError, UnicodeDecodeError, StoreLocked):
            continue
        if _marker_findings(rel(path), text):
            errs.append(f"{rel(path)}: {G7_MARKERS}")
    return errs


def _message_text(text: str) -> str:
    """A commit message as G6 judges it: trailing blank lines removed, nothing
    else (comment lines are kept: git may store them)."""
    lines = text.split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines)


def _g6_ok(text: str) -> bool:
    return is_generated_message(_message_text(text))


def _check_commit_msg(path: str) -> int:
    """G6, the commit-msg hook: in every state, nothing else."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")   # git's message file
    except OSError as e:
        print(f"error: cannot read the commit message ({e})", file=sys.stderr)
        return 1
    if _g6_ok(text):
        return 0
    print(f"error: {G6_MESSAGE}", file=sys.stderr)
    return 1


GATE_MARK = "brain-gate:"
_ZERO_ID = re.compile(r"^0+$")


def _object_types(oids: list) -> dict:
    """{oid: type} from one `git cat-file --batch-check` (GitReadError on failure)."""
    ids = list(dict.fromkeys(oids))
    if not ids:
        return {}
    r = _run(["git", "-C", str(brain_dir()), "cat-file", "--batch-check"],
             input_text="\n".join(ids) + "\n")
    if r.state != "ok":
        raise GitReadError(f"git cat-file --batch-check: {r.detail}")
    out = {}
    for ln in r.stdout.splitlines():
        parts = ln.split()
        if len(parts) >= 2:
            out[parts[0]] = parts[1]
    missing = [i for i in ids if i not in out]
    if missing:
        raise GitReadError(f"git cat-file --batch-check: no answer for {missing[0]}")
    return out


def _range_objects(rng: list) -> list:
    """(oid, path) of every blob `git rev-list --objects <rng>` lists."""
    r = _run(["git", "-C", str(brain_dir()), "rev-list", "--objects", *rng])
    if r.state != "ok":
        raise GitReadError(f"git rev-list --objects: {_git_failure('rev-list', r)}")
    objs = []
    for ln in r.stdout.splitlines():
        oid, sep, path = ln.partition(" ")
        if sep and path:
            objs.append((oid, path))
    types = _object_types([o for o, _ in objs])
    return [(o, p) for o, p in objs if types.get(o) == "blob"]


def _introducing_commits(rng: list) -> dict:
    """{blob oid: the first commit in `rng` (oldest first) whose diff adds it}."""
    r = _run(["git", "-C", str(brain_dir()), "log", "--reverse", "--raw", "-z", "--root",
              "--no-renames", "--abbrev=40", "--format=%x01%H%x00", *rng], binary=True)
    out = {}
    if r.state != "ok":
        return out
    for rec in r.stdout.split(b"\x01")[1:]:
        sha, _, rest = rec.partition(b"\0")
        for _s, _old, new, _p in _parse_raw(rest):
            out.setdefault(new, sha.decode("ascii", "replace"))
    return out


def _blob_findings(rng: list) -> list:
    """P1 (3) over the blobs of `rng`: each is ciphertext that decrypts, a
    released form of a fixed file (RELEASED_FIXED), or an OpenPGP key file
    under `.git-crypt/keys/default/0/`. ["<commit> <path>: <why>"]."""
    blobs = _range_objects(rng)
    raw = _raw_blobs(blobs)
    bad, enc = [], []
    for oid, path in blobs:
        data = raw[oid]
        if path in RELEASED_FIXED:
            if oid not in RELEASED_FIXED[path]:
                bad.append((oid, path, "not a released form of this fixed file"))
        elif _KEY_FILE_RE.fullmatch(path) and data and data[0] >= 0x80:
            continue
        elif data.startswith(CRYPT_HEADER):
            enc.append((oid, path))
        else:
            bad.append((oid, path, "not ciphertext"))
    # Keyed by (blob, path): another commit's good blob at the same path is
    # not named.
    short = {G3_FAILS: "does not decrypt", G3_TWICE: "encrypted twice", G3_EMPTY: "empty"}
    bad += [(oid, path, short[why]) for (oid, path), why in _decrypt_problems(enc).items()]
    if not bad:
        return []
    intro = _introducing_commits(rng)
    tip = next((a for a in rng if not a.startswith("-")), "?")
    return [f"{intro.get(oid, tip)} {path}: {why}" for oid, path, why in bad]


def _message_findings(rng: list) -> list:
    """P1 (4) over the commits of `rng`: ["<commit>: commit message is not generated"]."""
    r = _run(["git", "-C", str(brain_dir()), "log", "--format=%x01%H%x00%B", *rng])
    if r.state != "ok":
        raise GitReadError(f"git log: {_git_failure('log', r)}")
    out = []
    for rec in r.stdout.split("\x01")[1:]:
        sha, _, body = rec.partition("\0")
        # git log ends each body with one newline of its own
        if not _g6_ok(body):
            out.append(f"{sha}: commit message is not generated")
    return out


def _has_object(oid: str) -> bool:
    return _git_store("cat-file", "-e", oid).returncode == 0


def _pre_push(remote: str, lines: list) -> list:
    """P1 (§D7 "Pre-push") for git's pre-push lines; the refusal lines, each
    starting with `brain-gate:` (empty when the push may go)."""
    st = _crypt_state(hooks=False)
    if st.state == "locked":
        return [f"{GATE_MARK} store is locked (git-crypt): nothing is pushed from a locked "
                f"checkout"]
    if st.state != "unlocked":
        return [f"{GATE_MARK} this store is not encrypted: nothing is pushed from it"]
    out = []
    for ln in lines:
        parts = ln.split()
        if len(parts) != 4:
            continue
        local_ref, local, remote_ref, remote_oid = parts
        if _ZERO_ID.match(local):
            continue                        # a deletion sends nothing
        if not remote_ref.startswith("refs/heads/"):
            out.append(f"{GATE_MARK} {remote_ref}: only branches are pushed")
            continue
        rng = [local, "--not"]
        if not _ZERO_ID.match(remote_oid) and _has_object(remote_oid):
            rng.append(remote_oid)
        rng.append(f"--remotes={remote}")
        try:
            out += [f"{GATE_MARK} {f}" for f in _blob_findings(rng)]
            out += [f"{GATE_MARK} {f}" for f in _message_findings(rng)]
        except GitReadError as e:
            out.append(f"{GATE_MARK} {remote_ref}: cannot check what would be pushed: {e}")
    return out


def _deep_findings() -> list:
    """`encrypt --status --deep`: P1's blob check over every local ref
    (refs/stash and refs/notes/* included), its message check over branches
    and remote-tracking refs, plus G5. One walk per ref, excluding the refs
    already walked, so each finding names the ref it came from."""
    r = _git_store("for-each-ref", "--format=%(refname)")
    if r.state != "ok":
        return [f"{GATE_MARK} cannot list the refs: {_git_failure('for-each-ref', r)}"]
    refs = [x for x in r.stdout.splitlines() if x]
    out, walked, msg_walked = [], [], []
    for ref in refs:
        try:
            out += [f"{GATE_MARK} {ref}: {f}"
                    for f in _blob_findings([ref, "--not", *walked] if walked else [ref])]
            if ref.startswith(("refs/heads/", "refs/remotes/")):
                rng = [ref, "--not", *msg_walked] if msg_walked else [ref]
                out += [f"{GATE_MARK} {ref}: {f}" for f in _message_findings(rng)]
                msg_walked.append(ref)
        except GitReadError as e:
            out.append(f"{GATE_MARK} {ref}: cannot be read: {e}")
        walked.append(ref)
    out += [f"{GATE_MARK} {f}" for f in _attribute_sources()]
    return out


def cmd_check(args) -> int:
    if getattr(args, "commit_msg", None) is not None:
        return _check_commit_msg(args.commit_msg)
    if getattr(args, "pre_push", None) is not None:
        refusals = _pre_push(args.pre_push[0], sys.stdin.read().splitlines())
        for line in refusals:
            print(line, file=sys.stderr)
        return 1 if refusals else 0
    _ADDED_CACHE.clear()
    # G1: only an unlocked store is checked (and committed); a directory that is
    # no git repository at all is judged as before (nothing can commit from it).
    st = _crypt_state()
    if st.state in ("locked", "plain"):
        print(f"error: {_state_message(st)}", file=sys.stderr)
        print("brain check: 1 error(s)", file=sys.stderr)
        return 1
    if args.staged:
        _refuse_test_clock()
        # G2–G5 first, on raw bytes: when any fails, the content checks below
        # would read ciphertext, so the gate reports these and stops.
        crypt_errs = _gate_encryption() if st.state == "unlocked" else []
        if crypt_errs:
            for e in crypt_errs:
                print(f"error: {e}", file=sys.stderr)
            print(f"brain check: {len(crypt_errs)} error(s)", file=sys.stderr)
            return 1
        paths = _staged_pages()
    elif args.paths:
        paths = [Path(p) for p in args.paths]
    else:
        paths = all_pages()

    required_buckets = set(REQUIRED_BUCKETS)
    synced = store_version() == TEMPLATE_VERSION
    all_errors, all_warnings = [], []
    # The config is judged first and on every run, explicit paths included:
    # what it declares (extra fields) decides how the pages are read. Under
    # --staged it is the blob the commit records, a staged deletion meaning "no
    # config". An unreadable file is an error, never silently the defaults.
    source = "index" if args.staged else "worktree"
    cfg = _default_config()
    try:
        cfg = _load_config(source)
        all_errors += cfg.errors
        all_warnings += cfg.local_errors + cfg.warnings
        if not args.staged:
            tracking = _config_tracking_warning()
            if tracking:
                all_warnings.append(tracking)
    except ConfigUnavailable as e:
        all_errors.append(str(e))
    except StagedTreeError as e:
        all_errors.append(f"cannot read the staged tree: {e}")
    extra = frozenset(cfg["schema.extra_fields"])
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
        try:
            blob = _staged_text(str(relp)) if args.staged else None
            page = parse_page(path, blob)
            errs, warns = validate_page(
                page, required_fm=(bucket in required_buckets and not nested), extra=extra,
                added=_staged_added_lines(str(relp)) if args.staged else None)
        except StagedTreeError as e:
            all_errors.append(f"cannot read the staged tree: {e}")
            continue
        except StoreLocked:
            all_errors.append(f"{relp}: still ciphertext — run `brain encrypt --unlock`")
            continue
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
        try:
            state = _state_lint_page(path, staged=bool(args.staged))
        except StagedTreeError as e:
            all_errors.append(f"cannot read the staged tree: {e}")
            continue
        if args.staged:
            errs = errs + state
        else:
            warns = warns + state
        # Dated milestones: a line that starts like a date but is not
        # `- [ ] YYYY-MM-DD — <text>` would be silently ignored by every date
        # reader. On a line this commit adds it is an error; elsewhere a warning.
        if page.has_fm and page.fields.get("kind") in WORK_KINDS:
            try:
                mtext = blob if blob is not None else _read_text_or_none(path)
                added = _staged_added_lines(str(relp)) if args.staged else None
            except (StagedTreeError, ConfigUnavailable) as e:
                all_errors.append(str(e))
                continue
            for lineno, why in _milestone_findings(mtext or ""):
                msg = f"{relp}:{lineno}: {why}"
                if added is not None and lineno in added:
                    errs = errs + [msg]
                else:
                    warns = warns + [msg]
        all_errors += errs
        all_warnings += warns

    # v16: raw/ is immutable — the manual said so from the start, and nothing
    # enforced it. In-place modification is refused; adding a capture and
    # moving a mis-filed note OUT (brain mv … --event: a delete here) are not.
    # A file under raw/inbox/ is added and deleted, never edited: this same rule.
    # G7: no conflict marker is committed (the added lines of every staged text
    # page; whole pages in a plain `check`), and G5 in a plain `check`.
    try:
        if args.staged:
            all_errors += _staged_marker_errors()
        elif not args.paths and st.state == "unlocked":
            all_errors += _worktree_marker_errors() + _attribute_sources()
        elif not args.paths:
            all_errors += _worktree_marker_errors()
    except StagedTreeError as e:
        all_errors.append(f"cannot read the staged tree: {e}")
    if args.staged:
        try:
            all_errors += [
                f"{m}: raw/ is immutable — captured inputs are never edited. Restore "
                f"it (git -C {_store_arg()} restore --staged --worktree {m}) and record "
                f"the correction on the page that compiles it"
                for m in _staged_raw_modifications()]
        except StagedTreeError as e:
            all_errors.append(f"cannot read the staged tree: {e}")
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
            pages_here = [pg for pg in _pages_at(source) if pg.has_fm]
            all_errors += _cycle_errors(pages_here)
            all_errors += _horizon_errors(pages_here)
            all_errors += _ref_findings(pages_here)
            v20_errs, v20_warns = _v20_findings(pages_here, bool(args.staged))
            all_errors += v20_errs
            all_warnings += v20_warns
            perrs, pwarns = _personal_findings(source, pages_here)
            all_errors += perrs
            all_warnings += pwarns
            # v21: store modules (modules/*.toml) validate against the same pages
            all_errors += _module_findings(source, pages_here, cfg)
            # v22: the inbox's one-file captures
            ierrs, iwarns = _inbox_findings(bool(args.staged))
            all_errors += ierrs
            all_warnings += iwarns
            claimed = _claims(pages_here)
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
        # The version guard judges what the commit records: a failed read is
        # "unknown" here, and the guard's HEAD and working copies still count.
        try:
            text = _staged_text(VERSION_FILE)
        except StagedTreeError:
            text = None
    else:
        f = brain_dir() / VERSION_FILE
        try:
            text = _read_store(f) if f.exists() else None
        except (OSError, UnicodeDecodeError, StoreLocked):
            text = None
    return _parse_version(text)


def _stamp_is_ciphertext() -> bool:
    """The working stamp is still ciphertext (a locked checkout): its version
    is unknown here, not missing."""
    try:
        with open(brain_dir() / VERSION_FILE, "rb") as f:   # 10 bytes: the header test only
            return f.read(len(CRYPT_HEADER)) == CRYPT_HEADER
    except OSError:
        return False


def _head_store_version() -> int | None:
    """The stamp HEAD records (None before the first commit or when unstamped)."""
    if not _has_head():
        return None
    try:
        return _parse_version(_head_text(VERSION_FILE))
    except GitReadError:
        return None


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
            f"restore it (git -C {_store_arg()} restore --staged --worktree {VERSION_FILE})")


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
    if sv is not None:
        shown = f"v{sv}"
    else:
        shown = "unknown (locked)" if _stamp_is_ciphertext() else "unstamped"
    print(f"cli v{TEMPLATE_VERSION}, store {shown}")
    return 0 if sv == TEMPLATE_VERSION else 1


def _staged_raw_modifications() -> list:
    """Store-relative raw/ paths the staged diff modifies in place."""
    r = _git_store("diff", "--cached", "--name-only", "-z", "--diff-filter=M", "--", "raw/")
    if r.state != "ok":
        raise StagedTreeError(_git_failure("diff --cached", r))
    return _nul_names(r.stdout)


def _staged_pages() -> list:
    r = _git_store("diff", "--cached", "--name-only", "-z", "--diff-filter=ACM")
    if r.state != "ok":
        return all_pages()
    return [brain_dir() / x for x in _nul_names(r.stdout) if x.endswith(".md")]


# --------------------------------------------------------------------------
# reindex
# --------------------------------------------------------------------------


def _select_quarter(pages: list) -> list:
    return [p for p in pages if _horizon_of(p) == "quarter"]


def _select_horizon(pages: list) -> list:
    """Goals planned beyond the quarter, and every goal below one (so a year
    goal shows the quarter goals that serve it)."""
    keep = {p.slug for p in pages if _horizon_of(p) != "quarter"}
    grew = True
    while grew:
        grew = False
        for p in pages:
            if p.slug not in keep and _parent_slug(p) in keep:
                keep.add(p.slug)
                grew = True
    return [p for p in pages if p.slug in keep]


# (title, buckets, statuses, selector): the selector narrows a section's candidate
# pages (None = all of them).
SECTIONS = [
    ("Goals (this quarter)", ["goals"], ["idea", "planned", "active", "blocked"],
     _select_quarter),
    ("Horizon (beyond the quarter)", ["goals"], ["idea", "planned", "active", "blocked"],
     _select_horizon),
    ("Areas (ongoing)", ["areas"], None, None),
    ("Projects (end-stated)", ["projects"], ["idea", "planned", "active", "blocked"], None),
    ("Maps of Content", ["mocs"], None, None),
    ("Resources", ["resources"], None, None),
    # archive/ pages belong here whatever their status says (`mv` warns on the
    # mismatch; a page that is invisible in every section would be worse).
    ("Archive", ["goals", "projects", "areas", "mocs", "resources", "archive"],
     ["done", "archived"], None),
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
    # No quiet marker: index.md is committed, so it must not depend on the date
    # or the config (quiet is `brain day`'s and `brain review`'s to say).
    pad = "  " * indent
    return f"{pad}- [[{page_ref(page, ambiguous)}]] — `{status}`{mark} — {summary}"


# _directory_render / _meetings_render: read the MOC from the working tree.
_UNREAD = object()


def _reindex_render(pages_by_bucket: dict, index_text: str | None, moc_texts: dict | None,
                    dup: frozenset) -> tuple:
    """(new index.md text, slugs without a summary, [(path, new, old)] of the
    directory MOCs whose generated part changes), from parsed pages and the
    current texts: the working tree's (`moc_texts` None) or the staged tree's."""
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

    blocks = []
    for title, buckets, statuses, select in SECTIONS:
        lines = [f"## {title}", ""]
        # Candidate pages for this section, and the set of slugs present, so a
        # child whose parent is filtered out still appears (as a top-level line).
        candidates = [pg for b in buckets for pg in pages_by_bucket.get(b, [])
                      if in_section(pg, statuses, b)]
        if select is not None:
            candidates = select(candidates)
        present = {pg.slug for pg in candidates}
        for page in candidates:
            if not page.fields.get("summary"):
                missing_summary.append(page.slug)
        emitted = 0
        for page in candidates:
            parent = _parent_slug(page)
            if parent and parent in present:
                continue  # emitted under its parent below
            emitted += 1

            def emit(pg, depth, seen):
                lines.append(_index_line(pg, indent=depth, ambiguous=dup))
                for child in candidates:
                    if _parent_slug(child) == pg.slug and child.path not in seen:
                        emit(child, depth + 1, seen | {child.path})
            emit(page, 0, {page.path})
        if emitted == 0:
            lines.append("_(none)_")
        blocks.append("\n".join(lines))

    generated = f"{GEN_BEGIN}\n\n" + "\n\n".join(blocks) + f"\n\n{GEN_END}"

    if index_text is not None:
        text = index_text
    else:
        text = "# Index — Brain Store\n\nMaster catalog. One line per page.\n\n**▶ Current focus:** [[now]]\n\n"

    if GEN_BEGIN in text and GEN_END in text:
        pre = text.split(GEN_BEGIN)[0].rstrip("\n")
        post = text.split(GEN_END, 1)[1].lstrip("\n")
        new = pre + "\n\n" + generated + ("\n\n" + post if post.strip() else "\n")
    else:
        new = text.rstrip("\n") + "\n\n" + generated + "\n"

    all_parsed = [pg for pages in pages_by_bucket.values() for pg in pages]
    def old(moc):
        return _UNREAD if moc_texts is None else moc_texts.get(moc)
    directories = [d for moc, tag in DIRECTORIES
                   if (d := _directory_render(all_parsed, moc, tag, dup, old(moc)))
                   and d[1] != d[2]]
    meetings_moc = _meetings_render(all_parsed, dup, old(MEETINGS_MOC))
    if meetings_moc is not None and meetings_moc[1] != meetings_moc[2]:
        directories.append(meetings_moc)

    return new, missing_summary, directories


def cmd_reindex(args) -> int:
    if getattr(args, "staged", False):
        return _reindex_staged()
    index = brain_dir() / "index.md"
    pages_by_bucket = {b: [parse_page(p) for p in bucket_pages(b)] for b in
                       REQUIRED_BUCKETS + OPTIONAL_BUCKETS}
    new, missing_summary, directories = _reindex_render(
        pages_by_bucket, _read_store(index) if index.exists() else None, None, _dup_stems())

    if args.check:
        stale = []
        if not (index.exists() and _read_store(index) == new):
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
        print(f"refreshed {rel(path)}" if rel(path) == MEETINGS_MOC
              else f"refreshed 'Where they appear' in {rel(path)}")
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
                      ambiguous: frozenset = frozenset(), old=_UNREAD) -> tuple | None:
    """(path, new_text, old_text) for a directory MOC with the 'Where they
    appear' column recomputed — in EVERY table that carries one, since the
    manual sanctions grouping entries into several tables. None when there is
    nothing to do (no such file, no such column, or an unreadable file)."""
    ppath = brain_dir() / moc
    if old is _UNREAD:
        try:
            old = _read_store(ppath)
        except (FileNotFoundError, UnicodeDecodeError, StoreLocked, OSError):
            return None
    if old is None:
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
    directory_mocs = {m for m, _ in DIRECTORIES} | {MEETINGS_MOC}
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


def _meetings_render(pages: list, ambiguous: frozenset = frozenset(),
                     old=_UNREAD) -> tuple | None:
    """(path, new_text, old_text) for `mocs/meetings.md` with its generated region
    rewritten: one line per series (its title through an alias, who it is with, the
    cadence, the last and the next meeting). It depends on the pages alone, never
    on the date, so a committed copy does not go stale overnight. None when the
    file or its region is missing."""
    ppath = brain_dir() / MEETINGS_MOC
    if old is _UNREAD:
        try:
            old = _read_store(ppath)
        except (FileNotFoundError, UnicodeDecodeError, StoreLocked, OSError):
            return None
    if old is None or GEN_BEGIN not in old or GEN_END not in old:
        return None
    fm_pages = [p for p in pages if p.has_fm]
    index = _RefIndex(fm_pages)
    cfg = _default_config()
    lines = []
    series = sorted((p for p in fm_pages if has_tag(p, SERIES_TAG)),
                    key=lambda p: (str(p.fields.get("title") or p.slug).lower(), rel(p.path)))
    for s in series:
        st = _series_state(s, fm_pages, cfg, index)
        title = re.sub(r"[|\]\[]", " ", str(s.fields.get("title") or s.slug)).strip()
        who = ", ".join(f"[[{page_ref(p, ambiguous)}]]" for p in st["people"]) or "—"
        status = s.fields.get("status")
        bits = [f"with {who}", str(s.fields.get("cadence") or "no cadence"),
                f"last {st['last'] or '—'}", f"next {st['next'] or '—'}"]
        if status != "active":
            bits.append(str(status))
        lines.append(f"- [[{page_ref(s, ambiguous)}|{title}]] — " + " · ".join(bits))
    body = "\n".join(lines) if lines else "_(no series)_"
    pre = old.split(GEN_BEGIN)[0]
    post = old.split(GEN_END, 1)[1]
    return ppath, f"{pre}{GEN_BEGIN}\n\n{body}\n\n{GEN_END}{post}", old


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


def _stale_paths(days: int, include_all: bool) -> set:
    """`q --stale DAYS`: the pages quiet for more than DAYS by the activity
    clock, the flag standing in for every threshold. Live work only, unless
    `include_all`; a live goal matches when it stalls by DAYS (it and every
    live child), the way goals are judged everywhere."""
    cfg = _config_or_defaults()
    pages = []
    for path in all_pages():
        try:
            pg = parse_page(path)
        except (OSError, UnicodeDecodeError):
            continue
        if pg.has_fm:
            pages.append(pg)
    as_of = _today()
    act = _activity(pages, cfg, as_of, budget=None)
    warning = _clock_warning(act)
    if warning:
        print(warning, file=sys.stderr)
    qctx = {"activity": act, "pages": pages, "index": _RefIndex(pages), "flag": days,
            "stall_flag": days, "as_of": as_of}
    out = set()
    for p in pages:
        if is_live_work(p):
            if _quiet(p, cfg, as_of, qctx).over:
                out.add(p.path)
        elif include_all:
            eff = _effective_activity(p, act, pages)
            if eff and (as_of - datetime.date.fromisoformat(eff[0])).days > days:
                out.add(p.path)
    return out


def cmd_query(args) -> int:
    now = today()
    stale = _stale_paths(args.stale, args.all) if args.stale is not None else None

    near: dict = {}
    limit = (_today() + datetime.timedelta(days=args.due_within)).isoformat() \
        if args.due_within is not None else None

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
        if limit is not None:
            if f.get("status") in ("done", "archived"):
                continue
            due = f.get("due")
            dates = ([str(due)] if due and is_valid_date(str(due)) else []) \
                + [d for d, _ in _dated_milestones(page)]
            dates = [d for d in dates if now <= d <= limit]
            if not dates:
                continue
            near[page.path] = min(dates)
        if args.unverified is not None:
            if not is_live_work(page):
                continue
            d = days_since(f.get("verified") or "")
            if d is not None and d <= args.unverified:
                continue
        # Staleness only means something for live work (unless --all). Without
        # that a `done` page and a people directory dominate the results, which
        # is how --stale came to return 2/3 noise.
        if stale is not None and page.path not in stale:
            continue
        rows.append(page)

    rows.sort(key=lambda p: (near.get(p.path) or p.fields.get("due") or "9999-99-99", p.slug))
    if args.json:
        import json  # noqa: PLC0415 — only the JSON paths pay the import
        print(json.dumps([page_json(p) for p in rows], indent=2))
        return 0
    for p in rows:
        f = p.fields
        date = near.get(p.path) or f.get("due")
        due = f"due {date}" if date else ""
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
<!-- 2-4 lines: the outcome by `due`, and why it earns its place: a quarter goal is one
     of the 3-5 live slots; a half or year goal (`horizon`) is the longer outcome
     the quarter goals under it serve. REWRITE. -->
<!-- TODO: fill -->

**Next:** <!-- one concrete action; mirror it into the `next` field -->

## Why this goal

<!-- The rationale, written once so it isn't re-litigated. Touch only if the premise changes. -->

## Success criteria

<!-- REWRITE IN PLACE. Falsifiable — each line checkable true/false at `due`:
     "shipped X", "p95 under Y", not "made progress on X". -->

## Milestones

<!-- APPEND, then check off. `- [ ]` checkbox lines: review counts checked vs
     total from here at read time — never store a percentage anywhere. A dated one,
     `- [ ] 2027-03-31 — <text>` (a real date, an em dash, the text), is due like a
     `due` date: it shows in `brain day` and goes overdue. -->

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

# A recurring one-to-one or group meeting. Its meetings are event pages under
# resources/<id>/ (`brain meet`); what is current is computed, never written here.
_SERIES_BODY = """
<!-- One line: who this recurring meeting is with and what it is for. -->
<!-- TODO: fill -->

## Purpose

<!-- REWRITE IN PLACE. Why the meeting exists and what a good one produces. -->

## Agreements

<!-- REWRITE IN PLACE. How you run it: cadence, who prepares, what is always on the agenda. -->

<!-- Meetings: `brain meet <person or id>`. Last and next dates are computed from the meeting pages. -->
"""

# A performance review: an occasion, not work in flight. `brain perf --write` fills the
# Evidence region from the evidence page, the pages under the parent and dstask.
_PERF_REVIEW_BODY = """
<!-- One line: whose review, for which period. -->
<!-- TODO: fill -->

## What is judged

<!-- REWRITE IN PLACE. The criteria, each linked to its source. -->

## Assessment

<!-- Your own text, written before the review. -->

## Evidence

<!-- Generated by `brain perf <this page> --write` until the page is done. -->

## Outcome

<!-- APPEND after the review. Agreed goals become goal pages. -->
"""

# The evidence collected for one subject (a person, or you): newest line first.
_EVIDENCE_BODY = """
<!-- What this page collects, and about whom. -->

## Evidence

<!-- One line per item, newest first, prepended with `brain evidence "<text>"`:
     - YYYY-MM-DD — what happened and its impact[ — [[page]]][ (from [[person]])]
     Existing lines are never edited. -->
"""

# tag -> skeleton for the tagged resource shapes (`new resource --person` etc.)
TAG_TEMPLATES = {
    PERSON_TAG: _PERSON_BODY,
    ORG_TAG: _ORG_BODY,
    EVENT_TAG: _EVENT_BODY,
    DIGEST_TAG: _DIGEST_BODY,
    SERIES_TAG: _SERIES_BODY,
    PERF_REVIEW_TAG: _PERF_REVIEW_BODY,
    EVIDENCE_TAG: _EVIDENCE_BODY,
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
    # v20 shapes: a series, a perf review, an evidence page. A series, and a review or
    # evidence page about a person, is sensitive: it takes a neutral ID, never a slug.
    series, perf, evid = (getattr(args, k, False) for k in ("series", "perf_review", "evidence"))
    shape_flag = "--series" if series else "--perf-review" if perf else "--evidence" if evid else None
    if shape_flag and kind != "resource":
        die(f"{shape_flag} applies to `new resource`")
    if not series:
        for opt, flag in (("with_", "--with"), ("cadence", "--cadence"),
                          ("grace_days", "--grace-days"), ("dstask_tag", "--dstask-tag")):
            if getattr(args, opt, None) is not None:
                die(f"{flag} applies to --series")
    if not (perf or evid) and getattr(args, "subject", None) is not None:
        die("--subject applies to --perf-review and --evidence")
    shape_fields: dict = {}
    if series:
        if not getattr(args, "with_", None):
            die("--series needs --with <person> (a comma list for a group)")
        shape_fields["with"] = _coerce_field(FIELDS_BY_NAME["with"], args.with_)
        for opt, name in (("cadence", "cadence"), ("grace_days", "grace_days"),
                          ("dstask_tag", "dstask_tag")):
            v = getattr(args, opt, None)
            if v is not None:
                shape_fields[name] = _coerce_field(FIELDS_BY_NAME[name], str(v))
    if perf and not getattr(args, "due", None):
        die("--perf-review needs --due YYYY-MM-DD (a review page is one per review date)")
    subject = (getattr(args, "subject", None) or "").strip()
    if (perf or evid) and subject and subject != "me":
        shape_fields["subject"] = _coerce_field(FIELDS_BY_NAME["subject"], subject)
    neutral = series or "subject" in shape_fields
    if neutral:
        if args.slug:
            die("a sensitive page gets a neutral ID: omit the slug")
        args.slug = _neutral_id()
    elif shape_flag and not args.slug:
        die(f"{shape_flag} for yourself needs a slug (a page about a person takes a neutral ID)")
    if series and status == "idea":
        status = "active"
    elif perf and status == "idea":
        status = "planned"
    elif evid and status == "idea":
        status = "active"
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
    title = args.title or (
        {"series": "Meeting series", "perf": "Performance review", "evid": "Evidence"}[
            "series" if series else "perf" if perf else "evid"] if neutral
        else re.sub(r"^\d{4}-\d{2}-\d{2}-", "", parts[-1]).replace("-", " ").title())
    fields = {
        "title": title, "kind": kind, "status": status, "owner": "me",
        "created": today(), "updated": today(),
    }
    if status == "active" and not shape_flag:
        fields["started"] = today()
    if status == "done":
        fields["finished"] = today()
    horizon = getattr(args, "horizon", None)
    if horizon:
        if kind != "goal":
            die("--horizon applies to `new goal` (only a goal reaches beyond the quarter)")
        fields["horizon"] = horizon
    for opt in ("summary", "due", "parent"):
        v = getattr(args, opt, None)
        if v:
            if opt == "parent" and "[[" not in v:
                v = f"[[{v}]]"  # a parent is a reference — the gate must see it
            fields[opt] = v
    fields.update(shape_fields)
    tags = [t.strip() for t in (args.tags or "").split(",") if t.strip()]
    shape = next((t for t, on in ((PERSON_TAG, getattr(args, "person", False)),
                                  (SERIES_TAG, series), (PERF_REVIEW_TAG, perf),
                                  (EVIDENCE_TAG, evid),
                                  (ORG_TAG, getattr(args, "org", False)),
                                  (EVENT_TAG, getattr(args, "event", False)),
                                  (DIGEST_TAG, bool(getattr(args, "digest_of", None))))
                  if on), None)
    if shape:
        flag = ("--digest-of" if shape == DIGEST_TAG
                else "--perf-review" if shape == PERF_REVIEW_TAG else f"--{shape}")
        if kind != "resource":
            die(f"{flag} applies to `new resource` (a{'n' if shape[0] in 'aeiou' else ''} "
                f"{shape} page is a resource)")
        if shape not in tags:
            tags.append(shape)
    if shape == DIGEST_TAG:
        src = _raw_file(args.digest_of)
        if src is not None and rel(src).startswith(INBOX_DIR + "/"):
            die("a file in raw/inbox/ is a queue entry, not a source — file it into a page "
                "instead")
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
    if kind == "goal":
        errs += _horizon_findings(page)
    if shape_fields:
        errs += _store_findings(page)
    if errs:
        die("refusing to write invalid page:\n  " + "\n  ".join(errs))
    write_page(page)
    print(rel(path))
    return 0


SETTABLE = {f.name for f in FIELDS if f.settable}


def _coerce_field(spec: Field, value: str):
    """The frontmatter value `brain set` writes for a registry field, from the
    command-line text (a list field takes a comma list; references are wrapped
    in [[ ]] like `parent`), or a refusal naming what was wrong."""
    value = value.strip()
    if spec.type == "refs":
        cand = [x.strip() if "[[" in x else f"[[{x.strip()}]]"
                for x in value.split(",") if x.strip()]
    elif spec.type == "ref":
        cand = value if value == "me" or "[[" in value else f"[[{value}]]"
    elif spec.type == "date" and value == "today":
        cand = today()
    else:
        cand = value
    why = _bad_value(spec, cand)
    if why:
        die(f"{spec.name} {why}")
    return cand


def _store_findings(page: Page) -> list:
    """What only the whole store can say about one page a writer is about to
    save: its `with`/`subject` references resolve, to person pages, and its
    `parent` closes no loop. The page replaces its own copy on disk."""
    me = rel(page.path)
    out = []
    stems, path_refs = _link_universe()
    for name in ("with", "subject"):
        for ref in _ref_values(page.fields.get(name)):
            if ref.strip() == "me":
                continue
            problem = _link_problem(_ref_target(ref), stems, path_refs)
            if problem:
                out.append(f"{me}: {problem}")
    pages = [pg for pg in _pages_at("worktree") if rel(pg.path) != me] + [page]
    out += _ref_findings(pages, only=me)
    out += [e for e, loop in zip(_cycle_errors(pages), _parent_cycles(pages))
            if any(rel(p.path) == me for p in loop)]
    return out


def _horizon_findings(page: Page) -> list:
    """The nesting errors saving `page` would ADD (a goal that does not reach less
    far than the goal above it, or a parent no longer reaching further than a
    child): what is already wrong in the store does not block an unrelated edit."""
    me = rel(page.path)
    on_disk = [pg for pg in _pages_at("worktree") if pg.has_fm]
    before = set(_horizon_errors(on_disk, only={me}))
    after = _horizon_errors([pg for pg in on_disk if rel(pg.path) != me] + [page], only={me})
    return [e for e in after if e not in before]


class Plan:
    """What a writer will do, computed before anything is written: `changes` is
    {store-relative path: the text the file will hold} for every file whose
    content differs (the write set, exactly), `created` the paths that do not
    exist yet, `out`/`err` the lines the verb prints, `notes` what `brain do`
    reports. A path whose text would not change is not in `changes`."""

    def __init__(self, verb: str):
        self.verb = verb
        self.changes: dict = {}
        self.created: set = set()
        self.out: list = []
        self.err: list = []
        self.notes: list = []
        self.ids: dict | None = None    # what the write made, for `brain.write/1`'s `ids`
        self.reads: list = []           # pages the plan read besides the ones it writes

    def put(self, path: Path, text: str) -> None:
        """Plan `text` for `path` unless it is what the file holds already."""
        relp = rel(path)
        if path.exists():
            if _read_store(path) == text:
                return
        else:
            self.created.add(relp)
        self.changes[relp] = text

    def put_page(self, page: Page) -> None:
        self.put(page.path, serialize(page))


def _apply_plan(plan: Plan) -> None:
    """Write the plan's files (creating the folders they need)."""
    store = brain_dir()
    for relp, text in plan.changes.items():
        path = store / relp
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _emit_plan(plan: Plan) -> None:
    """What the CLI verb prints for a plan it has applied."""
    for line in plan.err:
        print(line, file=sys.stderr)
    for line in plan.out:
        print(line)


def _plan_set(page_ref: str, field: str, value: str) -> Plan:
    if field not in SETTABLE:
        die(f"field '{field}' is not settable via `set` (settable: {sorted(SETTABLE)})")
    # An empty value is never a valid field — it would write `next: ` and exit 0,
    # leaving a key that reads as set to every query. Removal is `unset`'s job.
    if value.strip() == "":
        die(f"empty value for '{field}' — use `brain unset {page_ref} {field}` to remove it")
    path = resolve_page(page_ref)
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
    elif not FIELDS_BY_NAME[field].core:
        page.fields[field] = value = _coerce_field(FIELDS_BY_NAME[field], value)
    else:
        if field == "parent" and value and "[[" not in value:
            value = f"[[{value}]]"  # a parent is a reference — gate-visible
        page.fields[field] = value

    page.fields["updated"] = today()
    errs, _ = validate_page(page, required_fm=True)
    if field in ("with", "subject", "parent"):
        errs += _store_findings(page)
    if field in ("horizon", "parent") and page.fields.get("kind") == "goal":
        errs += _horizon_findings(page)
    if errs:
        die("refusing to write invalid page:\n  " + "\n  ".join(errs))
    plan = Plan("set")
    plan.put_page(page)
    shown = ", ".join(value) if isinstance(value, list) else value
    plan.out.append(f"{rel(path)}: {field} = {shown}")
    return plan


def cmd_set(args) -> int:
    plan = _plan_set(args.page, args.field, args.value)
    _apply_plan(plan)
    _emit_plan(plan)
    return 0


def _inbound_ref_breaks(page: Page, removed: set) -> list:
    """The `with`/`subject` findings that removing `removed` from `page`'s tags
    would add elsewhere: a page naming it as a person once it no longer is one.
    Only new findings count, so an already-broken store does not block."""
    if not removed & {FIELDS_BY_NAME[n].ref for n in ("with", "subject")}:
        return []
    me = rel(page.path)
    on_disk = _pages_at("worktree")
    before = set(_ref_findings(on_disk))
    after = _ref_findings([pg for pg in on_disk if rel(pg.path) != me] + [page])
    return [e for e in after if e not in before]


def cmd_tag(args) -> int:
    """`brain tag <page> +a -b`: add and remove tags (the one field `set`'s
    single value cannot edit). A series may be tagged before it has its `with`."""
    path = resolve_page(args.page)
    page = parse_page(path)
    if not page.has_fm:
        die(f"{path} has no frontmatter")
    if not args.changes:
        die("name the changes: +tag to add, -tag to remove")
    old_tags = list(page.fields.get("tags") or [])
    tags = list(old_tags)
    for change in args.changes:
        sign, tag = change[:1], change[1:]
        if sign not in "+-" or not tag:
            die(f"'{change}': write +tag to add a tag or -tag to remove one")
        if sign == "+":
            if not TAG_RE.fullmatch(tag):
                die(f"'{tag}' is not a tag: lowercase letters, digits and hyphens, "
                    f"starting with a letter")
            if tag not in tags:
                tags.append(tag)
        elif tag in tags:
            tags.remove(tag)
    tags = sorted(dict.fromkeys(tags))
    if tags == list(page.fields.get("tags") or []):
        print(f"{rel(path)}: tags unchanged")
        return 0
    if tags:
        page.fields["tags"] = tags
        if "tags" not in page.order:
            page.order.append("tags")
    else:
        page.fields.pop("tags", None)
        if "tags" in page.order:
            page.order.remove("tags")
    page.fields["updated"] = today()
    errs, _ = validate_page(page, required_fm=True, incomplete_ok=True)
    if errs:
        die("refusing to write invalid page:\n  " + "\n  ".join(errs))
    broken = _inbound_ref_breaks(page, set(old_tags) - set(tags))
    if broken:
        die("refusing: other pages name this one as a person — repoint or clear their "
            "field first:\n  " + "\n  ".join(broken))
    write_page(page)
    print(f"{rel(path)}: tags = [{', '.join(tags)}]")
    return 0


def _plan_unset(page_ref: str, field: str) -> Plan:
    # Remove an optional field. Required fields are refused (deleting one would
    # produce an invalid page); the write is re-validated regardless.
    if field in REQUIRED:
        die(f"cannot unset required field '{field}' (required: {REQUIRED})")
    path = resolve_page(page_ref)
    page = parse_page(path)
    if not page.has_fm:
        die(f"{path} has no frontmatter")
    plan = Plan("unset")
    if field not in page.fields:
        plan.out.append(f"{rel(path)}: {field} already unset")
        return plan
    del page.fields[field]
    if field in page.order:
        page.order.remove(field)
    page.fields["updated"] = today()
    errs, _ = validate_page(page, required_fm=True)
    # Unsetting a goal's horizon makes it a quarter goal: the nesting rule holds
    # here exactly as in `set` and `new` (an error in every mode, §D5).
    if field in ("horizon", "parent") and page.fields.get("kind") == "goal":
        errs += _horizon_findings(page)
    if errs:
        die("refusing to write invalid page:\n  " + "\n  ".join(errs))
    plan.put_page(page)
    plan.out.append(f"{rel(path)}: {field} unset")
    return plan


def cmd_unset(args) -> int:
    plan = _plan_unset(args.page, args.field)
    _apply_plan(plan)
    _emit_plan(plan)
    return 0


def _plan_done(page_ref: str) -> Plan:
    path = resolve_page(page_ref)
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
    plan = Plan("done")
    plan.put_page(page)
    plan.out.append(f"{rel(path)}: done ({page.fields['finished']})")
    return plan


def cmd_done(args) -> int:
    plan = _plan_done(args.page)
    _apply_plan(plan)
    _emit_plan(plan)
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
        # The same for a reference field written bare: `with` (a list of
        # people) and `subject` (`me` stays as it is).
        w = page.fields.get("with")
        if isinstance(w, str) and w.strip():
            w = [w.strip()]
        if isinstance(w, list):
            page.fields["with"] = [x if "[[" in x else f"[[{x}]]" for x in w]
        sv = page.fields.get("subject")
        if isinstance(sv, str) and sv.strip() not in ("", "me") and "[[" not in sv:
            page.fields["subject"] = f"[[{sv.strip()}]]"
        # Freshly-seeded scaffold pages carry the sentinel date; stamp them for real.
        for df in ("created", "updated"):
            if page.fields.get(df) == SCAFFOLD_DATE:
                page.fields[df] = today()
        after = serialize(page)
        if before != after:
            write_page(page)
            changed.append(rel(path))
    return changed


# What a template `.gitkeep` holds (a test keeps the templates equal to it).
# An empty file cannot be stored encrypted (G3), and a store moved from an
# older version brings its empty `.gitkeep` files along.
GITKEEP = "# keeps this directory in git (an empty file cannot be stored encrypted)\n"


def _fill_gitkeeps(paths) -> list:
    """Write GITKEEP into every empty `.gitkeep` among `paths`; the
    store-relative paths it filled."""
    out = []
    for path in paths:
        path = Path(path)
        if path.name != ".gitkeep" or path.is_symlink() or not path.is_file():
            continue
        if path.stat().st_size == 0:
            path.write_text(GITKEEP, encoding="utf-8")
            out.append(rel(path))
    return out


def _store_gitkeeps() -> list:
    """Every `.gitkeep` in the working tree, outside hidden directories and tmp/."""
    store = brain_dir()
    out = []
    for path in store.rglob(".gitkeep"):
        parts = path.relative_to(store).parts[:-1]
        if any(p.startswith(".") for p in parts) or parts[:1] == ("tmp",):
            continue
        out.append(path)
    return sorted(out)


def cmd_normalize(args) -> int:
    paths = ([Path(p).resolve() for p in args.paths] if args.paths else all_pages())
    changed = _normalize_paths(paths)
    if not args.paths:
        changed += _fill_gitkeeps(_store_gitkeeps())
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


def _refuse_neutral_again(src: Path) -> None:
    """`mv --neutral` on a page that already has its neutral ID says so."""
    pages = [p for p in _pages_at("worktree") if p.has_fm]
    index = _RefIndex(pages)
    page = next((p for p in pages if p.path.resolve() == src.resolve()), None)
    kind = _sensitive_kind(page, index) if page is not None else None
    if kind is not None and _stem_is_neutral(page, kind, index):
        die(f"{rel(src)} already has its neutral ID: a neutral ID never needs renaming — "
            f"change what it says with `brain set {page.slug} title …`")


def _stem_is_neutral(page: Page, kind: str, index: _RefIndex) -> bool:
    """Whether a sensitive page already sits at its neutral path: a series and a
    report page by stem, a meeting page by `<date>-<series id>` in the series' folder."""
    if kind == "meeting":
        series = index.parent_of(page)
        if series is None or not NEUTRAL_RE.fullmatch(series.slug):
            return False
        return rel(page.path) == f"resources/{series.slug}/{_meeting_date(page)}-{series.slug}.md" \
            if _meeting_date(page) else False
    return bool(NEUTRAL_RE.fullmatch(page.slug))


def _rewritable_files():
    """(path, store-relative path, text) of every file a rename's link rewrite
    may change: raw/ is immutable and the manual/README carry example links."""
    for f in _store_md_files():
        fr = rel(f)
        if fr in ("AGENTS.md", "CLAUDE.md", "README.md") or fr.startswith("raw/"):
            continue
        try:
            yield f, fr, _read_store(f)
        except (OSError, UnicodeDecodeError):
            continue


def _link_hits(olds: list) -> set:
    """The store-relative paths of the files whose links a rename of
    [(old path ref, old stem or None)] would rewrite, found before anything moves."""
    pats = []
    for old_ref, old_stem in olds:
        pats.append(re.compile(r"\[\[[ \t]*" + re.escape(old_ref) + r"[ \t]*([\]|#])"))
        if old_stem:
            pats.append(re.compile(r"\[\[[ \t]*" + re.escape(old_stem) + r"[ \t]*([\]|#])"))
    return {fr for _, fr, text in _rewritable_files()
            if any(_sub_outside_verbatim(pat, "[[x\\1", text)[1] for pat in pats)}


# N2 and renames: renaming a page rewrites the links to it, and when the pages
# rewritten (or renamed) include a sensitive page and a person it names, N2
# refuses them as one commit. Splitting them by hand breaks a link either way,
# so `mv` works out the order: (1) the renamed pages at their new paths, (2) the
# other pages it rewrote, (3) the sensitive pages it rewrote, (4) the old paths'
# deletions. The old and the new page both exist for commits 1-3, so every link
# resolves, and no commit holds a sensitive page and a person page. A page that
# cannot stand beside its own copy for a commit (one evidence page per subject,
# one meeting page per series and date, one page per workspace claim) has no
# such order: `mv` refuses before moving anything and says how to do it.
_N2_NO_COPY = ((lambda pg, kind: has_tag(pg, EVIDENCE_TAG), "one evidence page per subject"),
               (lambda pg, kind: kind == "meeting", "one meeting page per series and date"),
               (lambda pg, kind: bool(_claims([pg])), "one page per workspace claim"))


def _mv_n2_conflict(page: Page, olds: list, renamed: list, again: str) -> bool:
    """Whether renaming `page` (and `renamed`, the other pages that move with it)
    makes changes N2 refuses as one commit. Refuses, before anything moves, when
    no commit order passes (see _N2_NO_COPY)."""
    pages = [p for p in _pages_at("worktree") if p.has_fm]
    index = _RefIndex(pages)
    hits = _link_hits(olds)
    touched = hits | {rel(page.path)} | {rel(s) for s in renamed}
    sens = {rel(p.path): (p, k) for p in pages if (k := _sensitive_kind(p, index))}
    named = _n2_pairs(sens, index, touched, touched)
    if not named:
        return False
    kind = _sensitive_kind(page, index)
    reason = next((why for test, why in _N2_NO_COPY if test(page, kind)), None)
    if reason is None or has_tag(page, PERSON_TAG):
        return True
    people = sorted(p for p in named if p in hits)
    sensitive = sorted({r for v in named.values() for r in v})
    ps = " ".join(people)
    die(f"{rel(page.path)}: renaming it rewrites links in {', '.join(people)} and in "
        f"{', '.join(sensitive)} — a sensitive page and a person it names, which N2 refuses in "
        f"one commit — and it cannot stand beside its renamed copy for a commit ({reason}). "
        f"Do it in three commits:\n"
        f"  1. remove the [[{page.slug}]] link(s) from {', '.join(people)}, then "
        f"`brain commit {ps}`\n"
        f"  2. `{again}` again, then `brain commit` what it changed\n"
        f"  3. link {', '.join(people)} to the new name again, then `brain commit {ps}`")


def _print_mv_commit_plan(renames: list, rewritten: list) -> None:
    """The commits, in order, that take a rename past N2 (see _N2_NO_COPY's comment)."""
    pages = [p for p in _pages_at("worktree") if p.has_fm]
    index = _RefIndex(pages)
    sensitive = set(_sensitive_paths(pages, index))
    added = [rel(d) for _, d in renames]
    removed = [rel(s) for s, _ in renames]
    rest = [r for r in dict.fromkeys(rewritten)
            if r not in added and r not in _generated_files()]
    steps = [added, [r for r in rest if r not in sensitive], [r for r in rest if r in sensitive],
             removed]
    print("N2: these changes stage a sensitive page together with a person it names, so they "
          "cannot be one commit — commit them in this order (each one passes the gate):")
    for step in steps:
        if step:
            print("  brain commit " + " ".join(step))


def _rewrite_modules(apply_links, under_map: dict) -> tuple:
    """(store-relative files rewritten, replacements): the `[[…]]` links in every
    module file (a capture template's) by `apply_links(text) -> (text, count)`, and
    each `under = "<ref>"` whose ref is a key of `under_map` ({old ref: new ref}).
    A module is not a page, so `_rewritable_files` does not see it."""
    d = brain_dir() / MODULES_DIR
    files, total = [], 0
    if not d.is_dir():
        return files, total
    for f in sorted(d.glob("*.toml")):
        try:
            text = _read_store(f)
        except (OSError, UnicodeDecodeError, StoreLocked):
            continue
        hits = [0]

        def under(m, hits=hits):
            target = _ref_target(m.group(3)).removesuffix(".md")
            if target not in under_map:
                return m.group(0)
            hits[0] += 1
            return f"{m.group(1)}{m.group(2)}{under_map[target]}{m.group(2)}"
        text, n = apply_links(text)
        text = re.sub(r"""(\bunder\s*=\s*)(["'])(.*?)\2""", under, text)
        if n + hits[0]:
            f.write_text(text, encoding="utf-8")
            files.append(f"{MODULES_DIR}/{f.name}")
            total += n + hits[0]
    return files, total


def _link_rewriter(pairs: list):
    """A function (text) -> (text, count) retargeting `[[ref]]` links store-wide for
    [(old path ref, old stem, new path ref, new stem)]: a path-form link stays
    path-form and a bare one stays bare (the rename is never a move)."""
    pats = []
    for old_ref, old_stem, new_ref, new_stem in pairs:
        pats.append((re.compile(r"\[\[[ \t]*" + re.escape(old_ref) + r"[ \t]*([\]|#])"),
                     f"[[{new_ref}\\1"))
        pats.append((re.compile(r"\[\[[ \t]*" + re.escape(old_stem) + r"[ \t]*([\]|#])"),
                     f"[[{new_stem}\\1"))

    def apply(text: str) -> tuple:
        n = 0
        for pat, repl in pats:
            text, k = _sub_outside_verbatim(pat, repl, text)
            n += k
        return text, n
    return apply


def _mv_neutral(src: Path) -> int:
    """`brain mv <readable sensitive page> --neutral`: a fresh neutral ID for a
    series (its folder and every meeting page follow it, wherever they sat) or a
    review or evidence page about a person, with every link rewritten. A meeting
    page of a series that already has its neutral ID moves to its one path
    there (`resources/<id>/<date>-<id>.md`), keeping the ID."""
    pages = [p for p in _pages_at("worktree") if p.has_fm]
    index = _RefIndex(pages)
    page = next((p for p in pages if p.path.resolve() == src.resolve()), None)
    kind = _sensitive_kind(page, index) if page is not None else None
    if kind is None:
        die(f"{rel(src)} is not a sensitive page: only series, their meetings, and reviews or "
            f"evidence about a person get neutral IDs")
    if kind == "meeting":
        series = index.parent_of(page)
        if series is None or not NEUTRAL_RE.fullmatch(series.slug):
            die(f"{rel(src)} is a meeting page: its series gets the neutral ID "
                f"(brain mv {series.slug if series else '<series>'} --neutral), and every "
                f"meeting page follows it")
        # The series is neutral: the meeting page moves to its one path there.
        old, new = series.slug, series.slug
        renames = [(src, _meeting_path(page, new))]
    else:
        old = page.slug
        new = _neutral_id()
        renames = [(src, brain_dir() / "resources" / f"{new}.md")]
        if kind == "series":
            # Every meeting page follows, wherever it sat: resources/<id>/<date>-<id>.md.
            renames += [(m.path, _meeting_path(m, new))
                        for m in sorted((p for p in pages if p is not page
                                         and index.parent_of(p) is page), key=lambda p: rel(p.path))]
    targets = [d for _, d in renames]
    for _, dst in renames:
        if targets.count(dst) > 1:
            die(f"two meeting pages would both move to {rel(dst)}: one page per series per "
                f"date — merge them first")
        if dst.exists():
            die(f"destination already exists: {rel(dst)}")
    split = _mv_n2_conflict(page, [(rel(s)[: -len(".md")], s.stem) for s, _ in renames],
                            [s for s, _ in renames], f"brain mv {page.slug} --neutral")
    pairs = []
    for s, d in renames:
        s_rel, d_rel = rel(s)[: -len(".md")], rel(d)[: -len(".md")]
        pairs.append((s_rel, s.stem, d_rel, d.stem))
        d.parent.mkdir(parents=True, exist_ok=True)
        s.rename(d)
        print(f"renamed {s_rel}.md → {d_rel}.md")
    folder = brain_dir() / "resources" / old
    if old != new and folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()
    apply = _link_rewriter(pairs)
    rewritten, total = [], 0
    for f, fr, text in _rewritable_files():
        text, n = apply(text)
        if n:
            f.write_text(text, encoding="utf-8")
            rewritten.append(fr)
            total += n
    mfiles, mtotal = _rewrite_modules(
        apply, {**{o: n_ for o, _, n_, _ in pairs}, **{os_: ns for _, os_, _, ns in pairs}})
    rewritten += mfiles
    total += mtotal
    moved = parse_page(renames[0][1])
    moved.fields["updated"] = today()
    write_page(moved)
    print(f"{total} link(s) rewritten in {len(rewritten)} file(s)"
          + (f": {', '.join(rewritten)}" if rewritten else ""))
    cmd_reindex(argparse.Namespace(check=False))
    if split:
        _print_mv_commit_plan(renames, rewritten)
    if old != new:
        _retag_hints(moved, old, new)
    return 0


def _meeting_path(page: Page, series_id: str) -> Path:
    """Where a meeting page of the series `series_id` sits (N1):
    resources/<id>/<date>-<id>.md, the date from its file name, else its
    `created`. A page with neither cannot be placed: a refusal says so."""
    date = _meeting_date(page)
    if date is None and is_valid_date(str(page.fields.get("created") or "")):
        date = str(page.fields["created"])
    if date is None:
        die(f"{rel(page.path)} is a meeting page with no date (none in its file name, no valid "
            f"`created`): set `created` to the meeting's date, then run this again")
    return brain_dir() / "resources" / series_id / f"{date}-{series_id}.md"


def _refuse_sensitive_move(src: Path) -> None:
    """A sensitive page is never moved or renamed by hand: a neutral ID needs no
    renaming, and a readable stem is replaced by `--neutral` (N1)."""
    pages = [p for p in _pages_at("worktree") if p.has_fm]
    index = _RefIndex(pages)
    page = next((p for p in pages if p.path.resolve() == src.resolve()), None)
    kind = _sensitive_kind(page, index) if page is not None else None
    if kind is None:
        return
    ref = page.slug
    if _stem_is_neutral(page, kind, index):
        die(f"{rel(src)} is a sensitive page with a neutral ID: a neutral ID never needs "
            f"renaming — change what it says with `brain set {ref} title …`")
    die(f"{rel(src)}: a sensitive page needs a neutral ID — `brain mv {ref} --neutral` "
        f"(it is never given a readable stem)")


def cmd_mv(args) -> int:
    buckets = REQUIRED_BUCKETS + OPTIONAL_BUCKETS
    src = resolve_page(args.page)
    srel = rel(src)
    neutral = getattr(args, "neutral", False)
    if neutral and args.dest:
        die("--neutral picks the new name itself: give either a destination or --neutral")
    if not neutral and not args.dest:
        die("give a destination (<bucket>/<slug>), or --neutral for a sensitive page")
    if neutral:
        if args.event or args.parent:
            die("--event/--parent do not combine with --neutral")
        _refuse_neutral_again(src)
        return _mv_neutral(src)
    if not srel.startswith("raw/"):
        _refuse_sensitive_move(src)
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
        if srel.startswith(INBOX_DIR + "/"):
            die(f"{srel} is an inbox capture — file it into a page and delete it instead")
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

    split = False
    if not adopting:
        moving = next((p for p in _pages_at("worktree") if p.path.resolve() == src.resolve()), None)
        if moving is not None and moving.has_fm:
            split = _mv_n2_conflict(moving, [(old_ref, old_slug if new_slug != old_slug else None)],
                                    [], f"brain mv {old_slug} {args.dest}")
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
    def apply_links(text: str) -> tuple:
        n = 0
        for pat, repl in pats:
            text, k = _sub_outside_verbatim(pat, repl, text)
            n += k
        return text, n

    rewritten, total = [], 0
    for f, fr, text in _rewritable_files():
        text, n = apply_links(text)
        if n:
            f.write_text(text, encoding="utf-8")
            rewritten.append(fr)
            total += n
    # a module's `under` and capture template name pages too (design v21 §5.1)
    under_map = {old_ref: new_ref, **({old_slug: new_ref} if new_slug != old_slug else {})}
    mfiles, mtotal = _rewrite_modules(apply_links, under_map)
    rewritten += mfiles
    total += mtotal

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
    if split:
        _print_mv_commit_plan([(src, dst)], rewritten)
    if moved.has_fm and new_slug != old_slug:
        _retag_hints(moved, old_slug, new_slug)
    return 0


def _retag_hints(page: Page, old: str, new: str) -> None:
    """A person or series without a `dstask_tag` is known to dstask by its
    filename stem, so renaming it orphans the tag on its open tasks: print the
    command that retags each (this CLI never edits dstask)."""
    if not (has_tag(page, PERSON_TAG) or has_tag(page, SERIES_TAG)) \
            or page.fields.get("dstask_tag"):
        return
    cfg, _ = _state_config()
    read = _dstask_read(cfg)
    if read.state == "unavailable":
        print(f"note: dstask could not be read ({read.detail}) — tasks tagged +{old} need "
              f"`dstask <id> modify -{old} +{new}`", file=sys.stderr)
        return
    for t in read.tasks:
        if old in (t.get("tags") or []):
            print(f"dstask {t.get('id')} modify -{old} +{new}")


# --------------------------------------------------------------------------
# Neutral IDs, series and meetings, reviews and evidence (v20, design D1, D2, D7)
#
# A *sensitive* page is one whose very file name would say who it is about: a
# series (a recurring 1:1 or group meeting) and its meeting pages, and a
# perf-review or evidence page whose `subject` is a person. Git never hides
# paths, so such a page is named by a neutral ID (`n-` plus six random Crockford
# base32 characters) from its first commit on; `new` picks it and refuses a
# slug, `mv` refuses to rename a page that already has one, and N1 and N2 (the
# gate and `check`) refuse a readable stem, or a commit that stages a sensitive
# page together with the person it names. Everything else keeps a readable stem.
# --------------------------------------------------------------------------

def _taken_stems() -> set:
    """Every stem a new neutral ID must avoid: the store's markdown files and
    the folders of the page buckets (a series' meetings live in a folder named
    after it)."""
    taken = {p.stem for p in _store_md_files()}
    for bucket in REQUIRED_BUCKETS + OPTIONAL_BUCKETS:
        d = brain_dir() / bucket
        if d.is_dir():
            taken |= {x.name for x in d.rglob("*") if x.is_dir()}
    return taken


def _neutral_id(taken: set | None = None) -> str:
    """A fresh neutral ID, redrawn while it clashes with a stem in `taken`
    (default: the store's). The draw is `_random()`: seeded under the test clock."""
    taken = _taken_stems() if taken is None else taken
    while True:
        rnd = _random()
        nid = "n-" + "".join(rnd.choice(NEUTRAL_ALPHABET) for _ in range(6))
        if nid not in taken:
            return nid


def _person_subject(page: Page) -> bool:
    """True when the page's `subject` names someone other than the owner."""
    subject = page.fields.get("subject")
    return isinstance(subject, str) and subject.strip() not in ("", "me")


def _sensitive_kind(page: Page, index: _RefIndex | None) -> str | None:
    """`series`, `meeting` (a page whose `parent` is a series) or `report` (a
    perf-review or evidence page about a person), else None. This is the whole
    list: nothing else gets a neutral ID."""
    tags = set(page.fields.get("tags") or []) if isinstance(page.fields.get("tags"), list) else set()
    if SERIES_TAG in tags:
        return "series"
    if tags & {PERF_REVIEW_TAG, EVIDENCE_TAG} and _person_subject(page):
        return "report"
    parent = index.parent_of(page) if index is not None else None
    if parent is not None and has_tag(parent, SERIES_TAG):
        return "meeting"
    return None


def _sensitive_paths(pages: list, index: _RefIndex | None = None) -> dict:
    """{store-relative path: kind} of every sensitive page."""
    index = index or _RefIndex(pages)
    out = {}
    for pg in pages:
        if not pg.has_fm:
            continue
        kind = _sensitive_kind(pg, index)
        if kind:
            out[rel(pg.path)] = kind
    return out


def _subject_key(page: Page, index: _RefIndex) -> str:
    """Who a review or evidence page is about: `me`, or the person page's path."""
    subject = page.fields.get("subject")
    if not isinstance(subject, str) or subject.strip() in ("", "me"):
        return "me"
    target = index.resolve(subject)
    return rel(target.path) if target is not None else _ref_target(subject)


# -- sections of a page body, topics ----------------------------------------

def _heading_range(clean: list, name: str) -> tuple | None:
    """(heading line, end line) of the `## name` section in `clean` (the text's
    lines with verbatim and generated regions blanked); the end is the next
    `#` or `##` heading, or the end of the text."""
    for i, ln in enumerate(clean):
        if re.match(rf"^##\s+{re.escape(name)}\s*$", ln):
            j = i + 1
            while j < len(clean) and not re.match(r"^#{1,2}\s", clean[j]):
                j += 1
            return i, j
    return None


def _body_start(text: str) -> int:
    """The line index where a page's body starts (0 without frontmatter)."""
    if text.startswith("---\n"):
        end = text.find("\n---", 3)
        if end != -1:
            return text[:end + 4].count("\n") + 1
    return 0


class Topic(NamedTuple):
    id: str
    text: str
    ticked: bool
    struck: bool
    carried: bool
    line: int


_TOPIC_BOX = re.compile(r"^\s*[-*]\s+\[([ xX])\]\s*(.*)$")
_TOPIC_MARK = re.compile(r"↩\s*(\d{4}-\d{2}-\d{2})#([0-9a-f]{6})\s*—\s*(.*)$")
_STRUCK = re.compile(r"~~(.*)~~")
TOPICS_COMMENT = ("<!-- Checkboxes: tick a topic once it has been talked through. `brain meet` copies "
                  "every still-open",
                  "     topic of the series here, marked with an arrow. Drop one on purpose by "
                  "striking it: - [ ] ~~text~~ -->")


def _topic_id(date: str, text: str) -> str:
    """`<origin date>#<h6>`: the first six hex characters of the SHA-1 of the
    topic's text, trimmed and with internal whitespace collapsed."""
    import hashlib  # noqa: PLC0415
    return f"{date}#{hashlib.sha1(' '.join(text.split()).encode('utf-8')).hexdigest()[:6]}"


def _topics_of(text: str, date: str) -> list:
    """The checkbox lines under `## Topics`. A carried line (`↩ date#h6 — text`)
    keeps its identity whatever its text says; a fresh one takes `date`, the
    meeting's, as its origin. Struck (`~~text~~`) and ticked topics are closed."""
    raw = text.split("\n")
    clean = _lintable(_blank_generated(text)).split("\n")
    span = _heading_range(clean, "Topics")
    if span is None:
        return []
    out = []
    for i in range(span[0] + 1, span[1]):
        if not _TOPIC_BOX.match(clean[i]):
            continue
        m = _TOPIC_BOX.match(raw[i])
        ticked, content = m.group(1) in "xX", m.group(2).strip()
        struck = False
        s = _STRUCK.fullmatch(content)
        if s:
            struck, content = True, s.group(1).strip()
        mark = _TOPIC_MARK.match(content)
        tid, body = (f"{mark.group(1)}#{mark.group(2)}", mark.group(3).strip()) if mark \
            else (None, content)
        s = _STRUCK.fullmatch(body)
        if s:
            struck, body = True, s.group(1).strip()
        if not body:
            continue
        out.append(Topic(tid or _topic_id(date, body), body, ticked, struck, bool(mark), i))
    return out


def _meeting_date(page: Page) -> str | None:
    """A meeting page's date: its file name's prefix."""
    m = re.match(r"(\d{4}-\d{2}-\d{2})-", page.slug)
    return m.group(1) if m and is_valid_date(m.group(1)) else None


def _meetings_of(series: Page, pages: list, index: _RefIndex) -> list:
    """[(date, page)] of the series' meeting pages (those whose `parent` is it),
    oldest first."""
    out = [(d, p) for p in pages if p is not series and index.parent_of(p) is series
           and (d := _meeting_date(p))]
    return sorted(out, key=lambda x: (x[0], rel(x[1].path)))


def _is_held(page: Page) -> bool:
    return page.fields.get("status") == "done"


def _is_planned(page: Page) -> bool:
    return page.fields.get("status") not in ("done", "archived")


def _open_topic_info(held: list) -> dict:
    """{identity: (text, carried)} of the topics still open after the held
    meetings [(date, page)], oldest first: unticked and unstruck on a held page,
    and not ticked or struck on a later one. The text is the latest wording;
    `carried` says the latest held page already carried it from an earlier one."""
    state: dict = {}
    for date, page in held:
        for t in _topics_of(page.body, date):
            state[t.id] = (not (t.ticked or t.struck), t.text, t.carried)
    return {k: (v[1], v[2]) for k, v in state.items() if v[0]}


def _open_topics(held: list) -> dict:
    """{identity: text} of the topics still open after the held meetings."""
    return {k: v[0] for k, v in _open_topic_info(held).items()}


def _series_people(series: Page, index: _RefIndex) -> list:
    """The person pages a series is `with` (those that resolve)."""
    return [p for ref in _ref_values(series.fields.get("with")) if (p := index.resolve(ref))]


def _series_state(series: Page, pages: list, cfg: Config, index: _RefIndex | None = None) -> dict:
    """Where a series stands, computed and never stored (design D1): `last` is
    the latest held meeting, `next` the earliest planned one, else `last` plus
    the cadence, else `created` plus the cadence (None without a cadence).
    Overdue (an active series): `next` plus its grace days is before today, or a
    planned page is dated before today."""
    index = index or _RefIndex(pages)
    now = today()
    meetings = _meetings_of(series, pages, index)
    held = [(d, p) for d, p in meetings if _is_held(p)]
    planned = [(d, p) for d, p in meetings if _is_planned(p)]
    last = held[-1][0] if held else None
    nxt = planned[0][0] if planned else None
    cadence = str(series.fields.get("cadence") or "")
    base = last or str(series.fields.get("created") or "")
    if nxt is None and cadence and is_valid_date(base):
        try:
            nxt = _add_cadence(datetime.date.fromisoformat(base), cadence).isoformat()
        except ValueError:
            nxt = None
    grace = _resolve_field(series, "grace_days", cfg, index).value
    past = [d for d, _ in planned if d < now]
    late = nxt is not None and (datetime.date.fromisoformat(nxt)
                                + datetime.timedelta(days=grace)).isoformat() < now
    active = series.fields.get("status") == "active"
    return {
        "page": series, "last": last, "next": nxt, "grace": grace,
        "overdue": active and (late or bool(past)), "planned_past": past,
        "held": held, "planned": planned, "meetings": meetings,
        "open_topics": _open_topics(held), "people": _series_people(series, index),
    }


# -- brain meet -------------------------------------------------------------

def _resolve_series(ref: str, pages: list, index: _RefIndex) -> Page:
    """The series `ref` names: its ID, or a person page, which means the one
    active series whose `with` is exactly that person. Anything else, none or
    several: a refusal naming the candidates."""
    path = resolve_page(ref)
    page = next((p for p in pages if p.path.resolve() == path.resolve()), None)
    if page is None:
        die(f"'{ref}' is not a page with frontmatter")
    if has_tag(page, SERIES_TAG):
        return page
    if not has_tag(page, PERSON_TAG):
        die(f"'{ref}' is neither a series nor a person page")
    me = rel(page.path)
    cands = [s for s in pages if has_tag(s, SERIES_TAG) and s.fields.get("status") == "active"
             and {rel(p.path) for p in _series_people(s, index)} == {me}]
    if not cands:
        die(f"no active series with {ref} (a 1:1 series has exactly that person in `with`; "
            f"create one: brain new resource --series --with {page.slug} --cadence 1w)")
    if len(cands) > 1:
        die(f"{len(cands)} active series with {ref}: "
            + ", ".join(f"{s.fields.get('title') or s.slug} ({s.slug})" for s in cands)
            + " — name one by its ID")
    return cands[0]


def _series_task_tags(series: Page, index: _RefIndex) -> set:
    """The dstask tags whose tasks belong to a series: its own `dstask_tag`, else
    the tag of each person it is with (their `dstask_tag`, else their stem)."""
    own = series.fields.get("dstask_tag")
    if own:
        return {str(own)}
    return {str(p.fields.get("dstask_tag") or p.slug) for p in _series_people(series, index)}


def _promise_lines(tasks: list) -> list:
    out = []
    for t in sorted(tasks, key=lambda t: (_task_date(t.get("created")) or "", str(t.get("uuid")))):
        since = _task_date(t.get("created"))
        summary = " ".join(str(t.get("summary") or "").replace("-->", "→").split())
        out.append(f"- {summary}" + (f" (since {since})" if since else "")
                   + f" — dstask:{str(t.get('uuid') or '')[:8]}")
    return out or ["- none"]


def _promises_region(series: Page, index: _RefIndex, cfg: Config, read: DstaskRead) -> str:
    """The generated Promises region of a meeting page: open dstask tasks tagged
    owed (I owe) and waiting (they owe) for this series' people. Dates, never ages."""
    now = today()
    begin = (f"<!-- BEGIN generated: brain meet — open dstask tasks for this series on {now} -->")
    owed_tag, waiting_tag = cfg["tasks.owed_tag"], cfg["tasks.waiting_tag"]
    if read.state != "ok":
        body = [f"dstask unavailable ({read.detail}) on {now}"]
    elif not (owed_tag or waiting_tag):
        body = ["no task tags configured (tasks.owed_tag, tasks.waiting_tag in brain.toml)"]
    else:
        tags = _series_task_tags(series, index)
        mine = [t for t in read.tasks if tags & {str(x) for x in (t.get("tags") or [])}]
        owed = [t for t in mine if owed_tag and owed_tag in (t.get("tags") or [])]
        waiting = [t for t in mine if waiting_tag and waiting_tag in (t.get("tags") or [])]
        body = ["I owe:", *_promise_lines(owed), "They owe:", *_promise_lines(waiting)]
    return "\n".join([begin, *body, GEN_END])


_PROMISES_RE = re.compile(r"<!-- BEGIN generated: brain meet[^\n]*?-->.*?<!-- END generated -->",
                          re.DOTALL)


def _meeting_body(title: str, carries: list, region: str) -> str:
    topics = "\n".join(TOPICS_COMMENT + tuple(f"- [ ] ↩ {i} — {t}" for i, t in carries))
    return (f"# {title}\n\n## Topics\n{topics}\n\n## Promises\n{region}\n\n## Notes\n\n"
            "## Decisions\n<!-- APPEND. `- <what was decided>`. A decision that outlives the "
            "meeting also goes to the parent page's ## Decisions. -->\n")


def _refresh_meeting_text(text: str, date: str, missing: list, region: str) -> str:
    """A planned meeting page with its `## Topics` heading (inserted after the
    H1 when missing), the open topics it lacks, and a fresh Promises region.
    Nothing else is read or rewritten."""
    def lines_clean():
        return text.split("\n"), _lintable(_blank_generated(text)).split("\n")

    lines, clean = lines_clean()
    if _heading_range(clean, "Topics") is None:
        start = _body_start(text)
        h1 = next((i for i in range(start, len(clean)) if re.match(r"^#\s", clean[i])), None)
        at = h1 + 1 if h1 is not None else start
        lines[at:at] = ["", "## Topics", *TOPICS_COMMENT]
        text = "\n".join(lines)
        lines, clean = lines_clean()
    present = {t.id for t in _topics_of(text, date)}
    add = [f"- [ ] ↩ {i} — {t}" for i, t in missing if i not in present]
    if add:
        span = _heading_range(clean, "Topics")
        j = span[0] + 1
        if j < span[1] and lines[j].lstrip().startswith("<!--"):
            while j < span[1] and "-->" not in lines[j]:
                j += 1
            j += 1
        lines[j:j] = add
        text = "\n".join(lines)
        lines, clean = lines_clean()
    if _PROMISES_RE.search(text):
        return _PROMISES_RE.sub(lambda m: region, text, count=1)
    span = _heading_range(clean, "Promises")
    if span is not None:
        lines[span[0] + 1:span[0] + 1] = region.split("\n")
        return "\n".join(lines)
    notes = _heading_range(clean, "Notes")
    block = ["## Promises", *region.split("\n"), ""]
    if notes is not None:
        lines[notes[0]:notes[0]] = block
    else:
        lines += ["", *block[:-1], ""] if lines and lines[-1] == "" else ["", *block[:-1]]
    return "\n".join(lines)


def _decisions_of(text: str) -> list:
    """The lines of a page's `## Decisions` section that say something."""
    raw = text.split("\n")
    clean = _lintable(_blank_generated(text)).split("\n")
    span = _heading_range(clean, "Decisions")
    if span is None:
        return []
    return [raw[i].strip() for i in range(span[0] + 1, span[1]) if clean[i].strip()]


def _prep_notes(st: dict) -> list:
    """What `--prep` says about the pages it looked at: those with no ## Topics."""
    notes = []
    latest = st["held"][-1][1] if st["held"] else None
    for page in ([latest] if latest else []) + [p for _, p in st["planned"]]:
        text = _read_store(page.path)
        if _heading_range(_lintable(_blank_generated(text)).split("\n"), "Topics") is None:
            notes.append(f"no ## Topics section on {rel(page.path)}")
    return notes


def _meet_prep(series: Page, st: dict, pages: list, index: _RefIndex, cfg: Config) -> int:
    """`brain meet --prep`: read only."""
    now = today()
    head = f"{series.fields.get('title') or series.slug} — prep ({now})"
    state = f"last {st['last'] or '—'} · next {st['next'] or '—'}" \
        + (" · overdue" if st["overdue"] else "")
    out = [head, state]
    notes = _prep_notes(st)
    latest = st["held"][-1][1] if st["held"] else None
    open_topics = st["open_topics"]
    out += ["", f"Open topics ({len(open_topics)})"]
    out += [f"  - ↩ {i} — {t}" for i, t in open_topics.items()] or ["  (none)"]
    read = _dstask_read(cfg)
    out += ["", "Promises"]
    region = _promises_region(series, index, cfg, read).split("\n")[1:-1]
    out += [f"  {ln}" for ln in region]
    if latest:
        decisions = _decisions_of(_read_store(latest.path))
        out += ["", f"Last decisions ({_meeting_date(latest)})"]
        out += [f"  {ln}" for ln in decisions] or ["  (none)"]
    out += [""] + notes if notes else []
    print("\n".join(out))
    return 0


def cmd_meet(args) -> int:
    if args.json and not (args.series or args.prep or args.list):
        die("--json goes with --series, --prep or --list (the reads)")
    if args.series:
        if args.ref or args.date or args.topic is not None:
            die("--series lists every series: it takes no series, no --date and no --topic")
        return _run_read("meet", _series_doc, _series_text, args)
    if not args.ref:
        die("name a series or the person it is with: brain meet <series|person> "
            "[--prep | --list | --date D], or brain meet --series")
    if args.json and args.prep:
        return _run_read("meet", lambda: _prep_doc(args.ref), lambda d: "", args)
    if args.json:
        return _run_read("meet", lambda: _meetings_doc(args.ref), lambda d: "", args)
    if args.topic is not None and (args.prep or args.list):
        die("--topic adds a topic: it does not go with --prep or --list")
    if args.list or args.prep:
        pages = [p for p in _pages_at("worktree") if p.has_fm]
        index = _RefIndex(pages)
        cfg, _ = _state_config()
        series = _resolve_series(args.ref, pages, index)
        st = _series_state(series, pages, cfg, index)
        if args.list:
            for d, p in sorted(st["meetings"], key=lambda x: (x[0], rel(x[1].path)), reverse=True):
                print(f"{d}  {'held   ' if _is_held(p) else 'planned'}  {rel(p.path)}")
            return 0
        return _meet_prep(series, st, pages, index, cfg)
    plan = _plan_meet(args.ref, args.date, args.topic)
    _apply_plan(plan)
    _emit_plan(plan)
    return 0


def _topic_problem(topic: str) -> str | None:
    """Why `topic` cannot be a topic line (None when it can): the text is one
    collapsed line, and nothing in it may read as the carry arrow, a struck
    topic or a comment."""
    if not topic:
        return "the topic is empty"
    if topic.startswith("↩") or (topic.startswith("~~") and topic.endswith("~~")):
        return "a topic cannot start with the carry arrow or be struck through"
    if "<!--" in topic or "-->" in topic:
        return "a topic cannot contain an HTML comment marker"
    return None


def _add_topic(body: str, date: str, topic: str) -> str:
    """`body` of a meeting page with `- [ ] <topic>` last in its `## Topics`
    section (the heading, with its comment, is added after the H1 when the page
    has none). A topic already on the page, whatever its state, refuses."""
    lines = body.split("\n")
    clean = _lintable(_blank_generated(body)).split("\n")
    if _heading_range(clean, "Topics") is None:
        h1 = next((i for i, ln in enumerate(clean) if re.match(r"^#\s", ln)), None)
        at = h1 + 1 if h1 is not None else 0
        lines[at:at] = ["", "## Topics", *TOPICS_COMMENT]
        body = "\n".join(lines)
        lines = body.split("\n")
        clean = _lintable(_blank_generated(body)).split("\n")
    if any(" ".join(t.text.split()) == topic for t in _topics_of(body, date)):
        die(f"'{topic}' is already a topic of this meeting", refusal="invalid")
    span = _heading_range(clean, "Topics")
    k = span[1]
    while k > span[0] + 1 and not lines[k - 1].strip():
        k -= 1
    lines[k:k] = [f"- [ ] {topic}"]
    return "\n".join(lines)


def _plan_meet(ref: str, date_arg: str | None, topic: str | None = None) -> Plan:
    """`brain meet SERIES`: create or refresh the meeting page of a date, or
    with `topic`, add that topic to the series' next meeting (the earliest
    planned page, else the date the cadence gives, or today when that has
    passed; created when it does not exist yet)."""
    pages = [p for p in _pages_at("worktree") if p.has_fm]
    index = _RefIndex(pages)
    cfg, _ = _state_config()
    series = _resolve_series(ref, pages, index)
    st = _series_state(series, pages, cfg, index)
    status = series.fields.get("status")
    if status != "active":
        die(f"{rel(series.path)} is {status}, not active: a series that ended gets no more "
            f"meetings (brain set {series.slug} status active to resume it)")
    if topic is not None:
        topic = " ".join(topic.split())
        why = _topic_problem(topic)
        if why:
            die(why, refusal="invalid")
        if date_arg is None:
            date = st["planned"][0][0] if st["planned"] else st["next"]
            if date is None:
                die(f"{rel(series.path)} has no planned meeting and no cadence to date the next "
                    f"one: name the date with --date", refusal="invalid")
            if not st["planned"]:
                # a series that missed its cadence date still has a next meeting:
                # today, the earliest one that has not happened yet
                date = max(date, today())
        else:
            date = today() if date_arg == "today" else date_arg
    else:
        date = today() if date_arg in (None, "today") else date_arg
    if not is_valid_date(date):
        die(f"--date '{date}' is not YYYY-MM-DD (or 'today')")
    sid = series.slug
    path = brain_dir() / "resources" / sid / f"{date}-{sid}.md"
    existing = next((p for d, p in st["meetings"] if d == date), None)
    if existing is not None:
        path = existing.path
        if _is_held(existing):
            die(f"{rel(path)} is done: a held meeting is not rewritten", refusal="done_page")
    elif path.exists():
        die(f"{rel(path)} exists but is not a meeting of {sid}: its `parent` should be [[{sid}]]")
    elif topic is not None and date < today():
        die(f"{date} is before today and has no meeting page: a topic goes on a meeting that "
            f"has not happened yet (name a later --date, or start that meeting first)",
            refusal="invalid")
    open_topics = list(_open_topics([(d, p) for d, p in st["held"] if d < date]).items())
    region = _promises_region(series, index, cfg, _dstask_read(cfg))
    title = f"{series.fields.get('title') or sid} — {date}"
    plan = Plan("meet")
    if existing is None:
        fields = {"title": title, "kind": "resource",
                  "status": "planned" if date >= today() else "done", "owner": "me",
                  "created": today(), "updated": today()}
        if fields["status"] == "done":
            fields["finished"] = date
        fields.update(parent=f"[[{sid}]]", tags=[EVENT_TAG])
        page = Page(path, fields, list(fields), _meeting_body(title, open_topics, region),
                    has_fm=True)
        if topic is not None:
            page.body = _add_topic(page.body, date, topic)
        errs, _ = validate_page(page, required_fm=True)
        if errs:
            die("refusing to write invalid page:\n  " + "\n  ".join(errs))
        plan.put_page(page)
    else:
        page = parse_page(path, _read_store(path))
        new_body = (_add_topic(page.body, date, topic) if topic is not None
                    else _refresh_meeting_text(page.body, date, open_topics, region))
        if new_body != page.body:
            page.body = new_body
            page.fields["updated"] = today()
            plan.put_page(page)
    for d, p in st["planned"]:
        if d != date and p.path != path:
            plan.err.append(f"note: {rel(p.path)} is still planned — delete it if the meeting "
                            "moved, or `brain done` it if it was held")
    if plan.changes:
        plan.out.append(rel(path))
    else:
        plan.err.append(f"unchanged {rel(path)}")
    if topic is not None:
        plan.notes.append(f"topic {rel(path)}#{_topic_id(date, topic)}")
        plan.ids = {"topic": f"{rel(path)}#{_topic_id(date, topic)}"}
    # the series and the held meetings the carried topics come from
    plan.reads = [rel(series.path), *(rel(p.path) for d, p in st["held"] if d < date)]
    return plan


def _plan_tick(item_id: str) -> Plan:
    """`brain tick ID`: tick a dated milestone (`<page>#m-<date>-<h8>`) or a
    topic of a meeting page (`<page>#<date>#<h6>`), the ids `day` and `page` carry
    (and the note `meet --topic` prints). Ticking what is ticked is a no-op."""
    ref, sep, rest = item_id.partition("#")
    if not sep or not rest:
        die(f"'{item_id}' is not an item id: <page>#m-<date>-<hash> for a milestone, "
            f"<meeting page>#<date>#<hash> for a topic", refusal="invalid")
    path = resolve_page(ref)
    page = parse_page(path)
    if not page.has_fm:
        die(f"{path} has no frontmatter", refusal="invalid")
    lines = page.body.split("\n")
    if rest.startswith("m-"):
        hit = next((e for e in _milestone_scan(page.body)
                    if e["date"] and _milestone_id(rel(path), e["date"], e["text"])
                    .partition("#")[2] == rest), None)
        if hit is None:
            die(f"{rel(path)} has no milestone {rest}", refusal="not_found")
        at, done, what = hit["line"] - 1, hit["ticked"], f"milestone {hit['date']}"
    else:
        mdate = _meeting_date(page)
        topic = next((t for t in _topics_of(page.body, mdate) if t.id == rest), None) \
            if mdate else None
        if topic is None:
            die(f"{rel(path)} has no topic {rest}", refusal="not_found")
        if topic.struck:
            die(f"the topic {rest} is struck through: it was dropped on purpose",
                refusal="invalid")
        at, done, what = topic.line, topic.ticked, f"topic {rest}"
    plan = Plan("tick")
    if done:
        plan.out.append(f"{rel(path)}: {what} is already ticked")
        return plan
    lines[at] = re.sub(r"\[ \]", "[x]", lines[at], count=1)
    page.body = "\n".join(lines)
    page.fields["updated"] = today()
    errs, _ = validate_page(page, required_fm=True)
    if errs:
        die("refusing to write invalid page:\n  " + "\n  ".join(errs))
    plan.put_page(page)
    plan.out.append(f"{rel(path)}: ticked {what}")
    return plan


def cmd_tick(args) -> int:
    plan = _plan_tick(args.id)
    _apply_plan(plan)
    _emit_plan(plan)
    return 0


# -- the gate's rules for these pages (N1, N2, carry, evidence) ----------------

_EVIDENCE_LINE = re.compile(
    r"^- (\d{4}-\d{2}-\d{2}) — (\S(?:(?!\[\[).)*?)"
    r"( — \[\[[^\[\]\n]+\]\])?( \(from \[\[[^\[\]\n]+\]\]\))?$")
EVIDENCE_FORM = "- YYYY-MM-DD — <what happened, impact>[ — [[page]]][ (from [[person]])]"


def _evidence_line_ok(line: str) -> bool:
    """Whether one `## Evidence` line has the form
    `- YYYY-MM-DD — <what happened, impact>[ — [[page]]][ (from [[person]])]`."""
    m = _EVIDENCE_LINE.match(line.rstrip())
    return bool(m) and is_valid_date(m.group(1))


def _section_lines(text: str, name: str) -> list:
    """[(1-based line number, line)] of the non-blank lines under `## name`,
    comments, code and generated regions left out; [] when there is no such
    section."""
    raw = text.split("\n")
    clean = _lintable(_blank_generated(text)).split("\n")
    span = _heading_range(clean, name)
    if span is None:
        return []
    return [(i + 1, raw[i]) for i in range(span[0] + 1, span[1]) if clean[i].strip()]


def _evidence_lines(text: str) -> list:
    return [ln for _, ln in _section_lines(text, "Evidence")]


def _staged_changes() -> dict:
    """{path: status letter} of the staged diff, renames shown as a delete and an
    add (so a renamed page is judged at its new path). A diff git cannot give
    raises StagedTreeError: the rules that read it fail closed."""
    r = _git_store("diff", "--cached", "--name-status", "--no-renames", "-z")
    if r.state != "ok":
        raise StagedTreeError(_git_failure("diff --cached", r))
    return {rec[-1]: rec[0][:1] for rec in _name_status_records(r.stdout)}


def _nul_names(out: str) -> list:
    """The paths of a `-z` git listing (`--name-only -z`, `ls-files -z`): raw
    names, never C-quoted, so a page with a non-ASCII or control byte in its
    name is still the page (a quoted `"…\\303\\251.md"` would no longer end in
    `.md`, and every rule filtering on that would skip it)."""
    return [x for x in out.split("\0") if x]


def _name_status_records(out: str) -> list:
    """[(status, path, ...)] of `diff --name-status -z`: the status, then one
    path, or two (old, new) for a rename or copy."""
    fields = out.split("\0")
    recs, i = [], 0
    while i < len(fields):
        status = fields[i]
        if not status:
            i += 1
            continue
        n = 2 if status[:1] in "RC" else 1
        recs.append((status, *fields[i + 1:i + 1 + n]))
        i += 1 + n
    return recs


def _staged_renames() -> dict:
    """{old path: new path} of the renames git finds in the staged diff (`-M`),
    so a page renamed in the commit is compared with what HEAD held at its old
    path. StagedTreeError when git cannot say."""
    r = _git_store("diff", "--cached", "--name-status", "-M", "-z")
    if r.state != "ok":
        raise StagedTreeError(_git_failure("diff --cached -M", r))
    return {rec[1]: rec[2] for rec in _name_status_records(r.stdout)
            if len(rec) == 3 and rec[0].startswith("R")}


def _n2_pairs(sens: dict, index: "_RefIndex", touched: set, changed: set) -> dict:
    """N2's pairs: {person page path: {sensitive page paths}} for each sensitive
    page in `touched` ({path: (page, kind)} in `sens`) and each page in
    `changed` that it names in `with` or `subject`. A meeting page names nobody
    itself, but its path carries the series' ID: it stands for the people its
    series is `with`."""
    named: dict = {}
    for r, (pg, kind) in sens.items():
        if r not in touched:
            continue
        owner = index.parent_of(pg) if kind == "meeting" else pg
        for name in ("with", "subject"):
            for ref in _ref_values(owner.fields.get(name) if owner is not None else None):
                person = index.resolve(ref) if ref.strip() != "me" else None
                if person is not None and rel(person.path) in changed:
                    named.setdefault(rel(person.path), set()).add(r)
    return named


def _n2_message(named: dict) -> str:
    pages_ = sorted({r for v in named.values() for r in v})
    return (f"{', '.join(pages_)} and {', '.join(sorted(named))} are staged in one commit — "
            f"commit them separately: together they tie the neutral ID to the person (after a "
            f"`brain mv`, commit in the order it printed)")


def _evidence_successors(changes: dict, by_rel: dict, index: "_RefIndex", errs: list) -> dict:
    """Evidence is prepend-only, judged from HEAD: every evidence page HEAD
    holds with lines, whose path this commit modifies or deletes, has a
    successor in the staged tree that keeps those lines. The successor is the
    page at the same path, else the page git finds it renamed to, else the one
    evidence page added for the same subject: there the HEAD lines must be the
    last lines, and {successor path: [(HEAD path, HEAD lines)]} is returned for
    the caller to check. When the subject's lines went into an evidence page
    that already existed (two pages for one subject, merged), each line must be
    in one of the subject's pages; that is checked here. A page deleted, or
    stripped of its `evidence` tag, while it has committed lines is an error
    appended to `errs`."""
    out: dict = {}
    candidates = [(r, s) for r, s in sorted(changes.items()) if s in "DMT" and r.endswith(".md")]
    if not candidates:
        return out
    renames = _staged_renames()
    try:
        head = _head_texts([r for r, _ in candidates])
    except GitReadError as e:
        errs.append(f"{', '.join(r for r, _ in candidates)}: cannot read the committed version, "
                    f"so evidence cannot be checked as prepend-only: {e}")
        return out
    for r, _status in candidates:
        old_text = head[r]
        old_page = parse_page(brain_dir() / r, old_text)
        if not old_page.has_fm or not has_tag(old_page, EVIDENCE_TAG):
            continue
        old = _evidence_lines(old_text)
        if not old:
            continue
        succ = r if r in by_rel else renames.get(r) if renames.get(r) in by_rel else None
        if succ is None:
            key = _subject_key(old_page, index)
            same = sorted(s for s, pg in by_rel.items()
                          if has_tag(pg, EVIDENCE_TAG) and _subject_key(pg, index) == key)
            if len(same) == 1 and changes.get(same[0]) == "A":
                succ = same[0]
            elif same:
                have = {ln for s in same for ln in _evidence_lines(_staged_text(s) or "")}
                lost = [ln for ln in old if ln not in have]
                if lost:
                    errs.append(f"{r}: evidence is prepend-only — {len(lost)} committed line(s) "
                                f"are in none of {', '.join(same)}: move every line, unchanged")
                continue
        if succ is None:
            errs.append(f"{r}: an evidence page with committed lines is deleted (or is no longer "
                        f"a page) — evidence is "
                        f"prepend-only: restore it (`git restore --staged --worktree {r}`), or "
                        f"move its lines into the subject's other evidence page")
            continue
        if not has_tag(by_rel[succ], EVIDENCE_TAG):
            errs.append(f"{succ}: the `evidence` tag is dropped from a page with committed "
                        f"evidence lines — evidence is prepend-only: put the tag back")
            continue
        out.setdefault(succ, []).append((r, old))
    return out


def _head_texts(relps: list) -> dict:
    """{path: text} of each path as HEAD records it, from one `ls-tree` and one
    `cat-file --batch` (through `_blobs`, the reader that decrypts). Raises
    GitReadError when any of them cannot be read, is not in HEAD, or is still
    ciphertext: a check that compares with HEAD never compares with nothing."""
    if not relps:
        return {}
    r = _git_store("ls-tree", "-z", "HEAD", "--", *relps)
    if r.state != "ok":
        raise GitReadError(f"git ls-tree HEAD: {r.detail}")
    oids = {}
    for entry in r.stdout.split("\0"):
        meta, _, path = entry.partition("\t")
        parts = meta.split()
        if path and len(parts) == 3 and parts[1] == "blob":
            oids[path] = parts[2]
    missing = [p for p in relps if p not in oids]
    if missing:
        raise GitReadError(f"not in HEAD: {', '.join(missing)}")
    data = _blobs([(oids[p], p) for p in relps])
    out = {}
    for p in relps:
        blob = data[oids[p]]
        if blob.startswith(CRYPT_HEADER):
            raise GitReadError(f"HEAD:{p} is still encrypted")
        try:
            out[p] = blob.decode("utf-8")
        except UnicodeDecodeError as e:
            raise GitReadError(f"HEAD:{p}: {e}") from e
    return out


def _has_head() -> bool:
    return _git_store("rev-parse", "--verify", "-q", "HEAD").state == "ok"


def _n1_message(page: Page, index: _RefIndex) -> str:
    r = rel(page.path)
    head = f"{r}: a sensitive page needs a neutral ID"
    series = index.parent_of(page)
    if page.fields.get("tags") and SERIES_TAG in (page.fields.get("tags") or []):
        series = None
    if series is not None and has_tag(series, SERIES_TAG):
        if NEUTRAL_RE.fullmatch(series.slug):
            return (f"{head} — a meeting page of [[{series.slug}]] sits at "
                    f"resources/{series.slug}/<YYYY-MM-DD>-{series.slug}.md: "
                    f"`brain mv {page.slug} --neutral` moves it there")
        return (f"{head} — `brain mv {series.slug} --neutral` renames its series and every "
                f"meeting page")
    return f"{head} — `brain mv {page.slug} --neutral`"


def _carry_missing(series: Page, st: dict, date: str, page: Page) -> list:
    """The open topics of the series' meetings held before `date` that `page`
    (the meeting of that date) does not carry, as [(identity, text)]."""
    required = _open_topics([(d, p) for d, p in st["held"] if d < date])
    have = {t.id for t in _topics_of(page.body, date)}
    return [(i, t) for i, t in required.items() if i not in have]


def _v20_findings(pages: list, staged: bool) -> tuple:
    """(errors, warnings) of the v20 page rules over the store (the index under
    `--staged`): N1 (a sensitive page has a neutral stem), N2 (a sensitive page
    and the person it names, for a meeting page the people its series is with,
    are not committed together), one evidence page per
    subject, the evidence line form and prepend-only rule, and the carry rule
    (a meeting page carries the open topics of the meetings before it)."""
    errs: list = []
    warns: list = []
    index = _RefIndex(pages)
    changes = _staged_changes() if staged else {}
    touched = {p for p, s in changes.items() if s in "ACMT"} if staged else None
    by_rel = {rel(p.path): p for p in pages}
    sens = {r: (pg, k) for r, pg in sorted(by_rel.items())
            if (k := _sensitive_kind(pg, index))}

    def judged(r: str) -> bool:
        return touched is None or r in touched

    for r, (pg, kind) in sens.items():
        if judged(r) and not _stem_is_neutral(pg, kind, index):
            errs.append(_n1_message(pg, index))

    has_head = staged and bool(changes) and _has_head()
    if has_head:
        named = _n2_pairs(sens, index, touched, set(changes))
        if named:
            errs.append(_n2_message(named))

    evidence = [(r, pg) for r, pg in by_rel.items() if has_tag(pg, EVIDENCE_TAG)]
    subjects: dict = {}
    for r, pg in evidence:
        subjects.setdefault(_subject_key(pg, index), []).append(r)
    for key, rs in sorted(subjects.items()):
        if len(rs) > 1 and any(judged(r) for r in rs):
            errs.append(f"two evidence pages for the same subject: {', '.join(sorted(rs))} — "
                        f"keep one and move the lines of the other into it")
    # Prepend-only starts from HEAD, not from the staged tree: a page renamed,
    # deleted or stripped of its tag in this commit is still judged.
    preds = _evidence_successors(changes, by_rel, index, errs) if has_head else {}
    for r, pg in evidence:
        if not judged(r):
            continue
        text = _read_store(pg.path) if not staged else (_staged_text(r) or "")
        lines = _section_lines(text, "Evidence")
        new = [ln for _, ln in lines]
        checked = lines
        for old_r, old in preds.get(r, []):
            moved = f" (from {old_r})" if old_r != r else ""
            if new[len(new) - len(old):] != old:
                errs.append(f"{r}: evidence is prepend-only — an existing line{moved} was "
                            f"edited, removed or moved; new lines go on top "
                            f"(`brain evidence \"…\"`)")
                kept = set(old)
                checked = [(n, ln) for n, ln in checked if ln not in kept]
            else:
                # Only what this commit adds is judged for its form: a line
                # already committed cannot be fixed in place (prepend-only).
                checked = checked[: len(checked) - len(old)]
        for lineno, ln in checked:
            if not _evidence_line_ok(ln):
                errs.append(f"{r}:{lineno}: evidence line is not `{EVIDENCE_FORM}`: {ln.strip()!r}")

    cfg = _default_config()
    for series in sorted((p for p in pages if has_tag(p, SERIES_TAG)), key=lambda p: rel(p.path)):
        st = _series_state(series, pages, cfg, index)
        meetings = st["meetings"]
        # The carry is owed by every page dated after the latest held meeting
        # other than itself (each planned page after a reschedule, and a page
        # being marked held); older pages only warn.
        for date, page in meetings:
            r = rel(page.path)
            if not judged(r):
                continue
            missing = _carry_missing(series, st, date, page)
            if not missing:
                continue
            lines = "; ".join(f"↩ {i} — {t}" for i, t in missing)
            msg = (f"{r}: missing open topic(s) from earlier meetings of [[{series.slug}]]: "
                   f"{lines} — `brain meet {series.slug} --date {date}` restores them; strike a "
                   f"topic (~~text~~) to drop it on purpose")
            held_before = max((d for d, p in st["held"] if p is not page), default=None)
            (errs if staged and (held_before is None or date > held_before) else warns).append(msg)
    return errs, warns


# -- review cycles ----------------------------------------------------------

_CYCLE_RE = re.compile(r"([1-9]\d*)([dwm])")    # _CADENCE_PAT, with groups


def _next_cycle_date(anchor: datetime.date, cycle: str, now: datetime.date) -> datetime.date:
    """The smallest `anchor + k·cycle` that is not before `now` (k from 0). Each
    candidate is counted from the anchor, never from the previous one, so a month
    clamped to a short month does not drag the later dates down. ValueError for
    a cycle that is not one (a zero count included), and for any candidate that
    does not move past the one before it: the loop never spins."""
    m = _CYCLE_RE.fullmatch(cycle or "")
    if not m:
        raise ValueError(f"'{cycle}' is not a review cycle (Nd, Nw or Nm, N at least 1)")
    n, unit = int(m.group(1)), m.group(2)
    k, prev = 0, None
    while True:
        d = anchor if k == 0 else _add_cadence(anchor, f"{n * k}{unit}")
        if d >= now:
            return d
        if prev is not None and d <= prev:
            raise ValueError(f"review cycle '{cycle}' does not advance from {anchor}")
        prev = d
        k += 1


def _review_cycles(pages: list, cfg: Config, index: _RefIndex) -> list:
    """The declared review cycles and where each stands: your own (`reviews.cycle`
    and `reviews.anchor` in brain.toml) and each person's (`review_cycle` and
    `review_anchor` on their page). Nothing is declared until a cycle is.

    One dict each: `subject` (`me` or the person page's path), `person` (the
    page, or None), `cycle`, `date` (the next cycle date, ISO), `days` (until it),
    `covered` (a perf-review page for that subject has its `due` within half a cycle
    of it) and `missing` (inside `reviews.lead_days` and not covered)."""
    now = _today()
    lead = cfg["reviews.lead_days"]
    declared = []
    if cfg["reviews.cycle"] and cfg["reviews.anchor"]:
        declared.append(("me", None, cfg["reviews.cycle"], cfg["reviews.anchor"]))
    for p in pages:
        cycle, anchor = p.fields.get("review_cycle"), p.fields.get("review_anchor")
        if has_tag(p, PERSON_TAG) and cycle and anchor and _CYCLE_RE.fullmatch(str(cycle)) \
                and is_valid_date(str(anchor)):
            declared.append((rel(p.path), p, str(cycle), datetime.date.fromisoformat(str(anchor))))
    reviews: dict = {}
    for p in pages:
        if has_tag(p, PERF_REVIEW_TAG) and _valid_due(p):
            reviews.setdefault(_subject_key(p, index), []).append(
                datetime.date.fromisoformat(_valid_due(p)))
    out = []
    for subject, person, cycle, anchor in declared:
        anchor = anchor if isinstance(anchor, datetime.date) else datetime.date.fromisoformat(str(anchor))
        try:
            date = _next_cycle_date(anchor, str(cycle), now)
        except ValueError:
            # Not a cycle (a zero count): `check` and `config --check` report it;
            # a reader skips it rather than spin on a date that never moves.
            continue
        half = (_add_cadence(date, cycle) - date).days / 2
        covered = any(abs((d - date).days) <= half for d in reviews.get(subject, []))
        days = (date - now).days
        out.append({"subject": subject, "person": person, "cycle": cycle, "date": date.isoformat(),
                    "days": days, "covered": covered, "missing": days <= lead and not covered})
    return out


# -- brain evidence ---------------------------------------------------------

def _after_leading_comment(lines: list, start: int, end: int) -> int:
    """The line index after the blank lines and the opening comment (if any) that
    follow a heading: where the section's own content begins."""
    j = start
    while j < end and not lines[j].strip():
        j += 1
    if j < end and lines[j].lstrip().startswith("<!--") and "BEGIN generated" not in lines[j]:
        while j < end and "-->" not in lines[j]:
            j += 1
        j += 1
        while j < end and not lines[j].strip():
            j += 1
    return j


def _evidence_page_for(pages: list, index: _RefIndex, key: str, who: str) -> Page:
    mine = [p for p in pages if has_tag(p, EVIDENCE_TAG) and _subject_key(p, index) == key]
    if not mine:
        if key == "me":
            die("no evidence page for you: create one — brain new resource <slug> --evidence")
        die(f"no evidence page for {who}: create one — "
            f"brain new resource --evidence --subject {who}")
    if len(mine) > 1:
        die("two evidence pages for the same subject: " + ", ".join(sorted(rel(p.path) for p in mine)))
    return mine[0]


def cmd_evidence(args) -> int:
    if args.json and not args.list:
        die("--json goes with --list: brain evidence [<person>] --list --json")
    if args.list:
        if args.page or args.from_ or args.date or len(args.words) > 1:
            die("--list reads one subject's evidence: brain evidence [<person>] --list [--json]")
        return _run_read("evidence", lambda: _evidence_doc(args.words[0] if args.words else None),
                         lambda d: "\n".join(f"{ln['date']}  {ln['text']}" for ln in d["lines"])
                         or "(no evidence)", args)
    if not args.words:
        die("evidence needs some text: brain evidence [<person>] \"<what happened, impact>\"")
    pages = [p for p in _pages_at("worktree") if p.has_fm]
    index = _RefIndex(pages)
    words = list(args.words)
    subject = None
    if len(words) >= 2:
        cand = index.resolve(words[0])
        if cand is not None and has_tag(cand, PERSON_TAG):
            subject, words = cand, words[1:]
    text = " ".join(words).strip()
    if not text:
        die("evidence needs some text: brain evidence [<person>] \"<what happened, impact>\"")
    if "\n" in text or "[[" in text:
        die("the text is one line without [[links]] (point at a page with --page, a person "
            "with --from)")
    date = today() if args.date in (None, "today") else args.date
    if not is_valid_date(date):
        die(f"--date '{date}' is not YYYY-MM-DD")
    line = f"- {date} — {text}"
    if args.page:
        path = resolve_page(args.page)
        target = next((p for p in pages if p.path.resolve() == path.resolve()), None)
        if target is None:
            die(f"--page '{args.page}' is not a page with frontmatter")
        line += f" — [[{page_ref(target, _dup_stems())}]]"
    if args.from_:
        src = index.resolve(args.from_)
        if src is None or not has_tag(src, PERSON_TAG):
            die(f"--from '{args.from_}' is not a person page")
        line += f" (from [[{src.slug}]])"
    if not _evidence_line_ok(line):
        die(f"that does not make an evidence line ({EVIDENCE_FORM}): {line}")
    key = "me" if subject is None else rel(subject.path)
    page = _evidence_page_for(pages, index, key, subject.slug if subject else "me")
    raw = page.body.split("\n")
    clean = _lintable(_blank_generated(page.body)).split("\n")
    span = _heading_range(clean, "Evidence")
    if span is None:
        h1 = next((i for i, ln in enumerate(clean) if re.match(r"^#\s", ln)), None)
        at = h1 + 1 if h1 is not None else 0
        raw[at:at] = ["", "## Evidence", "", line]
        if at + 4 < len(raw) and raw[at + 4].strip():
            raw.insert(at + 4, "")
    else:
        at = _after_leading_comment(raw, span[0] + 1, span[1])
        if at == span[0] + 1:
            raw[at:at] = ["", line]
        else:
            raw[at:at] = [line]
    page.body = "\n".join(raw)
    page.fields["updated"] = today()
    write_page(page)
    print(rel(page.path))
    return 0


# -- brain perf -------------------------------------------------------------

def _count_milestones(text: str) -> list:
    """[done, total] of the checkbox lines under `## Milestones`."""
    boxes = [m.group(1) for _, ln in _section_lines(text, "Milestones")
             if (m := _TOPIC_BOX.match(ln))]
    return [sum(1 for b in boxes if b in "xX"), len(boxes)]


def _in_window(date: str | None, win: dict) -> bool:
    if not date or not is_valid_date(str(date)):
        return False
    lo = win["from"]
    return (date > lo if win["from_exclusive"] else date >= lo) and date <= win["to"]


def _perf_window(review: Page, pages: list, index: _RefIndex, key: str, due: str) -> dict:
    prev = sorted(_valid_due(p) for p in pages
                  if has_tag(p, PERF_REVIEW_TAG) and p is not review and _valid_due(p)
                  and _valid_due(p) < due and _subject_key(p, index) == key)
    if prev:
        return {"from": prev[-1], "from_exclusive": True, "to": due}
    ev = next((p for p in pages if has_tag(p, EVIDENCE_TAG) and _subject_key(p, index) == key), None)
    start = str(ev.fields.get("created")) if ev is not None and ev.fields.get("created") \
        else str(review.fields.get("created") or due)
    return {"from": start, "from_exclusive": False, "to": due}


def _task_json(t: dict) -> dict:
    return {"uuid": t.get("uuid"), "id": t.get("id"), "summary": t.get("summary") or "",
            "since": _task_date(t.get("created")), "resolved": _task_date(t.get("resolved"))}


def _perf_collect(review: Page, pages: list, cfg: Config, index: _RefIndex) -> dict:
    due = _valid_due(review)
    if due is None:
        die(f"{rel(review.path)} has no due date — brain set {review.slug} due YYYY-MM-DD")
    key = _subject_key(review, index)
    person = None if key == "me" else index.by_path.get(key[: -len(".md")])
    win = _perf_window(review, pages, index, key, due)
    doc: dict = {"review": rel(review.path), "subject": "me" if person is None else person.slug,
                 "window": win, "evidence": [], "pages": [], "log": [], "meetings": [],
                 "tasks": {"state": "ok", "detail": None, "owed": [], "waiting": [],
                           "kept": [], "late": []}}
    ev = next((p for p in pages if has_tag(p, EVIDENCE_TAG) and _subject_key(p, index) == key), None)
    if ev is not None:
        for _, ln in _section_lines(_read_store(ev.path), "Evidence"):
            m = _EVIDENCE_LINE.match(ln.rstrip())
            if m and is_valid_date(m.group(1)) and _in_window(m.group(1), win):
                doc["evidence"].append({
                    "date": m.group(1), "text": m.group(2).strip(),
                    "page": (m.group(3) or "")[len(" — [["):-2] or None,
                    "from": (m.group(4) or "")[len(" (from [["):-3] or None})
    if person is None:
        parent = index.parent_of(review)
        under = [p for p in pages if parent is not None and p is not review
                 and p.fields.get("kind") in WORK_KINDS
                 and any(a.path == parent.path for a in _ancestors(p, index))]
        for p in sorted(under, key=lambda p: rel(p.path)):
            started, finished = str(p.fields.get("started") or ""), str(p.fields.get("finished") or "")
            if _in_window(started, win) or _in_window(finished, win):
                doc["pages"].append({
                    "path": rel(p.path), "title": p.fields.get("title") or p.slug,
                    "kind": p.fields.get("kind"), "status": p.fields.get("status"),
                    "started": started or None, "finished": finished or None,
                    "milestones": _count_milestones(_read_store(p.path))})
        names = {p["path"][: -len(".md")] for p in doc["pages"]}
        stems = {n.rsplit("/", 1)[-1]: n for n in names}
        # log.md holds only the newest entries (rotate-log moves the rest to
        # log-archive/), and a review window runs for months: read both.
        for ln in _recent_log(10_000) + _archived_log():
            m = re.match(r"^- (\d{4}-\d{2}-\d{2}) — (.*)$", ln)
            if not m or not _in_window(m.group(1), win):
                continue
            for target in dict.fromkeys(_ref_target(x) for x in re.findall(r"\[\[([^\]]+)\]\]", ln)):
                full = target if target in names else stems.get(target)
                if full:
                    doc["log"].append({"date": m.group(1), "path": full + ".md", "text": m.group(2)})
        doc["log"].sort(key=lambda e: e["date"], reverse=True)
    else:
        mine = _series_of_person(person, pages, index)
        for s in mine:
            for date, mp in _meetings_of(s, pages, index):
                if _is_held(mp) and _in_window(date, win):
                    doc["meetings"].append({"date": date, "path": rel(mp.path),
                                            "series": rel(s.path)})
        doc["meetings"].sort(key=lambda m: (m["date"], m["path"]))
    # dstask: open and resolved, both through the shared reader. If either is not
    # ok the document says so and lists nothing (never an empty list standing for it).
    opened, resolved = _dstask_read(cfg), _dstask_read(cfg, verb="show-resolved")
    bad = next((r for r in (opened, resolved) if r.state != "ok"), None)
    tasks = doc["tasks"]
    if bad is not None:
        tasks["state"], tasks["detail"] = bad.state, bad.detail
        return doc
    owed_tag, waiting_tag = cfg["tasks.owed_tag"], cfg["tasks.waiting_tag"]
    mine_tag = None if person is None else str(person.fields.get("dstask_tag") or person.slug)

    def mine(t):
        return mine_tag is None or mine_tag in (t.get("tags") or [])

    def has(t, tag):
        return bool(tag) and tag in (t.get("tags") or [])
    persons = {p.slug: p for p in pages if has_tag(p, PERSON_TAG)}
    tag_map = _person_tags(pages)
    for t in sorted(opened.tasks, key=lambda t: (_task_date(t.get("created")) or "", str(t.get("uuid")))):
        if not mine(t):
            continue
        if has(t, owed_tag):
            tasks["owed"].append(_task_json(t))
            people = sorted({s for tag in (t.get("tags") or []) for s in tag_map.get(tag, ())})
            thr = _owed_threshold(people, persons, cfg, index)
            age = _task_age(t)
            if person is None and thr > 0 and age is not None and age > thr:
                tasks["late"].append(_task_json(t))
        if has(t, waiting_tag):
            tasks["waiting"].append(_task_json(t))
    for t in sorted(resolved.tasks, key=lambda t: (_task_date(t.get("resolved")) or "", str(t.get("uuid")))):
        if mine(t) and has(t, owed_tag) and _in_window(_task_date(t.get("resolved")), win):
            tasks["kept"].append(_task_json(t))
    if person is None:
        tasks["owed"] = []
        tasks["waiting"] = []
    return doc


def _series_of_person(person: Page, pages: list, index: _RefIndex) -> list:
    return [s for s in pages if has_tag(s, SERIES_TAG)
            and any(p.path == person.path for p in _series_people(s, index))]


def _perf_region(doc: dict) -> str:
    """The generated Evidence region of a review page: only what was collected,
    dated, and what dstask could not say."""
    win = doc["window"]
    lo = f"after {win['from']}" if win["from_exclusive"] else f"from {win['from']}"
    out = [f"<!-- BEGIN generated: brain perf — {lo} to {win['to']}, collected {today()} -->"]
    out.append("Evidence:")
    out += [f"- {e['date']} — {e['text']}"
            + (f" — [[{e['page']}]]" if e["page"] else "")
            + (f" (from [[{e['from']}]])" if e["from"] else "") for e in doc["evidence"]] \
        or ["- none in the window"]
    if doc["meetings"]:
        out.append("Meetings held:")
        out += [f"- {m['date']} — [[{m['path'][: -len('.md')]}]]" for m in doc["meetings"]]
    if doc["pages"]:
        out.append("Pages that started or finished:")
        for p in doc["pages"]:
            bits = [f"started {p['started']}" if p["started"] else "",
                    f"finished {p['finished']}" if p["finished"] else "",
                    f"milestones {p['milestones'][0]}/{p['milestones'][1]}" if p["milestones"][1] else ""]
            out.append(f"- [[{p['path'][: -len('.md')]}]] — " + ", ".join(b for b in bits if b))
    if doc["log"]:
        out.append("Log entries:")
        out += [f"- {e['date']} — [[{e['path'][: -len('.md')]}]]" for e in doc["log"]]
    t = doc["tasks"]
    if t["state"] != "ok":
        out.append(f"dstask {t['state']} ({t['detail']}) on {today()}: promises not collected")
    else:
        for label, key in (("Kept", "kept"), ("Late", "late"), ("They owe", "waiting"),
                           ("I owe", "owed")):
            if t[key]:
                out.append(f"{label}:")
                out += [f"- {x['summary']}" + (f" (since {x['since']})" if x["since"] else "")
                        + (f" (resolved {x['resolved']})" if x["resolved"] else "") for x in t[key]]
    out.append(GEN_END)
    return "\n".join(out)


_PERF_REGION_RE = re.compile(r"<!-- BEGIN generated: brain perf[^\n]*?-->.*?<!-- END generated -->",
                             re.DOTALL)


def _write_perf_region(text: str, region: str) -> str:
    """The review body with `region` as its generated Evidence region: replacing
    the one that is there, else under `## Evidence` (inserted before `## Outcome`,
    or at the end, when the heading is missing)."""
    if _PERF_REGION_RE.search(text):
        return _PERF_REGION_RE.sub(lambda m: region, text, count=1)
    lines = text.split("\n")
    clean = _lintable(_blank_generated(text)).split("\n")
    span = _heading_range(clean, "Evidence")
    if span is not None:
        at = _after_leading_comment(lines, span[0] + 1, span[1])
        if at == span[0] + 1:
            lines[at:at] = ["", *region.split("\n")]
        else:
            lines[at:at] = [*region.split("\n"), ""]
        return "\n".join(lines)
    outcome = _heading_range(clean, "Outcome")
    block = ["## Evidence", "", *region.split("\n"), ""]
    if outcome is not None:
        lines[outcome[0]:outcome[0]] = block
    else:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ["", *block[:-1], ""]
    return "\n".join(lines)


def _perf_new(args, pages: list, cfg: Config, index: _RefIndex) -> int:
    subject = None
    if args.ref and args.ref != "me":
        subject = index.resolve(args.ref)
        if subject is None or not has_tag(subject, PERSON_TAG):
            die(f"'{args.ref}' is not a person page")
    key = "me" if subject is None else rel(subject.path)
    cycle = next((c for c in _review_cycles(pages, cfg, index) if c["subject"] == key), None)
    if cycle is None:
        who = "you (reviews.cycle and reviews.anchor in brain.toml)" if subject is None else \
            f"{subject.slug} (review_cycle and review_anchor on their page)"
        die(f"no review cycle declared for {who}")
    if cycle["covered"]:
        die(f"the review due {cycle['date']} already has a page")
    ns = argparse.Namespace(
        kind="resource", slug=None if subject else f"review-{cycle['date']}",
        title=f"Performance review — {cycle['date']}", status="planned", attention=None, summary=None, next=None,
        due=cycle["date"], horizon=None, parent=None, tags=None, person=False, org=False,
        event=False, digest_of=None, series=False, perf_review=True, evidence=False,
        with_=None, cadence=None, grace_days=None, dstask_tag=None,
        subject=None if subject is None else subject.slug)
    return cmd_new(ns)


def cmd_perf(args) -> int:
    if args.list:
        if args.ref or args.new or args.write:
            die("--list reads every subject's reviews: brain perf --list [--json]")
        return _run_read("perf", _reviews_doc, _reviews_text, args)
    pages = [p for p in _pages_at("worktree") if p.has_fm]
    index = _RefIndex(pages)
    cfg, _ = _state_config()
    if args.new:
        if args.write or args.json:
            die("--new creates a page: it takes no --write or --json")
        return _perf_new(args, pages, cfg, index)
    if not args.ref:
        die("brain perf <review page> [--write] [--json] | --new [<person>]")
    path = resolve_page(args.ref)
    review = next((p for p in pages if p.path.resolve() == path.resolve()), None)
    if review is None or not has_tag(review, PERF_REVIEW_TAG):
        die(f"{args.ref} is not a perf-review page (tag perf-review)")
    if args.write and review.fields.get("status") in ("done", "archived"):
        die(f"{rel(review.path)} is {review.fields.get('status')}: a finished review is frozen")
    doc = _perf_collect(review, pages, cfg, index)
    region = _perf_region(doc)
    if args.json:
        import json  # noqa: PLC0415
        print(json.dumps({"schema": _contract("brain.perf"), **doc}, indent=2))
    elif args.write:
        page = parse_page(review.path)
        page.body = _write_perf_region(page.body, region)
        page.fields["updated"] = today()
        write_page(page)
        print(rel(review.path))
    else:
        print("\n".join(region.split("\n")[1:-1]))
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
        text = _read_store(index)
    except (FileNotFoundError, UnicodeDecodeError, StoreLocked, OSError):
        return None
    m = re.search(r"^\*\*▶ Current focus:\*\*\s*(.+)$", text, re.M)
    return m.group(1).strip() if m else None


def _recent_log(limit: int) -> list:
    log = brain_dir() / "log.md"
    try:
        text = _read_store(log)
    except (FileNotFoundError, UnicodeDecodeError, StoreLocked, OSError):
        return []
    return [ln for ln in text.splitlines() if ln.startswith("- ")][:limit]


def _archived_log() -> list:
    """The entry lines of log-archive/*.md (what `rotate-log` moved out of
    log.md), newest year first. An archive file that cannot be read is skipped,
    as `_recent_log` skips an unreadable log.md."""
    folder = brain_dir() / LOG_ARCHIVE
    out: list = []
    for f in sorted(folder.glob("*.md"), reverse=True) if folder.is_dir() else []:
        try:
            out += [ln for ln in _read_store(f).splitlines() if ln.startswith("- ")]
        except (OSError, UnicodeDecodeError, StoreLocked):
            continue
    return out


def _log_dates() -> list:
    return [m.group(1) for ln in _recent_log(10_000)
            if (m := re.match(r"^- (\d{4}-\d{2}-\d{2}) ", ln))]


class DstaskRead(NamedTuple):
    """What the dstask reader found: a state (ok | unavailable | off | skipped |
    absent), why when it is not ok, and the open tasks (empty unless ok)."""
    state: str
    detail: str | None
    tasks: list


DSTASK_OPEN = ("pending", "active", "paused")
_NO_DATE_PREFIX = "0001-"


def _dstask_repo() -> Path:
    return Path(os.environ.get("DSTASK_GIT_REPO") or Path.home() / ".dstask")


def _dstask_read(cfg: Config, skip: bool = False, verb: str = "show-open") -> DstaskRead:
    """The open dstask tasks through `<dstask> show-open --` (`verb="show-resolved"`:
    the resolved ones, for `brain perf`), tri-state plus
    `absent`: the `--` bypasses an active context; a failure, a timeout or
    output that is not a JSON list is `unavailable` with its reason, never "no
    tasks"; no binary (or, without a BRAIN_DSTASK override, no repository)
    is `absent`. `tasks.enabled = false` (local.toml) is `off`."""
    if skip:
        return DstaskRead("skipped", "--no-dstask", [])
    if not cfg["tasks.enabled"]:
        return DstaskRead("off", "local.toml", [])
    if not os.environ.get("BRAIN_DSTASK") and not _dstask_repo().is_dir():
        return DstaskRead("absent", f"no dstask repository at {_dstask_repo()}", [])
    r = _run(["dstask", verb, "--"], cfg["tasks.timeout_seconds"])
    if r.state == "unavailable" and r.returncode is None and "not found" in r.detail:
        return DstaskRead("absent", r.detail, [])
    if r.state != "ok":
        return DstaskRead("unavailable", r.detail or "dstask failed", [])
    import json  # noqa: PLC0415
    try:
        data = json.loads(r.stdout)
    except ValueError:
        return DstaskRead("unavailable", "dstask output is not JSON", [])
    if not isinstance(data, list):
        return DstaskRead("unavailable", "dstask output is not JSON (a list of tasks)", [])
    wanted = DSTASK_OPEN if verb == "show-open" else ("resolved",)
    return DstaskRead("ok", None, [t for t in data if isinstance(t, dict)
                                   and t.get("status") in wanted])


def _task_date(value) -> str | None:
    """The calendar date of a dstask timestamp as written (its own offset, so
    the date the user saw), None for dstask's `0001-01-01` "unset"."""
    s = str(value or "")
    if not s or s.startswith(_NO_DATE_PREFIX) or not is_valid_date(s[:10]):
        return None
    return s[:10]


# -- the inbox: one file per capture (v22) ------------------------------------------------
# `raw/inbox/<YYYY-MM-DD-HHMM>-<id>.md`: frontmatter, then the person's text as typed. The id is
# `e-` and the first eight hex digits of the SHA-1 of the file's whole content, so it is
# deterministic and no two captures share a name. A file is added by `capture` and deleted when it
# is filed (`git rm`); it is never edited, which is the `raw/` rule applied file by file.
INBOX_DIR = "raw/inbox"
INBOX_KEYS = ("captured", "about", "item", "from", "module")    # the frontmatter a capture holds
_INBOX_ID = re.compile(r"e-[0-9a-f]{8}")
_INBOX_NAME = re.compile(r"(\d{4}-\d{2}-\d{2})-(\d{4})-(e-[0-9a-f]{8})\.md")
_INBOX_STAMP = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}")
_INBOX_ITEM = re.compile(r"\S(?:[^\n\r]{0,298}\S)?")   # an item id: a path, `dstask:<uuid>`, …
_INBOX_FROM = re.compile(r"[A-Za-z0-9_.:-]{1,64}")   # a view id or `module:<name>`


def _inbox_id(content: str) -> str:
    import hashlib  # noqa: PLC0415
    return "e-" + hashlib.sha1(content.encode("utf-8")).hexdigest()[:8]


def _inbox_names() -> list:
    """The `.md` files of raw/inbox/ in the working tree, by name."""
    d = brain_dir() / INBOX_DIR
    return sorted(f for f in d.iterdir() if f.suffix == ".md" and f.is_file()) \
        if d.is_dir() else []


def _inbox_count() -> int:
    return len(_inbox_names())


def _page_lines(page: Page) -> int:
    try:
        return len(_read_store(page.path).splitlines())
    except (OSError, UnicodeDecodeError, StoreLocked):
        return 0


_CHECKBOX_RE = re.compile(r"^\s*[-*]\s+\[([ xX])\]", re.M)


def _blank_generated(text: str) -> str:
    """`text` with every generated region emptied but its newlines kept, so
    line numbers hold: the state lint and the milestone reader judge what the
    author wrote, not what the CLI generated."""
    return GEN_REGION_RE.sub(lambda m: re.sub(r"[^\n]", "", m.group(0)), text)


def _milestones(page: Page) -> tuple | None:
    """(done, total) over the checkbox lines under the body's '## Milestones'
    heading, or None when the section or its checkboxes don't exist — so
    callers omit the figure rather than print 0/0. Counted at read time and
    never written back: a stored percentage is a second copy that rots.
    Verbatim regions and generated regions are blanked first, so an example
    checkbox in a comment or code fence is not a milestone."""
    body = _lintable(_blank_generated(page.body))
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


# A dated milestone: `- [ ] YYYY-MM-DD — <text>`, a real date, an em dash, text.
_MS_BOX = re.compile(r"^\s*[-*]\s+\[([ xX])\]\s*(.*)$")
_MS_STRICT = re.compile(r"(\d{4}-\d{2}-\d{2}) — (\S.*)$")
# Something that starts like a date: year first or year last, any separator.
_MS_DATELIKE = re.compile(r"(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{4})(?!\d)")
MILESTONE_FORM = "- [ ] YYYY-MM-DD — <text>"


def _milestone_scan(text: str) -> list:
    """Every checkbox line under `## Milestones` in `text` (a whole page or a
    body), as dicts: line (1-based in `text`), ticked, date and text for a
    well-formed dated one, `near` (the raw line) for one that starts like a
    date but is not well formed, neither for an undated one. Verbatim and
    generated regions are skipped."""
    blanked = _blank_generated(text)
    clean = _lintable(blanked).split("\n")
    raw = blanked.split("\n")
    out, inside = [], False
    for n, (c, r) in enumerate(zip(clean, raw), 1):
        if re.match(r"^##\s+Milestones\s*$", c):
            inside = True
            continue
        if re.match(r"^#{1,2}\s", c):
            inside = False
            continue
        if not inside:
            continue
        box = _MS_BOX.match(c)
        if not box:
            continue
        rbox = _MS_BOX.match(r)
        rest = (rbox.group(2) if rbox else box.group(2)).rstrip()
        entry = {"line": n, "ticked": box.group(1).strip() != "", "date": None, "text": None,
                 "near": None}
        strict = _MS_STRICT.match(rest)
        if strict and is_valid_date(strict.group(1)):
            entry["date"], entry["text"] = strict.group(1), strict.group(2).strip()
        elif _MS_DATELIKE.match(rest):
            entry["near"] = r.strip()
        out.append(entry)
    return out


def _milestone_findings(text: str, only_lines: set | None = None) -> list:
    """(line, message) for each milestone line that starts like a date but is
    not `- [ ] YYYY-MM-DD — <text>`; `only_lines` (a staged diff's added
    lines) restricts the verdict to those lines."""
    return [(e["line"], f"milestone line not understood: {e['near']!r} — a dated milestone "
                        f"reads `{MILESTONE_FORM}`: a real date, an em dash, then the text "
                        f"(or drop the date)")
            for e in _milestone_scan(text)
            if e["near"] and (only_lines is None or e["line"] in only_lines)]


def _dated_milestones(page: Page) -> list:
    """(date, text) of the unticked dated milestones on a work page."""
    if page.fields.get("kind") not in WORK_KINDS:
        return []
    return [(e["date"], e["text"]) for e in _milestone_scan(page.body)
            if e["date"] and not e["ticked"]]


def _milestone_id(path: str, date: str, text: str) -> str:
    import hashlib  # noqa: PLC0415
    return f"{path}#m-{date}-{hashlib.sha1(text.encode('utf-8')).hexdigest()[:8]}"


# --------------------------------------------------------------------------
# Horizon — how far ahead a goal reaches (design D5)
# --------------------------------------------------------------------------

HORIZONS = ("quarter", "half", "year")


def _horizon_of(page: Page) -> str:
    v = page.fields.get("horizon")
    return v if v in HORIZONS else "quarter"


def _horizon_errors(pages: list, only: set | None = None) -> list:
    """An error for every live goal under a goal whose horizon is not longer
    than its own — in every mode, a v19 goal-under-goal pair included (all of
    which have the default, equal, horizon). `only` (store-relative paths)
    keeps the pairs that involve one of those pages."""
    index = _RefIndex(pages)
    out = []
    for child in pages:
        f = child.fields
        if f.get("kind") != "goal" or f.get("status") in ("done", "archived"):
            continue
        parent = index.parent_of(child)
        if parent is None or parent.fields.get("kind") != "goal":
            continue
        hc, hp = _horizon_of(child), _horizon_of(parent)
        if HORIZONS.index(hp) > HORIZONS.index(hc):
            continue
        if only is not None and not {rel(child.path), rel(parent.path)} & only:
            continue
        longer = HORIZONS.index(hc) + 1
        remedy = (f"`brain set {parent.slug} horizon {HORIZONS[longer]}` or re-parent the child"
                  if longer < len(HORIZONS) else "re-parent the child")
        out.append(f"{rel(child.path)}: horizon nesting — goal [[{page_ref(child)}]] ({hc}) "
                   f"sits under goal [[{page_ref(parent)}]] ({hp}), and a parent goal must "
                   f"reach further than its child: {remedy}")
    return out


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


def _goal_rollup(pages: list, cfg: Config, qctx: dict) -> list:
    """The goals layer, derived entirely at read time. Per live quarter goal (a
    half- or year-horizon goal is planned beyond the quarter: it has its own
    `day` section, and is never orphaned or stalled): its live
    children (WORK_KINDS pages whose `parent` names it), milestone counts and
    the two week-plan flags — ORPHANED (no live child to move it) and STALLED
    (the goal and every live child without activity for more than
    `quiet.goal_stall` days; activity anywhere among them clears it)."""
    out = []
    for g in pages:
        if g.fields.get("kind") != "goal" or g.fields.get("status") not in LIVE_STATUSES \
                or _horizon_of(g) != "quarter":
            continue
        children = _live_children(g, pages)
        q = _quiet(g, cfg, qctx["as_of"], qctx)
        out.append({
            "page": g, "children": children, "quiet": q.days,
            "child_quiet": [_quiet(c, cfg, qctx["as_of"], qctx).days for c in children],
            "milestones": _milestones(g),
            "orphaned": not children, "stalled": q.over,
        })
    return out


def _goal_json(g: dict) -> dict:
    ms = g["milestones"]
    return dict(
        page_json(g["page"]), quiet_days=g["quiet"],
        milestones=None if ms is None else {"done": ms[0], "total": ms[1]},
        orphaned=g["orphaned"], stalled=g["stalled"],
        children=[dict(page_json(c), quiet_days=q)
                  for c, q in zip(g["children"], g["child_quiet"])])


def _undigested_raw(pages: list) -> tuple:
    """(files, drifted). `files`: every raw/ markdown file but the inbox's that no
    digest page's `source` names, sorted by path (the one rule for what counts
    as digested, shared by health and the inbox read model). `drifted`: digest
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
    files = [f for f in (sorted(raw.rglob("*.md")) if raw.is_dir() else [])
             if not rel(f).startswith(INBOX_DIR + "/") and f.resolve() not in digested]
    return files, drifted


def _raw_digests(pages: list) -> tuple:
    """(undigested, drifted). `undigested`: (raw path, KiB, days since its
    filename's capture date or None) for each undigested raw/ markdown file of
    at least DIGEST_MIN_BYTES. `drifted`: see `_undigested_raw`."""
    files, drifted = _undigested_raw(pages)
    undigested = []
    for f in files:
        size = f.stat().st_size
        if size < DIGEST_MIN_BYTES:
            continue
        m = re.match(r"(\d{4}-\d{2}-\d{2})-", f.name)
        undigested.append((rel(f), size // 1024, days_since(m.group(1)) if m else None))
    return undigested, drifted


def _collect(stale_flag: int | None, cfg: Config,
             clock_budget: float | None = ACTIVITY_BUDGET) -> dict:
    # One unreadable file (a non-UTF-8 export dropped into resources/, say)
    # must not take review/health down with a traceback: health runs
    # unattended, and a crash there silently blanks ALL vitals. The gate
    # (check) still hard-fails on such files; here they become a signal.
    pages, unreadable = [], []
    for path in all_pages():
        try:
            pg = parse_page(path)
        except StoreLocked:
            continue            # a working file left as ciphertext: the `encryption` token
        except (UnicodeDecodeError, OSError):
            unreadable.append(rel(path))
            continue
        if pg.has_fm:
            pages.append(pg)
    live = [p for p in pages if is_live_work(p)]
    undigested, drifted = _raw_digests(pages)
    index = _RefIndex(pages)
    as_of = _today()
    act = _activity(pages, cfg, as_of, budget=clock_budget)
    # The goal stall answers to `quiet.goal_stall` alone (only `q --stale` gives
    # it a flag); `--stale` overrides every other page's `quiet_days`.
    qctx = {"activity": act, "pages": pages, "index": index, "flag": stale_flag,
            "as_of": as_of}
    quiet, thresholds, quiet_days = [], {}, {}
    for p in live:
        q = _quiet(p, cfg, as_of, qctx)
        quiet_days[rel(p.path)] = q.days
        if p.fields.get("kind") == "goal":
            continue                      # a goal is stalled or orphaned, never quiet
        thresholds[rel(p.path)] = q.threshold
        if q.over:
            quiet.append((p, q.days))
    grace = cfg["verify.grace_days"]

    return {
        "undigested": undigested,
        "digest_drift": drifted,
        "focus_pointer": _read_focus(),
        "goals": _goal_rollup(pages, cfg, qctx),
        "focus": [p for p in live if p.fields.get("attention") == "focus"],
        "working": [p for p in live if not p.fields.get("attention")],
        "tracking": [p for p in live if p.fields.get("attention") == "tracking"],
        "blocked": [p for p in pages if p.fields.get("status") == "blocked"],
        "quiet": sorted(quiet, key=lambda t: -t[1]),
        "thresholds": thresholds,
        "quiet_days": quiet_days,
        "activity": act,
        # Never verified, and at least `verify.grace_days` old (0 = at once).
        "unverified": [p for p in live if not p.fields.get("verified")
                       and ((age := days_since(p.fields.get("created") or "")) is None
                            or age >= grace)],
        "oversized": sorted(((p, n) for p in pages
                             if (n := _page_lines(p)) > OVERSIZE_LINES),
                            key=lambda t: -t[1]),
        "unreadable": unreadable,
        "pages": pages,
    }


# --------------------------------------------------------------------------
# The activity clock (design M6)
#
# "Quiet" means nobody did anything with a page, and a stamp ritual must not
# reset that: setting `verified`, `next` or `due` is bookkeeping, not work. A
# page's activity is the newest of (a) a commit that changed a body line
# outside the generated regions, or its `status:` line; (b) the same change,
# uncommitted (dated today); (c) a log line naming the page, added by a commit
# that did not change only the page's frontmatter; (d) its `created` date.
# Dates are author dates (`%as`): the post-commit rebase rewrites committer
# dates. Mechanical commits (subject `brain sync:` or the Brain-Mechanical
# trailer) and merge commits do not count; the merged commits do.
#
# One path-limited `git log --raw` pass gives the changed paths and blob ids;
# the contents come from one `cat-file --batch` (`_blobs`), and the diff, the
# frontmatter extents and rename pairing are done here, never by git: an
# encrypted rename with edits is invisible to git's own rename detection.
# The result is cached in `.git/brain/activity-v<ALGO>.json`, keyed by HEAD
# and the paths the history read covers: paths, dates and object ids only,
# never page text.
# --------------------------------------------------------------------------

PAGE_BUCKETS = tuple(REQUIRED_BUCKETS + OPTIONAL_BUCKETS)
LOG_ARCHIVE = "log-archive"
MECHANICAL_SUBJECT = "brain sync:"
_CLOCK_CHUNK = 200         # commits whose blobs are read in one batch
# Every path the history read covers. The cache records it, so a bucket added
# later is a full rebuild, not a cache that never read that bucket's history.
_CLOCK_PATHS = (*PAGE_BUCKETS, "log.md", LOG_ARCHIVE)
_LOG_FORMAT = "%x01%H%x00%as%x00%(trailers:key=Brain-Mechanical,valueonly,separator=%x2C)%x00%s%x00"
_RAW_RE = re.compile(rb":(\d{6}) (\d{6}) ([0-9a-f]{40,64}) ([0-9a-f]{40,64}) ([A-Z])\d*\0([^\0]*)\0")
_LINK_BLANK_RE = re.compile(r"\[\[[^\]\n]*\]\]")
_WS_RE = re.compile(r"\s+")
_NULL_ID = re.compile(r"^0+$")


class GitReadError(Exception):
    """A git read the clock depends on failed (a missing object, a git error)."""


class NotInHead(GitReadError):
    """The path has no blob in HEAD (a new file, or no commit yet): git answered,
    so unlike every other read error this one means "absent"."""


class _Overrun(Exception):
    """The clock's time budget ran out."""


class Activity(NamedTuple):
    """What the activity clock found: `ok` or `degraded` (with why), and the date
    of each page's last activity as {store-relative path: (YYYY-MM-DD, evidence)}.
    Degraded, the dates are each page's `created` only."""
    state: str
    detail: str | None
    dates: dict


def _is_page_path(p: str) -> bool:
    return p.endswith(".md") and "/" in p and p.split("/", 1)[0] in PAGE_BUCKETS


def _is_log_path(p: str) -> bool:
    return p == "log.md" or (p.startswith(LOG_ARCHIVE + "/") and p.endswith(".md"))


def _fold(line: str) -> str:
    """A line with every wikilink blanked to `[[]]` and all whitespace removed:
    what is left is what a person wrote. Two lines equal after folding differ
    only by a link rewrite (`brain mv`) or whitespace."""
    return _WS_RE.sub("", _LINK_BLANK_RE.sub("[[]]", line))


def _decode(b) -> str | None:
    if b is None:
        return None
    text = b.decode("utf-8", "replace") if isinstance(b, bytes) else b
    return text.replace("\r\n", "\n")


def _substance(text: str | None) -> tuple:
    """(status, folded body lines) of a page's text: the parts whose change is
    activity. Generated regions are blanked, empty lines dropped, CRLF read as
    LF. A page without a closing `---` is all body (parse_page's reading)."""
    text = _decode(text)
    if text is None:
        return (None, ())
    page = parse_page(Path("<clock>"), text)
    status = page.fields.get("status") if page.has_fm else None
    body = _blank_generated(page.body if page.has_fm else text)
    lines = tuple(f for ln in body.split("\n") if (f := _fold(ln)))
    return (None if status is None else str(status), lines)


def _raw_body(text: str | None) -> str | None:
    """A page's body as written (CRLF read as LF), for telling a change confined
    to the frontmatter from a body change that is not substantive (a link
    rewrite, whitespace)."""
    text = _decode(text)
    return None if text is None else parse_page(Path("<clock>"), text).body


def _substantive(old: str | None, new: str | None) -> bool:
    """Whether going from `old` to `new` (None: absent) is activity on the page."""
    return _substance(old) != _substance(new)


def _log_diff(old: str | None, new: str | None) -> tuple:
    """(removed, added) going from one log file's `old` to its `new` (None:
    absent): the folded non-blank lines the change removes, and the
    (folded, raw) non-blank lines it adds, by a diff of the folded lines."""
    a_raw = (_decode(old) or "").split("\n")
    b_raw = (_decode(new) or "").split("\n")
    a, b = [_fold(x) for x in a_raw], [_fold(x) for x in b_raw]
    removed, added = [], []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag in ("delete", "replace"):
            removed.extend(x for x in a[i1:i2] if x)
        if tag in ("insert", "replace"):
            added.extend((b[j], b_raw[j]) for j in range(j1, j2) if b[j])
    return removed, added


def _log_net(changes) -> list:
    """The raw lines a commit adds to its log files, `changes` being every
    (old, new) log-file pair it touches (None: absent). Compared folded, so a
    whitespace reflow or a link rewrite adds nothing; and the lines the commit
    removes from any of them are pooled first, so a line moved within a file
    or between files (a rotation from log.md into log-archive/, by any commit
    message) is not new."""
    diffs = [_log_diff(old, new) for old, new in changes]
    pool: dict = {}
    for removed, _ in diffs:
        for x in removed:
            pool[x] = pool.get(x, 0) + 1
    out = []
    for _, added in diffs:
        for folded, raw in added:
            if pool.get(folded):
                pool[folded] -= 1
                continue
            out.append(raw)
    return out


def _log_added(old: str | None, new: str | None) -> list:
    """The non-blank lines `new` adds to one log file over `old` (`_log_net`
    for a single file)."""
    return _log_net([(old, new)])


def _stem_index(paths) -> dict:
    stems: dict = {}
    for p in paths:
        stems.setdefault(Path(p).stem, []).append(p)
    return stems


def _log_targets(line: str, pages, stems: dict | None = None) -> set:
    """The page paths a log line names, resolved like the linter: a path form
    must exist, a bare stem must name exactly one page (an ambiguous stem names
    none). `[[x|label]]` and `[[x#heading]]` name x."""
    if stems is None:
        stems = _stem_index(pages)
    out = set()
    for m in WIKILINK_RE.finditer(line):
        target = m.group(1).strip()
        if "/" in target:
            p = target.removesuffix(".md") + ".md"
            if p in pages:
                out.add(p)
        else:
            hits = stems.get(target, [])
            if len(hits) == 1:
                out.add(hits[0])
    return out


def _pair_renames(dels: list, adds: list, texts: dict) -> list:
    """Pair a commit's deleted and added pages into renames, the same way for
    plaintext and encrypted pages: equal blob ids first, then by the `difflib`
    ratio of their lines (>= 0.5, git's default similarity), greedily from the
    highest, ties by path. `dels` and `adds` are (path, blob id); `texts` maps
    blob ids to text. Returns (old path, new path) pairs."""
    dels, adds = sorted(dels), sorted(adds)
    used_d, used_a, pairs = set(), set(), []
    by_id: dict = {}
    for path, oid in dels:
        by_id.setdefault(oid, []).append(path)
    for apath, aid in adds:
        for dpath in by_id.get(aid, []):
            if dpath not in used_d:
                used_d.add(dpath)
                used_a.add(apath)
                pairs.append((dpath, apath))
                break
    rest_d = [(p, i) for p, i in dels if p not in used_d]
    rest_a = [(p, i) for p, i in adds if p not in used_a]
    if not rest_d or not rest_a:
        return pairs
    lines = {oid: (_decode(texts.get(oid)) or "").split("\n") for _, oid in rest_d + rest_a}
    scored = []
    for dpath, did in rest_d:
        for apath, aid in rest_a:
            sm = difflib.SequenceMatcher(None, lines[did], lines[aid], autojunk=False)
            if sm.real_quick_ratio() < 0.5 or sm.quick_ratio() < 0.5:
                continue
            r = sm.ratio()
            if r >= 0.5:
                scored.append((-r, dpath, apath))
    for _, dpath, apath in sorted(scored):
        if dpath in used_d or apath in used_a:
            continue
        used_d.add(dpath)
        used_a.add(apath)
        pairs.append((dpath, apath))
    return pairs


def _remaining(deadline: float | None) -> float | None:
    if deadline is None:
        return None
    left = deadline - time.monotonic()
    if left <= 0:
        raise _Overrun()
    return left


def _clock_git(args: list, deadline: float | None, *, binary: bool = False,
               input_bytes: bytes | None = None) -> RunResult:
    # The clock runs detached after every commit and in the day/session hooks,
    # so none of its reads may take index.lock (a concurrent `git add` would
    # fail): every read passes --no-optional-locks, and the working-tree read is
    # the plumbing `diff-index`, never the `diff` porcelain, which refreshes a
    # stat-dirty index under index.lock whatever that flag says.
    r = _run(["git", "--no-optional-locks", "-C", str(brain_dir()), *args], _remaining(deadline),
             binary=binary, input_bytes=input_bytes)
    if r.state == "timeout":
        raise _Overrun()
    return r


# The first bytes of every file git-crypt has encrypted.
CRYPT_HEADER = b"\0GITCRYPT\0"


def _head_text(relp: str) -> str:
    """The text of `relp` as HEAD records it, read through `_blobs` (the reader
    that decrypts). Raises GitReadError when it cannot be read, or when what
    comes back is still ciphertext: a check that compares with HEAD must never
    compare with nothing."""
    r = _git_store("rev-parse", "--verify", "-q", f"HEAD:{relp}")
    oid = r.stdout.strip() if r.state == "ok" else ""
    if not re.fullmatch(r"[0-9a-f]{40,64}", oid):
        if r.returncode == 1 and not (r.stderr or "").strip():     # `rev-parse -q`: no such object
            raise NotInHead(f"HEAD:{relp} is not in HEAD")
        raise GitReadError(f"HEAD:{relp}: {r.detail or _git_failure('rev-parse', r)}")
    data = _blobs([(oid, relp)])[oid]
    if data.startswith(CRYPT_HEADER):
        raise GitReadError(f"HEAD:{relp} is still encrypted")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise GitReadError(f"HEAD:{relp} is not UTF-8: {e}") from None


def _raw_blobs(pairs, deadline: float | None = None) -> dict:
    """{blob id: raw bytes} for (blob id, path) pairs, in first-seen order, from
    one `git cat-file --batch`: what git stores, ciphertext included (the gate
    and pre-push read these, never a filtered copy). Fails closed: a missing
    object, an object that is not a blob or a git error raises GitReadError,
    never a short answer."""
    ids = list(dict.fromkeys(oid for oid, _ in pairs))
    if not ids:
        return {}
    r = _clock_git(["cat-file", "--batch"], deadline, binary=True,
                   input_bytes=("\n".join(ids) + "\n").encode("ascii"))
    if r.state != "ok":
        raise GitReadError(f"git cat-file: {r.detail}")
    data, pos, out = r.stdout, 0, {}
    for oid in ids:
        nl = data.find(b"\n", pos)
        if nl == -1:
            raise GitReadError(f"git cat-file: output ends before {oid}")
        header = data[pos:nl].decode("ascii", "replace").split()
        if len(header) != 3 or header[0] != oid or header[1] != "blob":
            raise GitReadError(f"git cat-file: {oid}: {' '.join(header[1:]) or 'no answer'}")
        size = int(header[2])
        out[oid] = data[nl + 1:nl + 1 + size]
        pos = nl + 1 + size + 1
    return out


class BlobError(GitReadError):
    """An encrypted blob that did not decrypt: no key (a locked checkout), a
    tampered or truncated blob, or one encrypted twice. Never text."""


# Decrypted blobs of this process, by (blob id, path): content-addressed, so
# never stale. The gate's G3 decrypts every changed entry, and the reads that
# follow in the same run (the staged pages, the config) take them from here.
_DECRYPTED: dict = {}
_DECRYPT_WORKERS = 8


def _decrypt(oid: str, path: str, deadline: float | None) -> bytes:
    """One encrypted blob through git's own smudge route (`cat-file --filters
    --path`). A non-zero exit, or output that still starts with the header
    (the filter is off, or the file was encrypted twice), raises BlobError."""
    key = (oid, path)
    if key in _DECRYPTED:
        return _DECRYPTED[key]
    r = _clock_git(["cat-file", "--filters", f"--path={path}", oid], deadline, binary=True)
    if r.state != "ok":
        raise BlobError(f"{path}: does not decrypt ({r.detail or 'git cat-file --filters failed'})")
    if r.stdout.startswith(CRYPT_HEADER):
        raise BlobError(f"{path}: still ciphertext after decryption (no key here, or encrypted "
                        f"twice)")
    _DECRYPTED[key] = r.stdout
    return r.stdout


def _decrypt_many(pairs: list, deadline: float | None) -> dict:
    """{(oid, path): plaintext} for encrypted (oid, path) pairs, up to
    _DECRYPT_WORKERS processes at a time. The first failure raises."""
    todo = [k for k in dict.fromkeys(pairs) if k not in _DECRYPTED]
    if len(todo) > 1:
        from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415
        with ThreadPoolExecutor(max_workers=min(_DECRYPT_WORKERS, len(todo))) as pool:
            futures = [pool.submit(_decrypt, oid, path, deadline) for oid, path in todo]
            for f in futures:
                f.result()
    return {k: _decrypt(k[0], k[1], deadline) for k in dict.fromkeys(pairs)}


def _blobs(pairs, deadline: float | None = None) -> dict:
    """{blob id: plaintext bytes} for (blob id, path) pairs: one raw `git
    cat-file --batch`, then, for each blob that starts with the git-crypt
    header, git's decrypting read under the path that came with it (§D7
    "Reading ciphertext"). A blob without the header is returned as it is (the
    fixed files; a plain store). Fails closed: GitReadError for a git failure,
    BlobError for a blob that does not decrypt."""
    pairs = list(pairs)
    raw = _raw_blobs(pairs, deadline)
    first_path: dict = {}
    for oid, path in pairs:
        first_path.setdefault(oid, path)
    enc = [(oid, first_path[oid]) for oid in raw if raw[oid].startswith(CRYPT_HEADER)]
    if enc:
        plain = _decrypt_many(enc, deadline)
        for (oid, path), data in plain.items():
            raw[oid] = data
    return raw


# --------------------------------------------------------------------------
# Encryption (git-crypt) — design §D7
#
# Every tracked file is ciphertext except the three git and git-crypt must
# read before anything is decrypted: `.gitattributes` and `.gitignore` (fixed
# bytes) and `.git-crypt/` (git-crypt's own). Nothing about the scope is
# configurable. A store is in exactly one state (`_crypt_state`): `unlocked`
# (the only state that is written, committed or pushed), `locked` (a clone
# with no key or no filter), or `plain` (never encrypted: read, never
# written). A directory that is not a git repository at all is `off`.
# --------------------------------------------------------------------------

# The fixed `.gitattributes`: one constant, written by `brain init` and `sync`,
# compared byte for byte by G4. There is no generator.
GITATTRIBUTES = (
    "# brain: every file is encrypted with git-crypt except the three below. "
    "Written by brain; do not edit.\n"
    "* filter=git-crypt diff=git-crypt\n"
    "/.gitattributes !filter !diff\n"
    "/.gitignore !filter !diff\n"
    "/.git-crypt/** !filter !diff\n")
# The plaintext paths: the two fixed files and git-crypt's directory.
FIXED_FILES = (".gitattributes", ".gitignore")
CRYPT_DIR = ".git-crypt"
# git-crypt's own `.git-crypt/.gitattributes` (165 bytes, written by
# `add-gpg-user`); a slow test pins it against the packaged git-crypt.
GITCRYPT_ATTRIBUTES = (b"# Do not edit this file.  To specify the files to encrypt, create your own\n"
                       b"# .gitattributes file in the directory where your files are.\n"
                       b"* !filter !diff\n*.gpg binary\n")
_KEY_FILE_RE = re.compile(r"\.git-crypt/keys/default/0/[0-9A-Fa-f]{40}\.gpg")
# The blob ids of every form a released CLI wrote at each fixed path (§D7
# "Fixed bytes across releases"). Append-only: history keeps older forms, and
# P1 and `encrypt --status --deep` accept any member; G4 accepts only today's.
RELEASED_FIXED = {
    ".gitattributes": frozenset({"2ddd4e18f38d018acefb33f3f5ebb00cdffbbb9b"}),     # v20
    ".gitignore": frozenset({"bb16f8af85849c246a0b15c4fccdba1ceaeb9bd8",          # v20
                             "c92fb9d0862a5e9fe0a79dafd1551379b81abd4b"}),        # + .playwright-mcp/
    ".git-crypt/.gitattributes": frozenset({"665b10e8f03300617d75dd31b52dc9e2619bb26c"}),  # 0.8.0
}
# The git-crypt this CLI sets the filter to: BRAIN_GITCRYPT, else the path the
# Nix build bakes in, else git-crypt on PATH (resolved to an absolute path,
# because an agent's hook has no profile on PATH).
_GITCRYPT = "@gitcrypt@"


def _git_blob_id(data: bytes) -> str:
    """The SHA-1 blob id git gives `data` (what RELEASED_FIXED holds)."""
    import hashlib  # noqa: PLC0415
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()  # noqa: S324 — git's id


def _gitcrypt_path() -> str | None:
    """The absolute path of the git-crypt to configure, or None."""
    env = os.environ.get("BRAIN_GITCRYPT")
    cand = env or (None if _GITCRYPT.startswith("@") else _GITCRYPT) or shutil.which("git-crypt")
    if not cand:
        return None
    if not os.path.isabs(cand):
        found = shutil.which(cand)
        cand = found and os.path.abspath(found)
    return cand if cand and os.path.isfile(cand) and os.access(cand, os.X_OK) else None


def _fixed_gitignore() -> bytes:
    """The template's `.gitignore`: the only bytes a store's may hold (Q30)."""
    tpl = template_dir()
    if tpl is None or not (tpl / ".gitignore").is_file():
        raise ConfigUnavailable("the canonical template's .gitignore was not found — rebuild "
                                "this machine, or set BRAIN_TEMPLATE_DIR")
    return (tpl / ".gitignore").read_bytes()


def _is_plaintext_path(relp: str) -> bool:
    """The paths that are stored in plaintext: the two fixed files at the
    root and everything under `.git-crypt/`."""
    return relp in FIXED_FILES or relp.startswith(CRYPT_DIR + "/")


class StoreLocked(Exception):
    """A working file that is still ciphertext: the store is locked, or this
    one file was left encrypted. Never parsed as text."""

    def __init__(self, path):
        self.path = Path(path)
        super().__init__(f"{self.path}: still ciphertext")


def _read_store(path, binary: bool = False, errors: str = "strict"):
    """A file of the store's working tree: every read of a page, index.md,
    log.md, a MOC, workspaces.md, PERSONAL.md, brain.toml, .brain-version or
    raw/ comes through here. Raises StoreLocked when the file starts with the
    git-crypt header (and the OSError or UnicodeDecodeError of a plain read)."""
    data = Path(path).read_bytes()
    if data.startswith(CRYPT_HEADER):
        raise StoreLocked(path)
    return data if binary else data.decode("utf-8", errors)


class CryptState(NamedTuple):
    state: str              # unlocked | locked | plain | off
    detail: str | None      # what the state rests on
    remedy: str | None      # the command that fixes it (locked and plain)
    hooks: bool = True      # the hooks check passes (only judged when locked)
    needs_key: bool = False  # locked for want of the key, not a broken filter: unlockable


def _crypt_config() -> dict:
    """{key: value} of the git-crypt filter and diff keys, every scope."""
    r = _git_store("config", "-z", "--get-regexp", r"^(filter|diff)\.git-crypt\.")
    out = {}
    for rec in r.stdout.split("\0") if r.state == "ok" else ():
        key, _, val = rec.partition("\n")
        if key:
            out[key.lower()] = val
    return out


_FILTER_KEYS = (("filter.git-crypt.clean", "clean"), ("filter.git-crypt.smudge", "smudge"),
                ("diff.git-crypt.textconv", "diff"))


def _filter_problem(cfg: dict) -> str | None:
    """Why the filter cannot run (None when it can): each of the three keys
    names an existing executable by absolute path with git-crypt's verb, and
    `filter.git-crypt.required` is true."""
    for key, verb in _FILTER_KEYS:
        val = cfg.get(key)
        if not val:
            return f"{key} is not set"
        try:
            words = shlex.split(val)
        except ValueError:
            return f"{key} cannot be read: {val!r}"
        if len(words) != 2 or words[1] != verb or not os.path.isabs(words[0]):
            return f"{key} is not `<absolute git-crypt> {verb}`: {val!r}"
        if not (os.path.isfile(words[0]) and os.access(words[0], os.X_OK)):
            return f"{key} names a missing program: {words[0]}"
    if cfg.get("filter.git-crypt.required", "").strip().lower() not in ("true", "yes", "on", "1"):
        return "filter.git-crypt.required is not true"
    return None


def _git_dir() -> Path | None:
    """This checkout's own git directory (`--git-dir`, not the common one: a
    linked worktree needs its own key), absolute; None when git cannot say."""
    r = _git_store("rev-parse", "--absolute-git-dir")
    return Path(r.stdout.strip()) if r.state == "ok" and r.stdout.strip() else None


def _key_file(gitdir: Path) -> Path:
    return gitdir / "git-crypt" / "keys" / "default"


def _head_signs_encryption() -> bool:
    """HEAD's `.gitattributes` has a `filter=git-crypt` line, or HEAD holds a
    `.git-crypt/` entry."""
    r = _git_store("ls-tree", "-z", "HEAD", "--", ".gitattributes", CRYPT_DIR)
    if r.state != "ok":
        return False
    for entry in r.stdout.split("\0"):
        meta, _, path = entry.partition("\t")
        parts = meta.split()
        if path == CRYPT_DIR:
            return True
        if path == ".gitattributes" and len(parts) == 3 and parts[1] == "blob":
            try:
                data = _raw_blobs([(parts[2], path)])[parts[2]]
            except GitReadError:
                return False
            if _names_the_filter(data.decode("utf-8", "replace")):
                return True
    return False


def _names_the_filter(text: str) -> bool:
    return any(re.search(r"(^|\s)filter=git-crypt(\s|$)", ln) for ln in text.splitlines())


def _ciphertext_files(limit: int | None = None) -> list:
    """Tracked working files that start with the git-crypt header (a 10-byte
    read each), store-relative; at most `limit`."""
    r = _git_store("ls-files", "-z")
    out = []
    for relp in r.stdout.split("\0") if r.state == "ok" else ():
        if not relp or _is_plaintext_path(relp):
            continue
        try:
            with open(brain_dir() / relp, "rb") as f:   # 10 bytes: the header test only
                head = f.read(len(CRYPT_HEADER))
        except OSError:
            continue
        if head == CRYPT_HEADER:
            out.append(relp)
            if limit is not None and len(out) >= limit:
                break
    return out


def _crypt_state(hooks: bool = True) -> CryptState:
    """The store's encryption state: a total decision, taken in a fixed order
    (§D7 "States"). `unlocked` when the key file exists and the filter can
    run; else `locked` on any sign of encryption (a key file, a
    `filter=git-crypt` line in HEAD's or the working root `.gitattributes`, a
    `.git-crypt/` entry in HEAD, a tracked working file with the header); else
    `plain`. Filter keys alone decide nothing, and `.gitattributes` byte
    equality is G4's, not the state's. `off`: not a git repository at all."""
    store = brain_dir()
    if not (store / ".git").exists():
        return CryptState("off", "not a git repository", None)
    gitdir = _git_dir()
    if gitdir is None:
        return CryptState("locked", "git cannot say where the repository is",
                          f"check the repository: git -C {store} status")
    has_key = _key_file(gitdir).is_file()
    problem = _filter_problem(_crypt_config()) if has_key else None
    if has_key and problem is None:
        return CryptState("unlocked", "unlocked", None)
    signs = has_key
    if not signs:
        try:
            signs = _names_the_filter(_read_store(store / ".gitattributes", errors="replace"))
        except (OSError, StoreLocked):
            signs = False
    signs = signs or _head_signs_encryption() or bool(_ciphertext_files(limit=1))
    if not signs:
        return CryptState("plain", "plain", _plain_remedy())
    hooks_ok = not (hooks and _hooks_problems())
    if has_key:
        detail, remedy = f"the git-crypt filter cannot run ({problem})", "brain encrypt --repoint"
    else:
        detail, remedy = "no key on this checkout", "brain encrypt --unlock (needs your GPG key)"
    if not hooks_ok:
        remedy = f"brain hooks --install first, then {remedy}"
    return CryptState("locked", detail, remedy, hooks_ok, not has_key)


def _plain_remedy() -> str:
    return "create an encrypted store with `brain init` and copy its content in"


def _state_message(st: CryptState) -> str:
    """The refusal a writer, `commit` or `sync` prints in a locked or plain store."""
    if st.state == "plain":
        return f"this store is not encrypted: {st.remedy}"
    run = st.remedy.replace("brain hooks --install first, then ",
                            "`brain hooks --install` first, then ")
    for cmd in ("brain encrypt --unlock", "brain encrypt --repoint"):
        run = run.replace(cmd, f"`{cmd}`")
    return f"store is locked (git-crypt): run {run}"


def _require_writable() -> None:
    """Every writer, `commit` and `sync`, before touching a file: only an
    unlocked store (or a directory that is no repository at all) is written."""
    st = _crypt_state()
    if st.state in ("locked", "plain"):
        die(_state_message(st))



class _Commit(NamedTuple):
    sha: str
    date: str
    mechanical: bool
    changes: list           # (status, old id, new id, path)


def _parse_raw(chunk: bytes) -> list:
    out = []
    for m in _RAW_RE.finditer(chunk):
        mode_old, mode_new = m.group(1), m.group(2)
        # Regular files only: a symlink or a submodule is not a page.
        if mode_old not in (b"000000", b"100644", b"100755") \
                or mode_new not in (b"000000", b"100644", b"100755"):
            continue
        status = m.group(5).decode()
        out.append(("M" if status == "T" else status, m.group(3).decode(), m.group(4).decode(),
                    m.group(6).decode("utf-8", "surrogateescape")))
    return out


def _clock_log(since: str | None, deadline: float | None) -> list:
    """The non-merge commits after `since` up to HEAD (all of them when None),
    oldest first, each with its changes to pages and log files."""
    rng = f"{since}..HEAD" if since else "HEAD"
    r = _clock_git(["log", "--no-merges", "--full-history", "--raw", "-z", "--no-renames",
                    "--abbrev=40", "--reverse", "--topo-order", f"--format={_LOG_FORMAT}", rng,
                    "--", *_CLOCK_PATHS], deadline, binary=True)
    if r.state != "ok":
        raise GitReadError(f"git log: {r.detail}")
    commits = []
    for rec in r.stdout.split(b"\x01")[1:]:
        parts = rec.split(b"\0", 4)
        if len(parts) < 5:
            raise GitReadError("git log: unreadable record")
        sha, date, trailer, subject, rest = (x.decode("utf-8", "replace") if i < 4 else x
                                             for i, x in enumerate(parts))
        mech = _is_mechanical(subject, trailer)
        commits.append(_Commit(sha, date, mech, _parse_raw(rest)))
    return commits


def _is_mechanical(subject: str, trailers: str) -> bool:
    """A `brain sync:` subject, or a `Brain-Mechanical` trailer whose value is
    exactly `true` (`trailers` being every such value, comma-separated)."""
    return subject.startswith(MECHANICAL_SUBJECT) or any(
        v.strip().lower() == "true" for v in trailers.split(","))


def _bump(dates: dict, path: str, date: str, kind: str, sha: str, strict: bool = False) -> None:
    cur = dates.get(path)
    if cur is None or date > cur[0] or (not strict and date == cur[0]):
        dates[path] = [date, kind, sha]


def _clock_apply(commits: list, pages: dict, dates: dict, deadline: float | None) -> None:
    """Fold commits (oldest first) into `pages` ({path: blob id}, the page set
    after the last commit read) and `dates` ({path: [date, kind, commit]})."""
    subst: dict = {}
    raw: dict = {}

    def sub(oid, blobs):
        if oid is None:
            return _substance(None)
        if oid not in subst:
            subst[oid] = _substance(blobs[oid])
        return subst[oid]

    def fm_only(old, new, blobs):
        # Not substantive, and the body is byte for byte the same: the change
        # was confined to the frontmatter (the status line is substance).
        for oid in (old, new):
            if oid not in raw:
                raw[oid] = _raw_body(blobs[oid])
        return sub(old, blobs) == sub(new, blobs) and raw[old] == raw[new]

    for start in range(0, len(commits), _CLOCK_CHUNK):
        chunk = commits[start:start + _CLOCK_CHUNK]
        need = []
        for c in chunk:
            has_d = any(s == "D" and _is_page_path(p) for s, _, _, p in c.changes)
            has_a = any(s == "A" and _is_page_path(p) for s, _, _, p in c.changes)
            for s, old, new, p in c.changes:
                if not (_is_page_path(p) or _is_log_path(p)):
                    continue
                # A deleted log file's lines count as removed (a move out of it).
                if s != "A" and (s != "D" or _is_log_path(p) or (has_a and _is_page_path(p))):
                    need.append((old, p))
                if s != "D":
                    need.append((new, p))
        blobs = _blobs(need, deadline)
        for c in chunk:
            _remaining(deadline)
            dels, adds, mods, logs = [], [], [], []
            for s, old, new, p in c.changes:
                if _is_log_path(p):
                    logs.append((None if s == "A" else old, None if s == "D" else new))
                elif _is_page_path(p):
                    if s == "D":
                        dels.append((p, old))
                    elif s == "A":
                        adds.append((p, new))
                    else:
                        mods.append((p, old, new))
            texts = {oid: blobs.get(oid) for _, oid in dels + adds}
            pairs = _pair_renames(dels, adds, texts) if dels and adds else []
            paired_d = {d for d, _ in pairs}
            touched = {}                 # page path -> substantive change in this commit?
            fm_paths = set()             # pages whose change was frontmatter only
            old_id = dict(dels)
            for p, _ in dels:
                pages.pop(p, None)
                if p not in paired_d:
                    dates.pop(p, None)
            new_id = dict(adds)
            for d, a in pairs:
                if d in dates:
                    dates[a] = dates.pop(d)
                pages[a] = new_id[a]
                touched[a] = sub(old_id[d], blobs) != sub(new_id[a], blobs)
                if fm_only(old_id[d], new_id[a], blobs):
                    fm_paths.add(a)
            paired_a = {a for _, a in pairs}
            for p, new in adds:
                if p not in paired_a:
                    pages[p] = new
                    touched[p] = sub(None, blobs) != sub(new, blobs)
            for p, old, new in mods:
                pages[p] = new
                touched[p] = sub(old, blobs) != sub(new, blobs)
                if fm_only(old, new, blobs):
                    fm_paths.add(p)
            if c.mechanical:
                continue
            for p, changed in touched.items():
                if changed:
                    _bump(dates, p, c.date, "commit", c.sha)
            if not logs:
                continue
            stems = _stem_index(pages)
            texts = [(blobs[old] if old else None, blobs[new] if new else None) for old, new in logs]
            for line in _log_net(texts):
                for p in _log_targets(line, pages, stems):
                    # Not when the commit changed only the page's frontmatter:
                    # a review stamp with a "reviewed [[p]]" entry is no work.
                    # A body link rewrite or a reflow with an entry still counts.
                    if p in fm_paths:
                        continue
                    _bump(dates, p, c.date, "log", c.sha, strict=True)


def _activity_cache_path(gitdir: Path) -> Path:
    return gitdir / "brain" / f"activity-v{ACTIVITY_ALGO}.json"


def _cache_read(gitdir: Path) -> dict | None:
    import json  # noqa: PLC0415
    try:
        doc = json.loads(_activity_cache_path(gitdir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ok = (isinstance(doc, dict) and doc.get("algo") == ACTIVITY_ALGO
          and doc.get("paths") == list(_CLOCK_PATHS)
          and isinstance(doc.get("head"), str) and isinstance(doc.get("pages"), dict)
          and isinstance(doc.get("dates"), dict)
          and all(isinstance(v, list) and len(v) == 3 and all(isinstance(x, str) for x in v)
                  and DATE_RE.match(v[0]) for v in doc["dates"].values()))
    return doc if ok else None


def _cache_write(gitdir: Path, head: str, pages: dict, dates: dict) -> None:
    """Paths, dates and object ids only — never page text (a test greps it).
    A temp file then os.replace, so a reader never sees half a file. A store
    that cannot be written (read-only, full disk) just goes without."""
    import json  # noqa: PLC0415
    path = _activity_cache_path(gitdir)
    tmp = None
    try:
        path.parent.mkdir(exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".activity-", suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"algo": ACTIVITY_ALGO, "paths": list(_CLOCK_PATHS), "head": head,
                       "pages": pages, "dates": dates}, f, sort_keys=True)
        os.replace(tmp, path)
    except OSError:
        if tmp is not None:
            with contextlib.suppress(OSError):
                os.unlink(tmp)


def _clock_history(deadline: float | None) -> tuple:
    """(state, detail, {path: [date, kind, commit]} or None, head)."""
    store = brain_dir()
    if not (store / ".git").exists():
        return "degraded", "not a git repository", None, None
    r = _clock_git(["rev-parse", "--absolute-git-dir", "--is-shallow-repository"], deadline)
    lines = r.stdout.split() if r.state == "ok" else []
    if len(lines) != 2:
        return "degraded", f"git failed: {r.detail or 'rev-parse'}", None, None
    gitdir, shallow = Path(lines[0]), lines[1]
    if shallow == "true":
        return "degraded", "shallow clone: the history is incomplete", None, None
    h = _clock_git(["rev-parse", "--verify", "-q", "HEAD"], deadline)
    if h.state != "ok":
        return "ok", None, {}, None                  # no commit yet: nothing but `created`
    head = h.stdout.strip()
    cache = _cache_read(gitdir)
    if cache and cache["head"] == head:
        return "ok", None, cache["dates"], head
    since, pages, dates = None, {}, {}
    if cache:
        anc = _clock_git(["merge-base", "--is-ancestor", cache["head"], head], deadline)
        if anc.returncode == 0:
            since, pages, dates = cache["head"], cache["pages"], cache["dates"]
    _clock_apply(_clock_log(since, deadline), pages, dates, deadline)
    _cache_write(gitdir, head, pages, dates)
    return "ok", None, dates, head


def _clock_uncommitted(deadline: float | None) -> set:
    """Pages whose working copy differs substantively from HEAD (activity today).
    `diff-index` never writes the index: a stat-dirty entry is reported as
    changed (a null new id) and its working file is read and compared here."""
    r = _clock_git(["diff-index", "HEAD", "--raw", "-z", "--no-renames", "--abbrev=40", "--",
                    *PAGE_BUCKETS], deadline, binary=True)
    if r.state != "ok":
        raise GitReadError(f"git diff-index: {r.detail}")
    changed = [(s, old, p) for s, old, _, p in _parse_raw(r.stdout)
               if s != "D" and _is_page_path(p)]
    blobs = _blobs([(old, p) for s, old, p in changed if s != "A"], deadline)
    out = set()
    for s, old, p in changed:
        try:
            text = _read_store(brain_dir() / p, errors="replace")
        except (OSError, StoreLocked):
            continue
        if _substantive(None if s == "A" else blobs.get(old), text):
            out.add(p)
    return out


def _clock_warning(act: Activity) -> str | None:
    """The line a reader of quiet gets when the clock is degraded (None when it
    is ok): `review` prints it above "Gone quiet", `q --stale` on stderr."""
    if act.state == "ok":
        return None
    return (f"activity clock degraded ({act.detail}): quiet is judged on `created` only"
            f" — {TOKEN_TABLE['clock'][1]}")


def _evidence(entry) -> str:
    date, kind, sha = entry
    return f"commit {sha[:7]}" if kind == "commit" else f"log entry in commit {sha[:7]}"


def _activity(pages: list, cfg: Config, as_of, *, budget: float | None = ACTIVITY_BUDGET) -> Activity:
    """Each page's last activity (date, evidence), with the clock's state.
    `budget` seconds (None: no limit, the full build) for the history read;
    on overrun, a shallow clone, no git or a git failure the clock is
    `degraded` and every page's date is its `created` alone."""
    budget = _clock_budget(budget)
    deadline = None if budget is None else time.monotonic() + budget
    try:
        state, detail, hist, head = _clock_history(deadline)
        fresh = _clock_uncommitted(deadline) if head else set()
    except _Overrun:
        state, detail, hist, fresh = ("degraded", f"time budget exceeded ({budget:g} s)",
                                      None, set())
    except GitReadError as e:
        state, detail, hist, fresh = "degraded", str(e), None, set()
    today_s = as_of.isoformat()
    dates = {}
    for p in pages:
        r = rel(p.path)
        best = None
        c = str(p.fields.get("created") or "")
        if is_valid_date(c):
            best = (c, "created")
        h = (hist or {}).get(r)
        if h and (best is None or h[0] >= best[0]):
            best = (h[0], _evidence(h))
        if r in fresh:
            best = (today_s, "uncommitted change")
        if best:
            dates[r] = best
    return Activity(state, detail, dates)


def _activity_days(page: Page, act: Activity, as_of=None) -> int | None:
    """Days since `page`'s own last activity (None when it has no date)."""
    hit = act.dates.get(rel(page.path))
    if not hit:
        return None
    return ((as_of or _today()) - datetime.date.fromisoformat(hit[0])).days


def _effective_activity(page: Page, act: Activity, pages: list):
    """(date, evidence): a page's own activity, or for an area the newest of
    its own and every descendant's (area bodies rarely change; their work
    happens below them)."""
    best = act.dates.get(rel(page.path))
    if page.fields.get("kind") != "area":
        return best
    for d in _descendants(page, pages):
        h = act.dates.get(rel(d.path))
        if h and (best is None or h[0] > best[0]):
            best = (h[0], f"descendant {rel(d.path)}: {h[1]}")
    return best


class Quiet(NamedTuple):
    days: int | None            # days since its (effective) activity
    threshold: Resolved | None  # None for a goal
    over: bool                  # quiet past its threshold (a goal: stalled)


def _live_children(goal: Page, pages: list) -> list:
    return [c for c in pages if c is not goal and c.fields.get("kind") in WORK_KINDS
            and c.fields.get("status") in LIVE_STATUSES and _parent_match(c, goal)]


def _quiet(page: Page, cfg: Config, as_of, ctx: dict) -> Quiet:
    """The one quiet rule, per kind (design M6): a project or initiative by its
    own activity, an area by the newest of its own and its descendants', each
    against its resolved `quiet_days` (`ctx["flag"]` overrides); a blocked page
    by `quiet.blocked` (0 = never); a goal is never quiet, it STALLS when it and
    every live child have been quiet longer than `quiet.goal_stall` (or the
    flag, given as `ctx["stall_flag"]`); planned, idea, done and archived pages
    are never quiet. `ctx` holds `activity`, `pages` and `index`."""
    if not is_live_work(page):
        return Quiet(None, None, False)
    act, pages = ctx["activity"], ctx["pages"]

    def days_of(p):
        eff = _effective_activity(p, act, pages)
        return None if eff is None else (as_of - datetime.date.fromisoformat(eff[0])).days

    days = days_of(page)
    if page.fields.get("kind") == "goal":
        stall = ctx.get("stall_flag")
        stall = cfg["quiet.goal_stall"] if stall is None else stall
        # A page without a usable date can't vouch for movement, so it counts
        # as untouched rather than shielding the goal from the flag.
        stalled = all((q := days_of(p)) is None or q > stall
                      for p in [page, *_live_children(page, pages)])
        return Quiet(days, None, stalled)
    thr = _resolve_field(page, "quiet_days", cfg, ctx["index"], flag=ctx.get("flag"))
    return Quiet(days, thr, days is not None and not thr.never and days > thr.value)


# --------------------------------------------------------------------------
# The state: one pass over pages, dates, limits, dstask and activity (design M4)
#
# `_state` is what `day`, `health` and the SessionStart hook read, so they cannot
# disagree. It never writes, and it never fetches unless asked to.
# --------------------------------------------------------------------------

# token -> (class, remedy). The one table every consumer reads: Nix holds no token
# knowledge. Its order is the order tokens are reported in. A new workload token
# needs a section in `day` that shows its items (a test holds the two together).
TOKEN_TABLE = {
    "version_drift": ("store", "run `brain sync`"),
    "overdue": ("workload", "re-date it or finish it: brain day"),
    "quiet": ("workload", "touch it or park it: brain set <page> status planned"),
    "goals": ("workload", "give the goal live work or re-plan it: brain review"),
    "unverified": ("store", "check its claims, then brain set <page> verified <today>"),
    "inbox": ("store", "process it: /brain"),
    "log_quiet": ("store", "log what moved: brain log"),
    "log_size": ("store", "run `brain rotate-log`"),
    "undigested": ("store", "digest it: brain new resource <slug> --digest-of <file>"),
    "digest_drift": ("store", "run `brain check`"),
    "unreadable": ("store", "fix or move the file: brain check"),
    "links": ("store", "run `brain links`"),
    "now_rot": ("store", "rewrite mocs/now.md"),
    # behind and ahead: the remedy names the resolved store (_remote_remedy).
    "behind": ("store", "pull --rebase in the store before writing"),
    "ahead": ("store", "push the store"),
    "config": ("store", "run `brain config --check`"),
    "owed": ("workload", "answer or renegotiate it: brain day"),
    "due_soon": ("workload", "plan it: brain day"),
    "meetings": ("workload", "hold or re-plan it: brain meet <person>"),
    "review_missing": ("workload", "create the page: brain perf --new [<person>]"),
    "limit": ("workload", "park one: brain set <page> status planned"),
    "dstask": ("store", "check dstask and DSTASK_GIT_REPO"),
    "dstask_unmatched": ("store", "add the person's tag: dstask <id> modify +<tag>"),
    "clock": ("store", "run `brain activity --warm` (a shallow clone: git fetch --unshallow)"),
    "hooks": ("store", "run `brain hooks --install`"),
    "locked": ("store", "brain encrypt --unlock (needs your GPG key)"),
    "encryption": ("store", "brain encrypt --status"),
}
TOKEN_ORDER = {k: i for i, k in enumerate(TOKEN_TABLE)}
# The workload tokens' segments in the Workload line, in this order.
FLAG_ORDER = ("overdue", "due_today", "in_lead", "in_window", "owed_alert", "over_threshold",
              "stalled", "orphaned", "blocked", "focus", "tracking", "over_limit", "carried",
              "planned_past", "sensitive", "unscheduled")
REASONS = ("overdue", "owed_alert", "due_lead", "meeting_today", "focus", "owed", "due_soon",
           "quiet")
LIMIT_GROUPS = ("focus", "active", "tracking")
# -- actions (design v21 §3.1) -------------------------------------------------
# What an item offers is decided here and only here: the mod draws a button for
# each entry and runs its `argv` through `brain do --json`, filling `{value}`
# (the only placeholder) from `input`. A locked or plain store offers nothing,
# and nothing is offered for a feature the item does not have (a held or done
# page gets no Start, a store without series has no meeting action). No action
# is undoable: v21 has no undo. An action is one of two kinds: a write (`argv`,
# run through `brain do --json`) or a hand-off (`handoff`, `argv` null): the
# session gets the message of the `brain ui` template `handoff.key`, filled
# with `handoff.params` and the item's own fields (design v21 §3.4, §4.4).

def _actions_enabled() -> bool:
    """Whether the store takes writes right now: only a store whose documents
    say `unlocked` offers actions (a locked or plain one refuses every writer)."""
    head, readable = _ui_store()
    return readable and head["state"] == "unlocked"


def _action(key: str, label: str, mnemonic: str, argv: list, input=None, confirm=None) -> dict:
    return {"key": key, "label": label, "mnemonic": mnemonic, "argv": list(argv),
            "handoff": None, "input": input, "confirm": confirm, "undoable": False,
            "primary": False}


def _handoff_action(key: str, label: str, mnemonic: str, template: str, params: dict) -> dict:
    """A button that hands a task to the session instead of writing: `template`
    is a key of `brain ui`'s `handoffs`, `params` the values of its placeholders
    that the item cannot give (an entry id, the review page of a subject)."""
    assert template in HANDOFFS and set(params) <= set(HANDOFF_PLACEHOLDERS)
    return {**_action(key, label, mnemonic, []), "argv": None,
            "handoff": {"key": template, "params": dict(params)}}


def _field_input(kind: str, default=None, choices=None) -> dict:
    d = {"name": "value", "type": kind, "choices": None, "default": default}
    if choices is not None:
        d["choices"] = list(choices)
    return d


def _page_actions(relp: str, fields: dict, open_children: bool = False,
                  due_default: str | None = None) -> list:
    """Done, Set status, Set next, Set due, Set attention for a page; a done or
    archived page offers only a new status, and a generated or immutable file
    offers nothing."""
    if relp.startswith(IMMUTABLE_PREFIXES) or relp in _generated_files():
        return []
    status = fields.get("status")
    live = status not in ("done", "archived")
    out = []
    if live:
        out.append(_action("done", "Mark done", "d", ["done", relp],
                           confirm="This page has open children. Mark it done anyway?"
                           if open_children else None))
    out.append(_action("status", "Set status", "t", ["set", relp, "status", "{value}"],
                       _field_input("enum", status if status in STATUSES else "active", STATUSES)))
    if live:
        out.append(_action("next", "Set next", "n", ["set", relp, "next", "{value}"],
                           _field_input("text", fields.get("next") or None)))
        out.append(_action("due", "Set due", "u", ["set", relp, "due", "{value}"],
                           _field_input("date", due_default or fields.get("due") or None)))
        out.append(_action("attention", "Set attention", "f", ["set", relp, "attention", "{value}"],
                           _field_input("enum", fields.get("attention") or None, ATTENTIONS)))
    return out


def _tick_actions(item_id: str | None) -> list:
    return [_action("tick", "Tick", "x", ["tick", item_id])] if item_id else []


def _series_actions(series_relp: str, active: bool, has_page: bool, datable: bool,
                    date: str | None = None) -> list:
    """Start meeting (when the next meeting has no page yet) and Add a topic
    (when there is a next meeting to put it on), for an active series. The
    meeting is started today when `date`, its own date, is today or has passed;
    one still ahead gets its page prepared on its own date, never one a day
    early (which would move the cadence)."""
    if not active:
        return []
    out = []
    if not has_page:
        if date is not None and date > today():
            out.append(_action("start", "Prepare meeting page", "m",
                               ["meet", series_relp, "--date", date]))
        else:
            out.append(_action("start", "Start meeting", "m",
                               ["meet", series_relp, "--date", "today"]))
    if datable:
        out.append(_action("topic", "Add a topic", "p",
                           ["meet", series_relp, "--topic", "{value}"], _field_input("text")))
    return out


def _open_child_paths(pages: list, index: "_RefIndex") -> set:
    """The paths of pages with at least one child that is not done or archived."""
    out = set()
    for p in pages:
        up = index.parent_of(p)
        if up is not None and p.fields.get("status") not in ("done", "archived"):
            out.add(rel(up.path))
    return out


# What the first-pick card's one-click action is, by the pick reason (design §3.1).
_PRIMARY_BY_REASON = {"overdue": "due", "due_lead": "due", "due_soon": "due", "focus": "next",
                      "quiet": "status", "meeting_today": "start"}


def _primary_of(item: dict, reason: str) -> str | None:
    t = item["type"]
    if t == "milestone":
        return "tick"
    if t == "meeting":
        return "start"
    return _PRIMARY_BY_REASON.get(reason) if t in ("page", "review") else None


def _day_actions(S: dict) -> None:
    """Fill `actions` on every day item, and set `primary` on the one-click
    action of each Pick item (on a copy, so a section's copy of the item is not
    marked). Locked or plain: every list stays `[]`."""
    if not _actions_enabled():
        return
    pages = S.get("pages") or []
    open_kids = _open_child_paths(pages, _RefIndex(pages))
    done = set()

    def fill(item):
        if id(item) in done:
            return
        done.add(id(item))
        t = item["type"]
        if t == "milestone":
            item["actions"] = _tick_actions(item["id"])
        elif t == "meeting" and item["series"] is not None:
            item["actions"] = _series_actions(item["series"]["path"], True, item["stem"] is not None,
                                              item["date"] is not None, item["date"])
        elif t in ("page", "review") and item["path"]:
            item["actions"] = _page_actions(
                item["path"], {"status": item["status"], "next": item["next"],
                               "attention": item["attention"]},
                item["path"] in open_kids, item["date"] if t == "page" else None)

    for items in S["sections"].values():
        for item in items:
            fill(item)
    for e in S["pick"]:
        fill(e["item"])
        key = _primary_of(e["item"], e["reason"])
        e["item"] = dict(e["item"], actions=[dict(a, primary=a["key"] == key)
                                             for a in e["item"]["actions"]])


_ITEM_BLANK = {
    "type": "page", "id": None, "path": None, "title": None, "kind": None, "status": None,
    "attention": None, "next": None, "people": [], "date": None, "days_until": None,
    "age_days": None, "quiet_days": None, "quiet_threshold": None, "threshold_source": None,
    "next_milestone": None, "task": None, "sensitive": False, "flags": [],
    # v21 (within brain.day/1): the page's stem (a meeting item's is its page's,
    # null while it has none; a task's is null), a meeting item's series as a
    # PageRef, and the item's actions (`_day_actions`).
    "stem": None, "series": None, "actions": [],
    # v22 (within brain.day/1): a task's context, from the store (`_task_context`):
    # its project page, the pages that mention it and its creation date; null on
    # every other item.
    "context": None,
}
# What the app icon's badge counts: Pick items that need the person today.
BADGE_REASONS = ("overdue", "owed_alert", "meeting_today")


def _item(**kw) -> dict:
    """A day item with every key present (the contract: none is ever absent)."""
    d = {k: (list(v) if isinstance(v, list) else v) for k, v in _ITEM_BLANK.items()}
    d.update(kw)
    d["flags"] = [f for f in FLAG_ORDER if f in set(d["flags"])]
    return d


def _source_class(source: str) -> str:
    """The layer a resolved value came from, without its detail (`ancestor
    areas/x` -> `ancestor`, `brain.toml quiet.ordinary` -> `brain.toml`)."""
    return source.split(" ", 1)[0]


def _page_item(p: Page, ctx: dict, flags=(), **kw) -> dict:
    """The day item for a page: its identity, the figures that rank it (quiet
    days and threshold) and the flags every section shares."""
    f = p.fields
    flagset = set(flags)
    att, status = f.get("attention"), f.get("status")
    if att in ("focus", "tracking"):
        flagset.add(att)
    if status == "blocked":
        flagset.add("blocked")
    r = rel(p.path)
    sens = r in ctx.get("sensitive", ())
    if sens:
        flagset.add("sensitive")
    if r in ctx["over_pages"]:
        flagset.add("over_limit")
    fields = {
        "type": "review" if has_tag(p, PERF_REVIEW_TAG) else "page",
        "id": r, "path": r, "stem": p.slug, "title": f.get("title") or p.slug,
        "kind": f.get("kind"), "status": status, "attention": att,
        "next": f.get("next") or None, "sensitive": sens, "flags": list(flagset),
    }
    if is_live_work(p) and f.get("kind") != "goal":
        thr = ctx["thresholds"].get(r)
        fields["quiet_days"] = ctx["quiet_days"].get(r, _activity_days(p, ctx["activity"]))
        if thr is not None:
            fields["quiet_threshold"] = thr.value
            fields["threshold_source"] = _source_class(thr.source)
    fields.update(kw)
    return _item(**fields)


def _page_ref_json(p: Page, sensitive: bool) -> dict:
    """The contracts' PageRef (design v21 §1.2)."""
    return {"path": rel(p.path), "stem": p.slug, "title": p.fields.get("title") or p.slug,
            "sensitive": bool(sensitive)}


def _valid_due(p: Page) -> str | None:
    """The page's `due` as an ISO date string, or None when unset or invalid."""
    due = p.fields.get("due")
    return str(due) if due and is_valid_date(str(due)) else None


def _days_until(date: str | None) -> int | None:
    return None if date is None else (datetime.date.fromisoformat(date) - _today()).days


def _due_state(date: str, lead: int, window: int) -> dict | None:
    """How a dated item stands today: `days_until` and its flags, or None when
    it is neither overdue nor inside the listing. The listing reaches as far as
    the longer of the window and the lead; a lead of 0 never pushes."""
    days = (datetime.date.fromisoformat(date) - _today()).days
    if days < 0:
        return {"days_until": days, "flags": ["overdue"]}
    if days > max(window, lead):
        return None
    flags = []
    if days == 0:
        flags.append("due_today")
    if lead > 0 and days <= lead:
        flags.append("in_lead")
    if days <= window:
        flags.append("in_window")
    return {"days_until": days, "flags": flags}


def _date_items(pages: list, tasks: list, cfg: Config, index: _RefIndex, ctx: dict) -> list:
    """Every dated item still open — a page's `due`, an unticked dated milestone
    and a task's `due` — as day items carrying their due state, soonest first.
    One pass, so `day`, `q` and the tokens agree on what is overdue."""
    window = cfg["due.window_days"]
    out = []

    def add(item, date, lead, planned=False):
        st = _due_state(date, lead, window)
        if st is None:
            return
        flags = set(item["flags"]) | set(st["flags"])
        if planned and "overdue" in flags:
            flags.add("planned_past")
        item.update(date=date, days_until=st["days_until"], flags=[f for f in FLAG_ORDER if f in flags])
        item["_lead"] = lead
        out.append(item)

    for p in pages:
        f = p.fields
        if f.get("status") in ("done", "archived"):
            continue
        lead = None
        due = f.get("due")
        if due and is_valid_date(str(due)):
            lead = _resolve_field(p, "lead_days", cfg, index).value
            add(_page_item(p, ctx), str(due), lead, f.get("status") == "planned")
        for date, text in _dated_milestones(p):
            if lead is None:
                lead = _resolve_field(p, "lead_days", cfg, index).value
            item = _page_item(p, ctx, type="milestone", id=_milestone_id(rel(p.path), date, text),
                              title=text, next=None, quiet_days=None, quiet_threshold=None,
                              threshold_source=None)
            add(item, date, lead, f.get("status") == "planned")
    for t in tasks:
        due = _task_date(t.get("due"))
        if due:
            add(ctx["task_item"](t), due, cfg["due.lead_days"])
    out.sort(key=lambda i: (i["date"], i["id"]))
    return out


def _meeting_items(pages: list, cfg: Config, index: _RefIndex, ctx: dict) -> tuple:
    """(overdue, upcoming) day items of the active series: an overdue series (its
    next meeting plus grace is past, or a planned page is dated before today) and
    those whose next meeting falls within `meetings.lead_days` (today included).
    An item stands for a series' next meeting: its path is the planned page when
    there is one, else the series page."""
    lead = cfg["meetings.lead_days"]
    overdue, upcoming = [], []
    for s in sorted((p for p in pages if has_tag(p, SERIES_TAG)), key=lambda p: rel(p.path)):
        if s.fields.get("status") != "active":
            continue
        st = _series_state(s, pages, cfg, index)
        nxt = st["next"]
        if nxt is None:
            continue
        days = (datetime.date.fromisoformat(nxt) - _today()).days
        planned = next((p for d, p in st["planned"] if d == nxt), None)
        flags = []
        if st["overdue"]:
            flags = ["overdue"] + (["planned_past"] if st["planned_past"] else [])
        elif 0 <= days <= lead or days == 0:
            flags = ["due_today"] if days == 0 else ["in_lead"]
        else:
            continue
        item = _page_item(planned or s, ctx, flags=flags, type="meeting", id=f"{rel(s.path)}@{nxt}",
                          stem=planned.slug if planned else None,
                          series=_page_ref_json(s, rel(s.path) in ctx.get("sensitive", ())),
                          title=s.fields.get("title") or s.slug, next=None, date=nxt,
                          days_until=days, people=sorted(p.slug for p in st["people"]),
                          quiet_days=None, quiet_threshold=None, threshold_source=None)
        (overdue if st["overdue"] else upcoming).append(item)
    key = lambda i: (i["date"], i["id"])  # noqa: E731
    return sorted(overdue, key=key), sorted(upcoming, key=key)


def _prepare_items(pages: list, cfg: Config, index: _RefIndex, ctx: dict, cycles: list) -> list:
    """The Prepare section: perf-review pages still open and dated within
    `reviews.lead_days`, and the review a declared cycle asks for that has no page."""
    lead = cfg["reviews.lead_days"]
    out = []
    for p in pages:
        due = _valid_due(p)
        if not has_tag(p, PERF_REVIEW_TAG) or p.fields.get("status") in ("done", "archived") \
                or due is None:
            continue
        days = _days_until(due)
        if 0 <= days <= lead:
            out.append(_page_item(p, ctx, type="review", date=due, days_until=days,
                                  quiet_days=None, quiet_threshold=None, threshold_source=None))
    for c in cycles:
        if not c["missing"]:
            continue
        person = c["person"]
        out.append(_item(
            type="review", id=f"review:{c['subject']}@{c['date']}",
            title="Performance review to schedule" if person is None
            else f"Review of {person.fields.get('title') or person.slug} to schedule",
            people=[] if person is None else [person.slug], date=c["date"], days_until=c["days"],
            sensitive=person is not None, flags=["sensitive"] if person is not None else []))
    return sorted(out, key=lambda i: (i["date"], i["id"]))


def _limit_groups(pages: list, cfg: Config) -> list:
    """(key, max, [paths]) for each limit group: the pages its selectors count,
    a page counting in every group that selects it."""
    out = []
    for key in LIMIT_GROUPS:
        kinds = cfg[f"limits.{key}.kinds"]
        statuses = cfg[f"limits.{key}.statuses"]
        attentions = cfg[f"limits.{key}.attentions"]
        owner = cfg[f"limits.{key}.owner"]
        items = []
        for p in pages:
            f = p.fields
            if f.get("kind") not in kinds or f.get("status") not in statuses:
                continue
            if (f.get("attention") or "none") not in attentions:
                continue
            mine = (f.get("owner") or "me") == "me"
            if (owner == "me" and not mine) or (owner == "other" and mine):
                continue
            items.append(rel(p.path))
        out.append((key, cfg[f"limits.{key}.max"], sorted(items)))
    return out


def _person_tags(pages: list) -> dict:
    """{dstask tag: [person slugs]} from person pages (the tag is their
    `dstask_tag`, else the filename stem) and series (their tag stands for the
    people they are `with`)."""
    out: dict = {}
    for p in pages:
        if has_tag(p, PERSON_TAG):
            out.setdefault(str(p.fields.get("dstask_tag") or p.slug), []).append(p.slug)
        elif has_tag(p, SERIES_TAG):
            who = [_ref_target(r).rsplit("/", 1)[-1] for r in _ref_values(p.fields.get("with"))]
            out.setdefault(str(p.fields.get("dstask_tag") or p.slug), []).extend(who)
    return out


def _owed_threshold(people: list, persons: dict, cfg: Config, index: _RefIndex) -> int:
    """Days an owed task may age before it alerts: the smallest non-zero
    `owed_alert_days` among its people (a person without one takes the store's),
    else the store's. 0 = never."""
    store = cfg["tasks.owed_alert_days"]
    values = []
    for slug in people:
        page = persons.get(slug)
        values.append(_resolve_field(page, "owed_alert_days", cfg, index).value
                      if page is not None else store)
    nonzero = [v for v in values if v > 0]
    if nonzero:
        return min(nonzero)
    return 0 if values else store


def _task_age(t: dict) -> int | None:
    created = _task_date(t.get("created"))
    return None if created is None else days_since(created)


def _balance(ctx: dict, cfg: Config, counted: list, quiet_paths: set, owed_alert: list) -> dict:
    """The depth line (design M4): non-empty when a counted page had activity in
    the last `quiet.focus` days and another counted page is quiet or an owed task
    is past its alert. Empty with the clock degraded or `quiet.focus = 0`."""
    empty = {"deep_on": [], "others_quiet": 0, "owed_alert": 0, "line": None}
    window = cfg["quiet.focus"]
    act = ctx["activity"]
    if act.state != "ok" or window == 0:
        return empty
    deep, ages = [], []
    for p in counted:
        d = ctx["quiet_days"].get(rel(p.path), _activity_days(p, act))
        if d is not None and d <= window:
            deep.append(p)
            ages.append(d)
    others = len([p for p in counted if rel(p.path) in quiet_paths and p not in deep])
    if not deep or not (others or owed_alert):
        return empty
    when = "today" if min(ages) == 0 else f"{min(ages)}d ago"
    line = f"deep on {', '.join(p.slug for p in deep)} (active {when})"
    if others:
        line += f" · {others} other counted page{'s' if others != 1 else ''} quiet"
    if owed_alert:
        line += f" · {len(owed_alert)} owed past {min(t['threshold'] for t in owed_alert)}d"
    return {"deep_on": [rel(p.path) for p in deep], "others_quiet": others,
            "owed_alert": len(owed_alert), "line": line}


def _pick(candidates: list, cfg: Config) -> tuple:
    """The pick list from ranked candidates [(reason, sort key, item)]: each item
    once at its best reason; `day.pick_max` places, `day.focus_reserve` of them
    kept for focus work (capped by how many focus items there are). Returns
    (pick, more) where `more` counts what did not fit, by reason."""
    seen, ranked = set(), []
    for reason, key, item in sorted(candidates, key=lambda c: (REASONS.index(c[0]), c[1], c[2]["id"])):
        if item["id"] in seen:
            continue
        seen.add(item["id"])
        ranked.append((reason, item))
    pick_max, reserve = cfg["day.pick_max"], cfg["day.focus_reserve"]
    focus = [c for c in ranked if c[0] == "focus"]
    reserved = {id(c[1]) for c in focus[:min(reserve, len(focus))]}
    room = pick_max - len(reserved)
    chosen = set(reserved)
    for reason, item in ranked:
        if len(chosen) - len(reserved) >= room:
            break
        chosen.add(id(item))
    pick = [{"rank": 0, "reason": r, "item": i} for r, i in ranked if id(i) in chosen]
    for n, entry in enumerate(pick, 1):
        entry["rank"] = n
    more = {r: 0 for r in REASONS}
    for r, i in ranked:
        if id(i) not in chosen:
            more[r] += 1
    return pick, more


def _has_store() -> bool:
    d = brain_dir()
    try:
        return d.is_dir() and any(d.iterdir())
    except OSError:
        return False


def _git_source() -> dict:
    d = brain_dir()
    if not (d / ".git").exists():
        return {"state": "off", "detail": "not a git repository"}
    r = _run(["git", "-C", str(d), "rev-parse", "--git-dir"], 5)
    if r.state != "ok":
        return {"state": "unavailable", "detail": r.detail or "git failed"}
    return {"state": "ok", "detail": None}


def _fetched_at() -> str | None:
    """When the store last fetched, from FETCH_HEAD's mtime (local time with its
    offset), or None if it never has."""
    try:
        mt = (brain_dir() / ".git" / "FETCH_HEAD").stat().st_mtime
    except OSError:
        return None
    return datetime.datetime.fromtimestamp(mt).astimezone().isoformat(timespec="seconds")


def _remote_source(remote: dict | None, git_ok: bool) -> dict:
    off = {"state": "off", "detail": None, "fetched_at": None, "behind": None, "ahead": None}
    if not git_ok or remote is None:
        return off
    fetched = _fetched_at()
    return {"state": "ok" if fetched else "stale", "detail": None, "fetched_at": fetched,
            "behind": remote["behind"], "ahead": remote["ahead"]}


def _token(key: str, count: int, detail: str, line: str | None = None,
           remedy: str | None = None) -> dict:
    cls, default = TOKEN_TABLE[key]
    return {"key": key, "class": cls, "count": count, "detail": detail,
            "remedy": remedy or default, "line": line or detail}


def _locked_token(st: CryptState) -> dict:
    run = _state_message(st).split(": run ", 1)[1]
    return _token("locked", 1, f"store is locked (git-crypt): pages are ciphertext here — run "
                               f"{run}", remedy=st.remedy)


def _encryption_findings(st: CryptState) -> list:
    """(detail, remedy) of each `encryption` finding (§M5): a plain store; in an
    unlocked one, an attribute source G5 refuses, a working `.gitattributes` or
    `.gitignore` that is not the fixed bytes, tracked working files still
    ciphertext."""
    if st.state == "plain":
        return [("store is not encrypted (plain)", st.remedy)]
    if st.state != "unlocked":
        return []
    out = [(f, "remove the source (brain check names it)") for f in _attribute_sources()]
    store = brain_dir()
    try:
        fixed = {".gitattributes": GITATTRIBUTES.encode("utf-8"), ".gitignore": _fixed_gitignore()}
    except ConfigUnavailable as e:
        fixed = {}
        out.append((str(e), "rebuild this machine"))
    for relp, want in fixed.items():
        f = store / relp
        if not f.is_file() or f.read_bytes() != want:       # plaintext by design (fixed)
            out.append((f"{relp} is not the fixed bytes brain writes", "run `brain sync`"))
    cipher = _ciphertext_files()
    if cipher:
        out.append((f"{len(cipher)} working file(s) still ciphertext: {', '.join(cipher[:3])}",
                    "run `brain encrypt --unlock`"))
    return out


def _encryption_source(st: CryptState) -> dict:
    """`sources.encryption` (§M4)."""
    if st.state == "unlocked":
        return {"state": "ok", "detail": "unlocked"}
    if st.state == "locked":
        return {"state": "locked", "detail": f"{st.detail} — {st.remedy}"}
    if st.state == "plain":
        return {"state": "plain", "detail": "not encrypted"}
    return {"state": "off", "detail": st.detail}


def _locked_state(cfg: Config, st: CryptState) -> dict:
    """The document of a locked store (§M4): nothing read from the store (every
    file there is ciphertext, brain.toml and .brain-version included), the
    `locked` token, and `hooks` when the hooks check fails."""
    doc = _empty_state(cfg)
    doc["store"] = {"path": str(brain_dir()), "version": None, "cli_version": TEMPLATE_VERSION}
    doc["config"] = {"ok": None, "errors": []}
    git = _git_source()
    doc["sources"].update({
        "dstask": {"state": "skipped", "detail": "store locked"},
        "git": git,
        "clock": {"state": "off", "kind": None, "detail": "store locked"},
        "encryption": _encryption_source(st),
        "remote": _remote_source(None, False),
    })
    tokens = []
    if not st.hooks:
        tokens.append(_token("hooks", 1, "commit gate not installed — run brain hooks --install"))
    tokens.append(_locked_token(st))
    doc["tokens"] = tokens
    cmd = "brain encrypt --repoint" if "--repoint" in (st.remedy or "") else \
        "brain encrypt --unlock"
    doc["summary"]["line"] = f"store locked — {cmd}"
    doc["collect"] = None
    doc["dstask"] = None
    return doc


def _empty_state(cfg: Config) -> dict:
    """The document of a machine with no store: every source off, nothing to say."""
    off = {"state": "off", "detail": "no store"}
    return {
        "store": None, "config": {"ok": True, "errors": []}, "tokens": [], "limits": [],
        "sources": {"dstask": dict(off), "git": dict(off),
                    "clock": {"state": "off", "kind": None, "detail": "no store"},
                    "encryption": dict(off),
                    "remote": {"state": "off", "detail": "no store", "fetched_at": None,
                               "behind": None, "ahead": None}},
        "summary": {"overdue": 0, "owed": 0, "owed_alert": 0, "due_lead": 0, "due_soon": 0,
                    "meetings_today": 0, "quiet": 0, "waiting": 0, "blocked": 0,
                    "unscheduled": 0, "sensitive": 0, "over_limits": [], "first_pick": None,
                    "more": {r: 0 for r in REASONS},
                    "balance": {"deep_on": [], "others_quiet": 0, "owed_alert": 0, "line": None},
                    "badge": None, "line": "no brain store"},
        "pick": [],
        "sections": {k: [] for k in ("overdue", "owed", "due_soon", "meetings", "prepare",
                                      "in_flight", "quiet", "waiting", "blocked", "horizon",
                                      "unscheduled")},
        "pages": [],
    }


def _state(cfg: Config, as_of, fetch: bool = False, *, stale_flag: int | None = None,
           no_dstask: bool = False, config_unavailable: str | None = None,
           clock_budget: float | None = ACTIVITY_BUDGET) -> dict:
    """Everything `day`, `health` and the hook report, in one pass: the store
    tokens (as v19's `health` found them), the workload (dated items, owed and
    waiting tasks, quiet and stalled work, limits), the sources it read, and the
    ranked pick list. Nothing is written; `fetch` is the only network access and
    only `health` asks for it."""
    if not _has_store():
        return _empty_state(cfg)
    crypt = _crypt_state(hooks=False)
    if crypt.state == "locked":
        return _locked_state(cfg, _crypt_state())
    tokens: list = []
    enc = _encryption_findings(crypt)
    if enc:
        tokens.append(_token("encryption", len(enc), "; ".join(d for d, _ in enc),
                             remedy="; ".join(dict.fromkeys(r for _, r in enc))))
    sv = store_version()
    # A plain store's only remedy is the move (the `encryption` token says so):
    # `brain sync` refuses it, so drift is not offered as a second remedy.
    if sv != TEMPLATE_VERSION and crypt.state != "plain":
        seen = "unstamped" if sv is None else f"v{sv}"
        tokens.append(_token("version_drift",
                             1, f"store {seen} < cli v{TEMPLATE_VERSION} — run brain sync"))
    has_git = (brain_dir() / ".git").is_dir()
    if has_git and _hooks_problems():
        tokens.append(_token("hooks", 1, "commit gate not installed — run brain hooks --install"))
    errors = [str(e) for e in list(cfg.errors) + list(cfg.local_errors)]
    if config_unavailable:
        tokens.append(_token("config", 1, f"{config_unavailable} — run brain check"))
        errors = [config_unavailable]
    elif errors:
        which = BRAIN_TOML if cfg.errors else "local.toml"
        tokens.append(_token("config", len(errors),
                             f"{which} invalid ({len(errors)} error(s)) — run brain config --check"))

    d = _collect(stale_flag, cfg, clock_budget)
    pages, act = d["pages"], d["activity"]
    index = _RefIndex(pages)
    live = [p for p in pages if is_live_work(p)]
    groups = _limit_groups(pages, cfg)
    over_pages = {r for key, mx, items in groups if mx > 0 and len(items) > mx for r in items}
    ctx = {"thresholds": d["thresholds"], "activity": act, "over_pages": over_pages,
           "quiet_days": d["quiet_days"], "sensitive": set(_sensitive_paths(pages, index))}

    # -- dstask: open tasks, owed and waiting ---------------------------------
    read = _dstask_read(cfg, skip=no_dstask)
    owed_tag, waiting_tag = cfg["tasks.owed_tag"], cfg["tasks.waiting_tag"]
    tag_map = _person_tags(pages)
    persons = {p.slug: p for p in pages if has_tag(p, PERSON_TAG)}

    mentions = _task_mentions(pages) if read.tasks else []

    def task_item(t, owed=False):
        tags = [str(x) for x in (t.get("tags") or [])]
        people = sorted({s for tag in tags for s in tag_map.get(tag, ())})
        age = _task_age(t)
        item = _item(type="task", id=f"dstask:{t.get('uuid')}", title=t.get("summary") or "",
                     status=t.get("status"), people=people, age_days=age,
                     task={"uuid": t.get("uuid"), "id": t.get("id"), "tags": tags,
                           "project": t.get("project") or "", "priority": t.get("priority") or ""},
                     context=_task_context(t, mentions, index, ctx["sensitive"]))
        return item

    ctx["task_item"] = task_item
    owed, waiting, unmatched = [], [], []
    for t in read.tasks:
        tags = [str(x) for x in (t.get("tags") or [])]
        is_owed = bool(owed_tag) and owed_tag in tags
        is_waiting = bool(waiting_tag) and waiting_tag in tags
        if not (is_owed or is_waiting):
            continue
        item = task_item(t)
        if not item["people"]:
            unmatched.append(item)
        if is_waiting:
            waiting.append(item)
        if is_owed:
            thr = _owed_threshold(item["people"], persons, cfg, index)
            item["task_threshold"] = thr
            age = item["age_days"]
            if thr > 0 and age is not None and age > thr:
                item["flags"] = [f for f in FLAG_ORDER if f in set(item["flags"]) | {"owed_alert"}]
            owed.append(item)
    owed.sort(key=lambda i: (-(i["age_days"] or 0), i["id"]))
    waiting.sort(key=lambda i: (-(i["age_days"] or 0), i["id"]))
    owed_alert = [dict(threshold=i["task_threshold"], age=i["age_days"]) for i in owed
                  if "owed_alert" in i["flags"]]
    for i in owed:
        i.pop("task_threshold", None)

    # -- dated items ------------------------------------------------------------
    dated = _date_items(pages, read.tasks, cfg, index, ctx)
    overdue = [i for i in dated if "overdue" in i["flags"]]
    due_soon = [i for i in dated if "overdue" not in i["flags"]]
    in_lead = [i for i in due_soon if "in_lead" in i["flags"]]
    for i in dated:
        i.pop("_lead", None)

    # -- series and reviews -------------------------------------------------------
    meet_overdue, meetings = _meeting_items(pages, cfg, index, ctx)
    cycles = _review_cycles(pages, cfg, index)
    prepare = _prepare_items(pages, cfg, index, ctx, cycles)

    # -- quiet and goals --------------------------------------------------------
    quiet_pages = [p for p, q in d["quiet"]]
    quiet_items = [_page_item(p, ctx, flags=["over_threshold"]) for p in quiet_pages]
    quiet_items.sort(key=lambda i: (-(i["quiet_days"] or 0), i["id"]))
    goal_items = []
    for g in d["goals"]:
        flags = (["stalled"] if g["stalled"] else []) + (["orphaned"] if g["orphaned"] else [])
        if flags:
            goal_items.append(_page_item(g["page"], ctx, flags=flags,
                                         quiet_days=g["quiet"]))
    goal_items.sort(key=lambda i: i["id"])

    # -- in flight, blocked, unscheduled, horizon ---------------------------------
    by_path = {rel(p.path): p for p in pages}
    flight_paths = set()
    for key, mx, items in groups:
        if key != "tracking" or (mx > 0 and len(items) > mx):
            flight_paths.update(items)
    in_flight = [_page_item(by_path[r], ctx) for r in sorted(flight_paths)]
    in_flight.sort(key=lambda i: (not (i["attention"] == "focus" and i["next"]), i["id"]))
    blocked = [_page_item(p, ctx) for p in sorted(pages, key=lambda p: rel(p.path))
               if p.fields.get("status") == "blocked"]
    unscheduled = [
        _page_item(p, ctx, flags=["unscheduled"]) for p in sorted(pages, key=lambda p: rel(p.path))
        if p.fields.get("kind") in WORK_KINDS and p.fields.get("status") == "planned"
        and not (p.fields.get("due") and is_valid_date(str(p.fields["due"])))
        and not _dated_milestones(p)]
    horizon = []
    for p in pages:
        if p.fields.get("kind") != "goal" or p.fields.get("status") not in LIVE_STATUSES \
                or _horizon_of(p) == "quarter":
            continue
        due = _valid_due(p)
        upcoming = sorted(_dated_milestones(p))
        horizon.append(_page_item(
            p, ctx, date=due, days_until=_days_until(due),
            next_milestone=({"date": upcoming[0][0], "text": upcoming[0][1]} if upcoming else None)))
    horizon.sort(key=lambda i: (i["date"] or "9999-99-99", i["id"]))

    # -- tokens from the workload --------------------------------------------------
    stale_note = f" >{stale_flag}d" if stale_flag is not None else ""
    if overdue:
        tokens.append(_token("overdue", len(overdue), f"{len(overdue)} overdue"))
    if quiet_pages:
        tokens.append(_token("quiet", len(quiet_pages), f"{len(quiet_pages)} gone quiet{stale_note}",
                             f"{len(quiet_pages)} quiet"))
    stalled = sum(1 for g in d["goals"] if g["stalled"])
    orphaned = sum(1 for g in d["goals"] if g["orphaned"])
    if stalled or orphaned:
        parts = [f"{stalled} goal(s) stalled"] if stalled else []
        if orphaned:
            parts.append(f"{orphaned} orphaned" if stalled else f"{orphaned} goal(s) orphaned")
        tokens.append(_token("goals", stalled + orphaned, ", ".join(parts)))
    if d["unverified"]:
        tokens.append(_token("unverified", len(d["unverified"]),
                             f"{len(d['unverified'])} never verified"))
    if owed_alert:
        oldest = max(a["age"] for a in owed_alert)
        tokens.append(_token(
            "owed", len(owed_alert), f"{len(owed_alert)} owed, oldest {oldest}d",
            f"{len(owed_alert)} owed past {min(a['threshold'] for a in owed_alert)}d"))
    if in_lead:
        tokens.append(_token("due_soon", len(in_lead), f"{len(in_lead)} due soon"))
    if meet_overdue:
        n = len(meet_overdue)
        tokens.append(_token("meetings", n, f"{n} meeting{'s' if n != 1 else ''} overdue"))
    missing = [c for c in cycles if c["missing"]]
    if missing:
        n = len(missing)
        tokens.append(_token("review_missing", n,
                             f"{n} review{'s' if n != 1 else ''} to schedule"))
    over = [(key, len(items), mx) for key, mx, items in groups if mx > 0 and len(items) > mx]
    if over:
        tokens.append(_token("limit", len(over), ", ".join(f"{k} {n}>{m}" for k, n, m in over),
                             " · ".join(f"{k} {n}/{m}" for k, n, m in over)))

    pending, oldest_in = _inbox_count(), _inbox_oldest_days()
    # An undated pending line (hand-added, not via `capture`) can't age-gate —
    # flag it rather than letting it hide behind the missing timestamp.
    if pending and (oldest_in is None or oldest_in >= HEALTH_INBOX_AGE_DAYS):
        age = f"oldest {oldest_in}d" if oldest_in is not None else "age unknown"
        tokens.append(_token("inbox", pending, f"inbox {pending} pending ({age})"))
    dates = _log_dates()
    last_log = days_since(dates[0]) if dates else None
    if last_log is not None and last_log > HEALTH_LOG_QUIET_DAYS:
        tokens.append(_token("log_quiet", 1, f"last log entry {last_log}d ago"))
    try:
        loglines = _read_store((brain_dir() / "log.md")).splitlines()
    except (FileNotFoundError, UnicodeDecodeError, StoreLocked, OSError):
        loglines = []
    if len(loglines) > LOG_MAX_LINES:
        _, log_groups, _ = _log_entry_groups(loglines)
        # Only nag when rotate-log can actually act (it keeps a floor of ~20
        # entries) — otherwise the flag would loop forever with a no-op remedy.
        if len(log_groups) > 20:
            tokens.append(_token("log_size", 1,
                                 f"log.md {len(loglines)} lines — run brain rotate-log"))
    # Fresh captures get a week to be digested, like the inbox gets three days:
    # the flag is for material that is being re-read raw, not for today's paste.
    old_raw = [r for r, _, age in d["undigested"] if age is None or age > HEALTH_DIGEST_AGE_DAYS]
    if old_raw:
        tokens.append(_token("undigested", len(old_raw),
                             f"{len(old_raw)} heavy raw file(s) undigested (see brain review)"))
    if d["digest_drift"]:
        tokens.append(_token("digest_drift", len(d["digest_drift"]),
                             f"{len(d['digest_drift'])} digest source(s) changed — run brain check"))
    if d["unreadable"]:
        tokens.append(_token("unreadable", len(d["unreadable"]),
                             f"{len(d['unreadable'])} unreadable page(s): "
                             + ", ".join(d["unreadable"][:3])))
    # The gate blocks NEW broken links at commit time; this catches the ones
    # that predate the gate, or slipped in past a --no-verify it can't stop.
    lerrs, _ = _link_lint()
    if lerrs:
        tokens.append(_token("links", len(lerrs), f"{len(lerrs)} broken link(s) — run brain links"))
    now_fault = _now_health()
    if now_fault:
        tokens.append(_token("now_rot", 1, now_fault))

    git = _git_source()
    remote = _remote_state(fetch=fetch) if git["state"] == "ok" else None
    if remote:
        if remote["behind"]:
            fix = f"git -C {_store_arg()} pull --rebase before writing"
            tokens.append(_token("behind", remote["behind"],
                                 f"{remote['behind']} commit(s) behind remote — {fix}",
                                 remedy=fix))
        if remote["ahead"]:
            tokens.append(_token("ahead", remote["ahead"], f"{remote['ahead']} unpushed commit(s)",
                                 remedy=f"push: git -C {_store_arg()} push"))

    tagged = bool(owed_tag or waiting_tag)
    if tagged and read.state in ("unavailable", "absent"):
        tokens.append(_token("dstask", 1, f"dstask {read.state}: {read.detail}"))
    if unmatched:
        tokens.append(_token(
            "dstask_unmatched", len(unmatched),
            f"{len(unmatched)} open task(s) carry no person tag: "
            + ", ".join(i["title"] for i in unmatched[:3])))
    if act.state == "degraded":
        tokens.append(_token("clock", 1, f"activity clock degraded ({act.detail})"))
    tokens.sort(key=lambda t: TOKEN_ORDER[t["key"]])

    sources = {
        "dstask": {"state": read.state, "detail": read.detail},
        "git": git,
        "clock": {"state": act.state, "kind": "activity", "detail": act.detail},
        "encryption": _encryption_source(crypt),
        "remote": _remote_source(remote, git["state"] == "ok"),
    }

    # -- limits, summary, pick ----------------------------------------------------
    limits = [{"key": key, "count": len(items), "max": mx, "over": len(items) > mx,
               "items": items} for key, mx, items in groups if mx > 0]
    counted = [by_path[r] for r in sorted({r for _, _, items in groups for r in items})]
    sections = {
        "overdue": sorted(overdue + meet_overdue, key=lambda i: (i["date"], i["id"])),
        "owed": owed, "due_soon": due_soon, "meetings": meetings, "prepare": prepare,
        "in_flight": in_flight, "quiet": quiet_items + goal_items, "waiting": waiting,
        "blocked": blocked, "horizon": horizon, "unscheduled": unscheduled,
    }
    candidates = [("overdue", i["date"], i) for i in overdue + meet_overdue]
    candidates += [("meeting_today", i["date"], i) for i in meetings if i["days_until"] == 0]
    candidates += [("owed_alert", -(i["age_days"] or 0), i) for i in owed if "owed_alert" in i["flags"]]
    candidates += [("due_lead", i["date"], i) for i in in_lead]
    # Focus picks rank by due date (undated last), then id (§D6 rank 5).
    for p in live:
        if p.fields.get("attention") == "focus" and p.fields.get("next"):
            due = _valid_due(p)
            item = _page_item(p, ctx, date=due, days_until=_days_until(due))
            candidates.append(("focus", due or "9999-99-99", item))
    candidates += [("owed", -(i["age_days"] or 0), i) for i in owed if "owed_alert" not in i["flags"]]
    candidates += [("due_soon", i["date"], i) for i in due_soon if "in_lead" not in i["flags"]]
    candidates += [("quiet", -(i["quiet_days"] or 0), i) for i in quiet_items]
    pick, more = _pick(candidates, cfg)

    seen_sensitive = {i["id"] for sec in sections.values() for i in sec if i["sensitive"]}
    summary = {
        # The whole Overdue section, overdue meetings included: the counts here
        # are what the summary line and the notification show.
        "overdue": len(sections["overdue"]), "owed": len(owed), "owed_alert": len(owed_alert),
        "due_lead": len(in_lead), "due_soon": len(due_soon),
        "meetings_today": sum(1 for i in meetings if i["days_until"] == 0),
        "quiet": len(quiet_pages), "waiting": len(waiting), "blocked": len(blocked),
        "unscheduled": len(unscheduled), "sensitive": len(seen_sensitive),
        "over_limits": [k for k, _, _ in over], "first_pick": pick[0]["item"]["id"] if pick else None,
        "more": more,
        "balance": _balance(ctx, cfg, counted, {rel(p.path) for p in quiet_pages}, owed_alert),
        "badge": _badge(pick),
    }
    summary["line"] = _summary_line(summary, limits, pick)
    return {
        "store": {"path": str(brain_dir()), "version": sv, "cli_version": TEMPLATE_VERSION},
        "config": {"ok": not errors, "errors": errors},
        "tokens": tokens, "limits": limits, "sources": sources, "summary": summary,
        "pick": pick, "sections": sections, "pages": pages,
        # Internal, for `review`: the page pass and the dstask read behind the
        # sections, so the briefing reads the same state (never in a document).
        "collect": d, "dstask": read,
    }


def _badge(pick: list) -> str | None:
    """`summary.badge`: how many Pick items need the person today (overdue,
    owed past the alert, a meeting today), as the app icon's text; None at 0.
    It never names anything."""
    n = sum(1 for e in pick if e["reason"] in BADGE_REASONS)
    return str(n) if n else None


def _limit_segments(limits: list) -> list:
    return [f"{g['key']} {g['count']}/{g['max']}" + (" ⚠" if g["over"] else "") for g in limits]


def _summary_line(s: dict, limits: list, pick: list) -> str:
    """The ready-made summary line. It names no sensitive item, only counts."""
    segs = _limit_segments(limits)
    if s["overdue"]:
        segs.append(f"{s['overdue']} overdue")
    if s["owed"]:
        segs.append(f"{s['owed']} owed" + (" ⚠" if s["owed_alert"] else ""))
    if s["due_lead"]:
        segs.append(f"{s['due_lead']} due soon")
    if s["meetings_today"]:
        segs.append(f"{s['meetings_today']} meeting{'s' if s['meetings_today'] != 1 else ''} today")
    if s["quiet"]:
        segs.append(f"{s['quiet']} quiet")
    first = pick[0]["item"] if pick else None
    if first and first["next"] and not first["sensitive"]:
        segs.append(f"next: {first['next']}")
    return " · ".join(segs) if segs else "nothing pending"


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


def _fmt(p: Page, width: int, quiet: int | None = None) -> str:
    """One page line of the briefing; `quiet` is the days since its activity."""
    f = p.fields
    bits = f"{page_ref(p):{width}} {f.get('status',''):8}"
    bits += f" quiet {quiet}d" if quiet is not None else ""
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
        bits += f" · quiet {q}d"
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
    for c, cq in zip(g["children"], g["child_quiet"]):
        cf = c.fields
        cage = f" quiet {cq}d" if cq is not None else ""
        lines.append(f"    {page_ref(c):{width}} {cf.get('status',''):8}{cage}".rstrip())
    return "\n".join(lines)


def _horizon_days(p: Page) -> int | None:
    due = str(p.fields.get("due") or "")
    return (datetime.date.fromisoformat(due) - _today()).days if is_valid_date(due) else None


def _horizon_json(p: Page, next_milestone: dict | None = None) -> dict:
    ms = _milestones(p)
    return dict(page_json(p), horizon=_horizon_of(p), days_until=_horizon_days(p),
                milestones=None if ms is None else {"done": ms[0], "total": ms[1]},
                next_milestone=next_milestone)


def _fmt_horizon(p: Page, width: int, next_milestone: dict | None = None) -> str:
    f = p.fields
    bits = f"{page_ref(p):{width}} {f.get('status',''):8} · {_horizon_of(p)}"
    if f.get("due"):
        d = _horizon_days(p)
        bits += f" · due {f['due']}" + (f" ({d}d)" if d is not None else "")
    ms = _milestones(p)
    if ms:
        bits += f" · milestones {ms[0]}/{ms[1]}"
    if next_milestone:
        bits += f" · next milestone {next_milestone['date']} — {next_milestone['text']}"
    line = bits
    if f.get("next"):
        line += f"\n{' ' * 4}→ {f['next']}"
    return line


_PAGE_JSON_BLANK = dict.fromkeys(("ref", "slug", "title", "kind", "status", "attention",
                                   "progress", "next", "due", "updated", "verified", "summary"))


def _review_dated_json(item: dict, by_path: dict) -> dict:
    """An overdue day item in review's JSON: the page's v19 keys (for a milestone,
    its page's; none for a task) with the item's type, id, title and date."""
    page = by_path.get(item["path"]) if item["path"] else None
    out = page_json(page) if page is not None else dict(_PAGE_JSON_BLANK)
    out.update(type=item["type"], id=item["id"], date=item["date"],
               days_until=item["days_until"])
    if item["type"] in ("milestone", "task"):
        out["title"] = out["summary"] = item["title"]
    if item["type"] == "task":
        out["task"] = item["task"]
    return out


def cmd_review(args) -> int:
    if args.since is not None:
        return _review_window(args)
    cfg = _config_or_defaults()
    # The same state `day` and `health` read (§D6): overdue covers pages, dated
    # milestones and task due dates, and dstask is read once with its state.
    # A briefing is asked for, not ambient: the clock gets the time it needs.
    S = _state(cfg, _today(), fetch=False, stale_flag=args.stale, clock_budget=None)
    d = S.get("collect") or _collect(args.stale, cfg, None)    # no store: an empty pass
    by_path = {rel(p.path): p for p in d["pages"]}

    def qd(p):
        return d["quiet_days"].get(rel(p.path), _activity_days(p, d["activity"]))
    horizon = [(by_path[i["path"]], i["next_milestone"]) for i in S["sections"]["horizon"]]
    overdue = S["sections"]["overdue"]
    dsrc = S["sources"]["dstask"]
    tasks = S["dstask"].tasks if "dstask" in S else []
    if args.json:
        import json
        print(json.dumps({
            "date": today(),
            "focus_pointer": d["focus_pointer"],
            "goals": [_goal_json(g) for g in d["goals"]],
            "horizon": [_horizon_json(p, nm) for p, nm in horizon],
            **{k: [page_json(p) for p in d[k]]
               for k in ("focus", "working", "tracking", "blocked", "unverified")},
            "overdue": [_review_dated_json(i, by_path) for i in overdue],
            "quiet": [dict(page_json(p), quiet_days=n) for p, n in d["quiet"]],
            "clock": {"state": d["activity"].state, "detail": d["activity"].detail},
            "oversized": [dict(page_json(p), lines=n) for p, n in d["oversized"]],
            "unreadable": d["unreadable"],
            "undigested": [{"path": r, "kib": k, "age_days": a}
                           for r, k, a in d["undigested"]],
            "digest_drift": [page_json(p) for p in d["digest_drift"]],
            "dstask_open": len(tasks),
            "dstask": {"state": dsrc["state"], "detail": dsrc["detail"]},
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

    if horizon:
        out += ["", f"Horizon ({len(horizon)})"]
        out += [f"  {_fmt_horizon(p, w, nm)}" for p, nm in horizon]

    for title, key in (("Focus", "focus"), ("Working", "working"),
                       ("Tracking", "tracking")):
        if d[key]:
            out += ["", f"{title} ({len(d[key])})"]
            out += [f"  {_fmt(p, w, qd(p))}" for p in d[key]]

    out += ["", f"Blocked ({len(d['blocked'])})"]
    out += [f"  {_fmt(p, w, qd(p))}" for p in d["blocked"]] or ["  (none)"]
    out += ["", f"Overdue ({len(overdue)})"]
    out += [f"  {_fmt(by_path[i['path']], w, qd(by_path[i['path']]))}"
            if i["type"] in ("page", "review")
            else f"  {_item_line(i)}" for i in overdue] or ["  (none)"]

    over = f" > {args.stale}d" if args.stale is not None else ""
    clock_warning = _clock_warning(d["activity"])
    if clock_warning:
        out += ["", clock_warning]
    out += ["", f"Gone quiet{over} ({len(d['quiet'])})"]
    out += [f"  {_fmt(p, w, q)}" for p, q in d["quiet"]] or ["  (none)"]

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

    if dsrc["state"] not in ("ok", "off"):
        out += ["", f"dstask {dsrc['state']}" + (f": {dsrc['detail']}" if dsrc["detail"] else "")]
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
    if args.drop or args.commit:
        if args.drop and (args.text or args.text_opt or args.title or args.about or args.module
                          or args.item or args.from_view or args.commit):
            die("--drop takes the entry id alone")
        return _run_capture_write(args)
    if args.json:
        die("--json goes with --commit or --drop")
    if args.text_opt is not None and args.text:
        die("give the text once: as the argument or as --text")
    text = args.text_opt if args.text_opt is not None else args.text
    if text is None:
        die("nothing to capture: give the text (or '-' to read stdin)")
    text = sys.stdin.read() if text == "-" else text
    if not text.strip():
        die("nothing to capture (empty input)")
    if args.title == "":
        die("--title needs a file name")
    store = brain_dir()
    if args.title:
        if args.module or args.item or args.from_view:
            die("--module, --item and --from go with an inbox capture, not a named raw file")
        if not _TITLE_RE.fullmatch(args.title):
            die(f"'{args.title}' is not a file name: letters, digits, dots, dashes and "
                f"underscores")
        # Substantial source material: its own immutable raw file, never edited.
        relp, content = _title_file(text, args.about, args.title)
        if (store / relp).exists():
            die(f"{relp} already exists (raw captures are immutable)")
        (store / relp).parent.mkdir(parents=True, exist_ok=True)
        (store / relp).write_text(content, encoding="utf-8")
        print(f"wrote {relp} ({len(content.encode('utf-8'))} bytes)")
        return 0

    # Time comes from the clock like every other date in this store.
    cap = _capture_file(text, args.about, args.module, args.item, args.from_view)
    target = store / cap["path"]
    if target.exists():
        die(f"{cap['path']} already exists: the same capture in the same minute (raw captures "
            f"are immutable)")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(cap["content"], encoding="utf-8")
    print(f"{cap['path']} ← entry {cap['id']} ({_inbox_count()} pending)")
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
    old = _read_store(log) if log.exists() else None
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
        hits += [ln for ln in _archived_log() if f"[[{slug}]]" in ln]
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
    lines = _read_store(log).splitlines()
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
            ohead, ogroups, otail = _log_entry_groups(_read_store(f).splitlines())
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
# health — store vitals and a workload summary, built to be surfaced ambiently
# (one line per store token, plus one Workload line under --hook)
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
    """Age in days of the oldest capture, from the date in its file name."""
    ages = [d for f in _inbox_names()
            if (m := _INBOX_NAME.fullmatch(f.name))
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


def _state_config() -> tuple:
    """(config, why it is unavailable). An unreadable config file is itself a
    finding and the run goes on with the built-in values: health and day never
    fail on the store's own mistakes."""
    try:
        return _load_config(), None
    except ConfigUnavailable as e:
        return _default_config(), str(e)


def _public_token(t: dict) -> dict:
    return {k: t[k] for k in ("key", "class", "count", "detail", "remedy")}


def _store_line(t: dict) -> str:
    """One store token as a line: its detail, with the remedy when the detail
    does not already carry one."""
    return t["detail"] if " — " in t["detail"] else f"{t['detail']} — {t['remedy']}"


def _workload_line(tokens: list) -> str | None:
    segs = [t["line"] for t in tokens if t["class"] == "workload"]
    return f"Workload: {' · '.join(segs)} — run brain day" if segs else None


def _personal_pointer() -> str | None:
    """The line telling a session where the owner's standing instructions are,
    when PERSONAL.md says something the template's stub does not."""
    path = brain_dir() / PERSONAL_FILE
    try:
        text = _read_store(path)
    except (OSError, UnicodeDecodeError, StoreLocked):
        return None
    tdir = template_dir()
    stub = _read_text_or_none(tdir / PERSONAL_FILE) if tdir else None
    if not text.strip() or text == stub:
        return None
    return f"Brain owner's instructions: {path} — read before writing to the store"


def _enclosing_store(d: Path) -> str | None:
    """The brain store `d` is in (the nearest folder at or above it holding a
    `.brain-version`), resolved, or None."""
    try:
        d = d.expanduser().resolve()
    except (OSError, RuntimeError):
        return None
    for folder in (d, *d.parents):
        if (folder / VERSION_FILE).is_file():
            return _store_key(str(folder))
    return None


def _store_hook_lines(d: Path | None = None) -> list:
    """What a SessionStart hook says about the store itself (design v21 §2.6,
    §8.2): `store: <path>` when this run's store is not the default one, and,
    for `where --hook`'s folder `d`, a warning when that folder is in another
    brain store, so a session started there by hand sees the mismatch."""
    here = resolved_store()
    lines = [] if is_default_store() else [f"store: {here}"]
    other = _enclosing_store(d) if d is not None else None
    if other is not None and other != here:
        lines.append(f"this folder is the brain store {other}, but brain works in {here}: "
                     f"start with BRAIN_DIR={shlex.quote(other)}")
    return lines


def _hook_text(tokens: list, pointer: bool = True) -> str:
    """What a SessionStart hook prints: each store token as a line with its
    remedy, then at most one Workload line (information the agent mentions only
    when asked), then the PERSONAL.md pointer. Counts only for anything
    sensitive: the tokens carry no names."""
    lines = [_store_line(t) for t in tokens if t["class"] == "store"]
    wl = _workload_line(tokens)
    if wl:
        lines.append(wl)
    if pointer:
        ptr = _personal_pointer()
        if ptr:
            lines.append(ptr)
    return "\n".join(lines)


def cmd_health(args) -> int:
    try:
        return _health(args)
    except Exception as e:  # noqa: BLE001 — the contract: exit 2, nothing on stdout
        print(f"brain health: internal error: {type(e).__name__}: {e}", file=sys.stderr)
        return 2


def _health(args) -> int:
    cfg, unavailable = _state_config()
    # The notification run is the full build; every other health run (the
    # session hook included) gives the clock its budget.
    S = _state(cfg, _today(), fetch=not args.no_fetch, stale_flag=args.stale,
               config_unavailable=unavailable,
               clock_budget=None if args.notify else ACTIVITY_BUDGET)
    if S["store"] is None:
        # no store on this machine — never nag, never fail
        if args.json:
            import json  # noqa: PLC0415
            print(json.dumps({"schema": _contract("brain.health"), "date": today(), "ok": True,
                              "tokens": [], "issues": [], "sources": S["sources"], "hook": ""},
                             indent=2))
        return 0
    toks = [t for t in S["tokens"] if not args.cls or t["class"] == args.cls]
    locked = S["sources"]["encryption"]["state"] == "locked"
    hook = _hook_text(toks, pointer=not args.cls and not locked)
    if args.json:
        import json  # noqa: PLC0415 — only the JSON paths pay the import
        print(json.dumps({
            "schema": _contract("brain.health"), "date": today(), "ok": not toks,
            "tokens": [_public_token(t) for t in toks],
            "issues": [{"key": t["key"], "detail": t["detail"]} for t in toks],
            "sources": S["sources"], "hook": hook,
        }, indent=2))
    elif args.notify:
        ordered = sorted(toks, key=lambda t: t["class"] != "workload")
        # A locked store's brain.toml is ciphertext, so its repeat policy is
        # unknown: "store locked" is sent once per change (design M7).
        lines = _notify_text(ordered, "change" if locked else cfg["notify.repeat"])
        if lines:
            print("\n".join(lines))
            return 1
        return 0
    elif args.hook:
        text = "\n".join(_store_hook_lines() + ([hook] if hook else []))
        if text:
            print(text)
    else:
        text = _hook_text(toks, pointer=False)
        if text:
            print(text)
    return 1 if toks else 0  # clean: print nothing, so ambient consumers stay silent


# --------------------------------------------------------------------------
# notify — store-driven notifications (design M7)
#
# The timer fires every 15 minutes and only asks; this decides. A slot is each
# day in `notify.days` at `notify.at`, in local wall-clock time. A run is due
# when the latest slot not after now is later than the last one claimed, so a
# missed slot fires once; on a store's first run only a slot from today fires.
# A slot that a DST change skips (02:30 on a spring-forward night) is simply
# earlier than the first wall-clock reading after it, so it fires then. The
# state is one JSON file outside the store, keyed by the store's path, changed
# under an flock and replaced atomically; the claim is written before health
# runs, so a crashed health run cannot fire the same slot twice.
# --------------------------------------------------------------------------

NOTIFY_SCHEMA = 1


class NotifyStateError(Exception):
    """notify.json exists and cannot be used. Never repaired silently: a
    notification that stops arriving must say why."""


def _notify_state_path() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "brain" / "notify.json"


def _notify_read() -> dict:
    path = _notify_state_path()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"schema": NOTIFY_SCHEMA, "stores": {}}
    except (OSError, UnicodeDecodeError) as e:
        raise NotifyStateError(f"{path}: cannot be read: {e}") from e
    import json  # noqa: PLC0415
    try:
        data = json.loads(text)
    except ValueError as e:
        raise NotifyStateError(f"{path}: not valid JSON ({e}) — delete it to start over") from e
    stores = data.get("stores") if isinstance(data, dict) else None
    ok = isinstance(stores, dict) and all(
        isinstance(v, dict) and isinstance(v.get("claimed_slot", ""), str)
        and isinstance(v.get("sent", []), list)
        and all(isinstance(s, str) for s in v.get("sent", [])) for v in stores.values())
    if ok:
        for v in stores.values():
            slot = v.get("claimed_slot")
            if slot is not None:
                try:
                    datetime.datetime.fromisoformat(slot)
                except ValueError:
                    ok = False
    if not ok:
        raise NotifyStateError(f"{path}: not a brain notify state file — delete it to start over")
    return data


def _notify_write(data: dict) -> None:
    import json  # noqa: PLC0415
    path = _notify_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="notify.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


@contextlib.contextmanager
def _notify_locked():
    """Exclusive lock on a sibling lock file (the state file itself is
    replaced, so it cannot carry the lock)."""
    import fcntl  # noqa: PLC0415 — POSIX only, and only notify needs it
    path = _notify_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_name("notify.lock"), "a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _notify_slot_on(day: datetime.date, at: str) -> datetime.datetime:
    hh, mm = at.split(":")
    return datetime.datetime.combine(day, datetime.time(int(hh), int(mm)))


def _notify_latest_slot(days, at: str, now: datetime.datetime) -> datetime.datetime:
    """The newest slot not after `now` (days non-empty, so one lies within a week)."""
    for back in range(8):
        day = now.date() - datetime.timedelta(days=back)
        if _DAYS[day.weekday()] in days:
            slot = _notify_slot_on(day, at)
            if slot <= now:
                return slot
    raise ValueError("notify.days is empty")


def _notify_next_slot(days, at: str, now: datetime.datetime) -> datetime.datetime:
    for ahead in range(8):
        day = now.date() + datetime.timedelta(days=ahead)
        if _DAYS[day.weekday()] in days:
            slot = _notify_slot_on(day, at)
            if slot > now:
                return slot
    raise ValueError("notify.days is empty")


def _notify_decide(last: str | None, now: datetime.datetime, days, at: str) -> tuple:
    """(due, the latest slot). `last` is the last claimed slot, None on a first run."""
    slot = _notify_latest_slot(days, at, now)
    if last is None:
        return slot.date() == now.date(), slot
    return slot > datetime.datetime.fromisoformat(last), slot


def _notify_config() -> tuple:
    """(config in force, the first config problem or None): the layered config
    `brain config` shows and `health --notify` reads (`_state_config`), so the
    claim, `--status` and the repeat policy never disagree. An invalid file
    contributes nothing there, so its keys keep the built-in values while a
    valid file's still apply; the claim is made either way, and the `config`
    health token tells the owner instead of the notification going quiet."""
    cfg, unavailable = _state_config()
    problems = [unavailable] if unavailable else cfg.errors + cfg.local_errors
    return cfg, (problems[0] if problems else None)


def _notify_store_key() -> str:
    return _store_key(str(brain_dir()))


def _slot_str(slot: datetime.datetime) -> str:
    return slot.isoformat(timespec="minutes")


def _notify_claim() -> int:
    cfg, _why = _notify_config()
    if not cfg["notify.enabled"]:
        return 3
    now = _now()
    key = _notify_store_key()
    with _notify_locked():
        data = _notify_read()
        entry = data["stores"].get(key)
        last = entry.get("claimed_slot") if entry else None
        due, slot = _notify_decide(last, now, cfg["notify.days"], cfg["notify.at"])
        if due or entry is None:
            entry = dict(entry or {})
            entry["claimed_slot"] = _slot_str(slot)
            entry["claimed_at"] = now.isoformat(timespec="seconds")
            data["stores"][key] = entry
            _notify_write(data)
    return 0 if due else 3


def _notify_status() -> int:
    cfg, why = _notify_config()
    now = _now()
    data = _notify_read()
    entry = data["stores"].get(_notify_store_key()) or {}
    last = entry.get("claimed_slot")
    days, at = cfg["notify.days"], cfg["notify.at"]
    print(f"store:         {brain_dir()}")
    print(f"notifications: {'enabled' if cfg['notify.enabled'] else 'disabled'}")
    print(f"schedule:      {' '.join(days)} at {at} (local time), repeat {cfg['notify.repeat']}")
    if why:
        print(f"config:        {why} — see `brain config --check`")
    print(f"last claimed:  {last or 'never'}"
          + (f" (claimed {entry['claimed_at']})" if entry.get("claimed_at") else ""))
    if cfg["notify.enabled"]:
        due, _slot = _notify_decide(last, now, days, at)
        print(f"due now:       {'yes' if due else 'no'}")
        print(f"next slot:     {_slot_str(_notify_next_slot(days, at, now))}")
    print(f"state file:    {_notify_state_path()}")
    return 0


def cmd_notify(args) -> int:
    try:
        return _notify_claim() if args.claim else _notify_status()
    except NotifyStateError as e:
        print(f"brain notify: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # noqa: BLE001 — the contract: 1 is "error", the wrapper says so
        print(f"brain notify: {type(e).__name__}: {e}", file=sys.stderr)
        return 1


def _notify_token_id(tok: dict) -> str:
    """What makes a token the same token across runs: its key and its count
    (design M5), never its text, which may carry an age ("oldest 22d") that
    moves every day without anything changing. Hashed, so the state file
    holds no store content."""
    import hashlib  # noqa: PLC0415
    return hashlib.sha256(f"{tok['key']}\0{tok['count']}".encode()).hexdigest()[:16]


def _notify_lines(tokens: list, seen: list, repeat: str) -> tuple:
    """(lines, worth sending). `always` sends every token every slot, unmarked.
    `change` sends when the set differs from the last notification's in either
    direction (a token added, one cleared, a count changed), marking each token
    that was not in it `new:`; an empty set is a clean store, never sent."""
    if repeat != "change":
        return [t["detail"] for t in tokens], bool(tokens)
    known = set(seen)
    ids = [_notify_token_id(t) for t in tokens]
    lines = [("new: " if i not in known else "") + t["detail"] for t, i in zip(tokens, ids)]
    return lines, bool(tokens) and set(ids) != known


def _notify_text(tokens: list, repeat: str) -> list:
    """The lines `health --notify` prints. The set just computed is remembered
    (ids only), so under `change` what clears and returns is new again. Under
    `always` remembering is best effort (an unusable state file is the claim's
    error, never repaired here); it keeps the set current for a run that
    compares, such as a locked store's."""
    key = _notify_store_key()
    if repeat != "change":
        try:
            with _notify_locked():
                data = _notify_read()
                entry = dict(data["stores"].get(key) or {})
                entry["sent"] = sorted(_notify_token_id(t) for t in tokens)
                data["stores"][key] = entry
                _notify_write(data)
        except (NotifyStateError, OSError):
            pass
        return _notify_lines(tokens, [], repeat)[0]
    try:
        with _notify_locked():
            data = _notify_read()
            entry = dict(data["stores"].get(key) or {})
            lines, send = _notify_lines(tokens, entry.get("sent", []), repeat)
            entry["sent"] = sorted(_notify_token_id(t) for t in tokens)
            data["stores"][key] = entry
            _notify_write(data)
    except NotifyStateError as e:
        raise RuntimeError(str(e)) from e
    return lines if send else []


# --------------------------------------------------------------------------
# day — the daily place to pick (design M4)
# --------------------------------------------------------------------------

_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _day_doc(S: dict) -> dict:
    now = _now()
    _day_actions(S)
    return {
        "schema": _contract("brain.day"), "date": today(),
        "generated_at": now.astimezone().isoformat(timespec="seconds"),
        "store": S["store"], "config": S["config"], "sources": S["sources"],
        "limits": S["limits"], "summary": S["summary"], "pick": S["pick"],
        "sections": S["sections"], "tokens": [_public_token(t) for t in S["tokens"]],
    }


def _when(item: dict) -> str:
    d = item["days_until"]
    if d is None:
        return ""
    return "today" if d == 0 else (f"in {d}d" if d > 0 else f"{-d}d ago")


def _item_line(item: dict, label: str | None = None) -> str:
    bits = [item["title"]]
    if item["type"] == "milestone":
        bits[0] = f"{item['title']} (milestone of {item['path']})"
    if item["type"] == "task" and item["people"]:
        bits.append(", ".join(item["people"]))
    if item["date"]:
        bits.append(f"{'meeting' if item['type'] == 'meeting' else 'due'} {item['date']} "
                    f"({_when(item)})")
    if item["type"] == "task" and item["age_days"] is not None and not item["date"]:
        bits.append(f"{item['age_days']}d old")
    if item["quiet_days"] is not None and "over_threshold" in item["flags"]:
        bits.append(f"quiet {item['quiet_days']}d > {item['quiet_threshold']}d")
    for flag in ("stalled", "orphaned", "over_limit", "owed_alert"):
        if flag in item["flags"]:
            bits.append(flag.replace("_", " "))
    nm = item["next_milestone"]
    if nm:
        bits.append(f"next milestone {nm['date']} — {nm['text']}")
    line = " · ".join(bits)
    if item["next"]:
        line += f" → {item['next']}"
    return f"{label:<11} {line}" if label else line


def _sources_line(sources: dict) -> str | None:
    parts = [f"{name} {s['state']}" + (f" ({s['detail']})" if s.get("detail") else "")
             for name, s in sources.items()
             if s["state"] not in ("ok", "off") or (s["state"] == "off" and s.get("detail"))]
    return " · ".join(parts) or None


_FULL_SECTIONS = (
    ("overdue", "Overdue"), ("owed", "Owed"), ("due_soon", "Due soon"),
    ("meetings", "Meetings"), ("prepare", "To prepare"), ("in_flight", "In flight"),
    ("quiet", "Gone quiet"), ("waiting", "Waiting on others"), ("blocked", "Blocked"),
    ("unscheduled", "Unscheduled"), ("horizon", "Horizon"),
)


def _counts_line(doc: dict, window: int) -> str | None:
    """What the short view leaves out, counted (§D6): pick overflow, dated work
    due within the window that is not in the pick, waiting with the oldest age,
    blocked, and planned work with no date (which never goes quiet, §D5)."""
    s, sec = doc["summary"], doc["sections"]
    picked = {p["item"]["id"] for p in doc["pick"]}
    segs = [f"{v} more {k.replace('_', ' ')}" for k, v in s["more"].items()
            if v and k not in ("due_lead", "due_soon")]
    due = [i for i in sec["due_soon"] if i["id"] not in picked]
    if due:
        # The listing reaches as far as the longer of the window and an item's
        # lead (§D5), so the label names the reach actually counted.
        reach = max([window] + [i["days_until"] for i in due if i["days_until"] is not None])
        segs.append(f"{len(due)} due within {reach}d")
    if sec["waiting"]:
        oldest = max((i["age_days"] or 0) for i in sec["waiting"])
        segs.append(f"{len(sec['waiting'])} waiting ({oldest}d)")
    if sec["blocked"]:
        segs.append(f"{len(sec['blocked'])} blocked")
    if sec["unscheduled"]:
        segs.append(f"{len(sec['unscheduled'])} unscheduled")
    return "+ " + " · ".join(segs) if segs else None


def _day_text(doc: dict, full: bool = False, window: int = 14) -> str:
    if doc["store"] is None:
        return doc["summary"]["line"]
    s = doc["summary"]
    d = datetime.date.fromisoformat(doc["date"])
    version = doc["store"]["version"]
    if version is not None:
        shown = f"v{version}"
    else:
        shown = "locked" if doc["sources"]["encryption"]["state"] == "locked" else "unstamped"
    head = (f"brain day — {_WEEKDAYS[d.weekday()]} {doc['date']}"
            f" · store {shown}"
            f" · dstask {doc['sources']['dstask']['state']}")
    fetched = doc["sources"]["remote"]["fetched_at"]
    if fetched:
        head += f" · fetched {fetched[11:16]}"
    out = [head]
    segs = _limit_segments(doc["limits"])
    if segs:
        out.append(" · ".join(segs))
    if s["balance"]["line"]:
        out.append(s["balance"]["line"])
    out += ["", "Pick"]
    if doc["pick"]:
        out += [f"  {p['rank']}. " + _item_line(p["item"], p["reason"].replace("_", " "))
                for p in doc["pick"]]
    else:
        out.append("  nothing to pick")
    counts = _counts_line(doc, window)
    if counts:
        out += ["", counts]
    if full:
        for key, title in _FULL_SECTIONS:
            items = doc["sections"][key]
            if items:
                out += ["", f"{title} ({len(items)})"]
                out += [f"  {_item_line(i)}" for i in items]
        if doc["tokens"]:
            out += ["", "Tokens"]
            out += [f"  {t['key']} [{t['class']}] {t['detail']} — {t['remedy']}"
                    for t in doc["tokens"]]
    sl = _sources_line(doc["sources"])
    if sl:
        out += ["", sl]
    if not full:
        out += ["", "brain day --full for everything"]
    return "\n".join(out)


def cmd_day(args) -> int:
    try:
        cfg, unavailable = _state_config()
        S = _state(cfg, _today(), fetch=False, no_dstask=args.no_dstask,
                   config_unavailable=unavailable)
        doc = _day_doc(S)
        if args.json:
            import json  # noqa: PLC0415
            print(json.dumps(doc, indent=2))
        else:
            print(_day_text(doc, full=args.full, window=cfg["due.window_days"]))
        return 0
    except Exception as e:  # noqa: BLE001
        print(f"brain day: internal error: {type(e).__name__}: {e}", file=sys.stderr)
        return 2


# --------------------------------------------------------------------------
# ui — the brain space's handshake (brain.ui/1; design v21 §1.4, §2.1)
#
# The herdr mod renders what brain computes and decides nothing: which views
# (tabs) this store has and why, the session's argv, the hand-off texts, the
# capture preview forms, the keys it reserves and the paths whose change means
# "reload" all come from here. Detection reads page frontmatter only (never the
# activity cache), so `ui` writes nothing.
# --------------------------------------------------------------------------

# id -> (title, the read its tab runs, refresh interval in seconds or None).
# Today and Meetings poll because dstask lives in a repository the watch does
# not see.
_STANDARD_VIEWS = {
    "today": ("Today", ["day", "--json"], 300),
    "meetings": ("Meetings", ["meet", "--series", "--json"], 300),
    "reviews": ("Reviews", ["perf", "--list", "--json"], None),
    "people": ("People", ["pages", "--tag", PERSON_TAG, "--json"], None),
    "inbox": ("Inbox", ["inbox", "--json"], None),
    "browse": ("Browse", ["pages", "--json"], None),
}
_HIDDEN_REASON = {
    "meetings": "no series or meeting page",
    "reviews": "no review cycle, review or evidence page",
    "people": "no person page",
}
# Hand-off templates (a session's first or next message); the mod fills only
# these placeholders, from the item it was invoked on.
HANDOFF_PLACEHOLDERS = ("path", "stem", "title", "store")
HANDOFFS = {
    "process_inbox": "Process the brain inbox (the files in raw/inbox/) with the brain skill: "
                     "file each capture into the page it is about, delete the file, then commit.",
    "file_entry": "File the brain inbox capture {path} with the brain skill: it says what it is "
                  "about; file it there, delete the file, then commit.",
    "summarise_meeting": "Summarise the meeting {path} with the brain skill: fill ## Notes and "
                         "## Decisions from what is on the page and what I tell you; carry "
                         "decisions that outlive it to the series' parent. Ask before writing.",
    "draft_review": "Draft ## Assessment of the review {path} from its ## Evidence (run brain "
                    "perf {stem} --write first if the region is stale). Show me the draft "
                    "before writing.",
    "update_page": "Review {path} with the brain skill: compare status, next and Current state "
                   "with its recent activity and log, propose changes, and wait for my OK.",
    "open": "This session works in the brain store {store}. Run brain day and wait.",
}
# A hand-off that applies only where the store has what its view detects: a
# content rule, so [ui] show/hide (a display choice) moves neither.
_HANDOFF_VIEW = {"summarise_meeting": "meetings", "draft_review": "reviews"}
# What the capture dialog says under its chips about where the text goes (`{title}` and
# `{module}` are the item's title on screen and the module's name; the mod fills them).
CAPTURE_WHERE = {
    "about": "Saved as a capture about {title}: the session files it into that page.",
    "module": "Saved as a capture through the {module} template.",
    "inbox": "Saved as a capture about nothing in particular: the session decides where it goes.",
}
# Kept for a consumer of brain.ui/1 that still reads them (removing a key is a major change): the
# text is stored as typed since v22, so the "forms" are the identity and nothing offers a raw
# capture over a length.
CAPTURE_FORMS = {"inbox": "{text}", "about": "{text}"}
CAPTURE_RAW_OVER_CHARS = 500
# The mod's fixed keys (design v21 §2.3): no mnemonic brain emits may be one.
RESERVED_KEYS = ("j", "k", "h", "l", "enter", "backspace", "tab", "/", "a", "c", "C", "e", "N",
                 "s", "S", "r", "1", "2", "3", "4", "5", "6", "7", "8", "9", "?", "esc")
# What a change under the store means a reload (design v21 §2.5): anything but
# .git and tmp/, plus the refs a commit or pull moves. `.git/brain/**` (the
# activity cache, written by reads), the index and the objects stay out, or a
# view would reload itself in a loop.
WATCH = {"include": ["**"],
         "include_git": [".git/HEAD", ".git/refs/**", ".git/packed-refs", ".git/logs/HEAD"],
         "ignore": [".git/**", "tmp/**"]}


def _n(count: int, word: str, plural: str | None = None) -> str:
    return f"{count} {word if count == 1 else (plural or word + 's')}"


def _detected_views(pages: list, cfg: Config) -> dict:
    """{standard view id: the reason it applies, or None} from the store's pages.
    Archived pages (the archive/ bucket, or status archived) make no view: an
    archived person's review cycle included."""
    pages = [p for p in pages if p.has_fm]
    live = [p for p in pages if not rel(p.path).startswith("archive/")
            and p.fields.get("status") != "archived"]
    index = _RefIndex(pages)
    series = [p for p in live if has_tag(p, SERIES_TAG)]
    meetings = [p for p in live if not has_tag(p, SERIES_TAG)
                and (up := index.parent_of(p)) is not None and has_tag(up, SERIES_TAG)]
    people = [p for p in live if has_tag(p, PERSON_TAG)]
    cycles = _review_cycles(live, cfg, index)
    reviews = [p for p in live if has_tag(p, PERF_REVIEW_TAG)]
    evidence = [p for p in live if has_tag(p, EVIDENCE_TAG)]
    found = {v: "always" for v in ALWAYS_VIEWS}
    found["meetings"] = (f"detected: {_n(len(series), 'series', 'series')}" if series
                         else f"detected: {_n(len(meetings), 'meeting page')}" if meetings
                         else None)
    parts = ([_n(len(cycles), "review cycle")] if cycles else []) \
        + ([_n(len(reviews), "review page")] if reviews else []) \
        + ([_n(len(evidence), "evidence page")] if evidence else [])
    found["reviews"] = "detected: " + ", ".join(parts) if parts else None
    found["people"] = f"detected: {_n(len(people), 'person page')}" if people else None
    return found


def _view_entry(view_id: str, reason: str) -> dict:
    title, command, interval = _STANDARD_VIEWS[view_id]
    return {"id": view_id, "kind": view_id, "name": None, "mod": None, "title": title,
            "tab_name": title, "props": {"view": view_id}, "command": list(command),
            "reason": reason, "refresh": {"interval_s": interval}}


def _ui_views(pages: list | None, cfg: Config, why_partial: str | None,
              modules: list = ()) -> tuple:
    """(views_state, views, hidden, detected). `pages` None: the store could not
    be read (locked, or none), so only the always-on views, `partial`, and [ui]
    unread. `detected`: the view ids the store's pages make, before [ui].
    `modules`: `_module_states` of the store's module files; each valid one is a
    `module:<name>` view (by name, before Browse), an invalid one is hidden
    with its first error."""
    if pages is None:
        views = [_view_entry(v, "always") for v in VIEW_IDS if v in ALWAYS_VIEWS]
        hidden = [{"id": v, "reason": why_partial} for v in VIEW_IDS if v not in ALWAYS_VIEWS]
        return "partial", views, hidden, set(ALWAYS_VIEWS)
    found = _detected_views(pages, cfg)
    detected = {v for v, why in found.items() if why is not None}
    for v in cfg["ui.show"]:
        if v in found:
            found[v] = "brain.toml: forced"
    hidden = []
    for v in VIEW_IDS:
        if v in cfg["ui.hide"] and v not in ALWAYS_VIEWS:
            hidden.append({"id": v, "reason": "brain.toml: hidden"})
        elif found[v] is None:
            hidden.append({"id": v, "reason": _HIDDEN_REASON[v]})
    entries = {v: _view_entry(v, found[v]) for v in VIEW_IDS if found[v] is not None}
    mod_ids = []
    for mf, spec, errs in sorted(modules, key=lambda m: m[0].name):
        vid = f"module:{mf.name}"
        if spec is None:
            hidden.append({"id": vid, "reason": errs[0]})
        elif vid in cfg["ui.hide"]:
            hidden.append({"id": vid, "reason": "brain.toml: hidden"})
        else:
            entries[vid] = _module_view_entry(mf.name, spec)
            mod_ids.append(vid)
    gone = {h["id"] for h in hidden}
    standard = [v for v in VIEW_IDS if v not in gone]
    # a store's own views sit between Inbox and Browse until [ui] order says otherwise
    default = [v for v in standard if v != "browse"] + mod_ids + ["browse"]
    first = [v for v in dict.fromkeys(cfg["ui.order"]) if v in default]
    order = first + [v for v in default if v not in first]
    return "complete", [entries[v] for v in order], hidden, detected


def _ui_config(readable: bool) -> Config:
    """The config `ui` applies: brain.toml only from a readable store (a locked
    one's is ciphertext), local.toml always; a file that does not validate
    contributes nothing, as for `day`."""
    def text(path: Path) -> str | None:
        # Undecodable, unreadable or still ciphertext: that file contributes
        # nothing, and the other still applies.
        try:
            return _read_text_or_none(path)
        except ConfigUnavailable:
            return None

    store = str(brain_dir())
    brain_text = text(brain_dir() / BRAIN_TOML) if readable else None
    try:
        return _config_from_texts(brain_text, text(_local_config_path()), store)
    except ConfigUnavailable:
        return _default_config()


def _applicable_handoffs(detected: set) -> dict:
    """The hand-off templates this store has: a meeting or review one only where
    the store has what its view detects."""
    return {k: v for k, v in HANDOFFS.items()
            if _HANDOFF_VIEW.get(k) is None or _HANDOFF_VIEW[k] in detected}


def _store_head(state: str, version, remedy) -> dict:
    """The contracts' StoreHead (design v21 §1.2)."""
    return {"path": resolved_store(), "version": version, "cli_version": TEMPLATE_VERSION,
            "state": state, "interrupted": False, "remedy": remedy}


def _ui_store() -> tuple:
    """(StoreHead, readable): `off` when there is no store; a folder that is no
    git repository yet reads as `unlocked`, as `day` reads it."""
    if not _has_store():
        return _store_head("off", None, f"no brain store at {resolved_store()}: `brain init` "
                                        f"or `brain clone <url>`"), False
    st = _crypt_state(hooks=False)
    if st.state == "locked":
        st = _crypt_state()
        return _store_head("locked", None, st.remedy), False
    if st.state == "plain":
        return _store_head("plain", store_version(), _state_message(st)), True
    return _store_head("unlocked", store_version(), None), True


def _ui_doc() -> dict:
    head, readable = _ui_store()
    cfg = _ui_config(readable)
    pages = _pages_at("worktree") if readable else None
    why = "store locked" if head["state"] == "locked" else "no store"
    modules = _module_states(_module_files(), _RefIndex([p for p in pages if p.has_fm]),
                             frozenset(cfg["schema.extra_fields"])) \
        if pages is not None else []
    views_state, views, hidden, detected = _ui_views(pages, cfg, why, modules)
    store = resolved_store()
    return {
        "schema": _contract("brain.ui"),
        "generated_at": _now().astimezone().isoformat(timespec="seconds"),
        "store": head,
        "contracts": dict(CONTRACTS),
        "views_state": views_state,
        "views": views,
        "hidden": hidden,
        "store_mods": [],
        "session": {"argv": ["env", f"BRAIN_DIR={store}", *cfg["session.agent"]],
                    "label": f"brain.store={store}", "folder": store},
        "handoffs": _applicable_handoffs(detected),
        "capture": {"forms": dict(CAPTURE_FORMS), "raw_over_chars": CAPTURE_RAW_OVER_CHARS,
                    "where": dict(CAPTURE_WHERE)},
        "keys": {"reserved": list(RESERVED_KEYS)},
        "watch": {k: list(v) for k, v in WATCH.items()},
    }


def _ui_text(doc: dict) -> str:
    s = doc["store"]
    version = f", v{s['version']}" if s["version"] is not None else ""
    out = [f"store    {s['path']} ({s['state']}{version})"]
    if s["remedy"]:
        out.append(f"         {s['remedy']}")
    out.append(f"views    {doc['views_state']}")
    width = max(len(v["id"]) for v in doc["views"] + doc["hidden"])
    out += [f"  {v['id']:<{width}}  {v['reason']}" for v in doc["views"]]
    if doc["hidden"]:
        out.append("hidden")
        out += [f"  {h['id']:<{width}}  {h['reason']}" for h in doc["hidden"]]
    out.append("session  " + shlex.join(doc["session"]["argv"]))
    return "\n".join(out)


def cmd_ui(args) -> int:
    try:
        doc = _ui_doc()
        if args.json:
            import json  # noqa: PLC0415
            print(json.dumps(doc, indent=2))
        else:
            print(_ui_text(doc))
        return 0
    except Exception as e:  # noqa: BLE001 — the contract: exit 2, nothing on stdout
        print(f"brain ui: internal error: {type(e).__name__}: {e}", file=sys.stderr)
        return 2


# --------------------------------------------------------------------------
# read models — what the brain space draws (design v21 §1.6–1.11)
#
# pages, page, links --to, meet --series/--prep/--list, perf --list, evidence
# --list and inbox, each a versioned JSON document computed from the same
# functions the text commands use: no second implementation of any rule. Every
# document has the contracts' head (schema, date, generated_at, store); a
# locked or absent store gives the same shape with empty lists, a plain one is
# computed as normal. Nothing here writes a page.
# --------------------------------------------------------------------------

# The Browse view's group order: the page buckets, `index` for root files and
# `raw` for captures (no page lives in those two yet).
BROWSE_GROUPS = ("index", "areas", "goals", "projects", "resources", "mocs", "raw", "archive")
UNREADABLE_CIPHERTEXT = "ciphertext: brain encrypt --unlock"
# The hand-offs a single page can offer, and their button labels.
_PAGE_HANDOFFS = {
    "update_page": "Ask the session to update this page",
    "summarise_meeting": "Ask the session to summarise this meeting",
    "draft_review": "Ask the session to draft this review",
}
# The order the working view draws a page's parts in.
_PAGE_BLOCKS = ("facts", "chain", "series", "meetings", "topics", "children", "milestones",
                "tasks", "evidence", "backlinks", "segments")
_WIKI_FULL_RE = re.compile(r"\[\[([^\]|\n#]+)(?:#[^\]|\n]*)?(?:\|([^\]\n]*))?\]\]")


def _doc_head(name: str) -> tuple:
    """(the contract's head, whether the store can be read): the document every
    read model starts from."""
    head, readable = _ui_store()
    return ({"schema": _contract(name), "date": today(),
             "generated_at": _now().astimezone().isoformat(timespec="seconds"),
             "store": head}, readable)


def _days_phrase(days: int) -> str:
    return "today" if days == 0 else (f"in {days}d" if days > 0 else f"{-days}d ago")


def _ago_phrase(days: int) -> str:
    return "today" if days == 0 else ("yesterday" if days == 1 else f"{days}d ago")


def _dirty_paths() -> set | None:
    """The page paths whose working file differs from HEAD (edited, added or
    deleted; staged or not): another session's uncommitted work shows as a dot
    and is never written over. None when git cannot say: the read model then
    reports `dirty: null`, and a write that refuses on a dirty path must treat
    that as dirty too (fail closed), never as the empty set."""
    r = _git_store("--no-optional-locks", "status", "--porcelain=v1", "-z", "--no-renames",
                   "--untracked-files=all", "--", *PAGE_BUCKETS)
    if r.state != "ok":
        return None
    return {rec[3:] for rec in r.stdout.split("\0") if len(rec) > 3}


class _ReadCtx:
    """What the read models share, computed once: the readable pages, the
    reference index, the sensitive set and (on first use) the activity clock,
    dstask and the dirty paths."""

    def __init__(self):
        self.cfg, _ = _state_config()
        self.pages, self.unreadable = [], []
        for path in all_pages():
            try:
                pg = parse_page(path)
            except StoreLocked:
                self.unreadable.append(path)
                continue
            except (UnicodeDecodeError, OSError):
                continue
            if pg.has_fm:
                self.pages.append(pg)
        self.index = _RefIndex(self.pages)
        self.sens = _sensitive_paths(self.pages, self.index)
        self.as_of = _today()
        self._lazy: dict = {}

    def lazy(self, key, make):
        if key not in self._lazy:
            self._lazy[key] = make()
        return self._lazy[key]

    @property
    def activity(self):
        return self.lazy("activity", lambda: _activity(self.pages, self.cfg, self.as_of))

    @property
    def dirty(self) -> set | None:
        return self.lazy("dirty", _dirty_paths)

    def is_dirty(self, relpath: str) -> bool | None:
        """Whether a page's working file differs from HEAD; None: git cannot say."""
        return None if self.dirty is None else relpath in self.dirty

    @property
    def dstask(self) -> DstaskRead:
        return self.lazy("dstask", lambda: _dstask_read(self.cfg))

    @property
    def writable(self) -> bool:
        """Whether the store takes writes: the actions of every item come only then."""
        return self.lazy("writable", _actions_enabled)

    @property
    def child_counts(self) -> dict:
        def count():
            out: dict = {}
            for p in self.pages:
                up = self.index.parent_of(p)
                if up is not None:
                    out[up.path] = out.get(up.path, 0) + 1
            return out
        return self.lazy("children", count)

    @property
    def detected(self) -> set:
        return self.lazy("detected", lambda: {
            v for v, why in _detected_views(self.pages, self.cfg).items() if why})

    def ref(self, p: Page) -> dict:
        return _page_ref_json(p, rel(p.path) in self.sens)

    def refs(self, value) -> list:
        return [self.ref(x) for r in _ref_values(value) if (x := self.index.resolve(r))]

    def by_path(self, path: Path):
        return next((p for p in self.pages if p.path.resolve() == path.resolve()), None)


def _group_of(relp: str) -> str:
    head = relp.split("/", 1)[0]
    return head if "/" in relp and head in BROWSE_GROUPS else "index"


def _page_entry(p: Page, C: _ReadCtx) -> dict:
    """One `brain.pages/1` entry."""
    f = p.fields
    r = rel(p.path)
    live = is_live_work(p)
    qctx = C.lazy("qctx", lambda: {"activity": C.activity, "pages": C.pages, "index": C.index,
                                    "flag": None, "as_of": C.as_of})
    quiet = None
    if live:
        q = _quiet(p, C.cfg, C.as_of, qctx)
        thr = None if q.threshold is None or q.threshold.never else q.threshold.value
        over = q.over and (f.get("kind") != "goal" or _horizon_of(p) == "quarter")
        quiet = {"days": q.days, "threshold": thr, "over": over}
    eff = _effective_activity(p, C.activity, C.pages)
    activity = None if eff is None else {
        "date": eff[0], "days": (C.as_of - datetime.date.fromisoformat(eff[0])).days,
        "evidence": eff[1]}
    due = _valid_due(p)
    subject = f.get("subject")
    subject_ref = None
    if isinstance(subject, str) and subject.strip() not in ("", "me"):
        subject_ref = next(iter(C.refs(subject)), None)
    parent = C.index.parent_of(p)
    tags = f.get("tags")
    return {
        "path": r, "stem": p.slug, "group": _group_of(r), "title": f.get("title") or p.slug,
        "kind": f.get("kind"), "status": f.get("status"), "attention": f.get("attention"),
        "parent": None if parent is None else C.ref(parent),
        "tags": [str(t) for t in tags] if isinstance(tags, list) else [],
        "with": C.refs(f.get("with")),
        "subject": subject_ref,
        "summary": f.get("summary") or f.get("title"), "next": f.get("next") or None,
        "due": due, "days_until": _days_until(due), "sensitive": r in C.sens,
        "activity": activity, "quiet": quiet,
        "children": C.child_counts.get(p.path, 0), "dirty": C.is_dirty(r),
    }


def _unreadable_entry(path: Path, C: _ReadCtx) -> dict:
    r = rel(path)
    return {"path": r, "stem": slug_of(path), "group": _group_of(r), "title": None, "kind": None,
            "status": None, "attention": None, "parent": None, "tags": [], "with": [],
            "subject": None, "summary": None, "next": None, "due": None, "days_until": None,
            "sensitive": False, "activity": None, "quiet": None, "children": 0,
            "dirty": C.is_dirty(r), "unreadable": UNREADABLE_CIPHERTEXT}


def _pages_doc(kind=None, tag=None, under=None) -> dict:
    doc, readable = _doc_head("brain.pages")
    doc.update(filter={"kind": kind, "tag": tag, "under": under} if (kind or tag or under)
               else None, groups=list(BROWSE_GROUPS), pages=[])
    if not readable:
        return doc
    C = _ReadCtx()
    chosen = C.pages
    if under:
        root = C.by_path(resolve_page(under))
        if root is None:
            die(f"'{under}' is not a page with frontmatter")
        keep = {p.path for p in _descendants(root, C.pages)}
        chosen = [p for p in chosen if p.path in keep]
    chosen = [p for p in chosen if (not kind or p.fields.get("kind") == kind)
              and (not tag or tag in (p.fields.get("tags") or []))]
    entries = [_page_entry(p, C) for p in chosen]
    if not (kind or tag or under):
        entries += [_unreadable_entry(p, C) for p in C.unreadable]
    entries.sort(key=lambda e: (BROWSE_GROUPS.index(e["group"]), e["path"]))
    doc["pages"] = entries
    return doc


def _pages_text(doc: dict) -> str:
    rows = [f"{p['group']:9} {p['status'] or '':8} {p['stem']} — {p['summary'] or p['title'] or ''}"
            for p in doc["pages"]]
    return "\n".join(rows) or "(no pages)"


# -- the page's body as Markdown segments ---------------------------------------

def _body_segments(body: str, C: _ReadCtx) -> list:
    """The body as Markdown segments: every wikilink a `brain:` link (a label
    after `|` is kept), a broken or ambiguous one struck through, HTML comments
    removed. Code and fences are kept as written. Generated regions are content:
    only their comment markers go."""
    def link(m):
        target = m.group(1).strip()
        label = (m.group(2) or "").strip()
        page = C.index.resolve(target)
        if page is None:
            return f"~~{label or target}~~"
        ref = page.slug if len(C.index.by_stem.get(page.slug, ())) == 1 \
            else rel(page.path)[: -len(".md")]
        text = (label or page.fields.get("title") or page.slug).replace("[", "\\[").replace("]", "\\]")
        return f"[{text}](brain:{ref})"

    out, pos = [], 0
    for s, e in _verbatim_spans(body):
        if s < pos:
            continue
        out.append(_WIKI_FULL_RE.sub(link, body[pos:s]))
        piece = body[s:e]
        if not (piece.startswith("<!--") and piece.endswith("-->")):
            out.append(piece)
        pos = e
    out.append(_WIKI_FULL_RE.sub(link, body[pos:]))
    text = "".join(out)
    return [{"type": "markdown", "text": text}] if text.strip() else []


# -- backlinks (shared with `links --to`) -----------------------------------------

def _backlink_pages(path: Path) -> list:
    """The pages that link to the page at `path`, by path."""
    stem, ref = path.stem, rel(path)[: -len(".md")]
    hits = []
    for p in all_pages():
        if p.resolve() == path.resolve():
            continue
        try:
            pg = parse_page(p)
        except (OSError, UnicodeDecodeError, StoreLocked):
            continue    # health/check already surface unreadable pages
        if {stem, ref} & _page_wiki_targets(pg):
            hits.append(pg)
    return sorted(hits, key=lambda pg: rel(pg.path))


def _links_doc(to: str) -> dict:
    doc, readable = _doc_head("brain.links")
    doc.update(to=None, **{"from": []})
    if not readable:
        return doc
    C = _ReadCtx()
    path = resolve_page(to)
    doc["to"] = _link_ref(path, C)
    doc["from"] = [_link_ref(pg.path, C, pg) for pg in _backlink_pages(path)]
    return doc


def _link_ref(path: Path, C: _ReadCtx, page: Page | None = None) -> dict:
    """A PageRef for `path`: from the readable pages, else from what the file says."""
    page = C.by_path(path) or page
    if page is None:
        try:
            page = parse_page(path)
        except (OSError, UnicodeDecodeError, StoreLocked):
            return {"path": rel(path), "stem": slug_of(path), "title": slug_of(path),
                    "sensitive": False}
    return {"path": rel(page.path), "stem": page.slug,
            "title": page.fields.get("title") or page.slug,
            "sensitive": rel(page.path) in C.sens}


# -- dstask tasks as the contracts word them ------------------------------------------

def _task_obj(t: dict, tag_map: dict) -> dict:
    tags = [str(x) for x in (t.get("tags") or [])]
    return {"uuid": t.get("uuid"), "id": t.get("id"), "summary": t.get("summary") or "",
            "tags": tags, "project": t.get("project") or "", "priority": t.get("priority") or "",
            "since": _task_date(t.get("created")), "due": _task_date(t.get("due")),
            "people": sorted({s for tag in tags for s in tag_map.get(tag, ())})}


def _sorted_tasks(tasks: list) -> list:
    return sorted(tasks, key=lambda t: (_task_date(t.get("created")) or "", str(t.get("uuid"))))


def _split_tasks(tasks: list, cfg: Config, tag_map: dict) -> tuple:
    """(owe, owed, other): the tasks I owe (`tasks.owed_tag`), those owed to me
    (`tasks.waiting_tag`) and the rest, each as Task objects."""
    owed_tag, waiting_tag = cfg["tasks.owed_tag"], cfg["tasks.waiting_tag"]

    def has(t, tag):
        return bool(tag) and tag in (t.get("tags") or [])
    owe = [t for t in tasks if has(t, owed_tag)]
    owed = [t for t in tasks if has(t, waiting_tag) and not has(t, owed_tag)]
    other = [t for t in tasks if not has(t, owed_tag) and not has(t, waiting_tag)]
    return tuple([_task_obj(t, tag_map) for t in _sorted_tasks(x)] for x in (owe, owed, other))


def _series_tasks(series: Page, C: _ReadCtx) -> list:
    tags = _series_task_tags(series, C.index)
    return [t for t in C.dstask.tasks if tags & {str(x) for x in (t.get("tags") or [])}]


# -- series, prep, meetings -------------------------------------------------------------

def _series_entry(s: Page, st: dict, C: _ReadCtx) -> dict:
    nxt = st["next"]
    days = None if nxt is None else (datetime.date.fromisoformat(nxt) - C.as_of).days
    planned = next((p for d, p in st["planned"] if d == nxt), None)
    people = [C.ref(p) for p in st["people"]]
    cfg = C.cfg
    owe = owed = 0
    if C.dstask.state == "ok":
        tag_map = _person_tags(C.pages)
        o, w, _ = _split_tasks(_series_tasks(s, C), cfg, tag_map)
        owe, owed = len(o), len(w)
    cadence = str(s.fields.get("cadence") or "") or None
    return {
        **C.ref(s), "status": s.fields.get("status"), "with": people,
        "one_to_one": len(people) == 1, "cadence": cadence,
        "cadence_label": None if cadence is None else f"every {cadence}",
        "last": st["last"], "next": nxt, "days_until": days,
        "next_label": None if days is None else _days_phrase(days),
        "overdue": st["overdue"], "planned": None if planned is None else C.ref(planned),
        "open_topics": len(st["open_topics"]), "owe": owe, "owed": owed,
        "tasks_state": C.dstask.state,
        "actions": _series_actions(rel(s.path), s.fields.get("status") == "active",
                                   planned is not None, bool(st["planned"]) or nxt is not None,
                                   nxt)
        if C.writable else [],
    }


def _series_list(C: _ReadCtx) -> list:
    out = []
    for s in (p for p in C.pages if has_tag(p, SERIES_TAG)):
        out.append((s, _series_state(s, C.pages, C.cfg, C.index)))
    out.sort(key=lambda x: (x[0].fields.get("status") == "archived", x[1]["next"] is None,
                            x[1]["next"] or "", rel(x[0].path)))
    return [_series_entry(s, st, C) for s, st in out]


def _series_doc() -> dict:
    doc, readable = _doc_head("brain.series")
    doc["series"] = _series_list(_ReadCtx()) if readable else []
    return doc


def _series_text(doc: dict) -> str:
    rows = [f"{s['stem']}  {s['title']}  last {s['last'] or '—'} · next {s['next'] or '—'}"
            + (" · overdue" if s["overdue"] else "") for s in doc["series"]]
    return "\n".join(rows) or "(no series)"


def _meet_target(C: _ReadCtx, ref: str) -> tuple:
    """(series page, its state) for a series ID or the person a 1:1 is with."""
    series = _resolve_series(ref, C.pages, C.index)
    return series, _series_state(series, C.pages, C.cfg, C.index)


def _prep_doc(ref: str) -> dict:
    doc, readable = _doc_head("brain.prep")
    doc.update(series=None, topics=[], promises={"state": "off", "detail": None, "owe": [],
                                                 "owed": []},
               last_decisions=None, notes=[], actions=[])
    if not readable:
        return doc
    C = _ReadCtx()
    series, st = _meet_target(C, ref)
    doc["series"] = _series_entry(series, st, C)
    doc["actions"] = [dict(a) for a in doc["series"]["actions"]]
    doc["topics"] = [{"id": i, "origin": i.split("#")[0], "text": t, "carried": carried}
                     for i, (t, carried) in _open_topic_info(st["held"]).items()]
    read = C.dstask
    doc["promises"] = {"state": read.state, "detail": read.detail, "owe": [], "owed": []}
    if read.state == "ok":
        owe, owed, _ = _split_tasks(_series_tasks(series, C), C.cfg, _person_tags(C.pages))
        doc["promises"].update(owe=owe, owed=owed)
    held = st["held"][-1][1] if st["held"] else None
    if held is not None:
        doc["last_decisions"] = {"date": _meeting_date(held), "path": rel(held.path),
                                 "lines": _decisions_of(_read_store(held.path))}
    doc["notes"] = _prep_notes(st)
    return doc


def _meetings_doc(ref: str) -> dict:
    doc, readable = _doc_head("brain.meetings")
    doc.update(series=None, meetings=[])
    if not readable:
        return doc
    C = _ReadCtx()
    series, st = _meet_target(C, ref)
    doc["series"] = C.ref(series)
    doc["meetings"] = [
        {"date": d, "status": "held" if _is_held(p) else "planned", "path": rel(p.path),
         "stem": p.slug}
        for d, p in sorted(st["meetings"], key=lambda x: (x[0], rel(x[1].path)), reverse=True)]
    return doc


# -- reviews and evidence ----------------------------------------------------------------

def _evidence_lines_of(page: Page, C: _ReadCtx) -> list:
    """The `brain.evidence/1` lines of an evidence page, as stored (newest first)."""
    out = []
    for _, ln in _section_lines(_read_store(page.path), "Evidence"):
        m = _EVIDENCE_LINE.match(ln.rstrip())
        if not (m and is_valid_date(m.group(1))):
            continue

        def target(group, head, tail):
            if not group:
                return None
            hit = C.index.resolve(_ref_target(group[len(head):-len(tail)]))
            return None if hit is None else C.ref(hit)
        out.append({"date": m.group(1), "text": m.group(2).strip(),
                    "page": target(m.group(3), " — [[", "]]"),
                    "from": target(m.group(4), " (from [[", "]])")})
    return out


def _evidence_page(C: _ReadCtx, key: str) -> Page | None:
    mine = [p for p in C.pages if has_tag(p, EVIDENCE_TAG) and _subject_key(p, C.index) == key]
    return sorted(mine, key=lambda p: rel(p.path))[0] if mine else None


def _evidence_body(C: _ReadCtx, subject: Page | None, page: Page | None = None) -> dict:
    page = page or _evidence_page(C, "me" if subject is None else rel(subject.path))
    return {"subject": None if subject is None else C.ref(subject),
            "page": None if page is None else C.ref(page),
            "lines": [] if page is None else _evidence_lines_of(page, C)}


def _evidence_doc(subject_ref: str | None) -> dict:
    doc, readable = _doc_head("brain.evidence")
    doc.update(subject=None, page=None, lines=[])
    if not readable:
        return doc
    C = _ReadCtx()
    subject = None
    if subject_ref:
        subject = C.index.resolve(subject_ref)
        if subject is None or not has_tag(subject, PERSON_TAG):
            die(f"'{subject_ref}' is not a person page")
    doc.update(_evidence_body(C, subject))
    return doc


def _handoff_offered(C: _ReadCtx, template: str) -> bool:
    """Whether the store takes writes and has the hand-off (a review one only
    where the store has reviews): nothing is offered otherwise."""
    return C.writable and template in _applicable_handoffs(C.detected)


def _review_actions(C: _ReadCtx, nxt: dict | None) -> list:
    """Draft the open review's assessment (a hand-off), for a subject that has one."""
    if nxt is None or not _handoff_offered(C, "draft_review"):
        return []
    return [_handoff_action("draft", "Draft the review", "w", "draft_review",
                            {"path": nxt["path"], "stem": nxt["stem"]})]


def _inbox_actions(C: _ReadCtx, entry_id: str, path: str, committed: bool) -> list:
    """File a committed capture (a hand-off carrying its path, never its text) or
    Drop it. Another session's uncommitted capture offers neither."""
    if not committed or not C.writable:
        return []
    out = []
    if _handoff_offered(C, "file_entry"):
        out.append(_handoff_action("file", "File this", "f", "file_entry", {"path": path}))
    out.append(_action("drop", "Drop", "d", ["capture", "--drop", entry_id],
                       confirm="Delete this capture from the inbox?"))
    return out


def _reviews_doc() -> dict:
    doc, readable = _doc_head("brain.reviews")
    doc["subjects"] = []
    if not readable:
        return doc
    C = _ReadCtx()
    cycles = {c["subject"]: c for c in _review_cycles(C.pages, C.cfg, C.index)}
    reviews: dict = {}
    for p in C.pages:
        if has_tag(p, PERF_REVIEW_TAG):
            reviews.setdefault(_subject_key(p, C.index), []).append(p)
    evidence = {_subject_key(p, C.index): p for p in sorted(
        (p for p in C.pages if has_tag(p, EVIDENCE_TAG)), key=lambda p: rel(p.path))[::-1]}
    people = {rel(p.path): p for p in C.pages if has_tag(p, PERSON_TAG)}
    keys = sorted((k for k in people if k in cycles or k in reviews or k in evidence),
                  key=lambda k: (people[k].fields.get("title") or "", k))
    if "me" in cycles or "me" in reviews or "me" in evidence:
        keys.insert(0, "me")
    subjects = []
    for key in keys:
        person = None if key == "me" else people[key]
        rows = sorted(reviews.get(key, []), key=lambda p: (_valid_due(p) or "9999-99-99",
                                                           rel(p.path)))
        entries = [{**C.ref(p), "due": _valid_due(p), "days_until": _days_until(_valid_due(p)),
                    "status": p.fields.get("status")} for p in rows]
        body = _evidence_body(C, person)
        ev = None
        if body["page"] is not None:
            lines = body["lines"]
            ev = {"page": body["page"], "count": len(lines),
                  "latest": None if not lines else {"date": lines[0]["date"],
                                                    "text": lines[0]["text"]}}
        nxt = None
        open_rows = [(p, e) for p, e in zip(rows, entries)
                     if e["due"] and p.fields.get("status") not in ("done", "archived")]
        if open_rows:
            p, e = open_rows[0]
            win = _perf_window(p, C.pages, C.index, key, e["due"])
            inside = sum(1 for ln in body["lines"] if _in_window(ln["date"], win))
            nxt = {**e, "window": win, "in_window": inside}
        cyc = cycles.get(key)
        subjects.append({
            "subject": None if person is None else C.ref(person),
            "title": "Me" if person is None else person.fields.get("title") or person.slug,
            "evidence": ev, "reviews": entries, "next": nxt,
            "cycle": None if cyc is None else {"next_date": cyc["date"],
                                               "missing": cyc["missing"]},
            "actions": _review_actions(C, nxt)})
    doc["subjects"] = subjects
    return doc


def _reviews_text(doc: dict) -> str:
    out = []
    for s in doc["subjects"]:
        nxt = s["next"]
        out.append(f"{s['title']}: " + (f"next review {nxt['due']} ({nxt['in_window']} evidence "
                                        f"in its window)" if nxt else "no open review"))
    return "\n".join(out) or "(no reviews)"


# -- the inbox -------------------------------------------------------------------------------

def _inbox_in_head() -> set:
    """The names of the raw/inbox/ files HEAD records (none before a first commit)."""
    r = _git_store("ls-tree", "-z", "--name-only", "HEAD", "--", INBOX_DIR + "/")
    if r.state != "ok":
        return set()
    return {Path(x).name for x in _nul_names(r.stdout)}


def _read_capture(path: Path) -> dict:
    """One inbox file as a record: `id`, `stamp` (`captured`, else None), `text`
    (the body, trailing line break dropped), the `about` link text, `item`,
    `from`, `module` (each None when absent). The id is the file name's when it
    has the capture form, else the hash of the content. A file without
    frontmatter is all text. Raises what `_read_store` raises."""
    content = _read_store(path)
    m = _INBOX_NAME.fullmatch(path.name)
    eid = m.group(3) if m else _inbox_id(content)
    page = parse_page(path, content)
    f = page.fields if page.has_fm else {}

    def one(key):
        v = f.get(key)
        return v if isinstance(v, str) and v else None
    stamp = one("captured")
    return {"id": eid, "stamp": stamp if stamp and _INBOX_STAMP.fullmatch(stamp) else None,
            "text": (page.body if page.has_fm else content).rstrip("\n"),
            "about": one("about"), "item": one("item"), "from": one("from"),
            "module": one("module")}


def _inbox_findings(staged: bool) -> tuple:
    """(errors, warnings) for the inbox files, which `check` and the gate share.
    The gate judges the files this commit adds (from the index) and a finding is
    an error there, since nothing can fix a committed capture but deleting it;
    a plain `check` reads every file in the working tree and warns. A file is
    well formed when it is named `<date>-<HHMM>-<id>.md` after its own `captured`
    stamp and content, has only the keys of INBOX_KEYS, each a single value,
    a valid `captured` and a body; an `about` that no longer names a page is a
    warning even at the gate (the page may have moved since)."""
    texts: dict = {}
    if staged:
        r = _git_store("diff", "--cached", "--name-only", "-z", "--diff-filter=A", "--",
                       INBOX_DIR + "/")
        if r.state != "ok":
            raise StagedTreeError(_git_failure("diff --cached", r))
        relps = [x for x in _nul_names(r.stdout) if x.endswith(".md")]
        texts = {k: v for k, v in _staged_texts(relps).items() if v is not None}
    else:
        for f in _inbox_names():
            try:
                texts[rel(f)] = _read_store(f)
            except (StoreLocked, UnicodeDecodeError, OSError):
                continue
    errs, warns = [], []
    index = None
    for relp, text in sorted(texts.items()):
        name = Path(relp).name
        found, soft = [], []
        page = parse_page(Path(relp), text)
        nm = _INBOX_NAME.fullmatch(name)
        if not nm:
            found.append("not named <YYYY-MM-DD>-<HHMM>-e-<8 hex>.md")
        elif nm.group(3) != _inbox_id(text):
            found.append(f"the id in its name is not the hash of its content ({_inbox_id(text)})")
        if not page.has_fm:
            found.append("no frontmatter: a capture opens with `---` and `captured: …`")
        else:
            for k in page.fields:
                if k not in INBOX_KEYS:
                    found.append(f"unknown key `{k}` (a capture holds {', '.join(INBOX_KEYS)})")
            for k in INBOX_KEYS:
                v = page.fields.get(k)
                if k in page.fields and (not isinstance(v, str) or not v):
                    found.append(f"`{k}` must be one non-empty value")
            stamp = page.fields.get("captured")
            if not isinstance(stamp, str) or not _INBOX_STAMP.fullmatch(stamp) \
                    or not is_valid_date(stamp[:10]):
                found.append("`captured` is missing or not `YYYY-MM-DD HH:MM`")
            elif nm and f"{nm.group(1)} {nm.group(2)[:2]}:{nm.group(2)[2:]}" != stamp:
                found.append("its name's date and time are not its `captured` stamp")
            about = page.fields.get("about")
            if isinstance(about, str) and about:
                if index is None:
                    index = _RefIndex([pg for pg in _pages_at("index" if staged else "worktree")
                                   if pg.has_fm])
                if index.resolve(about) is None:
                    soft.append(f"`about` {about} names no single page")
            if not page.body.strip():
                found.append("no text")
        (errs if staged else warns).extend(f"{relp}: {m}" for m in found)
        warns.extend(f"{relp}: {m}" for m in soft)
    return errs, warns


def _inbox_doc() -> dict:
    doc, readable = _doc_head("brain.inbox")
    doc.update(path=INBOX_DIR, entries=[], captures=[], actions=[])
    if not readable:
        return doc
    C = _ReadCtx()
    in_head = _inbox_in_head()
    found = []
    for f in _inbox_names():
        try:
            rec = _read_capture(f)
        except StoreLocked:             # still ciphertext: say so, don't fail
            doc["unreadable"] = UNREADABLE_CIPHERTEXT
            continue
        except (UnicodeDecodeError, OSError):
            continue
        about = []                       # the page it is about, then any other it links, once each
        for target in ([_ref_target(rec["about"])] if rec["about"] else []) + \
                [lm.group(1).strip() for lm in WIKILINK_RE.finditer(rec["text"])]:
            hit = C.index.resolve(target)
            if hit is not None and hit not in about:
                about.append(hit)
        relp = rel(f)
        committed = f.name in in_head
        nm = _INBOX_NAME.fullmatch(f.name)
        order = rec["stamp"] or (f"{nm.group(1)} {nm.group(2)[:2]}:{nm.group(2)[2:]}" if nm else "")
        found.append((order, relp, {
            "id": rec["id"], "path": relp, "stamp": rec["stamp"], "text": rec["text"],
            "about": [C.ref(h) for h in about], "item": rec["item"], "from": rec["from"],
            "module": rec["module"], "committed": committed,
            "actions": _inbox_actions(C, rec["id"], relp, committed)}))
    doc["entries"] = [e for _, _, e in sorted(found, key=lambda x: (x[0], x[1]))]
    caps = []
    for f in _undigested_raw(C.pages)[0]:
        d = re.match(r"(\d{4}-\d{2}-\d{2})-", f.name)
        caps.append({"path": rel(f), "date": d.group(1) if d and is_valid_date(d.group(1))
                     else None, "digested": False})
    doc["captures"] = sorted(caps, key=lambda c: (c["date"] or "", c["path"]))
    if doc["entries"] and _handoff_offered(C, "process_inbox"):
        doc["actions"] = [_handoff_action("process", "Process the inbox", "P", "process_inbox", {})]
    return doc


def _inbox_text(doc: dict) -> str:
    rows = [f"{e['stamp'] or '—':16} {' '.join(e['text'].split())}" for e in doc["entries"]]
    return "\n".join(rows) or "(inbox empty)"


# -- one page: the working view ------------------------------------------------------------------

def _milestone_items(p: Page, C: _ReadCtx) -> dict | None:
    scan = _milestone_scan(p.body)
    if not scan:
        return None
    lines = _blank_generated(p.body).split("\n")
    items = []
    for e in scan:
        box = _MS_BOX.match(lines[e["line"] - 1])
        text = e["text"] or (box.group(2).strip() if box else "")
        items.append({
            "id": _milestone_id(rel(p.path), e["date"], e["text"]) if e["date"] else None,
            "date": e["date"], "text": text, "done": e["ticked"],
            "days_until": _days_until(e["date"])})
        items[-1]["actions"] = [] if e["ticked"] or not C.writable else _tick_actions(items[-1]["id"])
    return {"done": sum(1 for i in items if i["done"]), "total": len(items), "items": items}


def _facts(entry: dict, ms: dict | None) -> list:
    facts = []

    def add(key, value):
        facts.append({"key": key, "label": key, "value": value})
    if entry["next"]:
        add("next", entry["next"])
    if entry["due"]:
        add("due", f"{entry['due']} ({_days_phrase(entry['days_until'])})")
    if ms:
        add("milestones", f"{ms['done']} of {ms['total']} done")
    q = entry["quiet"]
    if q and q["over"]:
        add("quiet", f"{q['days']}d, " + (f"over the {q['threshold']}d threshold"
                                          if q["threshold"] is not None else "stalled"))
    a = entry["activity"]
    if a:
        add("activity", f"{a['date']} · {_ago_phrase(a['days'])} ({a['evidence']})")
    return facts


def _topic_entries(p: Page, writable: bool = False) -> list:
    date = _meeting_date(p)
    # the id is what `brain tick` takes: the meeting page's path in front, as a
    # milestone's id has, so a caller never builds one
    return [{"id": f"{rel(p.path)}#{t.id}", "text": t.text, "carried": t.carried,
             "state": "struck" if t.struck else "ticked" if t.ticked else "open",
             "actions": _tick_actions(f"{rel(p.path)}#{t.id}")
             if writable and not (t.struck or t.ticked) else []}
            for t in _topics_of(p.body, date or "")] if date else []


def _page_tasks(p: Page, C: _ReadCtx) -> dict:
    read = C.dstask
    doc = {"state": read.state, "detail": read.detail, "owe": [], "owed": [], "other": []}
    if read.state != "ok":
        return doc
    if has_tag(p, PERSON_TAG):
        tags = {str(p.fields.get("dstask_tag") or p.slug)}
        mine = [t for t in read.tasks if tags & {str(x) for x in (t.get("tags") or [])}]
    elif has_tag(p, SERIES_TAG):
        mine = _series_tasks(p, C)
    else:
        mine = [t for t in read.tasks if (t.get("project") or "") == p.slug]
    doc["owe"], doc["owed"], doc["other"] = _split_tasks(mine, C.cfg, _person_tags(C.pages))
    return doc


def _page_doc(ref: str) -> dict:
    doc, readable = _doc_head("brain.page")
    doc.update(page=None, blocks=[], chain=[], children=[], backlinks=[],
               milestones=None, topics=[], series=None, meetings=[],
               tasks={"state": "off", "detail": None, "owe": [], "owed": [], "other": []},
               evidence=None, facts=[], segments=[], actions=[], handoffs=[])
    if not readable:
        return doc
    C = _ReadCtx()
    path = resolve_page(ref)
    p = C.by_path(path)
    if p is None:
        if any(u.resolve() == path.resolve() for u in C.unreadable):
            doc["page"] = _unreadable_entry(path, C)
            return doc
        die(f"'{ref}' is not a page with frontmatter")
    entry = _page_entry(p, C)
    doc["page"] = entry
    is_series, is_person = has_tag(p, SERIES_TAG), has_tag(p, PERSON_TAG)
    up = C.index.parent_of(p)
    meeting_of = up if up is not None and has_tag(up, SERIES_TAG) and _meeting_date(p) else None
    doc["chain"] = [C.ref(a) for a in reversed(_ancestors(p, C.index))]
    doc["children"] = [{**C.ref(c), "kind": c.fields.get("kind"), "status": c.fields.get("status")}
                       for c in sorted(C.pages, key=lambda c: rel(c.path))
                       if c is not p and C.index.parent_of(c) is p and meeting_of is None
                       and not is_series]
    doc["backlinks"] = [_link_ref(b.path, C, b) for b in _backlink_pages(path)]
    doc["milestones"] = _milestone_items(p, C)
    doc["facts"] = _facts(entry, doc["milestones"])
    doc["tasks"] = _page_tasks(p, C)
    t = doc["tasks"]
    task_page = is_person or is_series or p.fields.get("kind") in WORK_KINDS
    listed = any(t[k] for k in ("owe", "owed", "other")) or (t["state"] == "unavailable"
                                                              and task_page)
    series_of = p if is_series else meeting_of
    if series_of is not None:
        st = _series_state(series_of, C.pages, C.cfg, C.index)
        doc["series"] = _series_entry(series_of, st, C)
    if is_series:
        doc["meetings"] = [{"date": d, "status": "held" if _is_held(m) else "planned",
                            "path": rel(m.path), "stem": m.slug}
                           for d, m in sorted(st["meetings"], key=lambda x: (x[0], rel(x[1].path)),
                                              reverse=True)]
    elif is_person:
        # A person's page links the meetings they are in: every meeting of every series that is
        # `with` them, newest first, and the series itself when there is exactly one (a 1:1).
        theirs = _series_of_person(p, C.pages, C.index)
        held_in = []
        for s in theirs:
            sst = _series_state(s, C.pages, C.cfg, C.index)
            held_in += sst["meetings"]
            if len(theirs) == 1:
                doc["series"] = _series_entry(s, sst, C)
        doc["meetings"] = [{"date": d, "status": "held" if _is_held(m) else "planned",
                            "path": rel(m.path), "stem": m.slug}
                           for d, m in sorted(held_in, key=lambda x: (x[0], rel(x[1].path)),
                                              reverse=True)]
    if meeting_of is not None:
        doc["topics"] = _topic_entries(p, C.writable)
    if has_tag(p, EVIDENCE_TAG):
        key = _subject_key(p, C.index)
        who = None if key == "me" else C.index.by_path.get(key[: -len(".md")])
        if key == "me" or who is not None:
            doc["evidence"] = _evidence_body(C, who, p)
    elif is_person and _evidence_page(C, rel(p.path)) is not None:
        doc["evidence"] = _evidence_body(C, p)
    doc["segments"] = _body_segments(p.body, C)
    if C.writable:
        doc["actions"] = _page_actions(rel(p.path), p.fields,
                                       rel(p.path) in _open_child_paths(C.pages, C.index),
                                       _valid_due(p))
    present = {"facts": doc["facts"], "chain": doc["chain"], "series": doc["series"],
               "meetings": doc["meetings"], "topics": doc["topics"], "children": doc["children"],
               "milestones": doc["milestones"], "tasks": listed,
               "evidence": doc["evidence"] and doc["evidence"]["lines"],
               "backlinks": doc["backlinks"], "segments": doc["segments"]}
    doc["blocks"] = [b for b in _PAGE_BLOCKS if present[b]]
    detected = C.detected
    wanted = ["update_page"] + (["summarise_meeting"] if meeting_of is not None else []) \
        + (["draft_review"] if has_tag(p, PERF_REVIEW_TAG) else [])
    # like every action: a locked or plain store offers none (a hand-off would only ask the session
    # to write what brain refuses to)
    doc["handoffs"] = [{"key": k, "label": _PAGE_HANDOFFS[k]} for k in wanted
                       if C.writable and k in _applicable_handoffs(detected)]
    return doc


def _page_text(doc: dict) -> str:
    if doc["page"] is None:
        return doc["store"]["remedy"] or ""
    out = [f"{doc['page']['title']} ({doc['page']['path']})"]
    out += [f"{f['label']}: {f['value']}" for f in doc["facts"]]
    out += [""] + ["".join(s["text"] for s in doc["segments"]).strip()]
    return "\n".join(out)


def _run_read(name: str, build, text, args) -> int:
    """Print a read model's document (or its text form); an internal error is
    exit 2 with nothing on stdout, as for `day` and `ui`."""
    try:
        doc = build()
        if args.json:
            import json  # noqa: PLC0415
            print(json.dumps(doc, indent=2))
        else:
            print(text(doc))
        return 0
    except Exception as e:  # noqa: BLE001 — the contract: exit 2, nothing on stdout
        print(f"brain {name}: internal error: {type(e).__name__}: {e}", file=sys.stderr)
        return 2


def cmd_pages(args) -> int:
    return _run_read("pages", lambda: _pages_doc(args.kind, args.tag, args.under),
                     _pages_text, args)


def cmd_page(args) -> int:
    return _run_read("page", lambda: _page_doc(args.ref), _page_text, args)


def cmd_inbox(args) -> int:
    return _run_read("inbox", _inbox_doc, _inbox_text, args)



# --------------------------------------------------------------------------
# store modules — a store's own views of its own pages (design v21 §5.1, §5.2)
#
# `modules/<name>.toml` selects pages like `brain q` and shows them as a
# calendar, a list, a table or a board; no code, no import, no write. Brain
# validates the file (`check` and the gate), sorts, dates and words every item,
# and the brain space only draws `brain.module/1`. The files are encrypted like
# every file of the store; a locked store has none to read.
# --------------------------------------------------------------------------

MODULES_DIR = "modules"
MODULE_NAME_RE = re.compile(r"[a-z0-9-]{1,40}")
MODULE_SCHEMA = 1
MODULE_VIEWS = ("calendar", "table", "list", "board")
_MODULE_KEYS = ("schema", "title", "view", "source", "fields", "range", "capture")
_MODULE_FILTERS = ("kind", "tag", "status", "attention", "under")
_MODULE_FIELD_KEYS = ("date", "title", "group", "columns", "sort")
MODULE_DATE_FIELDS = ("filename", "due", "created", "started", "finished")
MODULE_TITLE_FIELDS = ("title", "summary", "stem")
MODULE_GROUP_FIELDS = ("status", "attention", "kind")
# A table column is a page field (the registry's, or the store's `schema.extra_fields`) or
# one of these two derived columns.
MODULE_DERIVED_COLUMNS = ("stem", "activity")
MODULE_SORTS = ("date", "title", "due", "path")
_MODULE_RANGE_KEYS = ("before_days", "after_days")
MODULE_RANGE_DEFAULT = {"before_days": 14, "after_days": 60}
_MODULE_MONTH_RE = re.compile(r"(\d{4})-(0[1-9]|1[0-2])")
_MODULE_YEARS = (1900, 2999)
_MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August",
                "September", "October", "November", "December")
_MODULE_ATTENTIONS = (*ATTENTIONS, "none")


class _ModuleFile(NamedTuple):
    name: str
    relp: str
    text: str | None
    problem: str | None


def _near(word: str, options) -> str:
    near = difflib.get_close_matches(word, list(options), n=1, cutoff=0.6)
    return f" — did you mean '{near[0]}'?" if near else ""


def _toml_line(text: str, table: str, key: str | None = None) -> int:
    """The 1-based line of `key` in the TOML table `table` ('' = top level), or
    of the table's header when `key` is None; the table's header, else line 1,
    when the text has no such line. tomllib reports no positions for what it
    accepts, so a semantic error finds its line here."""
    cur, headers, inline = "", {}, {}
    full = f"{table}.{key}" if table and key else (key or table)
    for n, raw in enumerate(text.split("\n"), 1):
        s = raw.strip()
        im = re.match(r"([A-Za-z0-9_\-]+)\s*=\s*\{", s) if not cur else None
        if im:                           # `table = { key = ... }`: one line in TOML 1.0
            inline.setdefault(im.group(1), n)
            if key and im.group(1) == table:
                return n
        m = re.fullmatch(r"\[\s*([A-Za-z0-9_.\-\s]+?)\s*\]\s*(?:#.*)?", s)
        if m:
            cur = re.sub(r"\s+", "", m.group(1))
            headers.setdefault(cur, n)
            continue
        if key is None:
            continue
        rest = full[len(cur) + 1:] if cur and full.startswith(cur + ".") \
            else (full if not cur else None)
        if rest and re.match(re.escape(rest) + r"\s*=", s):
            return n
    return headers.get(full) or headers.get(table) or inline.get(full) or inline.get(table) or 1


def _module_template_errors(tpl: str, index) -> list:
    errs = []
    if "\n" in tpl or "\r" in tpl:
        errs.append("must be one line")
    if "{text}" not in tpl:
        errs.append("must contain {text}, where the captured text goes")
    if "{" in tpl.replace("{text}", "") or "}" in tpl.replace("{text}", ""):
        errs.append("{text} is the only placeholder: no other braces")
    for m in WIKILINK_RE.finditer(tpl):
        target = m.group(1).strip()
        if index is not None and index.resolve(target) is None:
            errs.append(f"[[{target}]] is not a page")
    return errs


def _module_parse(name: str, text: str, index, extra: frozenset = frozenset()) -> tuple:
    """(spec, errors) of one module file: `spec` the validated, normalised
    module (None with any error), `errors` strings `modules/<name>.toml:<line>:
    <what>`. `index` (a `_RefIndex`) resolves `under` and the template's links;
    None skips those two checks. `extra`: the store's `schema.extra_fields`, the
    page fields a table column may name besides the registry's."""
    relp = f"{MODULES_DIR}/{name}.toml"
    errs: list = []                      # (line, message)

    def err(table: str, key: str | None, msg: str) -> None:
        errs.append((_toml_line(text, table, key), msg))

    def shown() -> list:
        return [f"{relp}:{ln}: {msg}" for ln, msg in sorted(errs, key=lambda e: e[0])]

    try:
        tomllib = _import_tomllib()
    except ConfigUnavailable as e:
        return None, [f"{relp}: {e}"]
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        line, col, msg = _toml_error_position(text, e)
        return None, [f"{relp}:{line}:{col}: {msg}"]
    if not MODULE_NAME_RE.fullmatch(name):
        errs.append((1, "the file name must be 1 to 40 characters of a-z, 0-9 and -"))
    for k, v in data.items():
        if k not in _MODULE_KEYS:
            err("", k, f"{k}: unknown {'table' if isinstance(v, dict) else 'key'}"
                       + _near(k, _MODULE_KEYS))

    # -- schema, title, view
    sch = data.get("schema")
    if "schema" not in data:
        errs.append((1, f"schema: required — start the file with `schema = {MODULE_SCHEMA}`"))
    elif type(sch) is not int:
        err("", "schema", f"schema: expected integer, got {_toml_type(sch)}")
    elif sch != MODULE_SCHEMA:
        err("", "schema", f"schema: {sch} is not a schema this brain reads "
                          f"(schema = {MODULE_SCHEMA})")
    title = data.get("title", name.replace("-", " ").capitalize())
    if not isinstance(title, str) or not title.strip():
        err("", "title", f"title: expected a non-blank string, got {_toml_type(title)}")
        title = name
    view = data.get("view")
    views = ", ".join(MODULE_VIEWS)
    if "view" not in data:
        errs.append((1, f"view: required ({views})"))
    elif not isinstance(view, str):
        err("", "view", f"view: expected string, got {_toml_type(view)}")
    elif view not in MODULE_VIEWS:
        err("", "view", f'view: "{view}" is not a view type ({views})')

    # -- source.pages
    pages: dict = {}
    source = data.get("source")
    if source is not None and not isinstance(source, dict):
        err("", "source", f"source: expected a table, got {_toml_type(source)}")
        source = None
    for k in (source or {}):
        if k != "pages":
            err("source", k, f"source.{k}: unknown key (only pages)")
    raw = (source or {}).get("pages")
    if raw is None:
        errs.append((_toml_line(text, "source"),
                     'source.pages: required — the pages the module shows, e.g. '
                     'pages = { tag = "book" }'))
    elif not isinstance(raw, dict):
        err("source", "pages", f"source.pages: expected a table, got {_toml_type(raw)}")
    else:
        for k, v in raw.items():
            where = f"source.pages.{k}"
            if k not in _MODULE_FILTERS:
                err("source", "pages", f"{where}: unknown filter ({', '.join(_MODULE_FILTERS)})")
            elif k == "kind":
                if v in KINDS:
                    pages[k] = v
                else:
                    err("source", "pages", f'{where}: "{v}" is not a kind ({", ".join(KINDS)})')
            elif k == "tag":
                if isinstance(v, str) and re.fullmatch(_TAG_PAT, v):
                    pages[k] = v
                else:
                    err("source", "pages", f"{where}: expected a tag (letters, digits, _ . -)")
            elif k == "status":
                if not isinstance(v, list) or not v:
                    err("source", "pages", f"{where}: expected a non-empty array of statuses")
                elif (bad := next((x for x in v if x not in STATUSES), None)) is not None:
                    err("source", "pages", f'{where}: "{bad}" is not a status '
                                           f'({", ".join(STATUSES)})')
                else:
                    pages[k] = list(v)
            elif k == "attention":
                if v in _MODULE_ATTENTIONS:
                    pages[k] = v
                else:
                    err("source", "pages", f'{where}: "{v}" is not one of '
                                           f'{", ".join(_MODULE_ATTENTIONS)}')
            elif k == "under":
                if not isinstance(v, str) or not v.strip():
                    err("source", "pages", f"{where}: expected a page ref")
                elif index is not None and index.resolve(v) is None:
                    err("source", "pages", f'{where}: "{v}" is not a page')
                else:
                    pages[k] = v

    # -- fields
    fields = data.get("fields", {})
    if not isinstance(fields, dict):
        err("", "fields", f"fields: expected a table, got {_toml_type(fields)}")
        fields = {}
    for k in fields:
        if k not in _MODULE_FIELD_KEYS:
            err("fields", k, f"fields.{k}: unknown key{_near(k, _MODULE_FIELD_KEYS)}")

    def choice(key, allowed, default=None):
        if key not in fields:
            return default
        v = fields[key]
        if isinstance(v, str) and v in allowed:
            return v
        err("fields", key, f'fields.{key}: "{v}" is not one of {", ".join(allowed)}'
            if isinstance(v, str) else f"fields.{key}: expected string, got {_toml_type(v)}")
        return default
    date = choice("date", MODULE_DATE_FIELDS)
    title_field = choice("title", MODULE_TITLE_FIELDS, "title")
    group = choice("group", MODULE_GROUP_FIELDS)
    sort = choice("sort", MODULE_SORTS)
    columns: list = []
    if "columns" in fields:
        cols = fields["columns"]
        if not isinstance(cols, list) or not cols:
            err("fields", "columns", "fields.columns: expected a non-empty array of columns")
        else:
            bad = next((c for c in cols if not isinstance(c, str) or not (
                c in FIELDS_BY_NAME or c in extra or c in MODULE_DERIVED_COLUMNS)), None)
            if bad is not None:
                err("fields", "columns", f'fields.columns: "{bad}" is not a column: use a page '
                                         f'field, an entry of schema.extra_fields in '
                                         f'{BRAIN_TOML}, or {" or ".join(MODULE_DERIVED_COLUMNS)}')
            elif len(set(cols)) != len(cols):
                err("fields", "columns", "fields.columns: a column is listed twice")
            else:
                columns = list(cols)
    if isinstance(view, str) and view in MODULE_VIEWS:
        needs = {"calendar": ("date", date, "a calendar needs a date field"),
                 "board": ("group", group, "a board needs a group field"),
                 "table": ("columns", columns, "a table needs columns")}.get(view)
        if needs and not needs[1] and needs[0] not in fields:
            errs.append((_toml_line(text, "fields", needs[0]) if "fields" in data
                         else _toml_line(text, "", "view"), f"fields.{needs[0]}: {needs[2]}"))
    if sort == "date" and date is None:
        err("fields", "sort", 'fields.sort: "date" sorts by fields.date, which is not set')

    # -- range
    rng = data.get("range", {})
    window = dict(MODULE_RANGE_DEFAULT)
    if not isinstance(rng, dict):
        err("", "range", f"range: expected a table, got {_toml_type(rng)}")
        rng = {}
    for k, v in rng.items():
        if k not in _MODULE_RANGE_KEYS:
            err("range", k, f"range.{k}: unknown key{_near(k, _MODULE_RANGE_KEYS)}")
        elif type(v) is not int or not 0 <= v <= 3660:
            err("range", k, f"range.{k}: expected a whole number of days from 0 to 3660")
        else:
            window[k] = v

    # -- capture
    cap = data.get("capture", {})
    template = None
    if not isinstance(cap, dict):
        err("", "capture", f"capture: expected a table, got {_toml_type(cap)}")
        cap = {}
    for k, v in cap.items():
        if k != "template":
            err("capture", k, f"capture.{k}: unknown key (only template)")
        elif not isinstance(v, str):
            err("capture", k, f"capture.template: expected string, got {_toml_type(v)}")
        else:
            problems = _module_template_errors(v, index)
            for why in problems:
                err("capture", k, f"capture.template: {why}")
            template = None if problems else v

    if errs:
        return None, shown()
    return {"name": name, "title": title, "view": view, "pages": pages, "date": date,
            "title_field": title_field, "group": group, "columns": columns,
            "sort": sort or ("date" if date else "title"), "window": window,
            "has_range": "range" in data, "template": template}, []


def _module_files(source: str = "worktree") -> list:
    """The store's `modules/*.toml`, by name: from the working tree (a file that
    cannot be read comes with its `problem`) or from the git index (what a
    commit records; any failure raises StagedTreeError)."""
    store = brain_dir()
    out = []
    if source == "worktree":
        d = store / MODULES_DIR
        if not d.is_dir():
            return []
        for f in sorted(d.iterdir(), key=lambda x: x.name):
            if f.suffix != ".toml" or not f.is_file():
                continue
            relp, problem, text = f"{MODULES_DIR}/{f.name}", None, None
            try:
                text = _read_store(f)
            except StoreLocked:
                problem = "still ciphertext — run `brain encrypt --unlock`"
            except UnicodeDecodeError:
                problem = "is not UTF-8 text"
            except OSError as e:
                problem = f"cannot be read: {e.strerror or e}"
            out.append(_ModuleFile(f.stem, relp, text, problem))
        return out
    r = _git_store("ls-files", "--cached", "-z", "--", MODULES_DIR)
    if r.state != "ok":
        raise StagedTreeError(_git_failure("ls-files", r))
    relps = sorted(x for x in _nul_names(r.stdout) if re.fullmatch(r"modules/[^/]+\.toml", x))
    texts = _staged_texts(relps)
    return [_ModuleFile(Path(x).stem, x, texts[x], None if texts[x] is not None
                        else "is not in the index") for x in relps]


def _module_states(files: list, index, extra: frozenset | None = None) -> list:
    """[(file, spec | None, errors)] for each module file. `extra`: the store's
    `schema.extra_fields` (None: read from the working tree, as writers do)."""
    if extra is None:
        extra = _extra_fields()
    out = []
    for mf in files:
        if mf.problem:
            out.append((mf, None, [f"{mf.relp}: {mf.problem}"]))
        else:
            spec, errs = _module_parse(mf.name, mf.text, index, extra)
            out.append((mf, spec, errs))
    return out


def _module_findings(source: str, pages: list, cfg: Config) -> list:
    """What `check` and the gate say about modules: every module file's errors,
    and a `[ui]` list naming a module the store has no file for."""
    files = _module_files(source)
    errs = []
    for _mf, _spec, e in _module_states(files, _RefIndex([p for p in pages if p.has_fm]),
                                        frozenset(cfg["schema.extra_fields"])):
        errs += e
    names = {mf.name for mf in files}
    for key in ("ui.order", "ui.show", "ui.hide"):
        for item in cfg[key]:
            if MODULE_VIEW_RE.fullmatch(item) and item[len("module:"):] not in names:
                name = item[len("module:"):]
                errs.append(f'{BRAIN_TOML}: {key}: "{item}" names no module — '
                            f"{MODULES_DIR}/{name}.toml does not exist")
    return errs


def _module_view_entry(name: str, spec: dict) -> dict:
    return {"id": f"module:{name}", "kind": "module", "name": name, "mod": None,
            "title": spec["title"], "tab_name": name, "props": {"view": f"module:{name}"},
            "command": ["module", name, "--json"], "reason": "module",
            "refresh": {"interval_s": None}}


def _module_refusal(message: str, relp: str) -> dict:
    return {"code": "invalid", "message": message,
            "remedy": f"fix {relp}, then `brain check`"}


# -- what a module shows ---------------------------------------------------------

def _module_date(p: Page, field: str) -> str | None:
    if field == "filename":
        m = re.match(r"\d{4}-\d{2}-\d{2}", p.path.stem)
        return m.group(0) if m and is_valid_date(m.group(0)) else None
    v = p.fields.get(field)
    return str(v) if v and is_valid_date(str(v)) else None


def _module_title(p: Page, field: str) -> str:
    f = p.fields
    if field == "stem":
        return p.slug
    if field == "summary":
        return str(f.get("summary") or f.get("title") or p.slug)
    return str(f.get("title") or p.slug)


def _module_select(spec: dict, C: _ReadCtx) -> list:
    """The pages the module's filters pick, as `brain q` would."""
    want = spec["pages"]
    chosen = C.pages
    if "under" in want:
        root = C.index.resolve(want["under"])
        keep = {p.path for p in _descendants(root, C.pages)} if root is not None else set()
        chosen = [p for p in chosen if p.path in keep]
    out = []
    for p in chosen:
        f = p.fields
        if "kind" in want and f.get("kind") != want["kind"]:
            continue
        if "tag" in want and want["tag"] not in (f.get("tags") or []):
            continue
        if "status" in want and f.get("status") not in want["status"]:
            continue
        if "attention" in want and (f.get("attention") or "none") != want["attention"]:
            continue
        out.append(p)
    return out


def _module_cell(p: Page, col: str, C: _ReadCtx) -> str:
    """One table cell, worded: a date as written, a list joined, nothing as ''."""
    f = p.fields
    if col == "title":
        return str(f.get("title") or p.slug)
    if col == "stem":
        return p.slug
    if col == "tags":
        return ", ".join(str(t) for t in (f.get("tags") or []))
    if col == "activity":
        eff = _effective_activity(p, C.activity, C.pages)
        if eff is None:
            return ""
        days = (C.as_of - datetime.date.fromisoformat(eff[0])).days
        return f"{eff[0]} · {_ago_phrase(days)}"
    if col in ("due", "created", "started", "finished", "updated", "verified"):
        return _module_date(p, col) or ""
    return _cell_text(f.get(col), C)


def _cell_text(v, C: _ReadCtx) -> str:
    """A page field's value as a cell: a list joined with commas, a `[[ref]]` as
    its target's title (the link's own text when it resolves to no page), a date
    or anything else as written, nothing as ''."""
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        return ", ".join(t for t in (_cell_text(x, C) for x in v) if t)
    text = str(v)
    m = WIKILINK_RE.fullmatch(text.strip())
    if m:
        hit = C.index.resolve(m.group(1).strip())
        return str(hit.fields.get("title") or hit.slug) if hit is not None else m.group(1).strip()
    return text


def _module_sort_key(spec: dict, item: dict, p: Page):
    title = item["title"].casefold()
    path = item["id"]
    if spec["sort"] == "date":
        return (item["date"] is None, item["date"] or "", title, path)
    if spec["sort"] == "due":
        due = _valid_due(p)
        return (due is None, due or "", title, path)
    if spec["sort"] == "path":
        return (path,)
    return (title, path)


_GROUP_ORDER = {"status": STATUSES, "attention": [*ATTENTIONS, "none"], "kind": KINDS}


def _month_arg(month: str) -> tuple:
    m = _MODULE_MONTH_RE.fullmatch(month or "")
    if not m or not _MODULE_YEARS[0] <= int(m.group(1)) <= _MODULE_YEARS[1]:
        die(f"'{month}' is not a month: use YYYY-MM, from {_MODULE_YEARS[0]}-01 to "
            f"{_MODULE_YEARS[1]}-12")
    return int(m.group(1)), int(m.group(2))


def _month_shift(y: int, m: int, delta: int) -> tuple:
    n = y * 12 + (m - 1) + delta
    return n // 12, n % 12 + 1


def _module_nav(name: str, y: int, m: int) -> list:
    out = []
    for key, mnemonic, delta in (("prev", "[", -1), ("next", "]", 1)):
        ny, nm = _month_shift(y, m, delta)
        if _MODULE_YEARS[0] <= ny <= _MODULE_YEARS[1]:
            out.append({"key": key, "label": _MONTH_NAMES[nm - 1], "mnemonic": mnemonic,
                        "argv": ["module", name, "--month", f"{ny:04d}-{nm:02d}", "--json"]})
    out.append({"key": "this", "label": "This month", "mnemonic": ".",
                "argv": ["module", name, "--json"]})
    return out


def _module_cells(y: int, m: int) -> list:
    import calendar  # noqa: PLC0415 — only a calendar module pays for it
    first = datetime.date(y, m, 1)
    last = datetime.date(y, m, calendar.monthrange(y, m)[1])
    start = first - datetime.timedelta(days=first.weekday())
    end = last + datetime.timedelta(days=6 - last.weekday())
    now = _today()
    return [{"date": d.isoformat(), "in_month": d.month == m, "today": d == now}
            for d in (start + datetime.timedelta(days=i) for i in range((end - start).days + 1))]


def _module_doc(name: str, month: str | None) -> dict:
    """`brain.module/1`: one module's view of the store, items already selected,
    sorted, dated and worded."""
    doc, readable = _doc_head("brain.module")
    doc.update(name=name, title=None, view=None, range={"from": None, "to": None, "month": None},
               nav=[], cells=[], columns=[], groups=[], items=[], capture=None, source=None,
               actions=[], errors=[])
    if not readable:
        return doc
    mf = next((m for m in _module_files() if m.name == name), None)
    if mf is None:
        die(f"no module '{name}': {MODULES_DIR}/{name}.toml does not exist "
            f"(`brain module --list` shows the store's modules)")
    C = _ReadCtx()
    (_, spec, errs), = _module_states([mf], C.index)
    if spec is None:
        doc["errors"] = [_module_refusal(e, mf.relp) for e in errs]
        return doc
    doc.update(title=spec["title"], view=spec["view"], source={"pages": dict(spec["pages"])},
               capture={"template": spec["template"]} if spec["template"] else None)
    if month is not None and spec["view"] != "calendar":
        die(f"module '{name}' is a {spec['view']}: --month applies to a calendar")
    items = []
    for p in _module_select(spec, C):
        date = _module_date(p, spec["date"]) if spec["date"] else None
        item = {"id": rel(p.path), "date": date, "title": _module_title(p, spec["title_field"]),
                "days_until": _days_until(date), "group": None, "fields": {},
                "page": C.ref(p), "actions": []}
        if spec["view"] == "board":
            item["group"] = p.fields.get(spec["group"]) or "none"
        if spec["view"] == "table":
            item["fields"] = {c: _module_cell(p, c, C) for c in spec["columns"]}
        if C.writable:
            kids = C.lazy("open_children", lambda: _open_child_paths(C.pages, C.index))
            item["actions"] = _page_actions(item["id"], p.fields, item["id"] in kids,
                                            _valid_due(p))
        items.append((_module_sort_key(spec, item, p), item))
    items = [it for _, it in sorted(items, key=lambda x: x[0])]
    view = spec["view"]
    if view == "calendar":
        y, m = _month_arg(month) if month else (_today().year, _today().month)
        cells = _module_cells(y, m)
        first = f"{y:04d}-{m:02d}-01"
        last = next(c["date"] for c in reversed(cells) if c["in_month"])
        doc.update(range={"from": first, "to": last, "month": f"{y:04d}-{m:02d}"},
                   nav=_module_nav(name, y, m), cells=cells)
        items = [i for i in items if i["date"] and first <= i["date"] <= last]
    elif view == "list" and spec["date"]:
        now = _today()
        lo = (now - datetime.timedelta(days=spec["window"]["before_days"])).isoformat()
        hi = (now + datetime.timedelta(days=spec["window"]["after_days"])).isoformat()
        doc["range"] = {"from": lo, "to": hi, "month": None}
        items = [i for i in items if i["date"] and lo <= i["date"] <= hi]
    elif view == "table":
        doc["columns"] = [{"key": c, "label": c.capitalize()} for c in spec["columns"]]
    elif view == "board":
        have = {i["group"] for i in items}
        order = _GROUP_ORDER[spec["group"]]
        doc["groups"] = [{"key": g, "label": g.capitalize()} for g in order if g in have] \
            + [{"key": g, "label": g.capitalize()} for g in sorted(have - set(order))]
    doc["items"] = items
    return doc


def _modules_doc() -> dict:
    doc, readable = _doc_head("brain.modules")
    doc["modules"] = []
    if not readable:
        return doc
    pages = [p for p in _pages_at("worktree") if p.has_fm]
    for mf, spec, errs in _module_states(_module_files(), _RefIndex(pages)):
        doc["modules"].append({
            "name": mf.name, "title": spec["title"] if spec else None,
            "view": spec["view"] if spec else None,
            "errors": [_module_refusal(e, mf.relp) for e in errs]})
    return doc


def _modules_text(doc: dict) -> str:
    if doc["store"]["state"] not in ("unlocked", "plain"):
        return doc["store"]["remedy"] or ""
    rows = []
    for m in doc["modules"]:
        rows.append(f"{m['name']:24} {m['view'] or '?':9} {m['title'] or ''}".rstrip())
        rows += [f"  error: {e['message']}" for e in m["errors"]]
    return "\n".join(rows) or "(no modules: add modules/<name>.toml)"


def _module_text(doc: dict) -> str:
    if doc["title"] is None and not doc["errors"]:
        return doc["store"]["remedy"] or ""
    if doc["errors"]:
        return "\n".join(f"error: {e['message']}" for e in doc["errors"])
    out = [f"{doc['title']} ({doc['view']}"
           + (f", {doc['range']['month']}" if doc["range"]["month"] else "") + ")"]
    items = doc["items"]
    if doc["view"] == "table":
        cols = [c["key"] for c in doc["columns"]]
        out.append("  ".join(cols))
        out += ["  ".join(i["fields"][c] for c in cols) for i in items]
    elif doc["view"] == "board":
        for g in doc["groups"]:
            out.append(f"{g['label']}")
            out += [f"  {i['title']}" for i in items if i["group"] == g["key"]]
    else:
        out += [f"{i['date'] or '':10}  {i['title']}"
                + (f"  ({_days_phrase(i['days_until'])})" if i["days_until"] is not None else "")
                for i in items]
    if not items:
        out.append("(nothing)")
    return "\n".join(out)


def cmd_module(args) -> int:
    if args.list or not args.name:
        if args.name or args.month:
            die("--list takes no module name and no --month")
        return _run_read("module", _modules_doc, _modules_text, args)
    try:
        doc = _module_doc(args.name, args.month)
    except Exception as e:  # noqa: BLE001 — the contract: exit 2, nothing on stdout
        print(f"brain module: internal error: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    if args.json:
        import json  # noqa: PLC0415
        print(json.dumps(doc, indent=2))
        return 0
    print(_module_text(doc))
    # a module that does not validate is a failed read in its text form
    return 1 if doc["errors"] else 0


def _module_capture_text(name: str, body: str) -> str:
    """`body` (a captured, whitespace-collapsed text) through the module's
    `[capture] template`. A refusal (as `die` with a code) when the module is
    missing, does not validate or has no template."""
    mf = next((m for m in _module_files() if m.name == name), None)
    if mf is None:
        die(f"no module '{name}': {MODULES_DIR}/{name}.toml does not exist",
            refusal="not_found")
    pages = [p for p in _pages_at("worktree") if p.has_fm]
    (_, spec, errs), = _module_states([mf], _RefIndex(pages))
    if spec is None:
        die(f"module '{name}' does not validate: {errs[0]}", refusal="invalid")
    if not spec["template"]:
        die(f"module '{name}' has no [capture] template: add one to {mf.relp}",
            refusal="invalid")
    return spec["template"].replace("{text}", body)



# --------------------------------------------------------------------------
# config — what every threshold is, and why
# --------------------------------------------------------------------------

def _config_json_value(v):
    return v.isoformat() if isinstance(v, datetime.date) else v


def _config_page(args, cfg: Config) -> int:
    """The resolution chain of every per-page setting for one page: each layer
    that could set it, and which one wins."""
    path = resolve_page(args.page)
    pages = [pg for pg in _pages_at("worktree") if pg.has_fm]
    page = next((pg for pg in pages if pg.path.resolve() == path.resolve()), None)
    if page is None:
        die(f"{rel(path)} is not a page with frontmatter")
    index = _RefIndex(pages)
    f = page.fields
    names = []
    if f.get("kind") in WORK_KINDS:
        names += ["quiet_days", "lead_days"]
    elif f.get("due"):
        names.append("lead_days")
    tags = f.get("tags") or []
    if PERSON_TAG in tags:
        names += ["owed_alert_days", "review_cycle", "review_anchor"]
    if SERIES_TAG in tags:
        names.append("grace_days")
    resolved = {n: _resolve_field(page, n, cfg, index) for n in names}
    dates = {d: f[d] for d in ("created", "updated", "verified", "due") if f.get(d)}
    act = _activity(pages, cfg, _today(), budget=None)
    eff = _effective_activity(page, act, pages)
    activity = {"date": eff[0] if eff else None, "evidence": eff[1] if eff else None,
                "clock": act.state, "detail": act.detail}
    if args.json:
        import json  # noqa: PLC0415 — only the JSON paths pay the import
        print(json.dumps({
            "page": rel(page.path), "kind": f.get("kind"), "status": f.get("status"),
            "attention": f.get("attention"), "dates": dates, "activity": activity,
            "settings": {n: {"value": _config_json_value(r.value), "source": r.source,
                             "chain": [{"layer": lb, "value": v, "applies": hit}
                                       for lb, v, hit in r.chain]}
                         for n, r in resolved.items()},
        }, indent=2))
        return 0
    out = [f"{'page':<16} {rel(page.path)}"]
    for k in ("kind", "status", "attention"):
        if f.get(k):
            out.append(f"{k:<16} {f[k]}")
    out += [f"{d:<16} {v}" for d, v in dates.items()]
    shown = activity["date"] or "none"
    why = activity["evidence"] or "no date"
    if act.state != "ok":
        why += f" (clock {act.state}: {act.detail})"
    out.append(f"{'activity':<16} {shown:<12} {why}")
    for n, r in resolved.items():
        shown = "never" if r.never else _fmt_value(r.value)
        out.append(f"{n:<16} {shown:<12} {r.source}")
        out += [f"    {lb} = {v}" + ("   ← applies" if hit else "") for lb, v, hit in r.chain]
    if PERSON_TAG in tags or SERIES_TAG in tags:
        own = f.get("dstask_tag")
        out.append(f"{'dstask_tag':<16} {own or page.slug:<12} "
                   f"{'page' if own else 'filename stem'}")
    print("\n".join(out))
    return 0


def _all_pages_parsed(with_fm_only: bool = True) -> list:
    out = []
    for path in all_pages():
        try:
            pg = parse_page(path)
        except (OSError, UnicodeDecodeError):
            continue
        if pg.has_fm or not with_fm_only:
            out.append(pg)
    return out


def _warm() -> Activity:
    """The full build: every page, no time budget; writes the cache."""
    return _activity(_all_pages_parsed(False), _config_or_defaults(), _today(), budget=None)


def cmd_activity(args) -> int:
    """The activity clock by hand: `--warm` builds the cache (what the
    post-commit hook runs in the background), `--json` and the default print
    each page's activity date and its evidence."""
    if args.warm:
        act = _warm()
        if act.state != "ok":
            print(f"brain activity: clock {act.state}: {act.detail}", file=sys.stderr)
            return 1
        print(f"activity: {len(act.dates)} page(s) dated")
        return 0
    pages = _all_pages_parsed(False)
    act = _activity(pages, _config_or_defaults(), _today(), budget=None)
    if args.json:
        import json  # noqa: PLC0415
        print(json.dumps({
            "clock": {"state": act.state, "kind": "activity", "detail": act.detail},
            "pages": {r: {"date": d, "evidence": e} for r, (d, e) in sorted(act.dates.items())},
        }, indent=2))
        return 0
    if act.state != "ok":
        print(f"clock {act.state}: {act.detail}", file=sys.stderr)
    for r, (d, e) in sorted(act.dates.items()):
        print(f"{d}  {r}  ({e})")
    return 0


def cmd_config(args) -> int:
    if args.defaults:
        sys.stdout.write(_scaffold_text())
        return 0
    try:
        cfg = _load_config()
    except ConfigUnavailable as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except StagedTreeError as e:
        print(f"error: cannot read the staged tree: {e}", file=sys.stderr)
        return 1
    problems = cfg.errors + cfg.local_errors
    if args.check:
        for w in cfg.warnings + cfg.notes:
            print(f"warning: {w}", file=sys.stderr)
        for e in problems:
            print(f"error: {e}", file=sys.stderr)
        if problems:
            print(f"brain config: {len(problems)} error(s)", file=sys.stderr)
            return 1
        print("config ok")
        return 0
    for w in cfg.warnings + cfg.notes:
        print(f"warning: {w}", file=sys.stderr)
    for e in problems:
        print(f"error: {e} (that file is ignored)", file=sys.stderr)
    if args.page:
        return _config_page(args, cfg)
    rows = [(ck.key, _fmt_value(cfg[ck.key]), cfg.source(ck.key)) for ck in ALL_CONFIG_KEYS]
    builtin = _builtin_rules()
    if args.json:
        import json  # noqa: PLC0415
        print(json.dumps({
            "keys": [{"key": ck.key, "value": _config_json_value(cfg[ck.key]),
                      "source": cfg.source(ck.key), "default": _config_json_value(ck.default),
                      "overridable_by": ck.overridable_by, "doc": ck.doc}
                     for ck in ALL_CONFIG_KEYS],
            "builtin": [{"name": n, "value": v} for n, v in builtin],
            "errors": problems,
        }, indent=2))
        return 1 if problems else 0
    w1 = max(len(r[0]) for r in rows + [(n, v, "") for n, v in builtin])
    w2 = max(len(r[1]) for r in rows + [(n, v, "") for n, v in builtin])
    out = [f"{k:<{w1}}  {v:<{w2}}  {src}" for k, v, src in rows]
    out += [f"{n:<{w1}}  {v:<{w2}}  built-in (not configurable)" for n, v in builtin]
    print("\n".join(out))
    return 1 if problems else 0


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
    return {"index.md", MEETINGS_MOC} | {m for m, _ in DIRECTORIES}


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
    """Stage `text` at `relp` without touching the working file. The blob is
    hashed with `--path`, so the clean filter encrypts it as `git add` would;
    a blob that does not come out as ciphertext is never staged."""
    sha = _git_store("hash-object", "-w", "--stdin", f"--path={relp}", input_text=text,
                     check=True).stdout.strip()
    if not _is_plaintext_path(relp) and _crypt_state(hooks=False).state != "off":
        head = _raw_blobs([(sha, relp)])[sha][:len(CRYPT_HEADER)]
        if head != CRYPT_HEADER:
            die(f"{relp}: the clean filter did not encrypt it — refusing to stage plaintext "
                f"(brain encrypt --status)")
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
                   "raw", "log-archive", "modules")
STORE_BUCKET = "store"
MSG_PART = "{bucket}: {n} file{s}"
MSG_PART_SEP = "; "
MSG_LOG_SUFFIX = ", log"
MSG_LOG_ONLY = "log"
MSG_STAMP = "brain sync: stamp v{version}"
MSG_REFRESH = "brain sync: mechanical refresh (v{old} → v{new})"
MSG_ROTATE = "brain rotate-log: {n} entries"


def msg_stamp(version: int) -> str:
    return MSG_STAMP.format(version=version)


def msg_refresh(old: int | None, new: int) -> str:
    return MSG_REFRESH.format(old="?" if old is None else old, new=new)


def msg_rotate_log(n: int) -> str:
    return MSG_ROTATE.format(n=n)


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
        _fmt_regex(MSG_ROTATE, n=num),
    ]
    trailer = rf"(?:\n\n{re.escape(MECHANICAL_TRAILER)})?\n*"
    return [re.compile(core + trailer) for core in cores]


# Full-match patterns of every message the CLI writes (each optionally followed
# by the Brain-Mechanical trailer). A message that full-matches names nothing
# of the store's content, and only such a message is committed (G6) or pushed
# (P1). Append-only from the v20 release on: history keeps every older form.
GENERATED_MESSAGES = _generated_message_regexes()


def is_generated_message(text: str) -> bool:
    return any(rx.fullmatch(text) for rx in GENERATED_MESSAGES)


# The forms that are mechanical by nature (they carry the trailer however they
# are committed): sync's, and rotate-log's.
_MECHANICAL_FORMS = [re.compile(_fmt_regex(MSG_STAMP, version=r"\d+") + r"\n*"),
                     re.compile(_fmt_regex(MSG_REFRESH, old=r"\d+|\?", new=r"\d+") + r"\n*"),
                     re.compile(_fmt_regex(MSG_ROTATE, n=r"\d+") + r"\n*")]


def is_mechanical_message(text: str) -> bool:
    return any(rx.fullmatch(text.strip()) for rx in _MECHANICAL_FORMS)


def _covered(staged: str, paths: list) -> bool:
    """True when a staged path is one of `paths` or lies under a directory path."""
    return any(staged == p or staged.startswith(p + "/") for p in paths)


def cmd_commit(args) -> int:
    _refuse_test_clock()
    store = brain_dir()
    if not (store / ".git").exists():
        die(f"{store} is not a git repository")
    # G6 before anything is staged: only a generated message is committed.
    if args.message is not None and not _g6_ok(args.message):
        die(G6_MESSAGE)
    if args.paths_from_stdin and args.paths:
        die("pass the paths as arguments OR on stdin (--paths-from-stdin), not both")
    _require_hooks()
    # The store may be newer than this CLI (another machine already synced):
    # an old CLI does not know its rules, so it must not commit to it. HEAD,
    # the staged stamp and the working one all count: removing one copy must
    # not hide the others.
    skew = _skew_error(_visible_store_version())
    if skew:
        die(skew)
    raw_paths = args.paths
    if args.paths_from_stdin:
        # NUL-separated (`git ls-files -z … | brain commit --paths-from-stdin`):
        # names with spaces stay whole, and however many there are, one commit.
        raw_paths = [x for x in sys.stdin.read().split("\0") if x]
        if not raw_paths:
            die("no paths on stdin")
    paths = sorted(dict.fromkeys(_store_relpath(x) for x in raw_paths))
    if "log.md" in paths and args.log:
        die("pass log.md OR --log, not both")
    # Classify before touching the index: a typo must not leave a half-staged commit.
    todo = _stageable(paths)
    staged = _nul_names(_git_store("diff", "--cached", "--name-only", "-z").stdout)
    foreign = [f for f in staged if not _covered(f, paths) and f not in _generated_files()]
    if foreign:
        die("other changes are already staged — most likely another session's, so they "
            "are not yours to commit:\n  " + "\n  ".join(foreign) + "\nLeave them alone; "
            "tell the user, and commit once that session has committed (or with their go-ahead).")
    _git_add(todo)
    if args.log:
        entry = f"- {today()} — {args.log}"
        wt = store / "log.md"
        wt.write_text(_log_insert(_read_store(wt) if wt.exists() else None, entry),
                      encoding="utf-8")
        try:
            cur = _staged_text("log.md")
        except StagedTreeError as e:
            die(f"cannot read the staged log.md: {e}")
        _stage_text("log.md", _log_insert(cur, entry))
    # --no-textconv: whether anything is staged is a question about blobs. With
    # the textconv, git compares decrypted text, and a textconv that drops or
    # mangles a file (git-crypt 0.8.0 printed nothing for a file shorter than
    # its header) would hide a real change; it also decrypts every staged file
    # twice to answer a yes-or-no question.
    if _git_store("diff", "--cached", "--quiet", "--no-textconv").returncode == 0:
        die("nothing to commit — none of the given paths changed")
    message = args.message
    if message and is_mechanical_message(message) and MECHANICAL_TRAILER not in message:
        # `brain rotate-log` prints a `brain commit -m "brain rotate-log: …"`:
        # a mechanical commit, which the activity clock must skip.
        message = mechanical(message.strip())
    if not message:
        names = _nul_names(_git_store("diff", "--cached", "--name-only", "--no-renames", "-z")
                           .stdout)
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
    then neither appear in this commit's catalog nor trip its link gate. The
    staged tree is read in memory (`_staged_texts`, decrypted): nothing is
    written under .git but the encrypted blobs `_stage_text` stages."""
    store = brain_dir()
    relps = _tracked_files()
    gen = sorted(_generated_files())
    texts = _staged_texts([*relps, *gen])
    pages_by_bucket: dict = {b: [] for b in REQUIRED_BUCKETS + OPTIONAL_BUCKETS}
    for relp in relps:
        if texts[relp] is not None:
            pages_by_bucket.setdefault(relp.split("/", 1)[0], []).append(
                parse_page(store / relp, texts[relp]))
    universe = _staged_universe()
    if universe is None:
        raise StagedTreeError("git ls-files failed")
    seen: dict = {}
    for relp in universe:
        stem = Path(relp).stem
        seen[stem] = seen.get(stem, 0) + 1
    dup = frozenset(st for st, n in seen.items() if n > 1)
    new_index, _missing, rendered = _reindex_render(
        pages_by_bucket, texts.get("index.md"), {m: texts.get(m) for m in gen}, dup)
    out = {"index.md": new_index}
    out.update({rel(path): new for path, new, _old in rendered})
    for relp, new in sorted(out.items()):
        staged_text = texts.get(relp)
        if staged_text == new:
            continue
        _stage_text(relp, new)
        wt = store / relp
        wt_text = _read_store(wt) if wt.exists() else None
        if wt_text == staged_text:
            wt.write_text(new, encoding="utf-8")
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
    # Under BRAIN_TEST=1 only: the test fixture's launcher, which runs this
    # file's code compiled once per run rather than compiling it again in
    # every hook and background warm. The same code, file and argv.
    launcher = os.environ.get("BRAIN_TEST_SELF") if os.environ.get("BRAIN_TEST") == "1" else None
    if launcher:
        return shlex.split(launcher)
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
    """The store's hooks directory: `.git/hooks`, or in a linked worktree (whose
    `.git` is a file) the common git directory's, which every worktree shares."""
    git = brain_dir().resolve() / ".git"
    if git.is_dir() or not git.exists():
        return git / "hooks"
    r = _git_store("rev-parse", "--git-common-dir")
    common = Path(r.stdout.strip()) if r.state == "ok" and r.stdout.strip() else git
    if not common.is_absolute():
        common = brain_dir().resolve() / common
    return common.resolve() / "hooks"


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
    # verdict: the check below still judges the tree. Only an unlocked store is
    # regenerated (G1 refuses the rest; a locked one cannot encrypt).
    if _crypt_state(hooks=False).state in ("unlocked", "off"):
        try:
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                _reindex_staged()
        except (Exception, SystemExit):
            pass
    return cmd_check(argparse.Namespace(staged=True, paths=[], strict=False))


def _hook_commit_msg(rest: list) -> int:
    """G6 on the message git is about to record (`rest[0]` is its file)."""
    if not rest:
        print("error: the commit-msg hook needs the message file", file=sys.stderr)
        return 1
    return _check_commit_msg(rest[0])


def _hook_pre_push(rest: list) -> int:
    """P1 on what git is about to push (`rest` = remote name and URL; the refs
    come on stdin)."""
    refusals = _pre_push(rest[0] if rest else "origin", sys.stdin.read().splitlines())
    for line in refusals:
        print(line, file=sys.stderr)
    return 1 if refusals else 0


def _hook_post_commit(rest: list) -> int:
    """Back the store up to its remote after a commit, so a commit is also a
    backup and a multi-machine sync. If the remote has moved (another machine
    pushed first) it reconciles: rebase our commits on top, push again. Rebasing
    needs a clean tree, and uncommitted changes are usually ANOTHER session's
    work in progress: never stashed or touched, the commit waits for a later
    push. A rebase that hits real conflicts is aborted (the store is left as
    committed) with a reconcile hint. Non-fatal by design (the commit already
    happened), never force-pushes, and BatchMode keeps it off ssh prompts. The
    push's own stderr is kept and shown when the push does not go through.
    Then, whatever the push did, it starts `brain activity --warm` detached, so
    the next `day` or session hook finds the activity cache current.
    `BRAIN_HOOK_PUSH=defer` (set by `brain do`, `capture --commit` and `edit`)
    skips the push: the writer pushes itself afterwards, to report the result."""
    # git exports these to hooks, and they would break the nested pull
    for var in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        os.environ.pop(var, None)
    # Recursion stop: git runs post-commit again for commits the rebase below
    # replays. During a rebase HEAD is detached, so the symbolic-ref check
    # already exits those inner runs; the env guard is belt and braces.
    if os.environ.get("BRAIN_AUTOPUSH"):
        return 0
    os.environ["BRAIN_AUTOPUSH"] = "1"
    try:
        if os.environ.get("BRAIN_HOOK_PUSH") != "defer":
            _post_commit_push(lambda msg: print(msg, file=sys.stderr))
        return 0
    finally:
        # Detached and silent: the commit is done, and a slow full build must
        # not hold up whoever committed. Not under BRAIN_TEST=1 unless
        # BRAIN_TEST_WARM=1 (the tests of this start): a warm left running
        # after its test races the test's teardown.
        if os.environ.get("BRAIN_TEST") != "1" or os.environ.get("BRAIN_TEST_WARM") == "1":
            _run([*_self_command(), "activity", "--warm"], detach=True, env=dict(os.environ))


def _push_after_commit() -> dict:
    """The post-commit hook's push, run by a writer that deferred it: the same
    steps, nothing printed, the outcome as `brain.write/1`'s `push`."""
    previous = os.environ.get("BRAIN_AUTOPUSH")
    os.environ["BRAIN_AUTOPUSH"] = "1"          # the rebase's replayed commits stop here
    try:
        return _post_commit_push(lambda msg: None)
    finally:
        if previous is None:
            os.environ.pop("BRAIN_AUTOPUSH", None)
        else:
            os.environ["BRAIN_AUTOPUSH"] = previous


def _post_commit_push(say) -> dict:
    """Push the store's branch to origin as the hook's doc describes; `say`
    receives each line the hook shows. Returns {"state": ok | failed | skipped,
    "detail": the first line of what went wrong, or None}."""
    if not os.environ.get("GIT_SSH_COMMAND"):
        os.environ["GIT_SSH_COMMAND"] = "ssh -oBatchMode=yes"
    skipped = {"state": "skipped", "detail": None}
    if _git_store("remote", "get-url", "origin").state != "ok":
        return skipped
    head = _git_store("symbolic-ref", "--short", "HEAD")
    if head.state != "ok":
        return skipped
    branch = head.stdout.strip()

    def first(r) -> str:
        text = (r.stderr or r.detail or "").strip()
        return text.splitlines()[0].strip() if text else "git push failed"

    def failed(why: str) -> dict:
        return {"state": "failed", "detail": why}

    def detail(r) -> str:
        text = (r.stderr or r.detail or "").strip()
        return ("\n" + "\n".join("  " + ln for ln in text.splitlines())) if text else ""

    def gate_refused(r) -> bool:
        """Show the pre-push hook's refusal lines when there are any: a refusal
        is never mistaken for a moved remote, so nothing is rebased on it."""
        lines = [ln for ln in (r.stderr or "").splitlines() if ln.startswith(GATE_MARK)]
        if lines:
            say("\n".join(lines))
            say("brain: not pushed — the pre-push check refused it (above); fix what it "
                "names, then push")
        return bool(lines)

    push = _git_store("push", "--quiet", "origin", branch)
    if push.state == "ok":
        return {"state": "ok", "detail": None}
    if gate_refused(push):
        return failed(next(ln for ln in push.stderr.splitlines() if ln.startswith(GATE_MARK)))
    # Push rejected: the remote likely moved.
    clean = (_git_store("diff", "--quiet", "--no-textconv").returncode == 0
             and _git_store("diff", "--cached", "--quiet", "--no-textconv").returncode == 0)
    if not clean:
        say("brain: not pushed — the remote moved, and the store has other uncommitted "
            "changes (another session?). The next commit made with a clean tree pushes it; "
            "`brain health` shows it as unpushed meanwhile." + detail(push))
        return failed("the remote moved and the store has uncommitted changes from elsewhere")
    pull = _git_store("pull", "--rebase", "--quiet", "origin", branch)
    if pull.state == "ok":
        push = _git_store("push", "--quiet", "origin", branch)
        if push.state == "ok":
            say("brain: remote had moved — rebased local commit(s) on top and pushed.")
            return {"state": "ok", "detail": None}
        if gate_refused(push):
            return failed(next(ln for ln in push.stderr.splitlines()
                               if ln.startswith(GATE_MARK)))
        say("brain: rebased on the remote, but the push failed — push again later "
            "(never force)." + detail(push))
        return failed(first(push))
    # Git cannot merge ciphertext: a file both machines changed stops the rebase.
    u = _git_store("diff", "--name-only", "-z", "--diff-filter=U")
    conflicted = [x for x in u.stdout.split("\0") if x] if u.state == "ok" else []
    _git_store("rebase", "--abort")
    if conflicted:
        say(f"brain: not pushed — {', '.join(conflicted)} changed here and on the remote, and "
            f"git cannot merge encrypted files.\nFollow \"Two machines changed the same "
            f"file\" in the manual (.agents/rules/encryption.md), then push.")
        return failed(f"{', '.join(conflicted)} changed here and on the remote")
    say("brain: not pushed — could not rebase on the remote (unreachable?); the commit is "
        "kept, and the next commit pushes it (never force)." + detail(pull))
    return failed(first(pull))


# name -> what `brain hook <name>` runs. Each name gets a shim.
HOOKS = {"pre-commit": _hook_pre_commit, "commit-msg": _hook_commit_msg,
         "pre-push": _hook_pre_push, "post-commit": _hook_post_commit}


def cmd_hook(args) -> int:
    if args.name not in HOOKS:
        die(f"unknown hook '{args.name}' (hooks: {', '.join(HOOKS)})")
    # A hook checks the repository it runs in, whatever BRAIN_DIR says.
    top = _run(["git", "rev-parse", "--show-toplevel"])
    if top.state == "ok" and top.stdout.strip():
        os.environ["BRAIN_DIR"] = top.stdout.strip()
    return HOOKS[args.name](list(args.rest))


def _set_filter(gc: str) -> None:
    """Point the git-crypt filter and diff keys at `gc` by absolute path (git-crypt
    writes the bare name, which an agent's hook cannot find), and make the
    filter required, so a missing key fails `git add` instead of staging plaintext."""
    q = shlex.quote(gc)
    for key, verb in _FILTER_KEYS:
        r = _git_store("config", "--local", key, f"{q} {verb}")
        if r.returncode != 0:
            die(f"could not set {key}: {(r.stderr or r.detail).strip()}")
    r = _git_store("config", "--local", "filter.git-crypt.required", "true")
    if r.returncode != 0:
        die(f"could not set filter.git-crypt.required: {(r.stderr or r.detail).strip()}")


def _gc_run(gc: str, args: list, **kw) -> RunResult:
    """git-crypt `args`, in the store, with its own directory and git's first
    on PATH: `git-crypt unlock` checks files out while the filter still names
    bare `git-crypt` (it re-points only afterwards), and git-crypt runs `git`."""
    dirs = [os.path.dirname(gc), os.path.dirname(_tool("git") or "")]
    path = os.pathsep.join([d for d in dirs if d] + [os.environ.get("PATH", "")])
    kw.setdefault("cwd", str(brain_dir()))
    return _run([gc, *args], env={**os.environ, "PATH": path}, **kw)


def _require_gitcrypt() -> str:
    gc = _gitcrypt_path()
    if gc is None:
        die("git-crypt not found — rebuild this machine (the CLI bakes its path in), or set "
            "BRAIN_GITCRYPT")
    return gc


def _gpg_program() -> str:
    """The gpg git-crypt will run: git's `gpg.program`, else `gpg` on PATH.
    Before the store exists (`brain init` resolves the key first), the
    global and system config say, as they will for the new repository."""
    if brain_dir().is_dir():
        r = _git_store("config", "--get", "gpg.program")
    else:
        r = _run(["git", "config", "--get", "gpg.program"])
    return r.stdout.strip() if r.state == "ok" and r.stdout.strip() else "gpg"


def _resolve_gpg_key(key_id: str) -> tuple:
    """(primary fingerprint, first uid) for `key_id`: a trailing `!` stripped,
    exactly one `pub` record, and a valid encryption-capable key or subkey. A
    signing-subkey id (a card's `user.signingkey`) resolves to its primary."""
    kid = key_id.strip().rstrip("!")
    r = _run([_gpg_program(), "--batch", "--with-colons", "--list-keys", "--", kid], 30)
    if r.state != "ok":
        die(f"gpg does not know the key {kid}: {r.detail}")
    recs = [ln.split(":") for ln in r.stdout.splitlines()]
    pubs = [i for i, f in enumerate(recs) if f[0] == "pub"]
    if len(pubs) != 1:
        die(f"the key id {kid} matches {len(pubs)} keys — pass one key's full fingerprint "
            f"with --gpg-key")
    fpr = uid = None
    usable = False
    current = None
    for f in recs[pubs[0]:]:
        if f[0] in ("pub", "sub"):
            current = f
            if len(f) > 11 and "e" in f[11] and f[1] not in ("r", "e", "d", "i", "n"):
                usable = True
        elif f[0] == "fpr" and current is recs[pubs[0]] and fpr is None and len(f) > 9:
            fpr = f[9]
        elif f[0] == "uid" and uid is None and len(f) > 9:
            uid = f[9]
    if not fpr:
        die(f"gpg gave no fingerprint for {kid}")
    if not usable:
        die(f"the key {fpr} has no valid encryption key or subkey — git-crypt encrypts the "
            f"store key to it, so it needs one")
    return fpr, uid or "?"


def cmd_init(args) -> int:
    """Create a store (§D7 "Setup"): the template, the fixed .gitattributes and
    .gitignore, a git repository on `main`, git-crypt with the key encrypted to
    one GPG recipient (or a symmetric key only, --no-gpg), the filter by
    absolute path, the stamp and the hooks. Never commits: the first commit is
    `git ls-files -z --cached --others --exclude-standard | brain commit
    --paths-from-stdin`, with `BRAIN_DIR=<dest>` when dest is not the default
    store (or it would commit there)."""
    default = brain_dir()
    dest = Path(args.dir).expanduser() if args.dir else default
    tpl = template_dir()
    if tpl is None or not all((tpl / m).is_file() for m in MANUAL_FILES) \
            or not (tpl / ".gitignore").is_file():
        die("canonical template not found — rebuild this machine, or set BRAIN_TEMPLATE_DIR")
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        die(f"{dest} exists and is not empty — init only creates a new store")
    gc = _require_gitcrypt()
    if not args.no_gpg:
        key_id = args.gpg_key
        if not key_id:
            r = _run(["git", "config", "--get", "user.signingkey"])
            key_id = r.stdout.strip() if r.state == "ok" else ""
        if not key_id:
            die("no GPG key: pass --gpg-key, or --no-gpg for a symmetric key you export "
                "yourself (git-crypt export-key)")
        # Resolved before anything is created: a refusal leaves no half-made store.
        os.environ["BRAIN_DIR"] = str(dest)
        fpr, uid = _resolve_gpg_key(key_id)
    existed = dest.exists()
    try:
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copytree(tpl, dest, dirs_exist_ok=True,
                        ignore=lambda d, names: [n for n in names if Path(d) == tpl
                                                 and n in TEMPLATE_UNSHIPPED])
        for f in [dest, *dest.rglob("*")]:
            f.chmod(f.stat().st_mode | 0o200)   # templates come out of the read-only Nix store
        (dest / ".gitattributes").write_text(GITATTRIBUTES, encoding="utf-8")
        (dest / ".gitignore").write_bytes((tpl / ".gitignore").read_bytes())
        # `-b main` explicitly, whatever init.defaultBranch says: the rest of the
        # tooling and the manual speak of `main`.
        r = _run(["git", "init", "-q", "-b", "main", str(dest)])
        if r.state != "ok":
            die("git init failed: " + (r.stderr or r.detail).strip())
        os.environ["BRAIN_DIR"] = str(dest)
        r = _gc_run(gc, ["init"], cwd=str(dest))
        if r.state != "ok":
            die("git-crypt init failed: " + (r.stderr or r.detail).strip())
        if not args.no_gpg:
            print(f"encrypting to {fpr} ({uid})", file=sys.stderr)
            r = _gc_run(gc, ["add-gpg-user", "--no-commit", fpr], cwd=str(dest))
            if r.state != "ok":
                die("git-crypt add-gpg-user failed: " + (r.stderr or r.detail).strip())
        _set_filter(gc)
        with contextlib.redirect_stdout(io.StringIO()):
            cmd_normalize(argparse.Namespace(paths=[]))   # restamps the scaffold's sentinel dates
            cmd_version(argparse.Namespace(stamp=True))
        _install_hooks()
        problems = _hooks_problems()
        if problems:
            die("the hooks do not verify: " + "; ".join(problems))
        st = _crypt_state()
        if st.state != "unlocked":
            die(f"the new store is {st.state} ({st.detail}), not unlocked")
    except BaseException:
        # Nothing half-made is left behind: a refusal after this point
        # removes what init created, so running it again works.
        if existed:
            for child in list(dest.iterdir()):
                if child.is_dir() and not child.is_symlink():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    child.unlink(missing_ok=True)
        else:
            shutil.rmtree(dest, ignore_errors=True)
        raise
    print(f"initialised {dest} (branch main, v{TEMPLATE_VERSION}, encrypted, hooks installed); "
          "nothing is committed yet. First commit:\n"
          f"  git -C {shlex.quote(str(dest))} ls-files -z --cached --others --exclude-standard "
          f"| {_brain_for(dest, default)}commit --paths-from-stdin")
    return 0


def _brain_for(dest: Path, default: Path) -> str:
    """`brain ` for a printed next step, prefixed with `BRAIN_DIR=<dest>` when
    `dest` is not the store a bare `brain` would use (`default`, read before
    the command pointed BRAIN_DIR at dest)."""
    if os.path.abspath(dest) == os.path.abspath(default):
        return "brain "
    return f"BRAIN_DIR={shlex.quote(os.path.abspath(dest))} brain "


def cmd_clone(args) -> int:
    """`git clone`, the hooks, then the unlock: with --key-file at once,
    otherwise the next step is printed (it needs the GPG key)."""
    default = brain_dir()
    dest = Path(args.dir).expanduser() if args.dir else default
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        die(f"{dest} exists and is not empty")
    r = _run(["git", "clone", "-q", args.url, str(dest)])
    if r.state != "ok":
        die("git clone failed: " + (r.stderr or r.detail).strip())
    os.environ["BRAIN_DIR"] = str(dest)
    _install_hooks()
    if args.key_file:
        return _encrypt_unlock(args.key_file)
    print(f"cloned {dest} (hooks installed; locked). Next: run "
          f"`{_brain_for(dest, default)}encrypt --unlock` (needs your GPG key)")
    return 0


def _resmudge(gc: str) -> int:
    """Decrypt in place every tracked working file that still starts with the
    header, each from its own bytes (temp file, then os.replace): git-crypt's
    `git checkout --` recipe would replace a working file whose ciphertext
    differs from HEAD. Refuses (dies) on any failure.

    The index still holds each rewritten file's ciphertext size, and git takes
    a size change as a change without reading the file, so every decrypted file
    would look modified (and `pull --rebase`, `sync` and `git-crypt lock` would
    refuse the clone). A file whose ciphertext was exactly its index entry's
    blob is therefore re-added (`update-index`: the clean filter is
    deterministic, so the entry keeps its id and only its stat data changes);
    a file whose ciphertext differed from the index stays a change. The
    refresh runs even when a file fails (the ones already decrypted are
    refreshed before the refusal), and it also takes the plaintext files an
    earlier, interrupted unlock decrypted (`_stale_plaintext`), so running
    `--unlock` again heals the clone."""
    store = brain_dir()
    try:
        idx = _snapshot()[0]
    except StagedTreeError as e:
        die(f"cannot read the index: {e}")
    same = _stale_plaintext(idx)
    n = 0
    try:
        for relp in _ciphertext_files():
            path = store / relp
            data = path.read_bytes()    # ciphertext by the sweep: decrypted below, never parsed
            r = _gc_run(gc, ["smudge"], binary=True, input_bytes=data, cwd=str(store))
            if r.state != "ok" or r.stdout.startswith(CRYPT_HEADER):
                die(f"{relp}: could not be decrypted ({r.detail or 'still ciphertext'}) — "
                    f"nothing else was changed after the files already listed; restore it "
                    f"(`git -C {shlex.quote(str(store))} checkout -- {shlex.quote(relp)}` drops "
                    f"its change) and run `brain encrypt --unlock` again")
            fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".brain-unlock-")
            with os.fdopen(fd, "wb") as f:
                f.write(r.stdout)
            os.chmod(tmp, path.stat().st_mode & 0o7777)
            os.replace(tmp, path)
            print(f"decrypted {relp}")
            n += 1
            ent = idx.get(relp)
            if ent is not None and ent[1] == _git_blob_id(data):
                same.append(relp)
    finally:
        problem = _refresh_entries(same, idx)
        if problem and sys.exc_info()[0] is None:
            die(problem)
        if problem:
            print(f"brain: also: {problem}", file=sys.stderr)
    return n


def _stale_plaintext(idx: dict) -> list:
    """Tracked working files that are plaintext but stat-dirty, whose clean
    (re-encrypted) id is still their index entry's: what an unlock that
    stopped midway decrypted without refreshing the index. Cheap when there
    are none: `diff-files` lists only stat-dirty entries."""
    r = _git_store("--no-optional-locks", "diff-files", "--name-only", "-z")
    if r.state != "ok":
        return []
    out = []
    for relp in _nul_names(r.stdout):
        if _is_plaintext_path(relp) or relp not in idx:
            continue
        path = brain_dir() / relp
        try:
            with open(path, "rb") as f:     # 10 bytes: the header test only
                if f.read(len(CRYPT_HEADER)) == CRYPT_HEADER:
                    continue                # still ciphertext: the sweep decrypts it
        except OSError:
            continue
        h = _git_store("hash-object", f"--path={relp}", "--", str(path))
        if h.state == "ok" and h.stdout.strip() == idx[relp][1]:
            out.append(relp)
    return out


def _refresh_entries(paths: list, idx: dict) -> str | None:
    """Re-add `paths` (decrypted files whose clean id is their index entry's)
    so only their stat data changes; the refusal text when git cannot."""
    if not paths:
        return None
    r = _git_store("update-index", "-q", "-z", "--stdin", input_text="\0".join(paths) + "\0")
    if r.state != "ok":
        return ("the files are decrypted, but git's index could not be refreshed: "
                + _git_failure("update-index", r))
    try:
        after = _snapshot()[0]
    except StagedTreeError as e:
        return f"cannot read the index after the refresh: {e}"
    moved = [p for p in paths if after.get(p) != idx[p]]
    if moved:
        # Cannot happen with git-crypt's deterministic clean; if it does,
        # put the entries back rather than leave a change staged.
        info = "".join(f"{idx[p][0]} {idx[p][1]}\t{p}\0" for p in moved)
        _git_store("update-index", "-z", "--index-info", input_text=info)
        return (f"{moved[0]}: re-encrypting the decrypted file did not give the committed "
                f"blob back — the index entry was restored; report this")
    return None


def _key_sample() -> bytes | None:
    """One ciphertext blob of this store (HEAD's tree, else the index), to
    test a key on before it is installed; None when there is none."""
    try:
        idx, _, head = _snapshot()
    except StagedTreeError:
        return None
    ids = [(oid, p) for p, oid in head.items() if not _is_plaintext_path(p)] \
        or [(ent[1], p) for p, ent in idx.items() if not _is_plaintext_path(p)]
    for i in range(0, min(len(ids), 64), 16):
        try:
            raw = _raw_blobs(ids[i:i + 16])
        except GitReadError:
            return None
        for data in raw.values():
            if data.startswith(CRYPT_HEADER):
                return data
    return None


def _key_opens(gc: str, key: Path, sample: bytes) -> bool:
    """True when the git-crypt key file `key` decrypts `sample`."""
    r = _gc_run(gc, ["smudge", f"--key-file={key}"], binary=True, input_bytes=sample)
    return r.state == "ok" and not r.stdout.startswith(CRYPT_HEADER)


_KEY_MAGIC = b"\0GITCRYPTKEY"


def _recipient_key() -> bytes:
    """The store key, decrypted by gpg from the first recipient file
    (`.git-crypt/keys/default/0/*.gpg`) it can open."""
    files = sorted((brain_dir() / CRYPT_DIR / "keys" / "default" / "0").glob("*.gpg"))
    if not files:
        die("no GPG recipient in this store (.git-crypt/keys/default/0/ is empty): unlock "
            "with --key-file")
    last = ""
    for kf in files:
        r = _run([_gpg_program(), "--quiet", "--batch", "--decrypt", str(kf)], binary=True)
        if r.state == "ok":
            return r.stdout
        last = f"{kf.name}: {r.detail}"
    die(f"gpg could not decrypt the store key with any key here ({last}) — is your GPG key "
        f"available?")


# How long a command waits on another command's unlock (its PIN prompt, or
# the decryption after it) before it refuses.
UNLOCK_WAIT_SECONDS = 120.0


def _open_unlock_lock(create: bool):
    """`<git dir>/brain/unlock.lock`, open for flock; None when there is no
    git directory, or (`create` false) no lock file yet: no unlock ever ran
    under it, so none is running. The git directory is `.git` itself when it
    is one (no git call: every command asks), else what git says."""
    dotgit = brain_dir() / ".git"
    gitdir = dotgit if dotgit.is_dir() else (_git_dir() if dotgit.exists() else None)
    if gitdir is None:
        return None
    path = gitdir / "brain" / "unlock.lock"
    try:
        if create:
            path.parent.mkdir(parents=True, exist_ok=True)
        elif not path.is_file():
            return None
        return open(path, "a", encoding="utf-8")
    except OSError:
        return None


def _flock_within(lock, mode: int, seconds: float) -> bool:
    """Take `mode` (LOCK_EX or LOCK_SH) on `lock`, waiting at most `seconds`."""
    import fcntl  # noqa: PLC0415 — POSIX only, and only an unlock needs it
    deadline = time.monotonic() + seconds
    while True:
        try:
            fcntl.flock(lock, mode | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)


@contextlib.contextmanager
def _unlock_lock():
    """An exclusive flock on `<git dir>/brain/unlock.lock` around an unlock, so
    two commands never unlock one checkout at once (they would race on the
    index, and each would ask for the PIN). Yields True when it had to wait
    for another command's unlock, whose outcome the caller reads from the
    state, False when it took the lock at once. The wait is bounded
    (UNLOCK_WAIT_SECONDS): past it the command refuses, since the other one
    is most likely waiting on a PIN prompt nobody answers. With no git
    directory, or no lock file to be had, it yields False without a lock:
    `_encrypt_unlock` then refuses on its own terms."""
    import fcntl  # noqa: PLC0415 — POSIX only, and only an unlock needs it
    lock = _open_unlock_lock(create=True)
    if lock is None:
        yield False
        return
    with lock:
        waited = False
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("brain: another command is unlocking the store: waiting for it",
                  file=sys.stderr, flush=True)
            if not _flock_within(lock, fcntl.LOCK_EX, UNLOCK_WAIT_SECONDS):
                die(f"another command's PIN prompt for this store is open (waited "
                    f"{UNLOCK_WAIT_SECONDS:.0f} s): answer or cancel it, then run "
                    f"`brain encrypt --unlock`")
            waited = True
        try:
            yield waited
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _await_unlock_in_progress() -> None:
    """Before any command reads the store: while another command's unlock
    holds the lock past its PIN step (the key installed, so the state may
    already say `unlocked` while working files are still being decrypted),
    wait for it to finish rather than read ciphertext. Free when nobody holds
    the lock (one non-blocking flock); the state is read only when someone
    does. While that unlock is still at its PIN step (locked for want of the
    key) nothing waits here: the auto-unlock waits on its own terms, and the
    commands that never unlock answer `locked` at once. Never under git
    (GIT_EXEC_PATH: a hook or an alias), so nothing git runs for the unlock
    can wait on it. Bounded like the unlock's own wait."""
    import fcntl  # noqa: PLC0415 — POSIX only, and only an unlock needs it
    if os.environ.get("GIT_EXEC_PATH"):
        return
    lock = _open_unlock_lock(create=False)
    if lock is None:
        return
    with lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            st = _crypt_state(hooks=False)
            if st.state == "locked" and st.needs_key:
                return
            print("brain: another command is unlocking the store: waiting for it to finish",
                  file=sys.stderr, flush=True)
            if not _flock_within(lock, fcntl.LOCK_SH, UNLOCK_WAIT_SECONDS):
                die(f"another command is still unlocking this store (waited "
                    f"{UNLOCK_WAIT_SECONDS:.0f} s): let it finish, then run this again")
        fcntl.flock(lock, fcntl.LOCK_UN)


def _encrypt_unlock(key_file: str | None) -> int:
    """Install the key (from --key-file, the main checkout of a linked
    worktree, or GPG), point the filter at git-crypt by absolute path, and
    decrypt every working file still ciphertext from its own bytes. Not
    `git-crypt unlock`: it refuses a working tree with changes and checks
    files out from HEAD, which would replace a working file whose ciphertext
    differs from HEAD's."""
    st = _crypt_state(hooks=False)
    if st.state == "plain":
        die("this store is not encrypted: nothing to unlock")
    if st.state == "off":
        die(f"{brain_dir()} is not a git repository")
    gc = _require_gitcrypt()
    _install_hooks()
    gitdir = _git_dir()
    if gitdir is None:
        die("git cannot say where the repository is")
    key = _key_file(gitdir)
    if key_file:
        data = Path(key_file).expanduser().read_bytes()         # a key file, never a page
    elif key.is_file():
        data = None
    else:
        common = _git_store("rev-parse", "--path-format=absolute", "--git-common-dir")
        ckey = _key_file(Path(common.stdout.strip())) if common.state == "ok" else None
        if ckey is not None and ckey != key and ckey.is_file():
            data = ckey.read_bytes()                  # a linked worktree: the main checkout's
            print(f"using the key of {ckey.parents[3].parent}")
        else:
            data = _recipient_key()
    # Every key is tried on one of the store's ciphertext blobs before it is
    # installed: a wrong key file must leave the checkout locked, not
    # "unlocked" with a key that decrypts nothing.
    sample = _key_sample()
    if data is None:
        if sample is not None and not _key_opens(gc, key, sample):
            die(f"{key} holds a key that does not decrypt this store — remove it "
                f"(`rm {shlex.quote(str(key))}`) and run `brain encrypt --unlock` again")
    else:
        if not data.startswith(_KEY_MAGIC):
            die("that is not a git-crypt key file")
        key.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=key.parent, prefix=".brain-key-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.chmod(tmp, 0o600)
            if sample is not None and not _key_opens(gc, Path(tmp), sample):
                die("that key does not decrypt this store (it belongs to another store, or "
                    "the file is damaged) — nothing was installed; the checkout stays locked")
            if key.is_file() and key.read_bytes() != data:
                if sample is None:
                    die(f"{key} holds a different key, and this store has no encrypted file to "
                        f"tell which one is right — remove it (`rm {shlex.quote(str(key))}`) if "
                        f"it is the wrong one, then run `brain encrypt --unlock` again")
                if _key_opens(gc, key, sample):
                    die(f"{key} already holds this store's key, and the key given is another "
                        f"one — run `brain encrypt --unlock` without --key-file")
                print(f"replacing {key}: it does not decrypt this store", file=sys.stderr)
            os.replace(tmp, key)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    _set_filter(gc)
    # A linked worktree made with --no-checkout has an empty index: check it out
    # now that it can decrypt.
    if _has_head() and not _git_store("ls-files").stdout.strip():
        r = _git_store("checkout", "-q", "-f", "HEAD", "--", ".")
        if r.state != "ok":
            die("checkout failed: " + (r.stderr or r.detail).strip())
    _resmudge(gc)
    st = _crypt_state()
    if st.state != "unlocked":
        die(f"still {st.state}: {st.detail}")
    print("unlocked")
    return 0


def _deep_unavailable(st: CryptState) -> str | None:
    """Why `--deep` cannot check this store (locked, or no repository): a
    finding of its own, so neither form reports a clean check it did not make."""
    if st.state == "locked":
        return "brain-gate: store is locked (git-crypt): the history cannot be decrypted here"
    if st.state == "off":
        return f"brain-gate: {brain_dir()} is not a git repository: there is no history to check"
    return None


def _encrypt_status(args) -> int:
    st = _crypt_state()
    if args.json:
        import json  # noqa: PLC0415
        doc = {"state": st.state, "detail": st.detail, "remedy": st.remedy,
               "hooks": st.hooks}
        if args.deep:
            cannot = _deep_unavailable(st)
            doc["findings"] = [cannot] if cannot else _deep_findings()
        print(json.dumps(doc, indent=2))
        return 1 if args.deep and doc["findings"] else 0
    print(f"state: {st.state}" + (f" ({st.detail})" if st.detail and st.detail != st.state
                                  else ""))
    if st.remedy:
        print(f"remedy: {st.remedy}")
    if not args.deep:
        return 0
    cannot = _deep_unavailable(st)
    if cannot:
        print(cannot, file=sys.stderr)
        return 1
    findings = _deep_findings()
    for f in findings:
        print(f, file=sys.stderr)
    if not findings:
        print("deep: every blob is ciphertext that decrypts or a fixed file, every message is "
              "generated")
    return 1 if findings else 0


def _encrypt_lock() -> int:
    st = _crypt_state(hooks=False)
    if st.state != "unlocked":
        die(f"nothing to lock: the store is {st.state}")
    r = _git_store("config", "--type=bool", "--get", "diff.git-crypt.cachetextconv")
    if r.state == "ok" and r.stdout.strip() == "true":
        die("diff.git-crypt.cachetextconv is true: git keeps decrypted diffs under "
            "refs/notes/textconv/git-crypt, which `git-crypt lock` leaves behind — unset it "
            "(git config --unset diff.git-crypt.cachetextconv) and delete that ref "
            "(git update-ref -d refs/notes/textconv/git-crypt) first")
    r = _gc_run(_require_gitcrypt(), ["lock"])
    if r.state != "ok":
        die("git-crypt lock failed: " + (r.stderr or r.detail).strip())
    print("locked: the working tree is ciphertext and the key is gone from this checkout")
    return 0


def _encrypt_verify_key() -> int:
    store = brain_dir()
    keys = sorted((store / CRYPT_DIR / "keys" / "default" / "0").glob("*.gpg"))
    if not keys:
        die("no GPG recipient in this store (.git-crypt/keys/default/0/ is empty) — it was "
            "made with --no-gpg")
    gitdir = _git_dir()
    local = _key_file(gitdir) if gitdir else None
    if local is None or not local.is_file():
        die("no local key to compare with: run `brain encrypt --unlock` first")
    want = local.read_bytes()           # the symmetric key file, never a page
    for kf in keys:
        r = _run([_gpg_program(), "--quiet", "--decrypt", str(kf)], binary=True)
        if r.state != "ok":
            die(f"{kf.name}: gpg could not decrypt it: {r.detail}")
        if r.stdout != want:
            die(f"{kf.name}: decrypts to a different key than this checkout's")
        print(f"{kf.name}: decrypts to this checkout's key")
    return 0


def _encrypt_repoint() -> int:
    if not (brain_dir() / ".git").exists():
        return 0
    gitdir = _git_dir()
    if gitdir is None or not _key_file(gitdir).is_file():
        return 0
    gc = _require_gitcrypt()
    _set_filter(gc)
    print(f"git-crypt filter → {gc}")
    return 0


def cmd_encrypt(args) -> int:
    if args.unlock:
        with _unlock_lock():        # after another command's unlock, never during it
            return _encrypt_unlock(args.key_file)
    if args.key_file:
        die("--key-file goes with --unlock")
    if (args.deep or args.json) and not args.status:
        die("--deep and --json go with --status")
    if args.lock:
        return _encrypt_lock()
    if args.verify_key:
        return _encrypt_verify_key()
    if args.repoint:
        return _encrypt_repoint()
    return _encrypt_status(args)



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
        text = _read_store(path)    # StoreLocked propagates: ciphertext is never the scaffold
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
              f"{resolved_store()}/.agents/rules/file-a-session.md: find where it belongs, "
              "propose a filing plan, discuss it, and write only what they agree to.")
    if st == "tracked":
        nxt = f"; next: {res['next']}" if res.get("next") else ""
        return (f"brain: this workspace ({res['claim']}) is tracked by [[{res['page']}]] "
                f"({res['status']}{nxt}). At natural checkpoints — a commit, a PR, a "
                f"decision, the end of a task — offer the user a one-line brain update "
                f"(a `brain log` entry, a new `next`, `verified today`, a decision for "
                f"the page) and write it only if they say yes. Never mid-task, never "
                f"unasked, at most once per checkpoint. " + filing + ref)
    cands = ", ".join(f"[[{c}]]" for c in res.get("candidates") or []) or "none found"
    areas = ", ".join(f"[[{a}]]" for a in res.get("areas") or []) or "none"
    return (f"brain: this workspace ({res['workspace']}) is not tracked yet. Once, at "
            f"the first natural pause after the user's request is handled (never "
            f"before), ask whether the brain should track it: under which page (likely "
            f"pages: {cands}; areas: {areas}; or a new project), ignore it for good, or "
            f"decide later. Record the answer with `brain track <page>`, `brain ignore` "
            f"or `brain snooze` (asks again in {SNOOZE_DAYS} days) and commit with `brain "
            f"commit`. "
            f"If they don't answer, drop it for this session. " + filing + ref)


def cmd_where(args) -> int:
    prefix = _store_hook_lines(Path(args.dir or os.getcwd())) if args.hook else []
    if not brain_dir().is_dir():
        if prefix:
            print("\n".join(prefix))
        return 0  # no store on this machine: say nothing else, fail nothing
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
            if prefix:
                print("\n".join(prefix))
            return 0
        raise
    if args.hook:
        text = _where_hook(res, args.session)
        st = _crypt_state(hooks=False)
        if st.state == "plain":
            text = "\n".join(x for x in (_store_line(_token(
                "encryption", 1, _encryption_findings(st)[0][0])), text) if x)
        text = "\n".join(prefix + ([text] if text else []))
        if text:
            print(text)
        return 0
    if args.json:
        import json  # noqa: PLC0415
        print(json.dumps(res, indent=2))
        return 0
    if res["state"] == "store":
        print(f"inside the brain store itself ({resolved_store()})")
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
# reads; CLAUDE.md imports it (`@AGENTS.md`, then the owner's `@PERSONAL.md`),
# because Claude Code reads only CLAUDE.md. Since v18 the rest of the manual is topic files in
# .agents/rules/ (Antigravity's rules convention: `trigger: model_decision`,
# loaded when the description matches; other harnesses follow the core's index).
# That directory is canonical as a whole: sync replaces what differs, adds
# what's new, and deletes rule files the template no longer has.
# Both are canonical, so sync replaces either whenever it differs.
MANUAL_FILES = ("AGENTS.md", "CLAUDE.md")
# Top-level template folders that ship with the CLI but are never copied into a
# store (`init`, `sync`): examples for the docs and the tests.
TEMPLATE_UNSHIPPED = ("examples",)
MANUAL_DIRS = (".agents/rules",)


def _is_manual(relp: str) -> bool:
    return relp in MANUAL_FILES or any(relp.startswith(d + "/") for d in MANUAL_DIRS)


def _gitignore_extra(text: str, template: str) -> list:
    """The lines of a store's `.gitignore` that the template's lacks (blank
    lines aside): `sync` moves them to info/exclude, since `.gitignore` itself
    holds the template's bytes only (Q30)."""
    have = set(template.splitlines())
    return [ln for ln in text.splitlines() if ln.strip() and ln not in have]


def _info_exclude() -> Path:
    """This repository's info/exclude (`git rev-parse --git-path`, so a linked
    worktree finds the common file)."""
    r = _git_store("rev-parse", "--git-path", "info/exclude")
    if r.state != "ok" or not r.stdout.strip():
        die(f"cannot locate info/exclude: {_git_failure('rev-parse', r)}")
    p = Path(r.stdout.strip())
    return p if p.is_absolute() else brain_dir() / p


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


# v22: raw/inbox.md (one line per capture) became raw/inbox/ (one file per capture). The
# line form is `- YYYY-MM-DD HH:MM — <text>`, a page it was about as `re: [[page]] — <text>`.
_V21_LINE = re.compile(r"- (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) — (.*)")
_V21_ABOUT = re.compile(r"re: \[\[([^\]\n]+)\]\] — (.*)")


def _v21_inbox_files(text: str) -> list:
    """The capture files for the lines of a v21 raw/inbox.md, in file order, as
    `_inbox_render` writes them: `captured` from the line's stamp (the clock's
    for a line without one), `about` from a `re: [[x]] — ` prefix, which leaves
    the text. A line that repeats an earlier one in the same minute is the same
    capture and collapses with it."""
    out, seen = [], set()
    for ln in text.split("\n"):
        if not ln.startswith("- "):
            continue
        m = _V21_LINE.fullmatch(ln)
        when = datetime.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M") if m and \
            is_valid_date(m.group(1)[:10]) else _now()
        body = m.group(2) if m else ln[2:]
        am = _V21_ABOUT.fullmatch(body)
        link, body = (f"[[{am.group(1).strip()}]]", am.group(2)) if am else (None, body)
        if not body.strip():
            continue
        cap = _inbox_render(when, body, link)
        if cap["path"] not in seen:
            seen.add(cap["path"])
            out.append(cap)
    return out


def _migrate_inbox() -> list:
    """Turn the working raw/inbox.md into raw/inbox/ files and delete it; the paths
    it wrote and removed (for staging)."""
    store = brain_dir()
    old = store / "raw" / "inbox.md"
    caps = _v21_inbox_files(_read_store(old))
    paths = []
    for cap in caps:
        dst = store / cap["path"]
        if not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(cap["content"], encoding="utf-8")
        paths.append(cap["path"])
    old.unlink()
    return paths + ["raw/inbox.md"]


def template_dir() -> Path | None:
    env = os.environ.get("BRAIN_TEMPLATE_DIR")
    if env:
        return Path(env)
    if not _TEMPLATE_DIR.startswith("@"):  # substituted by the Nix build
        return Path(_TEMPLATE_DIR)
    # Running straight from the repo (uninstalled): the template beside it.
    fallback = Path(__file__).resolve().parent / "templates"
    return fallback if fallback.is_dir() else None


def _head_holds_template(relp: str, template: Path) -> bool:
    """Whether HEAD's copy of `relp` is exactly what the template would write.
    Hashed through git's own filters for that path (`hash-object --path`), so
    the answer still holds once the path is encrypted. Any doubt is "no"."""
    head = _git_store("rev-parse", "--verify", "-q", f"HEAD:{relp}")
    tpl = _git_store("hash-object", f"--path={relp}", "--", str(template))
    return (head.state == "ok" and tpl.state == "ok"
            and head.stdout.strip() != "" and head.stdout.strip() == tpl.stdout.strip())


def cmd_sync(args) -> int:
    store = brain_dir()
    if not (store / ".git").exists():
        die(f"{store} is not a git repository")
    tpl = template_dir()
    if tpl is None or not all((tpl / m).is_file() for m in MANUAL_FILES) \
            or not (tpl / ".gitignore").is_file():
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
    # The two fixed files: their bytes are the CLI's (G4). An extra .gitignore
    # line moves to info/exclude (per clone, never pushed), printed.
    fixed = {".gitattributes": GITATTRIBUTES.encode("utf-8"),
             ".gitignore": (tpl / ".gitignore").read_bytes()}
    for relp, want in fixed.items():
        dst = store / relp
        have = dst.read_bytes() if dst.is_file() else None     # plaintext by design (fixed)
        if have != want:
            plan.append(("fixed", relp))
    gi = store / ".gitignore"
    extra = (_gitignore_extra(gi.read_bytes().decode("utf-8", "replace"),
                              fixed[".gitignore"].decode("utf-8")) if gi.is_file() else [])
    plan += [("exclude", ln) for ln in extra]
    for src in sorted(tpl.rglob("*")):
        relp = src.relative_to(tpl)
        dst = store / relp
        if str(relp) in fixed or relp.parts[0] in TEMPLATE_UNSHIPPED:
            continue
        if src.is_dir():
            if not dst.is_dir():
                plan.append(("mkdir", str(relp)))
        elif _is_manual(str(relp)):
            if not dst.exists():
                plan.append(("create", str(relp)))
            elif _read_store(dst, binary=True) != src.read_bytes():
                plan.append(("replace", str(relp)))
        elif not dst.exists():
            plan.append(("create", str(relp)))
    for d in MANUAL_DIRS:
        if (store / d).is_dir():
            for old in sorted((store / d).rglob("*")):
                if old.is_file() and not (tpl / old.relative_to(store)).exists():
                    plan.append(("remove", str(old.relative_to(store))))
    # v22: the one-line-per-capture inbox becomes one file per capture. Only a
    # committed raw/inbox.md moves: an untracked one is someone's draft, left alone.
    if (store / "raw" / "inbox.md").is_file() \
            and _git_store("ls-files", "--cached", "--", "raw/inbox.md").stdout.strip():
        plan.append(("inbox", "raw/inbox.md → raw/inbox/"))

    if args.dry_run:
        print(f"brain sync (dry run, {gap}):")
        for action, relp in plan or [("noop", "template files all present and current")]:
            print(f"  {action:8} {relp}")
        print("  then: normalize, reindex, untrack newly-ignored, commit; "
              "stamp unless a judgment migration is pending")
        return 0
    # Every sync commits: refuse a test clock before anything is written, a
    # locked or plain store, a store with no commit yet (sync never makes the
    # first one), and a store whose gate is not installed (the commits would
    # skip it).
    _refuse_test_clock()
    _require_writable()
    if not _has_head():
        die("no commit yet: commit the store's files first (the manual's 'First commit')")
    _require_hooks()

    # Tight, revertible commits need a clean start (untracked files are fine —
    # they are never staged here and stay untouched).
    # The one exemption: brain.toml or PERSONAL.md deleted while HEAD still
    # holds the untouched template stub. Putting the stub back loses nothing.
    # Any other deleted file (log.md, index.md, a customised PERSONAL.md...)
    # is a real change, and sync refuses rather than commit a stub over it.
    status = git("status", "--porcelain")
    if status.state != "ok":
        die(f"cannot read the store's status: {_git_failure('status', status)}")
    recreated = {relp for action, relp in plan
                 if action == "create" and relp in (BRAIN_TOML, PERSONAL_FILE)
                 and _head_holds_template(relp, tpl / relp)}
    rewritten = {relp for action, relp in plan if action == "fixed"}
    dirty = [ln for ln in status.stdout.splitlines()
             if ln and not ln.startswith("??")
             and not (ln[:2] in (" D", "D ") and ln[3:] in recreated)
             and ln[3:] not in rewritten]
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
        elif action == "inbox":
            changed += _migrate_inbox()
        elif action == "exclude":
            excl = _info_exclude()
            have = (excl.read_text(encoding="utf-8", errors="replace").splitlines()
                    if excl.is_file() else [])        # a per-clone git file, not the store's
            if relp not in have:
                excl.parent.mkdir(parents=True, exist_ok=True)
                with open(excl, "a", encoding="utf-8") as f:
                    sep = "" if not have or excl.read_bytes().endswith(b"\n") else "\n"
                    f.write(f"{sep}{relp}\n")
            print(f"moved to {excl}: {relp}")
        elif action == "fixed":
            if dst.exists():
                dst.chmod(dst.stat().st_mode | 0o200)
            dst.write_bytes(fixed[relp])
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
    # The files sync itself just created are normalized too (their scaffold
    # dates become the clock's), so a second sync finds nothing to do.
    # The manual's own files are not pages: a rules file's frontmatter (`trigger`,
    # `description`) is not a page's, and normalizing it would rewrite the file.
    created = [store / relp for action, relp in plan
               if action == "create" and relp not in tracked
               and not relp.startswith(".agents/")]
    changed += _normalize_paths([store / x for x in tracked] + created)
    changed += _fill_gitkeeps([store / x for x in tracked if x.endswith(".gitkeep")])
    # Untrack anything the (possibly just-created) .gitignore now covers.
    ignored = _nul_names(git("ls-files", "-ci", "-z", "--exclude-standard").stdout)
    for f in ignored:
        git("rm", "-r", "--cached", "-q", "--", f)
    _stage_paths(changed)
    # index.md and the directories' generated column, from the STAGED tree: a
    # working-tree reindex would list the untracked drafts and leave the
    # store dirty whenever nothing else changed.
    _reindex_staged()

    if plan or changed or ignored or \
            git("diff", "--cached", "--quiet", "--no-textconv").returncode != 0:
        _append_log_entry(f"brain sync: mechanical refresh, {gap}")
        _stage_paths(["log.md"])
        r = git("commit", "-m", mechanical(msg_refresh(sv, TEMPLATE_VERSION)))
        if r.returncode != 0:
            _sync_put_back(git)
            die("mechanical commit failed (pre-commit gate?), and the store is as it was; fix "
                "what it names, then run `brain sync` again:\n" + (r.stderr or r.stdout).strip())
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
    code = _sync_stamp(sv, pending, git)
    # The full activity build (no budget), so the first `day` after a sync
    # reads a current cache. Its failure is the `clock` token's to report.
    _warm()
    return code


def _sync_put_back(git) -> None:
    """Undo a refused mechanical phase: every staged path back to HEAD, and a
    file sync added (not in HEAD) removed. The phase starts from a clean index
    (the dirty check), so what is staged is sync's own work and nobody else's;
    left in place it would make the next sync refuse as "uncommitted changes"."""
    staged = _nul_names(git("diff", "--cached", "--name-only", "-z").stdout)
    in_head = set(_nul_names(git("ls-tree", "-r", "-z", "--name-only", "HEAD", "--",
                                 *staged).stdout)) if staged else set()
    for relp in staged:
        if relp in in_head:
            git("checkout", "HEAD", "--", relp)
        else:
            git("rm", "--cached", "-q", "-f", "--", relp)
            dst = brain_dir() / relp
            dst.unlink(missing_ok=True)
            # and the folders it made for it (raw/inbox/), once empty
            for parent in dst.parents:
                if parent == brain_dir() or any(parent.iterdir()):
                    break
                parent.rmdir()


def _sync_stamp(sv: int | None, pending: dict | None, git) -> int:
    store = brain_dir()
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

def _days_arg(value: str) -> int:
    """A count of days: a whole number, 0 or more (a negative one is a usage
    error, never an empty answer)."""
    try:
        n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a whole number of days, got {value!r}")
    if n < 0:
        raise argparse.ArgumentTypeError(f"must be 0 or more, got {n}")
    return n


# Commands that change the store (§D7's table): refused in a locked or plain
# store before they touch a file.
_WRITERS = frozenset({"new", "set", "unset", "tag", "done", "tick", "mv", "capture", "do", "edit",
                      "normalize", "rotate-log", "track", "ignore", "snooze", "commit", "sync"})
# Readers that read pages: in a locked store there is nothing to read.
_PAGE_READERS = frozenset({"q", "links", "review", "activity", "meet", "perf", "log", "where",
                           "config", "reindex", "pages", "page", "inbox", "evidence",
                           "module"})


def _is_writer(args) -> bool:
    cmd = args.cmd
    if cmd in _WRITERS:
        return True
    if cmd == "log":
        return not args.for_page
    if cmd == "meet":
        return not (args.prep or args.list or args.series)
    if cmd == "evidence":
        return not args.list
    if cmd == "perf":
        return bool(args.write or args.new)
    if cmd == "reindex":
        return not args.check
    if cmd == "version":
        return bool(args.stamp)
    return False


def _is_writer_cmd(args) -> bool:
    """`_is_writer`, with `sync --dry-run` (which changes nothing) left out."""
    return _is_writer(args) and not (args.cmd == "sync" and args.dry_run)


def _contract_read(args) -> bool:
    """The v21 `--json` reads of commands that otherwise refuse a locked store:
    they answer it with a document of the usual shape (design v21 §1.2). Only
    the document: a text form of the same read refuses like `q` does, so nobody
    reads "(no pages)" as a fact about a store that is merely locked."""
    if not getattr(args, "json", False):
        return False
    return bool((args.cmd == "links" and args.to)
                or args.cmd in ("meet", "pages", "page", "inbox", "module")
                or (args.cmd in ("perf", "evidence") and args.list))


def _pinentry_can_ask() -> bool:
    """Whether gpg's pinentry can reach the person: a terminal on stdin (gpg
    hands its name to the agent), or a graphical session that is not over SSH
    (SSH_CONNECTION, SSH_CLIENT or SSH_TTY set means the person is elsewhere):
    DISPLAY or WAYLAND_DISPLAY on Linux, any session on macOS. Under
    BRAIN_TEST=1 only BRAIN_TEST_PINENTRY decides ("1": it can), so no test
    ever reaches a real pinentry, whatever the machine running it has."""
    if os.environ.get("BRAIN_TEST") == "1":
        return os.environ.get("BRAIN_TEST_PINENTRY") == "1"
    try:
        if sys.stdin is not None and sys.stdin.isatty():
            return True
    except (AttributeError, ValueError):     # a closed or replaced stdin
        pass
    if any(os.environ.get(v) for v in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY")):
        return False
    if sys.platform == "darwin":
        return True
    return bool(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"))


def _auto_unlock_wanted(args, st: CryptState) -> bool:
    """A writer or page reader in a store locked for want of the key unlocks
    it first, when someone can answer the PIN prompt. `_state_refusal` has
    already let through, unlocking nothing, the commands that must never ask:
    `check` (the pre-commit hook), the `hook` shims, `do` and `capture
    --commit/--drop` (the herdr mod's writes, whose refusals promise an
    unchanged store), the contract reads, `day`, `health`, `notify`, `ui`,
    `version` and `encrypt --status`. Left out here: any `--json` read (the mod
    polls them; a prompt per poll is a storm), `where --hook` (the session-start
    hook), `activity --warm` (the post-commit hook's background warm), anything
    git runs (a hook or an alias: git sets GIT_EXEC_PATH for both), and a store
    whose key is here but whose filter cannot run (`--repoint`'s case: no PIN
    fixes it, and a half-finished unlock looks the same, so a person looks)."""
    if st.state != "locked" or not st.needs_key:
        return False
    if getattr(args, "json", False):
        return False
    if (args.cmd == "where" and args.hook) or (args.cmd == "activity" and args.warm):
        return False
    if os.environ.get("GIT_EXEC_PATH"):
        return False
    return _pinentry_can_ask()


def _auto_unlock() -> CryptState:
    """Run `brain encrypt --unlock` (`_encrypt_unlock`, unchanged: gpg's
    pinentry asks for the PIN) under the unlock lock, and return the state
    after it. The state is read again once the lock is held: another command
    may have unlocked meanwhile (carry on, no prompt) or tried and failed (a
    refusal, no second prompt: the person is asked once). The unlock's stdout
    (a line per decrypted file) is counted on stderr instead, so a reader's
    output stays its own. On a refusal that leaves the store locked (a
    cancelled prompt, no key, no card) the caller refuses as it always has;
    one that leaves it otherwise (a file that would not decrypt, past the key
    install) stands with its own message and remedy."""
    with _unlock_lock() as waited:
        st = _crypt_state()
        if st.state != "locked" or not st.needs_key:
            return st
        if waited:
            print("brain: the other command's unlock did not finish", file=sys.stderr)
            return st
        print("brain: store is locked: unlocking it first (`brain encrypt --unlock`; gpg asks "
              "for your PIN)", file=sys.stderr, flush=True)
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                _encrypt_unlock(None)
        except BrainExit:
            after = _crypt_state()
            if after.state == "locked":
                return after
            raise
        n = sum(ln.startswith("decrypted ") for ln in out.getvalue().splitlines())
        print(f"brain: unlocked ({n} file{'s' if n != 1 else ''} decrypted); carrying on",
              file=sys.stderr)
        return _crypt_state()


def _state_refusal(args) -> int | None:
    """§D7's command table, before the command runs: in a locked or plain store
    every writer refuses with the state's message; in a locked one the page
    readers have nothing to read (day and health give the locked document,
    `where --hook` the locked line). A writer or page reader in a store locked
    for want of the key first unlocks it when it may (`_auto_unlock_wanted`),
    and refuses as before when that does not happen or does not work. Every
    command first waits for an unlock another command is finishing
    (`_await_unlock_in_progress`). None: run the command."""
    _await_unlock_in_progress()
    if args.cmd == "do" or (args.cmd == "capture" and (args.commit or args.drop)):
        return None             # these answer a locked or plain store with a refusal document
    if args.cmd in ("init", "clone", "encrypt", "hooks", "hook", "version", "today", "check",
                    "day", "health", "notify", "ui") and not _is_writer(args):
        return None
    if args.cmd == "config" and args.defaults:
        return None
    writer = _is_writer_cmd(args)
    if not writer and _contract_read(args):
        return None             # a contract read answers a locked store with its own document
    if writer and args.cmd in ("commit", "sync"):
        _refuse_test_clock()            # their own first refusal, as before
    st = _crypt_state()
    if st.state not in ("locked", "plain"):
        return None
    if (writer or args.cmd in _PAGE_READERS) and _auto_unlock_wanted(args, st):
        st = _auto_unlock()
        if st.state not in ("locked", "plain"):
            return None             # unlocked: the command carries on
    if writer:
        die(_state_message(st))
    if st.state != "locked" or args.cmd not in _PAGE_READERS:
        return None
    if args.cmd == "where" and args.hook:
        for line in _store_hook_lines(Path(args.dir or os.getcwd())):
            print(line)
        if not st.hooks:
            print(_store_line(_token("hooks", 1, "commit gate not installed — run brain hooks "
                                                 "--install")))
        print(_store_line(_locked_token(st)))
        return 0
    die(_state_message(st))
    return 1


# --------------------------------------------------------------------------
# brain do — a write and its commit as one step (design v21 §3.3, lean)
#
# `brain do <verb>` plans the verb's whole write set first (every path it will
# write or create), refuses when any of it differs from HEAD (another session's
# work is never written over or committed), applies it holding the pre-images in
# memory, commits exactly those paths with the generated message (the hook adds
# the regenerated index and directory files), and on any refusal puts every file
# back and resets the index. The push is deferred out of the hook so the result
# can say how it went. `capture --commit/--drop` and `edit` commit through the
# same steps. Every result is one `brain.write/1` document.
# --------------------------------------------------------------------------

REFUSAL_CODES = ("locked", "plain", "hooks", "busy", "staged", "interrupted", "dirty", "gate",
                 "sign", "commit", "invalid", "not_found", "ambiguous", "done_page",
                 "immutable", "dstask", "internal")
DO_VERBS = ("set", "unset", "done", "tick", "meet", "capture")
# Where a write is refused whatever the verb: raw captures and archives are
# immutable (an inbox capture is added by `capture` and deleted when filed, never edited).
IMMUTABLE_PREFIXES = ("raw/", "log-archive/")


class Refused(Exception):
    """A write that did not happen, and why (a `Refusal` of the contract)."""

    def __init__(self, code: str, message: str, remedy: str | None = None):
        super().__init__(message)
        self.code, self.message, self.remedy = code, message, remedy

    def doc(self) -> dict:
        return {"code": self.code, "message": self.message, "remedy": self.remedy}


def _write_doc(verb: str, argv: list, *, ok: bool, paths=(), regenerated=(), commit=None,
               push=None, refusal: Refused | None = None, notes=(), ids=None) -> dict:
    """`brain.write/1`: every write's result (design v21 §1.13). `ids` names what
    the write created, for a caller that must refer to it (`entry`: the inbox
    entry a capture added; `topic`: the id `tick` takes); null when it made none."""
    return {"schema": _contract("brain.write"), "ok": ok, "verb": verb, "argv": list(argv),
            "paths": list(paths), "regenerated": list(regenerated), "commit": commit,
            "push": push, "refusal": refusal.doc() if refusal else None, "notes": list(notes),
            "ids": dict(ids) if ids else None}


def _captured(fn):
    """`fn()` with its messages held back; a `die` inside becomes a refusal
    (its code when the call site named one, else `invalid`)."""
    with contextlib.redirect_stderr(io.StringIO()):
        try:
            return fn()
        except BrainExit as e:
            raise Refused(e.refusal or "invalid", e.message) from None


def _git_busy() -> str | None:
    """What git is in the middle of (a rebase, a merge, …), or None."""
    gitdir = _git_dir()
    if gitdir is None:
        return "git cannot say where the repository is"
    for name, what in (("rebase-merge", "a rebase"), ("rebase-apply", "a rebase"),
                       ("MERGE_HEAD", "a merge"), ("CHERRY_PICK_HEAD", "a cherry-pick"),
                       ("REVERT_HEAD", "a revert")):
        if (gitdir / name).exists():
            return what
    return None


def _write_preconditions() -> None:
    """Before anything is touched: the store is unlocked and writable, the hooks
    are installed, git is not mid-operation, and nothing is staged."""
    try:
        _refuse_test_clock()
    except BrainExit as e:
        raise Refused("invalid", e.message) from None
    if not _has_store():
        raise Refused("invalid", f"no brain store at {resolved_store()}",
                      "brain init, or brain clone <url>")
    st = _crypt_state()
    if st.state in ("locked", "plain"):
        raise Refused(st.state, _state_message(st), st.remedy)
    if st.state == "off":
        raise Refused("invalid", f"{resolved_store()} is not a git repository")
    problems = _hooks_problems()
    if problems:
        raise Refused("hooks", "commit gate not installed: " + "; ".join(problems),
                      "brain hooks --install")
    busy = _git_busy()
    if busy:
        raise Refused("busy", f"git is in the middle of {busy} in {resolved_store()}",
                      f"finish or abort it with git -C {_store_arg()} status")
    skew = _skew_error(_visible_store_version())
    if skew:
        raise Refused("invalid", skew)
    staged = _nul_names(_git_store("diff", "--cached", "--name-only", "-z").stdout)
    if staged:
        shown = ", ".join(staged[:3]) + (" …" if len(staged) > 3 else "")
        raise Refused("staged", f"other changes are already staged ({shown}): most likely "
                                f"another session is committing, or a write was cut off after "
                                f"it staged",
                      f"retry once that commit is done; if nothing is committing, look with "
                      f"git -C {_store_arg()} status, and unstage with "
                      f"git -C {_store_arg()} reset -q")


def _dirty_in(paths: list) -> list:
    """The paths among `paths` whose working file differs from HEAD (edited,
    deleted, untracked, staged). When git cannot say, every one: a write that
    cannot tell must not go ahead."""
    r = _git_store("--no-optional-locks", "--literal-pathspecs", "status", "--porcelain=v1", "-z",
                   "--no-renames", "--untracked-files=all", "--", *paths)
    if r.state != "ok":
        return sorted(paths)
    return sorted({rec[3:] for rec in r.stdout.split("\0") if len(rec) > 3} & set(paths))


def _gen_snapshot() -> dict:
    """{path: working bytes or None} of the files the pre-commit hook regenerates,
    so a refusal can put back whichever of them the hook rewrote."""
    store = brain_dir()
    out = {}
    for relp in sorted(_generated_files()):
        p = store / relp
        out[relp] = p.read_bytes() if p.is_file() else None
    return out


def _rollback(pre: dict, gen_pre: dict, made_dirs: list, paths: list, keep_working: bool = False):
    """Put the store back as it was: the working files from their pre-images
    (deleting the ones the write created, and the folders it made), the index
    reset to HEAD for the write set and the generated files, the generated files'
    working copies as they were. `keep_working` leaves the write set's working
    files alone (an edit the person may still fix)."""
    store = brain_dir()
    if not keep_working:
        for relp, data in pre.items():
            p = store / relp
            if data is None:
                if p.exists() or p.is_symlink():
                    p.unlink()
            else:
                p.write_bytes(data)
    # What the hook staged for each generated file is what it wrote to the
    # working copy too (it only updates a copy that had no edits of its own).
    # Read it before the reset: a working copy that holds anything else changed
    # during the commit window (another session's write), and stays as it is.
    try:
        hook_wrote = _staged_texts(list(gen_pre))
    except Exception:  # noqa: BLE001 — unknown: put back what this write found
        hook_wrote = None
    reset = _git_store("--literal-pathspecs", "reset", "-q", "HEAD", "--", *paths,
                       *(g for g in gen_pre if g not in paths))
    for relp, data in gen_pre.items():
        p = store / relp
        if data is None or (p.is_file() and p.read_bytes() == data):
            continue
        if hook_wrote is not None and p.is_file():
            try:
                if _read_store(p) != hook_wrote.get(relp):
                    continue
            except Exception:  # noqa: BLE001 — unreadable now: not ours to overwrite
                continue
        p.write_bytes(data)
    if not keep_working:
        for d in sorted(made_dirs, key=lambda x: len(str(x)), reverse=True):
            try:
                d.rmdir()
            except OSError:
                pass
    if reset.state != "ok":
        # the write set is still staged: never report "nothing changed" over that
        raise RuntimeError(f"could not unstage the write set: {_git_failure('reset', reset)}; "
                           f"unstage it with git -C {_store_arg()} reset -q")


def _commit_refusal(r) -> Refused:
    """What a failed `git commit` means: the gate's findings, a signing
    failure, or any other refusal git or a hook gave."""
    text = (r.stderr or "") + (r.stdout or "")
    lines = [ln.rstrip() for ln in text.splitlines()
             if ln.strip() and "clock overridden" not in ln]     # the test clock's notice
    if any(ln.startswith("brain check:") for ln in lines):
        found = [ln[len("error: "):] if ln.startswith("error: ") else ln for ln in lines
                 if ln.startswith(("error: ", "brain check:"))]
        return Refused("gate", "the commit gate refused this change:\n" + "\n".join(found))
    sign = next((ln for ln in lines if "failed to sign" in ln or "signing failed" in ln), None)
    if sign:
        why = next((ln for ln in lines if ln.startswith("gpg:")), sign)
        return Refused("sign", f"the commit could not be signed: {why}",
                       "make the signing key available (plug in the security key, unlock "
                       "gpg-agent), then retry")
    # a hook that crashed prints a traceback: its last line names the error
    first = (lines[-1] if lines and lines[0].startswith("Traceback") else lines[0]) if lines \
        else (r.detail or "git commit failed")
    return Refused(code="commit", message=f"git commit failed: {first.strip()}")


def _commit_staged(paths: list) -> dict:
    """Commit what is staged, which is exactly `paths` (the hook adds the files
    it regenerates), with the generated message and the push deferred. Raises
    Refused; otherwise {"id", "message", "regenerated"}."""
    message = _commit_message(sorted(paths), False)
    # the index holds the write set and, at most, files the hook regenerates:
    # another session's staged file must be neither committed nor mislabelled
    generated = _generated_files()
    staged = _nul_names(_git_store("diff", "--cached", "--name-only", "-z").stdout)
    foreign = [n for n in staged if n not in set(paths) and n not in generated]
    if foreign:
        shown = ", ".join(foreign[:3]) + (" …" if len(foreign) > 3 else "")
        raise Refused("staged", f"other changes were staged while this write ran ({shown}): "
                                f"most likely another session is committing",
                      f"retry once that commit is done; if nothing is committing, look with "
                      f"git -C {_store_arg()} status, and unstage with "
                      f"git -C {_store_arg()} reset -q")
    r = _run(["git", "-C", str(brain_dir()), "commit", "-m", message],
             env={**os.environ, "BRAIN_HOOK_PUSH": "defer"})
    if r.state != "ok":
        raise _commit_refusal(r)
    head = _git_store("rev-parse", "HEAD").stdout.strip()
    names = _nul_names(_git_store("diff-tree", "-r", "--root", "--no-commit-id", "--name-only",
                                  "--no-renames", "-z", head).stdout)
    return {"id": head, "message": message,
            "regenerated": sorted(n for n in names if n not in set(paths) and n in generated)}


def _push_reported() -> dict:
    """`_push_after_commit()`, never raising: the commit happened, so an error in
    the push is a `failed` push, not a failed write."""
    try:
        return _push_after_commit()
    except Exception as e:  # noqa: BLE001
        return {"state": "failed", "detail": f"{type(e).__name__}: {e}"}


def _finish(verb: str, argv: list, paths: list, info: dict, notes: list, ids=None) -> dict:
    """The success document: the commit, then the push (never a refusal, and
    never an error once the commit stands)."""
    push = _push_reported()
    commit_id = info["id"]
    if push["state"] == "ok":
        # a push that found the remote moved rebased the commit: name the one on the branch
        r = _git_store("log", "-1", "--format=%H%x00%s", "HEAD")
        head, _, subject = r.stdout.strip().partition("\0")
        if r.state == "ok" and head and head != commit_id \
                and subject == info["message"].split("\n", 1)[0]:
            commit_id = head
            notes = notes + ["the remote had moved: the commit was rebased onto it, and `commit.id` "
                             "is the rebased commit"]
    return _write_doc(verb, argv, ok=True, paths=paths, regenerated=info["regenerated"],
                      commit={"id": commit_id, "message": info["message"]}, push=push,
                      notes=notes, ids=ids)


def _new_dirs(paths: list) -> list:
    """The folders that do not exist yet above each path (the write will make them)."""
    store = brain_dir()
    out = []
    for relp in paths:
        d = (store / relp).parent
        while d != store and not d.exists():
            out.append(d)
            d = d.parent
    return list(dict.fromkeys(out))


def _write_plan(verb: str, argv: list, plan: Plan, immutable=IMMUTABLE_PREFIXES) -> dict:
    """Apply `plan` and commit it; the store is as before on any refusal."""
    paths = sorted(plan.changes)
    notes = plan.notes + [ln for ln in plan.err if not ln.startswith("unchanged ")]
    if not paths:
        return _write_doc(verb, argv, ok=True, notes=notes + ["nothing to change"])
    for relp in paths:
        if relp.startswith(immutable):
            raise Refused("immutable", f"{relp} is immutable: raw captures and archives are "
                                       f"never edited")
    # what the plan only read counts too: a page another session has edited
    # must not shape what this commit holds
    dirty = _dirty_in(sorted(set(paths) | set(plan.reads)))
    if dirty:
        raise Refused("dirty", f"{dirty[0]} has uncommitted changes (another session, or an "
                               f"edit in progress): commit or discard them first",
                      f"brain commit {shlex.quote(dirty[0])}")
    store = brain_dir()
    pre = {p: (store / p).read_bytes() if (store / p).is_file() else None for p in paths}
    gen_pre = _gen_snapshot()
    made = _new_dirs(paths)
    try:
        _apply_plan(plan)
        _captured(lambda: _git_add(paths))
        info = _commit_staged(paths)
    except BaseException:
        _rollback(pre, gen_pre, made, paths)
        raise
    return _finish(verb, argv, paths, info, notes, plan.ids)


def _parse_verb(argv: list):
    """`argv` (a verb and its arguments) parsed by the CLI's own parser, so a
    verb through `do` takes exactly the arguments it takes on the command line."""
    verb = argv[0]
    rest = argv[1:]
    if verb != "meet":
        rest = ["--", *rest]            # a value may start with a dash
    else:
        # `--topic -1 on headcount` is a topic, not an option: bind the value to its flag
        bound, i = [], 0
        while i < len(rest):
            if rest[i] == "--topic" and i + 1 < len(rest):
                bound.append(f"--topic={rest[i + 1]}")
                i += 2
            else:
                bound.append(rest[i])
                i += 1
        rest = bound
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf):
        try:
            return _build_parser([verb, *rest]).parse_args([verb, *rest])
        except SystemExit:
            lines = [ln for ln in buf.getvalue().splitlines() if ln.strip()]
            why = lines[-1].split("error: ", 1)[-1] if lines else "the arguments do not parse"
            raise Refused("invalid", why) from None


def _plan_for(argv: list) -> Plan:
    verb = argv[0] if argv else ""
    if verb not in DO_VERBS or verb == "capture":
        raise Refused("invalid", f"`{verb or '(none)'}` is not a verb `brain do` runs "
                                 f"({', '.join(v for v in DO_VERBS if v != 'capture')}, "
                                 f"capture --drop)")
    ns = _parse_verb(argv)
    if verb == "set":
        return _captured(lambda: _plan_set(ns.page, ns.field, ns.value))
    if verb == "unset":
        return _captured(lambda: _plan_unset(ns.page, ns.field))
    if verb == "done":
        return _captured(lambda: _plan_done(ns.page))
    if verb == "tick":
        return _captured(lambda: _plan_tick(ns.id))
    if ns.prep or ns.list or ns.series or ns.json or not ns.ref:
        raise Refused("invalid", "`meet` through `do` starts a meeting or adds a topic: "
                                 "name the series, and --date or --topic")
    return _captured(lambda: _plan_meet(ns.ref, ns.date, ns.topic))


def _guarded(verb: str, argv: list, run) -> tuple:
    """(document, exit code) of `run()`: a refusal is exit 1, anything
    unexpected exit 2 (the store was put back by whatever raised it)."""
    try:
        return run(), 0
    except Refused as r:
        return _write_doc(verb, argv, ok=False, refusal=r), 1
    except Exception as e:  # noqa: BLE001 — the contract: a document, exit 2
        print(f"brain {verb}: internal error: {type(e).__name__}: {e}", file=sys.stderr)
        r = Refused("internal", f"{type(e).__name__}: {e}")
        return _write_doc(verb, argv, ok=False, refusal=r), 2


def _show_write(doc: dict, as_json: bool, lines=()) -> None:
    """A write's result: the document, or the lines a person reads."""
    if as_json:
        import json  # noqa: PLC0415
        print(json.dumps(doc, indent=2, ensure_ascii=False))
        return
    if doc["ok"]:
        for ln in lines:
            print(ln)
        if doc["commit"]:
            print(f"committed {doc['commit']['id'][:8]}  {doc['commit']['message']}")
        push = doc["push"]
        if push and push["state"] == "failed":
            print(f"brain: not pushed — {push['detail']} (the commit stands)", file=sys.stderr)
        for note in doc["notes"]:
            print(note, file=sys.stderr)
        return
    ref = doc["refusal"]
    print(f"brain: {ref['message']}", file=sys.stderr)
    if ref["remedy"]:
        print(f"  {ref['remedy']}", file=sys.stderr)


def _do_capture(argv: list) -> dict:
    """`do capture --drop <id>`: the one capture form a button runs (the Drop of
    an inbox entry, and the undo of a capture). A new capture is `brain capture
    --commit`, which the capture dialog runs with its own text."""
    if len(argv) != 3 or argv[1] != "--drop":
        raise Refused("invalid", "`capture` through `do` drops an inbox entry: "
                                 "`capture --drop <entry id>`")
    return _capture_drop(argparse.Namespace(drop=argv[2]))


def cmd_do(args) -> int:
    argv = list(args.argv)
    verb = argv[0] if argv else "do"

    def run():
        _write_preconditions()
        if verb == "capture":
            return _do_capture(argv)
        plan = _plan_for(argv)
        doc = _write_plan(verb, argv, plan)
        run.lines = plan.out
        return doc
    run.lines = []
    doc, code = _guarded(verb, argv, run)
    _show_write(doc, args.json, run.lines)
    return code


# -- capture: one file, committed alone ---------------------------------------

def _capture_body(text: str) -> str:
    """The person's text as typed: its inner whitespace and line breaks kept,
    only the whitespace around the whole text dropped."""
    body = text.replace("\r\n", "\n").strip()
    if not body:
        die("nothing to capture (empty input)", refusal="invalid")
    return body


def _about_link(path: Path) -> str:
    """`[[stem]]` for a page, `[[path]]` when its stem is not unique."""
    stem = slug_of(path)
    return f"[[{stem if stem not in _dup_stems() else rel(path)[:-3]}]]"


# A generated region (a meeting's Promises) lists tasks; it is not where one came from.
_GENERATED_REGION = re.compile(r"<!-- BEGIN generated:.*?<!-- END generated -->", re.DOTALL)
# A task named by its uuid, whole or its first eight hex digits (as the Promises region
# writes it). A short id (`dstask:6`) is not read: dstask reuses those.
_TASK_MENTION = re.compile(r"dstask:([0-9a-fA-F]{8}[0-9a-fA-F-]*)")


def _task_mentions(pages: list) -> list:
    """(page, uuid prefix, line or None) for every mention of a task by uuid in a
    page's body (outside generated regions) or its `links` (line None), in page
    order. Read once per command; `_task_context` matches tasks against it."""
    out = []
    for p in pages:
        links = p.fields.get("links") or []
        for link in (links if isinstance(links, list) else [links]):
            out += [(p, m.group(1).lower(), None) for m in _TASK_MENTION.finditer(str(link))]
        for ln in _GENERATED_REGION.sub("", p.body or "").split("\n"):
            out += [(p, m.group(1).lower(), ln) for m in _TASK_MENTION.finditer(ln)]
    return out


def _mention_line(line: str | None) -> str | None:
    """The words of the line that mentions a task: the list marker, checkbox and
    the `dstask:` reference itself dropped, whitespace collapsed, at most 200
    characters; None when nothing is left."""
    if line is None:
        return None
    text = _TASK_MENTION.sub("", line)
    text = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?", "", text)
    text = re.sub(r"[(\[]\s*[)\]]", "", " ".join(text.split())).strip(" ,;:—-")
    return (text[:199] + "…" if len(text) > 200 else text) or None


def _task_context(t: dict, mentions: list, index: "_RefIndex", sensitive) -> dict:
    """A task's context from the store, since dstask holds only a summary and tags:
    `project`, the page its dstask `project:` names (a PageRef, null without one
    single match); `sources`, each page that mentions the task (one entry per page:
    its PageRef, its own date (a `date` field, else a dated file name's, as a
    meeting's or an event note's) or null, and the first
    mentioning line's words), dated ones newest first, then by path; `created`, the
    task's creation date."""
    uuid = str(t.get("uuid") or "").lower()
    project = str(t.get("project") or "")
    hit = index.resolve(project) if project else None
    by_page = {}
    for p, prefix, line in mentions:
        if uuid and uuid.startswith(prefix):
            r = rel(p.path)
            if r not in by_page or (by_page[r][1] is None and line is not None):
                by_page[r] = (p, line)
    sources = []
    for r, (p, line) in by_page.items():
        date = str(p.fields.get("date") or "")
        sources.append({"page": _page_ref_json(p, r in sensitive),
                        "date": date if is_valid_date(date) else _meeting_date(p),
                        "line": _mention_line(line)})
    sources.sort(key=lambda s: s["page"]["path"])
    sources.sort(key=lambda s: s["date"] or "", reverse=True)
    return {"project": None if hit is None else _page_ref_json(hit, rel(hit.path) in sensitive),
            "sources": sources, "created": _task_date(t.get("created"))}


def _task_project_page(item: str) -> Path | None:
    """The page of the project a dstask task (`dstask:<uuid>`) belongs to: the
    page whose stem is the task's `project:`. None when dstask cannot say, the
    task has no project, or no single page carries that name."""
    uuid = item[len("dstask:"):]
    cfg, _ = _state_config()
    read = _dstask_read(cfg)
    task = next((t for t in read.tasks if str(t.get("uuid")) == uuid), None)
    project = str((task or {}).get("project") or "")
    if not project:
        return None
    hit = _RefIndex([p for p in _pages_at("worktree") if p.has_fm]).resolve(project)
    return hit.path if hit is not None else None


def _capture_file(text: str, about: str | None, module: str | None = None,
                  item: str | None = None, from_view: str | None = None) -> dict:
    """The inbox capture for `text`: {"path": store-relative, "content", "id",
    "stamp"}. Frontmatter (`captured` from the clock, then `about` as a link,
    `item`, `from` and `module` when given), then the text as typed. `about`
    (a page ref) and `module` (a store module whose `[capture] template` shapes
    the text) exclude each other. A dstask `item` with no `about` is about its
    project's page when one carries that name."""
    body = _capture_body(text)
    if about and module:
        die("give --about or --module, not both", refusal="invalid")
    for flag, value, pattern in (("--item", item, _INBOX_ITEM), ("--from", from_view, _INBOX_FROM)):
        if value is not None and not pattern.fullmatch(value):
            die(f"{flag} '{value}' is not a valid value", refusal="invalid")
    link = None
    if module:
        body = _module_capture_text(module, body)
    elif about:
        link = _about_link(resolve_page(about))
    elif item and item.startswith("dstask:"):
        page = _task_project_page(item)
        link = _about_link(page) if page is not None else None
    return _inbox_render(_now(), body, link, item, from_view, module)


def _inbox_render(when: datetime.datetime, body: str, link: str | None = None,
                  item: str | None = None, from_view: str | None = None,
                  module: str | None = None) -> dict:
    """The capture file for `body`, captured at `when`: {"path", "content", "id",
    "stamp"}. The one place a capture's bytes are decided (`capture` and the
    v21 -> v22 migration both come here)."""
    stamp = when.strftime("%Y-%m-%d %H:%M")
    head = [f"captured: {stamp}"]
    if link:
        head.append(f"about: {_emit_scalar(link)}")
    for key, value in (("item", item), ("from", from_view), ("module", module)):
        if value:
            head.append(f"{key}: {_emit_scalar(value)}")
    content = "---\n" + "\n".join(head) + "\n---\n" + body + "\n"
    eid = _inbox_id(content)
    return {"path": f"{INBOX_DIR}/{when.strftime('%Y-%m-%d-%H%M')}-{eid}.md", "content": content,
            "id": eid, "stamp": stamp}


def _title_file(text: str, about: str | None, title: str) -> tuple:
    """(store-relative path, content) of a named raw capture `raw/<date>-<title>.md`:
    the text as given, behind an `about` link when there is one. Not an inbox
    capture: nothing files it, and a digest may pin it by hash."""
    body = text if text.endswith("\n") else text + "\n"
    if about:
        body = f"---\nabout: {_emit_scalar(_about_link(resolve_page(about)))}\n---\n" + body
    return f"raw/{today()}-{title}.md", body


_TITLE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def _capture_commit(args) -> dict:
    argv = ["capture", *(["--about", args.about] if args.about else []),
            *(["--item", args.item] if args.item else []),
            *(["--from", args.from_view] if args.from_view else []),
            *(["--module", args.module] if args.module else []),
            *(["--title", args.title] if args.title is not None else []), "--commit"]
    if args.title == "":
        raise Refused("invalid", "--title needs a file name: letters, digits, dots, dashes and "
                                 "underscores")
    if args.text_opt is not None and args.text:
        raise Refused("invalid", "give the text once: as the argument or as --text")
    text = args.text_opt if args.text_opt is not None else args.text
    if text == "-":
        text = sys.stdin.read()
    if not text or not text.strip():
        raise Refused("invalid", "nothing to capture (empty input)")
    if args.title is not None:
        if args.module or args.item or args.from_view:
            raise Refused("invalid", "--module, --item and --from go with an inbox capture, not a "
                                     "named raw file")
        if not _TITLE_RE.fullmatch(args.title):
            raise Refused("invalid", f"'{args.title}' is not a file name: letters, digits, dots, "
                                     f"dashes and underscores")
        _write_preconditions()
        relp, content = _captured(lambda: _title_file(text, args.about, args.title))
        target = brain_dir() / relp
        if target.exists():
            raise Refused("immutable", f"{relp} already exists (raw captures are immutable)")
        plan = Plan("capture")
        plan.put(target, content)
        return _write_plan("capture", argv, plan, immutable=("log-archive/",))
    _write_preconditions()
    cap = _captured(lambda: _capture_file(text, args.about, args.module, args.item,
                                          args.from_view))
    target = brain_dir() / cap["path"]
    if target.exists():
        raise Refused("immutable", f"{cap['path']} already exists: the same capture in the same "
                                   f"minute (raw captures are immutable)")
    plan = Plan("capture")
    plan.put(target, cap["content"])
    plan.notes.append(f"entry {cap['id']}")
    plan.ids = {"entry": cap["id"], "path": cap["path"]}
    return _write_plan("capture", argv, plan, immutable=("log-archive/",))


def _capture_drop(args) -> dict:
    """Delete one committed inbox capture, in a commit of its own."""
    eid = args.drop
    argv = ["capture", "--drop", eid]
    if not _INBOX_ID.fullmatch(eid):
        raise Refused("invalid", f"'{eid}' is not an inbox capture id (e- and eight hex digits, "
                                 f"as `brain inbox --json` gives them)")
    _write_preconditions()
    store = brain_dir()
    hits = [f for f in _inbox_names() if f.name.endswith(f"-{eid}.md")]
    if not hits:
        raise Refused("not_found", f"no inbox capture {eid}: it was already filed or removed")
    if len(hits) > 1:
        raise Refused("ambiguous", f"{len(hits)} inbox files carry the id {eid}")
    relp = rel(hits[0])
    dirty = _dirty_in([relp])
    if dirty:
        raise Refused("dirty", f"{relp} has uncommitted changes (another session is filing it, "
                               f"or it is not committed yet): commit or discard them first",
                      f"brain commit {shlex.quote(relp)}")
    pre = {relp: _read_store(hits[0], binary=True)}
    gen_pre = _gen_snapshot()
    try:
        r = _git_store("--literal-pathspecs", "rm", "-q", "--", relp)
        if r.state != "ok":
            raise Refused(code="commit", message=f"git rm {relp}: {_git_failure('rm', r)}")
        info = _commit_staged([relp])
    except BaseException:
        (store / relp).parent.mkdir(parents=True, exist_ok=True)   # git rm took an emptied folder
        _rollback(pre, gen_pre, [], [relp])
        raise
    return _finish("capture", argv, [relp], info, [f"dropped {eid}"],
                   {"entry": eid, "path": relp})


def _run_capture_write(args) -> int:
    argv = ["capture", "--drop", args.drop] if args.drop else ["capture", "--commit"]
    doc, code = _guarded("capture", argv,
                         lambda: _capture_drop(args) if args.drop else _capture_commit(args))
    shown = []
    if doc["ok"] and doc["paths"]:
        shown = [f"{doc['paths'][0]} ← {doc['notes'][0]}" if doc["notes"] else doc["paths"][0]]
    _show_write(doc, args.json, shown)
    return code


# -- edit: a body edit in the person's editor, then gate and commit ---------------

_NVIM = "@nvim@"


def _editor() -> list:
    """The editor command: $VISUAL, $EDITOR, `nvim` from PATH, the build's own
    nvim, else vi."""
    for var in ("VISUAL", "EDITOR"):
        if os.environ.get(var, "").strip():
            return shlex.split(os.environ[var])
    found = shutil.which("nvim")
    if found:
        return [found]
    return [_NVIM] if not _NVIM.startswith("@") else ["vi"]


def _ask(prompt: str, choices: str, default: str) -> str:
    """One letter from the terminal (EOF gives `default`)."""
    while True:
        print(prompt, end="", file=sys.stderr, flush=True)
        line = sys.stdin.readline()
        if not line:
            print(file=sys.stderr)
            return default
        answer = line.strip().lower()[:1]
        if answer in choices:
            return answer


def cmd_edit(args) -> int:
    path = resolve_page(args.ref)
    relp = rel(path)
    try:
        _write_preconditions()
    except Refused as r:
        die(r.message + (f" ({r.remedy})" if r.remedy else ""))
    if relp.startswith(IMMUTABLE_PREFIXES):
        die(f"{relp} is immutable: raw captures and archives are never edited")
    if _dirty_in([relp]) and _ask(
            f"{relp} has uncommitted changes from elsewhere: [c]ontinue editing them, [a]bort? ",
            "ca", "a") != "c":
        die("aborted: nothing changed")
    store = brain_dir()
    try:
        head = _head_text(relp)
    except NotInHead:
        head = None
    except GitReadError as e:
        die(f"cannot read {relp} as HEAD records it ({e}): nothing changed")
    editor = _editor()
    first = True
    while True:
        before = path.read_bytes()
        r = _run([*editor, str(path)], inherit=True)
        if r.state != "ok":
            die(f"the editor ({editor[0]}) did not finish ({r.detail}): nothing committed")
        if first and path.read_bytes() == before:
            print(f"{relp}: no changes")
            return 0
        first = False
        gen_pre = _gen_snapshot()
        ours = False                # staged by this edit: only then is there anything to unstage
        try:
            _write_preconditions()
            ours = True
            _captured(lambda: _git_add([relp]))
            info = _commit_staged([relp])
        except Refused as ref:
            if ours:
                _rollback({}, gen_pre, [], [relp], keep_working=True)
            print(f"brain: {ref.message}", file=sys.stderr)
            if ref.remedy:
                print(f"  {ref.remedy}", file=sys.stderr)
            answer = _ask("[e]dit again, [k]eep uncommitted, [r]estore from HEAD? ", "ekr", "k")
            if answer == "e":
                continue
            if answer == "r":
                if head is None:
                    print(f"{relp} is not in HEAD: nothing to restore; it stays as it is",
                          file=sys.stderr)
                else:
                    path.write_text(head, encoding="utf-8")
                    print(f"{relp}: restored from HEAD", file=sys.stderr)
            return 1
        push = _push_reported()
        print(f"{relp}: committed {info['id'][:8]}  {info['message']}")
        if push["state"] == "failed":
            print(f"brain: not pushed — {push['detail']} (the commit stands)", file=sys.stderr)
        return 0



def _installed() -> bool:
    """This CLI is the one Nix installed (its file lives in the Nix store)."""
    return Path(__file__).resolve().as_posix().startswith("/nix/store/")


# Commands that neither write nor cache anything, whatever store they read.
_READ_ONLY = frozenset({"today", "q", "links", "check", "config", "where", "hook", "ui", "inbox"})


def _apply_store_flag(store: str | None) -> None:
    """`--store PATH`: this run's store, exactly as BRAIN_DIR would set it (and
    in BRAIN_DIR, so the git hooks and any other child see it too). Given with a
    BRAIN_DIR that names another store, --store wins, with a warning."""
    if store is None:
        return
    if not store.strip():
        die("--store needs a path")
    path = os.path.abspath(os.path.expanduser(store))
    env = os.environ.get("BRAIN_DIR")
    if env and _store_key(os.path.abspath(env)) != _store_key(path):
        print(f"warning: --store {path} wins over BRAIN_DIR={env}", file=sys.stderr)
    os.environ["BRAIN_DIR"] = path


def _real_store_guard(args) -> None:
    """Never reach the owner's real store by accident: with neither --store nor
    BRAIN_DIR (main() turns --store into BRAIN_DIR before this runs), a command
    that writes or caches is refused while BRAIN_TEST is set (a test or an
    acceptance run whose setup failed) or when this is not the installed CLI (a
    checkout), unless BRAIN_ALLOW_REAL_STORE=1."""
    if os.environ.get("BRAIN_DIR") or os.environ.get("BRAIN_ALLOW_REAL_STORE") == "1":
        return
    if args.cmd in _READ_ONLY or (args.cmd == "version" and not args.stamp) \
            or (args.cmd == "encrypt" and args.status) \
            or (args.cmd == "hooks" and not args.install) \
            or (args.cmd in ("init", "clone") and args.dir):
        return
    why = ("BRAIN_TEST is set" if os.environ.get("BRAIN_TEST")
           else f"this CLI is not the installed one ({Path(__file__).resolve()})"
           if not _installed() else None)
    if why:
        die(f"refusing `{args.cmd}` on the default store {brain_dir()}: neither --store nor "
            f"BRAIN_DIR is set and {why} — pass --store (or set BRAIN_DIR) to the store you "
            f"mean, or BRAIN_ALLOW_REAL_STORE=1 for the real one")


def _verb_in(argv: list) -> str | None:
    """The word argparse will take as the verb of `argv`, when that is certain:
    only `--store PATH` (or `--store=PATH`, or an abbreviation of it) before
    it. None for anything else before a verb (help, another option, `--`) or
    no verb at all."""
    i = 0
    while i < len(argv):
        name, eq, _ = argv[i].partition("=")
        if len(name) > 2 and "--store".startswith(name):
            i += 1 if eq else 2
            continue
        return None if argv[i].startswith("-") else argv[i]
    return None


class _Unbuilt:
    """The parser of a verb this run does not use: it takes every call the
    real one would (arguments, groups, defaults) and keeps none of them."""

    def __init__(self, **_kwargs):
        pass

    def __getattr__(self, _name):
        return lambda *_a, **_k: self


def _build_parser(argv: list | None = None) -> argparse.ArgumentParser:
    """The CLI's parser. Given the `argv` it will parse, only the verb that
    argv names gets its real subparser (building all ~45 is most of a call's
    start-up); the others are registered by name and help alone, which is all
    the top-level help, usage and "invalid choice" error read. Without argv,
    or when the verb is not certain (`_verb_in`), every subparser is built."""
    p = argparse.ArgumentParser(prog="brain", description=__doc__.splitlines()[0])
    p.add_argument("--store", metavar="PATH",
                   help="the store for this run (before the verb), as BRAIN_DIR sets it; "
                        "wins over BRAIN_DIR")
    sub = p.add_subparsers(dest="cmd", required=True)
    verb = _verb_in(argv) if argv is not None else None
    if verb is not None:
        real_add_parser = sub.add_parser

        def add_parser(name, **kwargs):
            if name == verb:
                return real_add_parser(name, **kwargs)
            # argparse's own registration (choice, help) with a stand-in
            # parser class (`_parser_class`: argparse's, stable since 2.7)
            real_class, sub._parser_class = sub._parser_class, _Unbuilt
            try:
                return real_add_parser(name, **kwargs)
            finally:
                sub._parser_class = real_class
        sub.add_parser = add_parser

    c = sub.add_parser("check", help="validate frontmatter (the gate)")
    c.add_argument("paths", nargs="*")
    c.add_argument("--staged", action="store_true", help="only git-staged pages")
    c.add_argument("--strict", action="store_true",
                   help="treat warnings as errors — including the whole-store "
                        "state-reading report the gate only applies to new lines")
    c.add_argument("--commit-msg", metavar="FILE",
                   help="G6 only: the commit message in FILE is a generated one (the "
                        "commit-msg hook)")
    c.add_argument("--pre-push", nargs=2, metavar=("REMOTE", "URL"),
                   help="P1: what git's pre-push lines on stdin would send (the pre-push hook)")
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
    mv.add_argument("dest", nargs="?", help="<bucket>/<slug> (e.g. archive/foo); .md optional")
    mv.add_argument("--neutral", action="store_true",
                    help="give a sensitive page with a readable stem a fresh neutral ID "
                         "(a series' meeting pages follow it)")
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
    q.add_argument("--due-within", type=_days_arg, metavar="DAYS",
                   help="dated today through DAYS from now (a due date or an unticked "
                        "dated milestone), soonest first; overdue and done are left out")
    q.add_argument("--attention", choices=ATTENTIONS)
    q.add_argument("--stale", type=_days_arg, default=None, metavar="DAYS",
                   help="live work with no activity for more than DAYS (the activity clock: "
                        "body, status and log, not stamps; add --all for every kind)")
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
    rv.add_argument("--stale", type=int, default=None, metavar="DAYS",
                    help="gone-quiet threshold for every page, overriding brain.toml and "
                         "the pages' own `quiet_days` (default: each page's own)")
    rv.add_argument("--log", type=int, default=5, metavar="N",
                    help="how many log entries to show (default 5)")
    rv.add_argument("--json", action="store_true")
    rv.set_defaults(func=cmd_review)

    n = sub.add_parser("new", help="create a schema-perfect page")
    n.add_argument("kind", choices=KINDS)
    n.add_argument("slug", nargs="?",
                   help="page slug; may carry subdirectories (scripts/deploy). Omitted for a "
                        "sensitive page, which gets a neutral ID")
    n.add_argument("--title")
    n.add_argument("--status", choices=STATUSES)
    n.add_argument("--attention", choices=ATTENTIONS)
    n.add_argument("--summary")
    n.add_argument("--next", help="the single next concrete move")
    n.add_argument("--due")
    n.add_argument("--horizon", choices=HORIZONS,
                   help="goals only: how far ahead the goal reaches (default quarter)")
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
    shape.add_argument("--series", action="store_true",
                       help="a recurring 1:1 or group meeting (resource + tags:[series]; "
                            "a neutral ID; needs --with)")
    shape.add_argument("--perf-review", action="store_true", dest="perf_review",
                       help="a performance review (resource + tags:[perf-review]; with "
                            "--subject <person> a neutral ID)")
    shape.add_argument("--evidence", action="store_true",
                       help="an evidence page (resource + tags:[evidence]; with "
                            "--subject <person> a neutral ID)")
    n.add_argument("--with", dest="with_", metavar="PERSON[,PERSON]",
                   help="--series: the person pages the meeting is with")
    n.add_argument("--cadence", help="--series: how often it meets (Nd, Nw, Nm)")
    n.add_argument("--grace-days", dest="grace_days", type=int,
                   help="--series: days it may run past its next meeting")
    n.add_argument("--dstask-tag", dest="dstask_tag",
                   help="--series: the dstask tag its promises are collected under")
    n.add_argument("--subject", help="--perf-review/--evidence: the person page it is about "
                                     "(absent: yourself)")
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

    tk = sub.add_parser("tick", help="tick a dated milestone or a meeting topic by its id")
    tk.add_argument("id", help="<page>#m-<date>-<hash> (a milestone) or "
                               "<meeting page>#<date>#<hash> (a topic), as day, page and "
                               "meet --prep give them")
    tk.set_defaults(func=cmd_tick)

    nm = sub.add_parser("normalize", help="repair-on-drift in place")
    nm.add_argument("paths", nargs="*")
    nm.set_defaults(func=cmd_normalize)

    cp = sub.add_parser("capture", help="write one file under raw/inbox/ (or '-' from stdin); "
                                        "--commit commits only that file, --drop deletes one")
    cp.add_argument("text", nargs="?", help="the capture, or '-' to read stdin")
    cp.add_argument("--text", dest="text_opt", metavar="TEXT",
                    help="the capture as an option (for a caller that cannot use stdin)")
    cp.add_argument("--title", metavar="SLUG",
                    help="write raw/YYYY-MM-DD-SLUG.md instead of an inbox capture (a source "
                         "file a digest may pin; --about is its only other option)")
    cp.add_argument("--about", metavar="REF",
                    help="the page the capture is about: written as `about: [[<page>]]`")
    cp.add_argument("--item", metavar="ID",
                    help="the exact item it was captured on (a day or page item id, such as "
                         "dstask:<uuid>, a milestone or a topic id); a dstask task with a "
                         "project page is also about that page")
    cp.add_argument("--from", dest="from_view", metavar="VIEW",
                    help="the view it was captured from (a view id or module:<name>)")
    cp.add_argument("--module", metavar="NAME",
                    help="put the text through the store module's [capture] template")
    cp.add_argument("--commit", action="store_true",
                    help="commit the capture alone (other sessions' uncommitted files stay "
                         "uncommitted), with a generated message")
    cp.add_argument("--drop", metavar="ID",
                    help="delete the committed inbox capture ID (as `brain inbox --json` gives "
                         "it) and commit that alone")
    cp.add_argument("--json", action="store_true",
                    help="with --commit or --drop: the result as brain.write/1")
    cp.set_defaults(func=cmd_capture)

    do = sub.add_parser("do", help="a write and its commit as one step: set, unset, done, "
                                   "tick, meet (--json: brain.write/1)")
    do.add_argument("--json", action="store_true", help="print brain.write/1")
    do.add_argument("argv", nargs=argparse.REMAINDER,
                    help="the verb and its arguments, as on the command line")
    do.set_defaults(func=cmd_do)

    ed = sub.add_parser("edit", help="edit a page in your editor, then gate and commit it")
    ed.add_argument("ref")
    ed.set_defaults(func=cmd_edit)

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

    dy = sub.add_parser("day", help="the daily view: what to pick up, and what is owed, due "
                                    "or over its limit (read-only; never fetches)")
    dy.add_argument("--json", action="store_true", help="the brain.day/1 document")
    dy.add_argument("--full", action="store_true", help="every section, not just the pick list")
    dy.add_argument("--no-dstask", action="store_true", help="do not read dstask")
    dy.set_defaults(func=cmd_day)

    pg = sub.add_parser("pages", help="every page with its status, dates and quietness (the "
                                      "Browse and People views); --json is brain.pages/1")
    pg.add_argument("--kind", choices=KINDS)
    pg.add_argument("--tag")
    pg.add_argument("--under", metavar="PAGE", help="only the pages below PAGE")
    pg.add_argument("--json", action="store_true")
    pg.set_defaults(func=cmd_pages)

    pw = sub.add_parser("page", help="one page's working view: facts, chain, milestones, tasks, "
                                     "backlinks and its body; --json is brain.page/1")
    pw.add_argument("ref")
    pw.add_argument("--json", action="store_true")
    pw.set_defaults(func=cmd_page)

    ib = sub.add_parser("inbox", help="the files of raw/inbox/ and the raw captures nothing "
                                      "digests; --json is brain.inbox/1")
    ib.add_argument("--json", action="store_true")
    ib.set_defaults(func=cmd_inbox)

    mo = sub.add_parser("module", help="the store's own views (modules/<name>.toml): list them, "
                                       "or one module's items; --json is brain.modules/1 or "
                                       "brain.module/1")
    mo.add_argument("name", nargs="?", help="the module (the file name without .toml)")
    mo.add_argument("--list", action="store_true", help="every module and whether it validates")
    mo.add_argument("--month", metavar="YYYY-MM", help="a calendar module's month")
    mo.add_argument("--json", action="store_true")
    mo.set_defaults(func=cmd_module)

    ui = sub.add_parser("ui", help="the brain space's handshake: this store's views (and why "
                                   "others are hidden), the session argv, hand-off texts")
    ui.add_argument("--json", action="store_true", help="brain.ui/1")
    ui.set_defaults(func=cmd_ui)

    h = sub.add_parser("health",
                       help="store vitals and workload tokens; exit 1 when something needs "
                            "attention (2 on an internal error)")
    h.add_argument("--stale", type=int, default=None, metavar="DAYS",
                   help="gone-quiet threshold for every page, overriding brain.toml and "
                        "the pages' own `quiet_days` (default: each page's own)")
    h.add_argument("--no-fetch", action="store_true",
                   help="skip the remote ahead/behind check's fetch")
    h.add_argument("--json", action="store_true", help="the brain.health/1 document")
    h.add_argument("--class", dest="cls", choices=("store", "workload"),
                   help="only tokens of this class")
    out_mode = h.add_mutually_exclusive_group()
    out_mode.add_argument("--hook", action="store_true",
                          help="the SessionStart text: store lines, one Workload line, the "
                               "PERSONAL.md pointer")
    out_mode.add_argument("--notify", action="store_true",
                          help="every token, workload first, for a notification (with "
                               "notify.repeat = change: only when a token or a count "
                               "changed, new ones marked `new:`)")
    h.set_defaults(func=cmd_health)

    nt = sub.add_parser("notify",
                        help="the notification schedule: --claim says whether a slot is due "
                             "(exit 0 and claims it, 3 not due or disabled, 1 error)")
    nt_mode = nt.add_mutually_exclusive_group(required=True)
    nt_mode.add_argument("--claim", action="store_true",
                         help="exit 0 and claim the slot when one is due, 3 when none is")
    nt_mode.add_argument("--status", action="store_true",
                         help="the schedule, the last claimed slot and the next one")
    nt.set_defaults(func=cmd_notify)

    ac = sub.add_parser("activity", help="each page's last activity (body, status or log; "
                                         "never a stamp) and its evidence")
    ac.add_argument("--warm", action="store_true",
                    help="build the activity cache in full (no time budget)")
    ac.add_argument("--json", action="store_true")
    ac.set_defaults(func=cmd_activity)

    cg = sub.add_parser("config", help="the effective settings and where each comes from")
    cg.add_argument("--page", metavar="PAGE",
                    help="the resolution chain of one page's settings")
    cg.add_argument("--json", action="store_true")
    cg.add_argument("--defaults", action="store_true",
                    help="print the commented scaffold templates/brain.toml is made from")
    cg.add_argument("--check", action="store_true",
                    help="validate brain.toml and local.toml: exit 1 on any error")
    cg.set_defaults(func=cmd_config)

    mt = sub.add_parser("meet", help="a meeting of a 1:1 or group series: create or refresh its "
                                     "page (open topics carried, promises listed)")
    mt.add_argument("ref", nargs="?", help="a series ID, or the person a 1:1 series is with")
    mt.add_argument("--date", metavar="YYYY-MM-DD|today",
                    help="the meeting's date (default: today; with --topic, the next meeting)")
    mt.add_argument("--topic", metavar="TEXT",
                    help="add a topic to the series' next meeting (the earliest planned page, "
                         "else the date its cadence gives; created when it does not exist)")
    mode = mt.add_mutually_exclusive_group()
    mode.add_argument("--prep", action="store_true",
                      help="read only: last and next, open topics, promises, last decisions")
    mode.add_argument("--list", action="store_true",
                      help="read only: the series' meetings, newest first")
    mode.add_argument("--series", action="store_true",
                      help="read only: every series, with where each stands")
    mt.add_argument("--json", action="store_true", help="with --series, --prep or --list: "
                    "the document (brain.series/1, brain.prep/1, brain.meetings/1)")
    mt.set_defaults(func=cmd_meet)

    ev = sub.add_parser("evidence", help="prepend one evidence line to a person's (or your own) "
                                        "evidence page")
    ev.add_argument("words", nargs="*", metavar="[SUBJECT] TEXT",
                    help="[person] and the line's text; the subject is a person page, absent "
                         "means yourself")
    ev.add_argument("--page", metavar="REF", help="the page the line points at")
    ev.add_argument("--from", dest="from_", metavar="PERSON",
                    help="who said it or reported it")
    ev.add_argument("--date", metavar="YYYY-MM-DD", help="the date of the event (default: today)")
    ev.add_argument("--list", action="store_true",
                    help="read only: the subject's evidence lines, newest first")
    ev.add_argument("--json", action="store_true", help="with --list: brain.evidence/1")
    ev.set_defaults(func=cmd_evidence)

    pf = sub.add_parser("perf", help="assemble a performance review's evidence (--write puts it "
                                    "on the page), or create the next review page (--new)")
    pf.add_argument("ref", nargs="?", help="the review page; with --new, the person (absent: you)")
    pf.add_argument("--write", action="store_true",
                    help="replace the page's generated Evidence region (refuses a done review)")
    pf.add_argument("--json", action="store_true")
    pf.add_argument("--list", action="store_true",
                    help="read only: every subject's reviews, evidence and cycle (brain.reviews/1 "
                         "with --json)")
    pf.add_argument("--new", action="store_true",
                    help="create the review page the declared cycle asks for")
    pf.set_defaults(func=cmd_perf)

    tg = sub.add_parser("tag", help="add and remove tags: brain tag PAGE +a -b")
    tg.add_argument("page")
    tg.add_argument("changes", nargs=argparse.REMAINDER, help="+tag to add, -tag to remove")
    tg.set_defaults(func=cmd_tag)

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
    cm.add_argument("--paths-from-stdin", action="store_true",
                    help="read NUL-separated store-relative paths from stdin and make one "
                         "commit of them (the first commit of a new store)")
    cm.set_defaults(func=cmd_commit)

    hk = sub.add_parser("hooks", help="install or verify the store's commit hooks")
    hk.add_argument("--install", action="store_true",
                    help="write the hook shims and pin the store's core.hooksPath")
    hk.add_argument("--check", action="store_true",
                    help="verify only (the default): exit 1 when git would not run them")
    hk.set_defaults(func=cmd_hooks)

    ho = sub.add_parser("hook", help="what git's hooks run (called by the installed shims)")
    ho.add_argument("name", help="pre-commit, commit-msg, pre-push or post-commit")
    ho.add_argument("rest", nargs="*", help="the hook's own arguments from git")
    ho.set_defaults(func=cmd_hook)

    ini = sub.add_parser("init", help="create a new, encrypted store from the template "
                                      "(no commit)")
    ini.add_argument("dir", nargs="?", help="where (default: --store, else $BRAIN_DIR, else brain in your home "
                          "folder)")
    ikey = ini.add_mutually_exclusive_group()
    ikey.add_argument("--gpg-key", metavar="ID",
                      help="the GPG key the store key is encrypted to (default: git's "
                           "user.signingkey); resolved to its primary fingerprint")
    ikey.add_argument("--no-gpg", action="store_true",
                      help="a symmetric key only (tests, or a key you export yourself)")
    ini.set_defaults(func=cmd_init)

    cl = sub.add_parser("clone", help="clone a store, install its hooks, then unlock it "
                                      "(--key-file) or say how")
    cl.add_argument("url")
    cl.add_argument("dir", nargs="?", help="where (default: --store, else $BRAIN_DIR, else brain in your home "
                          "folder)")
    cl.add_argument("--key-file", metavar="F", help="unlock with this exported git-crypt key")
    cl.set_defaults(func=cmd_clone)

    en = sub.add_parser("encrypt", help="the store's encryption: state, unlock, lock, key "
                                        "check, filter re-point")
    en_mode = en.add_mutually_exclusive_group(required=True)
    en_mode.add_argument("--status", action="store_true",
                         help="unlocked, locked or plain, why, and the remedy")
    en_mode.add_argument("--unlock", action="store_true",
                         help="install the hooks, unlock (GPG, or --key-file), point the "
                              "filter at git-crypt, decrypt working files left encrypted")
    en_mode.add_argument("--lock", action="store_true",
                         help="git-crypt lock (refused while the textconv cache is on)")
    en_mode.add_argument("--verify-key", action="store_true",
                         help="decrypt the recipient's key file with gpg and compare it with "
                              "this checkout's key")
    en_mode.add_argument("--repoint", action="store_true",
                         help="point the filter at this CLI's git-crypt (when a key is here)")
    en.add_argument("--deep", action="store_true",
                    help="with --status: every blob of every ref is ciphertext that decrypts "
                         "or a fixed file, every message generated (exit 1 on any finding)")
    en.add_argument("--json", action="store_true", help="with --status")
    en.add_argument("--key-file", metavar="F", help="with --unlock: an exported key")
    en.set_defaults(func=cmd_encrypt)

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

    return p


def main() -> int:
    argv = sys.argv[1:]
    args = _build_parser(argv).parse_args(argv)
    _apply_store_flag(args.store)
    _clock()  # validate the test clock and announce an override once, up front
    _real_store_guard(args)
    refusal = _state_refusal(args)
    if refusal is not None:
        return refusal
    try:
        return args.func(args)
    except StoreLocked as e:
        die(f"{rel(e.path)} is still ciphertext — run `brain encrypt --unlock` (needs your "
            f"GPG key)")


if __name__ == "__main__":
    sys.exit(main())

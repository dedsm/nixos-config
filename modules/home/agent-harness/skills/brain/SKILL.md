---
name: brain
description: >
  Personal tracking store ("second brain"), by default at ~/brain — a local, git-backed markdown knowledge
  base tracking the status and narrative of goals, projects, initiatives, and other
  ongoing work, usable from any session in any repo or none. Use whenever the user wants to
  CAPTURE info ("track this", "remember", "note that", "log this"), QUERY state ("what's the state
  of X", "what am I tracking", "status of <project>", "what did I work on this quarter"), say what
  to do NOW ("what should I pick up", "what's overdue or owed", `brain day`), UPDATE a status,
  REORGANIZE / lint the store, or run `--sync` to migrate the store to the latest conventions.
  Also handles a personal task lifecycle via dstask, a people directory, 1:1 meetings, evidence and
  performance reviews, and a recurring REVIEW pass ("what's the state of things", "what have I
  not touched", "what's blocked") driven by the read-only `brain review` briefing. For work that belongs in an external issue tracker, link to it rather than duplicating
  (per the active workspace's rules).
---

# brain — personal tracking store

The store lives at `~/brain` by default (plain markdown + git); `BRAIN_DIR` or `brain --store PATH`
names another one, and the brain space's session always sets it. `<store>` below is the resolved
store: the folder the CLI works in (`brain ui` prints it). The skill is global: it works from
**any** session — inside a repo, another repo, or none. Always operate on the absolute store path,
not the current working directory, and never run `git` in `~/brain` when `<store>` is another.

Store conventions — bucket structure, page schema, workflows — live in `<store>/AGENTS.md`, the
working manual to follow for day-to-day operations. Since v18 it is a short always-loaded core
plus topic files in `<store>/.agents/rules/` (Antigravity's rules convention); the core's
**Topic rules** table says which file to read before which kind of work — read it, whatever the
harness. Frontmatter is written and validated by the
Nix-managed **`brain` CLI** (on `PATH`), which owns the schema; prefer it over hand-editing YAML.
The **canonical** copy of the manual, the CLI, and the store scaffold ship with this skill
(`templates/` beside this file, and the CLI); `--sync` reconciles a store toward it. How to
route work to an external/team tracker is defined by the **active workspace's own rules** (e.g. a
repo's `AGENTS.md` / `.claude/` rules), not here. This skill is the generic mechanism.

## Procedure

0. **Is the store usable?** The store is encrypted (git-crypt), and the CLI says when it is not.
   - **Locked** (every file is ciphertext, the manual too, or a command says "store is
     locked"): **`brain encrypt --unlock`**, which needs the user's GPG key, comes before anything
     else. A writer or page read you run (`q`, `review`, `new`, `commit`...) runs it first by
     itself when the PIN prompt can reach the user (a terminal or their display): gpg asks them,
     and the command carries on. If it still refuses (no prompt could appear, or they cancelled),
     ask the user to run `brain encrypt --unlock`; do not retry. `day`, `health`, `--json` reads
     and `brain do` never unlock. Do not edit a file or `git add` in a locked store: it would be
     committed in plaintext.
   - **Plain** (never encrypted: reading works, every writer refuses): create an encrypted store
     with `brain init` and copy the content in, with the user's go-ahead; write nothing into the
     plain one.
   - **A new machine**: rebuild it to the current version **first** (an older CLI with an unlocked
     clone stages and pushes plaintext); then
     **`brain clone <url> <store>`** and `brain encrypt --unlock`, never plain `git clone` (no
     hooks, no filter).
1. **Read** `<store>/AGENTS.md` (the core of the operating manual: structure, page schema, the
   `brain` CLI, committing, guardrails, and the index of topic rules — the source of truth), then
   `<store>/PERSONAL.md` (the owner's own standing instructions; they may tighten the manual,
   never relax its guardrails), plus the `<store>/.agents/rules/` file the manual's index names
   for the work at hand. Then **`brain day`** for "what now" (the pick list: overdue, owed, due,
   focus, quiet), or **`brain review`** for the long briefing (focus, what's live, blocked,
   overdue, gone quiet, open tasks, pending inbox). Read `index.md`
   when you need the full catalog. (A SessionStart hook already injects **`brain health`**'s
   one-line vitals into every session — if it flagged something, `review` is the detail behind it;
   if it said the store is behind the remote, `git -C <store> pull --rebase` **before** writing.
   The same hook runs **`brain where`** for the session's directory and says whether its project
   is tracked by a page, undecided, or to be left alone; a harness without the hook runs
   `brain where` itself once — see `.agents/rules/workspaces.md`.)
2. **Act** per the matching workflow in `AGENTS.md`, using the `brain` CLI for all frontmatter:
   - **Capture/ingest** new info → process `raw/inbox/` first if it has files, then
     `brain new <kind> <slug> --summary "…" [--status …]` (or `brain set` on an existing page)
     files it in the right bucket with schema-perfect frontmatter **and a body skeleton for its
     kind** (a slug may carry subdirectories: `new resource scripts/deploy`); hand-edit the page
     **body**; add it to relevant MOCs; record it with `brain log "<what changed> — [[page]]"`.
     `[[Link]]` only pages that exist — the gate rejects broken internal links, so create the
     target first. Relative markdown paths always warn: use a `[[wikilink]]` or a full URL.
     Durable **reference knowledge** (a how-to, a learned fact) with no other system of record
     gets a `resources/` page — it is a first-class routing destination, not a drop. A **goal
     idea** routes to `goals/` as `status: idea` (`brain new goal <slug> --status idea`) — it
     queues for the quarterly pass via `brain q --kind goal --status idea`. (`index.md`
     is regenerated by the commit hook — no manual reindex needed.) `brain tag <page> +a -b`
     edits tags.
     **What goes where (v16):** `raw/` holds what was *exchanged* — documents, transcripts,
     exports and research output you received, and what you sent, frozen as sent — and is
     immutable: the gate refuses in-place edits. A note you wrote *for yourself* about one
     occasion (a call script, meeting notes, prep) is an **event page**:
     `brain new resource <slug> --event --parent <page>` (dated filename, `status: done` unless
     you pass `--status planned` for prep). A received file of 16 KiB or more gets a **digest**
     once it's being relied on: `brain new resource <slug> --digest-of raw/<file> --parent <page>`
     pins it by hash, and the agent then reads the digest, not the 190 KB source. Every live goal
     names its **area** in `parent`; every live project names a goal, or an area when no goal
     covers it.
   - **What now** → `brain day` (`.agents/rules/daily.md`): the pick list and why each item is
     on it. The limits and thresholds are the store's **configured limits** (`brain config`,
     `.agents/rules/config.md`): never quote a number from memory. A `Workload:` line in the
     session text is information: mention it only if asked.
   - **1:1s, meetings, reviews** (`.agents/rules/meetings-and-reviews.md`) → `brain meet
     <person>` makes the meeting page (open topics carried), `brain evidence "<what, impact>"`
     adds a dated line the moment something happens, `brain perf <review>` assembles a review's
     evidence. **Promises are dstask tasks** with the owed or waiting tag and the person's tag
     (`dstask add "<what>" +<owed tag> +<person tag>`): write what, **never a judgment** (dstask
     is not encrypted), and never a page name. A series, its meetings and a review or evidence
     page about another person have neutral `n-` file names: commit the person page before them,
     and never rename one (`brain mv <stem> --neutral` only for a readable stem).
   - **Query** → `brain review` answers "what's going on" as a whole;
     `brain q [--status|--kind|--tag|--attention|--overdue|--due-before|--due-within|--stale|--unverified]` for
     structured cuts, `brain q --under <page>` for everything below a page through `parent`
     (an area's goals, their projects, those projects' events and digests), `rg` for free-text; pull open `dstask` tasks and any linked external issues
     when relevant; flag stale data; never invent. **Time-range** questions → `brain review --since
     DAYS`, plus the dated `log.md` (+ `log-archive/`) and `created/started/finished/due` filtered
     to the window (git log + dstask dates as backstops). **If the answer took synthesizing 3+
     pages/systems and lives on no single page, offer to file it back** as a `resources/` page
     with an "Informed by" link list + `verified today` (ask first — never a write as a side
     effect of a read; see `.agents/rules/capture-and-query.md`).
   - **Update status** → `brain set <page> status <value>` / `brain done <page>` (it bumps
     `updated` and stamps `started`/`finished`); **`brain unset <page> <field>`** drops an
     optional field (a closed page sheds its `next`/`attention` this way — `set` refuses an empty
     value, and never hand-delete a line); when you've checked the page's claims against
     reality, `brain set <page> verified today` (a stamp records a re-check; it does **not**
     reset quiet, which only activity does); reflect narrative in the body;
     `brain log "…"` (the commit hook reindexes).
   - **Review** → the recurring pass: `brain review`, then re-verify what's gone quiet, resolve
     contradictions, trim `mocs/now.md` down to judgment only, roll the focus pointer. The goals
     layer rides this same pass at two longer cadences (`.agents/rules/goals.md` is the full
     procedure): **weekly**, work `review`'s generated Goals rollup — flip `attention` (within
     the configured limits), triage stalled work as Reschedule / Delegate / Delete, update `next:`
     lines; **quarterly**, judge every goal by the forced trichotomy (rewrite / archive-as-legacy
     with a dated closing decision / surgical edit — skipping is not an option), promote or
     archive each `brain q --kind goal --status idea` candidate with a reason, then set the new
     goals (within the configured limits) worked backwards from impact and wire `parent` on the projects that serve them; the
     NOT-doing list goes to `mocs/goals.md`, judgment only — the rollup is `review`'s.
   - **Lint/reorg** → run the health pass (`brain check --strict` and `brain links` for
     schema/link issues; split/merge/re-file; `brain rotate-log` if the log is large — mechanical,
     no approval needed; `brain reindex`; flag contradictions). Move `done`/`archived` pages with
     **`brain mv <page> archive/<slug>`** — it rewrites every `[[reference]]` (a hand `mv` breaks
     the path-qualified ones). For an oversized page work the
     ladder in `.agents/rules/review-and-lint.md` — delete what a tool now generates, what duplicates a system of
     record, and superseded body sections; then collapse accumulated status; **only then** split
     into a hub + children (pin the pre-split commit, move **verbatim by line range**, verify by
     diffing heading sets). A child with **its own lifecycle** (a workstream that can close while
     the hub stays open) is a `kind: project` with `parent: [[hub]]`, so `review` tracks it on its
     own; reference material stays `kind: resource`. Splitting is the last resort.
     A raw/ file that is really a note for yourself → `brain mv raw/<file> resources/<slug> --event
     --parent <page>` (the only way out of raw/; it rewrites links and stamps the frontmatter).
   - **People** → `mocs/people.md` is the directory (table; columns are open, not required).
     Promote someone to a page with `brain new resource <slug> --person` once they outgrow a row.
     The "Where they appear" cell of any row linking a `[[person-page]]` is **generated by
     `reindex` from the link graph** — never hand-edit it; instead `[[link]]` the person from the
     pages where they appear (a bare name-mention is invisible to the projection). Backlinks on
     demand: `brain links --to <page>`. Person pages are excluded from `index.md` by design —
     they are not orphans.
   - **The brain space** (herdr-desktop, `.agents/rules/app.md`) is the store's UI: it draws
     what `brain ui`, `brain pages`, `brain page <ref>`, `brain inbox`, `brain day` and `brain
     module <name>` print (`--json`, versioned contracts), and its buttons run one command that
     commits for itself: `brain do --json <verb> …`, `brain capture "<text>" [--about <page> |
     --module <name>] --commit`. A message that says it comes from the space is a **hand-off**
     (process the inbox; file the capture file it names, read with `brain inbox --json`; update
     a page): follow it as `app.md` says, ask before writing where it says so. An inbox capture
     whose `about` names a page belongs to that page. A store's own views are `modules/<name>.toml`
     (`brain module --list`); the tabs shown are `brain.toml`'s `[ui]`.
   - **File a session** ("put this session in the brain") → a conversation, not a template
     (`.agents/rules/file-a-session.md`): find where it belongs (`brain where`, then the pages the
     session actually touched), sort what it produced into the store's homes (decisions, state,
     reference knowledge, new work, dstask tasks, an event page for the occasion, or nothing),
     **propose a filing plan with your open questions**, discuss it, then write only what was
     agreed. The session reference the hook gave (`harness:id`) goes on the anchoring page.
   - **Workspaces** → tracked: offer a one-line update at checkpoints (commit, PR, decision, end
     of task), write only on a yes; undecided: ask once at a natural pause — track (which page),
     ignore, or later — and record it with `brain track <page>` / `brain ignore` /
     `brain snooze`. Identity follows the repo, not the directory, so every worktree and machine
     agrees.
   - **Organisations** (v16) → the same shape: `mocs/orgs.md` is the directory, a company that
     recurs across pages gets `brain new resource <slug> --org`, its "Where they appear" cell is
     generated, and you `[[link]]` it where it appears. Event and digest pages are also out of
     `index.md`; they are reached from their `parent`.
3. **Personal tasks** (via dstask, driven by Bash):
   - `dstask add <desc> +<tag>` · `dstask` (list) · `dstask start|stop|done <id>`.
   - **Notes: use `dstask-note <id> "<text>"`, never `dstask note`.** The bare command gates on a
     controlling TTY and, run headlessly, **exits 0 while writing nothing** — no note, no commit, no
     error. `dstask-note` (Nix-managed, on `PATH`) wraps it in a pty and works on both hosts. Every
     other verb above is fine headlessly.
   - Cross-link: put `dstask:<id>` in the page's `links`; reference the page in the task note.
   - **Routing rule:** discrete personal next-action → dstask. Overall initiative state/narrative →
     a `<store>` page (frontmatter + body). Work that belongs in an external/team tracker → that
     tracker, per the active workspace's own rules (e.g. its `AGENTS.md` / `.claude/` rules); link
     to it, don't duplicate.
4. **Commit** after any change — **only the files this session wrote**, because other sessions
   (any harness, either machine) may be editing the store at the same time:
   `brain check`, then `brain commit --log "<what changed> — [[page]]" <paths…>` — **no `-m`**:
   the message is generated (`projects: 2 files, log`) because a commit message is plaintext on
   the remote forever, and only generated ones are accepted; the narrative is the `--log` entry,
   which is encrypted. Track the paths as you go — every writer prints what it wrote, and
   `brain mv` lists the destination and each file it rewrote (pass both sides of a move). Never
   `git add -A` / `git commit -a`. The log entry goes through `--log` because `log.md` is shared:
   it is written into the staged copy too, so other sessions' uncommitted entries stay theirs. If
   `brain commit` reports other changes already staged, they belong to another session — leave
   them, tell the user. The pre-commit hook regenerates `index.md` and the directories **from the
   staged tree** and re-runs `brain check --staged`; a post-commit hook then pushes, rebasing over
   a moved remote — unless other uncommitted changes are present, in which case it leaves the
   commit unpushed rather than touch them. It never forces. When it says **two machines changed
   the same file**, follow "Two machines changed the same file" in
   `<store>/.agents/rules/encryption.md` (it has the commands); never `--no-verify`.

## Governance — the CLI, schema, and hook are Nix-managed

`brain.py`, the schema it enforces, and the store's pre-commit hook are **canonical artifacts
shipped from nixos-config** (`~/Develop/personal/nixos-config`, under
`modules/home/agent-harness/skills/brain/`); the on-machine copies are read-only Nix
deployments. **If a check, the schema, or a hook needs to change** — a new `status`/`kind` value, a
new field, a relaxed rule, a different hook — **STOP and ask the owner to update the skill in
nixos-config**, then rebuild + `/brain --sync`. Never hand-edit the deployed CLI/hook, loosen a
failing check locally, or `git commit --no-verify` to bypass the gate. A failing gate means the
page is wrong (fix it) or the schema should change (the owner's nixos-config change) — never a local
workaround.

The CLI has a test suite in nixos-config, but real usage is still the test, and you are the
harness: if the CLI itself misbehaves (mangled frontmatter after a write, a wrong date, a
corrupted index/log, an exit code contradicting what happened), **treat it as a bug** — stop,
report exactly what you observed (command, input, expected vs actual), and propose the fix as a
`brain.py` change in nixos-config. Never silently hand-repair a writer's mistake without flagging it.

## Sync / migration (`/brain --sync`)

Run when invoked with `--sync` (or `sync`) — brings this machine's existing store up to the
latest conventions after a rebuild shipped a new template/CLI.

1. **Run the verb.** `brain sync --dry-run` to show the plan, then **`brain sync`**. It runs in
   place on the store: never copy, move or back up the store before or after it (git history and
   the auto-push to the remote are the backup, a revert is the rollback). The CLI owns
   the whole mechanical phase — replace `<store>/AGENTS.md` (and its `CLAUDE.md` import stub) and
   the topic rules in `.agents/rules/` with the canonical manual (deleting rule files the template
   dropped), create missing bucket dirs / scaffold files (**never overwriting an existing one**:
   `brain.toml`, `PERSONAL.md`, `mocs/meetings.md` among them; `.gitattributes` and `.gitignore`
   are fixed bytes the CLI rewrites, a store's own ignore lines moving to `.git/info/exclude`),
   `normalize`, `reindex`, untrack newly-ignored files — as one tight commit, and then **stamps in a second
   commit if and only if** no version in the gap is registered in its `JUDGMENT_MIGRATIONS`
   table (it refuses on a dirty tree; commit or stash first). If it stamped: check the hooks with
   `brain hooks --check` (the rebuild, `brain init`, `brain clone` and `brain encrypt --unlock`
   install them), report, log — done. The store auto-pushes, so rollback of a bad step undoes one
   tight commit, never a force-push: `git -C <store> revert --no-commit <sha>`, then `brain commit
   <the paths it changed>`. A plain `git revert` skips the gate and the push refuses it; the way
   out is in `.agents/rules/encryption.md` ("Undoing a commit"). Never cherry-pick (it skips the
   gate and nothing catches it): `git cherry-pick --no-commit`, then `brain commit`.
2. **If it reports pending judgment migrations**, do the backfill (judgment: show the diff and
   ask before applying):
   - Migrate page frontmatter to the current schema (add/rename/drop fields). Backfill `created`
     (and `finished` for done pages) from git where possible —
     `git -C <store> log --diff-filter=A --format=%ad --date=short -- <file>` for the first-commit
     date — and each page's `summary` from its existing `index.md` description line.
   - **v8 specifically:** backfill `verified` from verification stamps already written in bodies
     ("verified against the code 2026-06-24"); set `attention` where a page encodes it as prose
     (`**tracking only**`, `**main focus**`); lift trailing "Next step:" lines into `next`; split
     over-long `summary` fields into `next`/`progress` plus body; re-file `kind: adr` pages whose
     decision actually lives in a repo doc to `kind: project` (see the routing rule in the manual);
     tag person pages `person`.
   - **v21 specifically:** nothing to backfill: the manual gains `.agents/rules/app.md` and `brain
     sync` brings it. No store file changes (a `modules/` folder appears only when a module is
     added), so the stamp is unattended.
   - **v20 specifically:** nothing to backfill: v20 is mechanical for an encrypted, unlocked
     store, so `brain sync` stamps it unattended. A store that was never encrypted (`plain`)
     is refused.
   - **v11 specifically:** the people directory's "Where they appear" column is now **generated
     from the link graph** by `reindex` (which the mechanical sync commit already ran). Diff the
     regenerated column against the pre-sync cells (`git -C <store> show HEAD~1:mocs/people.md`,
     or further back) — any appearance that vanished was a bare name-mention, not a `[[link]]`.
     Where the appearance matters, add a `[[person-page]]` link to the page in question (show the
     list and ask); where it doesn't, let it go. Then run **`brain links`** and fix pre-existing
     broken/ambiguous wikilinks and relative-path warnings (rewrite as `[[wikilink]]`, full URL,
     or inline-code path — ask on anything ambiguous). As of v13 these link errors **block
     immediately**, including while the store is behind the CLI — the old "deferred until the store
     is synced" demotion is gone, so a broken link stops the commit whatever the version state.
     New verbs available: `brain links [--to]`, `brain mv <page> <bucket>/<slug>`.
   - **v12 specifically:** `adr` is no longer a kind — the store keeps personal notes about a
     decision, never the decision record itself. Re-file each `kind: adr` page: move the
     decision text out (to the ADR/RFC doc of the repo it governs, or the tracker document)
     and keep a `kind: project` page tracking its rollout/drift — that is the only branch.
     Show each proposed destination and ask. Then, if adopting the
     goals layer, wire it: create the quarter's goal pages (`brain new goal …`) and set `parent`
     on the live projects that serve them (`.agents/rules/goals.md`). Stamp last, as ever.
   - **v14 specifically:** *pages hold the design, the tracker holds the standings.* Two backfills,
     and only the first gates the stamp.
     **(a) `progress` — required before stamping.** It is now an error on any page whose `links:`
     name a tracker. `brain q --json` (or `rtk bypass grep -rn '^progress:' <store>`) lists them;
     for each, **show the owner the value and ask**. Most are pure readings and simply go; a few carry
     one sentence of judgment ("none started", "blocked on the Ruby ruling") that belongs in the
     body or in `next` — lift it first, then `brain unset <page> progress`. A page with no tracker
     link may keep its `progress`; leave those alone.
     **(b) the state-reading backlog — not required before stamping.** `brain check --strict` now
     warns on every status-word-beside-an-issue-key, PR ledger and issue tally in a page body. The
     commit gate blocks only lines a *new* commit adds, so the backlog can be worked down over
     several LINT passes; do not try to clear it inside the sync. Offer to start with the worst
     pages (the report is sorted by file) and remember its blind spot: it catches tokens, not
     claims, so prose restating a tracker is still yours to find.
   - **v16 specifically:** *the organisation pass.* Nothing new is an error on existing pages
     (bar the raw/ edit gate, which only judges new commits), so this is structure, proposed as
     one diff and asked about before applying. Three parts gate the stamp:
     **(a) areas.** Read the live pages and propose the store's durable areas — the
     responsibilities that outlive any goal (a job, a career, a homelab, admin/finance). Create
     them (`brain new area <slug> --status active`), then set `parent` on every live goal to its
     area and on every live project to the goal it serves or, failing one, its area. `brain check`
     warns on a live goal with no area; `brain q --under <area>` should then return the area's
     whole tree. An area nobody would ever open stays uncreated.
     **(b) organisations.** Find the companies named across several pages (`rg -il <name>`),
     propose an `--org` page for each that recurs, add `[[links]]` where they appear and a row
     in `mocs/orgs.md` (sync created it), and let `reindex` fill the column.
     **(c) events.** List `raw/` files that are notes the owner wrote *for themself* — prep, call
     scripts, meeting notes — and propose
     `brain mv raw/<file> resources/<slug> --event --parent <page>` for each. Everything
     exchanged stays in `raw/`: received documents (contracts, PDFs and their `-fulltext.md`,
     transcripts, exports, research output) and sent ones, frozen as sent.
     **Not required before stamping:** digests (`brain review` lists heavy raw files without one;
     write them as they are next relied on, starting with whatever the agent keeps re-reading), a
     `## Wins` section on a career area, and splitting oversized projects into child projects.
   - **v17 specifically:** *workspaces and concurrent sessions.* For each live project or area
     whose work happens in a repo or directory, propose its claim — `brain track <page> --dir
     <repo>`; an **area** claims a repo that several of its projects share, and a project can
     claim just its subfolder with `--subdir` — show the whole list and ask; repos the owner wants
     left alone get `brain ignore --dir <repo>`. Then point out the new commit discipline
     (`brain commit` with explicit paths). The stamp needs the proposal and the owner's answer, not
     every repo claimed — anything left out is simply asked about the first time a session
     starts there.
   - `brain check` to confirm the migrated store is schema-valid; commit the backfill on its own
     (with `brain commit` and its paths, like everything else).
3. **Stamp last:** `brain version --stamp`, on its own commit, so "did the migration complete" is
   a single visible fact. Never stamp before the backfill lands — `brain sync` refusing to do this
   step itself when judgment was pending is by design, not a failure.
4. **Report** a summary and append it to `log.md`.

This touches only structure, schema, tooling, and the manual — **never the substance of pages**.
Trimming `mocs/now.md`, splitting an oversized page, or collapsing accumulated status sections is
content work for the REVIEW/LINT passes, not for sync. Git is the safety net; prefer mechanical,
reversible edits, and run the smaller store first.

## Guardrails

- Files are the source of truth; `brain reindex` keeps `index.md` consistent with the pages.
- **`brain review` writes nothing**, and no command rewrites a page body. Trimming `now.md`,
  splitting a page, or resolving a contradiction is a supervised edit you propose and the user
  approves — never a side effect of a read.
- Write frontmatter through the `brain` CLI; run `brain check` before committing; never bypass the
  gate. To change a rule, follow **Governance** above (ask the owner → change nixos-config → `--sync`).
- The post-commit hook auto-pushes to the remote when one exists, auto-reconciling a moved remote
  (`pull --rebase` + retry). Never force-push, disable the hooks or `--no-verify`.
- **The store is encrypted**: commit with `brain commit` and no `-m`; never name a page in a
  dstask summary or anywhere outside the store; paths are not hidden, so a file name says nothing
  confidential; a locked store is read-only until `brain encrypt --unlock` (which a writer or
  page read runs first by itself when the user's PIN prompt can appear).
- **Dates come from the system clock, never inferred from the corpus.** The writers and
  `brain log` stamp dates automatically; use `brain today` (or `date +%F`) for any date you must
  supply by hand. A date seen in `log.md`/a page is a recorded fact, not today.
- Never fabricate status; mark gaps with `<!-- TODO: fill -->`.
- Never store secrets, credentials, or unnecessary PII.

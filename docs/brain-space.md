# The brain space (herdr-desktop)

The brain store's UI is a herdr-desktop **space** named "brain": one tab per view of the store, plus the store's Claude session as an ordinary terminal tab. It is built in stages (brain v21); this document grows with it. What exists today is the CLI side: the handshake `brain ui`, the computed view list, `brain.toml` `[ui]`, the session's argv, the `--store` flag and the read models every view draws from (`pages`, `page`, `links --to`, the meeting, review and evidence reads, `inbox`) the first writes, `brain do` and the capture forms ("Writes" below), and the store's own modules ("Store modules" below). The herdr mod that draws the views is not in this repository yet.

The `brain` skill, its CLI and the store are described in [`brain-skill.md`](./brain-skill.md); herdr itself in [`herdr.md`](./herdr.md).

## Architecture: brain computes, the mod renders

```
 herdr-desktop space "brain"                      brain.py (the CLI)
 ┌────────────────────────────────────┐          ┌───────────────────────────────────┐
 │ one tab per entry of `brain ui`'s  │  argv    │ reads: ui, day, pages, page, …    │
 │ views: Today │ … │ Inbox │ Browse  │ ───────▶ │ (versioned JSON, one contract     │
 │ + the session tab, made on use     │  JSON    │  each)                            │
 │                                    │ ◀─────── │ writes: one command each, which   │
 └────────────────────────────────────┘          │ writes and commits, or refuses    │
                                                 └───────────────────────────────────┘
```

- **brain.py decides everything**: which views the store has, what each shows and in what order, counts, dates, flags, remedies, which actions an item offers and their argv, the hand-off texts, the capture line. Each is computed once and tested in Python, so the space, the session hook, the Claude Code pane and an agent see the same thing.
- **The mod only renders and runs commands**: layout, keys, mouse, focus, scrolling, Markdown and colours. It holds no rule: no sorting, filtering, counting or date arithmetic over items, and no literal for a tag, bucket, status, path, threshold or view id (a source scan will enforce it). Every button comes from an `actions` or `handoffs` list in a document.
- **The mod never reads a store file**; brain reads the store (and refuses ciphertext).

### Contracts

Every document is JSON with `schema: "brain.<name>/<major>"`, a JSON Schema in `skills/brain/schemas/`, a golden document under `skills/brain/tests/golden/`, and an entry in `CONTRACTS` in `brain.py`. Every listed key is always present (`null` or `[]` when empty); dates are `YYYY-MM-DD`; consumers ignore unknown keys and tolerate unknown enum values; adding a key or an enum value stays within a major. `brain ui --json` carries the table of majors this CLI emits (`contracts`); the mod carries the majors it renders and shows one banner on a mismatch ("rebuild") instead of drawing a contract it does not understand.

| Contract | Command | What for |
|---|---|---|
| `brain.ui/1` | `brain ui --json` | the handshake: store, views, session, hand-offs, capture forms, reserved keys, watch patterns |
| `brain.day/1` | `brain day --json` | the Today view |
| `brain.health/1` | `brain health --json` | the store tokens (not drawn by the space) |
| `brain.pages/1` | `brain pages [--kind K] [--tag T] [--under REF] --json` | Browse; People is the same read filtered by `--tag person` |
| `brain.page/1` | `brain page <ref> --json` | a page's working view |
| `brain.links/1` | `brain links --to <ref> --json` | a page's backlinks |
| `brain.series/1` | `brain meet --series --json` | the Meetings view |
| `brain.prep/1` | `brain meet <series\|person> --prep --json` | a series' preparation |
| `brain.meetings/1` | `brain meet <series\|person> --list --json` | a series' meetings |
| `brain.reviews/1` | `brain perf --list --json` | the Reviews view |
| `brain.perf/1` | `brain perf <review> --json` | a review's assembled evidence |
| `brain.evidence/1` | `brain evidence [<person>] --list --json` | a subject's evidence lines |
| `brain.inbox/1` | `brain inbox --json` | the Inbox view |
| `brain.write/1` | `brain do --json <verb> …`, `brain capture … --commit/--drop --json` | the result of a write that commits: paths, commit, push, or a refusal |
| `brain.modules/1` | `brain module --list --json` | the store's modules and whether each validates |
| `brain.module/1` | `brain module <name> [--month YYYY-MM] --json` | one module's items, selected, sorted and worded (calendar, list, table, board) |

`brain.day/1` items carry, for the space, `stem` (the page to open; a meeting item's meeting page, `null` until it exists; `null` for a task), `series` (a meeting item's series) and `actions`; `summary.badge` is the app icon's count (Pick items that need you today: overdue, owed past the alert, a meeting today; `null` at 0 and when locked).

A **StoreHead** (`store` in the v21 contracts) is `{path, version, cli_version, state, interrupted, remedy}`: `path` is the resolved absolute store; `state` is `unlocked`, `locked`, `plain` or `off` (no store; remedy "no brain store at <path>: `brain init` or `brain clone <url>`"). A folder that is not a git repository yet counts as `unlocked`, as `brain day` reads it.

### The store a run works in

`brain --store PATH <verb>` names the store for one run, exactly as `BRAIN_DIR` does, and wins over `BRAIN_DIR` (with a warning when they differ). The space passes it because herdr's `exec` cannot set an environment variable. Without either, the store is the folder `brain` in your home directory. Remedies and refusals name a `brain` command or the resolved store, never a fixed default path.

## Views: the tabs come from the store

`brain ui --json` lists the views this store has, in order; the space has one tab per entry and no tab list of its own. Each entry: `id`, `kind` (picks the renderer), `name` and `mod` (`name` is a store module's name, else `null`; `mod` is `null` until store-shipped mods exist), `title`, `tab_name`, `props` (what the tab is created with: `{"view": <id>}`), `command` (the read its tab runs), `reason` (why it applies) and `refresh.interval_s` (its timer, or `null`).

| View | Applies when | Reads |
|---|---|---|
| `today` | always | `brain day --json` (polled every 300 s: dstask lives in a repository the watch does not see) |
| `meetings` | a series page, or a meeting page (one whose `parent` is a series), exists | `brain meet --series --json` (polled every 300 s) |
| `reviews` | a review cycle is configured (`reviews.cycle`, or a person's `review_cycle`), or a perf-review or evidence page exists | `brain perf --list --json` |
| `people` | a person page exists | `brain pages --tag person --json`: Browse, filtered by brain |
| `inbox` | always | `brain inbox --json` |
| `browse` | always | `brain pages --json` |

Archived pages (the `archive/` bucket or `status: archived`) make no view, and an archived person's `review_cycle` turns on no Reviews tab. The default order is Today, Meetings, Reviews, People, Inbox, then the store's modules by name (`module:<name>`, kind `module`, reason `module`, reading `brain module <name> --json`), then Browse. A standard view that does not apply is listed in `hidden` with its reason ("no series or meeting page", "no review cycle, review or evidence page", "no person page"), so `brain ui` in a terminal answers "why is there no Meetings tab". The reasons of the views that apply say what was found ("detected: 1 series", "detected: 2 person pages", "detected: 1 review page, 1 evidence page"), or `always`.

A **locked** store, or no store, gives `views_state: "partial"` and only Today, Inbox and Browse (reason `always`): nothing can be detected without reading the store, and `brain.toml` is not read. The others are `hidden` with the reason "store locked" or "no store". The space then only adds missing always-on tabs and never treats an absent view as gone.

### `brain.toml` `[ui]`

```toml
[ui]
order = ["today", "inbox", "people", "browse"]   # these first; unlisted views follow in the default order
show = ["people"]                                # on even without detected content (reason "brain.toml: forced")
hide = ["reviews"]                               # off even when detected (hidden, reason "brain.toml: hidden")
```

The keys are in the config registry (`brain config` shows them with their source; `brain config --defaults` has them in the scaffold) and are validated by `brain check` and the commit gate. Errors name the key: an id that is not a view (`today`, `meetings`, `reviews`, `people`, `inbox`, `browse`, or `module:<name>`), hiding an always-on view (Today, Inbox and Browse cannot be hidden), or one id in both `show` and `hide`. An invalid file contributes nothing, so the views are the detected ones; so does one `brain ui` cannot read or decode (still ciphertext, or not UTF-8), while `local.toml` still applies. A `module:<name>` id must name a module file the store has: `brain check` and the gate refuse `[ui]` naming `module:nope` when there is no `modules/nope.toml` (the file need not validate: an invalid module is `hidden`, with its first error as the reason, and `hide` and `order` on it still stand). `hide` leaves a valid module out (`brain.toml: hidden`); `order` places it like any view.

### The session, hand-offs and the rest of the handshake

- **`session`**: `argv` is `["env", "BRAIN_DIR=<resolved store>", <agent>…]`, so the session tab always works in the store the space shows; the agent is `local.toml`'s `[stores."<absolute store path>".session] agent` (a list, default `["claude"]`, per machine; `brain.toml` refuses it; an empty list or a blank item is an error, so a broken argv never reaches the space). `label` is `brain.store=<resolved store>`, which the space uses to find the session terminal and to refuse a hand-off to one labelled for another store; `folder` is the store.
- **`handoffs`**: the texts a session is given, as templates with only `{path}`, `{stem}`, `{title}`, `{entry_id}` and `{store}`: `process_inbox`, `file_entry`, `update_page` and `open` always; `summarise_meeting` only where the store has what the Meetings view detects (a series or meeting page), `draft_review` only where it has what Reviews detects. This is a content rule: `[ui]` `hide` does not take a meeting's hand-off off Today, and `show` adds none to a store with nothing to summarise. `file_entry` carries an inbox entry's id, never its text.
- **`capture`**: the inbox line forms for the capture dialog's preview (`{text}`; `re: [[{stem}]] — {text}`) and `raw_over_chars` (500), above which the dialog offers a raw capture. The line that is written is always composed by brain.
- **`keys.reserved`**: the space's fixed keys (`j` `k` `h` `l` `enter` `backspace` `tab` `/` `a` `c` `C` `e` `N` `s` `S` `r` `1`–`9` `?` `esc`); no mnemonic brain emits may be one.
- **`watch`**: what a change under the store means "reload": anything outside `.git` and `tmp/`, plus `.git/HEAD`, `.git/refs/**`, `.git/packed-refs` and `.git/logs/HEAD`. The activity cache (`.git/brain/`, written by reads), the index and the objects stay out, or a view would reload itself in a loop.
- **`store_mods`**: `[]` until store-shipped mods exist (not built in v21).

### The session checks its store

The SessionStart hooks name the store they work in: `brain health --hook` and `brain where --hook` print `store: <path>` first when the store is not the default one, and `brain where --hook` warns when the session's directory is inside another brain store (a folder holding a `.brain-version`): "this folder is the brain store <path>, but brain works in <resolved>: start with BRAIN_DIR=<path>". A session started by hand in a scratch store's folder therefore sees the mismatch at once.

## Store modules

A store can declare its own views of its own pages, with no code: a **module** is one TOML file, `modules/<name>.toml` (`<name>` is `[a-z0-9-]{1,40}`), encrypted like every file of the store, and it picks pages the way `brain q` does and shows them as a calendar, a list, a table or a board. Each valid module is a tab (`module:<name>`) between Inbox and Browse (or where `[ui]` `order` puts it). The CLI validates, selects, sorts, dates and words everything; the space only draws `brain.module/1`. A store that has no `modules/` folder has no module and nothing else changes.

```toml
# modules/home-maintenance.toml: the shape of every module (an invented example)
schema = 1                        # required, 1
title = "Home maintenance"        # optional: the tab's title (default: the file name, as words)
view = "calendar"                 # required: calendar | table | list | board

[source]
pages = { kind = "resource", tag = "maintenance" }   # required: which pages
# filters: kind, tag, status (a list), attention (focus | tracking | none), under (a page ref:
# the pages below it through `parent`, as `brain pages --under`); all given must match

[fields]
date = "due"                      # filename | due | created | started | finished (a calendar needs it)
title = "title"                   # title | summary | stem (default title)
group = "status"                  # status | attention | kind (a board needs it)
columns = ["title", "status"]     # a table needs it: any page field (title kind status next due parent ...), an entry of the store's schema.extra_fields, stem or activity
                                  # summary created started finished updated verified tags activity
sort = "date"                     # date | title | due | path (default: date when fields.date is set, else title)

[range]                           # a list with fields.date: the window around today
before_days = 14                  # default 14
after_days = 60                   # default 60

[capture]
template = "{text} (re: [[example-area]])"   # one line; {text} is the only placeholder; [[links]] must be pages
```

A key a view does not use is ignored (`columns` in a calendar); anything not listed is an error, as is an unknown view, field, column, filter or sort. A calendar without `fields.date`, a board without `fields.group`, a table without `columns`, and `sort = "date"` without `fields.date` are errors.

- **Validation**: `brain check` and the commit gate parse every `modules/*.toml` (the working tree for `check`, the staged blobs for `check --staged` and the gate) and check each rule above, that `source.pages.under` resolves to a page and that every `[[link]]` in the capture template does. An error names the file and line (`modules/bad.toml:3: view: "pie" is not a view type (calendar, table, list, board)`). A module is not a page, so a template cannot link to a module. `brain mv` rewrites a module's `under` and template links when it renames or moves a page (it lists the module files among the files it rewrote, to commit with the rest), so a rename is never refused by the gate for them.
- **`brain module --list [--json]`** (`brain.modules/1`): `{name, title, view, errors}` per module file, by name; `errors` are Refusals (`code: "invalid"`, the message with file and line, the remedy). **`brain module <name> [--month YYYY-MM] [--json]`** (`brain.module/1`): the head, `name`, `title`, `view`, `range`, `nav`, `cells`, `columns`, `groups`, `items`, `capture` (`{template}`, else `null`), `source` (the filters) and `errors`. A module that does not validate is a document with `errors` and nothing else filled (exit 0 for `--json`; the text form prints the errors and exits 1); an unknown module is a refusal (exit 1). `--month` applies to a calendar only.
- **Items** are `{id (the page path), date, title, days_until, group, fields, page (a PageRef), actions}`, already in the module's `sort` order (the date field's missing values last, ties by title then path); `actions` are the page's own (`done`, `status`, `next`, `due`, `attention`: the same list `brain page` carries, empty in a locked or plain store). The renderers: a **calendar** draws `cells` (the month's grid, weeks starting Monday, `in_month`, `today`) and places each item of `items` (only the month's) in the cell whose `date` string equals the item's, with `nav` (`prev`, `next`, `this`: `{key, label, mnemonic, argv}`, reads the mod runs as given) for the months; a **list** is `items` in order (with a date field, the pages whose date is within `before_days` before and `after_days` after today; without one, every selected page); a **table** has `columns` (`{key, label}`) and each item's `fields` holding one worded cell per column (a date as written, a list such as `tags` joined with commas, a `[[ref]]` field such as `parent` as the target page's title, `activity` as `2026-12-01 · 8d ago`, nothing as an empty string), and header clicks do not re-sort; a **board** has one entry in `groups` per value present, in the field's own order (`status` in lifecycle order, `attention` as focus, tracking, none, `kind` in the kind list), each item's `group` naming its column, and a page without an `attention` is in `none`.
- **`[capture] template`** is what `brain capture --module <name>` applies to the captured text; a module without one cannot be captured into. The line is the inbox line, so the Inbox view and `brain inbox` show it like any other.
- **Commits**: `brain commit modules` stages the files and the generated message counts them under their own bucket (`modules: 4 files`, after the page buckets in a mixed commit); like every file they are ciphertext in git.
- **Examples** live in `skills/brain/templates/examples/modules/` (`reading-list`, `home-maintenance`, `decisions`, `project-board`: invented, one per view type) for the docs and the tests; `brain init` and `brain sync` never copy that folder into a store. To use one, copy it into the store's `modules/`, adjust its filters and commit it.

Deferred from v21: `brain-view` blocks inside a page body, store-shipped mods, and any external data (nothing is imported or read live: a module only shows what is already in the store).

## Read models

Each read below is computed by the same function the text command uses (no second implementation of any rule), is deterministic for the same store, clock and dstask data (`generated_at` is the only volatile key), and has the head `{schema, date, generated_at, store}`. Asked for `--json`, a **locked** store answers every one with the same shape, empty lists and the locked StoreHead (the exception is `brain perf <review> --json`, a review's own document, which keeps v20's refusal on a locked store); the **text forms** of the same reads refuse a locked store (exit 1, "store is locked") exactly as `brain q` does, so nobody reads "(no pages)" as a fact about a store that is merely locked. A **plain** store is computed as normal; with **no store** `store.state` is `off`. An unknown page is a refusal (exit 1), an internal error exit 2 with nothing on stdout.

- **`brain pages [--kind K] [--tag T] [--under REF] --json`** (`brain.pages/1`): every page in Browse order (the `groups` list, then path), selected like `brain q` (`filter` echoes the options given, else `null`). Per page: `path`, `stem`, `group`, `title`, `kind`, `status`, `attention`, `parent` and `with`/`subject` as PageRefs, `tags`, `summary`, `next`, `due` and `days_until`, `sensitive`, `activity` (`{date, days, evidence}` from the activity clock; an area takes its newest descendant's), `quiet` (`{days, threshold, over}`: the rule `day` uses, `null` for pages that cannot go quiet), `children` (a count) and `dirty` (the working file differs from HEAD: another session's uncommitted work, which a later write will refuse to touch; `null` when git cannot say, which a write must treat as dirty). A page whose working file is ciphertext is listed with `title: null` and `unreadable`. `groups` is the Browse heading order (`index` and `raw` hold no page yet). People is this read filtered by the person tag: there is no separate contract.
- **`brain page <ref> --json`** (`brain.page/1`): the working view. `blocks` lists the parts that apply, in drawing order (`facts`, `chain`, `series`, `meetings`, `topics`, `children`, `milestones`, `tasks`, `evidence`, `backlinks`, `segments`); the other keys are always present. `facts` are the header lines already worded ("2026-12-20 (in 11d)", "1 of 3 done", "2026-12-01 · 8d ago (created)"; `quiet` only when over its threshold). `chain` runs from the root down to the parent. `milestones.items` carry the id `brain` ticks by (`null` for an undated one). `tasks` are the dstask tasks that belong to the page (a person's tag; a series' people and `dstask_tag`; otherwise `project:` equal to the stem) split into `owe` (tagged `tasks.owed_tag`: I owe), `owed` (`tasks.waiting_tag`: owed to me) and `other`, with dstask's state; the block is listed only when something is there, or dstask was unavailable on a page that could have tasks. `segments` is the body as Markdown runs: every wikilink already a `[title](brain:<stem>)` link (the path form when the stem is ambiguous), a broken or ambiguous one struck through (`~~text~~`), HTML comments removed (a generated region's markers go, its content stays), code left as written. `handoffs` are the page-level templates that apply (`update_page`; `summarise_meeting` on a meeting; `draft_review` on a perf-review), with their button labels; `actions` are the page's own (see "Actions" under the write path below); a milestone and a topic carry theirs, and a topic's `id` is the one `brain tick` takes, with the meeting page's path in front.
- **`brain links --to <ref> --json`** (`brain.links/1`): `to` and `from`, PageRefs sorted by path; the text form and `brain links --json` (the lint) are unchanged.
- **`brain meet --series --json`** (`brain.series/1`): per series its people, cadence (`cadence_label`: "every 1w"), `last`, `next`, `days_until` and `next_label`, `overdue`, the `planned` meeting page when one exists, and the counts `open_topics`, `owe` and `owed` (with `tasks_state`). Order: next date, then path; archived series last. **`brain meet <series|person> --prep --json`** (`brain.prep/1`) adds the open topics (`id`, `origin`, `text`, `carried`: it was already carried into the latest held meeting), the promises both ways with dstask's state (`off` when the store was not read), the last meeting's decisions and the notes the text form prints. **`--list --json`** (`brain.meetings/1`) lists the meetings newest first as `held` or `planned`.
- **`brain perf --list --json`** (`brain.reviews/1`): one entry per subject that has an evidence page, a review page or a declared cycle: yourself first (`subject: null`, `title: "Me"`), then people by title. Each has the evidence summary (`count`, `latest`), its `reviews` by due date, the `next` open review with its `window` and `in_window` (the number of evidence lines in it: the count `perf <review> --json` collects), and the `cycle` (`next_date`, `missing`). **`brain perf <review> --json`** gains `schema: "brain.perf/1"` and nothing else. **`brain evidence [<person>] --list --json`** (`brain.evidence/1`) is one subject's lines as stored, newest first, with `page` and `from` resolved to PageRefs (`null` when they do not resolve); a subject without an evidence page gives `page: null` and no lines.
- **`brain inbox --json`** (`brain.inbox/1`): the lines of `raw/inbox.md` as entries: `id` (`e-` and the first 8 hex of the SHA-1 of the line as stored, so two identical lines share one), `stamp`, `text`, `about` (the pages the line links with `[[…]]` that resolve, in order and once each: the `re: [[page]] — …` form's page, and the page a module's template names), and `committed` (the line is in HEAD's file; false means another session's uncommitted capture, which a later Drop must not touch). `captures` lists the `raw/` files no digest page names (the rule `health` uses for `undigested`, without its size threshold), oldest first. When `raw/inbox.md` alone is still ciphertext the document has no entries and an extra `unreadable` key (`ciphertext: brain encrypt --unlock`).

## Writes

A button never edits a file. It runs one command that plans its write set, commits exactly that and answers with `brain.write/1`; the mod shows the result (or the refusal and its remedy) and reloads on the change under `watch`.

```
{ "schema": "brain.write/1", "ok": true, "verb": "set",
  "argv": ["set", "project-x", "status", "planned"],
  "paths": ["projects/project-x.md"], "regenerated": ["index.md"],
  "commit": {"id": "<sha>", "message": "projects: 1 file"},
  "push": {"state": "skipped", "detail": null},
  "refusal": null, "notes": [], "ids": null }
```

- **Verbs**: `set` (a date moved is a snooze), `unset`, `done`, `tick <id>`, `meet <series> --date D | --topic T` and `capture --drop <entry id>` through `brain do --json <verb> …`; `brain capture TEXT [--about REF] --commit --json` (also `brain capture --drop <entry id> --json`) for the Inbox. Every action a document carries is either the argv of one of the `do` verbs or a hand-off (see "Actions" below). A topic may start with a dash: `do` binds the value to `--topic`.
- **The write set is known before anything is written**, and the write is refused as `dirty` when any path of it differs from HEAD, or git cannot say. The write set includes the pages the plan only reads to decide what to write (`meet` reads the series page and the held meetings its carried topics come from), so an uncommitted topic of another session is refused, never carried into a commit. The inbox is the exception by design: a capture or drop stages HEAD's `raw/inbox.md` with only its own line added or removed, so another session's uncommitted captures in the working file stay out of the commit and in the file.
- **A refusal changes nothing of its own**: pre-images are kept in memory and written back (created files removed, the index reset, a regenerated file restored only if it still holds what the hook wrote) on a gate, signing or commit failure. Signing can wait on a PIN, so another session may write meanwhile: a refused capture or drop takes only its own line out of (or back into) the inbox as it is by then, and a generated file that session changed stays as it is. Exit 1, `ok: false`, `refusal: {code, message, remedy}`. `ids` is what the write made, as data: `{"entry": "e-…"}` for a capture or a drop (the capture dialog's undo is the Drop of that id), `{"topic": "<page>#<date>#<hash>"}` for `meet --topic`, `null` otherwise; `notes` is display text, never parsed. Codes: `locked`, `plain`, `hooks`, `busy`, `staged`, `interrupted`, `dirty`, `gate`, `sign`, `commit`, `invalid`, `not_found`, `ambiguous`, `done_page`, `immutable`, `dstask`, `internal`. A consumer tolerates a code it does not know.
- **The push is reported, not hidden**: `ok`, `failed` (the commit stands) or `skipped`. The post-commit hook is told to leave it to the writer by `BRAIN_HOOK_PUSH=defer`.
- **Actions** are computed by brain.py, never by the mod: each item of `day` (page, milestone, meeting, review page), `page` (the page, each milestone and each open topic), the series entries (`meet --series`, `page` of a series or meeting, `meet --prep`, whose top-level `actions` repeat the series'), the inbox entries and the review subjects (`perf --list`) carries a list of `{key, label, mnemonic, argv, handoff, input, confirm, undoable, primary}`. `argv` is what `brain do --json` runs, and `{value}` (the only placeholder, present exactly when `input` is) is filled from `input` (`{name, type, choices, default}`; `type` is `text`, `date` or `enum` here). A live page offers `done` (with a `confirm` sentence when it has open children), `status`, `next`, `due` and `attention`, a done or archived page only a new `status`, a generated file or one under `raw/` or `log-archive/` nothing; a dated milestone and an open topic offer `tick`; an active series offers `start` (`meet <series> --date today`, only while its next meeting has no page; a meeting still ahead is "Prepare meeting page" with `--date <its date>`, never a page a day early) and `topic` (`meet <series> --topic {value}`, while there is a next meeting to put it on). A locked or plain store, and a store without the feature (no series, so no meeting or topic action), offer nothing. `mnemonic` is never one of `brain ui`'s `keys.reserved` and is unique within an item. `primary` marks the one-click action of a Pick item (a copy of the item: the same item in a section is never marked): a meeting today or overdue starts, a milestone ticks, an overdue or due page sets its due date, a focus page its next, a quiet page its status. `undoable` is always `false` (v21 has no undo). A **hand-off** action has `argv: null` and `handoff: {key, params}`: `key` names a template of `brain ui`'s `handoffs`, `params` holds the placeholder values the item cannot give by itself (`entry_id`; `path` and `stem` of a review). The mod fills the template and sends it by the safe hand-off rule; it never decides by item type. A committed inbox entry offers `file` (the `file_entry` hand-off, its id and never its text) and `drop` (`capture --drop <id>`, with a `confirm`); another session's uncommitted entry offers nothing. A review subject with an open review offers `draft` (the `draft_review` hand-off) where the store has reviews. A locked or plain store offers nothing; the perf and evidence writers are not offered yet.
- **`brain capture --module <name> TEXT [--commit]`** puts the text through the module's `[capture] template` (below) instead of `--about`: `re: [[stem]] — text` is `--about`'s form, a module's is its own line (`- <stamp> — <template with {text} filled>`), and the two do not combine. A module that does not exist (`not_found`), does not validate or has no template (`invalid`) is refused before anything is written.
- **Not in this stage**: a journal, `--recover` and undo (a process killed between write and commit shows up as `dirty` on the next write, or as `staged` once the write set was staged, whose refusal says how to unstage), the dstask verbs, `snooze_until`, new-page forms.

## Testing

The read models are covered by `tests/test_fast_readmodels.py` (shapes, filters, parity with `q`, `links --to`, `day`, `meet --prep`, `perf --json` and the inbox lines), `test_fast_blocks.py`, `test_fast_segments.py` and `test_fast_contracts.py` (schema, determinism, locked, plain and absent stores, and the goldens `tests/golden/pages.json`, `page.json`, `series.json` and the rest), plus `test_slow_readmodels.py` for the two facts that need real git (`dirty`, `committed`). The writes are covered by `test_fast_actions.py` (the actions per item type and state, argv and placeholders, mnemonics against `keys.reserved`, the primary pick, nothing for a feature the store lacks or a locked or plain store), `test_fast_plan.py` (each writer's plan against what its apply changes, `meet --topic`, `tick`, `do`'s argument parsing), `test_fast_write_doc.py` (the document, its schema and goldens, the refusal-code lists, the state refusals), `test_fast_capture_line.py`, and, on real git, `test_slow_do.py` (every refusal code leaves the store byte-identical, another session's uncommitted work survives, pushes), `test_slow_capture.py` and `test_slow_edit.py`. Store modules are covered by `test_fast_modules.py` (every validation error with its message and line, item order per `sort`, a calendar's cells and navigation across a year end and a leap February, board groups, table wording, the four examples against the `full` profile, `capture --module`, the `mv` rewrite, the locked, plain and absent stores, and the goldens `tests/golden/modules.json` and `module-<name>.json`) and `test_slow_modules.py` (ciphertext in HEAD and the `modules: N files` message, the gate refusing a staged module, `capture --module --commit` and its refusals, a rename committed with the module files it rewrote, the examples never copied into a store). `brain ui` is covered by fast tests (`tests/test_fast_ui.py`, `test_fast_views.py`, `test_fast_keys.py`, `test_fast_store_flag.py`) and golden documents (`tests/golden/ui.json`, `ui-minimal.json`) built from the two seed profiles of `tests/workload.py` (`full` and `minimal`, see "Tests" in [`brain-skill.md`](./brain-skill.md)).

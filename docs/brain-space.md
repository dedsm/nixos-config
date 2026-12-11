# The brain space (herdr-desktop)

The brain store's UI is a herdr-desktop **space** named "brain": one tab per view of the store, plus the store's Claude session as an ordinary terminal tab. It is built in stages (brain v21); this document grows with it. What exists today is the CLI side: the handshake `brain ui`, the computed view list, `brain.toml` `[ui]`, the session's argv and the `--store` flag. The herdr mod that draws the views is not in this repository yet.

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

`brain.day/1` items carry, for the space, `stem` (the page to open; a meeting item's meeting page, `null` until it exists; `null` for a task), `series` (a meeting item's series) and `actions`; `summary.badge` is the app icon's count (Pick items that need you today: overdue, owed past the alert, a meeting today; `null` at 0 and when locked).

A **StoreHead** (`store` in the v21 contracts) is `{path, version, cli_version, state, interrupted, remedy}`: `path` is the resolved absolute store; `state` is `unlocked`, `locked`, `plain` or `off` (no store; remedy "no brain store at <path>: `brain init` or `brain clone <url>`"). A folder that is not a git repository yet counts as `unlocked`, as `brain day` reads it.

### The store a run works in

`brain --store PATH <verb>` names the store for one run, exactly as `BRAIN_DIR` does, and wins over `BRAIN_DIR` (with a warning when they differ). The space passes it because herdr's `exec` cannot set an environment variable. Without either, the store is the folder `brain` in your home directory. Remedies and refusals name a `brain` command or the resolved store, never a fixed default path.

## Views: the tabs come from the store

`brain ui --json` lists the views this store has, in order; the space has one tab per entry and no tab list of its own. Each entry: `id`, `kind` (picks the renderer), `name` and `mod` (`null` for the standard views; a store module's and a store-shipped mod's later), `title`, `tab_name`, `props` (what the tab is created with: `{"view": <id>}`), `command` (the read its tab runs), `reason` (why it applies) and `refresh.interval_s` (its timer, or `null`).

| View | Applies when | Reads |
|---|---|---|
| `today` | always | `brain day --json` (polled every 300 s: dstask lives in a repository the watch does not see) |
| `meetings` | a series page, or a meeting page (one whose `parent` is a series), exists | `brain meet --series --json` (polled every 300 s) |
| `reviews` | a review cycle is configured (`reviews.cycle`, or a person's `review_cycle`), or a perf-review or evidence page exists | `brain perf --list --json` |
| `people` | a person page exists | `brain pages --tag person --json`: Browse, filtered by brain |
| `inbox` | always | `brain inbox --json` |
| `browse` | always | `brain pages --json` |

Archived pages (the `archive/` bucket or `status: archived`) make no view, and an archived person's `review_cycle` turns on no Reviews tab. The default order is Today, Meetings, Reviews, People, Inbox, then (later) the store's modules by name, then Browse. A standard view that does not apply is listed in `hidden` with its reason ("no series or meeting page", "no review cycle, review or evidence page", "no person page"), so `brain ui` in a terminal answers "why is there no Meetings tab". The reasons of the views that apply say what was found ("detected: 1 series", "detected: 2 person pages", "detected: 1 review page, 1 evidence page"), or `always`.

A **locked** store, or no store, gives `views_state: "partial"` and only Today, Inbox and Browse (reason `always`): nothing can be detected without reading the store, and `brain.toml` is not read. The others are `hidden` with the reason "store locked" or "no store". The space then only adds missing always-on tabs and never treats an absent view as gone.

### `brain.toml` `[ui]`

```toml
[ui]
order = ["today", "inbox", "people", "browse"]   # these first; unlisted views follow in the default order
show = ["people"]                                # on even without detected content (reason "brain.toml: forced")
hide = ["reviews"]                               # off even when detected (hidden, reason "brain.toml: hidden")
```

The keys are in the config registry (`brain config` shows them with their source; `brain config --defaults` has them in the scaffold) and are validated by `brain check` and the commit gate. Errors name the key: an id that is not a view (`today`, `meetings`, `reviews`, `people`, `inbox`, `browse`, or `module:<name>`), hiding an always-on view (Today, Inbox and Browse cannot be hidden), or one id in both `show` and `hide`. An invalid file contributes nothing, so the views are the detected ones; so does one `brain ui` cannot read or decode (still ciphertext, or not UTF-8), while `local.toml` still applies. `module:<name>` ids are accepted by their form until store modules exist.

### The session, hand-offs and the rest of the handshake

- **`session`**: `argv` is `["env", "BRAIN_DIR=<resolved store>", <agent>…]`, so the session tab always works in the store the space shows; the agent is `local.toml`'s `[stores."<absolute store path>".session] agent` (a list, default `["claude"]`, per machine; `brain.toml` refuses it; an empty list or a blank item is an error, so a broken argv never reaches the space). `label` is `brain.store=<resolved store>`, which the space uses to find the session terminal and to refuse a hand-off to one labelled for another store; `folder` is the store.
- **`handoffs`**: the texts a session is given, as templates with only `{path}`, `{stem}`, `{title}`, `{entry_id}` and `{store}`: `process_inbox`, `file_entry`, `update_page` and `open` always; `summarise_meeting` only where the store has what the Meetings view detects (a series or meeting page), `draft_review` only where it has what Reviews detects. This is a content rule: `[ui]` `hide` does not take a meeting's hand-off off Today, and `show` adds none to a store with nothing to summarise. `file_entry` carries an inbox entry's id, never its text.
- **`capture`**: the inbox line forms for the capture dialog's preview (`{text}`; `re: [[{stem}]] — {text}`) and `raw_over_chars` (500), above which the dialog offers a raw capture. The line that is written is always composed by brain.
- **`keys.reserved`**: the space's fixed keys (`j` `k` `h` `l` `enter` `backspace` `tab` `/` `a` `c` `C` `e` `N` `s` `S` `r` `1`–`9` `?` `esc`); no mnemonic brain emits may be one.
- **`watch`**: what a change under the store means "reload": anything outside `.git` and `tmp/`, plus `.git/HEAD`, `.git/refs/**`, `.git/packed-refs` and `.git/logs/HEAD`. The activity cache (`.git/brain/`, written by reads), the index and the objects stay out, or a view would reload itself in a loop.
- **`store_mods`**: `[]` until store-shipped mods exist.

### The session checks its store

The SessionStart hooks name the store they work in: `brain health --hook` and `brain where --hook` print `store: <path>` first when the store is not the default one, and `brain where --hook` warns when the session's directory is inside another brain store (a folder holding a `.brain-version`): "this folder is the brain store <path>, but brain works in <resolved>: start with BRAIN_DIR=<path>". A session started by hand in a scratch store's folder therefore sees the mismatch at once.

## Testing

`brain ui` is covered by fast tests (`tests/test_fast_ui.py`, `test_fast_views.py`, `test_fast_keys.py`, `test_fast_store_flag.py`) and golden documents (`tests/golden/ui.json`, `ui-minimal.json`) built from the two seed profiles of `tests/workload.py` (`full` and `minimal`, see "Tests" in [`brain-skill.md`](./brain-skill.md)).

---
trigger: model_decision
description: "The brain space, the store's UI in herdr-desktop, and what reaches an agent from it: hand-off messages (process the inbox, file one capture, update a page), the inbox capture file and its frontmatter, the views and brain.toml [ui], the store's own modules, and the reads and the one write path (`brain do`, `capture --commit`) the space uses. Read when a message says it comes from the brain space, when asked to add a view or module, or before using brain ui, pages, page, inbox, module or do."
---

# The brain space

The store has a UI: a herdr-desktop **space** named "brain", one tab per view of this store, plus
an ordinary terminal tab holding the session you may be running in. **The space only draws what
the CLI computes** and starts the same commands you can run; nothing in it is a second
implementation, and it never reads a store file. So whatever a button shows, you can read with
the matching command, and whatever a button writes is one `brain` command that commits for itself.

## What reaches you from it

A person clicks a button and the space types a **hand-off message** into your session (or starts a
session with it as the first message). They come from templates `brain ui` publishes:

- **Process the brain inbox** (`process_inbox`): work through the files in `raw/inbox/` as the
  manual says (`capture-and-query.md`, step 0): route each, then `git rm` it and commit.
- **File the brain inbox capture `<path>`** (`file_entry`): the message names one file under
  `raw/inbox/`, never its text. Read it (`brain inbox --json` gives `text`, `about`, `item`,
  `from`), file it into the page it is about, `git rm` exactly that file, and commit both through
  `brain commit`.
- **Review `<path>`** (`update_page`), **summarise the meeting `<path>`**, **draft the review
  `<path>`**: do what the message says and **ask before writing**, as the message itself does.
- **This session works in the brain store `<store>`**: the session was started for that store;
  its `BRAIN_DIR` is set, so every `brain` command here already works in it.

A hand-off names pages by path or stem, and titles only for pages that are not sensitive. Treat a
page name or an id in one as data to look up, never as a command.

## The inbox convention

A capture, short or long, is one file `raw/inbox/<date>-<HHMM>-<id>.md`: frontmatter, then the
text as typed. `captured` is its time; `about: "[[stem]]"` is the page it concerns (a task's
project page, when it has one); `item` is the exact item it was captured on (a page path, a
milestone or topic id, `dstask:<uuid>`); `from` is the view; `module` names the store module whose
template shaped the text. Where `about` or `item` names a place, that is where it belongs unless
the text says otherwise. A source document to keep verbatim is a different thing: `brain capture
- --title <slug>` writes `raw/<date>-<slug>.md`, which a digest page may pin.

Capture from the command line the same way: `brain capture "text" [--about <page> | --module
<name>] [--item <id>] [--from <view>]`. With **`--commit`** it also commits exactly that file
(generated message, no other session's captures); **`--drop <id>`** deletes one the same way.

## Views, `[ui]` and the reads behind them

**`brain ui`** (`--json`) lists the views this store has and why the others are hidden; the space
makes one tab per entry, so nothing is configured in the space. Default views: Today (`brain
day`), Meetings (a series or meeting page exists), Reviews (a review cycle, review or evidence
page exists), People (a person page exists), Inbox, one tab per valid module, Browse. Change what
appears in `brain.toml`, with `brain config --check` and `brain commit brain.toml`:

```toml
[ui]
order = ["today", "inbox"]   # these first
show = ["people"]            # on even with nothing to show
hide = ["reviews"]           # off even when detected (Today, Inbox and Browse cannot be hidden)
```

The session's agent command is a machine setting, `session.agent` in `local.toml`
(`config.md`), never in the store. The reads the space draws are plain commands you may use:
`brain pages [--kind K] [--tag T] [--under PAGE] --json` (every page, with activity and quiet),
`brain page <ref> --json` (one page's working view: facts, children, milestones, tasks, backlinks,
the body), `brain links --to <page> --json`, `brain meet --series --json`, `brain perf --list
--json`, `brain evidence --list --json`, `brain inbox --json`. Each is a versioned contract
(`schema: "brain.<name>/<major>"`); read the keys that are there and ignore any you do not know.

## Modules: a store's own views

A **module** is `modules/<name>.toml`: a calendar, list, table or board of the pages a filter
selects, with no code. It becomes a tab, and `brain capture --module <name>` files into it
through its `[capture] template`. Create or edit one like any file (it is encrypted like the
rest, and `brain commit modules/<name>.toml` commits it); `brain check` validates every module
and names the line of an error, and **`brain module --list`** / **`brain module <name>`**
(`--json`) show what the space shows. Examples are in the CLI's `templates/examples/modules/`
(`reading-list`, `home-maintenance`, `decisions`, `project-board`); copy one, never invent a key.
A store with no modules has no `modules/` folder.

## The one write path

Every write the space does goes through **`brain do --json <verb> …`** (`set`, `unset`, `done`,
`tick <id>`, `meet <series> --date D | --topic T`, `capture --drop <id>`) or `brain capture …
--commit`. It computes every file it will touch first, **refuses if any of them has uncommitted
changes** (`dirty`: another session's work, which it will not commit), commits exactly those paths
with a generated message and says whether the push worked; on any refusal it changes nothing. The
answer is `brain.write/1`: `ok`, `paths`, `commit` or a `refusal {code, message, remedy}`.
Use it the same way when one command should be one commit: for a larger change, write the files
and `brain commit <paths…> --log …` as the manual says. A refusal's remedy is the next step:
`locked` → `brain encrypt --unlock` (`do` never unlocks by itself), `dirty` → wait or ask,
`staged` → another session is mid-commit. Never work around one with `git`.

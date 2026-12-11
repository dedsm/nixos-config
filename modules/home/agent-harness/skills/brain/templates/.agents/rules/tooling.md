---
trigger: model_decision
description: "How the brain CLI behaves: the writers, dates from the clock, review, capture, reindex, the four git hooks and what the gate rejects, auto-push, health and its tokens, notifications, activity, config and day, and every verb's guarantees. Read when a command's behaviour, a gate rejection or a health flag needs explaining."
---

# The `brain` CLI — how it behaves

The command list is in `AGENTS.md`; this is what the commands guarantee.

- **Writers** (`new`/`set`/`unset`/`tag`/`done`) are the reason frontmatter stays clean: they
  only ever emit legal enum values and ISO dates, and stamp `updated`/`started`/`finished` for
  you. Reach for them instead of typing YAML — including `unset` to drop an optional field (it
  refuses required ones), rather than hand-deleting a line. `meet`, `evidence` and `perf` write
  the 1:1 and review shapes (`meetings-and-reviews.md`).
- **Dates come from the clock, never from the corpus.** The writers and `brain log` date
  everything from the system clock; `brain today` is the authoritative "now". **Never read a date
  out of `log.md`, git history, or a page and treat it as today** — those are recorded facts, not
  the current date. If you must write a date by hand (e.g. a relative `due` like "next Friday"),
  get today from `brain today` (or `date +%F`) and compute from it.
- **`review` writes nothing.** It is the generated half of a "now" page — the goals rollup
  (children, milestones, orphaned/stalled), focus, work grouped by `attention`, blocked, overdue,
  what's gone quiet, oversized pages, recent log, open dstask, pending inbox. Start any session
  on this store with it. Because it produces that picture on demand and always current, there is
  no reason left to hand-maintain a copy of it anywhere.
- **`capture` is the zero-friction path in.** One line from any terminal, no session, no schema —
  which matters because second brains die at capture, not at retrieval. Substantial material
  (`- --title <slug>`) lands as its own immutable `raw/` file instead of an inbox capture.
- **`reindex`** makes `index.md` — and the directories' "Where they appear" columns — a
  projection of the pages. You rarely call it by hand: the pre-commit hook regenerates and stages
  them on every commit, from the *staged* tree (`reindex --staged`). Run it explicitly only to preview the catalog, or use
  `brain reindex --check` (exits non-zero if stale) as a drift detector.
- **The gate** is four git hooks, shims that `brain hooks --install` writes (the rebuild runs it
  on every switch; `brain hooks --check` says whether git will run them; the logic is in the
  CLI, as `brain hook <name>`). **pre-commit** regenerates `index.md` and the generated columns
  **from what is staged**, stages them, then runs `brain check --staged` on the staged
  versions, so a malformed page is **rejected** whoever wrote it, and another session's unsaved
  pages stay out of your catalog. **commit-msg** accepts only a generated message. **pre-push**
  refuses to push anything that is not ciphertext or has a free-text message. **post-commit**
  pushes. `brain commit` and `brain sync` refuse when the hooks are not installed. Run
  `brain check` first for fast feedback.
  `check` reports enum, required-field and date problems, **broken or ambiguous internal links**
  (a whole-store pass; under `--staged` links resolve against the *git index*, so an untracked
  draft cannot satisfy one) and the state readings below as **errors**, and softer issues
  (done without `finished`, relative markdown paths) as **warnings**. So **create a page
  before linking it**, and **stage a new page together with the pages that link it**. It rejects
  a **state reading** (a status word beside an issue key, a PR ledger, an issue tally) only on
  the lines a commit **adds**; the whole store is a `--strict` warning (`tracker-standings.md`).
  It also refuses a misspelt field, a `brain.toml` error, a parent cycle, a malformed dated
  milestone, a staged plaintext file, a conflict marker and the sensitive-page rules
  (`meetings-and-reviews.md`, `encryption.md`). Deferrals while the store is behind the CLI cover
  only what a pending migration is about (a retired `kind`, `progress`, state readings).
- **Auto-push**: the post-commit hook pushes when a remote exists. If the remote moved it
  **reconciles**: `pull --rebase`, push again. It never force-pushes, and an unreachable remote
  is non-fatal (`health` reports unpushed commits). It never rebases over **uncommitted
  changes**, which are usually another session's work: the commit stays unpushed, and a later
  commit from a clean tree pushes it. A refusal by the pre-push check is printed and stops it.
  When two machines changed the same file the rebase is aborted, the commit stands and it says
  so: follow "Two machines changed the same file" in `encryption.md`.
- **`config`, `day`, `health`, `review`, `activity`, `notify`**: `brain config` shows every
  threshold and where it came from (`config.md`); `brain day` is the pick list and `brain health`
  the tokens (`daily.md`); `brain activity` lists each page's last activity (`--warm` builds
  the cache, which the post-commit hook and `sync` do for you); `brain notify` decides whether a
  notification is due, from `[notify]` in `brain.toml` (a machine's `local.toml` overrides it);
  `brain q --due-within N` lists what is dated in the next N days. The tags that make a task
  owed or waiting are the keys `tasks.owed_tag` and `tasks.waiting_tag`; name the keys, not
  their values.
- **`init`, `clone`, `encrypt`, `hooks`, `version`, `sync`**: `brain init` makes an encrypted
  store (no commit), `brain clone` copies one and installs its hooks, `brain encrypt` unlocks,
  locks, re-points the filter and reports the state (`encryption.md`), `brain version` compares
  the CLI and the store, `brain sync` refreshes the manual and scaffold and stamps (refused in a
  locked or plain store).
- **Ambient vitals — `brain health`**: the detectors compress into tokens, one line each with
  its remedy, silent with exit 0 when all is well. Each harness's SessionStart hook injects them,
  and a timer raises a notification when no session happens. React: oversized log →
  `brain rotate-log` and commit (mechanical, no approval needed); behind the remote →
  `git -C <store> pull --rebase` **before** writing anything; a store token → its remedy;
  the rest → the REVIEW pass.

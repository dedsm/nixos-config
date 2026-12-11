---
trigger: model_decision
description: "brain day, the daily view: the pick list and how it is ranked, its sections, dated items and milestones, limits, the dstask reader, health tokens and their two classes, sensitive items, and the JSON contracts. Read when the user asks what to do now, what is overdue or owed, or when a Workload line, a token or a limit needs explaining."
---

# `brain day` — what to pick up today

`brain day` is the answer to "what now". It reads the store, dstask and git in one pass,
**never writes and never fetches** (it reports when the store last fetched), and exits 0
whenever it ran. Without a store it says so. `--full` adds every section and the tokens,
`--json` prints the `brain.day/1` document, `--no-dstask` leaves dstask out. `brain review` is
the long briefing; reach for it for "the state of things", `day` for "what next".

- **Header and limits line:** the date, store version, source states (dstask, git, the activity
  clock, encryption, the remote), then each configured limit as `name used/max` with a warning
  mark when over. The numbers are the store's; never quote a limit you have not just read.
- **The pick list** has `day.pick_max` places. Each item appears once, at its best reason, in
  this order: `overdue`, `owed_alert` (an owed task past its alert), `due_lead` (inside its
  lead), `meeting_today`, `focus` (a live `attention: focus` page with a `next`), `owed`,
  `due_soon`, `quiet`. `day.focus_reserve` places are kept for `focus` work so a long overdue
  list cannot push it all off. What did not fit is counted on the counts line.
- **Sections** (the keys of `sections` in the JSON): `overdue`, `owed`, `due_soon`, `meetings`,
  `prepare` (reviews coming up), `in_flight`, `quiet` (work past its threshold, then stalled or
  orphaned goals), `waiting`, `blocked`, `horizon` (half- and year-goals), `unscheduled` (planned
  work with no date, which never goes quiet). Every workload token has an item in a section.
- **Dated items** come from three places: a page's `due`, an unticked dated milestone (a line
  `- [ ] YYYY-MM-DD — <text>` under `## Milestones`, a real date, an em dash, then text), and a
  dstask task's `due`. Overdue starts the day after the date; due today is due soon. A lead
  above 0 (`lead_days` on the page or an ancestor, else `due.lead_days`) makes it push. A
  line that starts like a date but is not that form is invisible, so the gate refuses it.
- **dstask** is read with `show-open --` (an active context cannot hide tasks). Its state is
  `ok`, `unavailable` (with the reason: a failure or a timeout is never "no tasks"), `absent`,
  `off` (`local.toml`) or `skipped`. Tasks with the `tasks.owed_tag` are **owed**, with the
  `tasks.waiting_tag` **waiting**; a task's people are the person pages whose tag it carries,
  and its `context` is what the store says of it: the pages that name it (`dstask:<uuid>`), its
  project page (its dstask `project:` as a stem) and its creation date. What to write in a task,
  and where: `meetings-and-reviews.md`.

## Tokens and the Workload line

`brain health` turns the same state into **tokens**, each with a class and a remedy, and
`brain health --json` lists them. **Store** tokens (version drift, a broken link, a missing
hook, a degraded clock, a locked store, a config error...) are mechanical: run the remedy
the token names. **Workload** tokens (`overdue`, `quiet`, `owed`, `due_soon`, `meetings`,
`review_missing`, `limit`, `goals`) are decisions of the user's: answer with `brain day`.

The session hook adds at most one `Workload:` line. It is **information, not a to-do**:
mention it only when the user asks about their work, and offer a store token's remedy once,
never twice. Anything sensitive is counted, never named, in the hook, the notification and
every text that leaves the machine (`day` itself, run by the user, shows titles and marks
those items `sensitive`).

A **locked** store has nothing to read: `day` and `health` print one line (`brain encrypt
--unlock`) and never unlock it; the first writer or page read does, see `encryption.md`.

## Contracts

`brain day --json` is `brain.day/1` and `brain health --json` is `brain.health/1`. Their JSON
Schemas ship beside the CLI in the skill directory: `schemas/brain.day.v1.json` and
`schemas/brain.health.v1.json`. Every key is always present (`null` or `[]` when empty), dates
are `YYYY-MM-DD`, consumers ignore unknown keys, and the Claude Code pane prints
`summary.line` without counting anything itself. A day item has a `type` (`page`, `milestone`,
`task`, `meeting`, `review`), an `id`, its dates and threshold, and `sensitive` and `flags`.

## Notifications

A fixed timer runs `brain notify --claim` every 15 minutes; the **store** decides when a slot is
due, from `notify.days` and `notify.at` (a machine's `local.toml` may override). A missed slot
fires once. `brain notify --status` prints the schedule and the next slot. The text is
`brain health --notify`: every token, workload first, and with `notify.repeat = "change"` only
what changed, marked `new:`.

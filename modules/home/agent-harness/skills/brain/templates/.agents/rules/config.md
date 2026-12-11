---
trigger: model_decision
description: "The store's settings: the brain.toml tables and what each controls, the machine-only local.toml, the page fields that override a setting for one page (quiet_days, lead_days, ...), precedence with a worked table, and how to see what is in force. Read before changing a limit, threshold or notification schedule, or when a page is quiet, due or over a limit for a reason you did not expect."
---

# Settings: `brain.toml`, `local.toml`, `brain config`

Every threshold the CLI applies is a key in `brain.toml` (store root, tracked and encrypted like
every file), with a built-in default. **Never write a number a key owns into a page, a rule or a
reply** ("at most N goals"): say "the configured limits" and run `brain config`.

- `brain config` lists every key with its value and **where the value came from** (`default`,
  `brain.toml`, `local.toml`), then the built-in rules that are not configurable. `--json` is the
  same as data, `--check` validates both files (exit 1 on any error), `--defaults` prints the
  scaffold the shipped `brain.toml` is made from (every line commented out, so a store with
  no file behaves like one with the defaults), `--page <ref>` prints one page's chain (below).
- To change a setting: uncomment its line in `brain.toml`, edit, `brain config --check`, then
  `brain commit brain.toml`. An invalid file contributes nothing (the built-in values apply)
  and raises the `config` token; `brain check` names the line.

## The tables

| Table | What it sets |
|---|---|
| `[limits.focus]`, `[limits.active]`, `[limits.tracking]` | how many pages each group may hold (`max`, 0 = no limit) and which pages count: `kinds`, `statuses`, `attentions` (`none` = no `attention`), `owner` (`any`, `me`, `other`). A page counts in every group that selects it. Above `max` the `limit` token fires |
| `[quiet]` | days without activity before work is quiet: `focus`, `ordinary`, `tracking`, `blocked` (0 = blocked pages are never quiet), and `goal_stall` for a goal and all its live children |
| `[due]` | `window_days` (how far ahead dated items are listed) and `lead_days` (days before a due date that it pushes; 0 = no push) |
| `[tasks]` | `owed_tag` and `waiting_tag` (the dstask tags for what you owe and what you wait on), `owed_alert_days`, `timeout_seconds` |
| `[verify]` | `grace_days` after `created` before unverified live work is flagged |
| `[notify]` | `enabled`, `days`, `at`, `repeat` (`always` or `change`) |
| `[meetings]`, `[reviews]` | a series' `grace_days` and the `lead_days` of upcoming meetings and reviews; your own review's `cycle` and `anchor` |
| `[schema]` | `extra_fields`: frontmatter keys this store adds (otherwise an unknown key warns) |
| `[day]` | `pick_max` and `focus_reserve` of the pick list |
| `[ui]` | the brain space's views (`app.md`): `ui.order` (these first), `ui.show` (on without content), `ui.hide` (off even when detected; Today, Inbox and Browse cannot be hidden). Ids: `today`, `meetings`, `reviews`, `people`, `inbox`, `browse`, `module:<name>` |

A zero usually means "off" or "never": read the line `brain config` prints for the key.

## `local.toml`: this machine only

`$XDG_CONFIG_HOME/brain/local.toml` (`~/.config/brain/` by default) holds one
`[stores."<absolute store path>"]` table per store with **only** `tasks.enabled`, the
`notify.*` keys (a machine may be quiet, or have no dstask, while the store's schedule stays) and
`session.agent`, in a `[stores."<path>".session]` table: the command the brain space starts as
the store's session, a list of words (default `["claude"]`). `session.agent` is `local.toml`'s
alone (`brain.toml` refuses it), because the agent is a property of the machine. It is not in
the store. Any other key is an error; a bad value is a warning in `brain check` and an error in
`brain config --check`.

## Page fields that override a setting

| Field | On | Overrides |
|---|---|---|
| `quiet_days` | project, initiative, area | `quiet.<attention>`; inherited by descendants **without** an `attention` only, so an area's long threshold cannot loosen focus work. 0 = never quiet |
| `lead_days` | a page with `due` or dated milestones, or an ancestor | `due.lead_days` |
| `owed_alert_days` | person | `tasks.owed_alert_days` |
| `dstask_tag` | person, series | the page's stem as its tag |
| `grace_days` | series | `meetings.grace_days` |
| `review_cycle`, `review_anchor` | person | `reviews.cycle`, `reviews.anchor` |
| `horizon` | goal | (quarter, half or year; not a threshold) |

Set them with `brain set <page> <field> <value>`; `brain unset` removes one.

**Precedence**, lowest to highest: built-in default, `brain.toml`, `local.toml` (machine keys),
the nearest ancestor's page field, the page's own field, a command-line flag for that run
(`--stale N`). Worked example: `quiet.focus` 5, `quiet.ordinary` 10 in `brain.toml`, and an
area with `quiet_days: 30`:

| Page under that area | Its own field | Threshold | Set by |
|---|---|---|---|
| project, `attention: focus` | none | 5 | `brain.toml` (the area's 30 does not apply: the page has an `attention`) |
| project, no `attention` | none | 30 | the area |
| project, no `attention` | `quiet_days: 0` | never quiet | the page |
| project, `attention: focus` | `quiet_days: 2` | 2 | the page |
| any page, `brain health --stale 7` | any | 7 | the flag |

When something is quiet, due or over a limit and you do not know why, run
`brain config --page <ref>`: it prints the page's dates and every layer that could set each
setting, the winner marked, and the page's last activity with its evidence. What counts as
activity is in `review-and-lint.md`.

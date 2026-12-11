---
trigger: model_decision
description: "1:1 and group meeting series and their meeting pages, topics carried forward, promises kept in dstask, performance reviews and evidence, review cycles, and the neutral IDs (n-xxxxxx) that keep a person out of file names. Read before creating or editing a series, a meeting, an evidence or review page, or renaming a page that is about a person."
---

# 1:1s, meetings, reviews and evidence

Four page shapes, all `kind: resource`, each marked by a tag. None records what is current: the
last and next meeting and whether a series is overdue are computed from its meeting pages.

| Shape | Tag | Fields |
|---|---|---|
| a **series**: a recurring 1:1 or group meeting | `series` | `with` (person pages, required), `cadence` (`1w`, `2w`, `1m`), `grace_days`, `dstask_tag` |
| a **meeting page** of a series | `event` | `parent` is the series |
| a **perf review**: one occasion, one `due` date | `perf-review` | `subject` (a person; absent = yours), `due` (required) |
| **evidence**: one page per subject | `evidence` | `subject` |

Create them with `brain new resource --series --with pat-doe [--cadence 1w] [--title T]
[--parent P]`, `--perf-review [--subject pat-doe] --due D` and `--evidence [--subject pat-doe]`.
The person pages must exist first (`--person`). Series and meeting pages come out of
`brain reindex` into `mocs/meetings.md`; never edit it.

## Neutral IDs: a person never appears in a file name

git never encrypts a path, and every commit lists the paths it touched. So a **sensitive** page
(a series and its meetings, and a perf review or evidence page about another person) has a
neutral stem, `n-` and six random characters (`resources/n-7wq2mf.md`, its meetings at
`resources/n-7wq2mf/<YYYY-MM-DD>-n-7wq2mf.md`), drawn by `brain new`, which refuses a slug for
these shapes. Two gate rules enforce it:

- **N1**: every sensitive page has a neutral stem, and a meeting page sits at its series' path.
- **N2**: a commit with a sensitive page does not also stage a person page it names (`with`,
  `subject`), because together they tie the ID to the person. Commit the people first
  (`brain commit areas/example-area.md resources/pat-doe.md`), the sensitive pages after. A root commit is exempt.

**A neutral ID never changes**: change what a page says with `brain set <page> title …`. The one
rename is `brain mv <stem> --neutral`, for a sensitive page that still has a readable stem (a
store moved from an older version): it gives the series and every meeting a fresh ID, rewrites
the links, prints `renamed <old> → <new>` per file and the `dstask … modify` lines for open
tasks tagged with the old stem. When it prints "N2: … commit them in this order", run those
`brain commit` lines as printed. Your own review and evidence page keep readable stems.

## Meetings

`brain meet <person-or-id> [--date YYYY-MM-DD|today]` creates the meeting page (or refreshes the
one that exists, never a `done` one); `--prep` is read only (last and next, open topics,
promises, the last decisions); `--list` shows the meetings. A page has `## Topics`,
`## Promises`, `## Notes` and `## Decisions`.

- **Topics** are checkboxes. One keeps its identity (`↩ <origin date>#<hash>`) when carried to
  the next page, however it is reworded. `meet` carries every open topic; strike one through
  (`- [ ] ~~text~~`) to drop it on purpose. The gate refuses a new meeting page that misses an
  open topic.
- **Promises** are a generated region: the open dstask tasks for the series' people. Never
  type into it.
- **Notes and decisions** are yours: what was said and decided, as facts. Mark the meeting held
  with `brain done <page>`.

## Promises live in dstask

What you owe someone and what you wait on is a dstask task, so it has an age and an owner:
`dstask add "<what, in plain words>" +<owed tag> +<person tag>` (the tags are `tasks.owed_tag`
and `tasks.waiting_tag` in `brain config`; the person tag is their `dstask_tag`, else their
stem). **Write what, never a judgment**: dstask is not encrypted and not part of the store, so
a summary holds the action ("send the draft"), never an opinion of a person, and never a page
name. An owed task alerts when it is older than its threshold (`owed_alert_days`).

**The store says where a task came from**, since dstask cannot. When you add one, write a line
on the page where it arose (the meeting's notes, the project page) that says what was asked and
names the task by uuid: `- Pat asked for the options audit by Friday (dstask:<uuid>)` (`dstask
show-open --` lists the uuid; the first eight hex digits do). Set the task's `project:` to the
stem of the page it belongs to. `brain day` shows both on the task (its `context`): the pages
that mention it, with their dates and that line, and its project page. A meeting's generated
Promises list does not count as a mention.

## Evidence and reviews

- **`brain evidence [<person>] "<what happened, and its impact>" [--page REF] [--from PERSON]
  [--date D]`** prepends a dated line to the subject's evidence page (found by `subject`, not by
  name). The page is **prepend-only**: the gate refuses an edited, removed or reordered line.
  Add a line when the thing happens, not at review time.
- **A review page** has `## What is judged`, `## Assessment`, `## Evidence`, `## Outcome`. It never
  counts toward a limit or goes quiet; its `due` gives overdue and the lead.
  **`brain perf <review> [--write] [--json]`** assembles the evidence since the previous review of
  that subject (for you: the work finished, the log entries and the owed tasks resolved or late;
  for a person: held meetings, tagged tasks and evidence lines); `--write` fills the generated
  region under `## Evidence`; the assessment is your judgment, written by hand and approved.
- **Cycles:** `reviews.cycle` and `reviews.anchor` (yours) or a person's `review_cycle` and
  `review_anchor` make `review_missing` fire when a date is near with no page;
  `brain perf --new [<person>]` creates it.
- Nothing about a person's performance goes anywhere but these pages: not a commit message, a
  dstask task, a file name, a log kept elsewhere or a reply to anyone else.

# Manual run of the brain space (the owner's, or a builder the owner lets create one scratch space)

Creating and showing a space changes the person's window, so no test does it. The render snapshots
(`run.py`) and `herdr-app check` cover what can be checked without one; this file is the rest. Use a
scratch store only: a development copy refuses to load without one (`assemble.py` and `data.js`).

## Pre-build checks (design v21, plan "Pre-build checks")

Results of the checks the plan's author ran in a prototype space on 2026-12-10, with focus never
moved. V1(b) and V1(c) and V2(a)'s task delivery are for the actions package and are not answered yet.

- **V1 (space and tab life)**: (a) `space.new {tab: "shell"}`, `tab.new {mod}`, then `tab.close` of the
  shell tab: **confirmed**, a space with only mod tabs stays listed and usable, and
  `tab.close {id, confirmed: true}` works without moving focus. `brain-open` therefore closes the shell
  tab it makes the space with, once a view tab exists. (b) an edit tab started with
  `tab.new {argv: [<brain>, "edit", <path>]}`: after the editor exits, is `program.shell` true, and does
  `tab.close {id, confirmed: true}` close it? Not run. (c) the same through `hc run --rm`. Not run.
- **V2 (session start and send)**: (a) `tab.new {argv: ["env", "BRAIN_DIR=<scratch>", "claude"], focus: false}`
  **works**: `env` as argv[0] starts Claude Code and `hc ls` reports `agent: "claude-code"`; the task
  text arriving is not checked. In a folder never trusted before the agent starts `blocked` (the trust
  dialog), so the space must say "answer the trust prompt in the session tab" for that status.
  (b) a finished, unwatched agent: not run. (c) after the agent exits the terminal stays, now
  `agent: "zsh"` with no agent status (`hc` calls it `silent`); `hc send --if idle` refuses it
  ("t21 is silent, not idle", nothing typed) and also refuses a `blocked` agent. So the hand-off rule
  (send only with `--if idle`, to a terminal whose agent is the configured agent; a terminal whose
  agent is a shell gets a new session) holds. (Used by the actions package, not by this one.)

## Steps (a scratch store from `seed --profile minimal`)

Run in a shell with `HOME`, `BRAIN_DIR` and git's global config pointed at a scratch folder, as the
acceptance preamble does, never the real store:

```sh
python3 tests/workload.py seed $S --profile minimal
python3 herdr-mod/tools/assemble.py --all --brain "python3 $SK/brain.py" --store $S --out $X/mods
```

1. Copy `$X/mods/brain` and `$X/mods/brain-open` into `~/.config/herdr-app/mods/` (the one step that
   touches the app folder; remove them after) and open the palette entry "Brain: open". A space "brain"
   appears with the tabs Today, Inbox and Browse only (its shell tab is closed once they exist); each header shows
   `store: <scratch path>` in the accent colour.
2. Today draws the pick and the sections that have items, no Meetings part. `j`/`k`, `enter`, `h`,
   `tab`, `/`, `r`, `?` and `1`-`3` work; a click selects; right-click or `a` lists the item's actions
   read-only.
3. In a shell: `brain --store $S new resource --series --with <person> ...` (a series page), then
   `brain --store $S commit <paths>`. Within a second the **Meetings** tab appears (the shown copy
   reconciled it), after the existing tabs, without moving focus.
4. Archive the series (`brain set <series> status archived`, commit). The Meetings tab stays and shows
   "this store has no Meetings" with the reason. Re-run "Brain: open": it offers to close the stale tab;
   "Leave them" keeps it.
5. Add `modules/*.toml` from `templates/examples/modules/` and commit: one tab per module appears
   (calendar, table, list, board); `[`, `]` and `.` move a calendar's months.
6. Lock the scratch store (`git-crypt lock` in the scratch store only): every tab shows the locked panel
   with its remedy and the tabs stay.
7. Take a screenshot per tab with `herdr-app shot`.
8. Close the space, remove the two mod folders from `~/.config/herdr-app/mods/`, delete the scratch store.

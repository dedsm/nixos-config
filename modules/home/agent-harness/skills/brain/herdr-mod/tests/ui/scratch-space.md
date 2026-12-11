# Manual run of the brain space (the owner's, or a builder the owner lets create one scratch space)

Creating and showing a space changes the person's window, so no test does it. The render snapshots
(`run.py`) and `herdr-app check` cover what can be checked without one; this file is the rest. Use a
scratch store only: a development copy refuses to load without one (`assemble.py` and `data.js`).

## Pre-build checks (design v21, plan "Pre-build checks")

Results of the checks the plan's author ran in a prototype space on 2026-12-10, with focus never
moved. V1(b), V1(c), V2(a)'s task delivery and V2(b) are checks of the actions package's manual run
(steps 9-23 below); the mod is written to the safe side of each (see the notes beside the steps).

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
  Since changed: a hand-off is now sent with a plain `hc send` whatever the session is doing (a busy
  agent queues it; hc still refuses a `blocked` one), and only a terminal whose agent is a shell gets a
  new session (`docs/brain-space.md`, "The session tab").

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

## Actions, capture and the session (steps 9-23)

Run these before step 8 (which closes everything). Same scratch store and mod copies as above (copy `brain-capture` and `brain-undo` into the app folder
too, then remove them). Nothing here is run by a test, and none of it may touch the real store.

9. Capture **About** (select a page, `c`, type, ctrl/cmd-enter or the Save button) and **Inbox** (`C`, or the palette entry "Brain:
   capture…"): the dialog names the target before you type, the preview line matches what the Inbox
   tab then lists, the commit message is generated. The toast says "about <stem>", never a title.
10. Capture twice within ten seconds, click the toast: the undo dialog lists both with their text, the
    newest selected; enter removes only that one (a second commit). **Drop** an older entry from the
    Inbox tab.
11. A `do set` from a page's buttons (Set next, enter in the field): the page refreshes through the
    watch, `git log` shows a generated message. Press the action's mnemonic instead of the button.
12. A `dirty` refusal: edit the page in a shell first, then run an action on it. The dialog shows brain's
    message and `brain commit <path>` as the remedy; Copy remedy puts it on the clipboard; **Show page**
    opens the page in the space (the dialog puts the stem in `shared("brain.focus")` and sends the
    argument-free command `brain.show` to a copy; if no page opens, which copy `run("brain.show")`
    reaches is the thing to look at).
13. **Start meeting** on a series with a meeting today (only a store with series shows it; none in a
    `minimal` store).
14. A hand-off creating the session (`S` on a page): the first message in the new tab is the hand-off,
    `env` there shows `BRAIN_DIR` = the scratch store, and `hc ls --json` lists the label
    `brain.store=<path>` on its terminal. In a folder Claude Code has not been trusted in, the agent
    starts `blocked`: a hand-off then types nothing and says the session waits.
15. `/exit` in the session, then a hand-off: nothing is typed into the shell; the label comes off and a
    new session starts with the hand-off as its task.
16. V2(b): send a hand-off while the session is `working`, and again after it finished a turn you did
    not look at (`done`): both are typed, the first queued by Claude Code, and a toast says "Hand-off".
    Leave a permission dialog open (the session `blocked`) and send one: hc refuses, nothing is typed,
    and a "Not done" toast says why.
17. **Edit** (`e`, nvim, save): the view refreshes, the commit is generated, **the edit tab closes and no
    idle shell tab is left**. This is V1(b): if `program.shell` is not true again after the editor
    exits, the tab stays; the `hc run --rm` form (V1(c)) is the alternative.
18. **Unlock** on a locked scratch clone (the locked panel's button): the unlock tab asks for the PIN
    there and closes by itself once the store is unlocked, **also when the PIN was already cached and the
    command ends within a second** (the tab goes within about eight seconds, never stays as a shell); the
    views reload and reconcile.
19. **Unlock from a refusal**: lock the scratch clone while a brain tab is open, run an action (the dialog
    refuses with `locked`), press **Unlock**: the dialog closes, the unlock tab asks for the PIN, and the tab
    closes by itself after the unlock (the open brain tab closes it; the dialog could not). Do the same
    from the capture dialog (save while locked, then **Unlock**). `shared.json` lists the tab under
    `brain.watch` while it is open and no longer afterwards.
20. **Keyboard in dialogs**: open an action with a text, a date and a page input: the cursor is in the field
    at once (type without clicking), enter runs it, and for an action with a confirmation the next
    enter or `y` answers it after the field went.
21. **Multi-line capture**: paste two lines into the capture dialog (`c`): the preview shows one line, the
    "Save as a raw capture" row appears with its file name field (the button only once a name is typed),
    and that button writes `raw/<date>-<name>.md` with both lines; the toast names that file. Check which
    keys the text field itself sends as "submit" (plain enter should be a new line; ctrl/cmd-enter saves,
    ctrl/cmd-shift-enter saves and sends `process_inbox`), and that a save made by both the key and a
    submit event is written once.
22. **Undo window**: save a capture, wait over ten minutes (or set the clock back in the scratch
    shared.json) and click an old toast: the undo dialog no longer lists that capture.
23. **Capture About for a sensitive page**: the chip shows the page's title, the toast the stem.
24. **One target for the keys**: on Today select a row, follow a wikilink in the detail to another page,
    and look at the footer and the buttons: both name the page shown. Press its mnemonic (a harmless
    one such as `n`, then cancel): the dialog's page is the one in the panel. Press `j` without opening
    and check that the buttons, the footer, `a`, `e` and `c` still all name the page the panel shows.

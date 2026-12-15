# herdr-mod

The brain space's herdr mods (docs/brain-space.md). `common/` is the code every mod shares, copied
beside each mod's own files by `tools/assemble.py` (a mod cannot import another mod's files):

- `brain/`: the view mod, one copy per tab; `props.view` is a view id from `brain ui --json`.
- `brain-open/`: the "Brain: open" overlay that finds or creates the space and adds a tab a view lacks.
- `brain-capture/`, `brain-undo/`: the capture dialog (palette entry "Brain: capture…", `c`/`C`) and the dialog
  the "saved" toast opens to drop a recent capture. The actions popup and the dialog that runs one write are
  copies of `brain` opened with `props.flow`.
- `tests/ui/run.py`: render snapshots (developer-run; needs `herdr-app`; `--all` renders every case in
  parallel, `-j N` at once, each in its own temporary folder under `TMPDIR`; the one `lines` case prints
  every pure decision table of the actions package as text, each headed `lines-<kind>`; `--all` also names
  any snapshot no case renders), `tests/ui/snapshots/` and
  `scratch-space.md` (the manual run). `../tests/test_fast_mod_rules.py` is the source scan the Nix check runs.

The folder is installed by the herdr module (`dedsm.herdr.brain`): `brain.nix`'s `herdrMod` runs
`tools/assemble.py --all` with the build's `brain` and `nvim`, and `modules/home/herdr` copies each mod
into `~/.config/herdr-app/mods/` (docs/brain-space.md, "Packaging"); `tests/` stays out of it.

The mod renders what brain computes; read the rules at the top of `tests/test_fast_mod_rules.py`
before adding code. Snapshots use the golden documents of `../tests/golden/`: the detail panel
beside a list shows a golden page, not the selected row's own page.

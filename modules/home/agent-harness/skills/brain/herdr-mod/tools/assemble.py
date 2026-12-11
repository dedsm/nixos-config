#!/usr/bin/env python3
"""Assemble herdr mod folders from this directory (brain v21, design §6.1-6.3).

A mod cannot import another mod's files (design lab 13), so the code every mod
shares lives in `common/` and is copied beside each mod's own files, together
with a `config.js` written from `common/config.js.in`:

    assemble.py --mod brain --brain /nix/store/…/bin/brain --out DIR
    assemble.py --mod brain --brain "PYTHON /path/to/brain.py" --store SCRATCH --out DIR
    assemble.py --all --brain /nix/store/…/bin/brain --nvim /nix/store/…/bin/nvim --out DIR

`--brain` is the CLI's argv prefix (split like a shell). A copy that runs a
checkout's brain.py (not under /nix/store) must name the scratch store it works
on: reads write the activity cache, so it may never fall back to the real one
(design §8.1). The mod passes `--store` to every call when STORE is set.
"""

from __future__ import annotations

import argparse
import json
import shlex
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
NOT_MODS = {"common", "tools", "tests"}


def mod_names() -> list:
    return sorted(p.name for p in HERE.iterdir()
                  if p.is_dir() and p.name not in NOT_MODS and (p / "main.js").is_file())


def config_text(brain: list, store: str | None, nvim: str) -> str:
    template = (HERE / "common" / "config.js.in").read_text(encoding="utf-8")
    values = {"@BRAIN@": brain, "@STORE@": store, "@NVIM@": nvim}
    for token, value in values.items():
        if token not in template:
            raise SystemExit(f"assemble: config.js.in has no {token}")
        template = template.replace(token, json.dumps(value))
    return template


def assemble(mod: str, brain: list, store: str | None, nvim: str, out: Path,
             src: Path | None = None) -> Path:
    """Build one mod folder. `src` overrides where the mod's own files come from (the render-snapshot
    harness mods live under tests/ and are not mods the app installs)."""
    if src is None and mod not in mod_names():
        raise SystemExit(f"assemble: no mod {mod!r} (have: {', '.join(mod_names())})")
    src = Path(src) if src is not None else HERE / mod
    if not brain:
        raise SystemExit("assemble: --brain names no command")
    if store is None and not brain[-1].startswith("/nix/store/"):
        raise SystemExit(f"assemble: {brain[-1]} is not under /nix/store, so this development "
                         "copy needs --store: a scratch store it may read and cache into")
    out = Path(out)
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"assemble: {out} exists and is not empty")
    config = config_text(brain, store, nvim)
    out.mkdir(parents=True, exist_ok=True)
    for f in sorted(src.iterdir()):
        if f.is_file():
            shutil.copyfile(f, out / f.name)
    for f in sorted((HERE / "common").iterdir()):
        if f.is_file() and f.name != "config.js.in":
            shutil.copyfile(f, out / f.name)
    (out / "config.js").write_text(config, encoding="utf-8")
    return out


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    which = ap.add_mutually_exclusive_group(required=True)
    which.add_argument("--mod", help="the mod folder to build")
    which.add_argument("--all", action="store_true", help="every mod, into OUT/<name>")
    ap.add_argument("--brain", required=True, help="the CLI's argv prefix, split like a shell")
    ap.add_argument("--store", default=None, help="a scratch store the mod always works on")
    ap.add_argument("--nvim", default="nvim", help="the editor the edit tabs run")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    brain = shlex.split(a.brain)
    if a.all:
        for name in mod_names():
            assemble(name, brain, a.store, a.nvim, Path(a.out) / name)
    else:
        assemble(a.mod, brain, a.store, a.nvim, Path(a.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())

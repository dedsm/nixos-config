"""Fast tier: `herdr-mod/tools/assemble.py`, which builds a mod folder the app can
load: the mod's own files, the shared `common/` files beside them (a mod cannot
import another mod's files, design v21 lab 13) and a `config.js` naming the
brain CLI and, for a development copy, the scratch store."""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from fixture import SKILL

MOD = SKILL / "herdr-mod"
TOOL = MOD / "tools" / "assemble.py"
INSTALLED = "/nix/store/0000000000000000000000000000000a-brain/bin/brain"
CHECKOUT = ["/nix/store/0000000000000000000000000000000b-python3/bin/python3", "/x/brain.py"]


def load_tool():
    spec = importlib.util.spec_from_file_location("assemble_under_test", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def config_js(path: Path) -> dict:
    """config.js's three constants as Python values."""
    text = path.read_text(encoding="utf-8")
    out = {}
    for name in ("BRAIN", "STORE", "NVIM"):
        m = re.search(rf"^export const {name} = (.*);$", text, re.M)
        assert m, f"config.js has no {name}"
        out[name] = json.loads(m.group(1))
    return out


class Assemble(unittest.TestCase):
    def setUp(self):
        self.tool = load_tool()
        self.tmp = Path(tempfile.mkdtemp(prefix="asm"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def build(self, mod="brain", brain=None, store=None, nvim="/nix/store/n/bin/nvim", name="out"):
        out = self.tmp / name
        self.tool.assemble(mod, brain or [INSTALLED], store, nvim, out)
        return out

    def test_a_mod_folder_holds_its_own_files_the_common_ones_and_a_filled_config(self):
        for mod in ("brain", "brain-open"):
            with self.subTest(mod):
                out = self.build(mod, name=mod)
                want = ({p.name for p in (MOD / mod).iterdir()}
                        | {p.name for p in (MOD / "common").glob("*.js")} | {"config.js"})
                self.assertEqual({p.name for p in out.iterdir()}, want)     # no config.js.in
                # every mod gets the same common files
                self.assertEqual((out / "plan.js").read_bytes(),
                                 (MOD / "common" / "plan.js").read_bytes())
                self.assertNotIn("@", (out / "config.js").read_text(encoding="utf-8"),
                                 "a placeholder left in config.js")

    def test_config_js_holds_the_cli_the_store_and_the_editor_as_json(self):
        cases = (
            ("the installed CLI and no store", [INSTALLED], None),
            ("a checkout runs through python with a scratch store", CHECKOUT, "/scratch/s"),
            ("quotes and spaces survive", ["/nix/store/a b/bin/brain"], '/s "q"'),
        )
        for what, brain, store in cases:
            with self.subTest(what):
                cfg = config_js(self.build(brain=brain, store=store, name=what) / "config.js")
                self.assertEqual(cfg, {"BRAIN": brain, "STORE": store,
                                       "NVIM": "/nix/store/n/bin/nvim"})
        with self.subTest("the command line's --brain splits like a shell"):
            out = self.tmp / "cli"
            code = self.tool.main(["--mod", "brain", "--brain", f"{CHECKOUT[0]} {CHECKOUT[1]}",
                                   "--store", "/s", "--out", str(out)])
            self.assertEqual(code, 0)
            self.assertEqual(config_js(out / "config.js")["BRAIN"], CHECKOUT)

    def test_each_refusal_writes_nothing(self):
        taken = self.tmp / "taken"
        taken.mkdir()
        (taken / "keep").write_text("x")
        cases = (
            ("a checkout without a scratch store", "brain", CHECKOUT, None, self.tmp / "r1",
             "store"),
            ("an unknown mod", "nope", [INSTALLED], None, self.tmp / "r2", "nope"),
            ("an existing output", "brain", [INSTALLED], None, taken, "not empty"),
        )
        for what, mod, brain, store, out, says in cases:
            with self.subTest(what):
                with self.assertRaises(SystemExit) as ctx:
                    self.tool.assemble(mod, brain, store, "/n", out)
                self.assertIn(says, str(ctx.exception))
        self.assertFalse((self.tmp / "r1").exists())
        self.assertFalse((self.tmp / "r2").exists())
        self.assertEqual([p.name for p in taken.iterdir()], ["keep"])
        self.assertEqual((taken / "keep").read_text(), "x")

    def test_all_builds_every_mod_into_its_own_folder(self):
        out = self.tmp / "all"
        code = self.tool.main(["--all", "--brain", INSTALLED, "--nvim", "/n", "--out", str(out)])
        self.assertEqual(code, 0)
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["brain", "brain-capture", "brain-open", "brain-session", "brain-undo"])
        self.assertTrue((out / "brain" / "config.js").is_file())

if __name__ == "__main__":
    unittest.main()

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

    def test_a_mod_folder_holds_its_own_files_and_the_common_ones(self):
        out = self.build("brain")
        want = {p.name for p in (MOD / "brain").iterdir()} | {p.name for p in (MOD / "common").glob("*.js")}
        want.add("config.js")
        self.assertEqual({p.name for p in out.iterdir()}, want)
        self.assertNotIn("config.js.in", {p.name for p in out.iterdir()})

    def test_the_other_mod_gets_the_same_common_files(self):
        out = self.build("brain-open")
        self.assertTrue((out / "main.js").is_file() and (out / "plan.js").is_file())
        self.assertEqual((out / "plan.js").read_bytes(), (MOD / "common" / "plan.js").read_bytes())

    def test_config_names_the_installed_cli_and_no_store(self):
        cfg = config_js(self.build() / "config.js")
        self.assertEqual(cfg, {"BRAIN": [INSTALLED], "STORE": None, "NVIM": "/nix/store/n/bin/nvim"})

    def test_a_checkout_runs_through_python_and_needs_a_scratch_store(self):
        cfg = config_js(self.build(brain=CHECKOUT, store="/scratch/s") / "config.js")
        self.assertEqual((cfg["BRAIN"], cfg["STORE"]), (CHECKOUT, "/scratch/s"))
        with self.assertRaises(SystemExit) as ctx:
            self.build(brain=CHECKOUT, store=None, name="refused")
        self.assertIn("store", str(ctx.exception))
        self.assertFalse((self.tmp / "refused").exists())

    def test_the_brain_option_of_the_command_line_splits_like_a_shell(self):
        out = self.tmp / "cli"
        code = self.tool.main(["--mod", "brain", "--brain", f"{CHECKOUT[0]} {CHECKOUT[1]}",
                               "--store", "/s", "--out", str(out)])
        self.assertEqual(code, 0)
        self.assertEqual(config_js(out / "config.js")["BRAIN"], CHECKOUT)

    def test_values_are_written_as_json_so_quotes_and_spaces_survive(self):
        cfg = config_js(self.build(brain=["/nix/store/a b/bin/brain"], store='/s "q"') / "config.js")
        self.assertEqual((cfg["BRAIN"], cfg["STORE"]), (["/nix/store/a b/bin/brain"], '/s "q"'))

    def test_an_unknown_mod_and_an_existing_output_are_refused(self):
        with self.assertRaises(SystemExit) as ctx:
            self.build("nope")
        self.assertIn("nope", str(ctx.exception))
        taken = self.tmp / "taken"
        taken.mkdir()
        (taken / "keep").write_text("x")
        with self.assertRaises(SystemExit):
            self.tool.assemble("brain", [INSTALLED], None, "/n", taken)
        self.assertEqual((taken / "keep").read_text(), "x")

    def test_all_builds_every_mod_into_its_own_folder(self):
        out = self.tmp / "all"
        code = self.tool.main(["--all", "--brain", INSTALLED, "--nvim", "/n", "--out", str(out)])
        self.assertEqual(code, 0)
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["brain", "brain-capture", "brain-open", "brain-session", "brain-undo"])
        self.assertTrue((out / "brain" / "config.js").is_file())

    def test_no_placeholder_is_left_in_the_config(self):
        text = (self.build() / "config.js").read_text(encoding="utf-8")
        self.assertNotIn("@", text)


if __name__ == "__main__":
    unittest.main()

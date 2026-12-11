"""Fast tier: the keys the brain space reserves (`brain ui`'s `keys.reserved`,
design v21 §2.3). Every mnemonic brain emits must avoid them; the actions that
carry mnemonics arrive with `brain do`, which adds that check here."""

from __future__ import annotations

import json
import unittest

from fixture import TEMPLATES
from workload import WorkloadCase

# The design's table (§2.3), written out: a change to the mod's fixed keys is a
# change to this list, the design and the mod together.
DESIGN_RESERVED = ["j", "k", "h", "l", "enter", "backspace", "tab", "/", "a", "c", "C", "e",
                   "N", "s", "S", "r", "1", "2", "3", "4", "5", "6", "7", "8", "9", "?", "esc"]


class ReservedKeys(WorkloadCase):
    def test_reserved_keys_are_the_designs_list(self):
        code, out, err = self.inproc("ui", "--json")
        self.assertEqual(code, 0, err)
        reserved = json.loads(out)["keys"]["reserved"]
        self.assertEqual(reserved, DESIGN_RESERVED)
        self.assertEqual(len(set(reserved)), len(reserved), "a key listed twice")

    def test_module_navigation_and_example_actions_avoid_the_reserved_keys(self):
        examples = TEMPLATES / "examples" / "modules"
        for f in sorted(examples.glob("*.toml")):
            self.put(f"modules/{f.name}", f.read_text(encoding="utf-8"))
        self.seed("full")
        reserved = set(json.loads(self.inproc("ui", "--json")[1])["keys"]["reserved"])
        self.put("modules/cal.toml", 'schema = 1\nview = "calendar"\n[source]\n'
                                     'pages = { kind = "project" }\n[fields]\ndate = "due"\n')
        seen = 0
        for f in sorted((self.store / "modules").glob("*.toml")):
            code, out, err = self.inproc("module", f.stem, "--json")
            self.assertEqual(code, 0, err)
            doc = json.loads(out)
            marks = [n["mnemonic"] for n in doc["nav"]]
            for item in doc["items"]:
                marks += [a["mnemonic"] for a in item["actions"]]
            with self.subTest(f.stem):
                self.assertFalse(reserved & set(marks), marks)
                self.assertEqual(len({n["mnemonic"] for n in doc["nav"]}), len(doc["nav"]))
            seen += len(marks)
        self.assertGreater(seen, 3)


if __name__ == "__main__":
    unittest.main()

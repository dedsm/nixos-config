"""Fast tier: the global `--store PATH` flag (design v21 §1.3): it sets the
store for one run as BRAIN_DIR does, wins over BRAIN_DIR (with a warning when
they differ), and counts for the real-store guard as BRAIN_DIR does."""

from __future__ import annotations

import json
import unittest

from fixture import quiet
from workload import WorkloadCase


class StoreFlag(WorkloadCase):
    def other(self):
        other = self.sb.root / "other"
        other.mkdir()
        return other

    def test_store_beats_brain_dir_with_a_warning(self):
        other = self.other()
        r = self.sb.brain("--store", self.store, "ui", "--json",
                          extra={**self.env, "BRAIN_DIR": str(other)})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["store"]["path"], str(self.store.resolve()))
        self.assertIn(f"warning: --store {self.store} wins over BRAIN_DIR={other}", r.stderr)

    def test_no_warning_when_both_name_the_same_store(self):
        r = self.sb.brain("--store", self.store, "ui", extra=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("warning", quiet(r.stderr))

    def test_a_writer_follows_the_store_flag(self):
        other = self.other()
        for what, extra, unset in (
                ("over another BRAIN_DIR", {"BRAIN_DIR": str(other)}, ()),
                ("with no BRAIN_DIR, which the real-store guard accepts", {}, ("BRAIN_DIR",))):
            with self.subTest(what):
                r = self.sb.brain("--store", self.store, "capture", f"a thought {what}",
                                  extra={**self.env, **extra}, unset=unset)
                self.assertEqual(r.returncode, 0, r.stderr)
                written = [f for f in (self.store / "raw" / "inbox").glob("*.md")
                           if what in f.read_text(encoding="utf-8")]
                self.assertEqual(len(written), 1)
                self.assertFalse((other / "raw").exists())
                self.assertFalse((self.sb.home / "brain").exists())

    def test_the_guard_refuses_every_writer_with_neither_set(self):
        """`do`, `capture --commit` and `--drop`, `tick` and `edit` are writers
        like the rest: the guard stops them before they read or write anything."""
        default = self.sb.home / "brain"
        r = self.sb.brain("capture", "x", extra=self.env, unset=("BRAIN_DIR",))
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"refusing `capture` on the default store {default}: neither --store nor "
                      f"BRAIN_DIR is set and BRAIN_TEST is set", r.stderr)
        self.assertFalse(default.exists())
        for argv in (["do", "--json", "set", "x", "next", "y"], ["do", "set", "x", "next", "y"],
                     ["capture", "x", "--commit"], ["capture", "--drop", "e-00000000"],
                     ["tick", "x#m-2026-12-01-00000000"], ["edit", "x"]):
            with self.subTest(argv):
                r = self.sb.brain(*argv, extra=self.env, unset=("BRAIN_DIR",))
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn(f"refusing `{argv[0]}` on the default store {default}", r.stderr)
                self.assertFalse(default.exists())

    def test_an_empty_store_flag_is_refused(self):
        r = self.sb.brain("--store", "", "ui", extra=self.env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("--store needs a path", r.stderr)


if __name__ == "__main__":
    unittest.main()

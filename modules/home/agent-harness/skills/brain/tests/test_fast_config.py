"""The config layer (brain.toml, local.toml, CONFIG_KEYS): validation, the
effective-values view, the scaffold, and what each layer overrides. Fast tier:
a store directory without git, `_config_from_texts` and the CLI."""

from __future__ import annotations

import datetime
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from fixture import TEMPLATES, SandboxCase, load_brain, quiet, tclock

DAY = "2026-12-09"
STORE = "/stores/example"


def cfg_of(b, brain=None, local=None, store=STORE):
    return b._config_from_texts(brain, local, store)


class Registry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = load_brain()

    def test_every_default_is_valid(self):
        for ck in self.b.ALL_CONFIG_KEYS:
            if ck.default is None:
                continue
            self.assertIsNone(self.b._check_value(ck, ck.default), ck.key)

    def test_keys_are_unique_and_documented(self):
        keys = [ck.key for ck in self.b.ALL_CONFIG_KEYS]
        self.assertEqual(len(keys), len(set(keys)))
        for ck in self.b.ALL_CONFIG_KEYS:
            self.assertTrue(ck.doc.strip(), ck.key)

    def test_no_encrypt_keys(self):
        # The encryption scope is fixed (GITATTRIBUTES): nothing about it is
        # configurable, and an [encrypt] table is an unknown table.
        self.assertFalse([k for k in self.b.CONFIG_BY_KEY if k.startswith("encrypt.")])
        c = cfg_of(self.b, '[encrypt]\nscope = ["projects"]\n')
        self.assertEqual(c.errors, [f"{self.b.BRAIN_TOML}: encrypt: unknown table"])

    def test_a_wrong_type_is_refused_for_every_key(self):
        wrong = {"int": "x", "bool": 1, "str": 5, "list": "x", "date": "2026-12-01"}
        for ck in self.b.ALL_CONFIG_KEYS:
            why = self.b._check_value(ck, wrong[ck.type])
            self.assertIsNotNone(why, ck.key)
            self.assertIn("expected", why, ck.key)

    def test_a_boolean_is_not_an_integer(self):
        ck = self.b.CONFIG_BY_KEY["limits.focus.max"]
        self.assertEqual(self.b._check_value(ck, True), "expected integer, got boolean")
        self.assertEqual(self.b._check_value(ck, 1.5), "expected integer, got float")

    def test_int_bounds_are_inclusive_and_enforced(self):
        for ck in self.b.ALL_CONFIG_KEYS:
            if ck.type != "int":
                continue
            lo, hi = ck.valid["lo"], ck.valid["hi"]
            self.assertIsNone(self.b._check_value(ck, lo), ck.key)
            self.assertIsNone(self.b._check_value(ck, hi), ck.key)
            self.assertIn("must be between", self.b._check_value(ck, lo - 1), ck.key)
            self.assertIn("must be between", self.b._check_value(ck, hi + 1), ck.key)

    def test_choice_and_subset_keys_refuse_anything_else(self):
        for ck in self.b.ALL_CONFIG_KEYS:
            if "choices" in ck.valid:
                self.assertIsNotNone(self.b._check_value(ck, "nope"), ck.key)
                for c in ck.valid["choices"]:
                    self.assertIsNone(self.b._check_value(ck, c), ck.key)
            if "subset" in ck.valid:
                self.assertIsNotNone(self.b._check_value(ck, ["nope"]), ck.key)
                self.assertIsNotNone(self.b._check_value(ck, [3]), ck.key)
                if ck.valid.get("nonempty"):
                    self.assertEqual(self.b._check_value(ck, []), "must not be empty", ck.key)

    def test_patterns(self):
        v = self.b._check_value
        at = self.b.CONFIG_BY_KEY["notify.at"]
        for good in ("00:00", "09:30", "23:59"):
            self.assertIsNone(v(at, good), good)
        for bad in ("24:00", "9:30", "10:60", "10:00 ", ""):
            self.assertIsNotNone(v(at, bad), bad)
        tag = self.b.CONFIG_BY_KEY["tasks.owed_tag"]
        self.assertIsNone(v(tag, ""))                  # empty = off
        self.assertIsNone(v(tag, "owed.me-1"))
        self.assertIsNotNone(v(tag, "has space"))
        cyc = self.b.CONFIG_BY_KEY["reviews.cycle"]
        self.assertIsNone(v(cyc, "6m"))
        self.assertIsNotNone(v(cyc, "6"))
        self.assertIsNotNone(v(cyc, "m6"))

    def test_extra_fields_may_not_shadow_a_builtin_field(self):
        ck = self.b.CONFIG_BY_KEY["schema.extra_fields"]
        self.assertIsNone(self.b._check_value(ck, ["alias_of"]))
        self.assertIn("already a built-in field", self.b._check_value(ck, ["title"]))
        self.assertIn("already a built-in field", self.b._check_value(ck, ["quiet_days"]))
        self.assertIn("does not match", self.b._check_value(ck, ["Bad-Name"]))

    def test_the_sources_of_the_machine_layer(self):
        self.assertEqual(set(self.b.MACHINE_KEYS),
                         {"tasks.enabled", "session.agent", "notify.enabled", "notify.days",
                          "notify.at", "notify.repeat"})


class Parsing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = load_brain()

    def test_no_file_is_every_default(self):
        c = cfg_of(self.b)
        self.assertTrue(c.ok)
        for ck in self.b.ALL_CONFIG_KEYS:
            self.assertEqual(c[ck.key], ck.default)
            self.assertEqual(c.source(ck.key), "default")

    def test_a_valid_value_is_read_and_attributed(self):
        c = cfg_of(self.b, "[quiet]\nordinary = 10\n")
        self.assertTrue(c.ok)
        self.assertEqual((c["quiet.ordinary"], c.source("quiet.ordinary")), (10, "brain.toml"))
        self.assertEqual((c["quiet.focus"], c.source("quiet.focus")), (21, "default"))

    def test_max_true_is_not_a_number(self):
        c = cfg_of(self.b, "[limits.focus]\nmax = true\n")
        self.assertEqual(c.errors, ["brain.toml: limits.focus.max: expected integer, got boolean"])
        self.assertEqual(c["limits.focus.max"], 0)

    def test_a_quoted_date_fails_and_an_unquoted_one_passes(self):
        bad = cfg_of(self.b, '[reviews]\ncycle = "1y"\nanchor = "2026-01-05"\n')
        self.assertTrue(any("reviews.anchor: expected a TOML date" in e for e in bad.errors),
                        bad.errors)
        good = cfg_of(self.b, '[reviews]\ncycle = "6m"\nanchor = 2026-01-05\n')
        self.assertEqual(good.errors, [])
        self.assertEqual(good["reviews.anchor"], datetime.date(2026, 1, 5))

    def test_a_datetime_is_not_a_date(self):
        c = cfg_of(self.b, '[reviews]\ncycle = "6m"\nanchor = 2026-01-05T10:00:00\n')
        self.assertTrue(any("reviews.anchor" in e for e in c.errors), c.errors)

    def test_unknown_table_and_key_with_suggestions(self):
        c = cfg_of(self.b, "[limit.focus]\nmax = 2\n")
        self.assertEqual(len(c.errors), 1)
        self.assertIn("unknown table", c.errors[0])
        self.assertIn("did you mean 'limits'?", c.errors[0])
        c = cfg_of(self.b, "[quiet]\nordinry = 5\n")
        self.assertIn("quiet.ordinry: unknown key — did you mean 'quiet.ordinary'?", c.errors[0])
        c = cfg_of(self.b, "[limits.focus]\nmaxx = 5\n")
        self.assertIn("did you mean 'limits.focus.max'?", c.errors[0])
        c = cfg_of(self.b, "[zzz]\nx = 1\n")
        self.assertIn("zzz: unknown table", c.errors[0])
        self.assertNotIn("did you mean", c.errors[0])

    def test_a_table_where_a_value_goes_and_the_reverse(self):
        c = cfg_of(self.b, "[quiet.focus]\nx = 1\n")
        self.assertIn("quiet.focus: expected integer, got table", c.errors[0])
        c = cfg_of(self.b, "limits = 3\n")
        self.assertIn("limits: expected a table, got integer", c.errors[0])

    def test_every_error_is_reported_not_just_the_first(self):
        c = cfg_of(self.b, "[quiet]\nfocus = -1\nordinary = 400\n[due]\nlead_days = 999\n")
        self.assertEqual(len(c.errors), 3)

    def test_an_invalid_file_contributes_nothing(self):
        c = cfg_of(self.b, "[quiet]\nfocus = 5\nordinary = true\n")
        self.assertEqual(c["quiet.focus"], 21)
        self.assertEqual(c.source("quiet.focus"), "default")

    def test_parse_errors_carry_line_and_column(self):
        c = cfg_of(self.b, "a = 1\nb = \n")
        self.assertRegex(c.errors[0], r"^brain\.toml:2:5: ")
        c = cfg_of(self.b, "x = 1\nx = 2\n")
        self.assertRegex(c.errors[0], r"^brain\.toml:2:\d+: ")

    def test_an_error_at_the_end_of_the_document_is_placed_on_the_last_line(self):
        for text in ("oops = [\n", "oops = [", "oops = [\n\n\n"):
            c = cfg_of(self.b, text)
            self.assertRegex(c.errors[0], r"^brain\.toml:1:9: ", text)

    def test_cross_key_rules(self):
        both = cfg_of(self.b, '[tasks]\nowed_tag = "x"\nwaiting_tag = "x"\n')
        self.assertIn("tasks.owed_tag: must differ from tasks.waiting_tag", both.errors[0])
        self.assertEqual(cfg_of(self.b, '[tasks]\nowed_tag = "x"\nwaiting_tag = "y"\n').errors, [])
        self.assertEqual(cfg_of(self.b, '[tasks]\nowed_tag = "x"\n').errors, [])
        # anchor if and only if cycle
        self.assertIn("reviews.anchor: set it if and only if", cfg_of(
            self.b, '[reviews]\ncycle = "6m"\n').errors[0])
        self.assertIn("reviews.anchor: set it if and only if", cfg_of(
            self.b, "[reviews]\nanchor = 2026-01-05\n").errors[0])
        self.assertEqual(cfg_of(self.b, '[reviews]\ncycle = "6m"\nanchor = 2026-01-05\n').errors, [])
        # focus_reserve <= pick_max
        self.assertIn("day.focus_reserve: must not exceed day.pick_max", cfg_of(
            self.b, "[day]\npick_max = 1\n").errors[0])
        self.assertEqual(cfg_of(self.b, "[day]\npick_max = 2\nfocus_reserve = 2\n").errors, [])
        self.assertEqual(cfg_of(self.b, "[day]\npick_max = 3\nfocus_reserve = 0\n").errors, [])

    def test_tasks_enabled_is_a_machine_key(self):
        c = cfg_of(self.b, "[tasks]\nenabled = false\n")
        self.assertIn("tasks.enabled: not a store key", c.errors[0])


class MachineLayer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = load_brain()

    def local(self, body, store=STORE):
        return f'[stores."{store}"{body}'

    def test_notify_keys_override_and_are_attributed(self):
        c = cfg_of(self.b, "[notify]\nat = \"09:00\"\ndays = [\"tue\"]\n",
                   self.local('.notify]\nat = "08:00"\n'))
        self.assertEqual((c["notify.at"], c.source("notify.at")), ("08:00", "local.toml"))
        self.assertEqual((c["notify.days"], c.source("notify.days")), (["tue"], "brain.toml"))
        self.assertTrue(c.ok)

    def test_tasks_enabled_comes_from_local_toml(self):
        c = cfg_of(self.b, None, self.local(".tasks]\nenabled = false\n"))
        self.assertEqual((c["tasks.enabled"], c.source("tasks.enabled")), (False, "local.toml"))

    def test_only_machine_keys_are_allowed(self):
        c = cfg_of(self.b, None, self.local(".limits.focus]\nmax = 1\n"))
        self.assertEqual(len(c.local_errors), 1)
        self.assertIn("not a machine key", c.local_errors[0])
        self.assertIn("limits.focus.max", c.local_errors[0])
        self.assertEqual(c["limits.focus.max"], 0)
        self.assertEqual(c.errors, [])       # brain.toml is not blamed

    def test_machine_values_are_validated_like_any_other(self):
        c = cfg_of(self.b, None, self.local('.notify]\nat = "25:00"\n'))
        self.assertIn("local.toml: notify.at:", c.local_errors[0])
        c = cfg_of(self.b, None, self.local(".notify]\nenabled = 1\n"))
        self.assertIn("expected boolean, got integer", c.local_errors[0])

    def test_another_stores_valid_table_applies_nothing_here(self):
        c = cfg_of(self.b, None, self.local('.notify]\nat = "08:00"\n', store="/other"))
        self.assertEqual(c["notify.at"], "10:00")
        self.assertTrue(c.ok)
        self.assertEqual(len(c.notes), 1)          # `brain config` says nothing matched
        self.assertIn("no [stores.", c.notes[0])
        self.assertEqual(c.warnings, [])           # but `brain check` stays quiet

    def test_another_stores_invalid_value_is_an_error(self):
        c = cfg_of(self.b, None, self.local('.notify]\nat = "25:99"\n', store="/other"))
        self.assertFalse(c.ok)
        self.assertIn('stores."/other": notify.at:', c.local_errors[0])

    def test_another_stores_non_machine_key_is_an_error(self):
        c = cfg_of(self.b, None, self.local(".limits.focus]\nmax = 3\n", store="/other"))
        self.assertIn("not a machine key", c.local_errors[0])
        c = cfg_of(self.b, None, self.local(".notify]\nbogus = 1\n", store="/other"))
        self.assertIn("unknown key", c.local_errors[0])

    def test_another_stores_broken_table_does_not_discard_this_ones(self):
        body = (self.local('.notify]\nenabled = false\n')
                + '\n[stores."/other".notify]\nat = "9:30"\n')
        c = cfg_of(self.b, None, body)
        self.assertEqual((c["notify.enabled"], c.source("notify.enabled")), (False, "local.toml"))
        self.assertFalse(c.ok)                       # still reported
        self.assertIn('stores."/other": notify.at:', c.local_errors[0])
        c = cfg_of(self.b, None, self.local('.notify]\nenabled = false\n') + "\n[stuff]\nx = 1\n")
        self.assertEqual(c["notify.enabled"], False)

    def test_a_problem_in_this_stores_table_discards_the_whole_table(self):
        c = cfg_of(self.b, None, self.local('.notify]\nenabled = false\nat = "9:30"\n'))
        self.assertEqual((c["notify.enabled"], c.source("notify.enabled")), (True, "default"))

    def test_a_bad_brain_toml_does_not_discard_local_toml(self):
        c = cfg_of(self.b, "[notify]\nbogus = 1\n", self.local('.notify]\nenabled = false\n'))
        self.assertEqual((c["notify.enabled"], c.source("notify.enabled")), (False, "local.toml"))
        self.assertTrue(c.errors)

    def test_a_store_path_must_be_absolute(self):
        for path in ("~/brain", "relative/path"):
            c = cfg_of(self.b, None, self.local(".tasks]\nenabled = false\n", store=path))
            self.assertIn("not an absolute path", c.local_errors[0])
        # Its contents are still validated.
        c = cfg_of(self.b, None, self.local(".limits.focus]\nmax = 3\n", store="relative/path"))
        self.assertEqual(len(c.local_errors), 2)
        self.assertIn("not a machine key", c.local_errors[1])

    def test_a_trailing_slash_still_matches(self):
        c = cfg_of(self.b, None, self.local('.notify]\nat = "08:00"\n', store=STORE + "/"))
        self.assertEqual((c["notify.at"], c.source("notify.at")), ("08:00", "local.toml"))
        self.assertEqual(c.notes, [])

    def test_a_symlinked_path_matches_its_target(self):
        with tempfile.TemporaryDirectory() as d:
            real = Path(d) / "real"
            real.mkdir()
            (Path(d) / "link").symlink_to(real)
            c = cfg_of(self.b, None, self.local('.notify]\nat = "08:00"\n',
                                                store=str(Path(d) / "link")),
                       store=str(real))
            self.assertEqual(c.source("notify.at"), "local.toml")

    def test_two_tables_for_one_store_are_an_error(self):
        body = (f'[stores."{STORE}".notify]\nat = "08:00"\n'
                f'[stores."{STORE}/".notify]\nat = "09:00"\n')
        c = cfg_of(self.b, None, body)
        self.assertIn("names the same store", c.local_errors[0])
        self.assertEqual(c["notify.at"], "10:00")

    def test_unknown_top_level_table_and_parse_error(self):
        c = cfg_of(self.b, None, "[stuff]\nx = 1\n")
        self.assertIn("local.toml: stuff: unknown table", c.local_errors[0])
        c = cfg_of(self.b, None, "oops = [\n")
        self.assertRegex(c.local_errors[0], r"^local\.toml:1:9: ")

    def test_a_bad_local_file_does_not_discard_brain_toml(self):
        c = cfg_of(self.b, "[quiet]\nfocus = 5\n", self.local(".limits.focus]\nmax = 1\n"))
        self.assertEqual((c["quiet.focus"], c.source("quiet.focus")), (5, "brain.toml"))


class NoTomllib(SandboxCase):
    def setUp(self):
        super().setUp()
        stub = self.sb.root / "py39"
        stub.mkdir()
        (stub / "tomllib.py").write_text(
            'raise ImportError("tomllib is not available (simulated python 3.9)")\n',
            encoding="utf-8")
        self.extra = {"PYTHONPATH": str(stub), **tclock(DAY)}
        self.store = self.sb.root / "s"
        shutil.copytree(TEMPLATES, self.store)
        self.extra["BRAIN_DIR"] = str(self.store)

    def brain(self, *args, **kw):
        """A real interpreter: the PYTHONPATH stub must reach the import system."""
        return self.sb.brain(*args, spawn=True, **kw)

    def test_an_import_failure_is_a_loud_error_never_defaults(self):
        b = load_brain()
        stub_dir = str(self.sb.root / "py39")
        import sys
        sys.path.insert(0, stub_dir)
        try:
            sys.modules.pop("tomllib", None)
            with self.assertRaises(b.ConfigUnavailable) as cm:
                b._config_from_texts("[quiet]\nfocus = 5\n")
        finally:
            sys.path.remove(stub_dir)
            sys.modules.pop("tomllib", None)
        self.assertIn("tomllib is not importable", str(cm.exception))

    def test_check_names_the_problem(self):
        r = self.brain("check", extra=self.extra)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("tomllib is not importable", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_config_and_health_do_not_default_silently(self):
        r = self.brain("config", extra=self.extra)
        self.assertEqual(r.returncode, 1)
        self.assertIn("tomllib is not importable", r.stderr)
        r = self.brain("health", "--no-fetch", extra=self.extra)
        self.assertIn("tomllib is not importable", r.stdout)

    def test_review_stops_instead_of_using_defaults(self):
        r = self.brain("review", extra=self.extra)
        self.assertEqual(r.returncode, 1)
        self.assertIn("tomllib is not importable", r.stderr)

    def test_a_store_without_any_config_file_still_works(self):
        (self.store / "brain.toml").unlink()
        r = self.brain("check", extra=self.extra)
        self.assertEqual(r.returncode, 0, r.stderr)


class Scaffold(SandboxCase):
    def setUp(self):
        super().setUp()
        self.b = load_brain()

    def test_the_template_is_byte_equal_to_defaults(self):
        self.assertEqual((TEMPLATES / "brain.toml").read_text(encoding="utf-8"),
                         self.b._scaffold_text())

    def test_the_cli_prints_the_same(self):
        r = self.sb.brain("config", "--defaults")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, (TEMPLATES / "brain.toml").read_text(encoding="utf-8"))

    def test_every_line_is_commented_out(self):
        for ln in self.b._scaffold_text().splitlines():
            self.assertTrue(not ln.strip() or ln.startswith("#"), ln)

    def test_every_key_and_its_default_appear(self):
        text = self.b._scaffold_text()
        for ck in self.b.CONFIG_KEYS:
            name = ck.key.rpartition(".")[2]
            want = "(unset)" if ck.default is None else self.b._fmt_default(ck.default)
            self.assertIn(f"# {name} = {want}\n", text, ck.key)
            self.assertIn(f"# {ck.doc}", text, ck.key)
        self.assertNotIn("tasks.enabled", text)
        self.assertNotIn("enabled = true\n# tasks", text)

    def test_uncommented_it_is_valid_and_changes_nothing(self):
        """The scaffold is the defaults, so writing every line out must be
        indistinguishable from having no file: the design's own test."""
        lines = []
        for ln in self.b._scaffold_text().splitlines():
            if re.match(r"# \[[a-z_.]+\]$", ln) or re.match(r"# [a-z_]+ = ", ln):
                if "(unset)" in ln:
                    continue
                lines.append(ln[2:])
        text = "\n".join(lines) + "\n"
        c = self.b._config_from_texts(text)
        self.assertEqual(c.errors, [], text)
        for ck in self.b.CONFIG_KEYS:
            if ck.default is not None:
                self.assertEqual(c[ck.key], ck.default, ck.key)
        bare = self.b._config_from_texts(None)
        self.assertEqual(c.values, bare.values)

    def test_a_fresh_store_behaves_like_no_file(self):
        store = self.sb.root / "s"
        shutil.copytree(TEMPLATES, store)
        env = {"BRAIN_DIR": str(store), **tclock(DAY)}
        with_file = self.sb.brain("config", "--json", extra=env)
        (store / "brain.toml").unlink()
        without = self.sb.brain("config", "--json", extra=env)
        self.assertEqual(with_file.returncode, 0, with_file.stderr)
        self.assertEqual(json.loads(with_file.stdout), json.loads(without.stdout))
        self.assertEqual(self.sb.brain("config", "--check", extra=env).returncode, 0)


class ConfigVerb(SandboxCase):
    def setUp(self):
        super().setUp()
        self.store = self.sb.root / "s"
        shutil.copytree(TEMPLATES, self.store)
        self.env = {"BRAIN_DIR": str(self.store), **tclock(DAY)}

    def b(self, *args, extra=None):
        return self.sb.brain(*args, extra={**self.env, **(extra or {})})

    def test_the_table_lists_every_key_with_value_and_source(self):
        r = self.b("config")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout, r"(?m)^limits\.focus\.max +0 +default$")
        self.assertRegex(r.stdout, r"(?m)^quiet\.ordinary +21 +default$")
        self.assertRegex(r.stdout, r'(?m)^limits\.focus\.kinds +\["goal", "initiative", "project"\] +default$')
        self.assertRegex(r.stdout, r"(?m)^reviews\.anchor +\(unset\) +default$")
        for ck in load_brain().ALL_CONFIG_KEYS:
            self.assertRegex(r.stdout, rf"(?m)^{re.escape(ck.key)} ", ck.key)

    def test_builtin_values_are_shown_as_not_configurable(self):
        out = self.b("config").stdout
        self.assertRegex(out, r"(?m)^log\.max_lines / log\.keep_entries +400 / 150 +built-in \(not configurable\)$")
        self.assertRegex(out, r"(?m)^inbox\.age_days +3 +built-in \(not configurable\)$")
        self.assertRegex(out, r"(?m)^page\.oversize_lines +300 +built-in \(not configurable\)$")
        self.assertRegex(out, r"(?m)^snooze\.days +30 +built-in \(not configurable\)$")
        self.assertRegex(out, r"(?m)^encryption scope +every file but \.gitattributes, "
                              r"\.gitignore, \.git-crypt/ +built-in \(not configurable\)$")

    def test_brain_toml_values_show_their_source(self):
        (self.store / "brain.toml").write_text("[quiet]\nordinary = 10\n", encoding="utf-8")
        out = self.b("config").stdout
        self.assertRegex(out, r"(?m)^quiet\.ordinary +10 +brain\.toml$")
        self.assertRegex(out, r"(?m)^quiet\.focus +21 +default$")

    def test_local_toml_wins_for_machine_keys(self):
        cfg_dir = self.sb.root / "config" / "brain"
        cfg_dir.mkdir(parents=True)
        (cfg_dir / "local.toml").write_text(
            f'[stores."{self.store}".notify]\nat = "08:00"\n', encoding="utf-8")
        self.assertRegex(self.b("config").stdout, r"(?m)^notify\.at +08:00 +local\.toml$")
        (cfg_dir / "local.toml").write_text(
            f'[stores."{self.store}".limits.focus]\nmax = 1\n', encoding="utf-8")
        r = self.b("config", "--check")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(quiet(r.stderr).count("not a machine key"), 1)

    def test_check_exit_codes(self):
        self.assertEqual(self.b("config", "--check").returncode, 0)
        (self.store / "brain.toml").write_text("[limits.focus]\nmax = true\n", encoding="utf-8")
        r = self.b("config", "--check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("limits.focus.max: expected integer", r.stderr)

    def test_an_invalid_file_shows_defaults_and_says_so(self):
        (self.store / "brain.toml").write_text("[quiet]\nfocus = 5\nordinary = true\n",
                                               encoding="utf-8")
        r = self.b("config")
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stdout, r"(?m)^quiet\.focus +21 +default$")
        self.assertIn("quiet.ordinary: expected integer", r.stderr)

    def test_json(self):
        data = json.loads(self.b("config", "--json").stdout)
        by = {k["key"]: k for k in data["keys"]}
        self.assertEqual(by["quiet.focus"]["value"], 21)
        self.assertEqual(by["reviews.anchor"]["value"], None)
        self.assertEqual(by["notify.at"]["overridable_by"], "local.toml")
        self.assertEqual(data["errors"], [])
        self.assertTrue(data["builtin"])

    def test_json_dates_are_iso(self):
        (self.store / "brain.toml").write_text(
            '[reviews]\ncycle = "6m"\nanchor = 2026-01-05\n', encoding="utf-8")
        by = {k["key"]: k for k in json.loads(self.b("config", "--json").stdout)["keys"]}
        self.assertEqual(by["reviews.anchor"]["value"], "2026-01-05")


class PageChain(SandboxCase):
    """The design's worked quiet_days table: brain.toml has focus 5 and
    ordinary 10, and an area carries quiet_days 30."""

    TABLE = [
        # (own attention, own quiet_days, flag, threshold, source starts with)
        ("focus", None, None, 5, "brain.toml quiet.focus"),
        (None, None, None, 30, "ancestor areas/example-area.md"),
        (None, "0", None, 0, "page"),
        ("focus", "2", None, 2, "page"),
        (None, "9", None, 9, "page"),
        ("tracking", None, None, 21, "default quiet.tracking"),
        ("focus", "2", 7, 7, "flag"),
        (None, None, 7, 7, "flag"),
        (None, "0", 7, 7, "flag"),
    ]

    def setUp(self):
        super().setUp()
        self.store = self.sb.root / "s"
        shutil.copytree(TEMPLATES, self.store)
        (self.store / "brain.toml").write_text("[quiet]\nfocus = 5\nordinary = 10\n",
                                               encoding="utf-8")
        self.env = {"BRAIN_DIR": str(self.store), **tclock(DAY)}

    def write(self, rel, title, kind, extra=""):
        p = self.store / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"---\ntitle: {title}\nkind: {kind}\nstatus: active\nowner: me\n"
                     f"created: 2026-11-01\nupdated: 2026-11-01\n{extra}---\n\n# {title}\n",
                     encoding="utf-8")

    def resolve(self, attention, own, flag, status="active"):
        import os
        from unittest import mock
        extra = ""
        if attention:
            extra += f"attention: {attention}\n"
        if own is not None:
            extra += f"quiet_days: {own}\n"
        self.write("areas/example-area.md", "Area", "area", "quiet_days: 30\n")
        self.write("projects/project-x.md", "Project X", "project",
                   f"parent: \"[[example-area]]\"\n{extra}")
        if status != "active":
            p = self.store / "projects/project-x.md"
            p.write_text(p.read_text(encoding="utf-8").replace("status: active",
                                                               f"status: {status}"),
                         encoding="utf-8")
        with mock.patch.dict(os.environ, self.env):
            b = load_brain()
            cfg = b._load_config()
            pages = [pg for pg in b._pages_at("worktree") if pg.has_fm]
            page = next(pg for pg in pages if pg.slug == "project-x")
            return b._resolve_field(page, "quiet_days", cfg, b._RefIndex(pages), flag=flag)

    def test_worked_table(self):
        for attention, own, flag, want, source in self.TABLE:
            r = self.resolve(attention, own, flag)
            self.assertEqual(r.value, want, (attention, own, flag, r))
            self.assertTrue(r.source.startswith(source), (attention, own, flag, r.source))
            self.assertEqual(r.never, want == 0 and r.source != "flag")

    def test_a_blocked_page_answers_to_quiet_blocked_alone(self):
        r = self.resolve(None, "5", None, status="blocked")
        self.assertEqual((r.value, r.source), (0, "default quiet.blocked"))
        self.assertTrue(r.never)
        self.assertEqual(self.resolve(None, "5", 3, status="blocked").value, 3)

    def test_the_chain_lists_each_layer_and_marks_the_winner(self):
        r = self.resolve("focus", "2", None)
        labels = [lb for lb, _, _ in r.chain]
        self.assertEqual(labels, ["brain.toml quiet.focus", "page"])
        self.assertEqual([hit for _, _, hit in r.chain], [False, True])
        r = self.resolve(None, None, None)
        self.assertEqual([lb for lb, _, _ in r.chain],
                         ["brain.toml quiet.ordinary", "ancestor areas/example-area.md"])

    def test_local_toml_cannot_move_quiet(self):
        cfg_dir = self.sb.root / "config" / "brain"
        cfg_dir.mkdir(parents=True)
        (cfg_dir / "local.toml").write_text(
            f'[stores."{self.store}".quiet]\nfocus = 1\n', encoding="utf-8")
        r = self.sb.brain("config", "--check", extra=self.env)
        self.assertEqual(r.returncode, 1)
        self.assertIn("not a machine key", r.stderr)

    def test_the_nearest_ancestor_wins(self):
        self.write("areas/example-area.md", "Area", "area", "quiet_days: 30\n")
        self.write("goals/example-goal.md", "Goal", "goal",
                   "parent: \"[[example-area]]\"\n")
        self.write("projects/project-x.md", "Project X", "project",
                   "parent: \"[[example-goal]]\"\n")
        self.write("projects/project-y.md", "Project Y", "project",
                   "parent: \"[[project-x]]\"\nquiet_days: 3\n")
        self.write("projects/project-z.md", "Project Z", "project",
                   "parent: \"[[project-y]]\"\n")
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, self.env):
            b = load_brain()
            pages = [pg for pg in b._pages_at("worktree") if pg.has_fm]
            by = {pg.slug: pg for pg in pages}
            idx = b._RefIndex(pages)
            cfg = b._load_config()
            self.assertEqual(b._resolve_field(by["project-x"], "quiet_days", cfg, idx).value, 30)
            self.assertEqual(b._resolve_field(by["project-z"], "quiet_days", cfg, idx).value, 3)

    def test_config_page_prints_the_chain(self):
        self.resolve("focus", "2", None)
        r = self.sb.brain("config", "--page", "project-x", extra=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout, r"(?m)^page +projects/project-x\.md$")
        self.assertRegex(r.stdout, r"(?m)^quiet_days +2 +page$")
        self.assertIn("brain.toml quiet.focus = 5", r.stdout)
        self.assertIn("page = 2   ← applies", r.stdout)
        data = json.loads(self.sb.brain("config", "--page", "project-x", "--json",
                                        extra=self.env).stdout)
        self.assertEqual(data["settings"]["quiet_days"]["source"], "page")
        self.assertEqual(data["settings"]["quiet_days"]["value"], 2)


class QuietUsesTheThresholds(SandboxCase):
    """review and health judge each page against its own threshold; a flag
    overrides them all."""

    def setUp(self):
        super().setUp()
        self.store = self.sb.root / "s"
        shutil.copytree(TEMPLATES, self.store)
        self.env = {"BRAIN_DIR": str(self.store), **tclock(DAY)}
        for slug, extra in (("p-focus", "attention: focus\n"), ("p-plain", ""),
                            ("p-never", "quiet_days: 0\n"), ("p-blocked", "")):
            status = "blocked" if slug == "p-blocked" else "active"
            (self.store / "projects" / f"{slug}.md").write_text(
                f"---\ntitle: {slug}\nkind: project\nstatus: {status}\nowner: me\n"
                f"created: 2026-11-24\nupdated: 2026-11-24\nverified: 2026-11-24\n"
                f"started: 2026-11-24\n{extra}---\n\n# x\n", encoding="utf-8")   # 15 days quiet
        (self.store / "brain.toml").write_text("[quiet]\nfocus = 10\nordinary = 20\n",
                                               encoding="utf-8")

    def quiet_refs(self, *args):
        r = self.sb.brain("review", "--json", *args, extra=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return sorted(p["slug"] for p in json.loads(r.stdout)["quiet"])

    def test_each_page_against_its_own_threshold(self):
        self.assertEqual(self.quiet_refs(), ["p-focus"])

    def test_the_flag_overrides_everything(self):
        self.assertEqual(self.quiet_refs("--stale", "14"),
                         ["p-blocked", "p-focus", "p-never", "p-plain"])
        self.assertEqual(self.quiet_refs("--stale", "20"), [])

    def test_health_counts_the_same(self):
        r = self.sb.brain("health", "--no-fetch", "--json", extra=self.env)
        data = json.loads(r.stdout)
        quiet_issue = [i for i in data["issues"] if i["key"] == "quiet"]
        self.assertEqual([i["detail"] for i in quiet_issue], ["1 gone quiet"])
        r = self.sb.brain("health", "--no-fetch", "--json", "--stale", "14", extra=self.env)
        quiet_issue = [i for i in json.loads(r.stdout)["issues"] if i["key"] == "quiet"]
        self.assertEqual([i["detail"] for i in quiet_issue], ["4 gone quiet >14d"])

    def test_goal_stall_threshold_is_configurable(self):
        for slug, kind in (("g1", "goal"),):
            (self.store / "goals" / f"{slug}.md").write_text(
                f"---\ntitle: {slug}\nkind: {kind}\nstatus: active\nowner: me\ncreated: 2026-11-24\n"
                f"updated: 2026-11-24\nverified: 2026-11-24\nstarted: 2026-11-24\ndue: 2026-12-31\n"
                f"---\n\n# x\n", encoding="utf-8")
        for stall, flagged in ((14, True), (30, False)):
            (self.store / "brain.toml").write_text(f"[quiet]\ngoal_stall = {stall}\n",
                                                   encoding="utf-8")
            data = json.loads(self.sb.brain("review", "--json", extra=self.env).stdout)
            goal = next(g for g in data["goals"] if g["slug"] == "g1")
            self.assertEqual(goal["stalled"], flagged, stall)

    def test_verify_grace_days_hold_back_new_pages(self):
        (self.store / "projects" / "p-new.md").write_text(
            "---\ntitle: New\nkind: project\nstatus: active\nowner: me\ncreated: 2026-12-07\n"
            "updated: 2026-12-07\nstarted: 2026-12-07\n---\n\n# x\n", encoding="utf-8")
        unverified = lambda: sorted(  # noqa: E731
            p["slug"] for p in json.loads(
                self.sb.brain("review", "--json", extra=self.env).stdout)["unverified"])
        self.assertEqual(unverified(), ["p-new"])                 # grace 0: at once
        (self.store / "brain.toml").write_text("[verify]\ngrace_days = 2\n", encoding="utf-8")
        self.assertEqual(unverified(), ["p-new"])                 # 2 days old: counts
        (self.store / "brain.toml").write_text("[verify]\ngrace_days = 3\n", encoding="utf-8")
        self.assertEqual(unverified(), [])                        # still within the grace

    def test_an_invalid_brain_toml_makes_health_say_so_and_use_defaults(self):
        (self.store / "brain.toml").write_text("[quiet]\nfocus = true\n", encoding="utf-8")
        r = self.sb.brain("health", "--no-fetch", "--json", extra=self.env)
        issues = {i["key"]: i["detail"] for i in json.loads(r.stdout)["issues"]}
        self.assertIn("brain.toml invalid", issues["config"])
        # defaults: 21 days, so none of the 15-day-old pages is quiet
        self.assertNotIn("quiet", issues)

    def test_review_warns_and_continues_on_an_invalid_file(self):
        (self.store / "brain.toml").write_text("[quiet]\nfocus = true\n", encoding="utf-8")
        r = self.sb.brain("review", extra=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("warning: brain.toml: quiet.focus: expected integer", r.stderr)


if __name__ == "__main__":
    unittest.main()

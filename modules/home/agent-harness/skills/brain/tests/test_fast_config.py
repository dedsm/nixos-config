"""The config layer (brain.toml, local.toml, CONFIG_KEYS): validation, the
effective-values view, the scaffold, and what each layer overrides. Fast tier:
a store directory without git, `_config_from_texts` and the CLI."""

from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import sys
import unittest
from unittest import mock

from fixture import TEMPLATES, SandboxCase, load_brain, quiet, tclock

DAY = "2026-12-09"
STORE = "/stores/example"


def cfg_of(b, brain=None, local=None, store=STORE):
    return b._config_from_texts(brain, local, store)


def local(body, store=STORE):
    """local.toml text: a `[stores."<store>"…]` table, `body` its suffix."""
    return f'[stores."{store}"{body}'


REFUSED = ""      # a `_check_value` row that only needs some refusal


class Registry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = load_brain()

    def test_every_key(self):
        """Unique and documented, a valid default, and its validator refusing
        a wrong type, an out-of-bounds integer and anything off its choices."""
        keys = [ck.key for ck in self.b.ALL_CONFIG_KEYS]
        self.assertEqual(len(keys), len(set(keys)))
        wrong = {"int": "x", "bool": 1, "str": 5, "list": "x", "date": "2026-12-01"}
        v = self.b._check_value
        for ck in self.b.ALL_CONFIG_KEYS:
            with self.subTest(ck.key):
                self.assertTrue(ck.doc.strip())
                if ck.default is not None:
                    self.assertIsNone(v(ck, ck.default))
                self.assertIn("expected", v(ck, wrong[ck.type]) or "")
                if ck.type == "int":
                    lo, hi = ck.valid["lo"], ck.valid["hi"]
                    self.assertIsNone(v(ck, lo))
                    self.assertIsNone(v(ck, hi))
                    self.assertIn("must be between", v(ck, lo - 1))
                    self.assertIn("must be between", v(ck, hi + 1))
                if "choices" in ck.valid:
                    self.assertIsNotNone(v(ck, "nope"))
                    for c in ck.valid["choices"]:
                        self.assertIsNone(v(ck, c))
                if "subset" in ck.valid:
                    self.assertIsNotNone(v(ck, ["nope"]))
                    self.assertIsNotNone(v(ck, [3]))
                    if ck.valid.get("nonempty"):
                        self.assertEqual(v(ck, []), "must not be empty")

    def test_values(self):
        """(key, value, None for accepted, else a fragment of the refusal)."""
        rows = [
            ("limits.focus.max", True, "expected integer, got boolean"),   # not an integer
            ("limits.focus.max", 1.5, "expected integer, got float"),
            *(("notify.at", good, None) for good in ("00:00", "09:30", "23:59")),
            *(("notify.at", bad, REFUSED) for bad in ("24:00", "9:30", "10:60", "10:00 ", "")),
            ("tasks.owed_tag", "", None),                                # empty = off
            ("tasks.owed_tag", "owed.me-1", None),
            ("tasks.owed_tag", "has space", REFUSED),
            ("reviews.cycle", "6m", None),
            ("reviews.cycle", "6", REFUSED),
            ("reviews.cycle", "m6", REFUSED),
            ("schema.extra_fields", ["alias_of"], None),
            ("schema.extra_fields", ["title"], "already a built-in field"),
            ("schema.extra_fields", ["quiet_days"], "already a built-in field"),
            ("schema.extra_fields", ["Bad-Name"], "does not match"),
        ]
        for key, value, want in rows:
            with self.subTest(key=key, value=value):
                why = self.b._check_value(self.b.CONFIG_BY_KEY[key], value)
                if want is None:
                    self.assertIsNone(why)
                else:
                    self.assertIsNotNone(why)
                    self.assertIn(want, why)

    def test_key_sets(self):
        # The encryption scope is fixed (GITATTRIBUTES): nothing about it is
        # configurable (an [encrypt] table is an unknown table: Parsing).
        self.assertFalse([k for k in self.b.CONFIG_BY_KEY if k.startswith("encrypt.")])
        self.assertEqual(set(self.b.MACHINE_KEYS),
                         {"tasks.enabled", "session.agent", "notify.enabled", "notify.days",
                          "notify.at", "notify.repeat"})


# (behaviour, brain.toml text, a regex for each of its errors, in order)
BRAIN_ERRORS = [
    ("max = true is not a number", "[limits.focus]\nmax = true\n",
     [r"^brain\.toml: limits\.focus\.max: expected integer, got boolean$"]),
    ("a quoted date is not a date", '[reviews]\ncycle = "1y"\nanchor = "2026-01-05"\n',
     [r'reviews\.cycle: "1y" does not match', r"reviews\.anchor: expected a TOML date"]),
    ("a datetime is not a date", '[reviews]\ncycle = "6m"\nanchor = 2026-01-05T10:00:00\n',
     [r"reviews\.anchor"]),
    ("an unknown table with a suggestion", "[limit.focus]\nmax = 2\n",
     [r"unknown table.*did you mean 'limits'\?"]),
    ("an unknown key with a suggestion", "[quiet]\nordinry = 5\n",
     [r"quiet\.ordinry: unknown key — did you mean 'quiet\.ordinary'\?"]),
    ("an unknown nested key with a suggestion", "[limits.focus]\nmaxx = 5\n",
     [r"did you mean 'limits\.focus\.max'\?"]),
    ("an unknown table without a near name", "[zzz]\nx = 1\n",
     [r"zzz: unknown table(?!.*did you mean)"]),
    ("an [encrypt] table is unknown", '[encrypt]\nscope = ["projects"]\n',
     [r"^brain\.toml: encrypt: unknown table$"]),
    ("a table where a value goes", "[quiet.focus]\nx = 1\n",
     [r"quiet\.focus: expected integer, got table"]),
    ("a value where a table goes", "limits = 3\n", [r"limits: expected a table, got integer"]),
    ("every error is reported, not just the first",
     "[quiet]\nfocus = -1\nordinary = 400\n[due]\nlead_days = 999\n",
     [r"quiet\.focus", r"quiet\.ordinary", r"due\.lead_days"]),
    ("a parse error carries its line and column", "a = 1\nb = \n", [r"^brain\.toml:2:5: "]),
    ("a duplicate key carries its line", "x = 1\nx = 2\n", [r"^brain\.toml:2:\d+: "]),
    *((f"an error at the end of the document is on the last line ({text!r})", text,
       [r"^brain\.toml:1:9: "]) for text in ("oops = [\n", "oops = [", "oops = [\n\n\n")),
    ("the owed and waiting tags must differ", '[tasks]\nowed_tag = "x"\nwaiting_tag = "x"\n',
     [r"tasks\.owed_tag: must differ from tasks\.waiting_tag"]),
    ("distinct owed and waiting tags", '[tasks]\nowed_tag = "x"\nwaiting_tag = "y"\n', []),
    ("an owed tag alone", '[tasks]\nowed_tag = "x"\n', []),
    ("a review cycle needs an anchor", '[reviews]\ncycle = "6m"\n',
     [r"reviews\.anchor: set it if and only if"]),
    ("a review anchor needs a cycle", "[reviews]\nanchor = 2026-01-05\n",
     [r"reviews\.anchor: set it if and only if"]),
    ("a review cycle and anchor", '[reviews]\ncycle = "6m"\nanchor = 2026-01-05\n', []),
    ("the focus reserve must not exceed the pick maximum", "[day]\npick_max = 1\n",
     [r"day\.focus_reserve: must not exceed day\.pick_max"]),
    ("a focus reserve equal to the pick maximum", "[day]\npick_max = 2\nfocus_reserve = 2\n", []),
    ("no focus reserve", "[day]\npick_max = 3\nfocus_reserve = 0\n", []),
    ("tasks.enabled is a machine key", "[tasks]\nenabled = false\n",
     [r"tasks\.enabled: not a store key"]),
]


class Parsing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = load_brain()

    def test_values_and_their_sources(self):
        with self.subTest("no file is every default"):
            c = cfg_of(self.b)
            self.assertTrue(c.ok)
            for ck in self.b.ALL_CONFIG_KEYS:
                self.assertEqual((c[ck.key], c.source(ck.key)), (ck.default, "default"), ck.key)
        with self.subTest("a valid value is read and attributed"):
            c = cfg_of(self.b, "[quiet]\nordinary = 10\n")
            self.assertTrue(c.ok)
            self.assertEqual((c["quiet.ordinary"], c.source("quiet.ordinary")), (10, "brain.toml"))
            self.assertEqual((c["quiet.focus"], c.source("quiet.focus")), (21, "default"))
        with self.subTest("an unquoted date is a date"):
            c = cfg_of(self.b, '[reviews]\ncycle = "6m"\nanchor = 2026-01-05\n')
            self.assertEqual(c["reviews.anchor"], datetime.date(2026, 1, 5))
        with self.subTest("an invalid file contributes nothing"):
            c = cfg_of(self.b, "[quiet]\nfocus = 5\nordinary = true\n")
            self.assertEqual((c["quiet.focus"], c.source("quiet.focus")), (21, "default"))
            self.assertEqual(cfg_of(self.b, "[limits.focus]\nmax = true\n")["limits.focus.max"], 0)

    def test_errors(self):
        for name, text, want in BRAIN_ERRORS:
            with self.subTest(name):
                errors = cfg_of(self.b, text).errors
                self.assertEqual(len(errors), len(want), errors)
                for error, pattern in zip(errors, want):
                    self.assertRegex(error, pattern)


# (behaviour, brain.toml, local.toml, the store, what to expect). Expectations:
# `values` {key: value or (value, source)}; `local` a regex for each of
# local_errors, in order (default: none); `ok`, `notes` (regexes), `warnings`,
# and `errors` (brain.toml's: True for some, else the list).
MACHINE = [
    ("notify keys override and are attributed",
     '[notify]\nat = "09:00"\ndays = ["tue"]\n', local('.notify]\nat = "08:00"\n'), STORE,
     {"values": {"notify.at": ("08:00", "local.toml"), "notify.days": (["tue"], "brain.toml")},
      "ok": True}),
    ("tasks.enabled comes from local.toml", None, local(".tasks]\nenabled = false\n"), STORE,
     {"values": {"tasks.enabled": (False, "local.toml")}}),
    ("only machine keys are allowed, and brain.toml is not blamed",
     None, local(".limits.focus]\nmax = 1\n"), STORE,
     {"local": [r"limits\.focus\.max.*not a machine key"],
      "values": {"limits.focus.max": (0, "default")}, "errors": []}),
    ("a machine value is validated like any other", None, local('.notify]\nat = "25:00"\n'),
     STORE, {"local": [r"local\.toml: notify\.at:"]}),
    ("a machine value has its type", None, local(".notify]\nenabled = 1\n"), STORE,
     {"local": [r"expected boolean, got integer"]}),
    ("another store's valid table applies nothing here, and only `config` says so",
     None, local('.notify]\nat = "08:00"\n', store="/other"), STORE,
     {"values": {"notify.at": "10:00"}, "ok": True, "notes": [r"no \[stores\."],
      "warnings": []}),
    ("another store's invalid value is an error",
     None, local('.notify]\nat = "25:99"\n', store="/other"), STORE,
     {"ok": False, "local": [r'stores\."/other": notify\.at:']}),
    ("another store's non-machine key is an error",
     None, local(".limits.focus]\nmax = 3\n", store="/other"), STORE,
     {"local": [r"not a machine key"]}),
    ("another store's unknown key is an error",
     None, local(".notify]\nbogus = 1\n", store="/other"), STORE, {"local": [r"unknown key"]}),
    ("another store's broken table does not discard this one's",
     None, local('.notify]\nenabled = false\n') + '\n[stores."/other".notify]\nat = "9:30"\n',
     STORE, {"values": {"notify.enabled": (False, "local.toml")}, "ok": False,
             "local": [r'stores\."/other": notify\.at:']}),
    ("an unknown top-level table does not discard this store's table",
     None, local('.notify]\nenabled = false\n') + "\n[stuff]\nx = 1\n", STORE,
     {"values": {"notify.enabled": False}, "local": [r"stuff: unknown table"]}),
    ("a problem in this store's table discards the whole table",
     None, local('.notify]\nenabled = false\nat = "9:30"\n'), STORE,
     {"values": {"notify.enabled": (True, "default")}, "local": [r"notify\.at"]}),
    ("a bad brain.toml does not discard local.toml",
     "[notify]\nbogus = 1\n", local('.notify]\nenabled = false\n'), STORE,
     {"values": {"notify.enabled": (False, "local.toml")}, "errors": True}),
    *((f"a store path must be absolute ({path})", None,
       local(".tasks]\nenabled = false\n", store=path), STORE,
       {"local": [r"not an absolute path"]}) for path in ("~/brain", "relative/path")),
    ("a relative store path's table is still validated",
     None, local(".limits.focus]\nmax = 3\n", store="relative/path"), STORE,
     {"local": [r"not an absolute path", r"not a machine key"]}),
    ("a trailing slash still matches", None, local('.notify]\nat = "08:00"\n', STORE + "/"),
     STORE, {"values": {"notify.at": ("08:00", "local.toml")}, "notes": []}),
    ("two tables for one store are an error",
     None, f'[stores."{STORE}".notify]\nat = "08:00"\n[stores."{STORE}/".notify]\nat = "09:00"\n',
     STORE, {"local": [r"names the same store"], "values": {"notify.at": "10:00"}}),
    ("an unknown top-level table", None, "[stuff]\nx = 1\n", STORE,
     {"local": [r"^local\.toml: stuff: unknown table"]}),
    ("a parse error carries its line and column", None, "oops = [\n", STORE,
     {"local": [r"^local\.toml:1:9: "]}),
    ("a bad local file does not discard brain.toml",
     "[quiet]\nfocus = 5\n", local(".limits.focus]\nmax = 1\n"), STORE,
     {"values": {"quiet.focus": (5, "brain.toml")}, "local": [r"not a machine key"]}),
]


class MachineLayer(SandboxCase):
    @classmethod
    def setUpClass(cls):
        cls.b = load_brain()

    def expect(self, c, want):
        for key, value in want.get("values", {}).items():
            if isinstance(value, tuple):
                self.assertEqual((c[key], c.source(key)), value, key)
            else:
                self.assertEqual(c[key], value, key)
        self.assertEqual(len(c.local_errors), len(want.get("local", [])), c.local_errors)
        for error, pattern in zip(c.local_errors, want.get("local", [])):
            self.assertRegex(error, pattern)
        if "ok" in want:
            self.assertEqual(c.ok, want["ok"])
        if "notes" in want:
            self.assertEqual(len(c.notes), len(want["notes"]), c.notes)
            for note, pattern in zip(c.notes, want["notes"]):
                self.assertRegex(note, pattern)
        if "warnings" in want:
            self.assertEqual(c.warnings, want["warnings"])
        if want.get("errors") is True:
            self.assertTrue(c.errors)
        elif "errors" in want:
            self.assertEqual(c.errors, want["errors"])

    def test_layers(self):
        for name, brain, local_text, store, want in MACHINE:
            with self.subTest(name):
                self.expect(cfg_of(self.b, brain, local_text, store), want)

    def test_a_symlinked_path_matches_its_target(self):
        real = self.sb.root / "real"
        real.mkdir()
        (self.sb.root / "link").symlink_to(real)
        c = cfg_of(self.b, None, local('.notify]\nat = "08:00"\n', store=str(self.sb.root / "link")),
                   store=str(real))
        self.assertEqual(c.source("notify.at"), "local.toml")


class NoTomllib(SandboxCase):
    """Without tomllib (python before 3.11) a store with a config file stops
    loudly, never on the defaults. In this process, with `import tomllib`
    failing; test_fast_py39 runs a real interpreter with a PYTHONPATH stub."""

    def test_an_import_failure_is_a_loud_error_never_defaults(self):
        b = load_brain()
        with mock.patch.dict(sys.modules, {"tomllib": None}):
            with self.assertRaises(b.ConfigUnavailable) as cm:
                b._config_from_texts("[quiet]\nfocus = 5\n")
        self.assertIn("tomllib is not importable", str(cm.exception))

    def test_every_reader_stops_and_a_store_without_config_works(self):
        store = self.sb.root / "s"
        shutil.copytree(TEMPLATES, store)
        env = {"BRAIN_DIR": str(store), **tclock(DAY)}
        # (argv, exit code, the stream that names the problem)
        for argv, code, stream in ((["check"], 1, "stderr"), (["config"], 1, "stderr"),
                                   (["health", "--no-fetch"], None, "stdout"),
                                   (["review"], 1, "stderr")):
            with self.subTest(argv):
                with mock.patch.dict(sys.modules, {"tomllib": None}):
                    r = self.sb.brain(*argv, extra=env, spawn=False)
                if code is not None:
                    self.assertEqual(r.returncode, code, r.stderr)
                self.assertIn("tomllib is not importable", getattr(r, stream))
                self.assertNotIn("Traceback", r.stderr)
        with self.subTest("a store without any config file still works"):
            (store / "brain.toml").unlink()
            with mock.patch.dict(sys.modules, {"tomllib": None}):
                r = self.sb.brain("check", extra=env, spawn=False)
            self.assertEqual(r.returncode, 0, r.stderr)


class Scaffold(SandboxCase):
    def setUp(self):
        super().setUp()
        self.b = load_brain()

    def test_the_template_and_config_defaults_are_the_scaffold(self):
        template = (TEMPLATES / "brain.toml").read_text(encoding="utf-8")
        self.assertEqual(template, self.b._scaffold_text())
        with self.subTest("sync's template is this one, also run from the repo"):
            with mock.patch.dict(os.environ):
                os.environ.pop("BRAIN_TEMPLATE_DIR", None)
                tpl = self.b.template_dir()
            self.assertEqual((tpl / "brain.toml").read_text(encoding="utf-8"), template)
            with mock.patch.dict(os.environ, {"BRAIN_TEMPLATE_DIR": str(self.sb.root)}):
                self.assertEqual(self.b.template_dir(), self.sb.root)
        r = self.sb.brain("config", "--defaults")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, template)

    def test_every_key_and_its_default_appear_commented_out(self):
        text = self.b._scaffold_text()
        for ln in text.splitlines():
            self.assertTrue(not ln.strip() or ln.startswith("#"), ln)
        for ck in self.b.CONFIG_KEYS:
            name = ck.key.rpartition(".")[2]
            want = "(unset)" if ck.default is None else self.b._fmt_default(ck.default)
            self.assertIn(f"# {name} = {want}\n", text, ck.key)
            self.assertIn(f"# {ck.doc}", text, ck.key)
        self.assertNotIn("tasks.enabled", text)
        self.assertNotIn("enabled = true\n# tasks", text)

    def test_the_scaffold_changes_nothing(self):
        """The scaffold is the defaults, so writing every line out must be
        indistinguishable from having no file: the design's own test."""
        with self.subTest("uncommented, it is valid and every default"):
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
            self.assertEqual(c.values, self.b._config_from_texts(None).values)
        with self.subTest("a fresh store's config is the same as no file"):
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

    def brain_toml(self, text):
        (self.store / "brain.toml").write_text(text, encoding="utf-8")

    def test_the_table(self):
        with self.subTest("every key with its value and source, and the built-in values"):
            r = self.b("config")
            self.assertEqual(r.returncode, 0, r.stderr)
            out = r.stdout
            self.assertRegex(out, r"(?m)^limits\.focus\.max +0 +default$")
            self.assertRegex(out, r"(?m)^quiet\.ordinary +21 +default$")
            self.assertRegex(out, r'(?m)^limits\.focus\.kinds +\["goal", "initiative", "project"\] +default$')
            self.assertRegex(out, r"(?m)^reviews\.anchor +\(unset\) +default$")
            for ck in load_brain().ALL_CONFIG_KEYS:
                self.assertRegex(out, rf"(?m)^{re.escape(ck.key)} ", ck.key)
            self.assertRegex(out, r"(?m)^log\.max_lines / log\.keep_entries +400 / 150 +built-in \(not configurable\)$")
            self.assertRegex(out, r"(?m)^inbox\.age_days +3 +built-in \(not configurable\)$")
            self.assertRegex(out, r"(?m)^page\.oversize_lines +300 +built-in \(not configurable\)$")
            self.assertRegex(out, r"(?m)^snooze\.days +30 +built-in \(not configurable\)$")
            self.assertRegex(out, r"(?m)^encryption scope +every file but \.gitattributes, "
                                  r"\.gitignore, \.git-crypt/ +built-in \(not configurable\)$")
        with self.subTest("brain.toml values show their source"):
            self.brain_toml("[quiet]\nordinary = 10\n")
            out = self.b("config").stdout
            self.assertRegex(out, r"(?m)^quiet\.ordinary +10 +brain\.toml$")
            self.assertRegex(out, r"(?m)^quiet\.focus +21 +default$")
        with self.subTest("an invalid file shows the defaults and says so"):
            self.brain_toml("[quiet]\nfocus = 5\nordinary = true\n")
            r = self.b("config")
            self.assertEqual(r.returncode, 1)
            self.assertRegex(r.stdout, r"(?m)^quiet\.focus +21 +default$")
            self.assertIn("quiet.ordinary: expected integer", r.stderr)

    def test_check_and_local_toml(self):
        with self.subTest("check exit codes"):
            self.assertEqual(self.b("config", "--check").returncode, 0)
            self.brain_toml("[limits.focus]\nmax = true\n")
            r = self.b("config", "--check")
            self.assertEqual(r.returncode, 1)
            self.assertIn("limits.focus.max: expected integer", r.stderr)
            self.brain_toml("")
        cfg_dir = self.sb.root / "config" / "brain"
        cfg_dir.mkdir(parents=True)
        with self.subTest("local.toml wins for machine keys"):
            (cfg_dir / "local.toml").write_text(
                f'[stores."{self.store}".notify]\nat = "08:00"\n', encoding="utf-8")
            self.assertRegex(self.b("config").stdout, r"(?m)^notify\.at +08:00 +local\.toml$")
        for table in ("limits.focus]\nmax = 1", "quiet]\nfocus = 1"):
            with self.subTest(f"local.toml cannot move {table.split(']')[0]}"):
                (cfg_dir / "local.toml").write_text(f'[stores."{self.store}".{table}\n',
                                                    encoding="utf-8")
                r = self.b("config", "--check")
                self.assertEqual(r.returncode, 1)
                self.assertEqual(quiet(r.stderr).count("not a machine key"), 1)

    def test_json(self):
        data = json.loads(self.b("config", "--json").stdout)
        by = {k["key"]: k for k in data["keys"]}
        self.assertEqual(by["quiet.focus"]["value"], 21)
        self.assertEqual(by["reviews.anchor"]["value"], None)
        self.assertEqual(by["notify.at"]["overridable_by"], "local.toml")
        self.assertEqual(data["errors"], [])
        self.assertTrue(data["builtin"])
        with self.subTest("dates are ISO"):
            self.brain_toml('[reviews]\ncycle = "6m"\nanchor = 2026-01-05\n')
            by = {k["key"]: k for k in json.loads(self.b("config", "--json").stdout)["keys"]}
            self.assertEqual(by["reviews.anchor"]["value"], "2026-01-05")


class PageChain(SandboxCase):
    """The design's worked quiet_days table: brain.toml has focus 5 and
    ordinary 10, and an area carries quiet_days 30."""

    TABLE = [
        # (own attention, own quiet_days, flag, status, threshold, source starts
        # with, the chain's labels when the row checks them)
        ("focus", None, None, "active", 5, "brain.toml quiet.focus", None),
        (None, None, None, "active", 30, "ancestor areas/example-area.md",
         ["brain.toml quiet.ordinary", "ancestor areas/example-area.md"]),
        (None, "0", None, "active", 0, "page", None),
        ("focus", "2", None, "active", 2, "page", ["brain.toml quiet.focus", "page"]),
        (None, "9", None, "active", 9, "page", None),
        ("tracking", None, None, "active", 21, "default quiet.tracking", None),
        ("focus", "2", 7, "active", 7, "flag", None),
        (None, None, 7, "active", 7, "flag", None),
        (None, "0", 7, "active", 7, "flag", None),
        # A blocked page answers to quiet.blocked alone; a flag still wins.
        (None, "5", None, "blocked", 0, "default quiet.blocked", None),
        (None, "5", 3, "blocked", 3, "flag", None),
    ]

    def setUp(self):
        super().setUp()
        self.store = self.sb.root / "s"
        shutil.copytree(TEMPLATES, self.store)
        (self.store / "brain.toml").write_text("[quiet]\nfocus = 5\nordinary = 10\n",
                                               encoding="utf-8")
        self.env = {"BRAIN_DIR": str(self.store), **tclock(DAY)}

    def write(self, rel, title, kind, extra="", status="active"):
        p = self.store / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"---\ntitle: {title}\nkind: {kind}\nstatus: {status}\nowner: me\n"
                     f"created: 2026-11-01\nupdated: 2026-11-01\n{extra}---\n\n# {title}\n",
                     encoding="utf-8")

    def write_project(self, attention, own, status="active"):
        extra = ""
        if attention:
            extra += f"attention: {attention}\n"
        if own is not None:
            extra += f"quiet_days: {own}\n"
        self.write("areas/example-area.md", "Area", "area", "quiet_days: 30\n")
        self.write("projects/project-x.md", "Project X", "project",
                   f"parent: \"[[example-area]]\"\n{extra}", status=status)

    def resolved(self, slugs, flag=None):
        """{slug: _resolve_field(page, "quiet_days")} over the store as it is."""
        with mock.patch.dict(os.environ, self.env):
            b = load_brain()
            cfg = b._load_config()
            pages = [pg for pg in b._pages_at("worktree") if pg.has_fm]
            by = {pg.slug: pg for pg in pages}
            idx = b._RefIndex(pages)
            return {s: b._resolve_field(by[s], "quiet_days", cfg, idx, flag=flag) for s in slugs}

    def test_worked_table(self):
        for attention, own, flag, status, want, source, chain in self.TABLE:
            with self.subTest(attention=attention, own=own, flag=flag, status=status):
                self.write_project(attention, own, status)
                r = self.resolved(["project-x"], flag)["project-x"]
                self.assertEqual(r.value, want, r)
                self.assertTrue(r.source.startswith(source), r.source)
                self.assertEqual(r.never, want == 0 and r.source != "flag")
                if chain is not None:
                    self.assertEqual([lb for lb, _, _ in r.chain], chain)
                    self.assertEqual([hit for _, _, hit in r.chain],
                                     [False] * (len(chain) - 1) + [True])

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
        r = self.resolved(["project-x", "project-z"])
        self.assertEqual((r["project-x"].value, r["project-z"].value), (30, 3))

    def test_config_page_prints_the_chain(self):
        self.write_project("focus", "2")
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
        self.brain_toml("[quiet]\nfocus = 10\nordinary = 20\n")

    def brain_toml(self, text):
        (self.store / "brain.toml").write_text(text, encoding="utf-8")

    def review(self, *args):
        r = self.sb.brain("review", "--json", *args, extra=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def health_issues(self, *args):
        r = self.sb.brain("health", "--no-fetch", "--json", *args, extra=self.env)
        return {i["key"]: i["detail"] for i in json.loads(r.stdout)["issues"]}

    def test_each_page_against_its_own_threshold_unless_a_flag_says(self):
        for flag, want in (((), ["p-focus"]),
                           (("--stale", "14"), ["p-blocked", "p-focus", "p-never", "p-plain"]),
                           (("--stale", "20"), [])):
            with self.subTest(review=flag):
                self.assertEqual(sorted(p["slug"] for p in self.review(*flag)["quiet"]), want)
        for flag, want in (((), "1 gone quiet"), (("--stale", "14"), "4 gone quiet >14d")):
            with self.subTest(health=flag):
                self.assertEqual(self.health_issues(*flag).get("quiet"), want)

    def test_the_goal_stall_and_verify_grace_thresholds(self):
        (self.store / "goals" / "g1.md").write_text(
            "---\ntitle: g1\nkind: goal\nstatus: active\nowner: me\ncreated: 2026-11-24\n"
            "updated: 2026-11-24\nverified: 2026-11-24\nstarted: 2026-11-24\ndue: 2026-12-31\n"
            "---\n\n# x\n", encoding="utf-8")
        for stall, flagged in ((14, True), (30, False)):
            with self.subTest(goal_stall=stall):
                self.brain_toml(f"[quiet]\ngoal_stall = {stall}\n")
                goal = next(g for g in self.review()["goals"] if g["slug"] == "g1")
                self.assertEqual(goal["stalled"], flagged)
        (self.store / "projects" / "p-new.md").write_text(
            "---\ntitle: New\nkind: project\nstatus: active\nowner: me\ncreated: 2026-12-07\n"
            "updated: 2026-12-07\nstarted: 2026-12-07\n---\n\n# x\n", encoding="utf-8")
        # grace 0: at once; 2 days old with a grace of 2: counts; 3: still within it
        for text, want in (("", ["p-new"]), ("[verify]\ngrace_days = 2\n", ["p-new"]),
                           ("[verify]\ngrace_days = 3\n", [])):
            with self.subTest(verify=text):
                self.brain_toml(text)
                self.assertEqual(sorted(p["slug"] for p in self.review()["unverified"]), want)

    def test_an_invalid_brain_toml_is_reported_and_the_defaults_used(self):
        self.brain_toml("[quiet]\nfocus = true\n")
        with self.subTest("health says so"):
            issues = self.health_issues()
            self.assertIn("brain.toml invalid", issues["config"])
            # defaults: 21 days, so none of the 15-day-old pages is quiet
            self.assertNotIn("quiet", issues)
        with self.subTest("review warns and continues"):
            r = self.sb.brain("review", extra=self.env)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("warning: brain.toml: quiet.focus: expected integer", r.stderr)


if __name__ == "__main__":
    unittest.main()

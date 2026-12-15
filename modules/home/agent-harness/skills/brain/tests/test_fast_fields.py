"""The page-field registry (FIELDS): typed validation, shape rules, the writers
(`new`, `set`, `unset`, `tag`, `normalize`, `mv`), unknown and near-miss keys,
unreadable frontmatter lines, ancestors and parent cycles, and PERSONAL.md.
Fast tier: a store directory without git."""

from __future__ import annotations

import os
import shutil
import unittest
from unittest import mock

from fixture import TEMPLATES, SandboxCase, budget, load_brain, quiet, tclock

DAY = "2026-12-09"
WITH_PAT = 'with:\n  - "[[pat-doe]]"\n'


def fm(title="T", kind="project", status="active", extra="", tags=None):
    lines = [f"title: {title}", f"kind: {kind}", f"status: {status}", "owner: me",
             "created: 2026-12-01", "updated: 2026-12-01"]
    if status == "active":
        lines.append("started: 2026-12-01")
    if tags:
        lines.append(f"tags: [{', '.join(tags)}]")
    return "---\n" + "\n".join(lines) + "\n" + extra + "---\n\n# " + title + "\n"


def bucket(kind):
    return "resources" if kind == "resource" else kind + "s"


class StoreCase(SandboxCase):
    """A store directory (templates, no git) the CLI and the module run against."""

    def setUp(self):
        super().setUp()
        self.store = self.sb.root / "s"
        shutil.copytree(TEMPLATES, self.store)
        self.env = {"BRAIN_DIR": str(self.store), **tclock(DAY)}

    def b(self, *args, extra=None):
        return self.sb.brain(*args, extra={**self.env, **(extra or {})})

    def ok(self, *args):
        r = self.b(*args)
        self.assertEqual(r.returncode, 0, f"{args}: {r.stdout}{r.stderr}")
        return r

    def put(self, rel, text):
        p = self.store / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def read(self, rel) -> str:
        return (self.store / rel).read_text(encoding="utf-8")

    def person(self, slug="pat-doe"):
        self.put(f"resources/{slug}.md", fm(slug, "resource", tags=["person"]))

    def series(self, sid="n-0000a1", with_="pat-doe", status="active"):
        """A series with its person, written directly (the writers are not under test)."""
        self.person(with_)
        self.put(f"resources/{sid}.md", fm("Series", "resource", status, tags=["series"],
                                           extra=f'with:\n  - "[[{with_}]]"\n'))

    def module(self):
        """brain.py loaded with BRAIN_DIR pointing at this store."""
        with mock.patch.dict(os.environ, self.env):
            return load_brain()

    def validate(self, rel, **kw):
        b = self.module()
        with mock.patch.dict(os.environ, self.env):
            return b.validate_page(b.parse_page(self.store / rel), True,
                                   extra=kw.pop("extra", frozenset()), **kw)


class Registry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = load_brain()

    def test_names_unique_and_order_derived_v8_order_unchanged(self):
        names = [f.name for f in self.b.FIELDS]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(self.b.FIELD_ORDER, names)
        core = [f for f in self.b.FIELD_ORDER if self.b.FIELDS_BY_NAME[f].core]
        self.assertEqual(core, [                     # existing pages keep their order
            "title", "kind", "status", "attention", "progress", "next", "owner",
            "created", "updated", "verified", "started", "finished", "due",
            "summary", "parent", "source", "sha256", "repos", "tags", "links"])

    def test_shape_fields_tags_and_settable(self):
        self.assertEqual(sorted(f.name for f in self.b.SHAPE_FIELDS), sorted([
            "lead_days", "horizon", "quiet_days", "owed_alert_days", "with", "cadence",
            "grace_days", "subject", "dstask_tag", "review_cycle", "review_anchor"]))
        for tag in ("series", "perf-review", "evidence"):
            self.assertIn(tag, self.b.SHAPE_TAGS)
        self.assertEqual(self.b.SETTABLE, {f.name for f in self.b.FIELDS if f.settable})
        self.assertIn("with", self.b.SETTABLE)
        self.assertIn("started", self.b.SETTABLE)
        self.assertNotIn("created", self.b.SETTABLE)


class Values(unittest.TestCase):
    def test_values(self):
        """(field, value, None for accepted, else a fragment of the refusal)."""
        b = load_brain()
        rows = []
        for name, lo, hi in (("quiet_days", 0, 365), ("lead_days", 0, 180),
                             ("owed_alert_days", 0, 90), ("grace_days", 0, 30)):
            rows += [(name, str(lo), None), (name, str(hi), None)]
            rows += [(name, v, "is not an integer") for v in (str(hi + 1), "-1", "x", "1.5")]
            rows.append((name, ["1"], "single value"))
        rows += [
            ("horizon", "half", None), ("horizon", "decade", "is not one of"),
            ("cadence", "2w", None), ("cadence", "w2", "does not match"),
            ("cadence", "1 w", "does not match"),
            ("review_anchor", "2026-02-28", None), ("review_anchor", "2026-02-30", "ISO"),
            ("subject", "me", None), ("subject", "[[pat-doe]]", None),
            ("subject", "pat-doe", "neither `me` nor"),
            ("dstask_tag", "leads.team_1", None), ("dstask_tag", "two words", "does not match"),
            ("with", ["[[pat-doe]]", "[[sam-roe]]"], None),
            ("with", "[[pat-doe]]", "must be a list"), ("with", ["pat-doe"], "is not a [[wikilink]]"),
        ]
        for name, value, want in rows:
            with self.subTest(field=name, value=value):
                why = b._bad_value(b.FIELDS_BY_NAME[name], value)
                if want is None:
                    self.assertIsNone(why)
                else:
                    self.assertIn(want, why or "")


class Validate(StoreCase):
    def test_each_field_on_its_shape_is_accepted(self):
        cases = {
            "quiet_days: 5": ("project", None),
            "lead_days: 7": ("project", None),
            "horizon: half": ("goal", None),
            "owed_alert_days: 2": ("resource", ["person"]),
            "dstask_tag: leads": ("resource", ["person"]),
            "review_cycle: 6m": ("resource", ["person"]),
            "review_anchor: 2026-01-05": ("resource", ["person"]),
            "cadence: 1w": ("resource", ["series"]),
            "grace_days: 2": ("resource", ["series"]),
            "subject: me": ("resource", ["perf-review"]),
        }
        for i, (line, (kind, tags)) in enumerate(cases.items()):
            with self.subTest(line):
                # Neutral-shaped stems: series and perf-review pages are sensitive (D7).
                rel = f"{bucket(kind)}/n-0000b{i}.md"
                with_ = WITH_PAT if tags == ["series"] else ""
                with_ += "due: 2027-01-08\n" if tags == ["perf-review"] else ""
                self.put(rel, fm(kind=kind, tags=tags, extra=with_ + line + "\n"))
                self.assertEqual(self.validate(rel)[0], [])
        with self.subTest("incomplete_ok lets `tag` write a series without with"):
            self.put("resources/n-0000a1.md", fm(kind="resource", tags=["series"]))
            self.assertEqual(self.validate("resources/n-0000a1.md", incomplete_ok=True)[0], [])

    def test_refusals_name_the_page(self):
        # (behaviour, kind, tags, frontmatter lines, one of the page's errors
        # after "<path>: ", whole, or a fragment of one when it ends in "…")
        rows = [(f"{line} on the wrong shape", kind, tags, line + "\n",
                 f"'{line.split(':')[0]}' is allowed only on {where} pages")
                for line, kind, tags, where in (
                    ("quiet_days: 5", "resource", None, "project, initiative or area"),
                    ("horizon: half", "project", None, "goal"),
                    ("owed_alert_days: 2", "project", None, "person"),
                    ("dstask_tag: leads", "project", None, "person or series"),
                    ("review_cycle: 6m", "resource", ["series"], "person"),
                    ("cadence: 1w", "resource", ["person"], "series"),
                    ("grace_days: 2", "project", None, "series"),
                    ("subject: me", "resource", ["person"], "perf-review or evidence"))]
        rows += [
            ("with only on a series", "project", None, WITH_PAT,
             "'with' is allowed only on series pages"),
            ("a malformed integer", "project", None, "quiet_days: soon\nlead_days: 999\n",
             "quiet_days 'soon' is not an integer 0–365"),
            ("an integer out of bounds", "project", None, "quiet_days: soon\nlead_days: 999\n",
             "lead_days '999' is not an integer 0–180"),
            ("a bare with item", "resource", ["series"], "with:\n  - pat-doe\n",
             "…is not a [[wikilink]]"),
            ("a series needs with", "resource", ["series"], "", "…series without 'with'"),
            ("an empty with is none", "resource", ["series"], "with: []\n",
             "…series without 'with'"),
        ]
        for i, (name, kind, tags, extra, want) in enumerate(rows):
            with self.subTest(name):
                rel = f"{bucket(kind)}/n-0000c{i:x}.md"
                self.put(rel, fm(kind=kind, tags=tags, extra=extra))
                errs = self.validate(rel)[0]
                if want.startswith("…"):
                    self.assertTrue(any(e.startswith(f"{rel}: ") and want[1:] in e
                                        for e in errs), errs)
                else:
                    self.assertIn(f"{rel}: {want}", errs)
        with self.subTest("a series without with has that one error"):
            self.put("resources/n-0000a1.md", fm(kind="resource", tags=["series"]))
            self.assertEqual(len(self.validate("resources/n-0000a1.md")[0]), 1)


class UnknownKeys(StoreCase):
    def test_unknown_key_modes(self):
        p = self.put("projects/u.md", fm(extra="mood: fine\n"))
        line = self.module().parse_page(p).key_lines["mood"]
        with self.subTest("an unknown key is a warning naming extra_fields"):
            errs, warns = self.validate("projects/u.md")
            self.assertEqual(errs, [])
            self.assertEqual(len(warns), 1)
            self.assertIn("unknown key 'mood'", warns[0])
            self.assertIn("extra_fields", warns[0])
        with self.subTest("an extra field is known"):
            self.assertEqual(self.validate("projects/u.md", extra=frozenset({"mood"})), ([], []))
        with self.subTest("staged and added, it is an error"):
            errs, warns = self.validate("projects/u.md", added={line})
            self.assertEqual(warns, [])
            self.assertIn("unknown key 'mood'", errs[0])
        with self.subTest("staged on an old line, still a warning"):
            errs, warns = self.validate("projects/u.md", added={1})
            self.assertEqual((errs, len(warns)), ([], 1))

    def test_near_misses_are_errors_whatever_the_mode(self):
        cases = {"quiet-days": "quiet_days", "lead-days": "lead_days", "quiet_day": "quiet_days",
                 "titel": "title", "link": "links", "tag": "tags", "updatd": "updated",
                 "review-cycle": "review_cycle", "owed-alert-days": "owed_alert_days",
                 "dstask-tag": "dstask_tag", "grace-days": "grace_days"}
        for i, (key, want) in enumerate(cases.items()):
            with self.subTest(key):
                rel = f"projects/n{i}.md"
                self.put(rel, fm(extra=f"{key}: 5\n"))
                errs, warns = self.validate(rel)
                self.assertEqual(warns, [])
                self.assertEqual(len(errs), 1)
                self.assertIn(f"did you mean '{want}'", errs[0])
                self.assertIn(f"key '{key}'", errs[0])
        with self.subTest("a declared extra field is never a near miss"):
            self.put("projects/n.md", fm(extra="tag: x\n"))
            self.assertEqual(self.validate("projects/n.md", extra=frozenset({"tag"})), ([], []))
        with self.subTest("distant keys are not near misses"):
            b = self.module()
            for key in ("mood", "aliases", "cssclasses", "publish", "team"):
                self.assertIsNone(b._near_miss(key), key)


class Rejects(StoreCase):
    def test_frontmatter_lines_nothing_could_read(self):
        b = self.module()
        for name, text, want in (
                ("a continuation, a stray line and an orphan item",
                 "---\ntitle: T\nkind: project\nstatus: active\ntags: [a,\n  b]\n"
                 "stray line without a colon\n  - orphan item\nowner: me\n---\n\nbody\n",
                 [(6, "  b]"), (7, "stray line without a colon"), (8, "  - orphan item")]),
                ("comments, blank lines, block lists and quoted colons are readable",
                 "---\ntitle: T\n# a comment\n\nkind: project\ntags:\n  - a\n  - b\n"
                 "links: []\nnext: \"do: it\"\n---\n\n- not frontmatter\n", []),
                ("no frontmatter, no rejects", "just a body\nwith lines\n", [])):
            with self.subTest(name):
                self.assertEqual(b._frontmatter_rejects(text), want)

    def test_an_error_on_added_lines_a_warning_on_existing_ones(self):
        self.put("projects/r.md", fm(extra="stray line\n"))
        page = self.module().parse_page(self.store / "projects/r.md")
        (n, _), = page.rejects
        errs, warns = self.validate("projects/r.md", added={n})
        self.assertEqual(warns, [])
        self.assertIn(f"projects/r.md:{n}: frontmatter line not understood", errs[0])
        errs, warns = self.validate("projects/r.md", added=set())
        self.assertEqual((errs, len(warns)), ([], 1))
        errs, warns = self.validate("projects/r.md")                 # not the gate
        self.assertEqual((errs, len(warns)), ([], 1))
        with self.subTest("check reports them as warnings and --strict fails"):
            r = self.b("check")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("frontmatter line not understood", r.stderr)
            self.assertEqual(self.b("check", "--strict").returncode, 1)


class Ancestors(StoreCase):
    def pages(self):
        b = self.module()
        with mock.patch.dict(os.environ, self.env):
            return b, [pg for pg in b._pages_at("worktree") if pg.has_fm]

    def test_the_walk_up(self):
        self.put("areas/example-area.md", fm(kind="area"))
        self.put("goals/example-goal.md", fm(kind="goal", extra='parent: "[[example-area]]"\n'))
        self.put("projects/project-x.md", fm(extra='parent: "[[example-goal]]"\n'))
        self.put("areas/a.md", fm(kind="area"))
        self.put("projects/p-bare.md", fm(extra="parent: areas/a\n"))
        self.put("projects/p-link.md", fm(extra='parent: "[[areas/a]]"\n'))
        self.put("areas/c1.md", fm(kind="area", extra='parent: "[[c2]]"\n'))
        self.put("areas/c2.md", fm(kind="area", extra='parent: "[[c1]]"\n'))
        self.put("projects/p-cycle.md", fm(extra='parent: "[[c1]]"\n'))
        self.put("areas/me.md", fm(kind="area", extra='parent: "[[me]]"\n'))
        self.put("areas/dup.md", fm(kind="area"))
        self.put("projects/dup.md", fm())
        self.put("projects/bare.md", fm(extra='parent: "[[dup]]"\n'))
        self.put("projects/pathed.md", fm(extra='parent: "[[areas/dup]]"\n'))
        self.put("projects/p-missing.md", fm(extra='parent: "[[nowhere]]"\n'))
        rows = [("nearest first", "projects/project-x.md",
                 ["goals/example-goal.md", "areas/example-area.md"]),
                ("a bare path parent resolves", "projects/p-bare.md", ["areas/a.md"]),
                ("a path link parent resolves", "projects/p-link.md", ["areas/a.md"]),
                ("a cycle terminates", "areas/c1.md", ["areas/c2.md"]),
                ("a cycle above a page terminates", "projects/p-cycle.md",
                 ["areas/c1.md", "areas/c2.md"]),
                ("a self parent has no ancestors", "areas/me.md", []),
                ("a duplicate stem stops the walk", "projects/bare.md", []),
                ("unless a path is given", "projects/pathed.md", ["areas/dup.md"]),
                ("a missing parent ends the walk", "projects/p-missing.md", [])]
        with mock.patch.dict(os.environ, self.env):
            b, pages = self.pages()
            idx = b._RefIndex(pages)
            by = {b.rel(pg.path): pg for pg in pages}
            for name, rel, want in rows:
                with self.subTest(name):
                    self.assertEqual([b.rel(a.path) for a in b._ancestors(by[rel], idx)], want)

    def test_cycles_are_found_once_each_and_check_reports_them(self):
        self.put("areas/c1.md", fm(kind="area", extra='parent: "[[c2]]"\n'))
        self.put("areas/c2.md", fm(kind="area", extra='parent: "[[c3]]"\n'))
        self.put("areas/c3.md", fm(kind="area", extra='parent: "[[c1]]"\n'))
        self.put("areas/s.md", fm(kind="area", extra='parent: "[[s]]"\n'))
        self.put("projects/p.md", fm(extra='parent: "[[c2]]"\n'))
        with mock.patch.dict(os.environ, self.env):
            b, pages = self.pages()
            errs = b._cycle_errors(pages)
        self.assertEqual(len(errs), 2)
        self.assertTrue(errs[0].startswith("areas/c1.md: parent cycle: c1 → c2 → c3 → c1"))
        self.assertTrue(errs[1].startswith("areas/s.md: parent cycle: s → s"))
        with self.subTest("check reports each cycle once"):
            r = self.b("check")
            self.assertEqual(r.returncode, 1)
            self.assertEqual(quiet(r.stderr).count("parent cycle"), 2)
        with self.subTest("explicit paths: no store pass"):
            self.assertEqual(self.b("check", "areas/c1.md").returncode, 0)


class Writers(StoreCase):
    @budget(0.4, "seven fields set and unset, two normalizes and one check: 17 in-process CLI runs")
    def test_set_and_unset_round_trip_every_plain_field(self):
        self.put("projects/p1.md", fm("p1"))
        self.put("goals/g1.md", fm("g1", "goal"))
        self.person()
        cases = [("projects/p1.md", "quiet_days", "5"), ("projects/p1.md", "lead_days", "7"),
                 ("goals/g1.md", "horizon", "year"),
                 ("resources/pat-doe.md", "owed_alert_days", "0"),
                 ("resources/pat-doe.md", "dstask_tag", "leads"),
                 ("resources/pat-doe.md", "review_cycle", "6m"),
                 ("resources/pat-doe.md", "review_anchor", "2026-01-05")]
        slug = lambda rel: rel.rsplit("/", 1)[1].removesuffix(".md")  # noqa: E731
        for rel, field, value in cases:
            with self.subTest(set=field):
                r = self.ok("set", slug(rel), field, value)
                self.assertIn(f"{rel}: {field} = {value}", r.stdout)      # says what it wrote
                self.assertRegex(self.read(rel), rf"(?m)^{field}: {value}$")
        before = {rel: self.read(rel) for rel, _, _ in cases}
        self.ok("normalize")
        self.assertEqual({rel: self.read(rel) for rel in before}, before, "normalize is stable")
        self.assertEqual(self.ok("normalize").stdout, "nothing to normalize\n")
        r = self.b("check")
        self.assertEqual(r.returncode, 0, r.stderr)
        for rel, field, _ in cases:
            with self.subTest(unset=field):
                self.ok("unset", slug(rel), field)
                self.assertNotIn(f"{field}:", self.read(rel))

    def test_set_refuses_what_validation_refuses(self):
        self.put("projects/p1.md", fm("p1"))
        self.put("goals/g1.md", fm("g1", "goal"))
        for page, field, value, why in [
                ("p1", "quiet_days", "400", "not an integer 0–365"),
                ("p1", "quiet_days", "soon", "not an integer 0–365"),
                ("p1", "quiet_days", "-1", "not an integer 0–365"),
                ("p1", "lead_days", "181", "not an integer 0–180"),
                ("g1", "horizon", "decade", "is not one of"),
                ("p1", "horizon", "year", "'horizon' is allowed only on goal pages"),
                ("g1", "quiet_days", "5", "allowed only on project, initiative or area pages"),
                ("p1", "cadence", "1w", "allowed only on series pages"),
                ("p1", "owed_alert_days", "1", "allowed only on person pages")]:
            with self.subTest(field=field, value=value):
                rel = f"{'goals' if page == 'g1' else 'projects'}/{page}.md"
                before = self.read(rel)
                r = self.b("set", page, field, value)
                self.assertEqual(r.returncode, 1)
                self.assertIn(why, r.stderr)
                self.assertEqual(self.read(rel), before, "a refused write changed the page")

    @budget(0.35, "ten in-process CLI runs, three of them over the whole store")
    def test_a_series_through_the_verbs(self):
        """new, tag +series before it has `with` (check says so), set with and
        the series fields, then check, normalize and links all clean."""
        self.person()
        self.ok("new", "resource", "n-0000a1")
        self.ok("tag", "n-0000a1", "+series")
        self.assertIn("series", self.read("resources/n-0000a1.md"))
        r = self.b("check")
        self.assertEqual(r.returncode, 1, "check after tag +series")
        self.assertEqual(quiet(r.stderr).count("series without 'with'"), 1)
        self.ok("set", "n-0000a1", "with", "pat-doe")
        self.assertIn(WITH_PAT, self.read("resources/n-0000a1.md"))
        self.ok("set", "n-0000a1", "cadence", "1w")
        self.ok("set", "n-0000a1", "grace_days", "2")
        self.ok("set", "n-0000a1", "dstask_tag", "leads")
        self.assertEqual(self.b("check").returncode, 0, "check after the series fields")
        before = self.read("resources/n-0000a1.md")
        self.ok("normalize")
        self.assertEqual(self.read("resources/n-0000a1.md"), before, "normalize is stable")
        self.assertEqual(self.b("links").returncode, 0)

    def test_with_values(self):
        self.series()
        self.person("sam-roe")
        with self.subTest("a comma list, replaced not appended"):
            self.ok("set", "n-0000a1", "with", "pat-doe, sam-roe")
            self.assertIn('  - "[[pat-doe]]"\n  - "[[sam-roe]]"\n', self.read("resources/n-0000a1.md"))
            self.ok("set", "n-0000a1", "with", "[[sam-roe]]")
            text = self.read("resources/n-0000a1.md")
            self.assertIn('  - "[[sam-roe]]"\n', text)
            self.assertNotIn("pat-doe", text)
        self.ok("set", "n-0000a1", "with", "pat-doe")
        with self.subTest("with must resolve to person pages"):
            r = self.b("set", "n-0000a1", "with", "pat-dooe")
            self.assertEqual(r.returncode, 1)
            self.assertEqual(quiet(r.stderr).count("broken link [[pat-dooe]]"), 1)
            self.put("resources/not-a-person.md", fm("not-a-person", "resource"))
            r = self.b("set", "n-0000a1", "with", "not-a-person")
            self.assertEqual(r.returncode, 1)
            self.assertIn("not a person page", r.stderr)
            self.assertIn('"[[pat-doe]]"', self.read("resources/n-0000a1.md"))
        with self.subTest("unset refuses to leave a series without with"):
            r = self.b("unset", "n-0000a1", "with")
            self.assertEqual(r.returncode, 1)
            self.assertIn("series without 'with'", r.stderr)
            self.assertIn("with:", self.read("resources/n-0000a1.md"))

    def test_subject_takes_me_or_a_person(self):
        self.put("resources/n-0000d1.md", fm("Review", "resource", tags=["perf-review"],
                                             extra="due: 2027-01-08\n"))
        self.person()
        self.ok("set", "n-0000d1", "subject", "me")
        self.assertRegex(self.read("resources/n-0000d1.md"), r"(?m)^subject: me$")
        self.ok("set", "n-0000d1", "subject", "pat-doe")
        self.assertRegex(self.read("resources/n-0000d1.md"), r'(?m)^subject: "\[\[pat-doe\]\]"$')
        r = self.b("set", "n-0000d1", "subject", "nobody")
        self.assertEqual(r.returncode, 1)
        self.assertIn("broken link [[nobody]]", r.stderr)
        self.assertEqual(self.b("check").returncode, 0)

    def test_with_and_subject_are_links_for_backlinks_and_mv(self):
        self.series(status="planned")             # mocs/meetings.md shows a status not active
        r = self.ok("links", "--to", "pat-doe")
        self.assertIn("n-0000a1", r.stdout)
        self.ok("mv", "pat-doe", "resources/pat-roe")
        self.assertIn('"[[pat-roe]]"', self.read("resources/n-0000a1.md"))
        self.assertNotIn("pat-doe", self.read("resources/n-0000a1.md"))
        self.assertEqual(self.b("check").returncode, 0)

    def test_check_judges_what_with_names(self):
        self.series()
        self.put("resources/x-page.md", fm("x-page", "resource"))
        text = self.read("resources/n-0000a1.md")
        with self.subTest("a non-person"):
            self.put("resources/n-0000a1.md", text.replace("[[pat-doe]]", "[[x-page]]"))
            r = self.b("check")
            self.assertEqual(r.returncode, 1)
            self.assertIn("'with' names [[x-page]], which is not a person page", r.stderr)
        with self.subTest("a deleted person"):
            self.put("resources/n-0000a1.md", text)
            (self.store / "resources" / "pat-doe.md").unlink()
            r = self.b("check")
            self.assertEqual(r.returncode, 1)
            self.assertIn("broken link [[pat-doe]]", r.stderr)

    def test_normalize_wraps_a_bare_with_and_subject(self):
        self.person()
        self.put("resources/n-0000a1.md", fm(kind="resource", tags=["series"],
                                             extra="with:\n  - pat-doe\n"))
        self.put("resources/n-0000a2.md", fm(kind="resource", tags=["series"], extra="with: pat-doe\n"))
        self.put("resources/n-0000d2.md", fm(kind="resource", tags=["perf-review"],
                                             extra="due: 2027-01-08\nsubject: pat-doe\n"))
        self.ok("normalize")
        for rel in ("resources/n-0000a1.md", "resources/n-0000a2.md"):
            self.assertIn('  - "[[pat-doe]]"', self.read(rel), rel)
        self.assertRegex(self.read("resources/n-0000d2.md"), r'(?m)^subject: "\[\[pat-doe\]\]"$')
        self.assertEqual(self.b("check").returncode, 0)

    def test_new_cannot_make_a_series_without_with(self):
        r = self.b("new", "resource", "n-0000a1", "--tags", "series")
        self.assertEqual(r.returncode, 1)
        self.assertIn("series without 'with'", r.stderr)
        self.assertFalse((self.store / "resources" / "n-0000a1.md").exists())

    def test_set_parent_refuses_a_cycle(self):
        self.put("areas/c1.md", fm("c1", "area"))
        self.put("areas/c2.md", fm("c2", "area", extra='parent: "[[c1]]"\n'))
        r = self.b("set", "c1", "parent", "c2")
        self.assertEqual(r.returncode, 1)
        self.assertIn("parent cycle: c1 → c2 → c1", r.stderr)
        self.assertNotIn("parent", self.read("areas/c1.md"))
        r = self.b("set", "c1", "parent", "c1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("parent cycle", r.stderr)
        self.ok("set", "c1", "parent", "example-area-that-does-not-exist-yet")   # links are the gate's


class TagVerb(StoreCase):
    def test_edits(self):
        self.put("resources/r1.md", fm("r1", "resource", tags=["zeta"]))
        with self.subTest("added and removed, sorted and unique"):
            self.assertIn("tags = [alpha, zeta]", self.ok("tag", "r1", "+alpha", "+zeta").stdout)
            self.assertIn("tags = [alpha, beta]", self.ok("tag", "r1", "+beta", "-zeta").stdout)
            self.assertIn("tags: [alpha, beta]", self.read("resources/r1.md"))
        with self.subTest("nothing to do is not a write"):
            before = self.read("resources/r1.md")
            self.assertIn("unchanged", self.ok("tag", "r1", "+alpha", "-missing").stdout)
            self.assertEqual(self.read("resources/r1.md"), before)
        with self.subTest("leading dashes are removals; the last one drops the field"):
            self.ok("tag", "r1", "-alpha", "-beta")
            self.assertNotIn("tags:", self.read("resources/r1.md"))

    def test_bad_arguments(self):
        self.put("resources/r1.md", fm("r1", "resource"))
        for args, why in ((("Bad",), "write +tag"), (("+Bad",), "is not a tag"),
                          (("+two words",), "is not a tag"), (("+",), "write +tag"),
                          ((), "name the changes")):
            with self.subTest(args):
                r = self.b("tag", "r1", *args)
                self.assertEqual(r.returncode, 1)
                self.assertIn(why, r.stderr)
        self.assertNotIn("tags:", self.read("resources/r1.md"))

    def test_removing_the_person_tag(self):
        self.series()                                              # names pat-doe
        self.person("sam-roe")
        self.put("resources/lee-poe.md", fm("lee-poe", "resource", tags=["person"],
                                            extra="owed_alert_days: 2\n"))
        for slug, why in (("lee-poe", "'owed_alert_days' is allowed only on person pages"),
                          ("pat-doe", "'with' names [[pat-doe]], which is not a person page")):
            with self.subTest(f"refused: {why}"):
                before = self.read(f"resources/{slug}.md")
                r = self.b("tag", slug, "-person")
                self.assertEqual(r.returncode, 1)
                self.assertIn(why, r.stderr)
                self.assertEqual(self.read(f"resources/{slug}.md"), before)
        with self.subTest("from a page nothing names, fine"):
            self.ok("tag", "sam-roe", "-person")
            self.assertNotIn("person", self.read("resources/sam-roe.md"))
        with self.subTest("other tag changes on a named person are fine"):
            self.ok("tag", "pat-doe", "+example-tag")
            self.assertRegex(self.read("resources/pat-doe.md"),
                             r"(?m)^tags: \[example-tag, person\]$")
            self.ok("tag", "pat-doe", "-example-tag")
            self.assertRegex(self.read("resources/pat-doe.md"), r"(?m)^tags: \[person\]$")
            self.assertEqual(self.b("check").returncode, 0)


class Personal(StoreCase):
    @budget(0.5, "nine PERSONAL.md texts, a `check` of the store each, and one `check --strict`")
    def test_check_judges_personal_md(self):
        # (behaviour, its text or None for a deleted file, exit code, a fragment
        # of stderr or None for no mention of PERSONAL.md)
        self.put("areas/example-area.md", fm("example-area", "area"))
        rows = [
            ("the stub is clean", "<stub>", 0, None),
            ("missing is a warning", None, 0, "warning: PERSONAL.md: missing"),
            ("larger than 8 KiB is a warning", "x" * 8192 + "\n", 0,
             "warning: PERSONAL.md: 8193 bytes (> 8192)"),
            ("8 KiB is not", "x" * 8191 + "\n", 0, None),
            ("its size is in bytes", "é" * 4100, 0, "8200 bytes"),
            ("frontmatter is an error", "---\ntitle: x\n---\n\nbody\n", 1,
             "error: PERSONAL.md: has YAML frontmatter"),
            ("a good link is fine", "Read [[example-area]] first.\n", 0, None),
            ("a broken link is an error", "Read [[example-aria]] first.\n", 1,
             "PERSONAL.md: broken link [[example-aria]]"),
            ("links inside comments and code do not count",
             "<!-- [[nowhere]] -->\n\n`[[nowhere-either]]`\n", 0, None),
        ]
        path = self.store / "PERSONAL.md"
        for name, text, code, needle in rows:
            with self.subTest(name):
                if text is None:
                    path.unlink()
                elif text != "<stub>":
                    path.write_text(text, encoding="utf-8")
                r = self.b("check")
                err = quiet(r.stderr)
                self.assertEqual(r.returncode, code, err)
                if needle is None:
                    self.assertNotIn("PERSONAL.md", err)
                else:
                    self.assertIn(needle, err)
                if text is None:
                    self.assertEqual(self.b("check", "--strict").returncode, 1)

    def test_a_failed_staged_read_is_an_error_not_missing(self):
        b = load_brain()
        failed = b.RunResult("unavailable", "", "git exited 128", 128, "fatal: index broken\n")
        with mock.patch.object(b, "_git_store", return_value=failed):
            with self.assertRaises(b.StagedTreeError):
                b._personal_findings("index", [])
            with mock.patch.object(b, "_pages_at", return_value=[]):
                with self.assertRaises(b.StagedTreeError):
                    b._lint_sources("index")

    def test_mv_rewrites_links_in_personal_md(self):
        self.put("areas/example-area.md", fm("example-area", "area"))
        (self.store / "PERSONAL.md").write_text("Read [[example-area]].\n", encoding="utf-8")
        self.ok("mv", "example-area", "areas/example-zone")
        self.assertIn("[[example-zone]]", (self.store / "PERSONAL.md").read_text(encoding="utf-8"))


class UntouchedWithoutConfig(StoreCase):
    """A page set that uses none of the v20 fields reads and writes as before."""

    def test_a_v19_page_set_checks_clean(self):
        self.ok("new", "area", "example-area")
        self.ok("new", "goal", "example-goal", "--parent", "example-area")
        self.ok("new", "project", "project-x", "--parent", "example-goal", "--status", "active")
        r = self.b("check", "--strict")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr.count("warning"), 0, r.stderr)


if __name__ == "__main__":
    unittest.main()

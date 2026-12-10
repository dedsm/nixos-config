"""The page-field registry (FIELDS): typed validation, shape rules, the writers
(`new`, `set`, `unset`, `tag`, `normalize`, `mv`), unknown and near-miss keys,
unreadable frontmatter lines, ancestors and parent cycles, and PERSONAL.md.
Fast tier: a store directory without git."""

from __future__ import annotations

import os
import shutil
import unittest
from pathlib import Path
from unittest import mock

from fixture import TEMPLATES, SandboxCase, budget, load_brain, quiet, tclock

DAY = "2026-12-09"


def fm(title="T", kind="project", status="active", extra="", tags=None):
    lines = [f"title: {title}", f"kind: {kind}", f"status: {status}", "owner: me",
             "created: 2026-12-01", "updated: 2026-12-01"]
    if status == "active":
        lines.append("started: 2026-12-01")
    if tags:
        lines.append(f"tags: [{', '.join(tags)}]")
    return "---\n" + "\n".join(lines) + "\n" + extra + "---\n\n# " + title + "\n"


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
        self.ok("new", "resource", slug, "--person")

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

    def test_names_unique_and_order_derived(self):
        names = [f.name for f in self.b.FIELDS]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(self.b.FIELD_ORDER, names)

    def test_the_v8_order_is_unchanged_for_existing_pages(self):
        core = [f for f in self.b.FIELD_ORDER if self.b.FIELDS_BY_NAME[f].core]
        self.assertEqual(core, [
            "title", "kind", "status", "attention", "progress", "next", "owner",
            "created", "updated", "verified", "started", "finished", "due",
            "summary", "parent", "source", "sha256", "repos", "tags", "links"])

    def test_the_v20_fields(self):
        self.assertEqual(sorted(f.name for f in self.b.SHAPE_FIELDS), sorted([
            "lead_days", "horizon", "quiet_days", "owed_alert_days", "with", "cadence",
            "grace_days", "subject", "dstask_tag", "review_cycle", "review_anchor"]))

    def test_shape_tags_are_known(self):
        for tag in ("series", "perf-review", "evidence"):
            self.assertIn(tag, self.b.SHAPE_TAGS)

    def test_every_settable_field_is_in_the_registry(self):
        self.assertEqual(self.b.SETTABLE, {f.name for f in self.b.FIELDS if f.settable})
        self.assertIn("with", self.b.SETTABLE)
        self.assertIn("started", self.b.SETTABLE)
        self.assertNotIn("created", self.b.SETTABLE)


class Values(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = load_brain()

    def bad(self, name, v):
        return self.b._bad_value(self.b.FIELDS_BY_NAME[name], v)

    def test_ints(self):
        for name, lo, hi in (("quiet_days", 0, 365), ("lead_days", 0, 180),
                             ("owed_alert_days", 0, 90), ("grace_days", 0, 30)):
            self.assertIsNone(self.bad(name, str(lo)), name)
            self.assertIsNone(self.bad(name, str(hi)), name)
            self.assertIn("is not an integer", self.bad(name, str(hi + 1)), name)
            self.assertIn("is not an integer", self.bad(name, "-1"), name)
            self.assertIn("is not an integer", self.bad(name, "x"), name)
            self.assertIn("is not an integer", self.bad(name, "1.5"), name)
            self.assertIn("single value", self.bad(name, ["1"]), name)

    def test_enum_pattern_date_ref(self):
        self.assertIsNone(self.bad("horizon", "half"))
        self.assertIn("is not one of", self.bad("horizon", "decade"))
        self.assertIsNone(self.bad("cadence", "2w"))
        self.assertIn("does not match", self.bad("cadence", "w2"))
        self.assertIn("does not match", self.bad("cadence", "1 w"))
        self.assertIsNone(self.bad("review_anchor", "2026-02-28"))
        self.assertIn("ISO", self.bad("review_anchor", "2026-02-30"))
        self.assertIsNone(self.bad("subject", "me"))
        self.assertIsNone(self.bad("subject", "[[pat-doe]]"))
        self.assertIn("neither `me` nor", self.bad("subject", "pat-doe"))
        self.assertIsNone(self.bad("dstask_tag", "leads.team_1"))
        self.assertIn("does not match", self.bad("dstask_tag", "two words"))

    def test_with_is_a_list_of_links(self):
        self.assertIsNone(self.bad("with", ["[[pat-doe]]", "[[sam-roe]]"]))
        self.assertIn("must be a list", self.bad("with", "[[pat-doe]]"))
        self.assertIn("is not a [[wikilink]]", self.bad("with", ["pat-doe"]))


class Validate(StoreCase):
    def errs(self, rel, **kw):
        return self.validate(rel, **kw)[0]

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
            # Neutral-shaped stems: series and perf-review pages are sensitive (D7).
            rel = f"{'resources' if kind == 'resource' else kind + 's'}/n-0000b{i}.md"
            with_ = 'with:\n  - "[[pat-doe]]"\n' if tags == ["series"] else ""
            with_ += "due: 2027-01-08\n" if tags == ["perf-review"] else ""
            self.put(rel, fm(kind=kind, tags=tags, extra=with_ + line + "\n"))
            self.assertEqual(self.errs(rel), [], line)

    def test_each_field_on_the_wrong_shape_is_refused(self):
        cases = {
            "quiet_days: 5": ("resource", None, "project, initiative or area"),
            "horizon: half": ("project", None, "goal"),
            "owed_alert_days: 2": ("project", None, "person"),
            "dstask_tag: leads": ("project", None, "person or series"),
            "review_cycle: 6m": ("resource", ["series"], "person"),
            "cadence: 1w": ("resource", ["person"], "series"),
            "grace_days: 2": ("project", None, "series"),
            "subject: me": ("resource", ["person"], "perf-review or evidence"),
        }
        for i, (line, (kind, tags, where)) in enumerate(cases.items()):
            rel = f"{'resources' if kind == 'resource' else kind + 's'}/n-0000c{i}.md"
            self.put(rel, fm(kind=kind, tags=tags, extra=line + "\n"))
            name = line.split(":")[0]
            self.assertIn(f"{rel}: '{name}' is allowed only on {where} pages",
                          self.errs(rel), line)

    def test_with_only_on_a_series(self):
        self.put("projects/w1.md", fm(extra='with:\n  - "[[pat-doe]]"\n'))
        self.assertIn("projects/w1.md: 'with' is allowed only on series pages",
                      self.errs("projects/w1.md"))

    def test_a_series_needs_with(self):
        self.put("resources/n-0000a1.md", fm(kind="resource", tags=["series"]))
        e = self.errs("resources/n-0000a1.md")
        self.assertEqual(len(e), 1)
        self.assertIn("series without 'with'", e[0])
        self.put("resources/n-0000a1.md", fm(kind="resource", tags=["series"], extra="with: []\n"))
        self.assertTrue(any("series without 'with'" in e for e in self.errs("resources/n-0000a1.md")))
        self.put("resources/n-0000a1.md", fm(kind="resource", tags=["series"],
                                             extra='with:\n  - "[[pat-doe]]"\n'))
        self.assertEqual(self.errs("resources/n-0000a1.md"), [])

    def test_incomplete_ok_lets_tag_write_a_series_without_with(self):
        self.put("resources/n-0000a1.md", fm(kind="resource", tags=["series"]))
        self.assertEqual(self.validate("resources/n-0000a1.md", incomplete_ok=True)[0], [])

    def test_malformed_values_are_errors_with_the_page_named(self):
        self.put("projects/m.md", fm(extra="quiet_days: soon\nlead_days: 999\n"))
        e = self.errs("projects/m.md")
        self.assertIn("projects/m.md: quiet_days 'soon' is not an integer 0–365", e)
        self.assertIn("projects/m.md: lead_days '999' is not an integer 0–180", e)

    def test_a_bare_with_item_is_refused(self):
        self.put("resources/n-0000a1.md", fm(kind="resource", tags=["series"],
                                             extra="with:\n  - pat-doe\n"))
        self.assertTrue(any("is not a [[wikilink]]" in e for e in self.errs("resources/n-0000a1.md")))


class UnknownKeys(StoreCase):
    def test_an_unknown_key_is_a_warning(self):
        self.put("projects/u.md", fm(extra="mood: fine\n"))
        errs, warns = self.validate("projects/u.md")
        self.assertEqual(errs, [])
        self.assertEqual(len(warns), 1)
        self.assertIn("unknown key 'mood'", warns[0])
        self.assertIn("extra_fields", warns[0])

    def test_extra_fields_are_known(self):
        self.put("projects/u.md", fm(extra="mood: fine\n"))
        self.assertEqual(self.validate("projects/u.md", extra=frozenset({"mood"})), ([], []))

    def test_a_staged_added_unknown_key_is_an_error(self):
        p = self.put("projects/u.md", fm(extra="mood: fine\n"))
        line = self.module().parse_page(p).key_lines["mood"]
        errs, warns = self.validate("projects/u.md", added={line})
        self.assertEqual(warns, [])
        self.assertIn("unknown key 'mood'", errs[0])
        errs, warns = self.validate("projects/u.md", added={1})        # an old line
        self.assertEqual((errs, len(warns)), ([], 1))

    def test_near_misses_are_errors_whatever_the_mode(self):
        cases = {"quiet-days": "quiet_days", "lead-days": "lead_days", "quiet_day": "quiet_days",
                 "titel": "title", "link": "links", "tag": "tags", "updatd": "updated",
                 "review-cycle": "review_cycle", "owed-alert-days": "owed_alert_days",
                 "dstask-tag": "dstask_tag", "grace-days": "grace_days"}
        for i, (key, want) in enumerate(cases.items()):
            rel = f"projects/n{i}.md"
            self.put(rel, fm(extra=f"{key}: 5\n"))
            errs, warns = self.validate(rel)
            self.assertEqual(warns, [], key)
            self.assertEqual(len(errs), 1, key)
            self.assertIn(f"did you mean '{want}'", errs[0], key)
            self.assertIn(f"key '{key}'", errs[0], key)

    def test_distant_keys_are_not_near_misses(self):
        b = self.module()
        for key in ("mood", "aliases", "cssclasses", "publish", "team"):
            self.assertIsNone(b._near_miss(key), key)

    def test_a_declared_extra_field_is_never_a_near_miss(self):
        self.put("projects/n.md", fm(extra="tag: x\n"))
        self.assertEqual(self.validate("projects/n.md", extra=frozenset({"tag"})), ([], []))

    def test_hyphenated_keys_are_read_so_they_can_be_flagged(self):
        b = self.module()
        self.put("projects/n.md", fm(extra="quiet-days: 5\n"))
        page = b.parse_page(self.store / "projects/n.md")
        self.assertEqual(page.fields["quiet-days"], "5")
        self.assertIn("quiet-days", page.order)


class Rejects(StoreCase):
    def test_lines_nothing_could_read(self):
        b = self.module()
        text = ("---\ntitle: T\nkind: project\nstatus: active\ntags: [a,\n  b]\n"
                "stray line without a colon\n  - orphan item\nowner: me\n---\n\nbody\n")
        self.assertEqual(b._frontmatter_rejects(text),
                         [(6, "  b]"), (7, "stray line without a colon"), (8, "  - orphan item")])

    def test_readable_lines_are_not_rejects(self):
        b = self.module()
        text = ("---\ntitle: T\n# a comment\n\nkind: project\ntags:\n  - a\n  - b\n"
                "links: []\nnext: \"do: it\"\n---\n\n- not frontmatter\n")
        self.assertEqual(b._frontmatter_rejects(text), [])

    def test_no_frontmatter_no_rejects(self):
        self.assertEqual(self.module()._frontmatter_rejects("just a body\nwith lines\n"), [])

    def test_error_on_added_lines_warning_on_existing(self):
        self.put("projects/r.md", fm(extra="stray line\n"))
        page = self.module().parse_page(self.store / "projects/r.md")
        (n, _), = page.rejects
        errs, warns = self.validate("projects/r.md", added={n})
        self.assertEqual(warns, [])
        self.assertIn(f"projects/r.md:{n}: frontmatter line not understood", errs[0])
        errs, warns = self.validate("projects/r.md", added=set())
        self.assertEqual(errs, [])
        self.assertEqual(len(warns), 1)
        errs, warns = self.validate("projects/r.md")                 # not the gate
        self.assertEqual((errs, len(warns)), ([], 1))

    def test_check_reports_them_as_warnings_and_strict_fails(self):
        self.put("projects/r.md", fm(extra="stray line\n"))
        r = self.b("check")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("frontmatter line not understood", r.stderr)
        self.assertEqual(self.b("check", "--strict").returncode, 1)


class Ancestors(StoreCase):
    def pages(self):
        b = self.module()
        with mock.patch.dict(os.environ, self.env):
            return b, [pg for pg in b._pages_at("worktree") if pg.has_fm]

    def chain(self, slug):
        with mock.patch.dict(os.environ, self.env):
            b, pages = self.pages()
            idx = b._RefIndex(pages)
            page = next(pg for pg in pages if pg.slug == slug)
            return [b.rel(a.path) for a in b._ancestors(page, idx)]

    def test_walks_up_nearest_first(self):
        self.put("areas/example-area.md", fm(kind="area"))
        self.put("goals/example-goal.md", fm(kind="goal", extra='parent: "[[example-area]]"\n'))
        self.put("projects/project-x.md", fm(extra='parent: "[[example-goal]]"\n'))
        self.assertEqual(self.chain("project-x"),
                         ["goals/example-goal.md", "areas/example-area.md"])

    def test_bare_and_path_parents_both_resolve(self):
        self.put("areas/a.md", fm(kind="area"))
        self.put("projects/p.md", fm(extra="parent: areas/a\n"))
        self.put("projects/q.md", fm(extra='parent: "[[areas/a]]"\n'))
        self.assertEqual(self.chain("p"), ["areas/a.md"])
        self.assertEqual(self.chain("q"), ["areas/a.md"])

    def test_cycles_terminate(self):
        self.put("areas/c1.md", fm(kind="area", extra='parent: "[[c2]]"\n'))
        self.put("areas/c2.md", fm(kind="area", extra='parent: "[[c1]]"\n'))
        self.put("projects/p.md", fm(extra='parent: "[[c1]]"\n'))
        self.assertEqual(self.chain("c1"), ["areas/c2.md"])
        self.assertEqual(self.chain("p"), ["areas/c1.md", "areas/c2.md"])

    def test_a_self_parent_has_no_ancestors(self):
        self.put("areas/me.md", fm(kind="area", extra='parent: "[[me]]"\n'))
        self.assertEqual(self.chain("me"), [])

    def test_duplicate_stems_stop_the_walk_unless_a_path_is_given(self):
        self.put("areas/dup.md", fm(kind="area"))
        self.put("projects/dup.md", fm())
        self.put("projects/bare.md", fm(extra='parent: "[[dup]]"\n'))
        self.put("projects/pathed.md", fm(extra='parent: "[[areas/dup]]"\n'))
        self.assertEqual(self.chain("bare"), [])
        self.assertEqual(self.chain("pathed"), ["areas/dup.md"])

    def test_a_missing_parent_ends_the_walk(self):
        self.put("projects/p.md", fm(extra='parent: "[[nowhere]]"\n'))
        self.assertEqual(self.chain("p"), [])

    def test_cycles_are_found_once_each(self):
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

    def test_check_reports_a_cycle(self):
        self.put("areas/c1.md", fm(kind="area", extra='parent: "[[c2]]"\n'))
        self.put("areas/c2.md", fm(kind="area", extra='parent: "[[c1]]"\n'))
        r = self.b("check")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(quiet(r.stderr).count("parent cycle"), 1)
        self.assertEqual(self.b("check", "areas/c1.md").returncode, 0)   # explicit paths: no store pass


class Writers(StoreCase):
    def series(self, slug="n-0000a1", with_="pat-doe"):
        self.person(with_)
        self.ok("new", "resource", slug)
        self.ok("tag", slug, "+series")
        self.ok("set", slug, "with", with_)

    @budget(0.4, "seven fields, each set, normalized, checked and unset: 31 in-process CLI runs")
    def test_set_and_unset_round_trip_every_plain_field(self):
        self.ok("new", "project", "p1", "--status", "active")
        self.ok("new", "goal", "g1")
        self.ok("new", "resource", "pat-doe", "--person")
        cases = [("p1", "quiet_days", "5"), ("p1", "lead_days", "7"), ("g1", "horizon", "year"),
                 ("pat-doe", "owed_alert_days", "0"), ("pat-doe", "dstask_tag", "leads"),
                 ("pat-doe", "review_cycle", "6m"), ("pat-doe", "review_anchor", "2026-01-05")]
        for page, field, value in cases:
            self.ok("set", page, field, value)
            self.assertRegex(self.read(self.rel_of(page)), rf"(?m)^{field}: {value}$")
            before = self.read(self.rel_of(page))
            self.ok("normalize")
            self.assertEqual(self.read(self.rel_of(page)), before, field)   # stable
            self.assertEqual(self.b("check").returncode, 0, field)
            self.ok("unset", page, field)
            self.assertNotIn(f"{field}:", self.read(self.rel_of(page)))

    def rel_of(self, slug):
        for p in self.store.rglob(f"{slug}.md"):
            return str(p.relative_to(self.store))
        raise AssertionError(slug)

    def test_set_refuses_what_validation_refuses(self):
        self.ok("new", "project", "p1")
        self.ok("new", "goal", "g1")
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
            before = self.read(self.rel_of(page))
            r = self.b("set", page, field, value)
            self.assertEqual(r.returncode, 1, (field, value))
            self.assertIn(why, r.stderr, (field, value))
            self.assertEqual(self.read(self.rel_of(page)), before, "a refused write changed the page")

    def test_set_prints_what_it_wrote(self):
        self.ok("new", "project", "p1")
        self.assertIn("projects/p1.md: quiet_days = 5", self.ok("set", "p1", "quiet_days", "5").stdout)

    def test_a_series_round_trips_through_every_verb(self):
        self.series()
        text = self.read("resources/n-0000a1.md")
        self.assertIn('with:\n  - "[[pat-doe]]"\n', text)
        self.ok("set", "n-0000a1", "cadence", "1w")
        self.ok("set", "n-0000a1", "grace_days", "2")
        self.ok("set", "n-0000a1", "dstask_tag", "leads")
        self.assertEqual(self.b("check").returncode, 0)
        before = self.read("resources/n-0000a1.md")
        self.ok("normalize")
        self.assertEqual(self.read("resources/n-0000a1.md"), before)
        self.assertEqual(self.b("links").returncode, 0)

    def test_with_is_a_comma_list_and_replaced_not_appended(self):
        self.series()
        self.person("sam-roe")
        self.ok("set", "n-0000a1", "with", "pat-doe, sam-roe")
        self.assertIn('  - "[[pat-doe]]"\n  - "[[sam-roe]]"\n', self.read("resources/n-0000a1.md"))
        self.ok("set", "n-0000a1", "with", "[[sam-roe]]")
        text = self.read("resources/n-0000a1.md")
        self.assertIn('  - "[[sam-roe]]"\n', text)
        self.assertNotIn("pat-doe", text)

    def test_with_must_resolve_to_person_pages(self):
        self.series()
        r = self.b("set", "n-0000a1", "with", "pat-dooe")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(quiet(r.stderr).count("broken link [[pat-dooe]]"), 1)
        self.ok("new", "resource", "not-a-person")
        r = self.b("set", "n-0000a1", "with", "not-a-person")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not a person page", r.stderr)
        self.assertIn('"[[pat-doe]]"', self.read("resources/n-0000a1.md"))

    def test_subject_takes_me_or_a_person(self):
        self.ok("new", "resource", "n-0000d1", "--due", "2027-01-08")
        self.ok("tag", "n-0000d1", "+perf-review")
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
        self.series()
        r = self.ok("links", "--to", "pat-doe")
        self.assertIn("n-0000a1", r.stdout)
        self.ok("mv", "pat-doe", "resources/pat-roe")
        self.assertIn('"[[pat-roe]]"', self.read("resources/n-0000a1.md"))
        self.assertNotIn("pat-doe", self.read("resources/n-0000a1.md"))
        self.assertEqual(self.b("check").returncode, 0)

    def test_a_deleted_person_breaks_the_series_in_check(self):
        self.series()
        (self.store / "resources" / "pat-doe.md").unlink()
        r = self.b("check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("broken link [[pat-doe]]", r.stderr)

    def test_with_naming_a_non_person_is_a_check_error(self):
        self.series()
        self.ok("new", "resource", "x-page")
        text = self.read("resources/n-0000a1.md").replace("[[pat-doe]]", "[[x-page]]")
        self.put("resources/n-0000a1.md", text)
        r = self.b("check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("'with' names [[x-page]], which is not a person page", r.stderr)

    def test_unset_refuses_to_leave_a_series_without_with(self):
        self.series()
        r = self.b("unset", "n-0000a1", "with")
        self.assertEqual(r.returncode, 1)
        self.assertIn("series without 'with'", r.stderr)
        self.assertIn("with:", self.read("resources/n-0000a1.md"))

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
        self.ok("new", "area", "c1")
        self.ok("new", "area", "c2", "--parent", "c1")
        r = self.b("set", "c1", "parent", "c2")
        self.assertEqual(r.returncode, 1)
        self.assertIn("parent cycle: c1 → c2 → c1", r.stderr)
        self.assertNotIn("parent", self.read("areas/c1.md"))
        r = self.b("set", "c1", "parent", "c1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("parent cycle", r.stderr)
        self.ok("set", "c1", "parent", "example-area-that-does-not-exist-yet")   # links are the gate's


class TagVerb(StoreCase):
    def test_add_remove_sorted_and_unique(self):
        self.ok("new", "resource", "r1", "--tags", "zeta")
        self.assertIn("tags = [alpha, zeta]", self.ok("tag", "r1", "+alpha", "+zeta").stdout)
        self.assertIn("tags = [alpha, beta]", self.ok("tag", "r1", "+beta", "-zeta").stdout)
        self.assertIn("tags: [alpha, beta]", self.read("resources/r1.md"))

    def test_nothing_to_do_is_not_a_write(self):
        self.ok("new", "resource", "r1", "--tags", "a")
        before = self.read("resources/r1.md")
        self.assertIn("unchanged", self.ok("tag", "r1", "+a", "-missing").stdout)
        self.assertEqual(self.read("resources/r1.md"), before)

    def test_removing_the_last_tag_drops_the_field(self):
        self.ok("new", "resource", "r1", "--tags", "a")
        self.ok("tag", "r1", "-a")
        self.assertNotIn("tags:", self.read("resources/r1.md"))

    def test_bad_arguments(self):
        self.ok("new", "resource", "r1")
        for args, why in ((("Bad",), "write +tag"), (("+Bad",), "is not a tag"),
                          (("+two words",), "is not a tag"), (("+",), "write +tag"),
                          ((), "name the changes")):
            r = self.b("tag", "r1", *args)
            self.assertEqual(r.returncode, 1, args)
            self.assertIn(why, r.stderr, args)
        self.assertNotIn("tags:", self.read("resources/r1.md"))

    def test_a_series_can_be_tagged_before_it_has_with(self):
        self.ok("new", "resource", "n-0000a1")
        self.ok("tag", "n-0000a1", "+series")
        self.assertIn("series", self.read("resources/n-0000a1.md"))
        r = self.b("check")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(quiet(r.stderr).count("series without 'with'"), 1)

    def test_removing_a_shape_tag_with_its_fields_still_on_is_refused(self):
        self.ok("new", "resource", "pat-doe", "--person")
        self.ok("set", "pat-doe", "owed_alert_days", "2")
        r = self.b("tag", "pat-doe", "-person")
        self.assertEqual(r.returncode, 1)
        self.assertIn("'owed_alert_days' is allowed only on person pages", r.stderr)
        self.assertIn("person", self.read("resources/pat-doe.md"))

    def test_a_leading_dash_is_a_removal_not_an_option(self):
        self.ok("new", "resource", "r1", "--tags", "a,b")
        self.ok("tag", "r1", "-a", "-b")
        self.assertNotIn("tags:", self.read("resources/r1.md"))


class TagKeepsReferences(StoreCase):
    def series(self):
        self.person()
        self.ok("new", "resource", "n-0000a1")
        self.ok("tag", "n-0000a1", "+series")
        self.ok("set", "n-0000a1", "with", "pat-doe")

    def test_removing_person_from_a_named_page_is_refused(self):
        self.series()
        before = self.read("resources/pat-doe.md")
        r = self.b("tag", "pat-doe", "-person")
        self.assertEqual(r.returncode, 1)
        self.assertIn("'with' names [[pat-doe]], which is not a person page", r.stderr)
        self.assertEqual(self.read("resources/pat-doe.md"), before)
        self.assertEqual(self.b("check").returncode, 0)

    def test_removing_person_from_an_unnamed_page_is_fine(self):
        self.person("sam-roe")
        self.ok("tag", "sam-roe", "-person")
        self.assertNotIn("person", self.read("resources/sam-roe.md"))

    def test_other_tag_changes_on_a_named_person_are_fine(self):
        self.series()
        self.ok("tag", "pat-doe", "+example-tag")
        self.assertRegex(self.read("resources/pat-doe.md"),
                         r"(?m)^tags: \[example-tag, person\]$")
        self.ok("tag", "pat-doe", "-example-tag")
        self.assertRegex(self.read("resources/pat-doe.md"), r"(?m)^tags: \[person\]$")
        self.assertEqual(self.b("check").returncode, 0)


class Personal(StoreCase):
    def check(self, *args):
        r = self.b("check", *args)
        return r.returncode, quiet(r.stderr)

    def test_the_stub_is_clean(self):
        self.assertEqual(self.check(), (0, self.check()[1]))
        self.assertNotIn("PERSONAL.md", self.check()[1])

    def test_missing_is_a_warning(self):
        (self.store / "PERSONAL.md").unlink()
        code, err = self.check()
        self.assertEqual(code, 0)
        self.assertIn("warning: PERSONAL.md: missing", err)
        self.assertEqual(self.check("--strict")[0], 1)

    def test_larger_than_8_kib_is_a_warning(self):
        (self.store / "PERSONAL.md").write_text("x" * 8192 + "\n", encoding="utf-8")
        code, err = self.check()
        self.assertEqual(code, 0)
        self.assertIn("warning: PERSONAL.md: 8193 bytes (> 8192)", err)
        (self.store / "PERSONAL.md").write_text("x" * 8191 + "\n", encoding="utf-8")
        self.assertNotIn("PERSONAL.md", self.check()[1])

    def test_size_is_in_bytes(self):
        (self.store / "PERSONAL.md").write_text("é" * 4100, encoding="utf-8")
        self.assertIn("8200 bytes", self.check()[1])

    def test_frontmatter_is_an_error(self):
        (self.store / "PERSONAL.md").write_text("---\ntitle: x\n---\n\nbody\n", encoding="utf-8")
        code, err = self.check()
        self.assertEqual(code, 1)
        self.assertIn("error: PERSONAL.md: has YAML frontmatter", err)

    def test_a_broken_link_is_an_error_and_a_good_one_is_not(self):
        self.ok_page = self.b("new", "area", "example-area")
        (self.store / "PERSONAL.md").write_text("Read [[example-area]] first.\n", encoding="utf-8")
        self.assertEqual(self.check()[0], 0)
        (self.store / "PERSONAL.md").write_text("Read [[example-aria]] first.\n", encoding="utf-8")
        code, err = self.check()
        self.assertEqual(code, 1)
        self.assertIn("PERSONAL.md: broken link [[example-aria]]", err)

    def test_links_inside_comments_and_code_do_not_count(self):
        (self.store / "PERSONAL.md").write_text(
            "<!-- [[nowhere]] -->\n\n`[[nowhere-either]]`\n", encoding="utf-8")
        self.assertEqual(self.check()[0], 0)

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
        self.ok("new", "area", "example-area")
        (self.store / "PERSONAL.md").write_text("Read [[example-area]].\n", encoding="utf-8")
        self.ok("mv", "example-area", "areas/example-zone")
        self.assertIn("[[example-zone]]", (self.store / "PERSONAL.md").read_text(encoding="utf-8"))

    def ok(self, *a):
        return StoreCase.ok(self, *a)


class UntouchedWithoutConfig(StoreCase):
    """A page set that uses none of the v20 fields reads and writes as before."""

    def test_a_v19_page_set_checks_clean(self):
        self.ok("new", "area", "example-area")
        self.ok("new", "goal", "example-goal", "--parent", "example-area")
        self.ok("new", "project", "project-x", "--parent", "example-goal", "--status", "active")
        r = self.b("check", "--strict")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.b("check", "--strict").stderr.count("warning"), 0, r.stderr)


if __name__ == "__main__":
    unittest.main()

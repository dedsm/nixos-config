"""Fast tier: store modules (design v21 §5.1, §5.2): `modules/<name>.toml`
validation with each error's message and line, the items a module selects (their
order per `sort`, a calendar's cells and navigation across a year end and a leap
February, a board's groups, a table's wording), each of the four example modules
against the `full` seed profile, `capture --module` and the `mv` rewrite. The
four examples' documents and the list are goldens (`modules.json`,
`module-<name>.json`), and the locked and absent stores, determinism and the
internal error are tested with the other contracts, in test_fast_contracts."""

from __future__ import annotations

import json
import os
import re
import unittest
from unittest import mock

from fixture import TEMPLATES, load_brain
from test_fast_placeholders import _manual
from workload import WorkloadCase, fm

EXAMPLES = TEMPLATES / "examples" / "modules"
EXAMPLE_NAMES = ("decisions", "home-maintenance", "project-board", "reading-list")
BAD = "modules/bad.toml"


def spec(view="list", pages='{ tag = "book" }', fields="", rest=""):
    """A module file's text: the schema, a view, its source and the rest."""
    return (f'schema = 1\nview = "{view}"\n{rest}\n[source]\npages = {pages}\n'
            + (f"\n[fields]\n{fields}" if fields else ""))


class ModuleCase(WorkloadCase):
    def setUp(self):
        super().setUp()
        self.seed("full")

    def mod(self, name, text):
        self.put(f"modules/{name}.toml", text)

    def examples(self, *names):
        for name in names or EXAMPLE_NAMES:
            self.mod(name, (EXAMPLES / f"{name}.toml").read_text(encoding="utf-8"))

    def doc(self, *argv, extra=None, setup=None):
        code, out, err = self.inproc("module", *argv, "--json", extra=extra, setup=setup)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def parse_many(self, texts, name="bad", extra=frozenset()):
        """[(spec, errors)] of each text as a module file, against this store's pages
        (`extra`: the store's `schema.extra_fields`)."""
        with mock.patch.dict(os.environ, {**self.sb.env, **self.env}, clear=True):
            b = load_brain()
            index = b._RefIndex([p for p in b._pages_at("worktree") if p.has_fm])
            return [b._module_parse(name, t, index, extra) for t in texts]

    def parse(self, text, name="bad", extra=frozenset()):
        return self.parse_many([text], name, extra)[0]

    def errors(self, text, name="bad"):
        got, errs = self.parse(text, name)
        self.assertIsNone(got, text)
        return errs

    def locked(self, b):
        b._crypt_state = lambda hooks=True: b.CryptState(
            "locked", "no key on this checkout", "brain encrypt --unlock (needs your GPG key)")

    def plain(self, b):
        b._crypt_state = lambda hooks=True: b.CryptState(
            "plain", "never encrypted", "brain encrypt: move the store")


class Validation(ModuleCase):
    def test_a_valid_module_has_no_errors_and_a_normalised_spec(self):
        cases = (
            ("a board: the defaults filled in",
             spec("board", '{ kind = "project", status = ["active"] }', 'group = "status"\n'),
             frozenset(), {"view": "board", "pages": {"kind": "project", "status": ["active"]},
                           "group": "status", "sort": "title", "title": "Bad"}),
            ("a template link and an under that resolve",
             spec(pages='{ under = "example-area", kind = "project" }')
             + '\n[capture]\ntemplate = "{text} (re: [[project-x]])"\n',
             frozenset(), {"template": "{text} (re: [[project-x]])"}),
            ("a column is any page field, a store extra field or a derived column",
             spec("table", fields='columns = ["title", "parent", "horizon", "author", '
                                  '"stem", "activity"]\n'),
             frozenset({"author"}),
             {"columns": ["title", "parent", "horizon", "author", "stem", "activity"]}),
        )
        for what, text, extra, want in cases:
            with self.subTest(what):
                got, errs = self.parse(text, extra=extra)
                self.assertEqual(errs, [])
                self.assertEqual({k: got[k] for k in want}, want)

    def test_every_error_has_its_message_and_line(self):
        # (the file's text, its name) -> the error it starts with; a pattern means the
        # error must match it and be the file's only one
        cases = {
            "colour = \"red\"\n" + spec():
                f"{BAD}:1: colour: unknown key",
            "tilte = \"x\"\n" + spec():
                f"{BAD}:1: tilte: unknown key — did you mean 'title'?",
            spec().replace("schema = 1\n", ""):
                f"{BAD}:1: schema: required — start the file with `schema = 1`",
            spec().replace("schema = 1", "schema = 2"):
                f"{BAD}:1: schema: 2 is not a schema this brain reads (schema = 1)",
            spec("pie"):
                f'{BAD}:2: view: "pie" is not a view type (calendar, table, list, board)',
            "schema = 1\nview = \"list\"\n":
                f"{BAD}:1: source.pages: required",
            spec(pages='{ under = "no-such-page" }'):
                f'{BAD}:5: source.pages.under: "no-such-page" is not a page',
            spec(pages='{ colour = "red" }'):
                f"{BAD}:5: source.pages.colour: unknown filter (kind, tag, status, attention, "
                f"under)",
            spec(pages='{ kind = "task" }'):
                f'{BAD}:5: source.pages.kind: "task" is not a kind',
            spec(pages='{ status = ["done", "gone"] }'):
                f'{BAD}:5: source.pages.status: "gone" is not a status',
            spec(pages='{ status = "active" }'):
                f"{BAD}:5: source.pages.status: expected a non-empty array of statuses",
            spec(pages='{ attention = "high" }'):
                f'{BAD}:5: source.pages.attention: "high" is not one of focus, tracking, none',
            spec(fields='date = "when"\n'):
                f'{BAD}:8: fields.date: "when" is not one of filename, due, created, started, '
                f"finished",
            spec(fields='colour = "red"\n'):
                f"{BAD}:8: fields.colour: unknown key",
            spec(fields='sort = "date"\n'):
                f'{BAD}:8: fields.sort: "date" sorts by fields.date, which is not set',
            spec("calendar", fields='title = "title"\n'):
                f"{BAD}:7: fields.date: a calendar needs a date field",
            spec("table"):
                f"{BAD}:2: fields.columns: a table needs columns",
            spec("table", fields='columns = ["title", "mood"]\n'):
                f'{BAD}:8: fields.columns: "mood" is not a column: use a page field, an entry '
                f"of schema.extra_fields in brain.toml, or stem or activity",
            'schema = true\nview = "table"\nsource = { pages = { kind = "project" } }\n'
            'fields = { columns = ["title", "title"] }\n':
                f"{BAD}:4: fields.columns: a column is listed twice",
            'schema = 1\nview = "table"\nsource = { pages = { kind = "task" } }\n'
            'fields = { sort = "date" }\n':
                f'{BAD}:3: source.pages.kind: "task" is not a kind',
            spec("table", fields='columns = ["title", "title"]\n'):
                f"{BAD}:8: fields.columns: a column is listed twice",
            spec("board", fields='title = "title"\n'):
                f"{BAD}:7: fields.group: a board needs a group field",
            spec(rest="[range]\nbefore_days = -1\n"):
                f"{BAD}:4: range.before_days: expected a whole number of days from 0 to 3660",
            spec() + '\n[capture]\ntemplate = "no placeholder"\n':
                f"{BAD}:8: capture.template: must contain {{text}}",
            spec() + '\n[capture]\ntemplate = "{text} {other}"\n':
                f"{BAD}:8: capture.template: {{text}} is the only placeholder",
            spec() + '\n[capture]\ntemplate = "{text} (re: [[no-such-page]])"\n':
                f"{BAD}:8: capture.template: [[no-such-page]] is not a page",
            spec() + '\n[capture]\ntemplate = "{text}\\nsecond line"\n':
                f"{BAD}:8: capture.template: must be one line",
            spec() + '\n[capture]\nprefix = "x"\n':
                f"{BAD}:8: capture.prefix: unknown key (only template)",
            # a rejected column list does not also say the table needs columns
            'schema = 1\nview = "table"\nsource = { pages = { tag = "book" } }\n'
            'fields = { columns = ["title", "title"] }\n':
                re.compile(re.escape(f"{BAD}:4: fields.columns: a column is listed twice")),
            # an extra field the store does not declare is not a column
            spec("table", fields='columns = ["title", "parent", "author", "stem"]\n'):
                re.compile(re.escape(f'{BAD}:8: fields.columns: "author" is not a column')),
            # a TOML syntax error names the line and the column
            'schema = 1\nview = list\n': re.compile(r"modules/bad\.toml:2:\d+: "),
        }
        wants = list(cases.values())
        parsed = self.parse_many(list(cases))
        # a name outside the rule (a valid file otherwise)
        wants.append("modules/Bad_Name.toml:1: the file name must be 1 to 40 characters of "
                     "a-z, 0-9 and -")
        parsed.append(self.parse(spec(), name="Bad_Name"))
        for want, (got, errs) in zip(wants, parsed, strict=True):
            with self.subTest(want=getattr(want, "pattern", want)):
                self.assertIsNone(got)
                if isinstance(want, str):
                    self.assertTrue(any(e.startswith(want) for e in errs), (want, errs))
                else:
                    self.assertEqual(len(errs), 1, errs)
                    self.assertRegex(errs[0], want)

    def test_every_error_of_a_file_is_reported_in_line_order(self):
        errs = self.errors('schema = 3\nview = "pie"\n[source]\npages = { tag = 1 }\n')
        lines = [int(e.split(":")[1]) for e in errs]
        self.assertEqual(lines, sorted(lines))
        self.assertGreaterEqual(len(errs), 3)

    def test_check_reports_a_bad_module_with_its_file_and_line_and_passes_a_good_one(self):
        self.examples("reading-list")
        code, _, err = self.inproc("check")
        self.assertEqual(code, 0, err)
        self.mod("bad", 'schema = 1\ntitle = "Bad"\nview = "pie"\n[source]\n'
                        'pages = { kind = "project" }\n')
        code, _, err = self.inproc("check")
        self.assertEqual(code, 1)
        self.assertIn('error: modules/bad.toml:3: view: "pie" is not a view type', err)

    def test_non_module_files_in_the_folder_are_not_read(self):
        self.put("modules/notes.txt", "not toml {{")
        self.put("modules/sub/deep.toml", "also not a module")
        self.assertEqual(self.doc("--list")["modules"], [])
        code, _, err = self.inproc("check")
        self.assertEqual(code, 0, err)


class Items(ModuleCase):
    def books(self, *titles, **fields):
        for i, t in enumerate(titles):
            self.put(f"resources/book-{i}.md", fm(t, "resource", "active", tags=["book"],
                                                  **{k: v[i] for k, v in fields.items()}))

    def titles(self, doc):
        return [i["title"] for i in doc["items"]]

    def test_sort_by_title_ignores_case_and_breaks_ties_by_path(self):
        self.books("banana", "Apple", "cherry", "apple")
        self.mod("lib", spec(fields='sort = "title"\n'))
        got = self.doc("lib")["items"]
        self.assertEqual([(i["title"], i["id"]) for i in got],
                         [("An example book", "resources/example-book.md"),
                          ("Apple", "resources/book-1.md"), ("apple", "resources/book-3.md"),
                          ("banana", "resources/book-0.md"), ("cherry", "resources/book-2.md")])

    def test_sort_by_date_puts_undated_last_and_by_due_uses_due(self):
        self.books("a", "b", "c", due=["2026-12-20", "2026-12-12", "2026-12-12"],
                   created=["2026-12-01", "2026-12-03", "2026-12-02"])
        self.mod("by-date", spec(fields='date = "created"\nsort = "date"\n'))
        self.assertEqual(self.titles(self.doc("by-date")),
                         ["a", "An example book", "c", "b"])
        self.mod("by-due", spec(fields='sort = "due"\n'))
        self.assertEqual(self.titles(self.doc("by-due")),
                         ["b", "c", "a", "An example book"])

    def test_sort_by_path(self):
        self.books("zed", "alpha")
        self.mod("by-path", spec(fields='sort = "path"\n'))
        self.assertEqual([i["id"] for i in self.doc("by-path")["items"]],
                         ["resources/book-0.md", "resources/book-1.md",
                          "resources/example-book.md"])

    def test_the_title_field_picks_title_summary_or_stem(self):
        self.put("resources/book-0.md", fm("Long title", "resource", "active", tags=["book"],
                                           summary="Short"))
        for field, want in (("title", "Long title"), ("summary", "Short"), ("stem", "book-0")):
            with self.subTest(field=field):
                self.mod("lib", spec(fields=f'title = "{field}"\n'))
                got = self.doc("lib")["items"]
                self.assertEqual(next(i["title"] for i in got if i["id"] == "resources/book-0.md"),
                                 want)

    def test_every_filter_narrows_the_pages(self):
        self.put("resources/lit.md", fm("Lit", "resource", "done", tags=["book", "fiction"]))
        self.put("resources/tbr.md", fm("Tbr", "resource", "planned", attention="focus",
                                        tags=["book"]))

        def ids(pages):
            self.mod("m", spec(pages=pages))
            return sorted(i["id"] for i in self.doc("m")["items"])
        self.assertEqual(ids('{ tag = "fiction" }'), ["resources/lit.md"])
        self.assertEqual(ids('{ tag = "book", status = ["done", "planned"] }'),
                         ["resources/lit.md", "resources/tbr.md"])
        self.assertEqual(ids('{ tag = "book", attention = "focus" }'), ["resources/tbr.md"])
        self.assertEqual(ids('{ tag = "book", attention = "none" }'),
                         ["resources/example-book.md", "resources/lit.md"])
        self.assertEqual(ids('{ kind = "project" }'),
                         ["projects/project-x.md", "projects/project-y.md"])
        self.assertEqual(ids('{ under = "example-area" }'),
                         ["goals/example-goal.md", "projects/project-x.md"])
        self.assertEqual(ids('{ under = "example-area", kind = "project" }'),
                         ["projects/project-x.md"])

    def test_a_calendar_places_items_of_the_month_only(self):
        self.mod("cal", spec("calendar", pages='{ kind = "resource" }',
                             fields='date = "due"\n'))
        self.put("resources/later.md", fm("Later", "resource", "active", due="2027-01-04"))
        self.put("resources/undated.md", fm("Undated", "resource", "active"))
        dec = self.doc("cal")
        self.assertEqual([(i["id"], i["date"]) for i in dec["items"]],
                         [("resources/clear-gutters.md", "2026-12-14")])
        jan = self.doc("cal", "--month", "2027-01")
        self.assertEqual([i["id"] for i in jan["items"]],
                         ["resources/later.md", "resources/review-example.md"])

    def test_calendar_cells_start_on_monday_and_mark_today(self):
        self.mod("cal", spec("calendar", fields='date = "due"\n'))
        doc = self.doc("cal")
        cells = doc["cells"]
        self.assertEqual((cells[0]["date"], cells[-1]["date"]), ("2026-11-30", "2027-01-03"))
        self.assertEqual(len(cells), 35)
        self.assertEqual([c["date"] for c in cells if c["today"]], ["2026-12-09"])
        self.assertEqual(sum(c["in_month"] for c in cells), 31)
        self.assertFalse(cells[0]["in_month"])
        self.assertEqual(doc["range"], {"from": "2026-12-01", "to": "2026-12-31",
                                        "month": "2026-12"})

    def test_calendar_navigation_across_a_year_end(self):
        self.mod("cal", spec("calendar", fields='date = "due"\n'))
        nav = {n["key"]: n for n in self.doc("cal")["nav"]}
        self.assertEqual(nav["next"]["argv"], ["module", "cal", "--month", "2027-01", "--json"])
        self.assertEqual((nav["next"]["label"], nav["prev"]["label"]), ("January", "November"))
        self.assertEqual(nav["this"]["argv"], ["module", "cal", "--json"])
        self.assertEqual([nav[k]["mnemonic"] for k in ("prev", "next", "this")], ["[", "]", "."])
        jan = {n["key"]: n for n in self.doc("cal", "--month", "2027-01")["nav"]}
        self.assertEqual(jan["prev"]["argv"][2:4], ["--month", "2026-12"])
        dec = {n["key"]: n for n in self.doc("cal", "--month", "2026-12")["nav"]}
        self.assertEqual(dec["next"]["argv"][2:4], ["--month", "2027-01"])

    def test_a_leap_february_has_29_days(self):
        self.mod("cal", spec("calendar", fields='date = "due"\n'))
        doc = self.doc("cal", "--month", "2028-02")
        self.assertEqual(sum(c["in_month"] for c in doc["cells"]), 29)
        self.assertEqual((doc["cells"][0]["date"], doc["cells"][-1]["date"]),
                         ("2028-01-31", "2028-03-05"))
        self.assertEqual(doc["range"]["to"], "2028-02-29")
        plain = self.doc("cal", "--month", "2027-02")
        self.assertEqual(plain["range"]["to"], "2027-02-28")
        self.assertEqual(len(plain["cells"]), 28)        # a Monday to a Sunday, exactly 4 weeks

    def test_a_month_that_is_not_one_or_not_for_a_calendar_is_refused(self):
        self.mod("cal", spec("calendar", fields='date = "due"\n'))
        self.examples("decisions")
        cases = [(["cal", "--month", m], "is not a month: use YYYY-MM")
                 for m in ("2026-13", "2026-1", "december", "1800-01")]
        cases.append((["decisions", "--month", "2026-12"],
                      "module 'decisions' is a table: --month applies to a calendar"))
        for argv, needle in cases:
            with self.subTest(argv=argv):
                code, out, err = self.inproc("module", *argv, "--json")
                self.assertEqual((code, out), (1, ""))
                self.assertIn(needle, err)

    def test_a_list_with_a_date_keeps_the_window_around_today(self):
        for i, due in enumerate(("2026-11-20", "2026-11-26", "2026-12-12", "2027-02-06",
                                 "2027-02-08")):
            self.put(f"resources/job-{i}.md", fm(f"job {i}", "resource", "active",
                                                 tags=["job"], due=due))
        self.mod("jobs", spec(pages='{ tag = "job" }', fields='date = "due"\n',
                              rest="[range]\nbefore_days = 13\nafter_days = 60\n"))
        doc = self.doc("jobs")
        self.assertEqual(self.titles(doc), ["job 1", "job 2", "job 3"])
        self.assertEqual(doc["range"], {"from": "2026-11-26", "to": "2027-02-07", "month": None})

    def test_the_filename_date_comes_from_the_stem(self):
        self.put("resources/2026-12-12-call.md", fm("Call", "resource", "active", tags=["job"]))
        self.put("resources/2026-02-30-bad.md", fm("Bad", "resource", "active", tags=["job"]))
        self.mod("jobs", spec(pages='{ tag = "job" }', fields='date = "filename"\n',
                              rest="[range]\nbefore_days = 0\nafter_days = 10\n"))
        self.assertEqual(self.titles(self.doc("jobs")), ["Call"])

    def test_board_groups_follow_the_vocabulary_and_hold_the_sorted_items(self):
        self.examples("project-board")
        self.put("projects/project-z.md", fm("Project A", "project", "blocked"))
        doc = self.doc("project-board")
        self.assertEqual([g["key"] for g in doc["groups"]], ["planned", "active", "blocked"])
        self.assertEqual([(i["title"], i["group"]) for i in doc["items"]],
                         [("Project A", "blocked"), ("Project X", "active"),
                          ("Project Y", "planned")])

    def test_a_board_by_attention_groups_the_unset_as_none(self):
        self.mod("focus", spec("board", pages='{ kind = "project" }', fields='group = "attention"\n'))
        doc = self.doc("focus")
        self.assertEqual([g["key"] for g in doc["groups"]], ["focus", "none"])

    def test_a_table_words_its_cells(self):
        self.mod("projects", spec("table", pages='{ kind = "project" }',
                                  fields='columns = ["title", "stem", "status", "due", "next", '
                                         '"tags", "kind"]\nsort = "title"\n'))
        doc = self.doc("projects")
        self.assertEqual(doc["columns"], [{"key": k, "label": k.capitalize()} for k in
                                          ("title", "stem", "status", "due", "next", "tags",
                                           "kind")])
        by = {i["id"]: i["fields"] for i in doc["items"]}
        self.assertEqual(by["projects/project-x.md"],
                         {"title": "Project X", "stem": "project-x", "status": "active",
                          "due": "2026-12-20", "next": "draft the plan", "tags": "",
                          "kind": "project"})
        self.assertEqual(by["projects/project-y.md"]["due"], "")
        self.assertEqual(by["projects/project-y.md"]["next"], "")

    def test_a_table_shows_an_extra_field_and_a_registry_field_in_words(self):
        self.config('[schema]\nextra_fields = ["author", "genres"]\n')
        self.put("resources/book-0.md", fm("Dune", "resource", "active", tags=["book"],
                                           author="Frank Example", genres="[sf, classic]",
                                           parent="[[example-area]]", due="2026-12-20"))
        self.put("resources/book-1.md", fm("Plain", "resource", "active", tags=["book"]))
        self.mod("books", spec("table", fields='columns = ["title", "author", "genres", '
                                               '"parent", "due"]\nsort = "title"\n'))
        code, _, err = self.inproc("check")
        self.assertEqual(code, 0, err)
        by = {i["id"]: i["fields"] for i in self.doc("books")["items"]}
        self.assertEqual(by["resources/book-0.md"],
                         {"title": "Dune", "author": "Frank Example", "genres": "sf, classic",
                          "parent": "Example area", "due": "2026-12-20"})
        self.assertEqual(by["resources/book-1.md"],
                         {"title": "Plain", "author": "", "genres": "", "parent": "", "due": ""})

    def test_the_activity_column_says_when_and_how_long_ago(self):
        self.mod("projects", spec("table", pages='{ kind = "project" }',
                                  fields='columns = ["title", "activity"]\n'))
        code, out, err = self.inproc("module", "projects", "--json", clock_ok=True)
        self.assertEqual(code, 0, err)
        cells = {i["id"]: i["fields"]["activity"] for i in json.loads(out)["items"]}
        self.assertEqual(cells["projects/project-y.md"], "2026-12-01 · 8d ago")

    def test_a_plain_store_computes_the_module_but_offers_no_actions(self):
        self.examples("home-maintenance")
        doc = self.doc("home-maintenance", setup=self.plain)
        self.assertEqual(doc["store"]["state"], "plain")
        self.assertEqual([i["actions"] for i in doc["items"]], [[]])


class Examples(ModuleCase):
    """Each of the four example modules against the `full` profile."""

    def test_the_examples_pass_check_in_the_full_store(self):
        self.examples()
        code, _, err = self.inproc("check")
        self.assertEqual(code, 0, err)

    def test_the_deny_list_scan_covers_the_example_modules(self):
        scanned = set(_manual())
        for name in EXAMPLE_NAMES:
            self.assertIn(EXAMPLES / f"{name}.toml", scanned)



class Documents(ModuleCase):
    def test_list_has_every_module_and_each_invalid_ones_errors(self):
        self.examples("reading-list", "decisions")
        self.mod("broken", 'schema = 1\nview = "pie"\n[source]\npages = {}\n')
        doc = self.doc("--list")
        self.assertEqual([(m["name"], m["view"], m["title"]) for m in doc["modules"]],
                         [("broken", None, None), ("decisions", "table", "Decisions"),
                          ("reading-list", "list", "Reading list")])
        err = doc["modules"][0]["errors"][0]
        self.assertEqual(err["code"], "invalid")
        self.assertIn('modules/broken.toml:2: view: "pie"', err["message"])
        self.assertEqual(err["remedy"], "fix modules/broken.toml, then `brain check`")

    def test_a_store_without_modules_lists_none_and_names_no_module(self):
        self.assertEqual(self.doc("--list")["modules"], [])
        code, out, err = self.inproc("module", "nothing", "--json")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("no module 'nothing': modules/nothing.toml does not exist", err)

    def test_a_module_that_does_not_validate_is_a_document_with_errors(self):
        self.mod("broken", 'schema = 1\nview = "pie"\n[source]\npages = {}\n')
        doc = self.doc("broken")
        self.assertEqual((doc["view"], doc["items"], doc["cells"]), (None, [], []))
        self.assertEqual(len(doc["errors"]), 1)
        code, out, err = self.inproc("module", "broken")
        self.assertEqual(code, 1)
        self.assertIn("error: modules/broken.toml:2: view:", out)

    def test_the_text_forms(self):
        self.examples()
        code, out, err = self.inproc("module")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.splitlines()[0].split(), ["decisions", "table", "Decisions"])
        code, out, _ = self.inproc("module", "decisions")
        self.assertEqual(out.splitlines()[:2], ["Decisions (table)", "title  status  created"])
        self.assertIn("Keep notes in plain text  active  2026-12-01", out)
        code, out, _ = self.inproc("module", "project-board")
        self.assertIn("Planned\n  Project Y", out)
        code, out, _ = self.inproc("module", "home-maintenance")
        self.assertTrue(out.startswith("Home maintenance (calendar, 2026-12)"))
        self.assertIn("2026-12-14  Clear the gutters  (in 5d)", out)
        code, out, _ = self.inproc("module", "reading-list")
        self.assertIn("An example book", out)



class Capture(ModuleCase):
    """`capture --module`: the text through the module's template (the plain,
    uncommitted path; `--commit` is covered by the slow tier)."""

    def files(self):
        d = self.store / "raw" / "inbox"
        mine = [f.read_text(encoding="utf-8") for f in d.glob("*.md")]
        return sorted(t for t in mine if "captured: 2026-12-09" in t)     # the seed's are of 12-01

    def test_the_text_goes_through_the_template(self):
        self.examples("home-maintenance")
        code, out, err = self.inproc("capture", "--module", "home-maintenance",
                                     "  call the   roofer ")
        self.assertEqual(code, 0, err)
        # the text is as typed (its inner spacing too), the module is a key of the file
        self.assertEqual(self.files(), ["---\ncaptured: 2026-12-09 12:00\nmodule: home-maintenance\n"
                                       "---\ncall the   roofer (re: [[example-area]])\n"])
        self.assertRegex(out, r"^raw/inbox/2026-12-09-1200-e-[0-9a-f]{8}\.md ← entry e-")

    def test_a_template_line_names_the_page_it_is_about_in_the_inbox(self):
        self.examples("home-maintenance")
        self.inproc("capture", "--module", "home-maintenance", "call the roofer")
        self.inproc("capture", "--about", "project-x", "see [[example-area]] and [[no-such-page]]")
        code, out, err = self.inproc("inbox", "--json")
        self.assertEqual(code, 0, err)
        about = {e["text"]: [a["stem"] for a in e["about"]] for e in json.loads(out)["entries"]}
        self.assertEqual(about["call the roofer (re: [[example-area]])"], ["example-area"])
        self.assertEqual(about["see [[example-area]] and [[no-such-page]]"],
                         ["project-x", "example-area"])

    def test_a_placeholder_in_the_text_is_text(self):
        self.examples("home-maintenance")
        self.inproc("capture", "--module", "home-maintenance", "fix {text} and {other}")
        self.assertIn("fix {text} and {other} (re: [[example-area]])", self.files()[0])

    def refused(self, *argv, says):
        before = self.files()
        code, out, err = self.inproc("capture", *argv)
        self.assertEqual((code, out), (1, ""))
        self.assertIn(says, err)
        self.assertEqual(self.files(), before)

    def test_each_refusal_leaves_the_inbox_as_it_was(self):
        self.examples("home-maintenance", "reading-list")
        self.mod("broken", 'schema = 1\nview = "pie"\n[source]\npages = {}\n')
        for argv, says in (
                (["--module", "nothing", "x"],
                 "no module 'nothing': modules/nothing.toml does not exist"),
                (["--module", "reading-list", "x"],
                 "module 'reading-list' has no [capture] template: add one to "
                 "modules/reading-list.toml"),
                (["--module", "broken", "x"],
                 "module 'broken' does not validate: " 'modules/broken.toml:2: view: "pie"'),
                (["--module", "home-maintenance", "--about", "project-x", "x"],
                 "give --about or --module, not both"),
                (["--module", "home-maintenance", "--title", "note", "x"],
                 "go with an inbox capture, not a named raw file")):
            with self.subTest(argv=argv):
                self.refused(*argv, says=says)

class Rename(ModuleCase):
    """`mv` rewrites a module's `under` and template links, like page links."""

    def setUp(self):
        super().setUp()
        self.mod("board", spec("board", pages='{ under = "example-goal" }',
                               fields='group = "status"\n')
                 + '\n[capture]\ntemplate = "{text} (re: [[example-goal]], [[goals/example-goal]])"\n')
        self.mod("other", spec(pages='{ under = "goals/example-goal" }'))
        self.mod("elsewhere", spec(pages='{ under = "example-area" }'))

    def test_a_rename_rewrites_under_and_template_links(self):
        code, out, err = self.inproc("mv", "example-goal", "goals/renamed-goal")
        self.assertEqual(code, 0, err)
        self.assertIn("modules/board.toml", out)
        self.assertIn("modules/other.toml", out)
        self.assertNotIn("modules/elsewhere.toml", out)
        # the count includes the module files
        self.assertRegex(out, r"\(\d+ link\(s\) rewritten in \d+ file\(s\): ")
        board = self.read("modules/board.toml")
        self.assertIn('under = "renamed-goal"', board)
        self.assertIn("(re: [[renamed-goal]], [[renamed-goal]])", board)
        self.assertIn('under = "renamed-goal"', self.read("modules/other.toml"))
        self.assertIn('under = "example-area"', self.read("modules/elsewhere.toml"))
        code, _, err = self.inproc("check")
        self.assertEqual(code, 0, err)

    def test_a_move_keeps_a_bare_reference_and_rewrites_the_path_form(self):
        code, out, err = self.inproc("mv", "example-goal", "archive/example-goal")
        self.assertEqual(code, 0, err)
        self.assertIn('under = "example-goal"', self.read("modules/board.toml"))
        self.assertIn('under = "example-goal"', self.read("modules/other.toml"))
        self.assertNotIn("goals/example-goal", self.read("modules/board.toml"))
        code, _, err = self.inproc("check")
        self.assertEqual(code, 0, err)



if __name__ == "__main__":
    unittest.main()

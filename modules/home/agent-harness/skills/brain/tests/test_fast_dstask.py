"""The dstask reader (tri-state plus `absent`, `off` and `skipped`), owed and
waiting tasks, their thresholds, the person mapping and the tokens built on
them. Fast tier: a fake dstask reached through BRAIN_DSTASK, a store directory
without git."""

from __future__ import annotations

import json
import time
import unittest

from fixture import budget
from workload import WorkloadCase, fm, task

OWED = '[tasks]\nowed_tag = "owed"\nwaiting_tag = "waiting"\n'


class Reader(WorkloadCase):
    inproc_dstask = False           # the dstask boundary: the real shim process

    def setUp(self):
        super().setUp()
        self.config(OWED)
        self.person()

    @budget(1.2, "ten CLI runs, each spawning the fake dstask (the boundary under test)")
    def test_each_state_of_the_source(self):
        local = self.sb.root / "config" / "brain" / "local.toml"

        def case(mode="json", config=OWED, tasks=None):
            self.use_dstask(mode)
            self.config(config)
            self.tasks(tasks if tasks is not None else [task("u1", ["owed", "pat-doe"])])
            self.argv_log.unlink(missing_ok=True)
            local.unlink(missing_ok=True)
        with self.subTest("ok: it asks for show-open with the double dash"):
            case()
            self.assertEqual(self.health_json()["sources"]["dstask"]["state"], "ok")
            calls = [json.loads(ln) for ln in self.argv_log.read_text().splitlines()]
            self.assertEqual(calls, [["show-open", "--"]])
        with self.subTest("a dstask context is bypassed"):
            case("context-empty", tasks=[task("u1", ["owed", "pat-doe"],
                                              created="2026-12-01T09:00:00+01:00")])
            doc = self.day_json()
            self.assertEqual(doc["sources"]["dstask"]["state"], "ok")
            self.assertEqual([i["id"] for i in doc["sections"]["owed"]], ["dstask:u1"])
        with self.subTest("a failing dstask is unavailable, never no tasks"):
            case("exit1")
            doc = self.health_json()
            self.assertEqual(doc["sources"]["dstask"]["state"], "unavailable")
            self.assertIn("simulated failure", doc["sources"]["dstask"]["detail"])
            self.assertIn("dstask", self.keys(doc))
            self.assertNotIn("owed", self.keys(doc))
        with self.subTest("output that is not JSON is unavailable"):
            case("badjson")
            s = self.health_json()["sources"]["dstask"]
            self.assertEqual(s["state"], "unavailable")
            self.assertIn("not JSON", s["detail"])
        with self.subTest("JSON that is an object is unavailable, never no tasks"):
            case()
            self.tasks_file.write_text(json.dumps({"tasks": [task("u1", ["owed"])]}),
                                       encoding="utf-8")
            doc = self.day_json()
            self.assertEqual(doc["sources"]["dstask"],
                             {"state": "unavailable",
                              "detail": "dstask output is not JSON (a list of tasks)"})
            self.assertIn("dstask", self.keys(doc))
            self.assertEqual(doc["sections"]["owed"], [])
        with self.subTest("a missing binary is absent"):
            case()
            doc = self.health_json(extra={"BRAIN_DSTASK": str(self.sb.root / "nowhere" / "dstask")})
            self.assertEqual(doc["sources"]["dstask"]["state"], "absent")
            self.assertIn("not found", doc["sources"]["dstask"]["detail"])
            self.assertIn("dstask", self.keys(doc))
        with self.subTest("without a task tag: no token, and no owed tasks"):
            case("exit1", config="")
            doc = self.health_json()
            self.assertEqual(doc["sources"]["dstask"]["state"], "unavailable")
            self.assertNotIn("dstask", self.keys(doc))
            case(config="", tasks=[task("u1", ["owed", "pat-doe"],
                                        created="2026-11-01T10:00:00+01:00")])
            doc = self.day_json()
            self.assertEqual(doc["sections"]["owed"], [])
            self.assertNotIn("owed", self.keys(doc))
        with self.subTest("off in local.toml: never run"):
            case()
            local.parent.mkdir(parents=True, exist_ok=True)
            local.write_text(f'[stores."{self.store}".tasks]\nenabled = false\n', encoding="utf-8")
            doc = self.health_json()
            self.assertEqual(doc["sources"]["dstask"], {"state": "off", "detail": "local.toml"})
            self.assertNotIn("dstask", self.keys(doc))
            self.assertIn("dstask off (local.toml)", self.ok("day").stdout)
            self.assertFalse(self.argv_log.exists())
        with self.subTest("--no-dstask skips the source"):
            case()
            doc = self.day_json("--no-dstask")
            self.assertEqual(doc["sources"]["dstask"]["state"], "skipped")
            self.assertEqual(doc["sections"]["owed"], [])
            self.assertFalse(self.argv_log.exists())

    def test_the_timeout_is_a_key_a_token_and_bounded(self):
        """The reader hands `tasks.timeout_seconds` to `_run` (1, the smallest
        the key allows) and reports a timeout in its state and as a token. The
        wait itself is cut to 0.05 s, so the hanging fake dstask (30 s) is
        killed at once; the bound on the elapsed time is loose on purpose."""
        self.config(OWED + "timeout_seconds = 1\n")
        self.use_dstask("timeout")
        asked = []

        def short(b):
            real = b._run

            def run(cmd, timeout=None, **kw):
                if cmd[:1] == ["dstask"]:
                    asked.append(timeout)
                    timeout = 0.05
                return real(cmd, timeout, **kw)
            b._run = run
        t0 = time.monotonic()
        r = self.sb.brain("health", "--no-fetch", "--json", setup=short,
                          extra={**self.env, "FAKE_DSTASK_SLEEP": "30"})
        self.assertLess(time.monotonic() - t0, 15)
        self.assertEqual(asked, [1])
        doc = json.loads(r.stdout)
        s = doc["sources"]["dstask"]
        self.assertEqual(s["state"], "unavailable")
        self.assertIn("timed out after", s["detail"])
        (tok,) = [t for t in doc["tokens"] if t["key"] == "dstask"]
        self.assertIn("timed out", tok["detail"])

    def test_a_task_item(self):
        self.tasks([task("u-77", ["owed", "pat-doe"], n=7, summary="port guarantees",
                         project="project-x", priority="P1", status="active"),
                    task("u2", ["owed", "pat-doe"], status="paused"),
                    task("u3", ["owed", "pat-doe"], status="done"),
                    task("u4", ["owed", "pat-doe"], status="resolved")])
        owed = {i["id"]: i for i in self.day_json()["sections"]["owed"]}
        with self.subTest("only open tasks count"):
            self.assertEqual(sorted(owed), ["dstask:u-77", "dstask:u2"])
        with self.subTest("keyed by uuid, showing dstask's id"):
            item = owed["dstask:u-77"]
            self.assertEqual((item["type"], item["title"], item["path"], item["people"]),
                             ("task", "port guarantees", None, ["pat-doe"]))
            self.assertEqual(item["task"], {"uuid": "u-77", "id": 7, "tags": ["owed", "pat-doe"],
                                            "project": "project-x", "priority": "P1"})


class Owed(WorkloadCase):
    def setUp(self):
        super().setUp()
        self.config(OWED)
        self.person()

    @budget(0.4, "three `day --json` runs, one per store threshold")
    def test_the_alert_threshold(self):
        """An owed task alerts when its age (calendar days from its creation
        date as written) passes the smallest non-zero `owed_alert_days` of its
        people (a person without one takes the store's; 0 = never)."""
        self.person("sam-roe", extra="owed_alert_days: 10\n")
        self.person("kim-poe", extra="owed_alert_days: 0\n")
        self.person("lee-moe", extra="owed_alert_days: 6\n")
        self.person("joe-poe", extra="owed_alert_days: 2\n")

        def t(uuid, people, created):
            return task(uuid, ["owed", *people], created=created + ("" if "T" in created
                                                                    else "T10:00:00+01:00"))
        runs = [
            # (store line, today, [(task, alerts?, age)], token count)
            ("", "2026-12-08", [
                (t("a1", ["pat-doe"], "2026-12-04"), True, 4),        # the store's 3, passed
                (t("a2", ["pat-doe"], "2026-12-05"), False, 3),       # at it: silent
                (t("a3", ["sam-roe"], "2026-12-01"), False, 7),       # a person's 10
                (t("a4", ["sam-roe"], "2026-11-27"), True, 11),
                (t("a5", ["kim-poe"], "2026-11-01"), False, 37),      # a person's 0: never
                (t("a6", ["lee-moe", "pat-doe"], "2026-12-04"), True, 4),   # smallest: 3
                (t("a7", ["kim-poe", "lee-moe"], "2026-12-02"), False, 6),  # 0 skipped: 6
                (t("a8", ["kim-poe", "lee-moe"], "2026-12-01"), True, 7),
                # 23:59 in a far-west zone is already the 5th in UTC; the user saw the 4th
                (t("a9", ["pat-doe"], "2026-12-04T23:59:00-05:00"), True, 4),
                (t("a10", ["pat-doe"], "2026-12-08T00:01:00+01:00"), False, 0),
            ], 5),
            ("owed_alert_days = 7\n", "2026-12-09", [
                (t("b1", ["pat-doe"], "2026-12-02"), False, 7),
                (t("b2", ["pat-doe"], "2026-12-01"), True, 8),
            ], 1),
            ("owed_alert_days = 0\n", "2026-12-09", [
                (t("c1", ["pat-doe"], "2026-01-01"), False, 342),     # the store's 0: never
                (t("c2", ["joe-poe"], "2026-12-06"), True, 3),        # but a person's value
                (t("c3", ["joe-poe"], "2026-12-07"), False, 2),
            ], 1),
        ]
        for line, today, tasks, count in runs:
            self.config(OWED + line)
            self.tasks([x for x, _, _ in tasks])
            doc = self.day_json(extra={"BRAIN_TODAY": today})
            owed = {i["id"]: i for i in doc["sections"]["owed"]}
            for x, alerts, age in tasks:
                with self.subTest(store=line.strip() or "default", task=x["uuid"]):
                    item = owed[f"dstask:{x['uuid']}"]
                    self.assertEqual(("owed_alert" in item["flags"], item["age_days"]),
                                     (alerts, age))
            with self.subTest(store=line.strip() or "default", token="owed"):
                self.assertEqual(doc["summary"]["owed"], len(tasks))
                self.assertEqual(doc["summary"]["owed_alert"], count)
                (tok,) = [t for t in doc["tokens"] if t["key"] == "owed"]
                oldest = max(age for _, alerts, age in tasks if alerts)
                self.assertEqual((tok["class"], tok["count"], tok["detail"]),
                                 ("workload", count, f"{count} owed, oldest {oldest}d"))

    def test_owed_and_waiting_sections(self):
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-06T10:00:00+01:00"),
                    task("u2", ["owed", "pat-doe"], created="2026-12-02T10:00:00+01:00"),
                    task("u3", ["waiting", "pat-doe"], created="2026-12-03T10:00:00+01:00"),
                    task("u4", ["owed", "waiting", "pat-doe"])])             # both tags: both
        doc = self.day_json()
        owed, waiting = doc["sections"]["owed"], doc["sections"]["waiting"]
        self.assertEqual([(i["id"], i["age_days"]) for i in owed],
                         [("dstask:u2", 7), ("dstask:u4", 5), ("dstask:u1", 3)])
        self.assertEqual([(i["id"], i["age_days"]) for i in waiting],
                         [("dstask:u3", 6), ("dstask:u4", 5)])
        self.assertEqual((doc["summary"]["owed"], doc["summary"]["waiting"],
                          doc["summary"]["owed_alert"]), (3, 2, 2))
        self.assertEqual({i["id"]: "owed_alert" in i["flags"] for i in owed},
                         {"dstask:u2": True, "dstask:u4": True, "dstask:u1": False})


class People(WorkloadCase):
    def setUp(self):
        super().setUp()
        self.config(OWED)
        self.person()

    def test_a_task_matches_a_person_or_a_series_by_tag(self):
        self.person("sam-roe", extra="dstask_tag: lead\n")
        self.put("resources/n-0000a1.md", fm("Series", "resource", "active", tags=["series"],
                                             extra='with:\n  - "[[pat-doe]]"\ndstask_tag: weekly\n'))
        self.tasks([task("x1", ["owed"], summary="only the marker"),
                    task("x2", ["owed", "pat-doe"]),                  # a person's stem
                    task("x3", ["waiting", "pat-doe"]),
                    task("x4", ["owed", "lead"]),                     # a person's dstask_tag
                    task("x5", ["owed", "sam-roe"], summary="the old stem"),  # replaced by the tag
                    task("x6", ["waiting", "weekly"]),                # a series' dstask_tag
                    task("x7", ["errand"], summary="unrelated")])     # neither owed nor waiting
        (tok,) = [t for t in self.health_json()["tokens"] if t["key"] == "dstask_unmatched"]
        self.assertEqual((tok["class"], tok["count"]), ("store", 2))
        self.assertIn("only the marker", tok["detail"])
        self.assertIn("the old stem", tok["detail"])
        self.assertNotIn("unrelated", tok["detail"])
        (item,) = [i for i in self.day_json()["sections"]["owed"] if i["id"] == "dstask:x4"]
        self.assertEqual(item["people"], ["sam-roe"])

    def test_mv_prints_the_dstask_retag_lines(self):
        self.person("sam-roe", extra="dstask_tag: lead\n")
        self.person("kim-poe")
        self.put("projects/p1.md", fm())
        self.tasks([task("u1", ["owed", "pat-doe"], n=4), task("u2", ["errand"], n=5),
                    task("u3", ["pat-doe"], n=9), task("u4", ["lead"], n=6),
                    task("u5", ["kim-poe"], n=7), task("u6", ["p1"], n=8)])
        with self.subTest("renaming a person retags their tasks"):
            out = self.ok("mv", "pat-doe", "resources/pat-roe").stdout
            self.assertIn("dstask 4 modify -pat-doe +pat-roe", out)
            self.assertIn("dstask 9 modify -pat-doe +pat-roe", out)
            self.assertNotIn("dstask 5", out)
        with self.subTest("a page with a dstask_tag keeps its tag"):
            self.assertNotIn("dstask 6", self.ok("mv", "sam-roe", "resources/sam-poe").stdout)
        with self.subTest("a move that keeps the stem prints nothing"):
            self.assertNotIn("dstask 7", self.ok("mv", "kim-poe", "archive/kim-poe").stdout)
        with self.subTest("other pages print nothing"):
            r = self.ok("mv", "p1", "projects/p2")
            self.assertNotIn("dstask", r.stdout + r.stderr)
        with self.subTest("an unreadable dstask is said, not ignored"):
            self.use_dstask("exit1")
            r = self.ok("mv", "pat-roe", "resources/pat-poe")
            self.assertIn("dstask", r.stderr)
            self.assertIn("-pat-roe +pat-poe", r.stderr)


if __name__ == "__main__":
    unittest.main()

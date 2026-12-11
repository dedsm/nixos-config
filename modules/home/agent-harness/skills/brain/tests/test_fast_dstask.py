"""The dstask reader (tri-state plus `absent`), owed and waiting tasks, their
thresholds, the person mapping and the tokens built on them. Fast tier: a fake
dstask reached through BRAIN_DSTASK, a store directory without git."""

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

    def state(self, *args, extra=None):
        return self.health_json(*args, extra=extra)["sources"]["dstask"]

    def test_it_asks_for_show_open_with_the_double_dash(self):
        self.tasks([task("u1", ["owed", "pat-doe"])])
        self.assertEqual(self.state()["state"], "ok")
        calls = [json.loads(ln) for ln in self.argv_log.read_text().splitlines()]
        self.assertEqual(calls, [["show-open", "--"]])

    def test_a_dstask_context_is_bypassed(self):
        self.use_dstask("context-empty")
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-01T09:00:00+01:00")])
        doc = self.day_json()
        self.assertEqual(doc["sources"]["dstask"]["state"], "ok")
        self.assertEqual([i["id"] for i in doc["sections"]["owed"]], ["dstask:u1"])

    def test_a_failing_dstask_is_unavailable_never_no_tasks(self):
        self.use_dstask("exit1")
        doc = self.health_json()
        self.assertEqual(doc["sources"]["dstask"]["state"], "unavailable")
        self.assertIn("simulated failure", doc["sources"]["dstask"]["detail"])
        self.assertIn("dstask", self.keys(doc))
        self.assertNotIn("owed", self.keys(doc))

    def test_output_that_is_not_json_is_unavailable(self):
        self.use_dstask("badjson")
        s = self.state()
        self.assertEqual(s["state"], "unavailable")
        self.assertIn("not JSON", s["detail"])

    @budget(3, "waits out a real 1 s dstask timeout, the smallest `tasks.timeout_seconds` allows")
    def test_the_timeout_is_a_key_a_token_and_bounded(self):
        """One wait, at the smallest timeout the key allows (1 s): the reader
        gives up after `tasks.timeout_seconds`, says so in its state and as a
        health token, and returns long before the fake dstask (30 s) would. The
        margin is loose on purpose: parallel load must not flake it."""
        self.config(OWED + "timeout_seconds = 1\n")
        self.use_dstask("timeout")
        t0 = time.monotonic()
        r = self.b("health", "--no-fetch", "--json", extra={"FAKE_DSTASK_SLEEP": "30"})
        self.assertLess(time.monotonic() - t0, 15)
        doc = json.loads(r.stdout)
        s = doc["sources"]["dstask"]
        self.assertEqual(s["state"], "unavailable")
        self.assertIn("timed out after 1", s["detail"])
        (tok,) = [t for t in doc["tokens"] if t["key"] == "dstask"]
        self.assertIn("timed out", tok["detail"])

    def test_a_missing_binary_is_absent(self):
        s = self.state(extra={"BRAIN_DSTASK": str(self.sb.root / "nowhere" / "dstask")})
        self.assertEqual(s["state"], "absent")
        self.assertIn("not found", s["detail"])
        doc = self.health_json(extra={"BRAIN_DSTASK": str(self.sb.root / "nowhere" / "dstask")})
        self.assertIn("dstask", self.keys(doc))

    def test_no_token_without_a_configured_task_tag(self):
        self.config("")
        self.use_dstask("exit1")
        doc = self.health_json()
        self.assertEqual(doc["sources"]["dstask"]["state"], "unavailable")
        self.assertNotIn("dstask", self.keys(doc))

    def test_off_in_local_toml(self):
        cfg = self.sb.root / "config" / "brain"
        cfg.mkdir(parents=True)
        (cfg / "local.toml").write_text(
            f'[stores."{self.store}".tasks]\nenabled = false\n', encoding="utf-8")
        self.tasks([task("u1", ["owed", "pat-doe"])])
        doc = self.health_json()
        self.assertEqual(doc["sources"]["dstask"], {"state": "off", "detail": "local.toml"})
        self.assertFalse(self.argv_log.exists())
        self.assertNotIn("dstask", self.keys(doc))
        r = self.ok("day")
        self.assertIn("dstask off (local.toml)", r.stdout)

    def test_no_dstask_flag_skips_the_source(self):
        self.tasks([task("u1", ["owed", "pat-doe"])])
        doc = self.day_json("--no-dstask")
        self.assertEqual(doc["sources"]["dstask"]["state"], "skipped")
        self.assertEqual(doc["sections"]["owed"], [])
        self.assertFalse(self.argv_log.exists())

    def test_only_open_tasks_count(self):
        self.tasks([task("u1", ["owed", "pat-doe"], status="active"),
                    task("u2", ["owed", "pat-doe"], status="paused"),
                    task("u3", ["owed", "pat-doe"], status="done"),
                    task("u4", ["owed", "pat-doe"], status="resolved")])
        doc = self.day_json()
        self.assertEqual(sorted(i["id"] for i in doc["sections"]["owed"]),
                         ["dstask:u1", "dstask:u2"])

    def test_a_task_is_keyed_by_uuid_and_shows_dstasks_id(self):
        self.tasks([task("u-77", ["owed", "pat-doe"], n=7, summary="port guarantees",
                         project="project-x", priority="P1")])
        (item,) = self.day_json()["sections"]["owed"]
        self.assertEqual(item["id"], "dstask:u-77")
        self.assertEqual(item["type"], "task")
        self.assertEqual(item["title"], "port guarantees")
        self.assertEqual(item["task"], {"uuid": "u-77", "id": 7, "tags": ["owed", "pat-doe"],
                                        "project": "project-x", "priority": "P1"})
        self.assertEqual(item["people"], ["pat-doe"])
        self.assertIsNone(item["path"])


class Owed(WorkloadCase):
    def setUp(self):
        super().setUp()
        self.config(OWED)
        self.person()

    def at(self, day, *args, extra=None):
        return self.health_json(*args, extra={"BRAIN_TODAY": day, **(extra or {})})

    def test_the_owed_token_is_silent_at_n_and_fires_at_n_plus_one(self):
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-04T10:00:00+01:00")])
        self.assertNotIn("owed", self.keys(self.at("2026-12-07")))      # age 3 = N
        doc = self.at("2026-12-08")                                      # age 4
        self.assertIn("owed", self.keys(doc))
        (tok,) = [t for t in doc["tokens"] if t["key"] == "owed"]
        self.assertEqual((tok["class"], tok["count"]), ("workload", 1))
        self.assertIn("oldest 4d", tok["detail"])

    def test_no_owed_tag_no_owed_tasks(self):
        self.config("")
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-11-01T10:00:00+01:00")])
        doc = self.day_json()
        self.assertEqual(doc["sections"]["owed"], [])
        self.assertNotIn("owed", self.keys(doc))

    def test_the_store_default_can_be_changed(self):
        self.config(OWED + "owed_alert_days = 7\n")
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-01T10:00:00+01:00")])
        self.assertNotIn("owed", self.keys(self.at("2026-12-08")))       # 7
        self.assertIn("owed", self.keys(self.at("2026-12-09")))          # 8

    def test_zero_on_the_store_never_alerts(self):
        self.config(OWED + "owed_alert_days = 0\n")
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-01-01T10:00:00+01:00")])
        doc = self.day_json()
        self.assertEqual(doc["summary"]["owed"], 1)
        self.assertEqual(doc["summary"]["owed_alert"], 0)
        self.assertNotIn("owed", self.keys(doc))

    def test_a_person_can_override_the_store_either_way(self):
        self.person("sam-roe", extra="owed_alert_days: 10\n")
        self.person("kim-poe", extra="owed_alert_days: 0\n")
        self.tasks([task("u1", ["owed", "sam-roe"], created="2026-12-01T10:00:00+01:00"),
                    task("u2", ["owed", "kim-poe"], created="2026-11-01T10:00:00+01:00")])
        doc = self.day_json()                       # sam 8d (< 10), kim 38d but never
        self.assertNotIn("owed", self.keys(doc))
        self.assertEqual(doc["summary"]["owed_alert"], 0)
        doc = self.at("2026-12-12")                 # sam 11d > 10
        self.assertIn("owed", self.keys(doc))
        (tok,) = [t for t in doc["tokens"] if t["key"] == "owed"]
        self.assertEqual(tok["count"], 1)

    def test_zero_on_the_store_and_a_person_with_a_value(self):
        self.config(OWED + "owed_alert_days = 0\n")
        self.person("sam-roe", extra="owed_alert_days: 2\n")
        self.tasks([task("u1", ["owed", "sam-roe"], created="2026-12-06T10:00:00+01:00")])
        self.assertNotIn("owed", self.keys(self.at("2026-12-08")))       # 2
        self.assertIn("owed", self.keys(self.at("2026-12-09")))          # 3

    @budget(0.3, "five health builds, each spawning the fake dstask")
    def test_the_smallest_non_zero_threshold_of_the_people_wins(self):
        self.person("sam-roe", extra="owed_alert_days: 6\n")
        self.person("kim-poe", extra="owed_alert_days: 0\n")
        self.tasks([task("u1", ["owed", "sam-roe", "pat-doe"],
                         created="2026-12-04T10:00:00+01:00")])          # pat 3, sam 6 → 3
        self.assertNotIn("owed", self.keys(self.at("2026-12-07")))
        self.assertIn("owed", self.keys(self.at("2026-12-08")))
        self.tasks([task("u2", ["owed", "kim-poe", "sam-roe"],
                         created="2026-12-01T10:00:00+01:00")])          # 0 is skipped → 6
        self.assertNotIn("owed", self.keys(self.at("2026-12-07")))
        self.assertIn("owed", self.keys(self.at("2026-12-08")))
        self.tasks([task("u3", ["owed", "kim-poe"], created="2026-01-01T10:00:00+01:00")])
        self.assertNotIn("owed", self.keys(self.at("2026-12-08")))       # all zero: never

    def test_age_counts_calendar_days_from_the_date_as_written(self):
        # 23:59 in a far-west zone is already the 5th in UTC; the user saw the 4th.
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-04T23:59:00-05:00")])
        self.assertNotIn("owed", self.keys(self.at("2026-12-07")))
        self.assertIn("owed", self.keys(self.at("2026-12-08")))
        self.tasks([task("u2", ["owed", "pat-doe"], created="2026-12-07T00:01:00+01:00")])
        doc = self.at("2026-12-07")
        (item,) = self.day_json(extra={"BRAIN_TODAY": "2026-12-07"})["sections"]["owed"]
        self.assertEqual(item["age_days"], 0)
        self.assertNotIn("owed", self.keys(doc))

    def test_owed_and_waiting_sections(self):
        self.tasks([task("u1", ["owed", "pat-doe"], created="2026-12-06T10:00:00+01:00"),
                    task("u2", ["owed", "pat-doe"], created="2026-12-02T10:00:00+01:00"),
                    task("u3", ["waiting", "pat-doe"], created="2026-12-03T10:00:00+01:00")])
        doc = self.day_json()
        self.assertEqual([i["id"] for i in doc["sections"]["owed"]], ["dstask:u2", "dstask:u1"])
        self.assertEqual([i["age_days"] for i in doc["sections"]["owed"]], [7, 3])
        self.assertEqual([i["id"] for i in doc["sections"]["waiting"]], ["dstask:u3"])
        self.assertEqual(doc["sections"]["waiting"][0]["age_days"], 6)
        self.assertEqual((doc["summary"]["owed"], doc["summary"]["waiting"]), (2, 1))
        self.assertEqual(doc["summary"]["owed_alert"], 1)
        flags = {i["id"]: i["flags"] for i in doc["sections"]["owed"]}
        self.assertIn("owed_alert", flags["dstask:u2"])
        self.assertNotIn("owed_alert", flags["dstask:u1"])

    def test_a_task_with_both_tags_is_owed_only_when_the_tags_differ(self):
        self.tasks([task("u1", ["owed", "waiting", "pat-doe"])])
        doc = self.day_json()
        self.assertEqual((doc["summary"]["owed"], doc["summary"]["waiting"]), (1, 1))


class Unmatched(WorkloadCase):
    def setUp(self):
        super().setUp()
        self.config(OWED)
        self.person()

    def test_a_task_with_only_the_marker_tag_is_unmatched(self):
        self.tasks([task("u1", ["owed"])])
        doc = self.health_json()
        self.assertIn("dstask_unmatched", self.keys(doc))
        (tok,) = [t for t in doc["tokens"] if t["key"] == "dstask_unmatched"]
        self.assertEqual((tok["class"], tok["count"]), ("store", 1))

    def test_a_person_tag_matches_by_stem(self):
        self.tasks([task("u1", ["owed", "pat-doe"]), task("u2", ["waiting", "pat-doe"])])
        self.assertNotIn("dstask_unmatched", self.keys(self.health_json()))

    def test_a_dstask_tag_field_replaces_the_stem(self):
        self.person("sam-roe", extra="dstask_tag: lead\n")
        self.tasks([task("u1", ["owed", "lead"]), task("u2", ["owed", "sam-roe"])])
        doc = self.health_json()
        (tok,) = [t for t in doc["tokens"] if t["key"] == "dstask_unmatched"]
        self.assertEqual(tok["count"], 1)                    # u2: the stem no longer maps
        (item,) = [i for i in self.day_json()["sections"]["owed"] if i["id"] == "dstask:u1"]
        self.assertEqual(item["people"], ["sam-roe"])

    def test_a_series_dstask_tag_matches(self):
        self.put("resources/n-0000a1.md", fm("Series", "resource", "active", tags=["series"],
                                             extra='with:\n  - "[[pat-doe]]"\ndstask_tag: weekly\n'))
        self.tasks([task("u1", ["waiting", "weekly"])])
        self.assertNotIn("dstask_unmatched", self.keys(self.health_json()))

    def test_unrelated_tasks_are_not_unmatched(self):
        self.tasks([task("u1", ["errand"])])
        self.assertNotIn("dstask_unmatched", self.keys(self.health_json()))


class MvHint(WorkloadCase):
    def setUp(self):
        super().setUp()
        self.config(OWED)
        self.person()

    def test_renaming_a_person_prints_the_dstask_retag_lines(self):
        self.tasks([task("u1", ["owed", "pat-doe"], n=4), task("u2", ["errand"], n=5),
                    task("u3", ["pat-doe"], n=9)])
        r = self.ok("mv", "pat-doe", "resources/pat-roe")
        self.assertIn("dstask 4 modify -pat-doe +pat-roe", r.stdout)
        self.assertIn("dstask 9 modify -pat-doe +pat-roe", r.stdout)
        self.assertNotIn("dstask 5", r.stdout)

    def test_a_page_with_a_dstask_tag_keeps_its_tag(self):
        self.person("sam-roe", extra="dstask_tag: lead\n")
        self.tasks([task("u1", ["lead"], n=4)])
        r = self.ok("mv", "sam-roe", "resources/sam-poe")
        self.assertNotIn("dstask 4", r.stdout)

    def test_a_move_that_keeps_the_stem_prints_nothing(self):
        self.tasks([task("u1", ["pat-doe"], n=4)])
        r = self.ok("mv", "pat-doe", "archive/pat-doe")
        self.assertNotIn("dstask 4", r.stdout)

    def test_unreadable_dstask_is_said_not_ignored(self):
        self.use_dstask("exit1")
        r = self.ok("mv", "pat-doe", "resources/pat-roe")
        self.assertIn("dstask", r.stderr)
        self.assertIn("-pat-doe +pat-roe", r.stderr)

    def test_other_pages_print_nothing(self):
        self.put("projects/p1.md", fm())
        self.tasks([task("u1", ["p1"], n=4)])
        r = self.ok("mv", "p1", "projects/p2")
        self.assertNotIn("dstask", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()

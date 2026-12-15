"""Fast tier: which `blocks` a page's working view draws (design v21 §1.7), and
what the block contents say (facts wording, topics, tasks). The seed's
project-x page, its chain, milestones, facts at the test day and every list
key are pinned by the `page.json` and `page-minimal.json` goldens
(test_fast_contracts)."""

from __future__ import annotations

import json
import unittest

from fixture import budget
from workload import SEED_SERIES, WorkloadCase, task

OWED = '[tasks]\nowed_tag = "owed"\nwaiting_tag = "waiting"\n'


class Blocks(WorkloadCase):
    def page(self, ref, *, extra=None):
        code, out, err = self.inproc("page", ref, "--json", extra=extra)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    @budget(0.5, "six in-process `page --json` reads, one per dstask state and page")
    def test_the_tasks_block_follows_the_dstask_state(self):
        self.seed("full")
        self.config(OWED)
        self.tasks([task("u1", ["owed", "pat-doe"], project="project-x", summary="send the plan")])
        with self.subTest("a work page with a task"):
            doc = self.page("project-x")
            self.assertEqual(doc["blocks"], ["facts", "chain", "milestones", "tasks", "segments"])
            self.assertEqual([t["summary"] for t in doc["tasks"]["owe"]], ["send the plan"])
            self.assertEqual(doc["tasks"]["state"], "ok")
        with self.subTest("a work page without tasks"):
            doc = self.page("project-y")
            self.assertNotIn("tasks", doc["blocks"])
            self.assertEqual(doc["tasks"]["other"], [])
        local = self.sb.root / "config" / "brain" / "local.toml"
        local.parent.mkdir(parents=True)
        local.write_text(f'[stores."{self.store.resolve()}".tasks]\nenabled = false\n',
                         encoding="utf-8")
        with self.subTest("off in local.toml"):
            off = self.page("project-x")
            self.assertNotIn("tasks", off["blocks"])
            self.assertEqual((off["tasks"]["state"], off["tasks"]["owe"]), ("off", []))
        local.unlink()
        with self.subTest("absent"):
            absent = self.page("project-x", extra={"BRAIN_DSTASK": ""})
            self.assertNotIn("tasks", absent["blocks"])
            self.assertEqual(absent["tasks"]["state"], "absent")
        self.use_dstask("exit1")
        with self.subTest("unavailable is said on a page that could have tasks"):
            doc = self.page("project-x")
            self.assertIn("tasks", doc["blocks"])
            self.assertEqual((doc["tasks"]["state"], doc["tasks"]["owe"]), ("unavailable", []))
        with self.subTest("unavailable is not said on a page that could not"):
            self.assertNotIn("tasks", self.page("example-book")["blocks"])

    def test_parent_page_lists_children_and_the_child_lists_backlinks(self):
        self.seed("full")
        goal = self.page("example-goal")
        self.assertIn("children", goal["blocks"])
        self.assertEqual([c["stem"] for c in goal["children"]], ["project-x"])
        self.assertEqual({k: goal["children"][0][k] for k in ("kind", "status")},
                         {"kind": "project", "status": "active"})
        self.assertIn("backlinks", goal["blocks"])
        self.assertEqual([b["stem"] for b in goal["backlinks"]], ["project-x"])   # its `parent` link

    def test_person_pages(self):
        self.seed("full")
        self.config(OWED)
        self.tasks([task("u1", ["owed", "pat-doe"], summary="reply"),
                    task("u2", ["waiting", "pat-doe"], summary="their draft"),
                    task("u3", ["pat-doe"], summary="chat")])
        with self.subTest("their tasks, by tag"):
            doc = self.page("pat-doe")
            self.assertEqual([t["summary"] for t in doc["tasks"]["owe"]], ["reply"])
            self.assertEqual([t["summary"] for t in doc["tasks"]["owed"]], ["their draft"])
            self.assertEqual([t["summary"] for t in doc["tasks"]["other"]], ["chat"])
            self.assertEqual(doc["tasks"]["owe"][0]["people"], ["pat-doe"])
            self.assertEqual(doc["blocks"][:1], ["facts"])
            self.assertNotIn("evidence", doc["blocks"])      # pat-doe has no evidence page
        with self.subTest("no milestones, series or evidence blocks, one hand-off"):
            doc = self.page("sam-roe")
            for absent in ("milestones", "series", "meetings", "topics", "evidence", "children"):
                self.assertNotIn(absent, doc["blocks"])
            self.assertEqual(doc["handoffs"], [{"key": "update_page",
                                                "label": "Ask the session to update this page"}])

    def test_review_and_evidence_pages(self):
        self.seed("full")
        with self.subTest("the evidence page carries its lines"):
            doc = self.page("evidence-self")
            self.assertIn("evidence", doc["blocks"])
            self.assertEqual([x["date"] for x in doc["evidence"]["lines"]],
                             ["2026-11-20", "2026-11-10"])
            self.assertIsNone(doc["evidence"]["subject"])
        with self.subTest("a perf review offers its hand-off"):
            keys = [h["key"] for h in self.page("review-example")["handoffs"]]
            self.assertEqual(keys, ["update_page", "draft_review"])

    def test_series_and_meeting_pages(self):
        self.seed("full")
        sid = SEED_SERIES
        with self.subTest("a meeting page has topics and its series"):
            doc = self.page(f"2026-12-02-{sid}")
            self.assertEqual(doc["blocks"][:3], ["facts", "chain", "series"])
            self.assertIn("topics", doc["blocks"])
            self.assertNotIn("meetings", doc["blocks"])
            self.assertEqual([(t["text"], t["state"], t["carried"]) for t in doc["topics"]],
                             [("agree the review date", "open", False), ("covered", "ticked", False)])
            self.assertRegex(doc["topics"][0]["id"],
                             rf"^resources/{sid}/2026-12-02-{sid}\.md#2026-12-02#[0-9a-f]{{6}}$")
            self.assertEqual(doc["series"]["stem"], sid)
            self.assertEqual([h["key"] for h in doc["handoffs"]],
                             ["update_page", "summarise_meeting"])
        with self.subTest("a series page has its meetings"):
            doc = self.page(sid)
            self.assertIn("series", doc["blocks"])
            self.assertIn("meetings", doc["blocks"])
            self.assertNotIn("topics", doc["blocks"])
            self.assertEqual([(m["date"], m["status"]) for m in doc["meetings"]],
                             [("2026-12-02", "held")])

    @budget(0.5, "five in-process `page --json` reads, one per clock")
    def test_the_facts_at_other_clocks(self):
        # The test day's wording ("in 11d", "8d ago") is in the page goldens.
        self.seed("minimal")

        def facts(day):
            doc = self.page("project-x", extra={"BRAIN_TODAY": day})
            return doc, {f["key"]: f["value"] for f in doc["facts"]}
        for day, key, want in (("2026-12-21", "due", "2026-12-20 (1d ago)"),
                               ("2026-12-20", "due", "2026-12-20 (today)"),
                               ("2026-12-02", "activity", "2026-12-01 · yesterday (created)")):
            with self.subTest(day=day, fact=key):
                self.assertEqual(facts(day)[1][key], want)
        with self.subTest("quiet is a fact only when over its threshold"):
            self.assertNotIn("quiet", facts("2026-12-09")[1])
            late, values = facts("2027-02-01")
            self.assertRegex(values["quiet"], r"^\d+d, over the \d+d threshold$")
            self.assertTrue(late["page"]["quiet"]["over"])


if __name__ == "__main__":
    unittest.main()

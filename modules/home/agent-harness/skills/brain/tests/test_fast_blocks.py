"""Fast tier: which `blocks` a page's working view draws (design v21 §1.7), and
what the block contents say (facts wording, milestones, topics, tasks)."""

from __future__ import annotations

import json
import unittest

from workload import SEED_SERIES, WorkloadCase, fm, task

OWED = '[tasks]\nowed_tag = "owed"\nwaiting_tag = "waiting"\n'


class Blocks(WorkloadCase):
    def page(self, ref, *, extra=None):
        code, out, err = self.inproc("page", ref, "--json", extra=extra)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def test_a_work_page_with_everything(self):
        self.seed("full")
        self.config(OWED)
        self.tasks([task("u1", ["owed", "pat-doe"], project="project-x", summary="send the plan")])
        doc = self.page("project-x")
        self.assertEqual(doc["blocks"], ["facts", "chain", "milestones", "tasks", "segments"])
        self.assertEqual([c["stem"] for c in doc["chain"]], ["example-area", "example-goal"])
        self.assertEqual(doc["milestones"]["done"], 1)
        self.assertEqual(doc["milestones"]["total"], 3)
        first = doc["milestones"]["items"][0]
        self.assertEqual((first["date"], first["text"], first["done"]),
                         ("2026-11-20", "kickoff", True))
        self.assertRegex(doc["milestones"]["items"][1]["id"], r"^projects/project-x\.md#m-2026-12-15-")
        self.assertEqual(doc["milestones"]["items"][1]["days_until"], 6)
        self.assertEqual([t["summary"] for t in doc["tasks"]["owe"]], ["send the plan"])
        self.assertEqual(doc["tasks"]["state"], "ok")

    def test_parent_page_lists_children_and_the_child_lists_backlinks(self):
        self.seed("full")
        goal = self.page("example-goal")
        self.assertIn("children", goal["blocks"])
        self.assertEqual([c["stem"] for c in goal["children"]], ["project-x"])
        self.assertEqual({k: goal["children"][0][k] for k in ("kind", "status")},
                         {"kind": "project", "status": "active"})
        self.assertIn("backlinks", goal["blocks"])
        self.assertEqual([b["stem"] for b in goal["backlinks"]], ["project-x"])   # its `parent` link

    def test_tasks_block_follows_the_dstask_tri_state(self):
        self.seed("full")
        self.config(OWED)
        self.tasks([task("u1", ["owed"], project="project-x")])
        self.assertIn("tasks", self.page("project-x")["blocks"])
        local = self.sb.root / "config" / "brain" / "local.toml"
        local.parent.mkdir(parents=True)
        local.write_text(f'[stores."{self.store.resolve()}".tasks]\nenabled = false\n',
                         encoding="utf-8")
        off = self.page("project-x")
        self.assertNotIn("tasks", off["blocks"])
        self.assertEqual((off["tasks"]["state"], off["tasks"]["owe"]), ("off", []))
        local.unlink()
        absent = self.page("project-x", extra={"BRAIN_DSTASK": ""})
        self.assertNotIn("tasks", absent["blocks"])
        self.assertEqual(absent["tasks"]["state"], "absent")

    def test_a_page_without_tasks_lists_no_tasks_block(self):
        self.seed("full")
        self.config(OWED)
        self.assertNotIn("tasks", self.page("project-y")["blocks"])
        self.assertEqual(self.page("project-y")["tasks"]["other"], [])

    def test_unavailable_dstask_is_said_on_a_page_that_could_have_tasks(self):
        self.seed("full")
        self.use_dstask("exit1")
        doc = self.page("project-x")
        self.assertIn("tasks", doc["blocks"])
        self.assertEqual(doc["tasks"]["state"], "unavailable")
        self.assertEqual(doc["tasks"]["owe"], [])
        self.assertNotIn("tasks", self.page("example-book")["blocks"])

    def test_a_person_page_has_their_tasks_and_evidence(self):
        self.seed("full")
        self.config(OWED)
        self.tasks([task("u1", ["owed", "pat-doe"], summary="reply"),
                    task("u2", ["waiting", "pat-doe"], summary="their draft"),
                    task("u3", ["pat-doe"], summary="chat")])
        doc = self.page("pat-doe")
        self.assertEqual([t["summary"] for t in doc["tasks"]["owe"]], ["reply"])
        self.assertEqual([t["summary"] for t in doc["tasks"]["owed"]], ["their draft"])
        self.assertEqual([t["summary"] for t in doc["tasks"]["other"]], ["chat"])
        self.assertEqual(doc["tasks"]["owe"][0]["people"], ["pat-doe"])
        self.assertEqual(doc["blocks"][:1], ["facts"])
        self.assertNotIn("evidence", doc["blocks"])      # pat-doe has no evidence page

    def test_the_evidence_page_carries_its_lines(self):
        self.seed("full")
        doc = self.page("evidence-self")
        self.assertIn("evidence", doc["blocks"])
        self.assertEqual([x["date"] for x in doc["evidence"]["lines"]],
                         ["2026-11-20", "2026-11-10"])
        self.assertIsNone(doc["evidence"]["subject"])

    def test_a_meeting_page_has_topics_and_its_series(self):
        self.seed("full")
        sid = SEED_SERIES
        doc = self.page(f"2026-12-02-{sid}")
        self.assertEqual(doc["blocks"][:3], ["facts", "chain", "series"])
        self.assertIn("topics", doc["blocks"])
        self.assertNotIn("meetings", doc["blocks"])
        self.assertEqual([(t["text"], t["state"], t["carried"]) for t in doc["topics"]],
                         [("agree the review date", "open", False), ("covered", "ticked", False)])
        self.assertRegex(doc["topics"][0]["id"],
                         rf"^resources/{sid}/2026-12-02-{sid}\.md#2026-12-02#[0-9a-f]{{6}}$")
        self.assertEqual(doc["series"]["stem"], sid)
        self.assertEqual([h["key"] for h in doc["handoffs"]], ["update_page", "summarise_meeting"])

    def test_a_series_page_has_its_meetings(self):
        self.seed("full")
        doc = self.page(SEED_SERIES)
        self.assertIn("series", doc["blocks"])
        self.assertIn("meetings", doc["blocks"])
        self.assertNotIn("topics", doc["blocks"])
        self.assertEqual([(m["date"], m["status"]) for m in doc["meetings"]],
                         [("2026-12-02", "held")])

    def test_a_person_page_without_milestones_or_series_blocks(self):
        self.seed("full")
        doc = self.page("sam-roe")
        for absent in ("milestones", "series", "meetings", "topics", "evidence", "children"):
            self.assertNotIn(absent, doc["blocks"])
        self.assertEqual(doc["handoffs"], [{"key": "update_page",
                                            "label": "Ask the session to update this page"}])

    def test_a_perf_review_offers_its_handoff_only_where_reviews_exist(self):
        self.seed("full")
        keys = [h["key"] for h in self.page("review-example")["handoffs"]]
        self.assertEqual(keys, ["update_page", "draft_review"])

    def test_every_list_key_is_present_whatever_the_blocks(self):
        self.seed("minimal")
        doc = self.page("project-x")
        for key in ("chain", "children", "backlinks", "topics", "meetings", "segments", "actions",
                    "handoffs", "facts"):
            self.assertIsInstance(doc[key], list, key)
        self.assertIsNone(doc["series"])
        self.assertIsNone(doc["evidence"])
        self.assertEqual([a["key"] for a in doc["actions"]],
                         ["done", "status", "next", "due", "attention"])

    def test_the_facts_wording_at_two_clocks(self):
        self.seed("minimal")
        facts = lambda doc: {f["key"]: f["value"] for f in doc["facts"]}   # noqa: E731
        a = facts(self.page("project-x"))
        self.assertEqual(a["next"], "draft the plan")
        self.assertEqual(a["due"], "2026-12-20 (in 11d)")
        self.assertEqual(a["milestones"], "1 of 3 done")
        self.assertEqual(a["activity"], "2026-12-01 · 8d ago (created)")
        b = facts(self.page("project-x", extra={"BRAIN_TODAY": "2026-12-21"}))
        self.assertEqual(b["due"], "2026-12-20 (1d ago)")
        c = facts(self.page("project-x", extra={"BRAIN_TODAY": "2026-12-20"}))
        self.assertEqual(c["due"], "2026-12-20 (today)")

    def test_quiet_is_a_fact_only_when_over_its_threshold(self):
        self.seed("minimal")
        self.assertNotIn("quiet", {f["key"] for f in self.page("project-x")["facts"]})
        late = self.page("project-x", extra={"BRAIN_TODAY": "2027-02-01"})
        quiet = next(f["value"] for f in late["facts"] if f["key"] == "quiet")
        self.assertRegex(quiet, r"^\d+d, over the \d+d threshold$")
        self.assertTrue(late["page"]["quiet"]["over"])

    def test_activity_says_yesterday(self):
        self.seed("minimal")
        doc = self.page("project-x", extra={"BRAIN_TODAY": "2026-12-02"})
        self.assertEqual(next(f["value"] for f in doc["facts"] if f["key"] == "activity"),
                         "2026-12-01 · yesterday (created)")


if __name__ == "__main__":
    unittest.main()

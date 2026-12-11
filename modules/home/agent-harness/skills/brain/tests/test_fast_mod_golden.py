"""Fast tier: the one golden the herdr mod's render snapshots need that no
contract test writes: `brain day --json` of the `minimal` profile, whose Today
has no meetings part (design v21 §2.9: the mod renders a store without series
from this document). Regenerate with BRAIN_UPDATE_GOLDEN=1."""

from __future__ import annotations

import json
import os
import shutil

import schemacheck
from fixture import HERE, SKILL
from workload import WorkloadCase, write_profile

GOLDEN = HERE / "golden"


class DayMinimal(WorkloadCase):
    def test_the_minimal_profiles_day_matches_its_golden_and_the_schema(self):
        store = self.sb.root / "minimal"
        shutil.copytree(self.store, store)
        write_profile(store, "minimal")
        code, out, err = self.inproc("day", "--json", extra={"BRAIN_DIR": str(store)})
        self.assertEqual(code, 0, err)
        doc = json.loads(out)
        schema = json.loads((SKILL / "schemas" / "brain.day.v1.json").read_text(encoding="utf-8"))
        self.assertEqual(schemacheck.check(doc, schema), [])
        text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
        for s in sorted({str(store.resolve()), str(store)}, key=len, reverse=True):
            text = text.replace(s, "<store>")
        norm = json.loads(text)
        norm["generated_at"] = "<generated_at>"
        path = GOLDEN / "day-minimal.json"
        if os.environ.get("BRAIN_UPDATE_GOLDEN") == "1":
            path.write_text(json.dumps(norm, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        self.assertTrue(path.exists(), f"{path}: missing (BRAIN_UPDATE_GOLDEN=1 writes it)")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), norm)

    def test_a_store_without_series_has_no_meetings_in_its_day(self):
        store = self.sb.root / "minimal"
        shutil.copytree(self.store, store)
        write_profile(store, "minimal")
        code, out, err = self.inproc("day", "--json", extra={"BRAIN_DIR": str(store)})
        self.assertEqual(code, 0, err)
        doc = json.loads(out)
        self.assertEqual(doc["sections"]["meetings"], [])
        self.assertEqual(doc["sections"]["prepare"], [])

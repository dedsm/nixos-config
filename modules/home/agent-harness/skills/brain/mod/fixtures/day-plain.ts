// Generated: a byte copy of tests/golden/day-plain.json (a plugin's test may
// import only code files from its own folder). test_fast_mod.py keeps them equal.
export default {
  "schema": "brain.day/1",
  "date": "2026-12-09",
  "generated_at": "<generated_at>",
  "store": {
    "path": "<store>",
    "version": 19,
    "cli_version": 20
  },
  "config": {
    "ok": true,
    "errors": []
  },
  "sources": {
    "dstask": {
      "state": "ok",
      "detail": null
    },
    "git": {
      "state": "ok",
      "detail": null
    },
    "clock": {
      "state": "ok",
      "kind": "activity",
      "detail": null
    },
    "encryption": {
      "state": "plain",
      "detail": "not encrypted"
    },
    "remote": {
      "state": "off",
      "detail": null,
      "fetched_at": null,
      "behind": null,
      "ahead": null
    }
  },
  "limits": [],
  "summary": {
    "overdue": 0,
    "owed": 0,
    "owed_alert": 0,
    "due_lead": 0,
    "due_soon": 0,
    "meetings_today": 0,
    "quiet": 0,
    "waiting": 0,
    "blocked": 0,
    "unscheduled": 0,
    "sensitive": 0,
    "over_limits": [],
    "first_pick": null,
    "more": {
      "overdue": 0,
      "owed_alert": 0,
      "due_lead": 0,
      "meeting_today": 0,
      "focus": 0,
      "owed": 0,
      "due_soon": 0,
      "quiet": 0
    },
    "balance": {
      "deep_on": [],
      "others_quiet": 0,
      "owed_alert": 0,
      "line": null
    },
    "line": "nothing pending"
  },
  "pick": [],
  "sections": {
    "overdue": [],
    "owed": [],
    "due_soon": [],
    "meetings": [],
    "prepare": [],
    "in_flight": [],
    "quiet": [],
    "waiting": [],
    "blocked": [],
    "horizon": [],
    "unscheduled": []
  },
  "tokens": [
    {
      "key": "version_drift",
      "class": "store",
      "count": 1,
      "detail": "store v19 < cli v20 — run brain sync",
      "remedy": "run `brain sync`"
    },
    {
      "key": "hooks",
      "class": "store",
      "count": 1,
      "detail": "commit gate not installed — run brain hooks --install",
      "remedy": "run `brain hooks --install`"
    },
    {
      "key": "encryption",
      "class": "store",
      "count": 1,
      "detail": "store is not encrypted (plain): v20 stores are — create a store with `brain init` and move the content into it ('Moving a store' in <templates>/.agents/rules/moving-a-store.md)",
      "remedy": "move it into a new store (the manual's 'Moving a store')"
    }
  ]
}

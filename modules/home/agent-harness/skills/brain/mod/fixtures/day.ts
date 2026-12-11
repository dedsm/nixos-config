// Generated: a byte copy of tests/golden/day.json (a plugin's test may import
// only code files from its own folder). test_fast_mod.py keeps them equal.
export default {
  "schema": "brain.day/1",
  "date": "2026-12-09",
  "generated_at": "<generated_at>",
  "store": {
    "path": "<store>",
    "version": 20,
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
      "state": "ok",
      "detail": "unlocked"
    },
    "remote": {
      "state": "off",
      "detail": null,
      "fetched_at": null,
      "behind": null,
      "ahead": null
    }
  },
  "limits": [
    {
      "key": "active",
      "count": 3,
      "max": 1,
      "over": true,
      "items": [
        "projects/o1.md",
        "projects/q1.md",
        "projects/s1.md"
      ]
    }
  ],
  "summary": {
    "overdue": 1,
    "owed": 2,
    "owed_alert": 1,
    "due_lead": 1,
    "due_soon": 1,
    "meetings_today": 0,
    "quiet": 1,
    "waiting": 1,
    "blocked": 1,
    "unscheduled": 1,
    "sensitive": 0,
    "over_limits": [
      "active"
    ],
    "first_pick": "projects/o1.md",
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
      "deep_on": [
        "projects/o1.md",
        "projects/s1.md"
      ],
      "others_quiet": 1,
      "owed_alert": 1,
      "line": "deep on o1, s1 (active 8d ago) · 1 other counted page quiet · 1 owed past 3d"
    },
    "line": "active 3/1 ⚠ · 1 overdue · 2 owed ⚠ · 1 due soon · 1 quiet · next: agree scope"
  },
  "pick": [
    {
      "rank": 1,
      "reason": "overdue",
      "item": {
        "type": "page",
        "id": "projects/o1.md",
        "path": "projects/o1.md",
        "title": "Example overdue",
        "kind": "project",
        "status": "active",
        "attention": "focus",
        "next": "agree scope",
        "people": [],
        "date": "2026-12-05",
        "days_until": -4,
        "age_days": null,
        "quiet_days": 8,
        "quiet_threshold": 21,
        "threshold_source": "default",
        "next_milestone": null,
        "task": null,
        "sensitive": false,
        "flags": [
          "overdue",
          "focus",
          "over_limit"
        ]
      }
    },
    {
      "rank": 2,
      "reason": "owed_alert",
      "item": {
        "type": "task",
        "id": "dstask:u1",
        "path": null,
        "title": "port guarantees",
        "kind": null,
        "status": "pending",
        "attention": null,
        "next": null,
        "people": [
          "pat-doe"
        ],
        "date": null,
        "days_until": null,
        "age_days": 8,
        "quiet_days": null,
        "quiet_threshold": null,
        "threshold_source": null,
        "next_milestone": null,
        "task": {
          "uuid": "u1",
          "id": 1,
          "tags": [
            "owed",
            "pat-doe"
          ],
          "project": "",
          "priority": "P1"
        },
        "sensitive": false,
        "flags": [
          "owed_alert"
        ]
      }
    },
    {
      "rank": 3,
      "reason": "due_lead",
      "item": {
        "type": "page",
        "id": "projects/s1.md",
        "path": "projects/s1.md",
        "title": "Example due soon",
        "kind": "project",
        "status": "active",
        "attention": null,
        "next": null,
        "people": [],
        "date": "2026-12-11",
        "days_until": 2,
        "age_days": null,
        "quiet_days": 8,
        "quiet_threshold": 21,
        "threshold_source": "default",
        "next_milestone": null,
        "task": null,
        "sensitive": false,
        "flags": [
          "in_lead",
          "in_window",
          "over_limit"
        ]
      }
    },
    {
      "rank": 4,
      "reason": "owed",
      "item": {
        "type": "task",
        "id": "dstask:u3",
        "path": null,
        "title": "follow up",
        "kind": null,
        "status": "pending",
        "attention": null,
        "next": null,
        "people": [],
        "date": null,
        "days_until": null,
        "age_days": 1,
        "quiet_days": null,
        "quiet_threshold": null,
        "threshold_source": null,
        "next_milestone": null,
        "task": {
          "uuid": "u3",
          "id": 3,
          "tags": [
            "owed"
          ],
          "project": "",
          "priority": "P2"
        },
        "sensitive": false,
        "flags": []
      }
    },
    {
      "rank": 5,
      "reason": "quiet",
      "item": {
        "type": "page",
        "id": "projects/q1.md",
        "path": "projects/q1.md",
        "title": "Example quiet",
        "kind": "project",
        "status": "active",
        "attention": null,
        "next": null,
        "people": [],
        "date": null,
        "days_until": null,
        "age_days": null,
        "quiet_days": 69,
        "quiet_threshold": 21,
        "threshold_source": "default",
        "next_milestone": null,
        "task": null,
        "sensitive": false,
        "flags": [
          "over_threshold",
          "over_limit"
        ]
      }
    }
  ],
  "sections": {
    "overdue": [
      {
        "type": "page",
        "id": "projects/o1.md",
        "path": "projects/o1.md",
        "title": "Example overdue",
        "kind": "project",
        "status": "active",
        "attention": "focus",
        "next": "agree scope",
        "people": [],
        "date": "2026-12-05",
        "days_until": -4,
        "age_days": null,
        "quiet_days": 8,
        "quiet_threshold": 21,
        "threshold_source": "default",
        "next_milestone": null,
        "task": null,
        "sensitive": false,
        "flags": [
          "overdue",
          "focus",
          "over_limit"
        ]
      }
    ],
    "owed": [
      {
        "type": "task",
        "id": "dstask:u1",
        "path": null,
        "title": "port guarantees",
        "kind": null,
        "status": "pending",
        "attention": null,
        "next": null,
        "people": [
          "pat-doe"
        ],
        "date": null,
        "days_until": null,
        "age_days": 8,
        "quiet_days": null,
        "quiet_threshold": null,
        "threshold_source": null,
        "next_milestone": null,
        "task": {
          "uuid": "u1",
          "id": 1,
          "tags": [
            "owed",
            "pat-doe"
          ],
          "project": "",
          "priority": "P1"
        },
        "sensitive": false,
        "flags": [
          "owed_alert"
        ]
      },
      {
        "type": "task",
        "id": "dstask:u3",
        "path": null,
        "title": "follow up",
        "kind": null,
        "status": "pending",
        "attention": null,
        "next": null,
        "people": [],
        "date": null,
        "days_until": null,
        "age_days": 1,
        "quiet_days": null,
        "quiet_threshold": null,
        "threshold_source": null,
        "next_milestone": null,
        "task": {
          "uuid": "u3",
          "id": 3,
          "tags": [
            "owed"
          ],
          "project": "",
          "priority": "P2"
        },
        "sensitive": false,
        "flags": []
      }
    ],
    "due_soon": [
      {
        "type": "page",
        "id": "projects/s1.md",
        "path": "projects/s1.md",
        "title": "Example due soon",
        "kind": "project",
        "status": "active",
        "attention": null,
        "next": null,
        "people": [],
        "date": "2026-12-11",
        "days_until": 2,
        "age_days": null,
        "quiet_days": 8,
        "quiet_threshold": 21,
        "threshold_source": "default",
        "next_milestone": null,
        "task": null,
        "sensitive": false,
        "flags": [
          "in_lead",
          "in_window",
          "over_limit"
        ]
      }
    ],
    "meetings": [],
    "prepare": [],
    "in_flight": [
      {
        "type": "page",
        "id": "projects/o1.md",
        "path": "projects/o1.md",
        "title": "Example overdue",
        "kind": "project",
        "status": "active",
        "attention": "focus",
        "next": "agree scope",
        "people": [],
        "date": null,
        "days_until": null,
        "age_days": null,
        "quiet_days": 8,
        "quiet_threshold": 21,
        "threshold_source": "default",
        "next_milestone": null,
        "task": null,
        "sensitive": false,
        "flags": [
          "focus",
          "over_limit"
        ]
      },
      {
        "type": "page",
        "id": "projects/q1.md",
        "path": "projects/q1.md",
        "title": "Example quiet",
        "kind": "project",
        "status": "active",
        "attention": null,
        "next": null,
        "people": [],
        "date": null,
        "days_until": null,
        "age_days": null,
        "quiet_days": 69,
        "quiet_threshold": 21,
        "threshold_source": "default",
        "next_milestone": null,
        "task": null,
        "sensitive": false,
        "flags": [
          "over_limit"
        ]
      },
      {
        "type": "page",
        "id": "projects/s1.md",
        "path": "projects/s1.md",
        "title": "Example due soon",
        "kind": "project",
        "status": "active",
        "attention": null,
        "next": null,
        "people": [],
        "date": null,
        "days_until": null,
        "age_days": null,
        "quiet_days": 8,
        "quiet_threshold": 21,
        "threshold_source": "default",
        "next_milestone": null,
        "task": null,
        "sensitive": false,
        "flags": [
          "over_limit"
        ]
      }
    ],
    "quiet": [
      {
        "type": "page",
        "id": "projects/q1.md",
        "path": "projects/q1.md",
        "title": "Example quiet",
        "kind": "project",
        "status": "active",
        "attention": null,
        "next": null,
        "people": [],
        "date": null,
        "days_until": null,
        "age_days": null,
        "quiet_days": 69,
        "quiet_threshold": 21,
        "threshold_source": "default",
        "next_milestone": null,
        "task": null,
        "sensitive": false,
        "flags": [
          "over_threshold",
          "over_limit"
        ]
      },
      {
        "type": "page",
        "id": "goals/q1.md",
        "path": "goals/q1.md",
        "title": "Example quarter goal",
        "kind": "goal",
        "status": "active",
        "attention": null,
        "next": null,
        "people": [],
        "date": null,
        "days_until": null,
        "age_days": null,
        "quiet_days": 8,
        "quiet_threshold": null,
        "threshold_source": null,
        "next_milestone": null,
        "task": null,
        "sensitive": false,
        "flags": [
          "orphaned"
        ]
      }
    ],
    "waiting": [
      {
        "type": "task",
        "id": "dstask:u2",
        "path": null,
        "title": "estimate",
        "kind": null,
        "status": "pending",
        "attention": null,
        "next": null,
        "people": [
          "pat-doe"
        ],
        "date": null,
        "days_until": null,
        "age_days": 6,
        "quiet_days": null,
        "quiet_threshold": null,
        "threshold_source": null,
        "next_milestone": null,
        "task": {
          "uuid": "u2",
          "id": 2,
          "tags": [
            "waiting",
            "pat-doe"
          ],
          "project": "",
          "priority": "P2"
        },
        "sensitive": false,
        "flags": []
      }
    ],
    "blocked": [
      {
        "type": "page",
        "id": "projects/w1.md",
        "path": "projects/w1.md",
        "title": "Example waiting-on-nothing",
        "kind": "project",
        "status": "blocked",
        "attention": null,
        "next": null,
        "people": [],
        "date": null,
        "days_until": null,
        "age_days": null,
        "quiet_days": 8,
        "quiet_threshold": 0,
        "threshold_source": "default",
        "next_milestone": null,
        "task": null,
        "sensitive": false,
        "flags": [
          "blocked"
        ]
      }
    ],
    "horizon": [
      {
        "type": "page",
        "id": "goals/y1.md",
        "path": "goals/y1.md",
        "title": "Example year goal",
        "kind": "goal",
        "status": "active",
        "attention": null,
        "next": null,
        "people": [],
        "date": "2027-06-30",
        "days_until": 203,
        "age_days": null,
        "quiet_days": null,
        "quiet_threshold": null,
        "threshold_source": null,
        "next_milestone": {
          "date": "2027-01-15",
          "text": "first cut"
        },
        "task": null,
        "sensitive": false,
        "flags": []
      }
    ],
    "unscheduled": [
      {
        "type": "page",
        "id": "projects/u1.md",
        "path": "projects/u1.md",
        "title": "Example unscheduled",
        "kind": "project",
        "status": "planned",
        "attention": null,
        "next": null,
        "people": [],
        "date": null,
        "days_until": null,
        "age_days": null,
        "quiet_days": null,
        "quiet_threshold": null,
        "threshold_source": null,
        "next_milestone": null,
        "task": null,
        "sensitive": false,
        "flags": [
          "unscheduled"
        ]
      }
    ]
  },
  "tokens": [
    {
      "key": "overdue",
      "class": "workload",
      "count": 1,
      "detail": "1 overdue",
      "remedy": "re-date it or finish it: brain day"
    },
    {
      "key": "quiet",
      "class": "workload",
      "count": 1,
      "detail": "1 gone quiet",
      "remedy": "touch it or park it: brain set <page> status planned"
    },
    {
      "key": "goals",
      "class": "workload",
      "count": 1,
      "detail": "1 goal(s) orphaned",
      "remedy": "give the goal live work or re-plan it: brain review"
    },
    {
      "key": "owed",
      "class": "workload",
      "count": 1,
      "detail": "1 owed, oldest 8d",
      "remedy": "answer or renegotiate it: brain day"
    },
    {
      "key": "due_soon",
      "class": "workload",
      "count": 1,
      "detail": "1 due soon",
      "remedy": "plan it: brain day"
    },
    {
      "key": "limit",
      "class": "workload",
      "count": 1,
      "detail": "active 3>1",
      "remedy": "park one: brain set <page> status planned"
    },
    {
      "key": "dstask_unmatched",
      "class": "store",
      "count": 1,
      "detail": "1 open task(s) carry no person tag: follow up",
      "remedy": "add the person's tag: dstask <id> modify +<tag>"
    }
  ]
}

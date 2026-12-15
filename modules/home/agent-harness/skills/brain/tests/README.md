# brain CLI tests

Run them with the parallel runner, from `skills/brain/`:

```sh
python3 tests/prun.py test_fast_day test_slow_commit   # what you touched
python3 tests/prun.py --fast                           # the fast tier
python3 tests/prun.py                                  # everything, before committing
```

The Nix checks are `nix build .#checks.<system>.brain` (everything) and
`.#checks.<system>.brain-fast`; a system rebuild runs no test.

Every new test follows "Writing tests" in `docs/brain-skill.md`: in-process
unless it tests the CLI boundary, stores from `Sandbox.mkstore`'s templates
(built once per run under the runner), every program through the fixture, no
sleeps, each behaviour tested once (cases of one shape as a `subTest`
table, a slow store's checks as a scenario of named `subTest`s), parallel-safe,
within its tier's time budget; every `--json` output is checked against its
schema by the fixture, and goldens go through `fixture.assert_golden`.
`test_fast_suite_rules.py` enforces what a scan can check.

Time budgets are judged on a test's CPU time, which still moves with the
machine's load (clock speeds, shared cores), so an over-budget test is a
warning. `--strict-budget` (fail the run on one) is for a run on an idle
machine while tuning a test; no Nix check passes it.

# Spec files and checks

All of them live in the run directory. Prose follows `language.artifacts`.

## spec.md

```markdown
# Spec: <title>

## Behaviour
<What the system does after the change, by rule. Inputs, outputs, errors and limits. No file plan.>

## Criteria
### AC1: <short name>
- Given / When / Then: <one per case>
- Proof: `<test file>`, "<test name>"
- Breaks if: <the realistic bug this test notices>

## Not covered
<What no test proves, and why.>
```

`Breaks if` is the test of the test: if you cannot name the bug, delete the test.

## spec.json

```json
{
  "criteria": [
    { "id": "AC1", "tests": ["test/orders_test.py"], "run": "pytest test/orders_test.py -k total", "red_match": "assert 0 == 100" },
    { "id": "AC2", "tests": ["test/orders_test.py"], "run": "pytest test/orders_test.py -k legacy", "guard": "existing behaviour that must not change" },
    { "id": "AC3", "manual": "Depends on the bank's sandbox. Steps: …" }
  ]
}
```

- `browser`, only in runs with a `qa` stage (`state.json` → `stages`), and then in every criterion: `true` when a person would see its result on a screen, `false` when not. QA checks those in the app, besides their test. One that only a screen can prove is `manual` with `browser: true`.

- Every `AC` of the brief appears once. `tests` are paths relative to the worktree; they get locked when the stage ends, together with this file.
- `run` executes only that criterion's tests, from the worktree root, without watch mode or prompts.
- `red_match` is text you expect in the failure output, written before running it. Prefer the assertion's message. A "not found" error is valid only when the module or route is new.
- `guard` is for behaviour that already works. It must pass before and after.

## mutations.json

```json
[{ "ac": "AC1", "file": "src/orders.py", "old": "if total > limit:", "new": "if total >= limit:", "why": "limit off by one" }]
```

`old` must appear exactly once in the file; include neighbouring text if needed. Every automated criterion needs at least one. One already noticed is not run again while its file, the criterion's `tests` and its `run` are the same: list in `tests` every test file that `run` uses.

## Checks

```
python3 <konstruct.py> check red --run <run>      # before the code: each test fails showing red_match
python3 <konstruct.py> check green --run <run>    # after the code: criteria and gate commands pass
python3 <konstruct.py> check mutate --run <run>   # breaks the code, runs the test, restores the file
python3 <konstruct.py> check qa --run <run>       # opens the app and runs QA's checks.js in a browser; --only AC3 AC9 repeats just those
```

They print `ok`, the failures and the path with the details. Slow suites outlast a foreground command: run them in the background and wait. One check at a time. A command that fails before running any test is tried once more by itself. A check that was killed goes on where it was. Never edit files while `mutate` runs, and never write a `check-*.json` by hand.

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
<What no test can prove, and why. A case nobody has decided: what happens now, and who would notice. The reviewers examine each one.>

## Round <n>
<Only on a repair round, one per round: what the builder must do now, by finding.>
1. <Who found it, `path:line` and what goes wrong, with its case.> → <The behaviour it must have.> Proof: `AC2`, "<test name>", or what must be seen when no test can show it.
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

- Every `AC` of the brief appears once. `tests` are paths relative to the worktree; they get locked when the stage ends, together with this file. Name in them also a test, helper or fixture that git ignores and `run` reads: the checks do not notice a change in one that no criterion names. Never a file that a command rewrites (a database, a cache, a build output): locked, it would keep `build` from closing.
- `run` executes only the tests of the criteria that have it, from the worktree root, without watch mode or prompts. One that must fail has a `run` of its own: in a shared one, the failure of another test would pass for its own. The `guard` ones whose tests need the same slow start (an app, a container, a framework) share one `run`, which then executes once: it names their test files whole, because a name filter that matches nothing goes unnoticed next to others that do. A `guard` in a file that also has a test that must fail keeps a `run` of its own. A `run` whose runner says it ran no test is refused.
- `red_match` is text you expect in the failure output, written before running it. Prefer the assertion's message. A "not found" error is valid only when the module or route is new.
- `guard` is for behaviour that already works. It must pass before and after.

## Checks

```
python3 <konstruct.py> check red --run <run>      # before the code: each test fails showing red_match
python3 <konstruct.py> check green --run <run>    # after the code: criteria and gate commands pass
python3 <konstruct.py> check qa --run <run>       # opens the app and runs QA's checks.js in a browser; --only AC3 AC9 repeats just those
```

They print `ok`, the failures and the path with the details. Slow suites outlast a foreground command: run them in the background and wait. One check at a time. A command that fails before running any test is tried once more by itself. `red` and `green` do not repeat a criterion that already passed over the same code, tests and `run`. `red` also takes a `guard` that passed the last `green` with the same `run`, own tests and contracts, whatever else changed (`inherited`); `green` runs it again. `reused` counts both. Never edit files while a check runs, and never write a `check-*.json` by hand.

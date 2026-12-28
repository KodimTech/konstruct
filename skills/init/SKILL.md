---
name: init
description: Sets up a repository for konstruct. Detects stack, commands, tests, conventions and tracker from evidence, interviews the user about what agents may do, language per action and when a person must review, builds the graphify code graph and writes .konstruct/. Use before the first konstruct run in a repo, or to refresh or change that setup, the client and project of a repo, or the bot of Orca that is told when a worktree is deleted.
argument-hint: "[what to change]"
---

# konstruct init

Writes the contract that every konstruct agent works from. A wrong detection poisons all later runs, so nothing is written without evidence or an answer.

| File | Content |
| --- | --- |
| `.konstruct/config.json` | Commands, permissions, languages, tracker, review rules and limits |
| `.konstruct/stack.md` | Stack and versions, each with evidence |
| `.konstruct/running.md` | How to bring up a new worktree and the app, proven by a trial |
| `.konstruct/conventions.md` | Layers and patterns, each with its rule and an exemplar file |
| `.konstruct/testing.md` | Test kinds, location, naming, helpers and one real exemplar per kind |

The user asked for: $ARGUMENTS

## Steps

1. **State.** Only the client and project or the bot of Orca to change → do that part of round 5 of `references/interview.md` and stop. Not a git repository → stop. Work in the main checkout, never in a linked worktree. `.konstruct/config.json` exists → this is an update: keep every recorded answer, detect again, show what drifted and ask only about that or about what the user asked to change. Never overwrite a document that a person edited: propose the change.
2. **Existing docs.** Read `AGENTS.md`, `CLAUDE.md`, the files they link and the headings of `docs/`. What they already state gets linked, not copied. `.shipit/` exists → import it as `references/detection.md` says.
3. **Graph** (required: without graphify, init stops), then **detection**, following `references/detection.md`. Use the graph as `${CLAUDE_PLUGIN_ROOT}/skills/run/references/code-map.md` says to find layers and exemplars, and confirm each one in source.
4. **Interview**, following `references/interview.md`. Where the references say `<plugin>`, use `${CLAUDE_PLUGIN_ROOT}`.
5. **Write.** The config from `assets/config.json` with all its keys; the documents short, one fact or rule per line with its `path:line`. A convention needs at least two files that follow it. Files disagree → write down both and which one is newer, or ask.
6. **Check.** `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/konstruct.py" config --repo .` must return `ok` and the path of the graph. It also keeps the folders in `repo.local_only` out of git on this machine. Every path you cited exists. `unknown[]` matches what you could not determine.
7. **Trial**, following "The trial" in `references/detection.md`, only with the yes from the interview. Then write `running.md`.
8. **Report**, in `language.chat`: what was detected and imported, which Shipit rules were not carried over and why, graphify's version and the size of the graph, commands with their exit code, the trial step by step (or that nobody proved the worktree, if there was none), every permission with its yes or no, when human review is forced and, prominently, everything in `unknown[]`. The user chose to share `.konstruct/` → remind them to commit it; do not commit it yourself. They chose not to → say that it lives only on this machine. Next: `/konstruct:run <ticket>`.

## Limits

- Never write a secret, and never print the content of an ignored file.
- Install only graphify and, with browser QA, Playwright with its headless Chromium, each after a yes; upgrading graphify needs no question. No product code, commits, pushes or tracker writes. Never start, seed, migrate or drop anything outside the trial.
- `ponytail` is a required plugin. `ponytail:ponytail-review` missing from the session → say `claude plugin install ponytail@ponytail`.

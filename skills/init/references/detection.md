# Detection

Evidence is `path:line`, or a command with its exit code. No evidence → `unknown`, and the key goes in `unknown[]`. Never fill a gap with what other repos usually do.

| What | Where, by authority | Notes |
| --- | --- | --- |
| Base branch, remote | `git symbolic-ref refs/remotes/<remote>/HEAD`, `git remote` | No remote → `remote: null` |
| Languages, frameworks, versions | manifests, lockfiles, version files | A framework comes from a declared dependency, never from a folder name |
| Commands | CI config → task runner (`package.json` scripts, `Makefile`, `Rakefile`…) → `bin/` | A README is a candidate to verify, not a source |
| Tests | dependency plus CI invocation; count real files for location and naming | One exemplar per kind (unit, request, component, e2e…) |
| Layers | folders in the source root with two or more files and a role name | One exemplar each: the most representative file, not the largest |
| Branch and commit style | last 50 subjects and 30 remote branches | No clear majority → `unknown`, and ask |
| Tracker | connected MCP, issue IDs in branches and commits, issue templates | A connected MCP outranks a pattern: `ENG-12` can be Linear, Jira or Plane |
| Tracker states | the project's real states | Exact names for in progress and in review |
| Sensitive paths | folders and files of auth, permissions, payments, personal data, infrastructure | Added to the template's list. Patterns ignore case and `*` crosses folders. `**/*auth*` also catches `authors`: narrow it if the repo has them |
| Files a new worktree lacks | ignored files that setup or tests read (`.env*`, keys) | Names only: never open or print them |
| Worktree setup | frozen install per lockfile, plus database preparation if tests need it | Must not rewrite a lockfile or start a server |

## Verifying commands

Run each candidate from the root. `test_one` keeps `{path}` as placeholder and is tried with a real test. A command that will be in `gate` runs for real once, after telling the user, because a gate that already fails on the base would block every run. Exit 0 → write it. Otherwise → `null`, `unknown[]` and the reason in the report. Never run anything that deploys, seeds or drops data.

## Graph

Every agent finds code through [graphify](https://github.com/Graphify-Labs/graphify), so it is required. Settle it before anything else:

1. `graphify --version` fails → say in one line that it is a local map of the code that agents query to find where to change it, and that konstruct keeps it at its latest version, and ask to install it: `uv tool install graphifyy`, or `pipx install graphifyy` without uv. Only that name, with double `y`, is the official package. The user says no, or has neither installer → stop here, write nothing and give the command.
2. Installed → `uv tool upgrade graphifyy`, or `pipx upgrade graphifyy` if pipx installed it. No question: the user already chose to stay on the latest. Its next use also updates graphify's own skill in the user's assistants. It fails → continue with the installed one and report it.
3. `graphify update .` in the main checkout: code only, no model cost. Never in a linked worktree.
4. Prove it: `graphify query "<name of a real function or class of this repo>"` returns that symbol with its `src=`. It does not → report which languages are missing from the graph.

`konstruct.py config` upgrades it again before every run and keeps `graphify-out/` out of git unless the team commits it. Each run builds its own graph from its worktree.

## Importing `.shipit/`

`.shipit/config.json` exists → read it as recorded answers, tell the user what was reused, and ask only what is missing, plus every permission. Never edit or delete `.shipit/`.

| Shipit | konstruct |
| --- | --- |
| `repo.default_branch`, `repo.remote` | same |
| `language.plan` | `language.chat`, `language.artifacts` |
| `language.task` | `language.tracker` |
| `language.pr`, `language.code` | same; `commit` starts as `en` |
| `commands.*` | same keys, verified again |
| `tracker.adapter`, `workspace`, `create.project` | `tracker.adapter`, `workspace`, `project` |
| `handoff.allow`: `push`, `pr_ready`, `thread_replies`, `tracker_status`, `tracker_comment`, `issue_create` | same names in `allow`, as preselection only: the user still answers each one |
| `handoff.allow`: `pr_body` | `pr`, same condition |
| `worktree.setup`, `worktree.link` | `worktree.setup`, `worktree.copy` |
| `stack.md`, `conventions.md`, `rules/**` | source for the three documents; check that each exemplar still exists |
| `product/**`, `design-system.md` | not imported |

Go through `rules/**`, `conventions.md` and the verified commands of `stack.md` one rule at a time. Each one ends up in the new documents or in the report under "Not carried over", with its reason: false today, or already stated in a document you link. Shorter wording is fine; a rule that vanishes without a word is not. The user may delete `.shipit/` trusting that everything was moved.

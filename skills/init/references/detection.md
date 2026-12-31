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
| Worktree setup | frozen install per lockfile, plus database preparation if tests need it | Must not rewrite a lockfile or start a server, and must work when run twice: a run that stopped before its first stage repeats it |
| Worktree teardown | what the setup creates outside the worktree, normally databases | Runs inside the worktree before it is removed. Must work when there is nothing left to drop (`dropdb --if-exists`), and only touch names that belong to that worktree. Its folder is named after the ticket, and another repo may have one with the same name (`shop/SHOP-1`, `web/SHOP-1`): the names it drops carry the name of the repo too (`shop_SHOP-1`), also the project of `docker compose` (`-p`). It runs from a session of any repo, by itself when its PR is merged or by hand with `clean --run`, and never sees what that session exports, such as `DATABASE_URL`: only `PATH`, `HOME` and the like. That `PATH` has no folder of a repo with a contract (`.konstruct/config.json`) or with a konstruct run, nor of any linked worktree, whoever made it, nor a relative one; its own are out too. Call the programs of the repo by their path from the worktree (`bin/rails`, `node_modules/.bin/prisma`), never by name. What it needs comes from a file of the worktree or from its folder name, plus the name of the repo. No default for a value that may be missing, neither in the command (`${DATABASE_URL:-shop_development}`) nor in what it calls: without `DATABASE_URL`, `bin/rails db:drop` drops the development database of `config/database.yml` and ends well. Make it fail instead (`${DB:?}`), so that the worktree stays and the user is told. Nothing outside → `null` |
| How the app runs | see below | |

## Verifying commands

Run each candidate from the root. `test_one` keeps `{path}` as placeholder and is tried with a real test. A command that will be in `gate` runs for real once, after telling the user, because a gate that already fails on the base would block every run. Exit 0 → write it. Otherwise → `null`, `unknown[]` and the reason in the report. Never run anything that deploys, seeds or drops data.

- **asdf and Ruby**: a test command that installs gems (`bundle install`, `rails new`) makes asdf rebuild its shims, and for a moment every other run on the machine loses `ruby` and `bundle`. Start those commands with `PATH="$(asdf where ruby)/bin:$PATH"; export PATH;`: without the shim there is no rebuild.
- **`limits.parallel`** (1 when missing): how many test commands run at once. Propose 3 only when each execution of `test_one` brings its own database, ports and folders. Tests that share a database → leave it out.

## How the app runs

First what kind of repo it is, because it decides whether a browser can check anything:

| Kind | Evidence | `qa.services` |
| --- | --- | --- |
| No interface: library, CLI, API only | no views, no front framework (`config.api_only`, no `app/views` beyond mailers) | none, `enabled: false` |
| One app: Rails with views, Hotwire or Inertia, Next, Vite with its own worker | one server gives the pages | one |
| API and front in the same repo | two manifests, such as a `Gemfile` and a `package.json` with its own dev server | both, API first |
| Front whose API is another repo | a front with no server code, and an API address in its settings | the API with `repo`, then the front |

A Rails app whose `package.json` only builds assets is one app. The front needs an API and no evidence says which → ask, do not assume a folder next to it.

Each service is `{"name", "run", "url", "repo"}`, in starting order:

- `run`: a foreground command, from the root of the worktree (`cd web && npm run dev` for a subfolder). One that goes to the background does not work.
- `url`: `http://localhost:<port>` and a page that answers without a login. 5xx counts as down.
- `repo`: only for a service of another repo, as a path from the main checkout (`../boost-api`). A run uses that repo's worktree for the same ticket when one exists there; otherwise its main checkout, where a service that already answers is used as it is.
- `{<name>}` in any `run` or `url` is a free port, the same in all of them: `bin/rails server -p {api}`, `VITE_API_URL=http://localhost:{api} npx vite --port {web} --strictPort`. Use it whenever the project lets you, so several tickets can run at once. Look for how the port and the address of the API are read (`vite.config`, settings, CORS): one written in the code → the fixed port, and write in `running.md` with its `path:line` that only one can run at a time.

The browser opens the last service of the list.

Databases, queues and search are not services: they must be up already. Name them in `running.md` with the command that starts them.

**Database.** Find which one each environment uses and whether its name can change per worktree. Tests of two worktrees on one database break each other, and so does a development one when a ticket brings migrations. Propose in `setup` one per worktree with the means the repo already has (`DATABASE_URL`, `TEST_ENV_NUMBER`, an ignored `.env.*.local`), and drop it in `teardown`.

## The other repos of the product

`companions` says how this repo relates to another that changes with it, so a run knows if the ticket is of this repo, of the other or of both. Look for it in CI (a job that reads the other repo or asks for a PR there), in code generation (`codegen`, an OpenAPI file) and in `running.md`'s services with `repo`. Each one is `{"repo", "when", "same_branch", "note", "provides", "env"}`, with only the keys that apply:

- `when`, in the repo that offers: the paths whose change forces a change there, such as `app/graphql/schema.graphql`. Patterns as in `human_review.paths`. As few as possible: each one asks for a PR.
- `note`: what must be done there, in one line (`npm run generate-types` and commit the result).
- `provides`, in the repo that uses: the file of the other one that says what it offers. No such file → leave the companion out, and write in `running.md` where its routes are.
- `env`: the variable with which this repo's commands take the path of that file. Code generation that looks for `../<repo>` does not find it from a worktree: without the variable it may read a server on another branch.
- `same_branch`: only when CI or the team requires the same name.

The other repo has its own contract, written by its own init: say what it should declare about this one, do not write it.

## The trial

`python3 "<plugin>/scripts/konstruct.py" trial --repo . --test '<a real test file>'`, in the background: an install and a cold start take minutes. Without `commands.test_one`, leave `--test` out. It creates a worktree from the base as a run would, copies the files, runs the setup and that test, starts the services until they answer, opens the app in a hidden browser if there is browser QA, and then stops them, runs the teardown and removes the worktree.

`ok: false` → read the step's `output`, fix `config.json` and try again, three times at most:

- `changed_files`: the setup modifies files that git tracks, and every PR would carry them. Change the command, never the repo.
- A service does not answer: a missing ignored file, a database, or something that must be up. The port is taken → ask the user to stop what uses it; never kill it.
- `browser` failed because it is not installed → ask to install it, with the exact command of the answer (about 100 MB, once per machine). It needs Node 20 or later, and leaves Playwright in `~/.konstruct`, never in the repo.
- `teardown` failed → tell the user what it left behind. The trial runs it as every cleanup will, automatic or by hand with `clean --run`: without the variables of this session nor the folders of projects in the `PATH`. It does not find a program or misses a variable → fix the contract, not the session: the path of the program from the worktree (`bin/rails`), or a file that `setup` leaves there with the value. The trial runs the one of the file you are editing; a cleanup runs the one of the last commit of the default branch, as it was fetched, never the one of the main checkout. So a fix counts, also for runs already delivered, once it is merged there and fetched (`git fetch`); with `.konstruct` in `repo.local_only`, no contract in the default branch and none in git in the branch of the main checkout, as soon as the file is saved. Until the contract is in one of those two places, no teardown runs and the worktrees stay.

Still failing → `worktree.setup` or `qa.services` in `unknown[]`, with the reason in the report.

`ok: true` with a `teardown` → check that what `setup` created outside the worktree is gone, such as its database: one with `--if-exists` ends well even when it dropped nothing. Still there → fix the `teardown` as above. Its step took more than 300 `seconds` → the automatic cleanup gives it 5 minutes at most and will cut it every time, although the trial says `ok`: make it faster, or tell the user.

`running.md` says, short: the commands to bring up a worktree by hand, in order, with their time in the trial and its date; what must be up before; ports, and which are fixed and why; the login of the local seeds, only if the repo documents it; the data the seeds lack; and what the worktrees share. The API is another repo → which one, and that a ticket which changes both needs one run in each, the API first.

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
| `commands`: `test_all`, `test_one`, `lint`, `typecheck`, `security`, `build` | same keys, verified again |
| `commands.coverage_gate` | same key, as a candidate for `gate`, with the base branch written in place of `{base}`: konstruct does not fill it |
| `commands.setup` | candidate for `worktree.setup` when that one is `null` |
| `commands.lint_fix` | not imported |
| `tracker.adapter`, `workspace`, `create.project` | `tracker.adapter`, `workspace`, `project` |
| `handoff.allow`: `push`, `pr_ready`, `thread_replies`, `tracker_status`, `tracker_comment`, `issue_create` | same names in `allow`, as preselection only: the user still answers each one |
| `handoff.allow`: `pr_body` | `pr`, same condition |
| `handoff.allow`: `thread_replies` | also `thread_resolve`, same condition: in Shipit it covers both |
| `worktree.setup`, `worktree.link` | `worktree.setup`, `worktree.copy`; a script it calls inside `.shipit/` must be moved, or written again, before the user deletes that folder |
| `worktree.root` | same; `null` when it is the default, which is the same in both |
| `worktree.database` | preselects the answer about databases. Shipit changes `config/database.yml` by itself; here `worktree.setup` must do it |
| `qa.services`: `start`, `cwd` | `qa.services`: `run`, `repo` |
| `qa.serve`, `qa.url` | one service, with its name instead of `{port}` |
| `qa.md` | `running.md`, checked against the code |
| `stack.md`, `conventions.md`, `rules/**` | source for the three documents; check that each exemplar still exists |
| Anything else, such as `product/**`, `docs/**`, `design-system.md`, `glossary.md` or `tech-design.md` | not imported: it is still only in `.shipit/` |

Go through `rules/**`, `conventions.md` and the verified commands of `stack.md` one rule at a time. Each one ends up in the new documents or in the report under "Not carried over", with its reason: false today, or already stated in a document you link. Shorter wording is fine; a rule that vanishes without a word is not. The user may delete `.shipit/` trusting the report, so it also lists every file that was not imported and is only there.

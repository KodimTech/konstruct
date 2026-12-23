---
name: run
description: Takes one existing ticket or issue (ID or URL) to a reviewed pull request, or attends the review comments of an open one (URL), by orchestrating konstruct's subagents - intake, spec writer, builder, security review, code review, browser QA where the repository asks for it, and approver. Use when the user asks to run, build or resume a specific ticket with konstruct, or to attend the comments of a pull request. Not for creating tickets or for ideas without one.
argument-hint: "<ticket ID, URL or markdown file, or pull request URL> [--base <branch>] [comments.md] [language of the replies] [or what to fix after your review]"
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/konstruct.py" *), Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/board.py" *)
---

# konstruct run

Ticket, and maybe the branch to start from, a file of comments or what the user's own review asks for: $ARGUMENTS

You are the coordinator. You dispatch one subagent per stage, record the result and decide the next step. **You never do a stage's work yourself**: no specs, code, reviews or PR from the main thread.

Below, `K <command>` stands for `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/konstruct.py" <command>`. Write it in full every time: shell variables do not survive between calls.

`K` holds the state and the gates. A `refused` answer is a fact about the work, not an obstacle: fix the cause or stop. Never edit the files in the run directory to get past it. 

**Free text never goes inside a command.** Tickets and findings contain backticks and `$(…)`, which the shell would execute. Write the text with the Write tool to a new file, `<run>/messages/<stage>-<n>.txt`, and pass `@<file>`; the script accepts nothing else. In single quotes: the ticket ID, URLs, branches and paths. One of them contains a quote → stop and ask.

Exactly one ticket per run; for several, tell the user to open one session per ticket.

## Start

1. `K config --repo .` It also brings graphify to its latest version; `graphify.not_upgraded` not null → tell the user in one line and continue. No contract → `/konstruct:init` first. `ponytail:ponytail-review` must be among the available skills, and the tracker reachable; `pr` allowed → `gh auth status`. Something missing → stop, with the exact fix.
2. `K start --repo . --ticket '<ID>' --url '<URL>'`. A markdown file as ticket → its name without extension is the ID, there is no `--url`, and intake gets its absolute path. It creates a worktree from the latest commit of the base with its own code graph, and returns `run` (the run directory), `graph`, `setup`, `companions` (the other repos of the product: where their code for this ticket is, their contract and their run) and the state. Several sessions can run at once, one ticket each.
   - `setup` not null → run it inside the worktree, also with `mode: resume`: it had not finished. It fails → stop with its output; once `.konstruct/config.json` is fixed, the same command picks it up.
   - `mode: resume` → continue at the first stage that is not `done`. A stage left `running` may belong to another live session: ask the user before taking it over, then `stage <x> blocked --note @<file>` and start it again.
   - `refused` because the ticket already has an open pull request that no run here delivered → nothing was created. Show it to the user and ask: attend its comments (see `When the pull request is already open`), do the ticket again in a new one (the same command with `--another-pr`), or nothing. Several → they say which.
   - The user wrote `--base <branch>` → add `--base '<branch>'`: the run starts from that branch of the remote, normally the open PR that blocks the ticket, and its PR goes against it. Only the user chooses it. `refused` because the branch does not exist → stop, nothing was created. `refused` because the run already starts from another one → ask: go on with it, without `--base`, or lose its work and begin again: `K clean --run <run>` and the same command with `--restart`. A `--restart` without `--base` starts from the default branch.
   - `prs_not_checked` not null → GitHub could not be asked if the ticket already has a PR: say it in one line and continue.
   - A pull request URL instead of a ticket → `When the pull request is already open`.
3. `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/board.py" start` and give the user the URL it prints.
4. New run, not `adopted`, and `tracker_status` allowed → move the ticket to `tracker.in_progress_state`. Null state → skip it and say so.

## The line

For each stage: `K stage <name> start`, dispatch, wait, check the artifact, then `K stage <name> done …` or `K stage <name> blocked --note @<file>` with the exact blocker. Every `done` takes `--note @<file>` with the `result` the agent returned, as it came: the board shows it as what the stage got. Missing or refused → ask that agent for it again; never write it for them. All with `--run <run>`.

| Stage | Subagent | Then |
| --- | --- | --- |
| `intake` | `konstruct:intake` | `branch --name <branch>`, then `done`. The title comes from the brief. The branch already exists → add `-2`; never delete or reset the old one. A companion with `same_branch` already uses that name → ask instead |
| `spec` | `konstruct:spec-writer`, mode `spec` | `done` |
| `build` | `konstruct:builder` | `done` |
| `verify` | `konstruct:spec-writer`, mode `verify` (a new agent) | `done --verdict approved\|changes` |
| `security`, `review` and `qa` | `konstruct:security-reviewer`, `konstruct:code-reviewer` and `konstruct:qa`, **all in one message**, in parallel | `done --verdict approved\|changes` for each |
| `approve` | `konstruct:approver` | `done --classification safe\|human --pr <url> --reason @<file>`. `--reason` only if it returned any. This puts the tag on the board, its only place |

`qa` only exists when it is in `state.json` → `stages`. Its `start` may answer `done` at once: no criterion shows on a screen, so there is nothing to dispatch. Close each of the three as it returns; QA is the slowest.

Give every subagent: the `companions`, the ticket reference, `<run>`, the worktree, the main checkout, the base commit, the absolute path of `konstruct.py`, and what its definition asks for. The reference files are in `${CLAUDE_PLUGIN_ROOT}/skills/run/references/`: `brief-template.md` for intake, `spec-format.md` for the spec writer, `pr-template.md` for the approver. Give all of them `code-map.md` too, with the `graph` path that `start` returned: it is how they find where to change the code. The script rebuilds that graph when `build` finishes. Pass facts and paths, not your opinion of the work.

Model and effort come from the agent definitions. Do not override them.

## When something asks for changes

Wait for the reviews and QA, then make a single repair with all the findings:

- Code is wrong or insecure, or a criterion is not met in the browser → `repair --to build --reason @<file>`.
- A test is wrong, weak (a mutation survived) or a criterion is missing → `repair --to spec --reason @<file>`.

The reason starts with one plain sentence, in `language.artifacts`: what was found and what it would cause. The board shows it as the history of the run. File names and the detail go below, after a blank line.

Then run the line again from that stage; everything after it is redone, because it was approved for other code. Give the agent the full findings; on re-review, give the round number and the findings the builder disputed, with its reasons.

`repair` refused by the limit → the work is not converging. Stop, show what keeps failing and what each round tried, and let the user decide: another round (`--user-decision @<file>`, with their words), a different scope, or accepting the finding (`K stage <review> start --user-decision @<file>`, pass the decision to the reviewer, and close it with `--accepted @<file>`, one finding per line; it forces human review). A surviving mutation cannot be accepted: `verify` only closes as approved when `check mutate` passes, so offer only the other two.

## When another repo must change too

A run changes one repo. `companions` says how it relates to the others:

- **Intake returns blocked because this repo is not enough** (the API lacks something) or is not the one → give the user the command to run there, `/konstruct:run <ticket>`, and stop. The same ticket, run again here later, continues.
- **`risk` returns `needs`**: what changed here forces a change there. It does not stop this run. At the end tell the user, prominently: which repo, the branch it must use, the `note` and the command. Never start that run yourself.
- They say that it is not needed → `K companion --name '<repo>' --user-decision @<file>`, with their words. Somebody opened that PR by hand → `K companion --name '<repo>' --pr '<url>'`.
- `branch` refused because the other repo already uses another name → use that name.

## When the pull request is already open

In these cases, before anything else, read `${CLAUDE_PLUGIN_ROOT}/skills/run/references/comments.md` and follow the section that applies. Read it again if it is no longer in your context:

- A pull request URL, the user chose to attend one that no run here delivered, or a resumed run is `adopted` and its `intake` is not `done` → `Somebody else's PR`.
- The run is `done`, or `ask` is true in its state → `Comments on a delivered PR`.
- The run is `done` and the user says what to fix after their own review, or it is `human`, not `adopted`, and has no `guide.json` → `The user's own review`.

## When to stop and ask

Besides the questions that the steps above and `comments.md` name, only for these; otherwise continue to the PR without asking for confirmation:

- a missing business rule, permission, or data or money decision;
- a dependency of the ticket that is not met. An open PR of this repo has it → recommend starting from its branch: `clean`, and `start` with `--restart --base '<branch>'`;
- the repair limit, or the same check failing three times without new evidence;
- a missing tool or access, or a port that QA needs and another process uses: never kill it.

Record it as `blocked`, ask with a recommendation, and after the answer append it to `brief.md` under `Decisions`, quoting the user, and start the same stage again. If the answer changes the criteria and the spec already exists, use `repair --to spec`.

## Finish

In `language.chat`, briefly: classification, PR link and CI state, what QA proved and that its videos are on the board, for `human` the titles of the steps in `guide.json` and that the board guides them one by one, repair rounds, problems found outside the change, anything the permissions skipped, and the board URL. `stacked` → also that the PR of `base` is merged first, and that this one must then point to the branch that one was merged into: GitHub changes it by itself only if the merged branch is deleted. Do not merge. `allow` only covers what leaves the machine: the local commit is always made, even when it is empty. The worktree stays until the PR is merged; then `clean --run <run>` runs the teardown, removes it and keeps the history.

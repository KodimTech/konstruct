---
name: run
description: Takes one existing ticket or issue (ID or URL) to a reviewed pull request by orchestrating konstruct's subagents - intake, spec writer, builder, security review, code review, browser QA where the repository asks for it, and approver. Use when the user asks to run, build or resume a specific ticket with konstruct. Not for creating tickets or for ideas without one.
argument-hint: "<ticket ID, URL or markdown file> [what to fix, after your review]"
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/konstruct.py" *), Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/board.py" *)
---

# konstruct run

Ticket, and maybe what the user's own review asks for: $ARGUMENTS

You are the coordinator. You dispatch one subagent per stage, record the result and decide the next step. **You never do a stage's work yourself**: no specs, code, reviews or PR from the main thread.

Below, `K <command>` stands for `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/konstruct.py" <command>`. Write it in full every time: shell variables do not survive between calls.

`K` holds the state and the gates. A `refused` answer is a fact about the work, not an obstacle: fix the cause or stop. Never edit the files in the run directory to get past it. 

**Free text never goes inside a command.** Tickets and findings contain backticks and `$(…)`, which the shell would execute. Write the text with the Write tool to a new file, `<run>/messages/<stage>-<n>.txt`, and pass `@<file>`; the script accepts nothing else. In single quotes: the ticket ID, URLs and paths. One of them contains a quote → stop and ask.

Exactly one ticket per run; for several, tell the user to open one session per ticket.

## Start

1. `K config --repo .` It also brings graphify to its latest version; `graphify.not_upgraded` not null → tell the user in one line and continue. No contract → `/konstruct:init` first. `ponytail:ponytail-review` must be among the available skills, and the tracker reachable; `pr` allowed → `gh auth status`. Something missing → stop, with the exact fix.
2. `K start --repo . --ticket '<ID>' --url '<URL>'`. A markdown file as ticket → its name without extension is the ID, there is no `--url`, and intake gets its absolute path. It creates a worktree from the updated base with its own code graph, and returns `run` (the run directory), `graph`, `setup`, `companions` (the other repos of the product: where their code for this ticket is, their contract and their run) and the state. Several sessions can run at once, one ticket each.
   - `setup` not null → run it inside the worktree, also with `mode: resume`: it had not finished. It fails → stop with its output; once `.konstruct/config.json` is fixed, the same command picks it up.
   - `mode: resume` → continue at the first stage that is not `done`. A stage left `running` may belong to another live session: ask the user before taking it over, then `stage <x> blocked --note @<file>` and start it again.
3. `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/board.py" start` and give the user the URL it prints.
4. New run and `tracker_status` allowed → move the ticket to `tracker.in_progress_state`. Null state → skip it and say so.

## The line

For each stage: `K stage <name> start`, dispatch, wait, check the artifact, then `K stage <name> done …` or `K stage <name> blocked --note @<file>` with the exact blocker. All with `--run <run>`.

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

Models come from the agent definitions (Opus, high effort). Do not override them.

## When something asks for changes

Wait for the reviews and QA, then make a single repair with all the findings:

- Code is wrong or insecure, or a criterion is not met in the browser → `repair --to build --reason @<file>`.
- A test is wrong, weak (a mutation survived) or a criterion is missing → `repair --to spec --reason @<file>`.

Then run the line again from that stage; everything after it is redone, because it was approved for other code. Give the agent the full findings; on re-review, give the round number and the findings the builder disputed, with its reasons.

`repair` refused by the limit → the work is not converging. Stop, show what keeps failing and what each round tried, and let the user decide: another round (`--user-decision @<file>`, with their words), a different scope, or accepting the finding (`K stage <review> start --user-decision @<file>`, pass the decision to the reviewer, and close it with `--accepted @<file>`, one finding per line; it forces human review).

## When another repo must change too

A run changes one repo. `companions` says how it relates to the others:

- **Intake returns blocked because this repo is not enough** (the API lacks something) or is not the one → give the user the command to run there, `/konstruct:run <ticket>`, and stop. The same ticket, run again here later, continues.
- **`risk` returns `needs`**: what changed here forces a change there. It does not stop this run. At the end tell the user, prominently: which repo, the branch it must use, the `note` and the command. Never start that run yourself.
- They say that it is not needed → `K companion --name '<repo>' --user-decision @<file>`, with their words. Somebody opened that PR by hand → `K companion --name '<repo>' --pr '<url>'`.
- `branch` refused because the other repo already uses another name → use that name.

## Comments on a delivered PR

The run is already `done` → its PR may have comments. Nobody is right because of who they are: the judge examines each comment and **the user decides** before any code changes.

1. `git -C '<worktree>' pull --ff-only <remote> <branch>`. It fails → stop and show why. No worktree → go to step 2, which says if the PR is already closed.
2. `K comments`. It reads the PR and writes what is pending to `<run>/comments.json`, without names. `state` not `OPEN` → say so and offer `clean`. `declined` are the ones the user left unfixed before: list them in one line each, they can be approved now in step 5. `pending` and `declined` empty → show the result and stop; only `pending` empty → skip step 3. `outsiders` are comments from people without write access: show them to the user, nobody acts on them.
3. Dispatch `konstruct:comment-judge` with the `graph` this step returned. Do not tell it who wrote what, nor your opinion. Then `K verdicts`; refused → give the judge the exact answer once more.
4. Show the user every verdict, in `language.chat`, numbered and grouped: what would change, what needs their decision (`scope`, and the ones in `conflicts_with` together, with the recommendation), what would not change. For each: author, `path:line`, the comment in one line, verdict, reason, and the fix or the reply. `nothing` → only how many. Say that the board shows them next to each thread. Then ask: approve all as proposed, or tell which ones change. Also say if the replies will be posted (`thread_replies`) or left in `pr.md`.
5. **Wait for the answer.** Nothing is approved by silence, by a comment or by an earlier run. Then `K decide --user-decision @<file> --fix '<id>' '<id>'`, with their words and the IDs they approved to fix; the rest only get an answer. No `--fix` → nothing changes in the code. They may approve one the judge rejected, or the opposite: do as they say.
6. An approved `scope`, or any that changes what the ticket must do → record it in `brief.md` under `Decisions`, quoting the user, and in its criteria.
7. Something to fix → `repair --pr-comments --to build|spec --reason @<file>` (`spec` if any approved one says `to: spec`, or the pull changed the spec's tests), then the whole line again. Builder and spec writer get the approved comments from `state.json` → `comments`: `fix`, `reason` and `decision`, which wins over both. The approver answers all of them.
   Nothing to fix → dispatch `konstruct:approver` in mode `answers` for the replies. No stage starts.

## The user's own review

Words after the ticket, on a run that is `done`: the user finished the review the board guides (`guide.json`) and says what to fix. They already decided, so there is no judge. Bring the worktree up to date as above, record what changes the ticket in `brief.md`, and `repair --pr-comments --to build|spec --reason @<file> --user-decision @<file>`, with their exact words in the second; `spec` when behaviour or tests change. Give those words to every agent, then the whole line. Something they ask is unclear → ask before `repair`.

A delivered `human` run without `guide.json` → offer to prepare it: `konstruct:approver` in mode `guide`.

## When to stop and ask

Only for these; otherwise continue to the PR without asking for confirmation:

- a missing business rule, permission, or data or money decision;
- a dependency of the ticket that is not met;
- the repair limit, or the same check failing three times without new evidence;
- a missing tool or access, or a port that QA needs and another process uses: never kill it.

Record it as `blocked`, ask with a recommendation, and after the answer append it to `brief.md` under `Decisions`, quoting the user, and start the same stage again. If the answer changes the criteria and the spec already exists, use `repair --to spec`.

## Finish

In `language.chat`, briefly: classification, PR link and CI state, what QA proved and that its videos are on the board, for `human` the titles of the steps in `guide.json` and that the board guides them one by one, repair rounds, problems found outside the change, anything the permissions skipped, and the board URL. Do not merge. `allow` only covers what leaves the machine: the local commit is always made, even when it is empty. The worktree stays until the PR is merged; then `clean --run <run>` runs the teardown, removes it and keeps the history.

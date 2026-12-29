# Running the line

For the coordinator of a konstruct run. `K` and the directory of the reference files are defined in the `SKILL.md` that sent you here.

You are the coordinator. You dispatch one subagent per stage, record the result and decide the next step. **You never do a stage's work yourself**: no specs, code, reviews or PR from the main thread.

`K` holds the state and the gates, and every command after `start` takes `--run <run>`, also where it is not written. A `refused` answer is a fact about the work, not an obstacle: fix the cause or stop. Never edit the files in the run directory to get past it. 

**Free text never goes inside a command.** Tickets and findings contain backticks and `$(…)`, which the shell would execute. Write the text with the Write tool to a new file, `<run>/messages/<stage>-<n>.txt`, and pass `@<file>`; the script accepts nothing else. In single quotes: the ticket ID, URLs, branches and paths. One of them contains a quote → stop and ask.

## The line

For each stage: `K stage <name> start`, dispatch, wait, check the artifact, then `K stage <name> done …` or `K stage <name> blocked --note @<file>` with the exact blocker. Every `done` takes `--note @<file>` with the `result` the agent returned, as it came: the board shows it as what the stage got. Missing or refused → ask that agent for it again; never write it for them.

| Stage | Subagent | Then |
| --- | --- | --- |
| `intake` | `konstruct:intake` | `branch --name <branch>`, then `done`. The title comes from the brief. The branch already exists → add `-2`; never delete or reset the old one. A companion with `same_branch` already uses that name → ask instead |
| `spec` | `konstruct:spec-writer` | `done` |
| `build` | `konstruct:builder` | `done` |
| `security`, `review` and `qa` | `konstruct:security-reviewer`, `konstruct:code-reviewer` and `konstruct:qa`, **all in one message**, in parallel | `done --verdict approved\|changes` for each |
| `approve` | `konstruct:approver` | `done --classification safe\|human --pr <url> --reason @<file>`. `--reason` only if it returned any. This puts the tag on the board, its only place |

`qa` only exists when it is in `state.json` → `stages`. Its `start` may answer `done` at once: no criterion shows on a screen, so there is nothing to dispatch. Close each one as it returns. Give `security` and `review` the `base` and the `repairs_left` that their `start` returned. `base` is the commit they compare with: in a round on a delivered PR, the PR as it was. While there are repairs left, what goes wrong is fixed now instead of travelling to the PR; in one of those rounds `worth-fixing.md` says what is.

Give every subagent: the `companions`, the ticket reference, `<run>`, the worktree, the main checkout, the base commit, the absolute path of `konstruct.py`, and what its definition asks for. The reference files are in the directory that `SKILL.md` names: `brief-template.md` for intake, `spec-format.md` for the spec writer, `pr-template.md` for the approver and, in a round on a delivered PR, `worth-fixing.md` for the spec writer and the reviewers. Give all of them `code-map.md` too, with the `graph` path that `start` returned: it is how they find where to change the code. The script rebuilds that graph when `build` finishes. Pass facts and paths, not your opinion of the work.

Model and effort come from the agent definitions. Do not override them.

## When something asks for changes

Wait for `security`, `review` and `qa`, also when the first one already asks for changes: it is a single repair with everything the three found. `repair --reason @<file>` sends it to `spec`, always: the spec writer turns each finding into a test that fails, or into what must be seen when no test can show it, and writes for the builder what this round has to do.

The reason starts with one plain sentence, in `language.artifacts`: what was found and what it would cause. The board shows it as the history of the run. File names and the detail go below, after a blank line.

Then run the line again from `spec`; everything after it is redone, because it was approved for other code. Give the spec writer the full findings and the builder the round number: what to do is in `spec.md`. On re-review, give the round number and the findings that the spec writer or the builder disputed, with their reasons.

`repair` refused by the limit → the work is not converging. Stop, show what keeps failing and what each round tried, and let the user decide: another round (`--user-decision @<file>`, with their words), a different scope, or accepting the finding (`K stage <review> start --user-decision @<file>`, pass the decision to the reviewer, and close it with `--accepted @<file>`, one finding per line; it forces human review).

## When another repo must change too

A run changes one repo. `companions` says how it relates to the others:

- **Intake returns blocked because this repo is not enough** (the API lacks something) or is not the one → give the user the command to run there, `/konstruct:run <ticket>`, and stop. The same ticket, run again here later, continues.
- **`risk` returns `needs`**: what changed here forces a change there. It does not stop this run. At the end tell the user, prominently: which repo, the branch it must use, the `note` and the command. Never start that run yourself.
- They say that it is not needed → `K companion --name '<repo>' --user-decision @<file>`, with their words. Somebody opened that PR by hand → `K companion --name '<repo>' --pr '<url>'`.
- `branch` refused because the other repo already uses another name → use that name.

## When to stop and ask

Besides the questions that `SKILL.md` and the sections above name, only for these; otherwise continue to the PR without asking for confirmation:

- a missing business rule, permission, or data or money decision;
- a dependency of the ticket that is not met. An open PR of this repo has it and nothing was delivered yet → recommend starting from its branch: `clean`, and `start` with `--restart --base '<branch>'`;
- the repair limit, or the same check failing three times without new evidence;
- a missing tool or access, or a port that QA needs and another process uses: never kill it.

Record it as `blocked`, ask with a recommendation, and after the answer append it to `brief.md` under `Decisions`, quoting the user, and start the same stage again. If the answer changes the criteria and the spec already exists, use `repair`, with their words in `--user-decision @<file>`.

## Finish

In `language.chat`, briefly: classification, PR link and CI state (a check failed, or the PR has conflicts → `/konstruct:fix <ticket>` attends it), what QA proved and that its videos are on the board, for `human` the titles of the steps in `guide.json` and that the board guides them one by one, repair rounds, problems found outside the change, anything the permissions skipped, and the board URL. `stacked` → also that the PR of `base` is merged first, and that this one must then point to the branch that one was merged into: GitHub changes it by itself only if the merged branch is deleted. Do not merge. `allow` only covers what leaves the machine: the local commit is always made, even when it is empty. The worktree stays until the PR is merged; then the board, while it runs, does what `clean --run <run>` does: the teardown, removing it and keeping the history.

# Running the line

For the coordinator of a konstruct run. `K` and the directory of the reference files are defined in the `SKILL.md` that sent you here.

You are the coordinator. You dispatch one subagent per stage, record the result and decide the next step. **You never do a stage's work yourself**: no specs, code, reviews or PR from the main thread.

`K` holds the state and the gates, and every command after `start` takes `--run <run>`, also where it is not written. A `refused` answer is a fact about the work, not an obstacle: fix the cause or stop. Never edit the files in the run directory to get past it. 

**Every `K start`, also with `--fix`, `--pr` or `--restart`, and every `K clean` goes in the background, with the longest `timeout` the tool admits**, and you wait for its answer. They run the `teardown` of worktrees, `start` that of any repo, and can outlast a foreground command, and also the default limit of a background one: `clean` gives it all of `limits.command_timeout`, and `start` up to 5 minutes for each worktree. Never cut one off nor launch another meanwhile: the teardown would begin again from zero.

**Free text never goes inside a command.** Tickets and findings contain backticks and `$(…)`, which the shell would execute. Write the text with the Write tool to a new file, `<run>/messages/<stage>-<n>.txt`, and pass `@<file>`; the script accepts nothing else. In single quotes: the ticket ID, URLs, branches and paths. One of them contains a quote → stop and ask.

## The line

For each stage: `K stage <name> start`, dispatch, wait, check the artifact, then `K stage <name> done …` or `K stage <name> blocked --note @<file>` with the exact blocker. Every `done` takes `--note @<file>` with the `result` the agent returned, as it came: the run keeps it as what the stage got. Missing or refused → ask that agent for it again; never write it for them.

| Stage | Subagent | Then |
| --- | --- | --- |
| `intake` | `konstruct:intake` | `branch --name <branch>`, then `done`. The title comes from the brief. The branch already exists → add `-2`; never delete or reset the old one. A companion with `same_branch` already uses that name → ask instead |
| `spec` | `konstruct:spec-writer` | `done` |
| `build` | `konstruct:builder` | `done` |
| `security`, `review` and `qa` | `konstruct:security-reviewer`, `konstruct:code-reviewer` and `konstruct:qa`, **all in one message**, in parallel | `done --verdict approved\|changes` for each |
| `approve` | `konstruct:approver` | `done --classification safe\|human --pr <url> --reason @<file>`. `--reason` only if it returned any. The tag stays in the run: only the chat says it, at the end |

`qa` only exists when it is in `state.json` → `stages`. Its `start` may answer `done` at once: no criterion shows on a screen, so there is nothing to dispatch. Close each one as it returns. Give `security` and `review` the `base` and the `repairs_left` that their `start` returned. `base` is the commit they compare with: in a round on a delivered PR, the PR as it was. While there are repairs left, what goes wrong because of this change is fixed now instead of travelling to the PR: `scope.md` says what is of this ticket and what goes in a new one; in one of those rounds, `worth-fixing.md` does.

Give every subagent: the `companions`, the ticket reference, `<run>`, the worktree, the main checkout, the base commit, the absolute path of `konstruct.py`, and what its definition asks for. The reference files are in the directory that `SKILL.md` names: `brief-template.md` for intake, `spec-format.md` for the spec writer, `pr-template.md` for the approver and, in a round on a delivered PR, `worth-fixing.md` for the spec writer and the reviewers. Give all of them `scope.md` and `code-map.md` too, the second with the `graph` path that `start` returned: it is how they find where to change the code. The script rebuilds that graph when `build` finishes. Pass facts and paths, not your opinion of the work.

Model and effort come from the agent definitions. Do not override them.

## When something asks for changes

Wait for `security`, `review` and `qa`, also when the first one already asks for changes: it is a single repair with everything the three found, except what they put under `Outside this change`: nobody repairs it unless the user asks for it. `repair --reason @<file>` sends it to `spec`, always: the spec writer turns each finding into a test that fails, or into what must be seen when no test can show it, and writes for the builder what this round has to do.

The reason starts with one plain sentence, in `language.artifacts`: what was found and what it would cause. It is the history of the run. File names and the detail go below, after a blank line.

Then run the line again from `spec`; everything after it is redone, because it was approved for other code. Give the spec writer the full findings and the builder the round number: what to do is in `spec.md`. On re-review, give the round number and the findings that the spec writer or the builder disputed, with their reasons.

`repair` refused by the limit → the work is not converging. Stop, show what keeps failing and what each round tried, and let the user decide: another round (`--user-decision @<file>`, with their words), a different scope, or accepting the finding (`K stage <review> start --user-decision @<file>`, pass the decision to the reviewer, and close it with `--accepted @<file>`, one finding per line; it forces human review).

## When another repo must change too

A run changes one repo. `companions` says how it relates to the others:

- **Intake returns blocked because this repo is not enough** (the API lacks something) or is not the one → give the user the command to run there, `/konstruct:run <ticket>`, and stop. The same ticket, run again here later, continues.
- **`risk` returns `needs`**: what changed here forces a change there. It does not stop this run. At the end tell the user, prominently: which repo, the branch it must use, the `note` and the command. Never start that run yourself.
- They say that it is not needed → `K companion --name '<repo>' --user-decision @<file>`, with their words. Somebody opened that PR by hand → `K companion --name '<repo>' --pr '<url>'`.
- `branch` refused because the other repo already uses another name → use that name.

## When to stop and ask

Besides the questions that `SKILL.md` and the sections above name, only for these; otherwise continue to the PR without asking for confirmation, unless they said that it must not go out (`A no to the push`, below):

- a ticket that contradicts itself, or a business rule, permission, or data or money decision that neither it nor the repo settles;
- a dependency of the ticket that is not met. An open PR of this repo has it and nothing was delivered yet → recommend starting from its branch: `clean`, and `start` with `--restart --base '<branch>'`;
- the repair limit, or the same check failing three times without new evidence;
- a missing tool or access, or a port that QA needs and another process uses: never kill it.

A problem that `scope.md` sends to a new ticket is never a question, a vulnerability included: it is told at the end.

Record it as `blocked`, ask with a recommendation, and after the answer append it to `brief.md` under `Decisions`, quoting the user, and start the same stage again with their words, whatever they say, except when `approve` stopped and they answer that it must not go out, which goes as `A no to the push` says: `K stage <stage> start --user-decision @<file>`. Without them `K` does not know that they spoke, and what they asked for could go out without their yes. In a round of comments (`ask` true) `approve` refuses that order, records their words and takes back the yes they had given → `K decide` with those same words, as step 7 of `Comments on a delivered PR` says: with `--push` only if they accept all that goes out, and `--resolve` again; they want other code → then `repair`. If the answer changes the criteria and the spec already exists, or the code already reviewed, use `repair`, with their words in `--user-decision @<file>`.

**A no to the push.** The user says that it must not go out, or not yet: on answering any stage, on seeing the result or on asking for something, with `ask` true or false. `K` cannot tell it from a "try again", so it is up to you. Write it in `brief.md`, under `Decisions`, quoting them (`intake` writes that file again: once it returns, make sure that it is still there), and neither start `approve` nor dispatch the approver until they ask for it, also on resume: before any start of `approve`, look in `Decisions` for a no without a later yes. That yes is written there too. The rest goes on: the stage they answered starts with their words, and the line runs up to the reviews; there, show them the result and wait. It was `approve` that stopped → tell them what already went out, as the note of the stage says. With `ask` true and `approve` not `done`, tell `K` as soon as they say it, whether a stage stopped or not: `K stage approve start --user-decision @<file>`, with their words. It is refused, and that records that they spoke and takes back any permission to push; `decide` waits until they want it out, and then it needs `--push`, as step 7 of `Comments on a delivered PR` says. The `repair` that opens the round has not run yet → their words go in its `--user-decision`. With `ask` false or absent never give that order, because it would start `approve`: if it had stopped, it stays `blocked`. "Try again" is not a no: it starts.

## Finish

In `language.chat`, and all of it in the chat: the user must not need to open a file. Briefly:

- the classification and why: every one of the `reasons` in `state.json`, each as a sentence in their language, because the script writes them in English. Several sensitive paths may share one that names them all;
- the PR link and the state of the CI (a check failed, or the PR has conflicts → `/konstruct:fix <ticket>` attends it);
- `qa` ran and had something to see → what it proved, and the folder with its videos, `<run>/qa`, with its whole path;
- the repair rounds and anything the permissions skipped;
- every problem under `Outside this change` in the reports of `security`, `review` and `qa`: that it already happened before this PR or the ticket does not ask for it, what happens, where, and the link of its ticket or, without one, its text ready to paste, with your recommendation to create it;
- `stacked` → that the PR of `base` is merged first, and that this one must then point to the branch that one was merged into: GitHub changes it by itself only if the merged branch is deleted;
- `human` with a `guide.json` → the guide, as the next section says.

Do not merge. `allow` only covers what leaves the machine: the local commit is always made, even when it is empty. The worktree stays until the PR is merged; then the next `run` or `fix`, in any repo, does what `clean --run <run>` does: the teardown, removing it and keeping the history.

## The guide in the chat

Read `<run>/guide.json` and show every step, numbered and in its order, none left out or summed up:

- its `title`, and if it is to decide, to try or to read;
- its `why`, whole;
- its `where`: each place, `path:line`;
- its `steps`, in order, with their exact commands and what must be seen;
- its `options`, all of them, with the `recommended` one marked.

Last, how to ask for corrections, with the real ticket: `/konstruct:fix <ticket> <what to fix>`. Nothing to correct → merging is theirs.

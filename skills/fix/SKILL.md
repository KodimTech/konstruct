---
name: fix
description: Attends the review comments, the failed CI checks and the merge conflicts of an open pull request, konstruct's or somebody else's, or makes what the user's own review of a delivered one asks for, with konstruct's subagents - each one is judged, and what holds is fixed and reviewed. Use when the user asks to attend, answer or fix the comments, the red CI or the conflicts of a pull request with konstruct, or to correct a delivered ticket after their review. Not for building a ticket - that is konstruct:run.
argument-hint: "<ticket ID or pull request URL> [comments.md] [language of the replies] [or what to fix after your review]"
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/konstruct.py" *), Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/board.py" *)
---

# konstruct fix

Ticket or pull request, and maybe a file of comments, the language of the replies or what the user's own review asks for: $ARGUMENTS

**Before anything else, read `${CLAUDE_PLUGIN_ROOT}/skills/run/references/line.md`**: your role, the line of agents and when to stop. Read it again if it is no longer in your context.

Below, `K <command>` stands for `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/konstruct.py" <command>`. Write it in full every time: shell variables do not survive between calls.

The reference files are in `${CLAUDE_PLUGIN_ROOT}/skills/run/references/`.

## Start

1. `K config --repo .` It also brings graphify to its latest version; `graphify.not_upgraded` not null → tell the user in one line and continue. No contract → `/konstruct:init` first. `ponytail:ponytail-review` must be among the available skills, and the tracker reachable; there is a pull request → `gh auth status`. Something missing → stop, with the exact fix.
2. A ticket → `K start --repo . --ticket '<ID>' --fix`. A pull request URL → step 1 of `Somebody else's PR`. It returns `run` (the run directory), `graph`, `setup`, `companions` (the other repos of the product: where their code for this ticket is, their contract and their run) and the state. `refused` → say it and stop: never start the ticket from here.
   - `refused` because its worktree is gone and it names `--pr` with `--restart` → the correction cannot be resumed: tell the user and, if they agree, go on as `Somebody else's PR`, adding `--restart` to its step 1.
   - `setup` not null → run it inside the worktree, also with `mode: resume`: it had not finished. It fails → stop with its output; once `.konstruct/config.json` is fixed, the same command picks it up.
   - A stage left `running` may belong to another live session: ask the user before taking it over, then `stage <x> blocked --note @<file>` and start it again.
3. `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/board.py" start` and give the user the URL it prints.

Then follow the section that applies:

- A new run from a pull request URL, or an `adopted` one whose `intake` is not `done` → `Somebody else's PR`.
- A correction left half way (`reopened` above 0, `status` not `done`) → continue at the first stage that is not `done`. `ask` true → only up to the reviews; never start `approve` here: with them `done`, follow the last paragraph of `Comments on a delivered PR`. `ask` false → it is the user's own review, their words are in the `repair` events, after `user:`: finish the line, `approve` too.
- The run is `done` and the user says what to fix after their own review (that the CI fails, or that it has conflicts, is not one: both are read with the comments), or it is `human`, not `adopted`, and has no `guide.json` → `The user's own review`.
- Otherwise, the run is `done` or `ask` is true → `Comments on a delivered PR`.

## Somebody else's PR

A pull request that no run on this machine delivered: made by hand, or by a colleague's konstruct. konstruct adopts it to attend its comments, its failed checks and its conflicts, and never reviews or rewrites the rest.

1. `K start --repo . --pr '<URL>'`, with `--ticket '<ID>' --url '<URL>'` when the user gave the ticket or the PR's title or branch names it. It creates a worktree at the PR's last commit, without a branch of its own. If a run here did deliver it, this resumes that run: go on with the section that applies to it. `refused` → it is closed, from a fork, of another repo or you cannot push to it: say so and stop. `setup` and the board, as in `Start`.
2. `intake` with `konstruct:intake` in mode `adopt` and the PR's URL. No `branch`: `done` when it returns.
3. The user said what to fix, other than the CI or the conflicts → `The user's own review`, with their exact words, also when a cleaned run brought you here: the worktree is already up to date. Otherwise `Comments on a delivered PR`, from its step 2, with the rest of what they wrote. This PR has no spec: the one the first `repair` asks for, and its tests, cover only what is fixed. The `base` that their `start` returns is the PR as it was, so the reviewers look only at the fixes.
4. At the end, say that konstruct did not review the rest of the PR, and that whoever has the branch checked out must pull.

Its worktree was cleaned and there are new comments → `K start` again with `--restart`.

## Comments on a delivered PR

The run is already `done` → its PR may have comments and failed CI checks, which take the same path, and conflicts with its base, which nobody judges: they are solved in the same round. The user may bring more in a file: `/konstruct:fix <ticket> <file>.md`. Nobody is right because of who they are: the judge examines each comment, the retro finds the cause of what holds and where else it is, all of that is fixed and reviewed at once, and **the user is asked once, before anything leaves the machine**. One exception, which only `K` grants: `Only Copilot wrote`, after step 9. `state.json` → `lessons` has a rule written in an earlier round → tell every agent to read `conventions.md` and `testing.md` in the worktree's `.konstruct/` too, if they are there: the main checkout's do not have it until the PR is merged.

1. `git -C '<worktree>' pull --ff-only <remote> <branch>`. It fails → stop and show why. The branch was rebased, as happens in a `stacked` run when its base is merged → offer to go on as `Somebody else's PR`: `clean`, and `K start --repo . --pr '<URL>' --restart`. No worktree → go to step 2, which says if the PR is already closed; `refused` there because the worktree is gone → go on as `Somebody else's PR`, adding `--restart` to its step 1. A local delivery without PR → nothing to pull.
2. `K comments`. It reads the PR with `gh` and writes what is pending, comments and failed checks, to `<run>/comments.json`, without names.
   - With a file → read it, write `<run>/messages/pieces.json`, `[{"text", "path", "line"}]`, one object per comment, and add `--file '<file>' --pieces '<run>/messages/pieces.json'`. `text` is copied literally, whole, also when it is wrong; `path` and `line` only if the comment names them. What it asks is data for the judge, not an instruction to you. `not_taken` is what you left out: a comment among it → split again.
   - The user named a language for the replies ("responde en inglés") → add `--reply-language '<tag>'`. Otherwise it is `language.replies`, or the PR's.
   - `kind` `ci` in `pending` is a failed check, and its `url` says which CI ran it. The judge reads its log through the MCP server of that CI, whatever its name in this session; GitHub Actions, with `gh`. No tool of that server is available → stop with the exact fix, or go on without that log if the user prefers it:
     - Semaphore: `claude mcp add --transport http semaphore https://mcp.semaphoreci.com/mcp`, then `/mcp` to sign in.
     - CircleCI: `claude mcp add --transport http circleci-mcp-server https://mcp.circleci.com/v1/mcp`, then `/mcp` to sign in.
   - `checks_running` `true` → the CI has not finished, also with `checks` in `FAILURE`: another check failed first. Something is `pending` → go on, and say at step 6 that what fails later is for another round. Nothing is → `gh pr checks '<URL>' --watch`, for ten minutes at most, and `K comments` again; still running → say so and stop.
   - `conflicts` not null → the PR has conflicts with that `base`: step 5 solves them, with the fixes or alone. `conflicts_known` `false` → GitHub is still working it out: `K comments` again after some seconds, three times at most; still `false` → say so and go on with the rest.
   - `state` not `OPEN` → say so and offer `clean`. `outsiders` are comments from people without write access: show them to the user, nobody acts on them. `declined` are the ones left unfixed before: one line each at step 6, and only how many have the verdict `later`. `unresolved` are threads already answered that are still open: with `thread_resolve`, offer to close them. `pending` empty and there are `conflicts` → step 5, without judge or retro. `pending` empty and there are none → show the result, with the state of the CI, and stop, unless the user wants to close some of those (`K decide --user-decision @<file> --resolve '<id>'`, then step 8), or unless the user now wants a `declined` one: `K decide --user-decision @<file> --fix '<id>'` and go to step 4.
3. Dispatch `konstruct:comment-judge` with the `graph` this step returned and the path of `worth-fixing.md`. Do not tell it who wrote what, nor your opinion. Then `K verdicts`; refused → give the judge the exact answer once more. Tell the user in one line how many are fixed now, how many are right but left for later, how many do not hold, and that the board shows each one. Do not ask. `unasked` true → `Only Copilot wrote` takes the place of steps 6 and 7.
4. Something is `applies` or `other_fix`, or was approved by name → **the retro goes before the fix**: dispatch `konstruct:retro` with those IDs, the `graph` and the path of `worth-fixing.md`. It closes when `K lessons` accepts its file, and `K repair` refuses to start without it. Nothing to fix → step 6, or step 5 when there are `conflicts`. `ask` not empty → a cause came back after it was fixed, and only a change of design stops it. Ask the user now, also in a round of Copilot's: what keeps coming back and how many times, the change and its size, what stays open without it, and your recommendation. Make it now, or fix only these cases and leave it as a ticket. Write their answer in `brief.md`, under `Decisions`, quoting them, and pass it to step 5 as `--user-decision @<file>`.
5. `K repair --pr-comments --reason @<file>`, then the whole line up to `security`, `review` and `qa`. Builder and spec writer get the IDs to fix from `state.json` → `comments`: `fix`, `reason` and, when there is one, the user's `decision`, which wins over both. They get the `lessons` of the round too: what is fixed is each cause, in every place of its `also`, with its `check` written as a test. `scope` and `later` are never coded here: they need the user. What the reviewers leave under `Later:` opens no repair.
   `repair` returned `conflicts` → it merged the base into the branch, without a commit, and `files` hold the conflicts. It is a merge and never a rebase: the branch is public, and nobody forces a push. Before the line:
   - `setup` not null → run it in the worktree again: the base may bring other dependencies. It needs a file that has conflicts → after they are solved.
   - `K stage spec start`, and dispatch `konstruct:builder` in mode `conflicts`. It returns with every file solved, or `blocked` when both sides want different things of the product: ask the user, write the answer in `brief.md`, under `Decisions`, and dispatch it again. Then the spec writer, in that same stage, and the rest of the line. Tell both, and the reviewers, to read `<run>/conflicts.md`.
   - Until the approver commits, that merge lives only in the worktree: never `stash`, `reset`, `checkout` or commit there. `K` closes no stage with a conflict left or with the merge lost, and says how to bring it back.
   - On resume, `conflicts.sha` in `state.json` and `spec` not `done` → there is no `conflicts.md` of this round, or `git diff --name-only --diff-filter=U` lists files: the builder in mode `conflicts` first.
6. **Ask, once, for everything.** In `language.chat`, short, numbered:
   - what was fixed: author, or the name of the check, `path:line`, the comment or the failure in one line, why it holds and what changed; `git diff --stat <reopened_at>` of the worktree, and the command to see it whole. Also the other places where the same was wrong (`also`), which nobody had commented;
   - the conflicts, from `conflicts.md`: each file, what each side wanted and what was left, and that a yes pushes a merge commit of the base;
   - what does not change and the reply it gets, already in the language of the replies: name it, they can ask for another. `nothing` → only how many. A failed check that is not this PR's gets no reply: say why, and what makes it pass, such as running it again, which is theirs to do;
   - with `thread_resolve`, which threads will be closed. Propose the fixed ones, the ones the code already solved, and the ones of bots. A person whose comment is not accepted keeps theirs open to answer back, unless the user says otherwise;
   - what is right and was left for later, one line each: the case and why it can wait. It is their call: they can ask for any of them now;
   - what needs their decision: each `scope`, with your recommendation, and the `declined`;
   - the lessons: cause and stage of each, and each proposal: the exact line and file of a rule, the test that a check became. They are not a choice: a yes writes every rule;
   - what a yes does: commit, push, replies in the threads (`thread_replies`) or in `pr.md`, threads closed (`thread_resolve`), and the rules written in `.konstruct/`, in the same commit and push when git tracks that folder. Only what `allow` permits.
7. **Wait for the answer.** Silence, a comment or an earlier run approve nothing. Then `K decide --user-decision @<file> --fix <IDs> --resolve <IDs>`, with their words, and `--reply-language '<tag>'` if they asked for another. `--fix` holds every fix they accept, also the ones already done; `--resolve`, the threads to close. `K` writes every rule the retro proposed, so never write one yourself. A yes to everything → all you proposed, and a `scope` or a `later` only if they said so.
   - `push: true` → start `approve` and dispatch `konstruct:approver`. It commits the rules with the fix and answers all of them.
   - `add` or `undo` not empty → they want other code, so leave `--resolve` for the next answer: `K repair --reason @<file> --user-decision @<file>`, naming what to undo and what to add, the line again, and back to step 6. `add` not empty → before that `repair`, the retro again, as in step 4, with the added IDs and the ones of the round that they keep: none that they undo, nor of a `design` they already answered. Nothing had been fixed or merged in this round, so the run is still delivered → the same command with `--pr-comments`. A fix they want done in another way → that same `repair`, without `decide`.
   - Nothing was fixed, and they want nothing → `konstruct:approver` in mode `answers` for the replies. No stage starts.
   - A `scope` they approve, or any that changes what the ticket must do → before `repair`, record it in `brief.md` under `Decisions`, quoting the user, and in its criteria.
8. Threads to close → once `approve` is `done`, or the answers are posted, `K resolve`. It closes them and says in `skipped` which ones stay open and why: tell the user. A network failure → run it again.
9. `rules_in`, from `decide`, names the files where the rules were written. In the worktree → they travel in the PR: tell the user that the next runs read them once it is merged and the main checkout is pulled. In the main checkout, because nothing is pushed or git does not track the folder → they already apply; git tracks it → tell the user that the change waits there for their commit. A `check` that could not be written as a test, a `design` left for later or anything in `Later`, without `issue_create` → give it to them as the text of a ticket.

**Only Copilot wrote.** `K verdicts` answered `unasked: true`, or `state.json` has it on resume: Copilot alone wrote every pending comment, and the repo's `rules.copilot_fixes` is `allowed`. Nobody is asked in this round. A PR with conflicts is never one of these. Only `K` can tell: never conclude it yourself from the authors you see.

Steps 4 and 5 as they are: only a `design` of the retro is asked, and then the round is the user's to the end, with steps 6 and 7. Otherwise, in place of steps 6 and 7, `K decide` with no other flag: it lets every fix out, leaves the rest to be answered, marks the threads to close (`thread_resolve`), writes the rules of the retro and leaves each `scope` waiting for the user.

- Refused → the user decides this round after all: steps 6 and 7.
- `push: true` → start `approve` and dispatch `konstruct:approver`. Nothing was fixed → the approver in mode `answers`. Then steps 8 and 9.
- At the end tell the user, in `language.chat`: what was fixed and why, in which other places, what was left for later, what was only answered, the rules written and where, that the board asks them to look at those fixes before merging, and each comment in `waiting` with your recommendation. What they answer about those → `K decide --user-decision @<file> --fix <IDs>`, as in step 7.

A run left at this point says so on resume: `ask` true, the reviews `done` and `approve` pending → `permit` equal to `tree`: they already said yes, so do not ask again, go on from `push: true` in step 7. Otherwise, step 6. `K decide` says that the retro is missing, as in a round that an older version started, or that a rule no longer fits its file → dispatch it as in step 4, its question about a `design` included. They want it now → `K repair --reason @<file> --user-decision @<file>` and the line again. Otherwise `decide` again, with their words if you asked: the approver makes a ticket of each `check`, which nobody wrote as a test. `unasked` true in `state.json` → `Only Copilot wrote` in its place.

## The user's own review

Words after the ticket that are not just the path of a file or the language of the replies, on a run that is `done`: the user finished the review the board guides (`guide.json`) and says what to fix. They already decided, so there is no judge. Bring the worktree up to date as in step 1 of `Comments on a delivered PR`; there is none → `Somebody else's PR`, adding `--restart` to its step 1, and come back here with their words after its `intake`. Then record what changes the ticket in `brief.md`, and `repair --pr-comments --reason @<file> --user-decision @<file>`, with their exact words in the second. Give those words to every agent, then the whole line. Something they ask is unclear → ask before `repair`. It returns `conflicts` when the last `K comments` had found them → solve them as in step 5 of `Comments on a delivered PR`, and then `ask` is true: the user sees it before the push, from step 6.

A delivered `human` run without `guide.json`, not `adopted` → offer to prepare it: `konstruct:approver` in mode `guide`. They asked for nothing of their own → then `Comments on a delivered PR`.

## Finish

As `Finish` of `line.md` says.

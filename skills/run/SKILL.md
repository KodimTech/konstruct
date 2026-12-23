---
name: run
description: Takes one existing ticket or issue (ID or URL) to a reviewed pull request, or attends the review comments of an open one (URL), by orchestrating konstruct's subagents - intake, spec writer, builder, security review, code review, browser QA where the repository asks for it, and approver. Use when the user asks to run, build or resume a specific ticket with konstruct, or to attend the comments of a pull request. Not for creating tickets or for ideas without one.
argument-hint: "<ticket ID, URL or markdown file, or pull request URL> [--base <branch>] [comments.md] [language of the replies] [or what to fix after your review]"
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/konstruct.py" *), Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/board.py" *)
---

# konstruct run

Ticket, and maybe the branch to start from, a file of comments or what the user's own review asks for: $ARGUMENTS

**Before anything else, read `${CLAUDE_PLUGIN_ROOT}/skills/run/references/line.md`**: your role, the line of agents and when to stop. Read it again if it is no longer in your context.

Below, `K <command>` stands for `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/konstruct.py" <command>`. Write it in full every time: shell variables do not survive between calls.

The reference files are in `${CLAUDE_PLUGIN_ROOT}/skills/run/references/`.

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

## When the pull request is already open

In these cases, before anything else, read `${CLAUDE_PLUGIN_ROOT}/skills/run/references/comments.md` and follow the section that applies. Read it again if it is no longer in your context:

- A pull request URL, the user chose to attend one that no run here delivered, or a resumed run is `adopted` and its `intake` is not `done` → `Somebody else's PR`.
- The run is `done`, or `ask` is true in its state → `Comments on a delivered PR`.
- The run is `done` and the user says what to fix after their own review, or it is `human`, not `adopted`, and has no `guide.json` → `The user's own review`.

## Finish

In `language.chat`, briefly: classification, PR link and CI state, what QA proved and that its videos are on the board, for `human` the titles of the steps in `guide.json` and that the board guides them one by one, repair rounds, problems found outside the change, anything the permissions skipped, and the board URL. `stacked` → also that the PR of `base` is merged first, and that this one must then point to the branch that one was merged into: GitHub changes it by itself only if the merged branch is deleted. Do not merge. `allow` only covers what leaves the machine: the local commit is always made, even when it is empty. The worktree stays until the PR is merged; then `clean --run <run>` runs the teardown, removes it and keeps the history.

---
name: run
description: Takes one existing ticket or issue (ID or URL) to a reviewed pull request by orchestrating konstruct's subagents - intake, spec writer, builder, security review, code review, browser QA where the repository asks for it, and approver. Use when the user asks to run, build or resume a specific ticket with konstruct. The comments and corrections of an open or delivered pull request are konstruct:fix. Not for creating tickets or for ideas without one.
argument-hint: "<ticket ID, URL or markdown file> [--base <branch>]"
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/konstruct.py" *)
---

# konstruct run

Ticket, and maybe the branch to start from: $ARGUMENTS

**Before anything else, read `${CLAUDE_PLUGIN_ROOT}/skills/run/references/line.md`**: your role, the line of agents and when to stop. Read it again if it is no longer in your context.

Below, `K <command>` stands for `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/konstruct.py" <command>`. Write it in full every time: shell variables do not survive between calls.

The reference files are in `${CLAUDE_PLUGIN_ROOT}/skills/run/references/`.

Exactly one ticket per run; for several, tell the user to open one session per ticket.

## Start

1. `K config --repo .` It also brings graphify to its latest version; `graphify.not_upgraded` not null → tell the user in one line and continue. No contract → `/konstruct:init` first. `ponytail:ponytail-review` must be among the available skills, and the tracker reachable; `pr` allowed → `gh auth status`. Something missing → stop, with the exact fix.
2. A pull request URL instead of a ticket → give the user `/konstruct:fix <url>`, with anything else they wrote, and stop. Otherwise `K start --repo . --ticket '<ID>' --url '<URL>'`. A markdown file as ticket → its name without extension is the ID, there is no `--url`, and intake gets its absolute path. It creates a worktree from the latest commit of the base with its own code graph, and returns `run` (the run directory), `graph`, `setup`, `companions` (the other repos of the product: where their code for this ticket is, their contract and their run) and the state. Several sessions can run at once, one ticket each.
   - `setup` not null → run it inside the worktree, also with `mode: resume`: it had not finished. It fails → stop with its output; once `.konstruct/config.json` is fixed, the same command picks it up.
   - `mode: resume` → continue at the first stage that is not `done`; before `approve`, look for a no of the user, as `A no to the push` of `line.md` says. A stage left `running` may belong to another live session: ask the user before taking it over, then `stage <x> blocked --note @<file>` and start it again.
   - `refused` because the run was already delivered or its pull request is being corrected → give the user the `/konstruct:fix <ticket>` it names, with anything else they wrote, and stop.
   - `refused` because the ticket already has an open pull request that no run here delivered → nothing was created. Show it to the user and ask: attend its comments (give them `/konstruct:fix <url>` and stop), do the ticket again in a new one (the same command with `--another-pr`), or nothing. Several → they say which.
   - The user wrote `--base <branch>` → add `--base '<branch>'`: the run starts from that branch of the remote, normally the open PR that blocks the ticket, and its PR goes against it. Only the user chooses it. `refused` because the branch does not exist → stop, nothing was created. `refused` because the run already starts from another one → ask: go on with it, without `--base`, or lose its work and begin again: `K clean --run <run>` and the same command with `--restart`. A `--restart` without `--base` starts from the default branch.
   - `prs_not_checked` not null → GitHub could not be asked if the ticket already has a PR: say it in one line and continue.
   - `not_cleaned` not empty → `start` also deletes the worktrees of merged pull requests, of any repo, and could not delete these: tell the user, in one line each, which one stays and why, and continue.
   - `merged_not_checked` not null → `start` could not look at all the merged pull requests, so some of their worktrees may still be there: say it in one line, with the reason, and continue. The next `start` tries again.
3. New run and `tracker_status` allowed → move the ticket to `tracker.in_progress_state`. Null state → skip it and say so.

## Finish

As `Finish` of `line.md` says.

---
name: board
description: Opens or stops konstruct's local web board, with the live and past runs of every repo by client and project, each with its path through the agents, artifacts and activity. Can keep it always running, assigns repos to a client and project, and turns on merging their pull requests from it. Use when the user wants to see the konstruct board, the state or history of its runs, or to organize repos on it.
argument-hint: "[always | stop | client / project | merge on/off | notify <bot>/off]"
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/board.py" *), Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/konstruct.py" *)
---

# konstruct board

The board belongs to the machine, not to a repo: it works from any folder and shows every repo. `B` below is `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/board.py"` and `K` is `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/konstruct.py"`; write them in full.

The user asked for: $ARGUMENTS

- **Nothing, or to see it** → `B start` prints the URL, starting the board if needed. Open it with `open <url>` (macOS) or `xdg-open <url>` (Linux) and give the link. Do not ask about clients or projects. If it is not `always` on, mention that option in one line.
- **`always`** → `B always`. It installs a login service in `~/Library/LaunchAgents`, so the board starts with the session and comes back if it dies. macOS only. Say what was installed and that `stop` removes it.
- **`stop`** → `B stop`. It also removes the login service.
- **To organize repos** → `K place --repo '<path>'` returns a repo's client and project and the ones already used; with `--client '<client>' --project '<project>'` it assigns them. Any repo works by its path; no path given → the current one. Past runs move with the repo, and it is saved only on this machine.
- **To merge from the board** → `K place --repo '<path>' --merge on` shows a button on the board that merges the pull requests of that repo with the user's `gh` account, after asking; `--merge off` takes it away. Off by default. Turn it on only when the user asks for it, and only in the repos they name.
- **To tell a bot of Orca** when the worktree of a merged pull request is deleted → `B notify '<bot>'`, with its name as `orca bot list` shows it; `B notify off` stops it. Only the bot the user names.

The board listens only on this machine; from another device it needs a tunnel that sends `Host: localhost` and asks for a login, because the board has none. Every 5 minutes it deletes the worktree of each merged pull request, with the repo's `worktree.teardown`, and keeps the branch and the run; it leaves the worktree, and the list says so, while it has work that is not committed or pushed, or while another repo of the same ticket is still under way or has a check running. A teardown that does not find its command → `B always` again, which gives the service the PATH of this session. It writes four things: the user's answers to a review, kept with the run so every browser shows the same; the "Aprobar" button, which takes a draft pull request out of draft once the user's review asks for no changes; the "Unir el PR" button, where it is on; and the bin in the lists, which after asking deletes a run and its worktree from this machine, keeps its branch and pull request, and refuses while the worktree has work that is not committed or pushed. If it says the worktree does not respond, macOS is probably waiting for the user to let Python into that folder, on the screen of the Mac. It never submits a GitHub approval. Only the person merges and deletes: never press those buttons, call their addresses or do it for them. A run with a GitHub pull request also shows its diff and review threads live, read with the user's `gh` session; if the board says `gh` is missing or has no session, the fix is installing it or `gh auth login`, which the user does. The board never replies: `/konstruct:fix <ticket>` attends the comments. Port taken → `--port <n>`. For an answer in the terminal, `K list`.

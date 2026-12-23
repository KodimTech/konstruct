---
name: board
description: Opens or stops konstruct's local web board, with the live and past runs of every repo by client and project, each with its path through the agents, artifacts and activity. Can keep it always running, and assigns repos to a client and project. Use when the user wants to see the konstruct board, the state or history of its runs, or to organize repos on it.
argument-hint: "[always | stop | client / project]"
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/board.py" *), Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/konstruct.py" *)
---

# konstruct board

The board belongs to the machine, not to a repo: it works from any folder and shows every repo. `B` below is `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/board.py"` and `K` is `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/konstruct.py"`; write them in full.

The user asked for: $ARGUMENTS

- **Nothing, or to see it** → `B start` prints the URL, starting the board if needed. Open it with `open <url>` (macOS) or `xdg-open <url>` (Linux) and give the link. Do not ask about clients or projects. If it is not `always` on, mention that option in one line.
- **`always`** → `B always`. It installs a login service in `~/Library/LaunchAgents`, so the board starts with the session and comes back if it dies. macOS only. Say what was installed and that `stop` removes it.
- **`stop`** → `B stop`. It also removes the login service.
- **To organize repos** → `K place --repo '<path>'` returns a repo's client and project and the ones already used; with `--client '<client>' --project '<project>'` it assigns them. Any repo works by its path; no path given → the current one. Past runs move with the repo, and it is saved only on this machine.

The board listens only on this machine; from another device it needs a tunnel that sends `Host: localhost` and asks for a login, because the board has none. It writes two things: the user's answers to a review, kept with the run so every browser shows the same, and the "Aprobar" button, which takes a draft pull request out of draft once the user's review asks for no changes; it never submits a GitHub approval or merges. A run with a GitHub pull request also shows its diff and review threads live, read with the user's `gh` session; if the board says `gh` is missing or has no session, the fix is installing it or `gh auth login`, which the user does. The board never replies: `/konstruct:run <ticket>` attends the comments. Port taken → `--port <n>`. For an answer in the terminal, `K list`.

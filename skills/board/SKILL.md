---
name: board
description: Opens or stops konstruct's local web board, with the live and past runs of every repo by client and project, each with its path through the agents, artifacts and activity. Also assigns the current repo to a client and project. Use when the user wants to see the konstruct board, the state or history of its runs, or to organize repos on it.
argument-hint: "[stop | client / project]"
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/board.py" *), Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/konstruct.py" *)
---

# konstruct board

`$ARGUMENTS` is `stop` → `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/board.py" stop`. Otherwise:

1. `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/board.py" start` prints the URL; it reuses the board if it is already running.
2. Open it with `open <url>` (macOS) or `xdg-open <url>` (Linux), and give the user the link.

3. In a git repository, `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/konstruct.py" place --repo .` returns its client and project, and the ones already used. `place` is null, or the user gave or asked for another one → settle both (ask, offering the known ones, unless the user already said them) and run it again with `--client '<client>' --project '<project>'`. Past runs move with the repo. It is saved only on this machine.

The board is read-only, listens only on this machine and stays alive after the session ends. Port taken → `start --port <n>`. For an answer in the terminal, `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/konstruct.py" list`.

---
name: board
description: Opens or stops konstruct's local web board, which shows every run's path through the agents, with artifacts and activity. Use when the user wants to see, watch or open the konstruct board or the state of its runs.
argument-hint: "[stop]"
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/board.py" *), Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/konstruct.py" *)
---

# konstruct board

`$ARGUMENTS` is `stop` → `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/board.py" stop`. Otherwise:

1. `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/board.py" start` prints the URL; it reuses the board if it is already running.
2. Open it with `open <url>` (macOS) or `xdg-open <url>` (Linux), and give the user the link.

It is read-only, listens only on this machine and stays alive after the session ends. Port taken → `start --port <n>`. For an answer in the terminal, `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/konstruct.py" list`.

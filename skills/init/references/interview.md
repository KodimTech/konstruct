# Interview

Ask after detecting, so every question shows what was found and recommends an answer. Use AskUserQuestion, up to four questions at a time, in the user's language. One line per option on what changes in practice. Never ask what the repo or a previous answer already settles.

## Round 1: what is allowed

1. **External actions** (multiple choice, `allow`): push the branch · create the PR · label the PR · move the ticket · comment on the ticket. Each depends on the previous one where it applies: `pr` needs `push`, `pr_label` needs `pr`. No remote → none of the first three can be chosen. Merging is not an option: konstruct never merges.
2. **New dependencies** (`rules.new_dependencies`): ask (recommended) · allowed when nothing else covers it · never.
3. **Database migrations** (`rules.migrations`), only when the repo has them: ask (recommended) · allowed · never.
4. **Gate commands** (multiple choice, `commands.gate`): which of the verified commands must pass before review. Say how long each took. Recommend lint, types and the full suite if it takes under ten minutes; otherwise leave the suite to CI.

## Round 2: language per action

One question for the usual case: "everything in <detected or user's language>, with code and commits in English" (recommended), everything in English, or choose one by one. One by one → chat, artifacts (brief, spec, reports), PR, commits, code comments, tracker comments. Store tags (`es`, `en`, `pt-BR`). Identifiers always follow the repo.

## Round 3: when a person must review

1. **Sensitive paths** (`human_review.paths`): show the list found, grouped by reason, and ask what to add or remove. A path removed here can be classified as safe to merge: say so.
2. **Maximum size** (`human_review.max_lines`): 400 changed lines (recommended) · 200 · 800.
3. **Repair rounds** (`limits.repair_rounds`): how many times agents may fix findings before stopping: 2 (recommended) · 1 · 3.

## Round 4: only if undecided

- Tracker, project or states, when there are several candidates.
- Ignored files to copy into each worktree (`worktree.copy`): show names, explain that they may hold secrets, that they stay on this machine and that git keeps ignoring them. Nothing is copied without a yes.
- Branch or commit convention, when history has no clear one.
- Contradictions between the docs and the code. On a fact the code wins; on a decision the user does.
- A pointer in the agent docs (`AGENTS.md` or `CLAUDE.md`), so that sessions outside konstruct also read the contract: show the exact block and where it goes. Only with a yes.

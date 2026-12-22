# Interview

Ask after detecting, so every question shows what was found and recommends an answer. Use AskUserQuestion, up to four questions at a time, in the user's language. One line per option on what changes in practice. Never ask what the repo or a previous answer already settles. Merging is never offered: konstruct does not merge.

## Round 1: what is allowed

Every permission in `allow` gets an explicit `true` or `false` from the user: what they do not choose is `false`. An imported `.shipit/` only preselects the recommendation, because Shipit writes its defaults without asking. On an update, ask only for the ones still `null` or missing.

1. **Delivery** (one choice; sets `push`, `pr`, `pr_ready`): PR ready for review (recommended) · draft PR · only push the branch · nothing leaves the machine, only a local commit. No git remote → do not ask, all three are `false`, and say so.
2. **Comments on the PR** (yes or no, `thread_replies`), when there will be one: when you run a delivered ticket again to address its PR comments, answer each thread with what was done. Without it, the answers are left in `pr.md` for you to post.
3. **In the tracker** (multiple choice), when there is one; otherwise all `false`:
   - `tracker_status`: move the ticket to in progress and to review.
   - `tracker_comment`: comment the PR link.
   - `issue_create`: create tickets for problems the reviews find outside the change. Without it they are only reported.
4. **Gate commands** (multiple choice, `commands.gate`): which of the verified commands must pass before review. Say how long each took. Recommend lint, types and the full suite if it takes under ten minutes; otherwise leave the suite to CI.

## Round 2: rules and language

1. **New dependencies** (`rules.new_dependencies`): ask (recommended) · allowed when nothing else covers it · never.
2. **Database migrations** (`rules.migrations`), only when the repo has them: ask (recommended) · allowed · never.
3. **Language per action.** One question for the usual case: "everything in <detected or user's language>, with code and commits in English" (recommended), everything in English, or choose one by one. One by one → chat, artifacts (brief, spec, reports), PR, commits, code comments, tracker comments. Store tags (`es`, `en`, `pt-BR`). Identifiers always follow the repo.

## Round 3: when a person must review

1. **Sensitive paths** (`human_review.paths`): show the list found, grouped by reason, and ask what to add or remove. A path removed here can be classified as safe to merge: say so.
2. **Maximum size** (`human_review.max_lines`): 400 changed lines (recommended) · 200 · 800.
3. **Repair rounds** (`limits.repair_rounds`): how many times agents may fix findings before stopping: 2 (recommended) · 1 · 3.

## Round 4: where it goes on the board

**Client and project**: `python3 "<plugin>/scripts/konstruct.py" place --repo .` returns the current place and the ones already used. No place yet → ask for both in one question. Offer the known pairs that fit, and one inferred from the parent folders and the remote's organization (`~/work/Acme/store` → client Acme, project Store); say that several repos can share a project. Then `place --repo . --client '<client>' --project '<project>'`. It is saved in `~/.konstruct/`, on this machine only: never write a client's name in the repo.

## Round 5: only if undecided

- Tracker, project or states, when there are several candidates.
- Ignored files to copy into each worktree (`worktree.copy`): show names, explain that they may hold secrets, that they stay on this machine and that git keeps ignoring them. Nothing is copied without a yes.
- Branch or commit convention, when history has no clear one.
- Contradictions between the docs and the code. On a fact the code wins; on a decision the user does.
- A pointer in the agent docs (`AGENTS.md` or `CLAUDE.md`), so that sessions outside konstruct also read the contract: show the exact block and where it goes. Only with a yes.

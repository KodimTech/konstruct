# Interview

Ask after detecting, so every question shows what was found and recommends an answer. Use AskUserQuestion, up to four questions at a time, in the user's language. One line per option on what changes in practice. Never ask what the repo or a previous answer already settles. Never offer merging: agents do not merge.

## Round 1: what is allowed

Every permission in `allow` gets an explicit `true` or `false` from the user: what they do not choose is `false`. An imported `.shipit/` only preselects the recommendation, because Shipit writes its defaults without asking. On an update, ask only for the ones still `null` or missing.

1. **Delivery** (one choice; sets `push`, `pr`, `pr_ready`): PR ready for review (recommended) · draft PR · only push the branch · nothing leaves the machine, only a local commit. No git remote → do not ask, all three are `false`, and say so.
2. **Comments on the PR** (one choice; sets `thread_replies` and `thread_resolve`), when there will be one: what happens in its threads when `/konstruct:fix` attends them, always after you say yes to the push. Answer them and close the ones that are settled (recommended) · only answer · only close · neither, and the answers are left in `pr.md` for you to post.
3. **In the tracker** (multiple choice), when there is one; otherwise all `false`:
   - `tracker_status`: move the ticket to in progress and to review.
   - `tracker_comment`: comment the PR link.
   - `issue_create`: create tickets for problems the reviews find outside the change. Without it they are only reported.
4. **Gate commands** (multiple choice, `commands.gate`): which of the verified commands must pass before review. Say how long each took. Recommend lint, types and the full suite if it takes under ten minutes; otherwise leave the suite to CI.

## Round 2: rules and language

1. **New dependencies** (`rules.new_dependencies`): ask (recommended) · allowed when nothing else covers it · never.
2. **Database migrations** (`rules.migrations`), only when the repo has them: ask (recommended) · allowed · never.
3. **Fixes of Copilot's review comments** (`rules.copilot_fixes`): ask before each push (recommended) · allowed. With `allowed`, a round where Copilot alone wrote every comment is judged, fixed, reviewed and pushed without asking, and they are then told to look at it before merging; one word of a person in a thread and the user is asked as always. Say that it is not for a repo where people outside the team can open pull requests.
4. **Language per action.** One question for the usual case: "everything in <detected or user's language>, with code and commits in English" (recommended), everything in English, or choose one by one. One by one → chat, artifacts (brief, spec, reports), PR, answers to PR comments (`replies`; without it, the PR's), commits, code comments, tracker comments. Store tags (`es`, `en`, `pt-BR`). Identifiers always follow the repo.

## Round 3: how it runs

1. **Browser QA** (`qa.enabled`): say what kind of repo it is and with what evidence, and ask if its tickets need checking in a browser. An agent does it with Playwright, without opening anything on screen, and the videos stay on this machine, with the run; what fails goes back to the builder. It adds minutes and one agent to each run with something to see. Yes when it has an interface (recommended), no otherwise; no interface at all → do not ask, it is `false`.
2. **Services** (`qa.services`), when the answer is yes: show the table of what would start, from which repo and on which port, and ask if it is right. The API is another repo → confirm which.
3. **Other repos** (`companions`), when there is evidence of one: show the relation, with its `path:line`, and what it does: which change here asks for a PR there, or which file of the other says what it offers.
4. **Databases**, when the setup creates them: one per worktree, dropped when it is removed (recommended) · shared, one ticket at a time. Show the exact `setup` and `teardown`.
5. **Trial**: now (recommended) · not now, and the first run finds out. Say what it does: a temporary worktree, the install, the services on these ports, and removing it all.

## Round 4: when a person must review

1. **Sensitive paths** (`human_review.paths`): show the list found, grouped by reason, and ask what to add or remove. A path removed here can be classified as safe to merge: say so.
2. **Maximum size** (`human_review.max_lines`): 400 changed lines (recommended) · 200 · 800.
3. **Repair rounds** (`limits.repair_rounds`): how many times agents may fix findings before stopping: 2 (recommended) · 1 · 3.

## Round 5: whose it is, and who is told

**Client and project**: `python3 "<plugin>/scripts/konstruct.py" place --repo .` returns the current place and the ones already used. No place yet → ask for both in one question. Offer the known pairs that fit, and one inferred from the parent folders and the remote's organization (`~/work/Acme/store` → client Acme, project Store); say that several repos can share a project. Then `place --repo . --client '<client>' --project '<project>'`. It is saved in `~/.konstruct/`, on this machine only: never write a client's name in the repo.

**A bot of Orca**, only when `orca` is installed and `~/.konstruct/notify.json` does not name one yet, or when the user asks to change it: each `/konstruct:run` and `/konstruct:fix` deletes the worktrees of merged pull requests, and a bot can be told of each one, to let go of its worker. Nobody (recommended) · the bot they name, as `orca bot list` shows it → `python3 "<plugin>/scripts/konstruct.py" notify '<bot>'`. `notify off` stops it. It is one for the whole machine, not for this repo.

## Round 6: what goes in the repo

**Shared or only here** (`repo.local_only`): does the team want `.konstruct/` in the repository? Ask it always, with no default when the repo belongs to a client. Also for `.kickoff/` when it exists. Committed: everyone works with the same contract. Only on this machine: git ignores it through `.git/info/exclude`, so nothing shows in the repo. The answer is the list of folders to keep out, `[]` when they go in. A folder that is already in git is settled: do not ask, and never remove it from there yourself.

## Round 7: only if undecided

- Tracker, project or states, when there are several candidates.
- Ignored files to copy into each worktree (`worktree.copy`): show names, explain that they may hold secrets, that they stay on this machine and that git keeps ignoring them. Nothing is copied without a yes.
- Branch or commit convention, when history has no clear one.
- Contradictions between the docs and the code. On a fact the code wins; on a decision the user does.
- A pointer in the agent docs (`AGENTS.md` or `CLAUDE.md`), so that sessions outside konstruct also read the contract: show the exact block and where it goes. Only with a yes.

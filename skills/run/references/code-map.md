# Finding where to change the code

`<graph>` is the run's own graph: the exact code of the worktree when the run started, rebuilt when a build finishes, so reviewers see the change in it. Every command takes `--graph <graph>`. It finds places fast; it does not prove that something is missing.

## The path

1. **Words.** The graph matches names in the code: no synonyms and no translation. Turn the ticket's nouns and verbs into the words the code uses, normally English: "cerrar tarjeta" → `card close`. `conventions.md`, routes and folder names give them away.
2. **Area.** `graphify query "card close" --budget 1500`. Two to four words, never a sentence. Nothing useful → other words, or `git grep` a text the user sees on screen, a route or a column, and continue from that file.
3. **Exact place.** `graphify outline <file>` lists its symbols by line; `graphify def <name>` finds a definition. Read those lines, not whole folders.
4. **Who depends on it.** `graphify callers <file>:<name>` and `graphify affected "<file>::<name>()"`; for a class or module, `graphify affected "<Name>"`. **Then always** `git grep -nw --untracked '<name>'`. The list to work with is the union of both.
5. **Its tests.** `git grep -lw --untracked '<name>' -- '*test*' '*spec*'`. `graphify tests` misses many.

## What the graph gets wrong

| You see | It means |
| --- | --- |
| `rg agrees`, `No affected nodes found`, `no tests found` | Not proof. Calls through a variable (`@card.close`), callbacks, symbols, dependency injection and strings are often missing. Only step 4 with `git grep` settles it |
| `ambiguous` (exit 3) | Several share the name. Repeat with `<file>:<name>`, never pick one by guess |
| `not found`, no nodes (exit 4) | Wrong word, or a file type it does not read: templates, styles, some configuration. Search with `git grep` |
| `TRUNCATED` | Narrow the words before raising `--budget` |
| `unknown command` | Old graphify: use `query` and `explain`, and tell the coordinator |

Before you say "nobody uses this", "this is the only place" or "there is no helper for this", the `git grep` must have been run.

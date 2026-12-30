# What a ticket's pull request changes

For everybody who writes, builds or reviews a ticket until its pull request goes out: one bar for all of them. Once it is out (`reopened` above 0 in `state.json`), `worth-fixing.md` decides instead.

The ticket is what `brief.md` asks for, with its `Decisions`. Every fix outside it makes the change bigger, and with it what must be tested and reviewed. So a problem you find is not fixed only because it is real. Ask first: **does it already happen in the base, without this change?** Read the code there, `git show <base>:<path>`, and name the lines that show it. You cannot show it → it counts as this change's. The first row that fits decides: a bug that the ticket asks to fix is fixed here, although the base has it.

| The problem | What is done |
| --- | --- |
| The change does not do what the ticket asks | Fixed here |
| This change causes it, or makes reachable something that was not | Fixed here, with the smallest change that closes it |
| This change makes an old problem worse | Fixed here, only the part that this change adds. The part that was already there goes in a new ticket |
| It already happens the same in the base | Not touched: a new ticket, **also when it is a vulnerability** |
| Anything else that the ticket does not ask for | Not touched: a new ticket |

A vulnerability is a concrete attack: somebody sees or does what they should not. Something that goes wrong without an attacker is not one, and the same table decides it.

## A detail that the ticket does not settle

Do what the repo already does in the closest case and write it in `brief.md`, under `Assumptions`, with the `path:line` you followed. It is not a question for the user nor a finding. It is one for the user only when the ticket contradicts itself, or lacks something essential that the repo does not settle either.

## Outside this change

What goes in a new ticket is reported, never fixed, asked about or counted in a verdict. Each one goes in your report under `Outside this change`, ready to paste in the tracker:

- a title;
- what happens, to whom, and with which steps;
- where: `path:line`, and the lines of the base that show that it already happened;
- what should happen instead.

After a repair, keep the ones that your previous report had and that are still true.

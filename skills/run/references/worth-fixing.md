# What a round of comments changes

For a pull request that is already out, and for everybody who can ask for a change in it: the judge, the retro, the spec writer and the reviewers. The same bar for all of them, so that what one leaves for later does not come back from another.

That a problem is real is not enough. Every change costs another pass of the whole line and another review of the new code, which finds new things in it. So the question is not "is it true?" but "is it worse to merge without it?".

## Fixed now

There is a proven case and at least one of these holds:

1. **Damage.** Data lost or corrupted, somebody sees or does what they should not, a secret or other people's data gets out, wrong money. Say who, and with which plausible steps.
2. **What the pull request delivers fails in its ordinary use**: the criteria of `brief.md`, with the input and the state that people really have.
3. **Something that worked before stops working**, where people meet it.
4. **The CI is red** because of this pull request.
5. **It breaks a written rule on how code is written here**: a layer, a name, a helper that already does it. A rule about behaviour counts by its case, with the points above.

## Left for later

Everything else, also when it is true and somebody proved it: two unlikely things at once; a moment that shows on the screen and is repeated or undone without loss; a file that somebody had to break by hand; one more spelling of a case that is already covered; a text, an order, a duplicate; a missing test for code that is right, unless it guards point 1.

It is not lost: it is answered, and it stays written down where the team can take it.

These do not move it to "now": the fix is one line, somebody reproduced it, a test is easy, the same place was already fixed before.

In doubt → now only if the damage would be the one of point 1.

# <imperative change, 70 characters or less>

**<Bug | Feature | Chore>** · Priority: <P0–P3> · Size: <XS–L> · Source: <ticket URL>

## Problem

<Current gap, who or what it affects, and the evidence. Bug: actual vs expected, and what triggers it. Cite `path:line` as evidence, never as a prescription.>

## Goal

<The intended result and why it matters.>

## What to do

- <Concrete behaviour or deliverable by area. No engineering steps.>

## Out of scope

- <Boundary a reader could otherwise cross.>

## Acceptance criteria

- [ ] AC1: <Observable result, checkable without reading code.>

## QA / validation scenarios

| Scenario | Preconditions | Action | Expected result | Criteria |
| --- | --- | --- | --- | --- |
| <success, failure, boundary or permission> | <role, state, data> | <action> | <observable evidence> | AC1 |

## Dependencies

- <Ticket>: <what is needed>. Unblocks when <observable condition>; now: <verified state>.

## Code map

<Where the behaviour lives today. The next agents start here instead of searching again. Evidence, not a prescription.>

| Role | Place | What it does today |
| --- | --- | --- |
| <Entry point: route, screen, job or command> | `<path:line>` | <…> |
| <Rule: where the behaviour is decided> | `<path:line>` | <…> |
| <Depends on it: every caller and reader> | `<path:line>` | <what it would notice if this changed> |
| <Tests that cover it today> | `<path:line>` | <what they prove> |
| <Closest thing already done this way> | `<path:line>` | <…> |

Searched: <the words and names used in the graph and in `git grep`>. Not found: <role with no place, or "nothing">.

## Assumptions

- <Reversible choice>: <default and why>.

## Blockers

- <Essential open question, why guessing matters, recommendation.>

<!-- The format is shipit's task-create plus `Code map`. Every criterion has a scenario. Delete the optional sections that are empty: Out of scope, Dependencies, Assumptions, Blockers. -->

# Story Sizing and Workflow

Applies when: starting new work from the backlog, estimating story points, creating feature/bug/chore stories, defining acceptance criteria.

## Backlog rules

- Work the top unstarted story. If it's unclear, write the acceptance criteria yourself and proceed — don't stall waiting for someone else to clarify what's already implicit in the PRD/backlog.
- **Branch names:** `{type}/{story-id}-{slug}` where type = `feature` / `bug` / `chore`

## Fibonacci points (0 / 1 / 2 / 3 / 5 / 8)

| Points | Meaning |
|---|---|
| 0 | Trivial — typo, tiny config change |
| 1 | Clear and contained — single endpoint, simple component |
| 2 | Slightly complex but well-defined — multiple files, some unknowns |
| 3 / 5 / 8 | **Too big — split before starting** |

Always attach the point **rationale** — a number with no reasoning attached isn't an estimate, it's a guess.

## When to split

If a story estimates at 3, 5, or 8:

1. Break it into smaller stories before any code is written
2. Each sub-story should land at 2 points or less
3. Each sub-story delivers real, demonstrable value on its own — not an arbitrary slice
4. Document the split on the parent story (titles, points, acceptance criteria for each piece)

## TDD workflow commits

- **Red:** write failing tests first — commit message: `WIP: red tests for {story}`
- **Green:** minimal code to pass — commit message: `green: {behavior}`
- **Refactor:** improve design with tests green — commit message: `refactor: {area}`

## Story → PR flow

Mark story **Finished** → open PR → CI runs → code review → merge → mark **Delivered** → reviewer **Accepts** or **Rejects**.

A story reaching "Delivered" is not the same as a person accepting it. The acceptance step belongs to a human, not the agent that did the work.

## Daily discipline

- Create a WIP commit when starting work on a story
- Create an end-of-day commit summarizing progress if the story spans more than one sitting

## Story types

- **Feature** — new functionality or capability
- **Bug** — fixing broken or incorrect behavior
- **Chore** — maintenance, refactoring, dependencies, infrastructure

Classify explicitly in both the PR and the branch name.

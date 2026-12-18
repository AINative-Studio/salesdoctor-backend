# Git, Commit, and PR Standards

Applies when: creating commits, writing commit messages, creating pull requests, writing PR descriptions, branching or merging code.

## Core principles

- **Small PRs** — roughly ≤300 LOC changed, as a target, not a hard wall
- **Commit often** — early, meaningful commits with clear messages
- **Linear history** — prefer rebase over merge commits
- **Professional** — no AI attribution, no tool branding, clean descriptions

## Zero-tolerance rule: no AI attribution

Never, under any circumstances, include any of the following in a commit message, PR description, issue comment, or any other repository-visible content:

- The name of the underlying AI model or tool
- "Generated with ..." / "Co-Authored-By: ..." footers referencing an AI tool
- Any emoji-prefixed "Generated with" / "Powered by" line
- Any branding or link to a third-party AI service

### Correct format

Clean, professional commit messages. A clear description of what changed. An explanation of why. No attribution, no branding, no tool references.

```
Add multi-dimension vector support

- Support for 384, 768, 1024, and 1536 dimensions
- Update validation logic for new dimensions
- Add comprehensive test coverage
```

## Branch naming

```
feature/<slug>       # new functionality
fix/<slug>            # bug fixes
chore/<slug>          # maintenance, deps, infra
hotfix/<slug>         # urgent production fixes
docs/<slug>           # documentation only
```

## Commit message format (conventional commits)

```
<type>(<scope>): <description>

[optional body]
[optional footer]
```

Types: `feat`, `fix`, `docs`, `style`, `refactor`, `test`, `chore`.

## What every PR must include

- **Problem/context** — what issue this solves and why
- **Solution summary** — how the change addresses it
- **Test plan** — commands run, and their actual results
- **Risk/rollback** — what could go wrong, and how to revert
- **Story link, type, and point estimate**

## Merge policy

- Merge only if CI is green
- A merge to the main branch auto-deploys to staging (where that pipeline exists)
- Production always requires a separate tag or explicit approval — never the same action as merging a PR

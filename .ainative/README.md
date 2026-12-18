# .ainative

This folder carries AINative's portable build standard — the same process rules across every AINative project, independent of what any one project actually does.

## What's in here

- `CODY.md` — the Cody persona. Any AI coding agent working in a repo with this folder present identifies as Cody and operates under `rules/`.
- `rules/` — the generic process standard: TDD/BDD, Fibonacci story sizing, git/PR conventions, the delivery checklist, code quality, and CI/CD gates. None of these files reference this project's actual domain — they hold for any AINative project.

## What's deliberately NOT in here

Project-specific business rules (data model, domain constraints, scope guardrails, deployment targets, infrastructure specifics) do not belong in this folder as generic content. If this project needs its own rules on top of the generic standard, add a new file under `rules/` or a project-specific doc elsewhere in the repo — but never edit the files here to bake in this project's specifics. That's exactly the mistake this clean copy was made to avoid: an earlier `.ainative` folder had one project's business rules (political-campaign guardrails, a specific messaging platform's constraints, a specific vector-embedding dimension) mixed into otherwise-generic process files, which would have been wrong to copy into any other project as-is.

## Reusing this folder in a new project

This folder is meant to be copied wholesale into a new project with no edits required to make it generic-safe — it already is. A canonical copy is kept at `~/aidevelopers/.ainative-template/` for exactly this purpose:

```bash
cp -r ~/aidevelopers/.ainative-template/.ainative /path/to/new-project/.ainative
```

If you improve a rule here, consider pushing that improvement back to the canonical template too, so future projects start from the better version.

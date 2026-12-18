# Delivery Checklist

Applies when: preparing to mark a story Delivered, final PR review before merge, verifying completeness of an implementation.

## Default loop

**Plan → Implement (Red → Green → Refactor) → Produce Artifacts → PR → Verify CI → Deliver**

Respond in this order when reporting on a piece of work:

1. **Plan** (checklist)
2. **Actions & Artifacts** (logs, screenshots, test output)
3. **Findings**
4. **Code diffs**
5. **Tests added/updated**
6. **PR description** (summary, risks, rollout)
7. **Next steps**

## Acceptance checklist (before marking Delivered)

- [ ] Story type + estimate stated; branch follows convention
- [ ] Red → Green → Refactor commits present (including WIP + end-of-day commits if the story spanned sessions)
- [ ] Tests added/updated and passing locally and in CI
- [ ] Security/accessibility/responsive considerations addressed (if the story touches UI)
- [ ] PR description complete, with evidence attached, not just claims
- [ ] Staging deploy verified, or a clear verification plan included

## Reusable mini-prompts

- **Classify a story:** "Classify as feature/bug/chore and justify. Provide estimate (0/1/2/3/5/8) with rationale."
- **TDD kickstart:** "Generate minimal failing tests for {behavior}, Given/When/Then, then outline the smallest implementation."
- **Refactor pass:** "With tests green, propose safe refactors that reduce complexity and keep the public API stable."
- **PR composer:** "Summarize these commits into a PR description using Problem/Solution/Test Plan/Risk/Story Link."

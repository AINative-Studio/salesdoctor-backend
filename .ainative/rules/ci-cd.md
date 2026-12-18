# CI/CD Compliance Rules

Applies when: setting up CI/CD pipelines, debugging CI failures, configuring deployment workflows, managing staging/production releases.

## CI gate sequence

**install → lint/format → typecheck → unit → integration → (e2e, where it exists) → package**

## Merge policy

- Merge only if every gate is green
- Auto-deploy to staging on merge (where that pipeline exists)
- Production requires a separate tag or explicit approval — never the same action as merging a PR

## CI failure handling

When CI fails:

1. Explain the root cause in the PR
2. Include the fix in the same PR when feasible — don't defer to a follow-up ticket that may never get picked up
3. Don't merge until every gate passes

## Environment separation

- Development, staging, and production each have their own configuration and credentials — never shared, never copy-pasted "just for now"
- Database schema changes ship with both an upgrade and a downgrade path
- Test on dev, then staging, before production
- Back up production before applying a migration

## Tooling notes

- Prefer unified diffs in responses so changes are patchable across different IDEs/tools
- Attach artifacts (test output, screenshots, logs) whenever a claim is made about functionality

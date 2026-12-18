# Code Quality Standards

Applies when: writing new code, reviewing code for style/security, implementing UI, addressing security concerns, ensuring accessibility compliance.

## Coding style

- **Naming** — camelCase for vars/functions (snake_case in Python); PascalCase for classes/types
- **Formatting** — consistent indentation; wrap thoughtfully, don't let lines run away
- **Comments** — meaningful and current; delete stale comments rather than leaving them to rot
- **Security** — never log secrets/PII; validate all input; least privilege by default
- **Errors/logs** — explicit error types; structured logs by level; actionable messages

## Accessibility and UX quality

- Favor semantic roles/labels; keyboard navigation and focus order must work
- Check responsive behavior at common breakpoints with notes/screenshots when the story touches UI
- Use deterministic test IDs; avoid brittle CSS/XPath selectors

## Security and compliance guardrails

- No real credentials in code, tests, or screenshots — ever
- Use test accounts/fixtures; redact secrets in any shared output
- Follow least-privilege and input validation at every boundary
- Document threat considerations in the PR when relevant

## Data standards (apply regardless of stack)

- **Tenant isolation is structural, not incidental.** Every query that touches shared/multi-tenant data filters by the owning scope (project/company/tenant id) — written into the query itself and verified by a test, never assumed from the API layer alone.
- **History is append-only where it represents an audit trail.** Don't let past events get silently rewritten.
- **Soft delete by default** for user-facing/business records; hard delete only for things like expired sessions or temp files.
- **Every derived/calculated number states its source and when it was computed.** A value that couldn't be computed shows as missing — never silently as zero.

## API conventions

- **HTTP methods:** `GET` retrieves (idempotent, no body), `POST` creates, `PUT` replaces, `PATCH` partially updates, `DELETE` removes
- **Paths:** lowercase, kebab-case, plural nouns for collections (`GET /contacts`, `GET /contacts/{id}`)
- **Pagination is mandatory on every list endpoint**
- **Consistent response envelope:**

```json
// success
{ "success": true, "data": { ... }, "meta": { "page": 1, "limit": 20, "total": 100 } }

// failure
{ "success": false, "error": { "code": "VALIDATION_ERROR", "message": "...", "details": { ... } } }
```

# Mandatory TDD/BDD

Applies when: writing any new code or feature, fixing bugs, refactoring, creating pull requests, closing issues.

## Core principles

- **BDD style** — use `describe`/`it` (or Given/When/Then) for unit, integration, and functional/API tests
- **Test-first** — write a failing test before implementation
- **Deterministic** — use data-testid, role, or label selectors; never brittle CSS/XPath
- **Fast and light** — prefer fast unit/integration tests; reserve heavy e2e for nightly runs unless the story requires it

## Example BDD structure

```js
describe('Calculator', () => {
  describe('addition', () => {
    it('adds two positive numbers', () => {
      expect(add(5, 7)).to.equal(12);
    });
  });
});
```

## Mandatory test execution

Before claiming tests pass or closing any issue:

1. **Actually run the test suite**, with coverage
2. **Verify it passes** — confirm green status, not just no syntax errors
3. **Check coverage** — confirm the project's minimum is met (default: 80% overall, 100% for critical/security paths, unless the project states otherwise)
4. **Include the real output** in the PR/commit/issue — not a description of what you expect it to say

### Forbidden

- Writing tests but not running them
- Claiming "tests passing" without pasting the actual output
- Stating a coverage percentage without an actual coverage report
- Closing issues without running the suite
- Assuming code works from reading it, without running anything

### Required evidence format

```
## Test Execution Evidence

### Command run:
pytest tests/test_feature.py -v --cov=app.feature

### Output:
test_creates_record PASSED                                    [ 50%]
test_rejects_invalid_input PASSED                              [100%]
==================== 2 passed in 0.41s ====================
Coverage: 87%
```

## Why this matters

Tests may have import errors or assertion failures a syntax read won't catch. A coverage claim without a report may be lower than stated. Finding failures before merge is categorically cheaper than finding them after.

**This is a zero-tolerance rule.** Always run tests and provide proof.

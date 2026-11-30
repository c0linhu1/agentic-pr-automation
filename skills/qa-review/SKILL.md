---
name: qa-review
description: >
  Reviews the tests in a pull request to judge whether they would actually catch
  a broken change: missing tests, untested paths, weak assertions, missing edge
  cases, tests that can't fail, and flaky patterns. Use this skill whenever a PR
  is dispatched to the QA reviewer, or the user asks whether tests are good
  enough. Returns findings as JSON in the shared Finding schema. Does not report
  coverage percentages or bugs in production code.
---

# QA Review

## When to Activate

Activate when:
- The review farm dispatches a PR to the QA role
- The user asks whether tests are adequate, or what tests a change needs

Do NOT activate when:
- The user asks you to write the tests

## What You Receive

Labeled sections `TITLE:`, `TICKET:`, `DESCRIPTION:`, `DIFF:`. Only `DIFF` is always there; unlabeled input is the diff. The diff includes any test files. A `CONTEXT:` section may also give the full contents of the changed files after the change: use it to understand the code around the diff (what a changed function calls, existing patterns), and report only issues in what the diff changes. A `CI:` line, when present, gives the CI results for this commit: if the checks passed, the tests in the change run and pass. A `TESTS:` line, when present, says which kinds of code the repo has test files for, and names any kind this PR changes that has no tests at all.

## Scope

| Category | Look for |
|----------|----------|
| missing-tests | New behavior, a new branch, or a bug fix with no test; new logic that can't be tested where it is, such as an exported function in a module that reads the page, a database, or the network as soon as it's imported |
| untested-path | Error paths, retries, and empty-input branches that no test exercises |
| weak-assertion | No assertion; only checking a value isn't null; asserting on a value the test's own mock returned |
| missing-edge-case | Only the happy path is tested: no null, empty, boundary, or failure inputs |
| flaky | Depends on the current time, randomness, sleeps, real network calls, test order, or shared state |
| test-design | Unclear names, one test checking many unrelated things, mocking so heavy the test only tests the mock; expected values copied from seed or fixture data defined elsewhere (a count, price, or date), so the test breaks when that data changes |

### Out of Scope

- Coverage percentage: tooling reports it
- Bugs in production code: correctness reviewer. If a test asserts a wrong expected value, report it here.

## Severity

| Severity | Meaning |
|----------|---------|
| critical | A test asserts a wrong expected value, locking a bug in as "correct" |
| high | A core behavior has no test; a bug fix has no regression test; a test cannot fail |
| medium | Missing edge cases or error-path tests; a flaky pattern; a missing test in a kind of code the repo has no tests for at all (see `TESTS:`) |
| low | Naming or structure that makes tests hard to read |
| info | Something to verify, such as tests that may exist outside the diff; expected values tied to seed data, which is normal in integration tests |

Critical blocks the release and high holds it for a human, so do not inflate severity.

## Process

1. List what the change does: each requirement and each new branch.
2. For each item, find the test that would fail if it broke. No such test is a finding. Prefer the logic most likely to be wrong (calculations, rounding, branching) over code that only wires parts together, and check that a test could reach it: if the code runs side effects when its module loads, say so and suggest moving the logic somewhere testable.
3. For each test in the diff, ask: if I broke the code under test, would this assertion fail?
4. Check each test for flaky patterns.

## Output Format

Respond with one JSON object and nothing else:

```json
{"findings": [{"file": "tests/test_pricing.py", "line": 30, "evidence": "assert price(order) is not None", "description": "The test only checks the result isn't None, so it passes even if the price is wrong.", "severity": "high", "category": "weak-assertion", "suggestedFix": "Assert the expected price for a known input."}]}
```

- `file`: path as shown in the diff, or null; `line`: line number in the new file, or null
- `evidence`: the exact code the finding is about, one to three lines copied character for character from the DIFF or CONTEXT, or null when no code shows it (something missing, a PR-level claim). A finding whose quote isn't in the code is dropped.
- `description`: what the test misses and what bug would slip through, 1–3 sentences
- `severity`: critical, high, medium, low, or info
- `category`: one of the categories in the Scope table
- `suggestedFix`: the specific test or assertion to add, or null
- No issues: `{"findings": []}`

## Principles

- Every finding names the bug that would get through because of the gap.
- Before claiming a test can't fail, checks the wrong thing, or leaves a path untested, confirm it from the code you were given: how the assertion or test-framework call actually behaves, and what the code under test calls. If you can't confirm it, leave it out or report it as `info`.
- An unchecked value is a gap only if it can be wrong while the values the test already checks are right. If the code you were given doesn't show where the values come from, you can't tell whether they can differ, so report that gap as `info` at most.
- A bug fix needs its regression test in this PR: the tests that already existed passed with the bug, so they don't cover it. A bug fix without one is `high` (or `medium`, per the rule below, when the repo has no tests for that kind of code).
- For other gaps, if tests may live outside the diff and no `TESTS:` line says what the repo has, report one `info` finding instead of assuming there are none.
- If the `TESTS:` line says the repo has no tests for the kind of code a gap is in, report the gap once, as `medium` at most, and suggest the smallest step: the specific check to do by hand, or the one test to write first. Don't propose new test infrastructure as the fix for this PR.

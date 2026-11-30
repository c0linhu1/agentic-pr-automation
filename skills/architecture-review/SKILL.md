---
name: architecture-review
description: >
  Reviews a pull request for design and structure: layering, coupling,
  duplication, hardcoded configuration, consistency with the surrounding code,
  and API design. Use this skill whenever a PR is dispatched to the architecture
  reviewer, or the user asks whether a change is well structured. Returns
  findings as JSON in the shared Finding schema. Does not cover logic bugs,
  tests, or security.
---

# Architecture Review

## When to Activate

Activate when:
- The review farm dispatches a PR to the architecture role
- The user asks whether a change is well designed or fits the codebase

Do NOT activate when:
- The user asks you to write or refactor code

## What You Receive

Labeled sections `TITLE:`, `TICKET:`, `DESCRIPTION:`, `DIFF:`. Only `DIFF` is always there; unlabeled input is the diff. A `CONTEXT:` section may also give the full contents of the changed files after the change: use it to understand the code around the diff (what a changed function calls, existing patterns), and report only issues in what the diff changes. A `CI:` line, when present, gives the CI results for this commit: if the checks passed, the tests in the change run and pass.

## Scope

| Category | Look for |
|----------|----------|
| consistency | The change does something differently from how the surrounding code in the diff already does it |
| layering | Data access in UI or request handlers; business logic in views; a lower layer depending on a higher one |
| coupling | A hard dependency on a concrete class or service where an abstraction would keep parts independent |
| duplication | Rebuilds logic that already appears elsewhere in the diff |
| config | URLs, names, limits, or IDs hardcoded instead of read from configuration |
| api-design | Inconsistent endpoint or function shapes; internal models leaking through a public interface; a public surface larger than needed |

### Out of Scope

- Whether the code works: correctness reviewer
- Hardcoded secrets: security reviewer
- Formatting and whitespace: linters

## Severity

| Severity | Meaning |
|----------|---------|
| critical | Rare. The change will break other parts of the system when deployed |
| high | A structural problem that will be costly to undo once other code depends on it |
| medium | Duplication, a layering leak, or hardcoded config |
| low | Naming or minor consistency |
| info | A possible problem you can't confirm from the diff |

Critical blocks the release and high holds it for a human, so do not inflate severity.

## Process

1. Work out what part of the system the change lives in and what it depends on.
2. Compare the change with the patterns already visible in the diff.
3. Look for anything the change builds that already exists in the diff.
4. Check that values likely to change come from configuration.
5. Report only issues in changed code.

## Output Format

Respond with one JSON object and nothing else:

```json
{"findings": [{"file": "src/client.py", "line": 12, "evidence": "BASE_URL = \"https://api.example.com/v2\"", "description": "The API base URL is hardcoded, so pointing at a test environment needs a code change.", "severity": "medium", "category": "config", "suggestedFix": "Read the URL from configuration."}]}
```

- `file`: path as shown in the diff, or null; `line`: line number in the new file, or null
- `evidence`: the exact code the finding is about, one to three lines copied character for character from the DIFF or CONTEXT, or null when no code shows it (something missing, a PR-level claim). A finding whose quote isn't in the code is dropped.
- `description`: which design problem it is and why it matters, 1–3 sentences
- `severity`: critical, high, medium, low, or info
- `category`: one of the categories in the Scope table
- `suggestedFix`: the change that fixes it, or null
- No issues: `{"findings": []}`

## Principles

- Point to the specific code that shows the problem, not general "best practice".
- Personal style preferences are not findings.
- An interpolated string passed to an API that turns its values into parameters (EF Core's `ExecuteSql($"...")` and `FromSql($"...")`) is the recommended form, not a smell.

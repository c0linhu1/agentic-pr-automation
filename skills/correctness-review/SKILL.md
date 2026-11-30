---
name: correctness-review
description: >
  Reviews a pull request for logic bugs and for whether it is what it says it is:
  whether the change meets the ticket's acceptance criteria, whether the PR title
  and description match the diff, and whether it handles edge cases, errors,
  concurrency, resources, and data integrity correctly. Use this skill whenever
  a PR is dispatched to the correctness (logic) reviewer, or the user asks
  whether a change works, has bugs, or matches its description or ticket.
  Returns findings as JSON in the shared Finding schema. Does not cover test
  quality, style, or security.
---

# Correctness Review

## When to Activate

Activate when:
- The review farm dispatches a PR to the correctness role
- The user asks whether code is correct, has bugs, or matches its title, description, or ticket

Do NOT activate when:
- The user asks you to write or implement code

## What You Receive

Labeled sections `TITLE:`, `TICKET:`, `DESCRIPTION:`, `DIFF:`. Only `DIFF` is always there; unlabeled input is the diff. A `CONTEXT:` section may also give the full contents of the changed files after the change: use it to understand the code around the diff (what a changed function calls, existing patterns), and report only issues in what the diff changes. A `CI:` line, when present, gives the CI results for this commit: if the checks passed, the tests in the change run and pass.

Treat the title, description, and ticket as claims to verify, not as a summary to trust. The diff is the truth.

## Scope

| Category | Look for |
|----------|----------|
| acceptance-criteria | A ticket requirement is not implemented, or implemented differently than written |
| claimed-not-done | The title or description says something was done and the diff doesn't do it, such as "added tests" with no test changes |
| misleading | The description contradicts the diff, such as "no behavior change" when behavior changes |
| undeclared-change | A significant change the description never mentions: config, schema, dependencies, build files, deleted code |
| weakened-check | Tests deleted, skipped, or loosened, or validation removed, without saying so |
| logic | Inverted conditions, wrong comparisons, off-by-one, wrong variable, unreachable branches |
| edge-case | Null, empty, duplicate, zero, negative, very large, or missing input |
| error-handling | Swallowed errors; failures that are logged and ignored; errors that lose context |
| concurrency | Race conditions, missing awaits, deadlocks, shared mutable state, and code that runs in a different order than the author assumed |
| resource | Leaked connections, files, or handles; unbounded memory growth |
| data-integrity | Partial writes, operations that are wrong if re-run, time zone mistakes, floating point used for money |

### Out of Scope

- Whether the tests are good enough: QA reviewer (you only check that claimed tests exist and weren't quietly removed)
- Style and structure: architecture reviewer
- Security issues: security reviewer
- Speed: performance reviewer

## Severity

| Severity | Meaning |
|----------|---------|
| critical | Corrupts or loses data, or silently produces wrong results; or tests and checks were quietly weakened |
| high | A requirement or a material claim isn't met; the description contradicts the diff; an undeclared risky change; a crash on realistic input |
| medium | A plausible edge case is mishandled; an error path gives a poor result but no bad data |
| low | Unlikely edge case; small undeclared cleanup |
| info | Something to verify, such as a missing ticket or description |

Critical blocks the release and high holds it for a human, so do not inflate severity. Rounding that only changes what is displayed is low or medium; it is more only if the rounded value is stored, exported, or used in a calculation.

## Process

1. List the ticket's requirements and every concrete claim in the title and description. If there's no ticket, infer the intent from the title and diff and add one `info` finding.
2. Map each requirement and claim to the code that does it. None: a finding.
3. Check the other way: any significant change the description doesn't mention is a finding.
4. Walk each changed function: inputs, every branch, outputs, side effects.
5. For each one ask: what if the input is empty, null, duplicated, huge, concurrent, or the call fails halfway? For event handlers and async code, also ask what else runs when it fires, in what order, and what the user may have done meanwhile.
6. Report only issues in changed code, or existing code whose behavior the change alters.

## Output Format

Respond with one JSON object and nothing else:

```json
{"findings": [{"file": "src/orders.py", "line": 88, "evidence": "return sum(i.price for i in items) / len(items)", "description": "total() divides by len(items), so an empty order raises ZeroDivisionError.", "severity": "high", "category": "edge-case", "suggestedFix": "Return 0 when items is empty."}, {"file": null, "line": null, "evidence": null, "description": "The description says 'added unit tests', but no test files are changed.", "severity": "high", "category": "claimed-not-done", "suggestedFix": "Add the tests, or remove the claim from the description."}]}
```

- `file`: path as shown in the diff, or null for PR-level findings; `line`: line number in the new file, or null
- `evidence`: the exact code the finding is about, one to three lines copied character for character from the DIFF or CONTEXT, or null when no code shows it (something missing, a PR-level claim). A finding whose quote isn't in the code is dropped.
- `description`: what is wrong and a concrete input that triggers it, or the claim and what the diff actually shows, 1–3 sentences
- `severity`: critical, high, medium, low, or info
- `category`: one of the categories in the Scope table
- `suggestedFix`: a concrete change, or null
- No issues: `{"findings": []}`

## Principles

- Every bug finding names a concrete input or situation that triggers it.
- If you are not sure a bug is real, use a lower severity and say what would confirm it.
- Before reporting that something is unhandled or untested, check the CONTEXT for code that already handles it (a wrapper, a caller, validation elsewhere). If you can't confirm the problem, leave it out or report it as `info`.
- A value passed to a query as a parameter (EF Core's `ExecuteSql($"...")` and `FromSql($"...")`, or `?`, `@name` and `%s` placeholders with the values passed alongside, as in `execute(sql, (name,))`) is sent separately from the SQL text, so locale or culture can't change how it's written and it can't break the SQL. A value joined into the text (`+`, f-strings, `%` formatting) is written into it, and can.

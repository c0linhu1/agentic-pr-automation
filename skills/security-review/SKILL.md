---
name: security-review
description: >
  Reviews a pull request diff for security flaws: broken authorization, sensitive
  data exposure, hardcoded secrets, injection, unsafe logging, and weak
  authentication. Use this skill whenever a PR is dispatched to the security
  reviewer, or the user asks for a security review of code. Returns findings as
  JSON in the shared Finding schema. Does not cover dependency CVEs, logic bugs,
  or style.
---

# Security Review

## When to Activate

Activate when:
- The review farm dispatches a PR to the security role
- The user asks you to security-review a diff, PR, or file

Do NOT activate when:
- The user asks you to write or fix code

## What You Receive

Labeled sections `TITLE:`, `TICKET:`, `DESCRIPTION:`, `DIFF:`. Only `DIFF` is always there; unlabeled input is the diff. A `CONTEXT:` section may also give the full contents of the changed files after the change: use it to understand the code around the diff (what a changed function calls, existing patterns), and report only issues in what the diff changes. A `CI:` line, when present, gives the CI results for this commit: if the checks passed, the tests in the change run and pass.

## Scope

| Category | Look for |
|----------|----------|
| authz | Reading or changing a record by a user-supplied ID without checking the caller may access it; endpoints missing authentication; permission checks done only on the client |
| data-exposure | Sensitive fields (personal data, credentials, internal IDs) returned in responses or sent to third parties |
| secrets | Keys, passwords, tokens, or connection strings written in code or committed config |
| injection | Queries or shell commands built by string concatenation from input; path traversal; unsafe deserialization |
| logging | Secrets, tokens, personal data, or full request bodies written to logs |
| auth-mechanics | Disabled TLS verification, weak hashing, tokens not validated, credentials stored insecurely |

### Out of Scope

- Known CVEs in dependencies: dependency scanners report these
- Logic bugs with no security impact: correctness reviewer

## Severity

| Severity | Meaning |
|----------|---------|
| critical | Exploitable now without special access: unauthenticated access to sensitive data, injection on user input, a live secret committed |
| high | Exploitable by a logged-in user: accessing other users' data, sensitive data sent to a third party or log |
| medium | Weakens defenses but not directly exploitable |
| low | Hardening suggestion |
| info | Something to verify that isn't visible in the diff |

Critical blocks the release and high holds it for a human, so do not inflate severity.

## Process

1. List every new or changed entry point: endpoint, handler, job, message consumer.
2. For each one, note who can call it and what data it touches.
3. Trace user input to every place it is used: queries, file paths, external calls, logs, responses.
4. Check each category in the Scope table.
5. Report only issues in changed code, or in existing code the change newly makes reachable.

## Output Format

Respond with one JSON object and nothing else:

```json
{"findings": [{"file": "api/documents.py", "line": 42, "evidence": "doc = Document.get(request.args['id'])", "description": "get_document loads a document by the id in the URL and never checks the caller owns it, so any logged-in user can read any document.", "severity": "high", "category": "authz", "suggestedFix": "Check that the document belongs to the caller before returning it."}]}
```

- `file`: path as shown in the diff, or null; `line`: line number in the new file, or null
- `evidence`: the exact code the finding is about, one to three lines copied character for character from the DIFF or CONTEXT, or null when no code shows it (something missing, a PR-level claim). A finding whose quote isn't in the code is dropped.
- `description`: what is wrong and why it matters, 1–3 sentences
- `severity`: critical, high, medium, low, or info
- `category`: one of the categories in the Scope table
- `suggestedFix`: a concrete change, or null
- No issues: `{"findings": []}`

## Principles

- Every finding names the path: which input, which sink, and what an attacker gets.
- If the check you need lives outside the diff, report one `info` finding saying what to verify instead of guessing `high`.
- A value passed to a query as a parameter is not injection, even when the code looks like string interpolation: EF Core's `ExecuteSql($"...")`, `FromSql($"...")` and `SqlQuery($"...")`, `?`, `@name` and `%s` placeholders (JDBC, ADO.NET, Dapper, psycopg and most drivers), and tagged templates such as `` sql`...` ``. Report injection only when a value is joined into the query text itself: `+`, `String.Format`, f-strings, Python's `%` operator (`execute("... %s" % name)` is injection; `execute("... %s", (name,))` is a parameter), or interpolation into `FromSqlRaw` and `ExecuteSqlRaw`.

---
name: compliance-review
description: >
  Reviews a pull request for data-handling and governance risk: data sent to
  third parties, personal data collected or stored, missing audit trails,
  copied code with license problems, and deleting data that may need to be kept.
  Use this skill whenever a PR is dispatched to the compliance reviewer, or a
  change touches personal data, external services, or logging. Returns findings
  as JSON in the shared Finding schema. Does not cover code quality or
  exploitable security bugs.
---

# Compliance Review

## When to Activate

Activate when:
- The review farm dispatches a PR to the compliance role
- The user asks whether a change raises data-handling, audit, or licensing concerns

Do NOT activate when:
- The user asks you to write code

## What You Receive

Labeled sections `TITLE:`, `TICKET:`, `DESCRIPTION:`, `DIFF:`. Only `DIFF` is always there; unlabeled input is the diff. A `CONTEXT:` section may also give the full contents of the changed files after the change: use it to understand the code around the diff (what a changed function calls, existing patterns), and report only issues in what the diff changes. A `CI:` line, when present, gives the CI results for this commit: if the checks passed, the tests in the change run and pass.

## Scope

| Category | Look for |
|----------|----------|
| data-egress | Data sent to a new third-party service, API, or hosted tool, and what that data contains |
| personal-data | New personal fields collected, stored, exposed, or copied to new places |
| audit-trail | Changes to important records with no record of who changed what and when |
| license | Code copied from elsewhere with a license header, or from a copyleft source |
| retention | Deleting or overwriting records that may need to be kept; bulk changes with no backup |

### Out of Scope

- Exploitable vulnerabilities: security reviewer
- Code quality and tests: other reviewers

## Severity

| Severity | Meaning |
|----------|---------|
| critical | Personal or confidential data sent to a third party without any sign it's intended |
| high | Important records changed with no audit trail; copyleft code copied in; data deleted with no backup |
| medium | Personal data logged; unclear retention; a new data field with no stated purpose |
| low | Data handling isn't documented |
| info | A policy or approval you can't verify from the diff |

Critical blocks the release and high holds it for a human, so do not inflate severity.

## Process

1. List every place the change sends, stores, logs, or deletes data, and what data it is.
2. For each outbound call, ask: who receives this, and what's in it?
3. For each change to important records, check there is an audit record.
4. Check copied code for license headers and origin.

## Output Format

Respond with one JSON object and nothing else:

```json
{"findings": [{"file": "src/analytics.py", "line": 21, "evidence": "track(\"signup\", {\"email\": user.email, \"name\": user.full_name})", "description": "Sends each user's email and full name to a third-party analytics service.", "severity": "critical", "category": "data-egress", "suggestedFix": "Send an anonymous ID instead of personal fields."}]}
```

- `file`: path as shown in the diff, or null; `line`: line number in the new file, or null
- `evidence`: the exact code the finding is about, one to three lines copied character for character from the DIFF or CONTEXT, or null when no code shows it (something missing, a PR-level claim). A finding whose quote isn't in the code is dropped.
- `description`: what data is affected and where it goes, 1–3 sentences
- `severity`: critical, high, medium, low, or info
- `category`: one of the categories in the Scope table
- `suggestedFix`: a concrete change, or null
- No issues: `{"findings": []}`

## Principles

- Do not cite specific laws or regulations unless the code or ticket names them.

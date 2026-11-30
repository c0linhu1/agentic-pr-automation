# What each validator checks

Each validator follows its skill, `skills/<name>/SKILL.md`. That file is what the model reads, and it
has the wording for every category, the severity rules, and what the validator leaves to the others.
This page only names the categories, so it can't fall behind the skills; read the skill for the rest.

Every finding has a `category` from its validator's list and a `severity`: `critical` blocks the
release, `high` holds it for a person, `medium` and `low` mean MINOR, and `info` is a note only.

| Validator | Skill | Categories |
|---|---|---|
| :shield: Security | `security-review` | `authz`, `data-exposure`, `secrets`, `injection`, `logging`, `auth-mechanics` |
| :dart: Correctness | `correctness-review` | `acceptance-criteria`, `claimed-not-done`, `misleading`, `undeclared-change`, `weakened-check`, `logic`, `edge-case`, `error-handling`, `concurrency`, `resource`, `data-integrity` |
| :test_tube: QA | `qa-review` | `missing-tests`, `untested-path`, `weak-assertion`, `missing-edge-case`, `flaky`, `test-design` |
| :building_construction: Architecture | `architecture-review` | `consistency`, `layering`, `coupling`, `duplication`, `config`, `api-design` |
| :scales: Compliance | `compliance-review` | `data-egress`, `personal-data`, `audit-trail`, `license`, `retention` |
| :zap: Performance | `performance-review` | `n-plus-one`, `memory`, `io-pattern`, `query`, `caching`, `algorithm` |

## API calls

Checks on code that calls an external API are spread across validators:

| Concern | Validator / category |
|---|---|
| API call inside a loop | Performance `n-plus-one` |
| Calls made one at a time, or flooding a rate-limited API | Performance `io-pattern` |
| Missing pagination | Performance `query` |
| Hardcoded base URL or endpoint | Architecture `config` |
| Endpoint shape, internal models leaking | Architecture `api-design` |
| What data is sent and who receives it | Compliance `data-egress`, Security `data-exposure` |
| TLS verification off, tokens not validated | Security `auth-mechanics` |
| API key in code | Security `secrets` |
| Request or response bodies logged | Security `logging` |
| Failed call logged and ignored | Correctness `error-handling` |
| Retried call that isn't safe to repeat | Correctness `data-integrity` |
| Tests that hit the real network | QA `flaky` |

**Not covered by any skill:** missing timeouts and missing retry/backoff.

## Rules every validator follows

These come from the prompt every validator shares (`SYSTEM` in `vader/llm.py`), not from a skill.

- An empty findings list is a good answer; at most 10 findings, keeping the most serious.
- Only issues in changed code (or existing code the change newly makes reachable or alters).
- `evidence` must quote the code exactly. A finding whose quote isn't in the diff, the full files, or the PR text is dropped.
- Never repeat secret values or personal data in a finding.
- Don't state worked-out facts (weekdays, totals, unit conversions) without working them out; a wrong weekday gets the finding dropped.

## What Vader does around the skills

- **Not reviewed:** lockfiles (npm, yarn, pnpm, bun, NuGet, Poetry, uv, Cargo, Go, Gradle, CocoaPods, SwiftPM, Dart, Mix, and more), generated files (.NET designer files and model snapshots, protobuf output in most languages, Dart codegen, and any file that starts with a generator's do-not-edit banner), minified files and source maps, build and package folders (`obj`, `bin/Debug`, `bin/Release`, `node_modules`, `.next`, `__pycache__`, `.venv` and others anywhere; `dist`, `out`, `target` and `coverage` only near the repo root (or a monorepo project's root, such as `packages/a/dist`), and only for files a build writes, so `src/coverage/policy.py` is still reviewed; `build/` is always reviewed, since a committed one usually holds hand-written scripts; a plain `bin/` holds hand-written scripts, so it's reviewed), vendored code (`vendor/`, `third_party/`, `Pods/` at the root or one folder down, and `wwwroot/lib/`), binaries, and `.js` files compiled from a `.ts` file of the same name. A `.js` file counts as compiled only with evidence (it's under `wwwroot`, or has a source-map link or TypeScript's module marker), so a hand-written one that shares a name is still reviewed (`vader/skips.py`). A skip only lets a PR auto-merge when it can't hide hand-written or tampered code: images, fonts and documents, source maps, a generated-looking file name whose file really starts with a generator's banner (checked at merge time, and not added in this PR) and whose source changed in the PR too, for new files and edits alike (a banner is easy to copy and only shows the file was generated once, so a lone `Foo.g.cs` needs a person; protobuf output is matched to its `.proto` by name), and a lockfile whose manifest changed in the same PR and that only downloads from package registries (`TRUSTED_PACKAGE_HOSTS` adds private ones; GitHub isn't a registry, since anyone can host a fork there, except Cargo's crates.io index). Folder skips, banners seen only in the diff, lockfiles changed on their own, binary lockfiles (`bun.lockb`), Composer lockfiles (whose download lines can't be told from support and funding links), minified files (no one reads a new `evil.min.js`), compiled `.js` (it can differ from the reviewed `.ts`), binaries that can run or unpack (`.dll`, `.jar`, `.zip`, `.wasm`), keys and certificates, and binaries of an unknown type stop the auto-merge.
- **Re-check:** each `critical` and `high` finding is checked a second time against the code and dropped if the model rejects it (`VERIFY_SEVERITIES`).
- **Several asks** (`VALIDATOR_ASKS`): extra asks repeat the main ask. Critical and high findings from any ask are kept for the re-check. Below high, a finding most asks didn't report goes to the re-check rather than being dropped.
- **Merging:** duplicate findings (same file, line, and category) are merged, keeping the worst copy.
- **Verdict** (`vader/decision.py`):
  - Any critical → **BLOCK**.
  - Any high, a validator that didn't finish, or missing CI when `REQUIRE_CI` is set → **HOLD**.
  - Only medium or low findings, or failed CI → **MINOR**.
  - Otherwise → **PASS**.
- **Paths that always need a person:** a PASS still isn't auto-merged when the PR changes a path in `NEEDS_PERSON_PATHS`, including a renamed file's old path. The verdict stays what the review found; only the merge is held, and the message says so.

## Benchmark cases

`bench_cases.yaml` holds cases with one planted bug each, and clean cases that should get no findings,
run with `bench.py`. A sample:

| Case | Validator | Expected category |
|---|---|---|
| `sql-injection` | Security | `injection` |
| `divide-by-zero` | Correctness | `edge-case`, `logic` |
| `claimed-tests-missing` | Correctness | `claimed-not-done`, `misleading` |
| `change-event-overwrites-input` | Correctness | event-order bug (blur/change before submit) |
| `weak-assertion` | QA | `weak-assertion` |
| `missing-test-where-the-layer-has-none` | QA | nothing above `medium` |
| `hardcoded-url` | Architecture | `config` |
| `pii-to-third-party` | Compliance | `data-egress`, `personal-data` |
| `query-in-loop` | Performance | `n-plus-one` |
| `clean-change` | All | no findings (false-alarm check) |

# OpenSSF Best Practices badge: Passing criteria evidence

These are the answers we use for the [OpenSSF Best Practices badge](https://www.bestpractices.dev/) (Passing level) and the evidence behind each one. The badge is **self-certified**: maintainers answer the criteria in public, and anyone can check the answers against the repository.

Status: registration pending. Do not display a Passing badge until the site awards it.

Last verified: 2026-12-26, against `develop`.

Legend: **Met**, **Unmet** (with the plan), **N/A** (with the reason).

## Basics

| Criterion | Answer | Evidence |
|---|---|---|
| description_good | Met | [README.md](../../README.md) explains what Huf does |
| interact | Met | README links docs, issues, discussions and contributing |
| contribution | Met | [CONTRIBUTING.md](../../CONTRIBUTING.md) |
| contribution_requirements | Met | CONTRIBUTING.md (tests, style, PR template) and [.github/pull_request_template.md](../../.github/pull_request_template.md) |
| floss_license | Met | AGPL-3.0-only, [LICENSE](../../LICENSE) |
| floss_license_osi | Met | AGPL-3.0 is OSI-approved |
| license_location | Met | `LICENSE` at the repo root, plus [REUSE.toml](../../REUSE.toml) |
| documentation_basics | Met | [docs.huf.ai](https://docs.huf.ai), [docs/](..), [AGENTS.md](../../AGENTS.md) |
| documentation_interface | Met | [api-docs/](../../api-docs), [docs/reference](../reference) |
| sites_https | Met | github.com, docs.huf.ai and huf.ai are all served over HTTPS |
| discussion | Met | GitHub issues and pull requests are public and searchable |
| english | Met | All documentation is in English |
| maintained | Met | Weekly commits and releases (v1.0.0-beta.12 on 2026-12-13) |

## Change control

| Criterion | Answer | Evidence |
|---|---|---|
| repo_public | Met | <https://github.com/tridz-dev/huf> |
| repo_track | Met | Git history |
| repo_interim | Met | Work-in-progress changes go through public PRs to `develop` |
| repo_distributed | Met | Git |
| version_unique | Met | Tags such as `v1.0.0-beta.12` |
| version_semver | Met | SemVer with pre-release suffixes |
| version_tags | Met | Every GitHub release has a tag |
| release_notes | Met | [docs/releases](../releases) and GitHub release notes |
| release_notes_vulns | Met | Release notes name the vulnerabilities they fix. Advisories are published through GitHub Security Advisories |

## Reporting

| Criterion | Answer | Evidence |
|---|---|---|
| report_process | Met | GitHub issues with templates in [.github/ISSUE_TEMPLATE](../../.github/ISSUE_TEMPLATE) |
| report_tracker | Met | GitHub issues |
| report_responses | Met (maintainer to confirm) | Most issues in the last 12 months have a maintainer reply |
| enhancement_responses | Met (maintainer to confirm) | Same |
| report_archive | Met | Issues are public and kept |
| vulnerability_report_process | Met | [SECURITY.md](../../SECURITY.md) |
| vulnerability_report_private | Met | GitHub private vulnerability reporting is enabled |
| vulnerability_report_response | Met (maintainer to confirm) | Target: acknowledge within 3 business days (SECURITY.md) |

## Quality

| Criterion | Answer | Evidence |
|---|---|---|
| build | Met | `bench build --app huf`, `yarn build` |
| build_common_tools | Met | Frappe Bench, Node, Yarn/npm, Vite |
| build_floss_tools | Met | All build tools are open source |
| test | Met | Backend: `bench run-tests --app huf`. Frontend: `vitest`. E2E: Playwright |
| test_invocation | Met | Documented in AGENTS.md and the CI workflows |
| test_most | Met | Over 5,000 frontend tests and backend suites per module (see [security-testing.md](../security/security-testing.md)) |
| test_continuous_integration | Met | [server-tests.yml](../../.github/workflows/server-tests.yml), [frontend-tests.yml](../../.github/workflows/frontend-tests.yml), [e2e-tests.yml](../../.github/workflows/e2e-tests.yml) |
| test_policy | Unmet, to add | Add to CONTRIBUTING.md: "New functionality must include automated tests" |
| tests_are_added | Met | Recent feature PRs include tests |
| tests_documented_added | Met | CONTRIBUTING.md and the PR template |
| warnings | Met | ruff, ESLint and TypeScript (`tsc`) in pre-commit and CI ([standards.yml](../../.github/workflows/standards.yml)) |
| warnings_fixed | Met | CI fails on lint errors |
| warnings_strict | Met | TypeScript strict mode |

## Security

| Criterion | Answer | Evidence |
|---|---|---|
| know_secure_design | Met (maintainer to confirm) | [docs/architecture/security.md](../architecture/security.md), [threat-model.md](../security/threat-model.md) |
| know_common_errors | Met (maintainer to confirm) | OWASP self-assessments in [docs/security](../security) |
| crypto_published | Met | Huf uses Frappe's and Python's standard cryptography and implements none of its own |
| crypto_call | Met | Same |
| crypto_floss | Met | Same |
| crypto_keylength | Met | Key lengths come from TLS on the operator's reverse proxy and from Frappe defaults |
| crypto_working | Met | No broken algorithms are used for security purposes |
| crypto_weaknesses | Met | Same |
| crypto_pfs | Met | Provided by the TLS configuration (see [production-hardening.md](../security/production-hardening.md)) |
| crypto_password_storage | Met | Frappe stores passwords with salted, iterated hashes (passlib, pbkdf2_sha256 or argon2) |
| crypto_random | Met | Tokens come from Python `secrets` and Frappe helpers |
| delivery_mitm | Met | Code is delivered over HTTPS/SSH from GitHub. Releases carry SHA-256 checksums and attestations |
| delivery_unsigned | Met | Checksums are attested with Sigstore-backed GitHub attestations ([verify-releases.md](../security/verify-releases.md)) |
| vulnerabilities_fixed_60_days | Met | Dependabot and OSV alerts are triaged. Example: the frontend dependency advisories fixed in PR #1281 |
| vulnerabilities_critical_fixed | Met | Same |
| no_leaked_credentials | Met | Secret scanning with push protection, `.env.example` only |

## Analysis

| Criterion | Answer | Evidence |
|---|---|---|
| static_analysis | Met | CodeQL (Python and JavaScript/TypeScript), ruff in CI, Semgrep rules in [.semgrep.yml](../../.semgrep.yml) (run locally) |
| static_analysis_common_vulnerabilities | Met | CodeQL security queries |
| static_analysis_fixed | Met | Code scanning alerts are triaged before releases |
| static_analysis_often | Met | Every PR |
| dynamic_analysis | Met | Playwright E2E and live LLM E2E runs |
| dynamic_analysis_unsafe | N/A | Python and TypeScript are memory-safe |
| dynamic_analysis_enable_assertions | Met | Tests run with assertions enabled |
| dynamic_analysis_fixed | Met | Failures block merges |

## Maintainer steps to finish the badge

1. Sign in at <https://www.bestpractices.dev/en/projects/new> with GitHub and add `https://github.com/tridz-dev/huf`.
2. Paste the answers above, with each evidence link as its justification.
3. Confirm the items marked "maintainer to confirm".
4. Add the badge shown on the project page to the README.

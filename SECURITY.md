# Security Policy

## Supported versions

Huf is in beta. Security fixes are made on the branches below.

| Branch / version | Supported |
| --- | --- |
| `develop` (latest) | Yes |
| Latest tagged release | Yes |
| Older releases and forks | No. Upgrade to the latest release. |

Huf runs as a Frappe app. Vulnerabilities in Frappe, ERPNext or other apps installed on the same bench should be reported to those projects.

## Reporting a vulnerability

**Do not open a public issue, discussion or pull request for a security problem.**

1. Preferred: use GitHub private vulnerability reporting at
   <https://github.com/tridz-dev/huf/security/advisories/new>.
2. Fallback, if you cannot use GitHub: email **security@tridz.com**.

Please include:

- The affected version, branch or commit, and the Frappe version.
- A description of the issue and its impact.
- Steps to reproduce or a minimal proof of concept.
- Any known workaround.
- Whether and how you want to be credited.

Do not include customer data, real credentials, API keys or personal information in a report. Use test sites and redacted values.

## Response targets

| Stage | Target |
| --- | --- |
| Acknowledge the report | Within 3 business days |
| Triage and severity assessment | Within 7 days |
| Fix for critical issues | Within 30 days |
| Fix for other issues | Scheduled by severity, communicated during triage |

We keep the reporter informed of progress and tell them if a target will be missed.

## Coordinated disclosure

- We ask reporters to keep details private until a fix is released or 90 days have passed since the report, whichever comes first. We may agree on a different date with the reporter.
- Fixes are developed in a private GitHub security advisory fork where possible.
- Once a fix is released, we publish a GitHub Security Advisory describing the issue, affected and fixed versions, and credit to the reporter (unless they prefer to stay anonymous).
- For issues that warrant it, we request a CVE through GitHub (a CVE Numbering Authority) as part of the advisory.

## Third-party dependencies

If a vulnerability is in a dependency (Python or npm), report it upstream as well. We track dependency advisories and update or pin affected packages; if Huf is exploitable through the dependency, we treat it as a Huf vulnerability and follow the process above.

## Scope and deployment responsibilities

In scope: code in this repository, including the backend app, the frontend and the shipped skills.

Out of scope: misconfiguration of a self-hosted deployment (exposed bench ports, weak administrator passwords, missing TLS), social engineering, denial of service by volume, and issues that need an already compromised administrator account.

Operators of self-hosted Huf are responsible for keeping Frappe and Huf updated, protecting LLM provider keys and other secrets, and limiting which users can create agents, tools and flows.

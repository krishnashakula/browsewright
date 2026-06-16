# Security Policy

## Supported versions

Browsewright is pre-1.0; security fixes land on the latest `0.x` release.

## Reporting a vulnerability

**Please do not open a public issue for security problems.**

Use GitHub's private reporting:
[**Report a vulnerability**](https://github.com/krishnashakula/browsewright/security/advisories/new).

We aim to acknowledge within 72 hours and to ship a fix or mitigation as quickly as
the severity warrants. Please include repro steps and the affected version.

## Scope & responsible use

Browsewright drives a real browser and can reach pages behind bot protection. A few
things that are **not** vulnerabilities but design choices:

- **Aggressive mode** (`--aggressive` / `polite=False`) intentionally bypasses CDN
  origin protection and ignores `robots.txt`. It is opt-in and gated for targets you
  own or are authorized to test. Using it elsewhere may violate a site's ToS or law
  (CFAA and equivalents) — that's on the operator, not a tool bug.
- Your **Anthropic API key** lives in a local `.env` that is git-ignored. Never commit
  it or paste it into issues/logs.

Reports about helping the tool evade detection for unauthorized scraping are out of
scope and won't be actioned.

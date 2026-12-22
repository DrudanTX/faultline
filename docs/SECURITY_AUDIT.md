# Faultline pre-release security audit

Scope: source, launch configuration, sandbox and Pay paths, tests, dependencies,
and release packaging. This is a local, defensive review. No production
endpoints were contacted and no Stripe payments were created. Status describes
the repository after the targeted fixes, within the threat model in SECURITY.md.
Line references point to the reviewed source. Existing and new tests are
identified by file below.

| # | Requirement and status | Source evidence and tests | Gap and remediation |
| --- | --- | --- | --- |
| 1 | Sandbox-only credentials — **PASS** | `faultline/stripe_sandbox.py:33–46`, `examples/pay_rails/run.py:190–202`, `harness.rb:6–10`. Existing `test_stripe.py` guard; new `test_security.py` verifies rejection before SDK construction. | Test prefixes do not authenticate account ownership. Keep dedicated keys outside the repository. |
| 2 | Reject live objects and events — **PASS** | `stripe_sandbox.py:26–28,48–61,93–110,117–150`; `examples/pay_rails/harness.rb:46–52`. `test_stripe.py` covers a live SDK result and a signed live event. | Refunds lacking their own flag are checked via the associated intent. Retain fail-closed checks for new object types. |
| 3 | Authorized isolated targets — **PARTIAL** | Built-in allowlist `faultline/engine.py:35–49`; Pay checkout validation and opt-in `examples/pay_rails/run.py:28–41,179–218`. New dirty-checkout regression. | The operator attests authorization. Ignored checkout files, Ruby dependencies, and launch environment are trusted. Use a disposable clean workspace or isolated OS account when crossing trust boundaries. |
| 4 | Read-only application probe — **PASS** | `examples/pay_rails/run.py:95–108` uses SQLite URI `mode=ro` and a parameterized SELECT. Pay offline preflight exercises the probe; `test_external.py` checks normalized records. | Rails actions need writes to the disposable test database. Do not repurpose their process as a read-only observer. |
| 5 | Redaction and evidence minimization — **PARTIAL** | `faultline/api.py:21–32`, `faultline/artifacts.py:18–21`, `faultline/cli.py:129–145,261–267`, `stripe_sandbox.py:48–61,117–151,244–292`; `examples/pay_rails/run.py:76–86`. New tests cover SDK error redaction, CLI redaction function, and API validation. | Raw upstream Rails logs and arbitrary local files are outside this guarantee. Use a private test workspace and review evidence before sharing. |
| 6 | No external telemetry or unauthorized transmission — **PARTIAL** | `stripe_sandbox.py:40`, `examples/pay_rails/harness.rb:21`, `faultline/api.py:21`, `faultline/static/index.html:54`. New telemetry and local-only docs tests. | No egress sandbox. SDK traffic, permitted dependencies, and environment-configured proxies are external trust dependencies. Enforce outbound allowlists for higher assurance. |
| 7 | No unrestricted remote testing — **PASS** | `faultline/api.py:37–59,131–167` allows built-in targets only; Pay is CLI-only. `test_cli_api.py` covers Host, invalid target settings, and cross-origin mutation. | Host checks are not authentication. Do not publish the server or add unrestricted target URLs. |
| 8 | Webhook signature verification — **PASS** | `faultline/api.py:170–190` forwards original bytes; `stripe_sandbox.py:117–151` uses the official SDK and checks run/payment IDs. `test_stripe.py` covers tampered bytes, signed live events, and unmatched IDs. | The signing secret is trusted. Rotate exposed secrets and keep the signed receiver loopback-only. |
| 9 | Localhost by default — **PASS** | `faultline/cli.py:261–267`, `compose.yml:5–6`, `Dockerfile:10`. Playwright exercises the native listener; Compose config validates. | The container binds internally to all interfaces. Do not attach it to an untrusted container network or override host publication. |
| 10 | Request, time, and concurrency bounds — **PARTIAL** | `stripe_sandbox.py:17–18,33–61,374–383`; `faultline/api.py:24,131–190`; `examples/pay_rails/run.py:65–74`, `harness.rb:20–29,67`; `faultline/search.py:22–36,77–87`. Existing SDK budget and exploration tests. | No distributed quota, total wall-clock deadline for all SDK operations, or general HTTP rate limiter. Add ingress limits and cross-process coordination before shared use. |
| 11 | Isolation between runs — **PASS** | `faultline/engine.py:35–59,204–210`, `stripe_sandbox.py:117–151,244–275`, `examples/pay_rails/run.py:206–214`. Existing replay and retry/workflow tests. | Sandbox objects persist and count against the account's test environment. Use a dedicated sandbox and clean up by scoped run ID if needed. |
| 12 | Safe configuration and YAML — **PASS** | `faultline/scenarios.py:37–58` limits file size, disallows aliases, uses safe loading and an allowlisted schema. `test_cli_api.py` covers unsafe tags, new tests cover aliases. | Shell loading is for the operator's own trusted environment file. Keep external configuration input separate from shell code. |
| 13 | Git and archive exclusions — **PASS** | `.gitignore:1–14`, `.dockerignore:1–12`, `faultline/artifacts.py:81–90`. Checked archive membership and exact configured-secret matches without printing values; added private-mode regression. | Test object IDs are retained intentionally. Existing state files keep their permissions and should be reviewed before sharing. |
| 14 | Dependency vulnerability checks — **PARTIAL** | `pyproject.toml:13–17`, `uv.lock`, `package-lock.json`, `examples/pay_rails/Gemfile`, `Dockerfile:1–6`. Advisory-backed Python, npm, and Ruby scans returned no findings on December 16, 2026. Trivy scanned the container base images and reported high-severity findings for the Python base. | The Dockerfile now installs available Debian updates. Rebuild and rescan the finished image, and disposition any remaining high-risk findings before supporting container builds. |
| 15 | Security documentation and threat model — **PASS** | `SECURITY.md:1–39` documents local trust, Compose binding, Pay boundaries, telemetry, and data retained. Cross-checked against the runtime paths and tests above. | Review the threat model again if authentication, remote execution, or shared hosting is introduced. |

## Changes and remaining limits

Disabled both Stripe SDKs' telemetry and removed CDN-hosted interactive API
docs. Generic validation responses and Stripe-pattern error redaction reduce
accidental secret echoes. New SQLite evidence is private by default. The
native launcher disables proxy headers and access logging. The Pay launcher
rejects a dirty checkout and the Ruby harness refuses to initialize a populated
database. YAML aliases and anchors are rejected.

The tool remains single-operator and local. A successful local test does not
establish production security or current dependency advisory status.

## Verification executed

- Full local pytest suite and both generated regressions: **45 passed**.
  One credentialed Stripe test was deliberately deselected.
- Playwright console test: **1 passed**. Ruff and mypy passed.
- Pay Rails preflight passed with zero Stripe requests. Docker Compose
  configuration validation passed; no image was built.
- `uv pip check` checked 37 installed packages and found compatible
  requirements. `npm ls --all` verified the installed browser test tree.
- The archive matched the reviewed release-file list. A targeted scan of
  74 files found no credential-pattern or configured-secret matches. The two
  genuine sandbox evidence files still match their original bytes.

## Final release gate review — December 16, 2026

Advisory scans queried external vulnerability databases from a developer
environment. No application source, credentials, or Stripe operations were sent.
The results apply to the dependencies resolved at the time of this check.

| Ecosystem | Tool and input | Actual result |
| --- | --- | --- |
| Python | pip-audit, exported `uv.lock` with all extras (36 resolved packages), and a separate Hatchling 1.28.0 scan | Zero known vulnerabilities reported and no skipped packages |
| npm | `npm audit --json` against the checked-in lock | Zero vulnerabilities reported at every severity |
| Ruby | Bundler Audit 0.9.3, Pay's locally resolved Gemfile.lock against Ruby Advisory DB commit `cf27dfb54c8d4d9e765143f95fa7798a2b1e3231` (1,465 advisories) | Zero findings. The optional Pay lock is local and future resolutions require a fresh audit. |
| Container build stage | Trivy 0.77.0, `ghcr.io/astral-sh/uv:0.13.15` | Zero HIGH/CRITICAL findings |
| Container runtime base | Trivy 0.77.0, `python:3.12-slim`, Debian 13.8, digest `sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016` | 60 HIGH package findings across 18 distinct CVEs, zero CRITICAL. 11 findings list fixed versions. |

The container findings include available Debian fixes for libc, OpenSSL,
zstd, and login utilities. The Dockerfile now applies distribution updates
during the build. SQLite and other base packages also had high findings with
no fixed version listed. Docker Desktop did not provide a responsive daemon,
so the changed image could not be built or rescanned here. The status of the
finished image, the applied fixes, and remaining applicability is unresolved.
Treat the optional container build as a release blocker until a rebuilt image
has been scanned and remaining findings have been remediated or documented.
The native local source path can be reviewed independently.

The exact release ZIP was compared byte-for-byte with the intended file list.
The review scanned its 82 entries for configured secret values, credential
patterns, local home paths, private evidence fields, and runtime artifact
names. Two exact, deliberately synthetic pytest fixture literals were
confirmed as false positives. No further matches were found. The archive
contains only selected normalized sandbox evidence and a reviewed simulator
screenshot. Actual sandbox object IDs remain intentionally visible.

After the changes, 54 local pytest cases, the Playwright browser test, Ruff,
and mypy passed. One credentialed Stripe test was deselected. Previous Stripe
and Pay evidence is retained. The trusted adapter, operator-controlled
isolation, outbound dependency and Stripe traffic, and per-process request
limits are documented in SECURITY.md. No new Stripe requests were made.

## Reviewer source refresh — December 21, 2026

The local native source was rechecked after connected discovery and dashboard
changes. The release test target passed 66 cases with one credentialed sandbox
case deselected; both browser workflows and three independent demo-store unit
tests passed. Ruff lint/format and mypy passed. Discovery still requires the
configured isolated project, explicit authorization, scoped reset and verified
cleanup; the dashboard endpoint supplies fixed budgets and rejects extra request
fields, non-boolean authorization and cross-origin mutations. No Stripe
operations were performed during this refresh. The December 16 advisory scan
results remain historical; the unverified container image remains a separate
release blocker. Existing verified evidence was preserved.

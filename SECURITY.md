# Security model

Faultline is a local tool for testing owned fixtures and dedicated test accounts.
The vulnerable merchant is deliberately flawed and is unsuitable for production.
The native UI binds to loopback, validates Host, rejects cross-origin API
mutations, and exposes no Stripe mutation endpoint. Compose publishes to
host loopback; the container's internal listener binds to all interfaces.
There is one in-flight exploration per API process. The local operator,
launch environment, evidence database, and installed dependencies are trusted.
There is no authentication or protection from another local user who can reach
the listener. Never expose it through a public proxy or shared network.

The engine accepts synthetic minor-unit amounts. No provider action accepts card
details or an arbitrary URL. The Stripe client is instantiated only with sandbox
key prefixes. It uses `pm_card_visa`, per-run idempotency keys, an explicit request
budget, finite socket timeout, no automatic retries, and livemode checks. The
webhook endpoint verifies the original bytes with the SDK, checks livemode and
run association, drops unrelated events, and stores a normalized allowlist
instead of the raw body. Internal repeat deliveries retain the event ID and
receive distinct delivery IDs.

Built-in Stripe SDK exceptions are reduced to the exception class. Faultline
redacts recognized Stripe key patterns in CLI errors and sandbox result errors.
The API does not echo invalid inputs, access logging is disabled in the
provided launchers, and documentation exposes a local OpenAPI schema instead
of CDN scripts. Stripe SDK telemetry is disabled. Opt-in sandbox operations
still send synthetic payment data to Stripe. Local evidence intentionally
includes sandbox object identifiers; it excludes raw webhook payloads and
complete provider responses. This is not general-purpose DLP or protection
against a malicious local database, Ruby installation, or environment.

Pay runs a clean pinned source checkout with a disposable SQLite database,
a read-only probe, and a local test signing secret. Run it only from a trusted
checkout and dependency environment. Keep environment files, Rails logs, and
existing evidence databases private. New evidence files default to mode 0600
where supported. Process budgets do not limit separate operator launches.

See the [pre-release audit](docs/SECURITY_AUDIT.md) for tested controls and gaps.

Python integrations require an explicitly authorized loopback target with a
test isolation marker. The operator is responsible for starting a disposable
application with test credentials and no production-backed resources. The
marker is an assertion by the target. Read-only probes receive a GET-only
client, and the reference uses a read-only SQLite connection. Adapter Python
has the process's privileges, so review it before use. Detection and connection
validation do not import adapters. The dashboard can run adapter Python only
after an operator enables a project at launch.

The built-in simulation requires no external network access. Python integration
requests are limited to the configured loopback address and reject redirects.
The optional sandbox workflows contact Stripe. Installation, dependency
audits, and container builds may contact package registries and advisory
databases. Proxies, installed dependencies, and custom adapter code remain
within the operator's trust boundary.

The Stripe SDK adapter caps each instance at 25 requests (14 for the
duplicate-payment comparison), with finite socket timeouts and no automatic
retries. Python integration workers have a 25-second limit and each loopback
client has a 16-request budget with a one-second socket timeout. Discovery
and Pay jobs also use bounded budgets. These limits apply to individual
processes or clients. Separate CLI launches can increase aggregate traffic,
and SDK socket timeouts do not establish an overall deadline. Do not expose
Faultline as a shared service. See the
[integration trust boundary](docs/PYTHON_INTEGRATION.md).

Connected automated discovery additionally requires explicit CLI or dashboard-button authorization,
full simulation mode, an application discovery marker, a test signing secret and
trusted scoped reset and read-only verification hooks. It refuses sandbox
verification opt-in and non-test Stripe keys and removes Stripe credentials
before importing adapter code. It reserves cleanup requests for each unique
synthetic order, stops on cleanup failure, and never requests Stripe itself.
Discovery caps total local requests at 512, paths at 24, replay attempts at 32,
and depth at eight; project-level Unix locking serializes discovery workers. The dashboard accepts only an explicit authorization and uses fixed discovery budgets, the configured project, and the same local mutation restrictions.
The 25-second worker timeout can interrupt cleanup, and an operator must inspect
any leftovers. The lock applies to workers in the same project, not unrelated
processes. Keep the existing trusted-adapter and isolated-environment boundary.

Report suspected security flaws to the repository owner privately through an
agreed channel. Include sanitized evidence and version information.

The optional public Vercel entrypoint (`faultline.public_demo`) serves only a cached, fixed synthetic demo, scenario descriptions and explicitly selected assets, plus an identifier-free snapshot of previously verified Stripe sandbox results. It does not mount the loopback operator API, accept state-changing requests, connect to applications, store run records, or invoke Stripe. The full local console remains bound to localhost.

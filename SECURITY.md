# Security

Tuxedo Finance is a local-first application. Security fixes target the latest
stable release; use its explicit versioned image and review the release notes.
Code under `Unreleased` is not delivered to an installation until its owner
selects and installs a new release.

## Reporting a vulnerability

Use [GitHub private vulnerability reporting](https://github.com/HenriqueMayer/TuxedoFinance/security/advisories/new)
when available. If GitHub does not offer that form, contact the
[repository owner](https://github.com/HenriqueMayer) to arrange a private report.
Do not publish financial records, database files, signing keys, credentials or
an exploit against another installation in a public issue. A useful report
includes the affected version, a minimal reproduction using synthetic records,
the expected result and the observed impact.

## Supported access and data protection

- Default Docker access is bound to loopback; use Docker Engine 28+ or current
  Docker Desktop. Older Engines can expose localhost-published ports on the LAN.
- SQLite and the signing key belong to the installation owner. Git ignore rules
  are not access control. Protect the data directory and backup copies; native
  setup creates the key once and new native runtime files are owner-only.
- Keep `SECRET_KEY`, the data volume and Compose project identity across updates.
  Close registration with `ALLOW_SIGNUPS=False` after creating intended users.
- Remote access requires explicit access controls and a trusted TLS proxy.
  Authentication is native Django; application login throttling and public
  hosting infrastructure are not supplied by the local package.
- Dependencies are audited in CI. A clean audit only means no known advisory
  was found in that run; it does not certify an installation or its host.

## Browser history

Authenticated HTML is private and marked `no-store`. HTMX does not save DOM
history snapshots, and the runtime clears legacy entries left by older versions.
History restoration requests fresh authorized content; persisted native browser
documents are hidden and replaced through GET before restoring same-user draft
and location state. POSTs are never replayed by this recovery.
Editable private POST forms disable native autocomplete/history restoration;
only identity-checked workspace snapshots restore drafts with JavaScript.

This protects history navigation after logout or an account change. It does not
remotely revoke a page already displayed, a screenshot or an old offline tab.
Protect the host/browser profile as part of the installation's local data.

<a id="optional-assistant-connection"></a>

## Assistant API keys and data

Each user saves their own API key for the assistant. The application encrypts
it with a separate key file and binds each value to its owner and credential
record. A key never appears in HTML, JSON, the session, the cache, a message, a
log or a debug page, and the settings field is never prefilled. The
installation exception reporter filter stays active with `DEBUG=True`, and the
key is carried in a masked wrapper until the request header is built. An operator
with access to the file system can decrypt the keys; this is an accepted limit
of a local installation. The operator can turn the assistant off for all users
with `TUXEDO_ASSISTANT_ENABLED=false`, and can allow OpenAI-compatible endpoints
only through `TUXEDO_ASSISTANT_COMPATIBLE_ENDPOINTS` (empty by default).

The assistant reads and simulates only; it never writes financial records. It
sends the question, recent turns and tool results to the provider that the user
selected, after the user acknowledges the privacy notice. See
[assistant data and key file](docs/operations.md#assistant-data-and-integrations)
for backup and recovery. Historical version 1 records and the old encrypted
vault stay private installation data; v2 never opens the vault.

The fifteen development-agent profiles are repository tooling, separate from the
financial application.

## CSV exports

Default CSV is a faithful interchange format: text is unchanged, including
formula-looking values. Do not open untrusted raw exports as spreadsheets.
The explicit **Spreadsheet CSV** variant prefixes text beginning with formula
operators (including after whitespace) or control characters with an apostrophe.
Numeric amount cells and ISO dates remain unchanged. This reduces formula
interpretation in common spreadsheet software; behavior differs between
applications and later edits, so it is not a universal safety guarantee.
Imports never remove these prefixes. Use raw CSV for faithful category
export/import round-trips and preserve the original export.

See [Docker operations](docs/docker.md) and [native operations](docs/operations.md)
for backup, upgrade and restore procedures.

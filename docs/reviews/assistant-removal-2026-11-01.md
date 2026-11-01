# Product assistant removal — 2026-11-01

The user explicitly selected removal of the entire product assistant, including
chat, the floating launcher, pages and the ChatGPT subscription integration.
The development agents remain separate from the product. Work continues on
`feat/planning-and-project-evolution` at HEAD `7d09d22`, without commits,
publication or changes to the personal database, environment or backups.

## Removed behavior

The product no longer registers `/assistant/` routes, renders chat or connection
settings, loads assistant scripts or styles, or provides OAuth, model requests,
context consultation, proposed actions, exports or conversation controls.
Legacy activation environment variables cannot restore those functions.
The public EN/PT-BR preview and Design Lab no longer offer interactive assistant
examples. Old catalogue anchors resolve to a retirement note.

The runtime dependencies `cryptography`, `PyJWT`, `cffi` and `pycparser` were
removed from the lock because no remaining runtime needs them. Other package
versions are unchanged. Synthetic-provider fixtures and exclusive assistant
tests were retired; financial and shared navigation/privacy tests remain.

## Data compatibility

`assistant.apps.RetiredAssistantConfig` keeps the original Django app label,
six declarative models and six unchanged historical migrations. This retains
the migration graph and foreign-key collection during an explicit user deletion.
It exposes no routes, provider, credential access or Admin mutation surface.
Fresh installations still create these six empty historical tables; that is the
deliberate compatibility cost of preserving existing installations simply.

Existing conversations, account metadata and private credential files remain on
disk. The removed product cannot read or use the vault. This change does not
revoke a remote authorization grant, delete a subscription or purge browser
storage. Legacy `ASSISTANT_` variables are stripped from disposable test/preview
environments; real `.env` files and private directories are preserved.

The fifteen development profiles remain. Their integrations role now covers
external adapters, retired-data compatibility and explicitly scoped future
research, without implying that an assistant is present in the product.

## Validation

Five focused retirement regressions passed. They cover 23 old endpoints with
GET and POST, authenticated and anonymous requests, persistence of a synthetic
six-model graph across migration, normal user-deletion collection, and an
untouched synthetic environment/vault with legacy flags enabled. System checks,
migration drift checks and the lock check passed. The Docker-pinned uv version
also accepted the updated lock offline.

The browser application lot passed 22 cases: six absence/native-navigation
cases, five asset/shell cases and eleven private-history cases. The latter
include logout, user changes, another tab, legacy caches, BFCache and native
submissions. Desktop and 390px phone screenshots in both themes were inspected.

The full Django suite passed 1,000 tests in 220.750 seconds, including the five
retirement regressions above. Python source hashes remained unchanged during
measurement. Aggregate combined statement/branch coverage is 95.08% across 378
measured files, passing the existing 70% gate. The separately enumerated
application-only diagnostic is 91.69% combined, 93.57% statement and 85.61%
branch coverage across 169 files. It excludes tests and migrations, includes
unexecuted application files and the retired declarative models, and does not
replace the aggregate measurement.

All 32 public-preview browser cases passed, including EN/PT-BR, four viewport
widths, both themes, keyboard navigation and native fallbacks. Visual inspection
covered the eight desktop/phone landing combinations and four application
screenshots in both themes. There were no visible assistant launchers, chat
examples, empty removed sections or horizontal page overflow in those captures.
Together with the application lot, this is 54 applicable browser cases; the
entire repository E2E catalogue was not rerun.

Ancillary validation passed 43 Python tooling tests and 16 JavaScript unit
tests, Ruff F-rule checks excluding F401, version consistency and JavaScript
syntax checks. CSS was rebuilt, and the PT-BR catalogue was extracted and
compiled with format checks; no active fuzzy entries or retired assistant UI
labels remain. The documentation checker resolved all 1,031 references across
107 documents. `git diff --check` passed.

Evidence is synthetic and stored under ignored
`.local/reviews/2026-11-01-assistant-removal/` and `.local/test-results/`, including
coverage JSON, the source-hash record, command logs and 36 screenshots.
Earlier evolution benchmarks and test counts describe the pre-removal tree;
they are not new measurements of this change.

## Manual review

1. Open Home, Plan and Settings in both themes and languages. Confirm the six
   primary destinations remain and no assistant launcher or connection link is
   present, including after keyboard navigation and browser Back/Forward.
2. Register an entry and open the saved cash plan. Confirm ordinary forms,
   explicit saves and source refresh continue to work with and without JavaScript.
3. Open an old `/assistant/` bookmark. It must be unavailable rather than opening
   a chat, redirecting to authorization or contacting a provider.
4. Review the EN/PT-BR static preview at desktop and phone widths. Its financial
   examples and theme/language controls remain; chat examples and subscription
   connection prompts are absent.

These checks do not require deleting historical data or revoking any external
authorization. No remote CI or deployment is claimed.

# `core`

The project package: cross-cutting configuration, localization, currency metadata and root routing. It owns no financial domain model.

`SECRET_KEY` is required from the process environment or the ignored root
`.env` file. Settings contains no committed secret or automatic fallback;
generate and keep a private key for each installation. Process variables take
priority over `.env`, including in CI.

## Files

| File | Purpose |
|---|---|
| `core/settings.py` | Django settings and supported UI languages; no user-facing currency setting. |
| `core/urls.py` | Root URLconf, including Django's `i18n/` routes and the domain apps. |
| `core/context_processors.py` | The authenticated user's currency context, registered in `TEMPLATES[0]['OPTIONS']['context_processors']`. Layer 2, because it reads the `accounts` preferences. |
| `core/clock.py` | Today's date and the calendar date of an aware datetime in the financial time zone. Product code gets dates only from this module. |
| `core/dates.py` | Preferred complete-date widgets and parsing, and `parse_month` for `YYYY-MM` month values; machine dates remain ISO. Layer 2, because it reads the `accounts` date preference. |
| `core/onboarding.py` | First-run setup links for a missing bank, bank account or category; reading them creates no record. Layer 3, because it reads `banking` and `categories` models. |
| `core/widgets.py` | Shared native segmented-choice rendering for approved short options. |
| `core/navigation.py` | Explicit validated local return destinations; never inferred from Referer. |
| `core/workspace_navigation.py` | The six shared desktop/mobile workspaces and their available secondary sections. |
| `core/features.py` | Server review gates for paused interfaces, preserving their underlying records. |
| `core/assets.py` / `core/middleware.py` | Content-versioned frontend assets, stale-document recovery and private HTML cache policy. |
| `core/currencies.py` | The supported-currency registry — symbol **and** number format per entry (FR02A/FR16). |
| `core/formats/en/formats.py` | Locale number-format override driven by the selected reporting currency (FR16). |
| `core/formats/pt_BR/formats.py` | Portuguese locale counterpart that preserves the same currency-driven number format. |
| `core/tests/` | Settings, language/currency independence, preferences, signup and shared interface/navigation tests, each in a focused module. |
| `core/wsgi.py` | Django WSGI entrypoint used by Gunicorn in the Docker image. |
| `core/asgi.py` | Standard ASGI entrypoint; unused in this project (no async views, no channels) but kept as Django scaffolding. |

The layers are those of the [target layers](../v2/architecture.md#target-layers).
`core` is in layer 1. `MODULE_LAYERS` in `tests/tooling/test_import_layers.py`
places the three modules above in a higher layer, so a module of a lower layer
cannot import them.

## Local SQLite database

`DATABASES['default']` uses root `db.sqlite3`. When `TUXEDO_DATA_DIR` is
set, Django stores `db.sqlite3` there instead. The database file is
installation-owned runtime data and is ignored by Git. A clean clone creates it by running
`manage.py migrate`; the source tree distributes migrations rather than
financial records. The installation owner is responsible for file access,
protection and backup; see
[`../operations.md`](../operations.md) for the supported procedure.

`TIME_ZONE` is the financial time zone. It comes from `TUXEDO_TIME_ZONE`
(default `America/Sao_Paulo`); an unknown zone name stops startup. Datetimes are
timezone-aware and stored in UTC. There is no per-user time zone preference.
`core.clock.today()` and `core.clock.local_date()` give the financial calendar
date, and `tests/tooling/test_financial_clock.py` rejects other clocks in
product code. The [financial calendar](../operations.md#financial-calendar)
section describes the rule and the upgrade from the UTC calendar. Complete-date
presentation is a separate DMY/MDY setting; see the
[shared date component](../frontend/forms.md#shared-complete-date-dialog).

## Context processors

### `currency(request)`

The processor supplies presentation and navigation context:

| Keys | Meaning |
|---|---|
| `CURRENCY_CODE`, `CURRENCY_SYMBOL` | Reporting denomination and display symbol. |
| `ALLOW_SIGNUPS` | Installation registration policy, enforced in the signup view. |
| `USER_DATE_FORMAT` | Preferred complete-date presentation. |
| `IMPORTS_AVAILABLE` | Current server review-gate status. |
| `APP_NAVIGATION`, `APP_AREA_LABEL`, `APP_SECTION_LABEL`, `APP_SECTIONS` | Owned workspace context from `core.workspace_navigation`; paused destinations are omitted. |


For authenticated requests the context resolves the user's
`UserPreference.base_currency`; anonymous requests use the BRL bootstrap default.
Templates receive currency code/symbol, the registration policy, and
`USER_DATE_FORMAT` (`d/m/Y` or `m/d/Y`). Authenticated requests use the saved
date preference; anonymous requests default to `d/m/Y`. Preference lookup may
create a missing `UserPreference` row, but never changes financial records.

## Currency registry (`core/currencies.py`)

```python
@dataclass(frozen=True)
class Currency:
    code: str
    symbol: str
    name: str
    decimal_separator: str
    thousand_separator: str


CURRENCIES = {
    currency.code: currency
    for currency in (
        Currency('BRL', 'R$', 'Brazilian Real', ',', '.'),
        Currency('USD', '$', 'US Dollar', '.', ','),
        ...
    )
}
```

One entry pairs a currency's symbol and separators. The registry is shared by
the user preference form, context processor, and locale number-format modules.

Two deliberate constraints on this module:

- **No `django.conf` import at module level.** `core/settings.py` imports it, so a top-level `from django.conf import settings` would be circular. Even the `ImproperlyConfigured` import inside `get_currency()` is lazy for the same reason.
- **`get_currency()` raises on an unknown code** instead of falling back to the default. A silent fallback would label every amount in a finance app with the wrong symbol — a correctness bug, not a cosmetic one — and the error message lists the supported codes with a formatted example each, so the fix is immediate.

Adding a currency requires registry metadata and a translated choice label in
`accounts.models.CURRENCY_NAMES`. Review model choices/migrations, formatting
tests, and documentation together; existing stored amounts must retain their
original currency meaning.

## Interface localization

`LANGUAGE_CODE = 'en'`, while `LANGUAGES` exposes `en` and `pt-br` and
`LOCALE_PATHS` points to the project-level `locale/` directory.
`LocaleMiddleware` is immediately after `SessionMiddleware`: on the first
request it can negotiate a supported language from `Accept-Language`; after a
selection it activates the value in Django's native language cookie. Root URLs
use ordinary `path()` entries rather than `i18n_patterns()`, so switching
language never changes or prefixes an application URL.

`core/urls.py` mounts Django's native language view at
`/i18n/set_language/`. The selector sends a CSRF-protected POST containing
`language` and the current path as `next`; Django validates the redirect and
sets the cookie. No custom language preference model or endpoint exists.

The Portuguese source and runtime catalogs are `django.po` and `django.mo`
under `locale/pt_BR/LC_MESSAGES/`. The
[contribution guide](../../CONTRIBUTING.md#frontend-and-translations) documents
regeneration and compilation.

For new interface strings, use `gettext_lazy` for module-level declarations
such as model/form labels and choices, and `gettext` for messages evaluated at
request/runtime. In templates load `i18n`, use `translate` (the modern name for
the `trans` tag) for short literals, and `blocktranslate` for sentences or copy
containing variables. Then update
the catalog, translate new entries and compile it. Do not mark category names,
notes, titles, bank names or any other user-entered/persisted values for
automatic translation.

`LocaleMiddleware` also activates the language for HTMX fragment requests; no
special client header or translation branch is required. `core/tests/test_languages.py`
checks English defaults and selector presence, Portuguese cookie persistence,
desktop/mobile authenticated selectors, translated HTMX reports and identical
currency separators under both UI languages.

## Why no models/views here

`core` stays empty of domain logic. `accounts` owns the base-currency
preference; core provides registry and formatting primitives. Historical
conversion evidence belongs to transfers and investments in the
current implementation; `core` only provides currency metadata and formatting
primitives.

## Collected static assets

`STATIC_ROOT` is `staticfiles/`, separate from committed `static/`. WhiteNoise
serves collected, compressed assets with `DEBUG=False` and preserves the existing
versioned asset URLs. It runs after SecurityMiddleware and CSP middleware so
static responses retain those headers. Docker collects assets during its build;
normal native `runserver` continues to serve development assets.

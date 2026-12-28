# Architecture

[Documentation](../README.md) / Architecture

The parts of the repository, the rules that each part follows, and how they
work together. The records are in [Data model](data-model.md), the operations
in [API](api.md) and the screens in [Interface](interface.md). The reasons are
in [Decisions](../decisions/README.md).

## Layout

```
backend/    Django project: domain, API, tests
web/        React and TypeScript client
site/       Public page with the demonstration (Astro)
docs/       This documentation
.github/    CI workflows
```

```mermaid
flowchart LR
  browser["Browser"] -->|"/api, session cookie"| api["API operations<br>api.py"]
  browser -->|"every other path"| files["Built client<br>React"]
  subgraph image["One Docker image"]
    api --> services["Models and services<br>financial rules"]
    files
  end
  services --> db[("SQLite file<br>in the volume")]
```

One Docker image holds both: Django serves the API under `/api/` and the
built client for every other path without a file extension. A missing file
answers 404.

## Backend

Django 6 with django-ninja. Each application owns its models and rules.

| Application | Owns |
|---|---|
| `config` | Settings, URL routes, the API mount, the financial clock, the session engine, the key of the stored secrets |
| `accounts` | The preferences of a user, the sign-in with django-allauth, the second factor, the open sessions, the security events |
| `backups` | The encrypted backups, the restore command, the work of each day |
| `banking` | Banks, accounts, cards, invoices, payments, transfers, movements |
| `connections` | The bank connections with their encrypted keys, the adapter of each service, the read of a bank |
| `ledger` | Transactions, categories, the occurrence engine, repeating entries, recurring income, the ledger synchronization, the statement import |
| `investments` | Investment products, assets, operations, price observations, the position replay and its valuation |
| `planning` | Spending limits and a saving rule from a month on, the months ahead, goals and their reserved balances, the sheet of the months ahead, the calculators |
| `reports` | Reads: the Home blocks, the month, the net worth, the analysis of a period, the origin of a month, the analysis of one Wallet item. Also the export of the demonstration data |

Rules:

- A domain module does not import the web layer.
- Financial rules live in models and services. An operation reads a schema,
  calls the model or service that owns the rule, and returns a schema. No
  financial rule lives in an API file.
- The operations of an application are in its `api.py`. `ledger` has a
  file for each further subject (`import_api.py`, `income_api.py`).
- Session, ownership and errors follow the [conventions of the API](api.md#conventions).

## Client

Vite, React 19, TypeScript in strict mode, Tailwind 4.

| Concern | Where |
|---|---|
| API types | Generated from the OpenAPI schema: `npm run api:types` writes `src/api/schema.json` and `src/api/schema.d.ts` |
| Server data | TanStack Query. Hooks are in `src/data/` |
| Routes | TanStack Router, defined in code in `src/router.tsx` |
| Filters | Search parameters of the route. A change replaces the address and does not move the page |
| Windows | The search parameter `w`, and `w2` for one window above it. See [Interface](interface.md#windows) |
| Messages | Typed objects in `src/i18n/`. English defines the keys |
| Language and theme | Saved in the browser. Date order, number format and Home blocks are saved on the server |

Rules:

- A module does nothing to the page when it is imported.
- The client never calculates money. It shows amounts and reads what the
  owner types (`src/lib/money.ts`). A bar length may compare two amounts.
- A page component gets its filters and a change function as properties. The
  route in `src/router.tsx` connects them to the address.

## Public site

`site/` is an Astro project that builds static pages for GitHub Pages. A
page embeds the client, built in demonstration mode, in an `iframe`.

- **One seam for data.** The client reaches the API through the `fetch`
  option of `web/src/api/client.ts`. The demonstration build replaces it with
  `web/src/demo/fetch.ts`, which answers from a recorded file. Outside that
  file only four places know about the demonstration: the shell (one line of
  text), the router (the address after `#`), the entry file (it waits for the
  data) and `src/lib/dates.ts` (the date stops on the recorded day).
- **Recorded answers.** `backend/reports/demo.py` creates a fictional owner
  through the API and reads every screen through the API. The site serves
  those answers, so the demonstration shows what the real rules calculate.
- **Read-only.** A request that would change a record is refused in the
  browser with a message.

See [site/README.md](../../site/README.md).

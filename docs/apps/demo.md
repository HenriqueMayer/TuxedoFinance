# `demo`

The `demo` app creates fictional demonstration profiles with the
`insert_demo` management command. It has no models, migrations, routes or
templates. The [demonstration data guide](../demo-data.md) describes the
command options, the dataset and the presentation walkthrough.

## Files

| File | Responsibility |
|---|---|
| `management/commands/insert_demo.py` | Command arguments, the random password, the rollback message and the summary output. |
| `profile.py` | `seed_demo_profile(*, language, username, password, as_of)` creates a new owner with preferences, categories, banks, accounts, cards, transactions, budgets, transfers, invoice payments, loyalty entries and redemptions in one database transaction. |
| `investments.py` | `seed_investments_and_drafts(...)` adds the investment history, local prices, goals with allocations and the saved planning scenarios inside the transaction of `seed_demo_profile`. |

The generator creates records with the models, forms and services of the other
apps, and it reads no record of another owner. Signup, setup, migrations and
server startup do not call it.

## Layer

`demo` is in layer 7 of the [target layers](../v2/architecture.md#target-layers),
because it uses the services of every app. No other app imports `demo`. Package
2.4 of the 2.0.0 plan (R7) moved the generator from `accounts`
(`demo_data.py` became `profile.py`, `demo_investments.py` became
`investments.py`) and kept the command name, its arguments and its output.

## Tests

The demo tests stay in `accounts/tests/` (`test_demo_command.py`,
`test_demo_profile.py`), so their Django test identities did not change in the
move. Their mock targets name the lookup module, for example
`demo.profile.seed_investments_and_drafts` and `demo.profile.date`. The
reader snapshot (`queries/tests/test_reader_snapshot.py`) and the browser spec
`tests/e2e/shared/demo-data.spec.js` also use the demo profile.

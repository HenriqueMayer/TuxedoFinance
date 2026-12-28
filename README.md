[English](README.md) · [Português (Brasil)](README.pt-BR.md) · **[Live preview ↗](https://henriquemayer.github.io/TuxedoFinance/)**

# Tuxedo Finance

**Personal finance that you run on your own computer.** You type what happened,
in a few seconds, and Home answers: how much is left this month, where the
money went and what is due. Made for one person, Brazil first: invoices with
installments, salary, more than one currency. Source-available, free for
noncommercial use.

<a href="https://henriquemayer.github.io/TuxedoFinance/">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/en/home-dark.png">
    <img src="docs/images/en/home.png" width="1280" alt="Home: R$ 896,30 left to spend, where the money went by category, and what is due soon">
  </picture>
</a>

**[Open the live preview](https://henriquemayer.github.io/TuxedoFinance/)**: the
application itself, in your browser, with the records of a fictional owner.
Nothing to install, and nothing is saved.

## What it does

| Place | Answers | What you do there |
|---|---|---|
| **Home** | How is this month? | Read what is left to spend, where the money went, what is due, your net worth and your goals |
| **Transactions** | What did I record? | Add an entry in seconds, with installments or a monthly repetition. Import a bank statement (OFX or CSV) and review each row |
| **Wallet** | What do I have and what do I owe? | Keep accounts, cards and invoices, transfers, investments, points and miles, and other currencies |
| **Plan** | What do I intend? | Set a limit, budgets and goals, look at the months ahead, and close each month |

**Analyze**, on Home, reads up to 60 months: income and expenses, where the
money went, credit cards, net worth and investments. Everything is in English
and Brazilian Portuguese, light and dark, on a desktop and on a phone.

| Plan | Analysis |
|---|---|
| <img src="docs/images/en/plan.png" alt="Plan: the limit of the month, category budgets and goals" width="610"> | <img src="docs/images/en/analysis.png" alt="The analysis: income and expenses of five months, with the period control" width="610"> |

## Install

You need [Docker](https://docs.docker.com/get-started/get-docker/) with
Compose. In a new folder:

```bash
curl -fLO https://github.com/HenriqueMayer/TuxedoFinance/releases/latest/download/compose.yaml
curl -fL -o .env https://github.com/HenriqueMayer/TuxedoFinance/releases/latest/download/docker.env.example
docker compose run --rm web python -c "import secrets; print(secrets.token_urlsafe(50))"
```

The last command prints a key. Put it in `.env`, in place of the example
`SECRET_KEY`. Then run `docker compose up -d`, open http://127.0.0.1:8000 and
create your user.

[Getting started](docs/getting-started.md) goes on from there: your formats, the
first entry, the first backup. To run it from the source, see
[Development](docs/development/README.md#first-run).

## Your data

- **It stays with you.** One SQLite file on your computer: no account with
  anyone, no tracker and no call to a bank.
- **It answers only on your computer.** Read
  [Security and privacy](docs/security/README.md) before you open it to a
  network.
- **The backup is yours to make.** Nothing copies the file by itself:
  [back up and update](docs/operations/backup-and-update.md).

## Documentation

| You want to | Read |
|---|---|
| Use it | [Getting started](docs/getting-started.md), [What it does](docs/product/README.md), [Backup and update](docs/operations/backup-and-update.md) |
| Fill it from your bank | [Statement import](docs/product/statement-import.md), [Open Finance: options and cost](docs/integrations/open-finance/README.md) |
| Change it | [Architecture](docs/architecture/README.md), [Development](docs/development/README.md), [Contributing](CONTRIBUTING.md) |
| Know what comes next | [Roadmap](docs/planning/roadmap.md), [Decisions](docs/decisions/README.md), [Changelog](CHANGELOG.md) |

Every page is in the [index](docs/README.md).

## State

[![Checks](https://img.shields.io/github/actions/workflow/status/HenriqueMayer/TuxedoFinance/ci.yml?branch=main&style=flat&labelColor=1A2E26&color=176B52&label=checks)](https://github.com/HenriqueMayer/TuxedoFinance/actions/workflows/ci.yml)

Version 2.0, kept by one person. It has a new database, with no upgrade from
1.x; the last 1.x release is
[`v1.0.2`](https://github.com/HenriqueMayer/TuxedoFinance/tree/v1.0.2). To
report a security problem, see [Security](SECURITY.md).

## License

[PolyForm Noncommercial 1.0.0](LICENSE). You can use, change and share it for
any noncommercial purpose. Commercial use is not permitted, so it is
source-available and not open source.

# Documentation

Tuxedo Finance is a personal finance application that you run on your own
computer. These pages describe the code of this branch; the last release is
[2.1.0](../CHANGELOG.md).

## Start here

| You want to | Read, in this order |
|---|---|
| **Use it** | [Getting started](getting-started.md) → [What it does](product/README.md) → [Backup and update](operations/backup-and-update.md) |
| **Change it** | [Architecture](architecture/README.md) → [Data model](architecture/data-model.md) → [Development](development/README.md) → [Contributing](../CONTRIBUTING.md) |
| **Work on it as a coding agent** | [AGENTS.md](../AGENTS.md) → the page of the subject |
| **Know what comes next** | [Roadmap](planning/roadmap.md) → [Requirements of 3.0](planning/prd-3.0.md) → [Decisions](decisions/README.md) |

## What it does

| Page | Answers |
|---|---|
| [Product](product/README.md) | What is it for, which are its four places, what does it not do? |
| [Entries, categories and months](product/entries.md) | How is an expense recorded, and in which month does it count? |
| [Statement import](product/statement-import.md) | How does a file of the bank become entries? |
| [Wallet](product/wallet.md) | How do accounts, cards, invoices and transfers work? |
| [Investments](product/investments.md) | How are value, cost and gain counted? |
| [Plan](product/plan.md) | How do limits, budgets, goals, salary and the months ahead work? |
| [Home](product/home.md) | What does each block show, and what is the net worth? |
| [Analysis](product/analysis.md) | How is a period, or one account, read? |

## Run it

| Page | Answers |
|---|---|
| [Getting started](getting-started.md) | How do I install it and record the first entry? |
| [Operations](operations/README.md) | Which settings and commands exist, and how does another device reach it? |
| [Backup and update](operations/backup-and-update.md) | How do I copy, restore and update without losing a record? |
| [Security and privacy](security/README.md) | What is stored, who can reach it, and what is missing? |
| [Open Finance](integrations/open-finance/README.md) | Can my bank fill it, and what does it cost? With [activation](integrations/open-finance/activation.md) and [design](integrations/open-finance/design.md) |
| [Suggested categories](categories/) | A file to import, in English and Portuguese |

## Build it

| Page | Answers |
|---|---|
| [Architecture](architecture/README.md) | Which parts exist, and which rules does each one follow? |
| [Data model](architecture/data-model.md) | Which records exist, and what connects them? |
| [API](architecture/api.md) | Which operations exist, and how do they answer? |
| [Interface](architecture/interface.md) | Which pages, windows and shared parts exist? |
| [Visual language](../web/DESIGN.md) | How does it look, and why? |
| [Development](development/README.md) | How do I run the code, and where does a change go? |
| [Checks](development/checks.md) | Which test proves what, and what does CI run? |
| [Release](development/release.md) | How is a version published? |
| [Readiness checklist](development/readiness-checklist.md) | Is it good enough to publish? |
| [Public page](../site/README.md) | How does the demonstration work? |

## Where it goes

These pages are plans and choices, **not what the application does today**.

| Page | Answers |
|---|---|
| [Roadmap](planning/roadmap.md) | What comes first, and when is a phase done? |
| [Interface backlog](planning/interface-backlog.md) | Which points of the interface wait for work? |
| [Requirements of 3.0](planning/prd-3.0.md) | What must the next major version be? |
| [Decisions](decisions/README.md) | Why is it like this, and instead of what? |

## Rules of this folder

- One fact has one place. Other pages link to it.
- A page of a subject says what the code does now. A plan lives only in
  `planning/`, and a choice only in `decisions/`.
- A price, a limit or a rule of another company has the day on which it was
  read, and its source.
- No empty page, no dated review, no result of a scan. History is in the
  [changelog](../CHANGELOG.md) and in Git. The 1.x documentation is in the tag
  `v1.0.2`.
- A new page enters this index in the same change.

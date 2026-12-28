# Open Finance

[Documentation](../../README.md) / Open Finance

> [!IMPORTANT]
> **The application reads Pluggy Passport**, when its owner
> [turns it on](activation.md#in-this-application). This page is the study of the options:
> what exists for a person in Brazil, what it costs, and what to choose. Prices
> and limits were read on the pages of each company on **2026-12-27**. They
> change; open the source before you decide.

Three pages: this one (options and cost), [how to activate](activation.md)
each service, and the [design](design.md) of a connection in this application.

## Three ways

| Way | Cost | Choose |
|---|---|---|
| **Without Open Finance** | **Free** | Type each entry, or import the [files of your bank](#files-that-the-banks-export). Works today, and nothing passes through another company |
| **Open Finance, free** | **Free** | [Pluggy Passport](activation.md#pluggy-passport-recommended-r-0), up to 5 banks, once a day. Pierre is free with one bank only |
| **Open Finance, paid** | R$ 29.90 to R$ 79 a month | Banco MCP, Pierre Pro, Open Finance MCP or Malvo: more banks, or more than one update a day |

With the second and the third way, your data passes through the company that
you choose.

## In short

1. **Today, use the files of your bank.** They cost nothing, need no
   contract, and the [import](../../product/statement-import.md) reviews every
   row.
2. **To connect, choose Pluggy Passport** (the new name of Meu Pluggy): free
   for your own accounts, up to 5 banks for each person, updated once a day,
   and its page says that the keys may feed a self-hosted application.
3. **Pay only for a reason**: more than 5 banks for a person, or an update
   more than once a day.
4. The connection will be **optional and exchangeable**: without it nothing
   loads and nothing leaves the computer. See
   [decision 0006](../../decisions/0006-open-finance-by-exchangeable-adapters.md).

## Options for a person

All of them read data only, and none needs a public address for this
application.

| Service | What it is | Price | Banks | Update of the bank data | May a person use it for a private application? |
|---|---|---|---|---|---|
| **Files of the bank** (OFX, CSV) | The bank itself | R$ 0 | Any that exports | When you download | Yes |
| **[Pluggy Passport](https://www.pluggy.ai/passport)** | Company authorized as payment initiator | R$ 0 | 5 for each person | Every 24 hours; the API cannot ask for more | **Yes, in writing**, for your own accounts |
| **[Pierre](https://lp.pierre.finance/ajuda-artigo/quais-sao-os-planos-do-pierre)** | Application of the group CloudWalk, with an API | R$ 0, or R$ 39 a month (Pro) | 1, or 5 (Pro) | Daily, and 3 times a day by hand | The API and a personal key exist; the terms were not read |
| **[Open Finance MCP](https://www.openfinancemcp.ai/preco)** (Nortcash) | Reseller of Pluggy | R$ 49 a month for each person, after 15 days free | No limit | Once a day | Yes, by its terms |
| **[Banco MCP](https://banco.mcp.ai/)** (MCP.AI) | Reseller of Pluggy | R$ 29.90 (Plus) or R$ 49.90 (Unlimited) a month | 3, or 5 | Not published | Yes; resale is forbidden |
| **[Malvo](https://malvo.io/)** (Personal) | Reseller; Celcoin receives the data | R$ 79 a month | 10 consents | Up to 3 times a day, and on demand | **Unclear**: its guide accepts a person, its terms (3.1) only for professional activity |

Three more do not fit an application like this one: **Lunch Flow** (US$ 5.49 a
month) works on top of your own Pluggy keys and adds no bank; **Belvo MCP** and
**Cumbuca** are free, but only for an assistant (MCP), without an API.

### Cost for a home

Two people, each with 3 to 5 banks:

| Route | A month | Note |
|---|---|---|
| Files of the bank | R$ 0 | A few minutes of work for each account |
| Pluggy Passport | R$ 0 | One account of the service for each person: it does not accept the accounts of a spouse |
| Banco MCP, Plus | R$ 59.80 | 3 banks each |
| Pierre, Pro | R$ 78 | 5 banks each |
| Malvo, Personal | R$ 79 | One plan, if it accepts two people |
| Open Finance MCP | R$ 98 | No limit of banks |

### For companies only

| Service | Published price | Why it does not fit |
|---|---|---|
| [Pluggy, commercial](https://www.pluggy.ai/precos) | From R$ 2,500 a month, up to 500 connections | For products with customers |
| [Belvo API](https://belvo.com/pt-br/planos-precos/) | R$ 1,500 a month | Its page says that it does not serve personal use |
| [Openi](https://openi4devs.com.br/precos) | From R$ 279.90 a month | Commercial use; cards only in the larger plans |
| Polp, Klavi, Celcoin, Iniciador, Lina Open X, Tecnospeed | On request, or not visible | Companies only |

Plaid, Tink, TrueLayer, Enable Banking, SimpleFIN and GoCardless do not cover
Brazil.

## Files that the banks export

What the application can import today. Look in the application or the site of
your bank: this changes often.

| Bank | Account | Card bill | Source |
|---|---|---|---|
| Nubank | OFX, PDF | CSV of closed bills | Official (account), users (card) |
| Inter | OFX, CSV, PDF | No CSV | Official (account), third party (card) |
| C6 | OFX, PDF | CSV, XLS, PDF | Official |
| Mercado Pago | CSV, XLSX, PDF; no OFX | Not verified | Official |
| Itaú | OFX, on a computer | CSV of closed bills | Third party |
| Santander | OFX, 90 days for each file | No CSV | Third party |
| Bradesco, Banco do Brasil, Caixa | OFX | Not verified | Third party |
| XP | OFX | Spreadsheet; users report failures | Third party |

The import reads the file of an **account** and the CSV or OFX file of a
**credit card**.

## The rules, in plain words

A reading of public texts on 2026-12-27, not legal advice.

- **Only institutions that the Central Bank authorizes take part.** A person or
  this project cannot join. The data must come through one of them, or through
  a company with a contract with one.
- **Consent is yours.** You choose the bank and the data, at the bank, for a
  purpose and a time. You can end it at any moment, at the bank or at the
  service. When it ends, reads stop; that is not the same as "no spending".
- **Never type the password of a bank** in this application or in a service
  that asks for it. The regulated way goes through the bank itself.
- **For your own accounts, at home**, the data protection law (LGPD, art. 4, I)
  does not apply. **If you run the application for other people, it does**: you
  answer for their data.
- **The rules are moving.** Joint Resolution 21, of October 2026, limits
  companies that pass the data on. The date for the existing contracts is not
  set. Resellers (Malvo, Open Finance MCP, Banco MCP) are the most exposed.

## Open questions

To ask the services, before any code depends on the answer:

1. **Pluggy**: is the access by API open to every account? Its help says "not
   available to every account yet". One account was tested, and it is open there. May two people of one home, each with their
   own keys, use one installation?
2. **Pluggy**: how long does the consent last, and does a new consent change
   the identifiers of the transactions?
3. **Pierre**: may your own program read the API, and does the free plan
   include it?
4. **Malvo**: does it accept a person for private use, against clause 3.1 of
   its terms?

## Sources

Read on 2026-12-27. Nobody signed up to a service for this study.

- Pluggy: [Passport](https://www.pluggy.ai/passport), [guide of the API](https://passport.pluggy.ai/en/api-guide), [personal use](https://docs.pluggy.ai/en/docs/guides/meu-pluggy-personal-use), [limits](https://docs.pluggy.ai/en/docs/open-finance/rate-limits), [banks](https://docs.pluggy.ai/en/docs/open-finance/institutions-coverage), [prices](https://www.pluggy.ai/precos)
- Pierre: [plans](https://lp.pierre.finance/ajuda-artigo/quais-sao-os-planos-do-pierre), [API](https://docs.pierre.finance/api-services/authentication)
- Malvo: [prices](https://malvo.io/), [who may sign up](https://docs.malvo.io/dashboard/production/), [terms](https://malvo.io/legal/2026-09-03/terms.txt)
- Open Finance MCP: [price](https://www.openfinancemcp.ai/preco), [terms](https://www.openfinancemcp.ai/termos). Banco MCP: [plans](https://banco.mcp.ai/), [terms](https://banco.mcp.ai/termos)
- Files: [Nubank](https://comunidade.nubank.com.br/novidades/post/exporte-extratos-diretamente-de-sua-conta-nubank-pelo-app-rbRYnw8qndyPd2S), [Inter](https://blog.inter.co/super-extrato-inter/), [C6](https://www.c6bank.com.br/blog/web-banking-do-c6-bank-o-que-e-e-quais-operacoes-disponiveis), [Mercado Pago](https://www.mercadopago.com.br/blog/como-obter-extrato-mercado-pago), [guide of a third party](https://fikko.com.br/blog/o-que-e-ofx-e-como-exportar)
- Rules: [questions and answers of the Central Bank](https://www.bcb.gov.br/meubc/faqs/s/open-finance), [Joint Resolution 1/2020](https://normativos.bcb.gov.br/Lists/Normativos/Attachments/51028/Res_Conj_0001_v10_P.pdf), [Joint Resolution 21/2026](https://www.bcb.gov.br/estabilidadefinanceira/exibenormativo?tipo=Resolu%C3%A7%C3%A3o%20Conjunta&numero=21), [LGPD](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709compilado.htm)

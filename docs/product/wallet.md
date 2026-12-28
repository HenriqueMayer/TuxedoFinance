# Wallet

[Documentation](../README.md) / [Product](README.md) / Wallet

Accounts, cards, transfers, other currencies and points. Investments have
their [own page](investments.md), and so does the
[analysis of one item](analysis.md#analysis-of-one-item).

## Accounts

- A bank is a group of accounts. It appears with its first account and goes
  with its last one.
- The bank of a new account is chosen from the banks that the owner has, or
  typed as a new name.
- An account has an opening balance. Its balance is that amount plus its
  movements up to today.
- The window of an account lists its latest movements up to today. A
  movement with a later date, for example a month of a repeating entry, is
  not in the balance yet and is not listed.

## Cards

- A credit card belongs to an account. It has a closing day and a due day,
  and each statement month has an invoice.
- A purchase on the closing day or after it goes to the next statement. When
  the due day comes before the closing day, the invoice is due in the month
  after the closing. With closing on 20 and payment on 5, a purchase of 19
  November is due on 5 December, and one of 20 November on 5 January.
- The window of a card lists the invoices up to the open statement, newest
  first, and the later statements apart, next month first.
- A card has one settlement setting. With "I confirm each invoice payment"
  on, an invoice stays open until a payment is recorded. With it off, the
  invoice is paid from the account on its due date. Turned on, it holds for
  the invoices due from the first day of that month on. Turned off, it does
  not change an invoice that already uses confirmed payments.
- A debit card belongs to an account too. An entry paid with it leaves the
  account on its date; the card only names how it was paid. The Wallet does
  not list debit cards.

## Transfers

A transfer moves an amount between two accounts. Between two currencies, the
owner types the amount that left and the amount that arrived. A transfer is
undone and recorded again; it is not changed.

## Other currencies

- An account has a currency, chosen when it is created: BRL, USD, EUR, GBP,
  JPY or CHF. It does not change after that. Entries and balances stay in the
  currency of their account.
- An exchange rate is typed by the owner in Settings: one unit of a currency
  in the currency of totals, for a date. A new rate for the same date replaces
  the old one. The application calls no outside service.
- A total in the currency of totals uses the latest rate on or before its
  date. Without a rate, the amount is left out and the screen says so. The
  Wallet, the net worth and the analysis also name the currency and link to
  the rates.

## Points and miles

- A program has a name and a unit that the owner names (points, miles). The
  Wallet shows the programs after the investments. Without a program it shows
  one link to add the first.
- The owner records points earned, used and expired, with up to two decimals.
  Points cannot go below zero.
- A redemption takes points from the program and adds an amount to an
  account, in the currency of the account.
- An entry can be undone. The undo of a redemption returns the points and
  removes the amount from the account. Points that later entries use are not
  removed. A program with entries is not deleted.
- Points are not money: they do not count in the net worth.

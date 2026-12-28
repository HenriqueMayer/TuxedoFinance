# Wallet

[Documentation](../README.md) / [Product](README.md) / Wallet

Accounts, cards and transfers. Investments have their [own page](investments.md), and so
does the [analysis of one item](analysis.md#analysis-of-one-item).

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
- A card of a [bank connection](../integrations/open-finance/README.md) always waits
  for the payment, for the invoices due from the first day of the connection on. Its invoice also
  shows the total of the bank and how far the records are from it.
- A debit card belongs to an account too. An entry paid with it leaves the
  account on its date; the card only names how it was paid. The Wallet does
  not list debit cards.

## Transfers

A transfer moves an amount between two accounts. It is undone and recorded
again; it is not changed.

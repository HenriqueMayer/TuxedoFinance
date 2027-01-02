# Changelog

Changes that the owner of an installation can notice. Versions follow
[Semantic Versioning](https://semver.org/).

## Unreleased

The next version is 3.0. It starts with an empty database: an installation of
2.x does not update to it with its records. On a database of 2.x it stops with a
message and changes nothing.

### Added

- Home starts with twelve months: income, what is saved, each card, the other
  expenses and the balance at the end of each month. Each value opens what it is
  made of, down to the purchase.
- A part of the income, or a fixed amount, can be saved every month, before what
  is left to spend.
- A simulation has a row for each card, also without a purchase, and a row for
  what is saved.
- A receipt of a recurring income can count in the month before its date: an
  advance on 20 December and the rest on 5 January are both of December.
- An investment can stay out of the totals and of the net worth. Its card still
  shows its value.
- The file of a credit card can be imported, in CSV or OFX. A row that was
  skipped, or whose entry was deleted, does not come back as a new one in the
  next file, and a record of a near day is shown as a possible match.
- In an import, the installments of one purchase meet in one record, and a row
  can take the place of the month that a repeating entry expected.
- A refund on a credit card can be recorded, by hand or from an imported row. It
  lowers the invoice and the spending of its category.
- **Settings, Bank connections**, for an installation that turns a bank service on:
  the rows of a bank wait in the review of the import, read with a button and once
  a day. The first service is Pluggy Passport. Without it nothing calls outside.
- **New here? Start here** on Home, for an owner without an account: connect every bank,
  and check what is created here before it is. A changed balance or day shows a warning.
- A bank that cannot be read no longer stops the next one, and an amount that a bank changed
  is said on Home.
- The review of a bank connection suggests a category for each row, from what the bank says
  or from a word of the description, and shows where the suggestion came from. The choice
  of the owner for the same description comes first.
- **Review all rows** on Home: the rows of every bank in one sheet, with one line for each
  place, suggested categories that are created only if they are used, the months and balances
  as they will be, and one approval that can be undone.
- A category can be created from the review of an import, without leaving it.
- The review of an import floats over the page, and returns to the window that opened it.
- The help of a bank connection has pictures, and says which code to copy.
- Several banks are connected with one form and one password.
- A typed password or key can be seen before it is sent.
- A transfer between two connected accounts is proposed from its two rows, and is recorded once.
- The sets of categories to import have a phone, shopping, insurance and loans. The
  Portuguese one groups restaurants and delivery under "Alimentação".
- The form of a new bank connection has a help button: what to copy from the service, and where to paste it.
- **Refresh bank data** on Home reads every connected bank with one press.
- The invoice of a connected card waits for its payment, and shows the total of the bank
  beside the records. A debit with the value of an open invoice is proposed as its payment.
- The text of an imported statement leaves the database with the confirmation.
- **Settings, Security**: a new password, a second factor with recovery codes, the
  open sessions with a button to end each one, and what happened to the access.
- **Settings, Your records**: one file with every record, in CSV and in JSON, and
  the deletion of the user.
- An installation with `HTTPS=True` requires the second factor from every user.
- **Settings, Backup**: an encrypted backup every day and before an update. Only
  the code that the application shows once opens it. `restore` puts one back.
- Failed sign-ins are limited for each username too.
- One action makes one record. A second press, or a save after an answer that
  was lost, does not repeat it.
- A window with text that was not saved asks before it closes, and keeps the
  text when the session ends.
- A save works without the internet when the server is on the same computer.
- A change that another tab or device made is not overwritten: the form says
  that the record changed.

### Changed

- The sheet is now called a simulation, and the current month is whole in it: it
  also has what already happened.
- What is left of a month, on Home, no longer counts what is saved or invested.
- An address that does not exist, a deleted record and a server that is off
  say what happened and what to do. A refused value has a message in plain
  words, in both languages.
- The image starts faster, and the browser downloads about a third of the size.
- A long name or a very large amount no longer makes the page wider than a
  phone.
- A new owner starts with the number format of the language: 1,234.56 in
  English. An amount that the format cannot mean, such as "12.50" where the
  point groups the thousands, is refused. It was read as 1.250,00.
- The months ahead and the sheet use the month of every other screen. An
  invoice counts in the month of its statement, not in the month of its due
  date, and what earlier months still have open has its own figure.

### Removed

- Points and miles.
- The month closing, with its balance check and the balance adjustment.
- Other currencies and exchange rates. Every amount is in Brazilian reais.
- Rules of 1.x that had no screen: invoice credits, money kept outside the
  plan, PIX off for an account, investment fees, realized gain and the class
  of an investment, an entry divided between categories, the choice of the
  invoice of a purchase, the number of the first installment and one month of
  a repeating entry with another amount.

### Fixed

- The balance check of an import no longer says that a balance differs by less than one cent.

## 2.1.0 — 2026-12-28

What was ready since 2.0, with corrections of security. An installation of
2.0.0 updates to it with its records. Update soon if another device reaches
your installation.

### Added

- The analysis of a period has an area for the credit cards: the statements
  of each month for every card or for one card, what the cards owe today,
  the statements after the current month, and the categories where the cards
  were used.

- Recurring income in Plan: a salary or another income of every month, with
  one receipt or more (a day and an amount each). The two receipts of a CLT
  salary with an advance can be calculated. Each receipt is a repeating
  entry that the income controls.

### Changed

- The documentation has one page for each subject and one index
  ([docs](docs/README.md)). New pages: getting started, backup and update,
  security and privacy, and what a bank connection would cost. The plan of the
  next versions and the reasons of the choices have their own folders.
- Behind a proxy, the application reads the address of a visitor from the last
  proxy only. `HTTPS=True` means one proxy; `TUXEDO_PROXIES` gives another
  number.
- With `HTTPS=True`, the browser keeps the `https` rule for the name of the
  installation only, and not for the other names of the domain.
- The image has Alpine Linux as its base, with SQLite 3.54.1 and Django 6.0.11,
  and is smaller.
- An amount goes up to 999,999,999,999.99, and a date from 1900 to 2199.

### Fixed

- The window of an account lists its movements up to today; it no longer
  starts with the months ahead of repeating entries and of later invoices.
- The window of a card starts with the open invoice; the later invoices are
  in their own list.
- The debit of an invoice names its month in words ("Platinum invoice
  October 2026").
- The bank of an account and the institution of an investment are chosen
  from a list of the application. Options of a form are chips, and the
  button that completes a window is on the right.
- In the analysis, a preset that gives the same months as another one (for
  example "All" and "This year" when the records start in January) can be
  chosen, and the mark under the track has its name.
- In the analysis, a press on the name of an area no longer moves the title
  and the bar of areas out of the window, and the bar marks the area in view.
- The review of an old month opens when a bill repeats every month.
- The bank of an account can change when an investment names the old bank.
- The container is `healthy` with `HTTPS=True`.

### Security

- The limit of attempts to sign in and to sign up counts for the whole
  installation, and the visitor cannot start it again.
- A statement file with a wrong structure is refused at once, and the reading
  of a file does not stop other entries.
- A value that no screen can show is refused, and does not cause an error of the
  server.
- The browser keeps no answer with records.
- After a sign-out, the other tabs also leave. When a session ends, the
  application asks for a sign-in.
- The application does not start with an example `SECRET_KEY`.

## 2.0.0 — 2026-11-11

2.0 is a new application on the 1.x financial rules. It has a new database
and no upgrade from 1.x.

### Added

- A React client and a JSON API replace the server-rendered pages.
- One month control in Transactions and in the month window: a step to each
  side, and the months of a year behind the name of the month.
- Lists with a search box, a calendar and a file field of the application in
  every form, in place of the controls of the browser. On a phone they open
  as a sheet at the bottom of the screen.
- A field for an amount writes its separators while the owner types.
- A setting for how numbers are written: 1.234,56 or 1,234.56.
- The options of an entry (repeat, installments, note) are in view.
- An analysis of one account, card or investment, opened from its window:
  twelve months of the item and its part of the total of its kind.
- An analysis window, opened from Home: income and expenses, categories, net
  worth and investments over a period of months, against the period before.
- Four destinations: Home, Transactions, Wallet and Plan.
- Debit cards in the Wallet, beside accounts and credit cards.
- Every object opens in a window above the current page. A window has an
  address, and the page behind keeps its position and filters.
- Add entry on every screen, with the key N. A known description fills the
  category and the account or card.
- Home with blocks that the owner shows, hides and orders: Left to spend,
  Where the money went, Due soon, Net worth.
- A line on Home that says whether the records are up to date.
- A monthly schedule for a repeating entry: confirm, skip or restore a month,
  and change the amount from a month.
- One settlement setting for each credit card: the owner confirms each
  invoice payment, or the invoice is paid from the account on its due date.
- Investments in the Wallet: a balance or units with a price, deposits and
  withdrawals with an account, and one field for the value of today.
- Net worth: accounts and investments less the card debt, with the last
  twelve month ends.
- Plan on one page: a limit of the month and category budgets that hold from
  their month on, and goals that reserve a part of an account or investment
  balance.
- Left to spend counts from the limit of the month when there is one.
- A Goals block on Home.
- Months ahead on Plan: the cash that the records expect, and the balance at
  the end of each month.
- A sheet to try changes on those months, with saved sheets.
- Calculators: net CLT salary and compound growth.
- Accounts in other currencies, exchange rates typed in Settings, and
  transfers between currencies.
- Statement import (OFX and CSV) in Transactions: review each row, confirm
  all at once, undo.
- Points and miles in the Wallet: points earned, used and expired, and a
  redemption for money in an account.
- Month closing: compare each account with the bank, see the result of the
  month and set the next limit. Home asks for it once a month.
- A public page that runs the application with fictional data, in the
  browser, without a server. It replaces the 1.x preview page.
- Categories are exported to a CSV file and imported from one.
- Actions are buttons with icons, a card lifts under the pointer, and the
  page of a destination changes with a short transition.

### Removed

- The assistant.
- The automatic alerts (possible duplicates, subscription increases, cash
  shortage, goals behind). A budget and a goal show their own state.
- Pages that work without JavaScript.
- The Django admin.

## 1.x

The versions before 2.0 were a server-rendered Django application. Their
notes are in the changelog of the tag
[`v1.0.2`](https://github.com/HenriqueMayer/TuxedoFinance/blob/v1.0.2/CHANGELOG.md).

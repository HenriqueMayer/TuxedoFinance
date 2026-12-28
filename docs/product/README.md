# What the product does

[Documentation](../README.md) / Product

Tuxedo Finance is a self-hosted personal finance application for one person
who enters data by hand. It has no bank connection and calls no outside
service. An entry takes a few seconds, and Home answers the owner's questions
about the month.

One installation can hold more than one user. Each user sees only their own
records, and nothing is shared between them.

## The four places

The rail (wide screen) and the dock (phone) hold the same four destinations
and the Add action. Settings opens from the rail or from the phone header.

| Place | Answers | Holds | Rules |
|---|---|---|---|
| Home | How is this month? | Blocks that the owner chooses and orders | [Home](home.md), [Analysis](analysis.md) |
| Transactions | What did I record? | The entries of a month, with search and filters | [Entries](entries.md), [Statement import](statement-import.md) |
| Wallet | What do I have and what do I owe? | Accounts by bank, credit cards, invoices, transfers, investments, points and miles, accounts in other currencies | [Wallet](wallet.md), [Investments](investments.md) |
| Plan | What do I intend? | The limit of the month, category budgets, goals, recurring income, the months ahead, the sheet, calculators and the month closing | [Plan](plan.md), [Month closing](month-closing.md) |

## The window

Every object opens the same way: in a window above the current page, from the
element that was pressed. The page behind keeps its position and its filters.
A window has an address, so Back closes it and a link reopens it. The look is
in [`web/DESIGN.md`](../../web/DESIGN.md#the-window).

<img src="../images/en/window.png" alt="The window of the month, open above Home: result, income and expenses, the last six months, and the categories" width="720">

## Languages and formats

The interface is in English and Brazilian Portuguese, with a light and a dark
theme. The owner chooses the currency of totals, the date order and how
numbers are written: 1.234,56 or 1,234.56. The number format holds for amounts,
percentages and quantities that are shown, and for every amount that is typed.
An amount keeps the symbol of its currency and the place of that symbol.

A new owner starts with 1.234,56, in both languages. In a field for an amount,
the two separator keys keep the meaning of the choice:

| Format | Groups thousands | Starts the decimals | "12.5" typed key by key is |
|---|---|---|---|
| 1.234,56 | the point | the comma | one hundred and twenty-five |
| 1,234.56 | the comma | the point | twelve and fifty cents |

An owner who types decimals with a point must choose 1,234.56 in Settings
before the first entry. A typed thousands separator shows at once, and
Backspace deletes a typed separator alone.

## The public page

The public page (`site/`) runs this application in the browser with the data
of a fictional owner. It is read-only: a save is refused with a message, and
nothing leaves the browser.

## What it does not do

- **Connect to a bank.** The records come from typing or from a
  [statement file](statement-import.md). The study of a connection is in
  [Open Finance](../integrations/open-finance/README.md).
- **Move money.** Nothing in the application starts a payment.
- **Share a wallet.** Two users of one installation do not see each other.
- **Change or recover a password on the screen.** The person who runs the
  installation does it with a [command](../operations/README.md#commands).

These parts of 1.x have no screen in 2.0:

| Area | State |
|---|---|
| Automatic alerts (duplicates, subscription increases, cash shortage, goals behind) | Not planned. A budget and a goal show their own state |
| An entry divided between categories (a split) | Rules moved, no API or screen. The reads count a split in each of its categories |
| Points bought with an account or a card, IOF on a redemption, a deposit paid with points, points earned by an invoice payment | Rules moved, no screen |
| Invoice credits, the choice of the invoice of a purchase, the number of the first installment | Rules moved, no screen |
| Investment fees, realized gain, remunerated cash, the edit of a recorded operation | Rules moved, no screen. An operation is undone and recorded again |
| The change of a transfer, one month of a repeating entry with another amount | Rules moved, no screen. A transfer is undone and recorded again |
| The list, the new name and the deletion of a debit card | API only |
| The parent of a category | Set only by an imported [category file](entries.md#categories) |

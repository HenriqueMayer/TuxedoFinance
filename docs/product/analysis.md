# Analysis

[Documentation](../README.md) / [Product](README.md) / Analysis

There are two analyses: of a period, opened from Home, and of one account,
card or investment, opened from its window. The server calculates every
figure.

## Analysis of a period

**Analyze**, beside the title of Home, opens the analysis of a period of
months, the last six at first. It answers five questions, each with a chart
and its figures.

| Section | Shows |
|---|---|
| Income and expenses | The totals and the result of the period, the expenses for each month, and one pair of bars for each month |
| Where the money went | The top-level categories, largest first, with the part of the expenses that each one takes. One category opens month by month |
| Cards | The statements of the period for the credit cards, what the cards owe today, the statements after the current month, and the categories where the cards were used |
| Net worth | The net worth at each month end, with accounts, investments and card debt |
| Investments | The value against the cost at each month end, and the positions at the end of the period with the part of each one |

Each section is a block with its name in a band at the top. A bar with the
five names stays at the top of the window: a press goes to a section, and
the bar marks the section in view. Only the content under the bar scrolls;
a section near the end, which cannot reach the top, is marked after its press.

### Cards

The section opens with every credit card together: the total of the
statements, one series for each card in the chart (for up to three cards;
with more, the chart has their total), and one row for each card with its
part of the total and what it owes. A press on a card shows that card alone:
its figures, its statements and its categories.

A statement is the card expenses that its month bills, as in the invoices.
"Owed today" counts the later installments, and "Later statements" shows what
the statements after the current month already have, for up to twelve months;
these two follow today and not the period. A click on a month opens the card
entries of its statement. Cards of accounts in two currencies are not added:
the owner chooses the currency.

### The period

The owner chooses the period with a preset (3, 6 or 12 months, this year,
all) or with the two handles of a slider, and moves it one month at a time.
A period ends at the current month at the latest and has at most 60 months.
The address keeps the period.

A handle follows the pointer and comes to rest on the nearest month. Each
month is a dot on the track; the dot where a moving handle will rest is lit
and has the name of its month, and the positions of the presets have their
names under the track. Two presets can give the same months, for example
this year and all when the records start in January: the preset that the
owner pressed is the marked one. The track covers the records and twelve
months at least.

### Reading a chart

In each chart of a period, except "Later statements":

- Under the pointer, a label with the values of one month floats above the
  plot. It does not cover the marks.
- A click on a month opens the origin of its values in a window above the
  analysis: the entries of the month (or of one category, or of the cards),
  the accounts, investments and card statements of the month end, or the
  investment operations of the month. Each row opens its record in the place
  of that window, except the statements of a card. Back or Escape returns to
  the origin, then to the analysis, which keeps its period.
- A drag over months gives the figures of those months: the income, the
  expenses and the result, the amount of the category, or the change of the
  net worth or of the investments from the first month end to the last one.
  "Use as the period" makes those months the period. With the pointer on
  the selected months, the label shows the same figures. Escape, a click in
  the chart or a press outside it ends the selection.

### Changes and currencies

Each total comes with its change against the period before, which has the
same length. When the period before starts before the oldest record, no
change is shown, and the window says so. The current month is not over: its
bars are lighter and have a dashed edge.

Income, expenses and categories are in one currency; with records in two
currencies the owner chooses one. Net worth and investments are in the
currency of totals. The month ends use the same rules as the
[net worth](home.md#net-worth) window.

## Analysis of one item

The window of an account, of a credit card and of an investment has
**Analysis**. It opens above that window and covers the twelve months to the
current one.

<img src="../images/en/insight.png" alt="The analysis of one account: its balance at the end of each month, and what entered and left" width="720">

| Item | Shows |
|---|---|
| Investment | The value at each month end; the deposits, withdrawals and yields of each month; the gain of the units held |
| Account | The balance at each month end; what entered and left in each month; the change of the period |
| Credit card | The statement of each month; what the card owes today; the categories where it was used |

Each analysis ends with the item beside every item of its kind: its value
of the total (for example R$ 100 of R$ 1,000 invested), one bar that compares
the two, and the list of the items with the part of each. The comparison is
in the currency of totals.

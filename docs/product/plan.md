# Plan

[Documentation](../README.md) / [Product](README.md) / Plan

Plan is one page for what the owner intends. It shows the current month.

## Limit of the month

- The limit is what the owner intends to spend in a month. It holds from the
  month in which it is set until the owner changes it. The months before keep
  the value that they had.
- **Left** is the limit minus the expenses of the month. The expenses use the
  rule of Home: the billed month, with the repeating entries that the month
  still expects.
- For the current month, the page also divides what is left by the days from
  today through the end of the month.

## Category budgets

- A budget is a limit for one expense category. It counts the category and
  its subcategories, and it holds from its month on, like the limit of the
  month.
- The page offers the top-level categories that have expenses and no budget,
  with the average of the three months before.
- A budget does not change the limit of the month. The two are compared with
  the expenses separately.

## Goals

- A goal has a name, a target amount and an optional date.
- A goal counts money that exists. The owner reserves a part of a balance
  for it: of an account, or of a balance investment that is not archived. A
  reservation moves no money. A goal has one reservation for each balance.
- The active goals cannot reserve more than the positive balance. When a
  balance later falls below its reservations, each goal gets a share in
  proportion to its reservation.
- **Saved** is the reserved amount that the balances cover.
- With a later date, the goal shows what each month from now through that
  date must add. A goal whose date passed says so.
- An archived goal keeps its record and frees its balances. A goal can be
  deleted.
- An investment with a reservation keeps its kind.

## Recurring income

- A recurring income is a salary or another income that arrives every
  month. It has a name, the account that receives it, a category and one to
  six receipts. A receipt is a day of the month and an amount: a salary with
  an advance has two.
- A receipt counts in the month of its date or in the month before. An
  advance on 20 December and the rest on 5 January can both be of December.
  The first and the last month of an income are months of the salary, so the
  rest of the last month arrives after it.
- The category is an income category or one without a type; expense
  categories are not listed, and the form says so. A new income category is
  created in the form, with its name, and becomes the choice. Without a
  category to list, the form asks for that name at once.
- Each receipt is an entry that repeats every month, so Transactions, the
  balances and the months ahead count it as any repeating entry. A receipt
  whose day already passed in the first month is recorded on that day.
- The income controls its entries. An entry of a receipt is not changed or
  deleted in Transactions; its window leads to the income. The months of a
  receipt stay in its monthly schedule: confirm, skip or restore one month,
  or change the amount from a month on.
- **Calculate from a CLT salary** asks the server for the two receipts of a
  Brazilian employee: the advance is a percentage of the gross salary, and
  the rest is the net pay of the month less the advance, so INSS, income tax
  and the other deductions leave the second receipt. The result fills the
  receipts and the owner can change them. The income keeps the amounts, and
  the gross salary and the percentage to calculate again; it does not follow
  a new salary or the tables of a new year by itself.
- With "Confirm each receipt", a receipt changes the balance only after the
  owner confirms its month.
- An income can have a last month. With past months, a new amount holds from
  the next receipt, the day and the month of a receipt do not change, and a removed
  receipt ends in the month before the current one. Deleting an income
  removes every month of its entries.
- The page lists the incomes that still repeat, with their receipts and the
  total of a month.

## Saving

- The owner can save a percentage of the income or a fixed amount every month.
  The rule holds from the current month until it changes or ends. The months
  before keep the rule that they had.
- What is saved leaves the income first. The rest is **to spend**: with an
  income of 1,000 and 250 saved, 25% is saved and 750 is to spend.
- Money that goes from an account to an investment in the month is part of what
  is saved. When more is invested than the rule asks, the month saves what was
  invested. A transfer between accounts does not count.
- The rule is a plan. It moves no money and creates no record.

## Simulations

- A simulation is a table to try changes on the [months ahead](home.md#months-ahead).
  It has one row for each source and one column for each month, for 6 or 12
  months. Without a change, it gives the amounts of Home.
- Each repeating entry, each later entry and each card has a row. The other
  entries of the current month share one. A card without a purchase has a row
  too, so the total of its invoice can be typed.
- A typed value replaces the recorded value of a cell in the simulation only. An
  emptied cell returns to the recorded value. The owner can add up to 40
  rows; an added row has one amount for each month. So a simulation with only
  typed totals works in an empty installation.
- A percentage that is saved follows the income of the simulation, until the
  owner types the saving of a month.
- It shows the balance with the changes and the balance without them.
- It can be saved under a name. It stores the changes only, so it follows the
  records when it opens again.
- Nothing in a simulation creates or changes a financial record.

## Calculators

- **Net salary (CLT)** gives the net pay of a Brazilian employee from the
  gross salary: INSS, income tax, optional deductions, the 13th salary, the
  vacation month, the year and the FGTS deposit. It uses the tables of the
  current year, or the latest ones and says so. Tables exist for 2026.
- **Compound growth** gives a balance after 1 to 600 months, from an initial
  amount, a contribution for each month and a rate for each month or each
  year.
- A calculator reads no record and saves nothing.

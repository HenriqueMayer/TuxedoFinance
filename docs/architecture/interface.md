# Interface

[Documentation](../README.md) / [Architecture](README.md) / Interface

What the client has today: its pages, its windows and its shared parts. A new
interface can change all of it, and this page is the list of what it must
still offer. How things look, and why, is in
[`web/DESIGN.md`](../../web/DESIGN.md). What each thing means is in
[Product](../product/README.md).

## Pages

Defined in `web/src/router.tsx`.

| Address | Page | What the owner does there |
|---|---|---|
| `/login`, `/signup` | `src/routes/auth.tsx` | Signs in, with a code when the second factor is on, or creates a user while sign-up is open |
| `/second-factor` | `src/routes/second-factor.tsx` | Turns on the second factor, where the installation requires it. No other page opens before |
| every page below | `src/routes/shell.tsx` | The frame: rail or dock, Add (key N), Settings |
| `/` | `src/routes/home.tsx` | Reads the months ahead and the blocks of Home; reads every connected bank |
| `/transactions` | `src/routes/transactions.tsx` | Finds entries. The address keeps `month`, `q`, `type` and `page` |
| `/wallet` | `src/routes/wallet.tsx` | Reads accounts, credit cards and investments |
| `/plan` | `src/routes/plan.tsx` | Reads the limit, budgets, goals, the saving, incomes and simulations |

## Windows

Defined in `web/src/windows/host.tsx`. The search parameter `w` names the
window and `w2` one window above it; there is no third level. `wm` is the month
of the month window and `wp` the period of the analysis. `:n` is the number of
a record.

| Subject | Address | What the owner does there |
|---|---|---|
| Entries | `add`, `transaction:n` | Records, changes or deletes an entry |
| | `schedule:n` | Confirms, skips or restores a month; changes the amount from a month on |
| | `categories` | Creates, renames, deletes, imports and exports categories |
| | `import`, `import:n` | Sends a statement file, reviews its rows, confirms, undoes or discards |
| Wallet | `new-account`, `account:n` | Creates, changes or deletes an account; reads its movements; undoes a transfer |
| | `new-card`, `card:n` | Creates a card; changes or deletes a credit card; reads its invoices |
| | `invoice:n` | Reads an invoice; confirms or undoes a payment |
| | `transfer` | Moves an amount between two accounts |
| | `new-investment`, `investment:n` | Creates an investment; records its value, deposits, withdrawals and yields; archives or deletes it |
| Plan | `limit`, `new-budget`, `budget:n` | Sets or ends the limit of the month or of a category |
| | `new-goal`, `goal:n` | Creates, changes, archives or deletes a goal; reserves balances |
| | `new-income`, `income:n` | Creates, changes or deletes a recurring income; calculates a CLT salary |
| | `saving` | Sets or ends what is saved each month |
| | `sheet`, `sheet:n` | A simulation: tries changes on the months ahead; saves them under a name |
| | `salary`, `growth` | Uses a calculator |
| Reading | `ahead:month:row` | Reads what one value of the months ahead is made of, down to a record |
| | `month`, `due`, `worth` | Reads a month, what is due, and the net worth |
| | `analysis` | Reads a period in five sections |
| | `origin:…` (above the analysis) | Reads what one month is made of, and opens a record |
| | `insight:…` (above an item) | Reads twelve months of one account, card or investment |
| Installation | `settings` | Changes language, theme and formats; signs out |
| | `security` | Changes the password; turns the second factor on and off; ends other sessions; reads what happened to the access |
| | `records` | Downloads every record in one file; deletes the user |
| | `connections` | With a bank service: connects a bank, with help on what to copy from the service; says which account is which, reads it, removes it |
| | `start` | A new owner: connects every bank, or creates the first account by hand |
| | `setup`, `setup:n` | Checks, changes and creates the accounts and cards that the banks need here; `n` is one account of a bank |
| | `review` | The waiting rows of every bank: what only moves, the category of each place, and one approval with its undo |
| | `backup` | For the first user: creates the code of the backups, makes one, downloads one |
| | `home-blocks` | Shows, hides and orders the blocks of Home |

The sheet and the analysis open at full size. The review of an import and the one of every bank float. The review of an import opens in `w2` from the bank connections and from a row of the review of every bank.

## Typed text, the network and the session

- `web/src/lib/unsaved.ts` knows what was typed in a window and not saved. A
  save that works forgets the text of its form.
- A request goes out also when the browser says that there is no internet: the
  server can be the same computer. A request that fails says so in the form.
- A read that fails shows `LoadFailed` (`web/src/ui/Boundary.tsx`): the server
  is off, the record does not exist, or another failure. A retry shows only when
  it can help. `web/src/routes/problem.tsx` has the page of an unknown address
  and the page of an application that could not start.
- When the session ends, the page starts again at the sign-in. With typed text
  in a window, `web/src/windows/again.tsx` asks for the password, and the code, above it, and
  the text stays. Only the same user can sign in there: another user starts
  with an empty page.

## Shared parts

All in `web/src/ui/`.

| Need | Part |
|---|---|
| The window | `Window`; `Boundary` for its loading and its error |
| A form | `Field` (label, help, errors), `AmountInput`, `Select`, `NameChoice`, `DateField`, `MonthField`, `FileField`, `OptionChip`, `Segmented` |
| A panel under a control | `Panel`, `Menu`, `Months` |
| A month or a period | `MonthPicker`, `RangeSlider` |
| A figure | `Meter`, and `BarChart`, `LineChart`, `ShareBar` and `Swatch` in `charts.tsx` |
| A mark | `icons.tsx`: line icons, and the bow tie |

Colors, sizes and times are tokens in `web/src/styles.css`: 14 color roles in
two themes, three radii and one shadow. A component names a role and never a
color, so a new palette is a change of one file. A phone is a screen under
40 rem.

## Rules that a new interface keeps

- The client does not calculate money, a total or a percentage.
- An amount is typed with the [format of the owner](../product/README.md#languages-and-formats).
- A window, a filter and a period have an address: Back, reload and a link
  work.
- Every action works with a keyboard and with a screen reader, in both
  themes, on a phone and on a desktop.
- Text comes from `web/src/i18n/`, in both languages.
- The demonstration runs the same client, so a new screen needs its recorded
  answers in `backend/reports/demo.py`.

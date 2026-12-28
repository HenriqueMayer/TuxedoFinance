# Investments

[Documentation](../README.md) / [Product](README.md) / Investments

- An investment has a name, an institution and one of two kinds. A *balance*
  is one amount that grows, for example savings or a fund. *Units and price*
  is a quantity with a unit price, for example shares. The name is unique in
  its institution.
- An investment can start with what it already holds. That opening balance
  moves no money.
- **Value today** is one field. For a balance, the owner types the balance of
  today and the increase is saved as a yield. For units, the owner types the
  unit price of today. A lower balance is refused: it needs a withdrawal.
- A deposit takes money from an account, and a withdrawal returns money to
  one. The screen offers the accounts in the currency of the investment. A
  withdrawal cannot exceed what the investment holds on its date.
- **Cost** is a weighted average. A withdrawal takes cost in proportion.
- Units without a recorded price are valued at their cost.
- An operation can be undone when the later operations stay valid.
- An investment without operations can be deleted. One with operations can be
  archived: it leaves the Wallet grid, accepts no new operation and still
  counts in the net worth.

An investment in another currency needs its exchange rate **before** the
operation is recorded: the analysis takes the cost in the currency of totals
from the rate that exists at that moment. Without it, the cost counts as zero
and the gain looks larger than it is. The value itself is right as soon as a
[rate](wallet.md#other-currencies) exists.

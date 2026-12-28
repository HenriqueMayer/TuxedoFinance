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
  one. A withdrawal cannot exceed what the investment holds on its date.
- **Cost** is a weighted average. A withdrawal takes cost in proportion.
- Units without a recorded price are valued at their cost.
- An operation can be undone when the later operations stay valid.
- An investment without operations can be deleted. One with operations can be
  archived: it leaves the Wallet grid, accepts no new operation and still
  counts in the net worth.
- An investment can stay **out of the totals**. Its card and its window show
  the value, and the total of the Wallet, the net worth and the analysis do
  not count it. A deposit to it still leaves the account and still counts as
  saved.

## Money set aside in a bank

Some banks keep money apart inside an account, for example a "caixinha", a
"cofrinho" or a "porquinho". Each one is an investment of the kind *balance* at
that bank: putting money in is a deposit, taking it out is a withdrawal, and
the increase is a yield. The balance of the account does not include it.

An investment held in another currency is recorded by its value in reais.

# How to activate a service

[Documentation](../../README.md) / [Open Finance](README.md) / Activation

Choose by price. Only the first two ways work in this application today:

| Way | Price | In this application |
|---|---|---|
| [Files of your bank](#without-open-finance-r-0) | **R$ 0** | Works in every installation, with nothing to turn on |
| [Pluggy Passport](#pluggy-passport-recommended-r-0) | **R$ 0**, up to 5 banks | Works from version 3.0 on, after you turn it on |
| [Pierre](#pierre-r-0-with-one-bank-r-39-a-month-with-five) | R$ 0 with one bank, R$ 39 a month with five | No field for its key yet |
| [Banco MCP](#banco-mcp-from-r-2990-a-month-with-an-api) | From R$ 29.90 a month | No field for its key yet |
| [Open Finance MCP](#open-finance-mcp-15-days-free-then-r-49-a-month-for-each-person) | R$ 49 a month for each person | No field for its key yet |
| [Malvo](#malvo-r-79-a-month) | R$ 79 a month | No field for its key yet |

The prices and the steps at each service come from its own pages, read on
2026-12-27.

## Without Open Finance (R$ 0)

1. In the application or the site of your bank, export the statement of the account
   in OFX or CSV, or the bill of the card in CSV or OFX.
   [What each bank exports](README.md#files-that-the-banks-export).
2. Here, open **Transactions, More actions, Import statement**. Choose the account
   or the card, and the file.
3. Review the rows and confirm. See
   [Statement import](../../product/statement-import.md).

Nothing passes through another company, and there is no key to keep.

## Before you connect a service

- Use an e-mail and a password that only you have, and turn on the second
  factor when the service offers it.
- The secret of an API is a key to your bank data. Keep it in a password
  manager. Never paste it in an issue, in a chat or in a file of this
  repository.
- Write down the day on which each consent ends.

## Pluggy Passport (recommended, R$ 0)

1. Open [passport.pluggy.ai](https://passport.pluggy.ai/) and sign in. Each
   person has their own account, tied to one CPF.
2. Verify the account: connect one bank account in your own name. **Conectar e
   adicionar à carteira** also keeps that bank connected; **Conectar só a
   identidade** only confirms the CPF.
3. Connect the other banks, up to 5 in all. Each one sends you to the bank to
   authorize.
4. Open **Acesso via API**. Create a personal team, select the connections and
   press **Criar acesso**. Save the Client ID and the Client Secret; the secret
   is shown once. If the menu does not exist in your account, ask the support:
   the access is not open to everybody yet.
5. In **Conexões na API**, wait for "Disponível na API" and copy the `itemId`
   of each bank. A bank that you connect later is not shared by itself: select
   it there.
6. To see that it works, run the two commands of its
   [guide](https://passport.pluggy.ai/en/api-guide): one asks for a key that
   lasts two hours, the other reads the accounts of one bank. Put the secret in
   a variable, not in the command: a command stays in the history of the
   terminal.

The dashboard for developers of Pluggy, with its *Connect Token*, is another
product: it is for companies, with a trial and then a commercial price. For your
own accounts, use the Passport.

### In this application

1. Put `TUXEDO_BANK_SERVICES=pluggy` in the `.env` file and run
   `docker compose up -d`.
2. Open **Settings, Bank connections** and fill the fields. **Help: what to copy and
   paste**, in the form, says the same as this table:

   | Field | What to type |
   |---|---|
   | Service | Pluggy Passport |
   | Client ID | The Client ID of **Acesso via API** |
   | Client Secret | The Client Secret, shown once there |
   | itemId of the bank | The code after the word `itemId`, in the line of this bank in **Conexões na API** (*Connections in the API*). The word itself is only its name |
   | Name of the bank | Any name that you recognize |
   | Current password | The password of this application, not of the bank |

   For the next bank, keep **Same keys as** the first one marked: only the `itemId` and the name
   are new.
3. Press **Create accounts and cards** to create here what the banks have, after
   [you check it](../../product/home.md#the-first-steps). For an account or a card that
   you already have here, press **Choose** instead. Say which one it is and from which
   day it is read: the day after the last one that you recorded.
4. **Read now** brings the rows to the review. After that they come once a day, and
   **Refresh bank data**, on Home and in this window, reads every connected bank at any time.
   The service itself reads the bank once a day, so a purchase can take a day to
   arrive.

A connected card waits for the payment of each invoice. See
[Wallet](../../product/wallet.md).

### When a read is not good

The window of the connection says why. Nothing that was recorded changes.

| It says | Do |
|---|---|
| The service refused the keys | Copy both keys again. If the access was made again, remove the connection and add it with the new keys |
| The service does not know this bank | Compare the `itemId`, and see that the bank is selected in **Acesso via API** |
| The consent ended | Renew it in the Passport or at the bank |
| The bank waits for you | Open the Passport and finish the access |
| The service could not read the bank, did not answer, or asks to wait | Wait. The next read tries again |
| The key that opens the stored values is missing | Remove the connection and add it again. This happens after a restore without the key file |

### To stop

**Here:** remove the connection. The keys leave this computer, and the
records stay.

**At the service:** in **Acesso via API**, revoke the access. To remove everything,
delete the account in the Passport, and end the consent in the application of
each bank.

## Pierre (R$ 0 with one bank, R$ 39 a month with five)

1. Create an account and verify the e-mail or the phone.
2. In **Conexões**, press "+", choose the bank, confirm the CPF and authorize
   in the application of the bank.
3. Copy the key that starts with `sk-` at
   [pierre.finance/api-key](https://pierre.finance/api-key).

Read its terms before you use the key in a program of your own.

## Open Finance MCP (15 days free, then R$ 49 a month for each person)

1. Create an account with an e-mail. The trial asks for no card.
2. Enter the CPF and authorize each bank.
3. Copy the key that starts with `ofm_live_`.

## Banco MCP (from R$ 29.90 a month with an API)

1. Create the account and connect the banks.
2. Subscribe to Plus. The plan Solo (R$ 19.90) does not list the API.
3. In **Configurações, API keys**, create a key that starts with `sk_live_`.

## Malvo (R$ 79 a month)

Ask first if it accepts a person for private use: its guide says yes and its
terms say only for professional activity.

1. Create an account; it starts in a test environment with invented data.
2. Ask for production: CPF, purpose, contacts, terms, plan and a card. The
   review takes up to five business days.
3. Create a production application and save its keys.

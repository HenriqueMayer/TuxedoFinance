# How to activate a service

[Documentation](../../README.md) / [Open Finance](README.md) / Activation

> [!NOTE]
> These are the steps **at the service**. The application reads only
> [Pluggy Passport](#in-this-application). The keys of the other services have no
> field here. The steps come from the documentation of each service, read on
> 2026-12-27.

## Before you start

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
2. Open **Settings, Bank connections**. Type the Client ID, the Client Secret,
   the `itemId` and a name for the bank. The next bank can use the same keys.
3. For each account and card of the bank, choose which one it is here and from
   which day it is read: the day after the last one that you recorded.
4. **Read now** brings the rows to the review. After that they come once a day.
   The service itself reads the bank once a day, so a purchase can take a day to
   arrive.

**To stop here:** remove the connection. The keys leave this computer, and the
records stay.

**To stop:** in **Acesso via API**, revoke the access. To remove everything,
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

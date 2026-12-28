# Getting started

[Documentation](README.md) / Getting started

From nothing to the first entry, with the released image. To look at the
application first, open the
[live preview](https://henriquemayer.github.io/TuxedoFinance/): it runs in the
browser and saves nothing.

## 1. Install

You need [Docker](https://docs.docker.com/get-started/get-docker/) with
Compose. In a new folder:

```bash
curl -fLO https://github.com/HenriqueMayer/TuxedoFinance/releases/latest/download/compose.yaml
curl -fL -o .env https://github.com/HenriqueMayer/TuxedoFinance/releases/latest/download/docker.env.example
```

Generate a key and write it in `.env`, in the line `SECRET_KEY=`. Do not keep
the text that the file has there.

```bash
docker compose run --rm web python -c "import secrets; print(secrets.token_urlsafe(50))"
```

Start it:

```bash
docker compose up -d
```

The first start creates the database. When `docker compose ps` says `healthy`,
open http://127.0.0.1:8000.

## 2. Create your user

1. Under the sign-in form, choose **Create one**, and type a username and a
   password. The e-mail is optional and not used: the application sends no
   message. There is no recovery by e-mail, so keep the password in a password
   manager. Sign-up closes after this first user.
2. Optional: **Settings, Security** turns on the second factor. Keep the
   recovery codes away from this computer.

## 3. Set your formats

Open **Settings** and choose the language, the date order and the number format. Do it before the first entry: a new user starts
with `1.234,56`, where a typed point groups thousands. With `1,234.56` the
point starts the decimals.

## 4. Record

1. **Wallet, New account.** Give the account its balance of today as the
   opening balance.
2. **Add entry**, or the key N, on every screen: an amount, a description, the
   account and a category.
3. **Plan, Set a limit**, so that Home shows how much is left.
4. If you have a statement file of your bank, **Transactions, More actions,
   Import statement** reads it. See [Statement import](product/statement-import.md).

## 5. Keep it safe

- Create the code of the
  [backups](operations/backup-and-update.md#start-the-backups) now, and keep one
  on another disk.
- The application answers only on this computer. Read
  [Security and privacy](security/README.md) before you open it to a phone or
  to a network.

To run it from the source instead, see
[Development](development/README.md#first-run).

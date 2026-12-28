# 0008. Second factor and sessions with django-allauth

[Documentation](../README.md) / [Decisions](README.md) / 0008

- Status: accepted
- Date: 2026-12-27, accepted on 2026-12-28

## Context

The screen has no way to change a password, no second factor and no list of
open sessions. That is acceptable on one computer, and not before a phone or a
bank connection reaches the application.

## Options

- **A. [django-allauth](https://docs.allauth.org/)** in headless mode, with its
  parts for the second factor and for sessions. Seven packages, about 27 MB, of
  which 16 MB is the encryption library that [0009](0009-separate-key-for-stored-secrets.md)
  needs anyway.
- **B. django-otp** and own screens. One small package. Recovery codes are kept
  in clear, and the rest is own code.
- **C. Own code** on basic libraries. The most control, and the place where own
  code is most dangerous.

## Decision

A. In a trial on a copy, an existing user with an existing password signed in,
and the second factor, the new password, the list of sessions and the second
question before a sensitive action worked with the current API.

A code of an application (TOTP) with recovery codes is the base. A passkey is an
extra: browsers accept it on `http://localhost` and on `https` with a name,
and not on `http://127.0.0.1` nor on an address of the home network.

## Consequences

- The sign-in operation of today is removed, because it does not know the
  second factor.
- A shared cache in the database is necessary: without it, one code is accepted
  once by each server process.
- The seeds of the codes are encrypted with the key of 0009.
- A lost phone has two ways back: the recovery codes, and a command on the
  computer of the installation. E-mail stays unnecessary, and becomes optional
  at sign-up.
- Sessions end after 24 hours without use and after 14 days at most. A new
  password ends the others.
- An installation with a public address requires the second factor.
- It is done when the checks C1 and C3 of the
  [readiness checklist](../development/readiness-checklist.md) pass.

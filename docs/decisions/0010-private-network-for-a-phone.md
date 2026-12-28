# 0010. A phone reaches the application by a private network

[Documentation](../README.md) / [Decisions](README.md) / 0010

- Status: proposed
- Date: 2026-12-27

## Context

An entry takes seconds when the phone is in the hand, and today no supported
way exists. Prices and limits were read on 2026-12-27.

## Options

| | Price | Who can knock | Who can read the traffic |
|---|---|---|---|
| **A. Tailscale Serve** | R$ 0, up to 6 people, private use | Only your devices | Nobody else |
| **B. Cloudflare Tunnel** | R$ 0, and a domain (about R$ 40 a year) | The internet, behind their sign-in | Cloudflare |
| **C. A small server in São Paulo**, with Caddy | From R$ 30 to US$ 7 a month, and a domain | The internet | Nobody else |
| **D. The home network, without TLS** | R$ 0 | Everybody at home | Everybody at home |

## Decision

A, as the way that the documentation describes and tests. Nothing opens to the
internet, the certificate is real (so passkeys work), and Tailscale sends the
two headers that the application needs. C stays possible for an owner who wants
it, after the second factor exists. D is not supported.

## Consequences

- The computer must be on when the phone needs it.
- With `HTTPS=True`, the address of the private network is used on the computer
  too.
- The name of the computer appears in public lists of certificates.
- A bank connection by reading works like this. A service that must call the
  application does not.
- A server for other people makes its owner responsible for their data, by law.
- It is done when the guide was followed on a real phone, word by word.

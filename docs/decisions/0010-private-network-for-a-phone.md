# 0010. A computer at home, by a private network first and a domain later

[Documentation](../README.md) / [Decisions](README.md) / 0010

- Status: accepted
- Date: 2026-12-27, accepted on 2026-12-28

## Context

An owner wants to reach the application from anywhere, by a domain of their
own, with the application on a computer at home that can stay on. Today no
supported way exists. Prices and limits were read on 2026-12-27.

## Options

| | Price | Who can knock | Who can read the traffic |
|---|---|---|---|
| **A. Tailscale Serve** | R$ 0, up to 6 people, private use | Only your devices | Nobody else |
| **B. Cloudflare Tunnel** | R$ 0, and a domain (about R$ 40 a year) | The internet, behind their sign-in | Cloudflare |
| **C. A small server in São Paulo**, with Caddy | From R$ 30 to US$ 7 a month, and a domain | The internet | Nobody else |
| **D. The home network, without TLS** | R$ 0 | Everybody at home | Everybody at home |

## Decision

The application runs on a computer of the owner that stays on, in two steps:

1. **A, after phase 3 of the [roadmap](../planning/roadmap.md) has the backup
   and the second factor.** Only the devices of the owner reach it. Nothing
   opens to the internet, and the certificate is real, so passkeys work.
2. **A public address with a domain of the owner, as the last phase.** The way
   (B, or a small server as in C) is chosen then, with prices of that day. The
   second factor is required.

D is not supported.

## Consequences

- The records stay on a computer of the owner. Its disk must be encrypted, and
  the daily backup must also go to another place: a computer can break or be
  stolen.
- The computer must stay on, without going to sleep.
- With `HTTPS=True`, the address of the private network is used on the computer
  too.
- The name of the computer appears in public lists of certificates.
- With B, Cloudflare can read the traffic. That is the main question of step 2.
- A server for other people makes its owner responsible for their data, by law.
- It is done when the guide was followed on a real computer and a real phone,
  word by word.

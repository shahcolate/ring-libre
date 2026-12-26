# Security

ring-libre handles health data, so security reports get priority.

## Reporting a problem

Please don't open a public issue for a vulnerability. Use GitHub's private reporting instead: the repository's **Security** tab, then **Report a vulnerability**. Include what you found, how to reproduce it, and what an attacker could get.

You'll get a reply within a few days. Fixes ship as soon as they're ready, and reporters are credited unless they'd rather not be.

## In scope

- Anything that lets an agent read data outside its grant, or read without being logged
- Ways to edit the access log without `ringlibre audit --verify` noticing
- `ringlibre serve` answering without the token, to an origin that isn't allowed, or over the network
- Weaknesses in encrypted exports
- The web app sending data anywhere other than the user's own Mac

## Out of scope

- Software already running as the same macOS user. It can read `~/.ring-libre` directly; grants aren't a sandbox against it.
- What a connected AI provider does with data the user chose to grant it.
- Bugs in open_oura's Bluetooth layer. Report those to [open_oura](https://github.com/Th0rgal/open_oura).

<p align="center">
  <img src="docs/banner.png" alt="ring-libre: your Oura Ring data on your own devices" width="100%">
</p>

<p align="center">
  <a href="https://github.com/shahcolate/ring-libre/actions/workflows/test.yml"><img src="https://github.com/shahcolate/ring-libre/actions/workflows/test.yml/badge.svg" alt="Tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-3D5A8C" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-3D5A8C" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/platform-macOS-3D5A8C" alt="macOS">
  <img src="https://img.shields.io/badge/MCP-built%20in-3D5A8C" alt="MCP built in">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#choose-your-ai">Choose your AI</a> ·
  <a href="#use-it-on-your-phone">Phone app</a> ·
  <a href="#privacy-and-security">Privacy</a> ·
  <a href="#how-it-compares">How it compares</a> ·
  <a href="#faq">FAQ</a>
</p>

---

ring-libre reads your Oura Ring 4 or Ring 5 over Bluetooth, stores the data on your Mac, and lets you decide which AI, if any, can see it. There's no account, no subscription and no cloud. It runs on [open_oura](https://github.com/Th0rgal/open_oura), the open reverse-engineered ring protocol, and adds what open_oura leaves out: per-agent permissions, a tamper-evident access log, signals against your own baseline, privacy tools and a phone app you host yourself.

<p align="center">
  <img src="docs/screens.png" alt="ring-libre phone app: Today, Nights, Signals, Your AI and Privacy screens" width="100%">
</p>

## Why this exists

The ring records your sleep, heart rate, HRV and skin temperature whether you pay or not. Without a membership, Oura's app shows three scores, and Gen3 and later rings can't use Oura's API at all ([Oura](https://support.ouraring.com/hc/en-us/articles/4415266939155-The-Oura-API)). Everything else waits behind a data request that can take days ([Mozilla](https://www.mozillafoundation.org/en/nothing-personal/oura-ring-privacy-review/)).

ring-libre takes the other route. The data comes straight off the ring onto hardware you own, and it stays there unless you choose to share it.

## Features

| | |
| --- | --- |
| **Local sync** | Pulls new data from the ring over Bluetooth on a schedule. Stored in SQLite on your Mac. |
| **Nightly summaries** | Time in bed, average and lowest heart rate, HRV, skin temperature against your usual, breathing rate. |
| **Signals** | Patterns across the last 7 nights against your own 4-week baseline. Described as patterns, never diagnoses. |
| **Choose your AI** | One command connects Claude Desktop, ChatGPT desktop, LM Studio, Cursor or Claude Code. Or ask a local model or your own API key. |
| **Per-agent permissions** | Each AI gets its own metrics, look-back window and end date. No grant means no access. |
| **Access log** | Every read, allowed or denied, in a hash-chained log. Editing an old entry breaks the chain. |
| **Privacy tools** | Privacy check, encrypted export, permanent delete by date range, revoke everything at once. |
| **Phone app** | A static web app you host yourself. Reads from your Mac through a private tunnel, or opens an export file. |
| **Accuracy check** | Lines its numbers up against your official Oura export so you know how far to trust them. |

## Quick start

About 15 minutes on a Mac with Bluetooth.

**1. Save your history.** Sync in the Oura app, then request your data export from Oura's Membership Hub. Keep the file.

**2. Install.**

```sh
git clone https://github.com/shahcolate/ring-libre
cd ring-libre && ./scripts/install.sh
```

The script installs Rust if needed, builds open_oura at a pinned commit, puts `ringlibre` in `~/.local/bin` and writes your config. Then give your terminal Bluetooth access in System Settings > Privacy & Security > Bluetooth.

**3. Pair your ring.** A one-time factory reset gives the ring a key only you hold.

> [!WARNING]
> A reset erases anything on the ring that hasn't synced yet, and the Oura app can't read the ring afterwards. If you set the ring up in the Oura app again, Oura installs its own key and ring-libre is locked out until the next reset. Sync in the Oura app first.

```sh
OURA=~/.ring-libre/open_oura/target/release/oura
$OURA scan
$OURA --key-file ~/.ring-libre/ring.key factory-reset --yes
$OURA --key-file ~/.ring-libre/ring.key --name "" pair
$OURA --key-file ~/.ring-libre/ring.key features --enable-hr --enable-spo2
```

Keep a private backup of `~/.ring-libre/ring.key`.

**4. Sync and look.**

```sh
ringlibre sync
ringlibre readout
ringlibre schedule --install    # sync in the background every 4 hours
```

The ring holds about three days of data, so let the background sync run.

> [!TIP]
> Want to keep your ring on the Oura app? `ringlibre probe` checks that your Mac can see the ring and reads its firmware version without a key, so nothing is reset or re-paired.

## Choose your AI

Your data, your choice. Each option gets its own permissions and end date, and every read lands in the access log.

| You want | Run | Where your data goes |
| --- | --- | --- |
| Claude Desktop | `ringlibre connect claude-desktop` | Claude Desktop, which sends what it reads to Anthropic |
| ChatGPT desktop | `ringlibre connect chatgpt` | Added through Codex, which shares its MCP setup with ChatGPT desktop |
| A local model in LM Studio | `ringlibre connect lm-studio` | Stays on your Mac. LM Studio asks before each read |
| A local model in Ollama | `ringlibre ask ollama "how did I sleep?"` | Stays on your Mac |
| Your own API key | `ringlibre ask anthropic "..."` or `ringlibre ask openai "..."` | Only the granted data, to the provider you named |
| Cursor or Claude Code | `ringlibre connect cursor` or `ringlibre connect claude-code` | That tool's model provider |
| No AI | Nothing to do | Nowhere |

`connect` backs up the app's config file, adds ring-libre, and grants sleep, heart rate, HRV and skin temperature over 30 days, ending in 90 days. Change that with `--metrics`, `--days` and `--expires`. `ringlibre disconnect <app>` removes both the config entry and the grant. For `ask`, grant the provider first (`ringlibre grant api-ollama --metrics sleep,hrv`). Keys are read from your shell and never stored.

<details>
<summary><b>MCP tools</b></summary>

| Tool | Returns | Needs any of |
| --- | --- | --- |
| `permissions` | What this client may read, how far back, until when | nothing |
| `nights` | Nightly summaries, newest last | sleep, heart_rate, hrv, temperature, breathing, spo2 |
| `activity` | Daily MET average, active minutes, daytime heart rate | activity, heart_rate |
| `morning_readout` | Last night against the owner's recent baseline | hrv, heart_rate |
| `signals` | Patterns this week against the 4-week baseline | hrv, heart_rate, temperature, breathing |
| `sync_status` | Last sync, firmware, event count, ring finish | device |

Fields outside the grant are removed before they leave the process, and `days` is capped at the grant's limit.

</details>

## Use it on your phone

The `web/` folder is a phone app you open in the browser and add to your Home Screen. It's static files: no server, no database, no analytics, no third-party requests. Host your own copy and you decide who runs it.

[![Deploy to Netlify](https://www.netlify.com/img/deploy/button.svg)](https://app.netlify.com/start/deploy?repository=https://github.com/shahcolate/ring-libre)

Or deploy from your clone with `npx netlify-cli deploy --prod --dir web`. Any static host works.

> [!TIP]
> **Private mode** skips public hosting entirely. Your Mac serves the app and your data together, and only devices signed in to your Tailscale account can reach it:
> ```sh
> ringlibre grant web --metrics sleep,heart_rate,hrv,temperature,breathing,activity,device --days 60 --expires 2027-06-30
> ringlibre serve --private
> tailscale serve --bg 8765
> ```
> Open the link it prints on your phone once, then add the page to your Home Screen. The token sits after the `#`, so it never reaches a server or a log, and the app clears it from the address bar. `ringlibre serve --private --new-token` signs out every device.

A hosted copy gets data one of three ways:

1. **Live from your Mac.**
   ```sh
   ringlibre grant web --metrics sleep,heart_rate,hrv,temperature,breathing,activity,device --days 60 --expires 2027-06-30
   ringlibre serve --allow-origin https://your-copy.netlify.app
   tailscale serve --bg 8765
   ```
   `serve` listens on localhost, answers only your app's address, needs the token it prints, and is read-only. Tailscale gives your Mac a private HTTPS address that only your own devices can reach.
2. **From an export file.** `ringlibre export ~/ring.rlx --encrypt`, then open it in the app. It's decrypted in the browser and never uploaded.
3. **Demo data**, to look around.

Nothing stays in the browser unless you turn on "Remember on this device".

## How it works

```mermaid
flowchart LR
    ring(("Oura Ring<br>4 or 5")) -- Bluetooth --> oo["open_oura<br>sync"]
    oo --> db[("SQLite<br>on your Mac")]
    db --> core["ring-libre<br>metrics and signals"]
    core --> gate{"Grant check<br>and access log"}
    gate --> mcp["MCP server"] --> apps["Claude Desktop, ChatGPT,<br>LM Studio, Cursor"]
    gate --> ask["ringlibre ask"] --> llm["Your API key<br>or a local model"]
    gate --> serve["ringlibre serve"] -- "Tailscale HTTPS" --> web["Your web app<br>on your phone"]
```

Every path out of your Mac goes through the same grant check and the same log. ring-libre never writes to open_oura's database except when you run `forget`.

## Privacy and security

**What ring-libre does:**

- Sends nothing on its own. No telemetry, crash reports or update checks.
- Keeps every file in `~/.ring-libre`, readable only by you.
- Denies any agent without a grant, trims responses to the grant's fields and window, and logs every request.
- Chains each log entry to the one before it with SHA-256, so `ringlibre audit --verify` catches edits.
- Encrypts exports with AES-256-GCM and a PBKDF2-SHA256 key (600,000 iterations) when you pass `--encrypt`.

**Commands:**

```sh
ringlibre doctor                         # FileVault, file permissions, synced folders, log, grant expiry
ringlibre export ~/ring.rlx --encrypt    # everything in one locked file
ringlibre forget 2026-12-20 2026-12-22   # dry run, then add --yes
ringlibre revoke --all                   # cut off every agent
ringlibre audit                          # who read what
```

**What it doesn't protect against:** software already running as your user can read your files and use any client name. An AI you connect sends what it reads to its own provider under that provider's terms. Grants are a policy for agents you set up, not a sandbox. To report a problem, see [SECURITY.md](SECURITY.md).

## How it compares

| | Oura app | ring-libre |
| --- | --- | --- |
| Cost | $5.99 a month or $69.99 a year in the US ([Oura](https://support.ouraring.com/hc/lv/articles/4409086524819-Oura-Membership)) | Free, MIT licensed |
| Where data lives | Uploaded to Oura ([Mozilla](https://www.mozillafoundation.org/en/nothing-personal/oura-ring-privacy-review/)) | Your own devices |
| Getting your raw data | Data request that can take days ([Mozilla](https://www.mozillafoundation.org/en/nothing-personal/oura-ring-privacy-review/)) | A SQLite file, any time |
| API | Needs an active membership on Gen3 and later ([Oura](https://support.ouraring.com/hc/en-us/articles/4415266939155-The-Oura-API)) | Built in |
| AI agents | API terms restrict AI processing ([Terra](https://tryterra.co/blog/oura-api-ai-apps-access-permissions-commercial-restrictions)) | Per-agent grants, every read logged |
| Setup | Pair in the app | One-time reset, then pair |
| Readiness and sleep scores, sleep stages | Yes | Not yet |
| Women's health features | Yes | No |

Oura is ahead on scores, sleep stages and women's health. If those matter most to you, keep the membership.

## Accuracy

The numbers are estimates from the ring's raw streams, not Oura's algorithms, and not medical measurements.

```sh
ringlibre compare ~/Downloads/oura-export.zip
```

This lines ring-libre up against your official export night by night: mean difference, bias and correlation. A high correlation with a steady bias means the trend is right even if the level is off.

<details>
<summary><b>How each number is made</b></summary>

- Nights run 18:00 to 12:00 local time and are named for the day you wake up. When the ring reports a bedtime period, samples outside it are dropped.
- Heart rate and HRV come from the ring's five-minute `hrv_event` pairs. Lowest heart rate is the lowest five-minute average.
- Skin temperature deviation compares the night's median with the median of up to 14 earlier nights, once there are 3.
- Activity counts each `activity_information` bin as a minute; MET 3 or higher counts as active.
- `spo2_r_median` is the raw optical ratio, not a percentage.
- Events after a ring reboot stay undated until the next sync sets the clock.
- Signals need 8 nights on record and compare the last 7 with up to 28 before them.

</details>

## FAQ

<details>
<summary><b>Can I keep using the Oura app?</b></summary>

Not on the same ring at the same time. Pairing ring-libre replaces Oura's key. You can run `ringlibre probe` against a ring that stays on the Oura app, or use a second ring.
</details>

<details>
<summary><b>Can I go back to the Oura app later, and keep my data?</b></summary>

Yes. Run `ringlibre handback --encrypt`. It does a final sync so nothing is left only on the ring, exports everything to one file, and prints the last two steps: factory reset the ring, then choose **Set up a new ring** in the Oura app, signed in to your usual account.

What happens to your data:

- **Nights from before you switched** are still in your Oura account.
- **Nights recorded with ring-libre** stay on your Mac and in the export. Oura can't import them, so they won't appear in the Oura app, but ring-libre can still show them and your AI can still read them.
- **Anything not yet synced** is erased by the reset, which is why `handback` syncs first and stops if the sync fails.

To switch back to ring-libre again, reset the ring and pair with the same key file so your history stays with the same device.
</details>

<details>
<summary><b>Does it work on iPhone?</b></summary>

Yes, through the web app, with your Mac doing the Bluetooth sync. A native iPhone app that syncs directly is on the roadmap.
</details>

<details>
<summary><b>Does it work with Ring 3, Linux or Windows?</b></summary>

Ring 4 and Ring 5 on macOS today. open_oura supports other platforms and older rings to varying degrees, and contributions to widen ring-libre's support are welcome.
</details>

<details>
<summary><b>Is this legal?</b></summary>

See [Legal](#legal). In short: it's interoperability software for a device you own, it uses nothing of Oura's, and it isn't legal advice.
</details>

<details>
<summary><b>Will a firmware update break it?</b></summary>

It can. The protocol is reverse-engineered, so a change on Oura's side can break sync or decoding until open_oura catches up. The accuracy check is how you'd notice quiet errors.
</details>

## CLI reference

| Command | What it does |
| --- | --- |
| `ringlibre sync` | Pull new data from the ring |
| `ringlibre probe` | Check the ring without a key or reset |
| `ringlibre nights`, `activity`, `readout`, `signals` | Read your data |
| `ringlibre connect <app>`, `disconnect <app>` | Wire an AI app in or out |
| `ringlibre ask <provider> "<question>"` | Ask with your own key or a local model |
| `ringlibre grant`, `revoke`, `grants` | Manage permissions |
| `ringlibre audit [--verify]` | Read or verify the access log |
| `ringlibre doctor`, `export`, `decrypt`, `forget` | Privacy tools |
| `ringlibre serve [--private]` | Read-only API for your web app, or the app and API together for your own devices only |
| `ringlibre compare <export>` | Accuracy against the Oura export |
| `ringlibre report [--accuracy <export>]` | Counts-only tester report |
| `ringlibre schedule [--install]` | Background sync on macOS |
| `ringlibre handback [--encrypt]` | Final sync and export before returning the ring to the Oura app |

## Roadmap

- [x] Local sync, nightly summaries, readout
- [x] Per-agent grants, MCP server, access log
- [x] Signals and signal history
- [x] Privacy tools and encrypted export
- [x] Choose your AI: connect, disconnect, ask
- [x] Self-hosted phone web app
- [ ] Native iPhone app with direct Bluetooth sync
- [ ] Sleep stages
- [ ] Linux and Windows hosts

## Contributing

Tester reports help most right now. After a few nights, run `ringlibre report` and paste the output into a [tester report issue](../../issues/new?template=tester-report.md). It holds counts only: no readings, dates, serial or MAC. Code contributions are welcome too; see [CONTRIBUTING.md](CONTRIBUTING.md).

## Acknowledgements

The Bluetooth protocol work is [open_oura](https://github.com/Th0rgal/open_oura) by Thomas Marchand. [Open Health](https://github.com/Th0rgal/open_health) builds an iOS app on the same core. The Cracked Oura projects and their Ring 5 forks showed the way first.

## Legal

This project builds on an independent, reverse-engineered implementation of a Bluetooth protocol so you can read your own device with software you choose. That's interoperability work, the kind 17 U.S.C. § 1201(f) and the DMCA Section 1201 exemptions address. ring-libre doesn't copy Oura's app or firmware, doesn't touch Oura's servers or API, and doesn't break Oura's pairing key. It factory-resets your ring and pairs a key you generate yourself. You own the ring. You own the readings on it.

This isn't legal advice, and the rules differ by country. Use ring-libre only with a ring you own.

ring-libre is not a medical device. Its numbers are estimates for personal use, not for diagnosing or treating anything.

ring-libre is an independent project. It isn't affiliated with, endorsed by or sponsored by Oura Health Oy. Oura and Oura Ring are trademarks of their owner.

## License

MIT. See [LICENSE](LICENSE).

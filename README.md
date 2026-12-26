# ring-libre

Your Oura Ring data, read over Bluetooth onto your own Mac, with no membership and no Oura cloud. AI agents can get to it only through a local MCP server that checks what you've allowed and logs every request.

The Bluetooth work isn't mine. [open_oura](https://github.com/Th0rgal/open_oura) reverse-engineered the protocol and does the sync, and it's been tested on a Ring 5. ring-libre is the layer on top of it:

- **Scoped agent access.** Each agent gets a grant: which metric categories, how many days back, and an expiry date. With no grant it sees nothing.
- **Tamper-evident audit log.** Every agent request, allowed or denied, goes into a hash-chained log. `ringlibre audit --verify` tells you if anyone edited it.
- **Nightly summaries and a morning readout.** HRV, lowest and average sleeping heart rate, skin temperature against your own baseline, and breathing rate. They're compared with your last two weeks, not with a made-up 0-100 score.
- **An accuracy check.** `ringlibre compare` lines these numbers up against your official Oura export so you can see how far off they are for you.

It doesn't recreate Oura's Readiness, Sleep or Activity scores, sleep stages, or workout detection. Nothing here is medical advice.

## Free your data in four steps

About 15 minutes on a Mac.

1. **Save your history.** Sync in the Oura app, then request your data export from Oura's Membership Hub. Keep the file: it's your history and your accuracy check later.
2. **Install ring-libre.** `git clone https://github.com/shahcolate/ring-libre && cd ring-libre && ./scripts/install.sh`
3. **Pair your ring.** A one-time reset gives the ring a key only you hold. Sync in the Oura app first, because the reset erases anything not yet synced. Steps are under "Getting your ring key" below.
4. **Choose your AI**, or none. See the next section.

## Choose your AI

Your data, your choice. Each AI gets its own grant (which metrics, how far back, until when), and every read goes into the access log.

| You want | Run | Where your data goes |
| --- | --- | --- |
| Claude Desktop | `ringlibre connect claude-desktop` | Claude Desktop, which sends what it reads to Anthropic |
| ChatGPT desktop | `ringlibre connect chatgpt` | Adds it through Codex, which shares MCP setup with ChatGPT desktop |
| A local model in LM Studio | `ringlibre connect lm-studio` | Stays on your Mac. LM Studio asks before each tool call |
| A local model in Ollama | `ringlibre grant api-ollama --metrics sleep,hrv` then `ringlibre ask ollama "how did I sleep this week?"` | Stays on your Mac |
| Your own API key | `export ANTHROPIC_API_KEY=...` then `ringlibre grant api-anthropic --metrics sleep,hrv` and `ringlibre ask anthropic "..."` | Only the granted data, sent to the provider you picked. Works the same with `openai` |
| Cursor or Claude Code | `ringlibre connect cursor` or `ringlibre connect claude-code` | That tool's model provider |

`connect` backs up the app's config file, adds ring-libre, and creates a grant for sleep, heart rate, HRV and skin temperature over 30 days that ends in 90 days. Change that with `--metrics`, `--days` and `--expires`. `ringlibre disconnect <app>` removes both. ring-libre never stores API keys; `ask` reads them from your shell.

## Use it on your iPhone (or any phone)

The `web/` folder is a phone app you open in the browser and add to your Home Screen. It's static files only: no server, no database, no analytics, and no requests to anyone but your own Mac. Host your own copy anywhere, so you decide who runs it.

[![Deploy to Netlify](https://www.netlify.com/img/deploy/button.svg)](https://app.netlify.com/start/deploy?repository=https://github.com/shahcolate/ring-libre)

Or from your clone: `npx netlify-cli deploy --prod --dir web`. Any static host works too (Cloudflare Pages, GitHub Pages, your own server).

Your copy gets its data one of three ways:

1. **Live from your Mac.** On the Mac that syncs your ring:
   ```sh
   ringlibre grant web --metrics sleep,heart_rate,hrv,temperature,breathing,activity,device --days 60 --expires 2027-06-30
   ringlibre serve --allow-origin https://your-copy.netlify.app
   tailscale serve --bg 8765
   ```
   `serve` listens on your Mac only, answers only your web app's address, needs the token it prints, and is read-only. Tailscale gives the Mac a private HTTPS address that only your own devices can reach. Paste that address and the token into the app once.
2. **From an export file.** `ringlibre export ~/ring.rlx --encrypt`, then open the file in the app. It's decrypted in the browser with your passphrase and never uploaded.
3. **Demo data**, to try it.

Nothing is kept in the browser unless you turn on "Remember on this device", and "Forget everything on this device" clears it. The ring still syncs through your Mac, so keep the Mac in Bluetooth range at least every couple of days.

## Signals

`ringlibre signals` (and the `signals` MCP tool) looks at the last 7 nights against your own 4-week baseline: HRV lower than usual, resting heart rate running high, skin temperature staying warm, breathing higher at night. They're patterns, not diagnoses, and they only use what the ring measures. Signals start once there are 8 nights on record.

## Status

v0.1. The metric, permission, audit and compare layers are tested on synthetic data in open_oura's database format. It has not yet run against a real Ring 5 sync. Expect the first real night to need fixes.

## Before you start: one or the other

On an iPhone there's no way to pull the ring's auth key out of the official Oura app. The only route is to factory reset the ring and pair it with open_oura. After that:

- The Oura app can't read the ring. If you set it up in the Oura app again, Oura installs its own key and locks this tool out until the next reset.
- A reset erases anything on the ring that hasn't synced yet.

So use your membership while you have it. Sync in the Oura app, then request your data export, and save it. That export is your history and your accuracy baseline.

## Paid for Oura and want to keep it?

You can still help without resetting anything:

```sh
ringlibre probe
```

It scans for the ring and reads its firmware version without a key. It doesn't install a key, sync history or reset the ring, and your Oura app pairing stays as it is. That's enough to confirm a firmware version is detected and the Bluetooth layer works on your Mac.

The full test needs a ring that isn't on the Oura app. A spare or used Ring 4 works, since Ring 4 and Ring 5 use the same protocol.

## Help test

If you've paired a ring with ring-libre, run this after a few nights and paste the output into a [tester report](../../issues/new?template=tester-report.md):

```sh
ringlibre report
ringlibre report --accuracy ~/Downloads/oura-export.zip   # optional
```

The report lists counts only: which event types your ring sent, how many decoded, and how many nights have each field. No readings, dates, serial number or MAC address.

## Install (Mac)

```sh
git clone https://github.com/shahcolate/ring-libre && cd ring-libre && ./scripts/install.sh
```

That installs Rust if needed, builds open_oura at a pinned commit, puts `ringlibre` in `~/.local/bin`, and writes `~/.ring-libre/config.json`. Then give your terminal Bluetooth access in System Settings > Privacy & Security > Bluetooth.

## Getting your ring key

Do this once, after you've saved your Oura export. Put the ring on its charger next to the Mac, with your phone's Bluetooth off so the Oura app doesn't grab it.

```sh
OURA=~/.ring-libre/open_oura/target/release/oura
$OURA scan                                                     # confirm it shows up
$OURA --key-file ~/.ring-libre/ring.key factory-reset --yes    # erases the ring
$OURA --key-file ~/.ring-libre/ring.key --name "" pair         # installs your own key
$OURA --key-file ~/.ring-libre/ring.key features --enable-hr --enable-spo2
```

Back up `ring.key` somewhere private. If you lose it you have to reset again.

## Daily use

```sh
ringlibre sync            # pull new data from the ring
ringlibre nights          # last 7 nights
ringlibre readout         # last night against your baseline
ringlibre activity        # daily MET and active minutes
ringlibre schedule --install && launchctl load ~/Library/LaunchAgents/ai.shahs.ringlibre.sync.plist
```

The ring holds only about three days of data, so let the scheduled sync run, or sync at least once a day.

## Privacy

ring-libre sends nothing over the network. There's no account, no analytics and no crash reporting. The ring talks to your Mac over Bluetooth through open_oura, and the MCP server talks only to the agent process that started it.

```sh
ringlibre doctor                          # privacy check, explained below
ringlibre export ~/ring.rlx --encrypt     # everything in one file, locked with a passphrase
ringlibre decrypt ~/ring.rlx ~/ring.json  # open it again
ringlibre forget 2026-12-20 2026-12-22    # dry run: says how much would be deleted
ringlibre forget 2026-12-20 2026-12-22 --yes
ringlibre revoke --all                    # cut off every agent at once
```

`doctor` checks that FileVault is on, that the ring-libre folder, database and key are readable only by you, that nothing sits inside iCloud Drive, Dropbox, Google Drive or OneDrive, that the access log hasn't been edited, and that every agent grant has an end date.

`export` writes nights, days, every raw event, your grants and the access log. With `--encrypt` the file is AES-256-GCM with a key derived from your passphrase by scrypt. `forget` deletes every reading in the range, in your local time, then compacts the database so the rows don't linger. It keeps the clock anchors, which hold no readings and are needed to date later events. Export, forget and revoke-all are written to the access log as your own actions.

Coming with the iPhone app: Face ID lock.

## How it compares with Oura's app

| | Oura app | ring-libre |
| --- | --- | --- |
| Cost | About $70 a year after the first month ([PhoneArena](https://www.phonearena.com/news/an-ai-assisted-app-just-broke-ouras-70year-paywall_id180733)) | Free, open source |
| Where data lives | Uploaded to Oura's cloud ([Mozilla](https://www.mozillafoundation.org/en/privacynotincluded/oura-ring/)) | Your own devices |
| Your raw data | Export request that can take several days ([Mozilla](https://www.mozillafoundation.org/en/nothing-personal/oura-ring-privacy-review/)) | Your own SQLite file, any time |
| API access | Needs an active membership on Gen3 and later ([Oura](https://support.ouraring.com/hc/en-us/articles/4415266939155)) | Built in, no fee |
| AI agents | Oura's API agreement restricts AI processing ([Terra](https://tryterra.co/blog/oura-api-ai-apps-access-permissions-commercial-restrictions)) | Per-agent grants, every read logged |
| Setup | Pair in the app | One-time factory reset, then pair |
| Readiness and sleep scores, sleep stages | Yes | Not yet |
| Women's health features | Yes | No |

## Letting an agent in

```sh
ringlibre grant claude --metrics sleep,hrv,heart_rate,temperature --days 30 --expires 2027-03-31
ringlibre grants
ringlibre revoke claude
```

Categories: `sleep`, `heart_rate`, `hrv`, `temperature`, `breathing`, `spo2`, `activity`, `device`.

Add the server to Claude Desktop (`~/Library/Application Support/Claude/claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "ring-libre": {
      "command": "/Users/YOU/.local/bin/ringlibre",
      "args": ["mcp", "--client", "claude"]
    }
  }
}
```

Tools: `permissions`, `nights`, `activity`, `morning_readout`, `signals`, `sync_status` (which also reports your ring's finish when it's a Ring 5). Fields outside the grant are removed before they leave the process, and `days` is capped at the grant's limit.

The `--client` name comes from your own config file, so it's a policy for agents you set up yourself. It doesn't protect you from malware that's already running as your user.

```sh
ringlibre audit           # recent requests
ringlibre audit --verify  # check the hash chain
```

## Why not the Oura API?

Members can use Oura's API, but it needs OAuth now, and Oura's API agreement limits feeding that data into AI models. ring-libre stays with data you pull from your own ring, plus your own export for the accuracy check.

## Checking accuracy

```sh
ringlibre compare ~/Downloads/oura-export.zip
ringlibre compare sleep.csv --map hrv_avg_ms=average_hrv
```

For each metric it shows how many nights overlap, the mean difference, the bias, and the correlation. A high correlation with a steady bias means the trend is right even if the absolute number is off. If the export's column names don't match, point at them with `--map`.

## How the numbers are made

- Nights run 18:00 to 12:00 local time and are named for the day you wake up. When the ring reports a bedtime period, samples outside it are dropped.
- HR and HRV come from the ring's five-minute `hrv_event` pairs. Lowest HR is the lowest five-minute average.
- Temperature deviation compares the night's median skin temperature with the median of up to 14 earlier nights. It needs at least 3.
- Activity treats each `activity_information` bin as one minute and counts MET 3 or higher as active.
- `spo2_r_median` is the raw optical ratio. It isn't converted to a percentage.
- Events from after a ring reboot are skipped until the next sync sets the clock.

## Development

```sh
pip install -e '.[test]' && pytest -q
```

Tests build databases in open_oura's schema. Never commit real ring data or keys. `.gitignore` blocks the usual file names.

## Credit and disclaimer

Built on [open_oura](https://github.com/Th0rgal/open_oura) (MIT) by Thomas Marchand. Not affiliated with Oura Health Oy. Use it only with your own ring.

MIT licensed.

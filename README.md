# ring-libre

Your Oura Ring data, read over Bluetooth onto your own Mac, with no membership and no Oura cloud. AI agents can get to it only through a local MCP server that checks what you've allowed and logs every request.

The Bluetooth work isn't mine. [open_oura](https://github.com/Th0rgal/open_oura) reverse-engineered the protocol and does the sync, and it's been tested on a Ring 5. ring-libre is the layer on top of it:

- **Scoped agent access.** Each agent gets a grant: which metric categories, how many days back, and an expiry date. With no grant it sees nothing.
- **Tamper-evident audit log.** Every agent request, allowed or denied, goes into a hash-chained log. `ringlibre audit --verify` tells you if anyone edited it.
- **Nightly summaries and a morning readout.** HRV, lowest and average sleeping heart rate, skin temperature against your own baseline, and breathing rate. They're compared with your last two weeks, not with a made-up 0-100 score.
- **An accuracy check.** `ringlibre compare` lines these numbers up against your official Oura export so you can see how far off they are for you.

It doesn't recreate Oura's Readiness, Sleep or Activity scores, sleep stages, or workout detection. Nothing here is medical advice.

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

Tools: `permissions`, `nights`, `activity`, `morning_readout`, `sync_status`. Fields outside the grant are removed before they leave the process, and `days` is capped at the grant's limit.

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

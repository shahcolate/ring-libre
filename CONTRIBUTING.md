# Contributing

Thanks for helping. The most useful thing right now is a tester report from a real ring; the second is a focused pull request.

## Tester reports

After a few nights of syncing, run `ringlibre report` and open a [tester report](../../issues/new?template=tester-report.md). The report holds counts only. Add `--accuracy <your Oura export>` if you're comfortable sharing how your numbers compare.

## Development

```sh
pip install -e '.[test]'
pytest -q
```

Tests build databases in open_oura's schema from synthetic data. To try the web app, serve `web/` with any static server and choose "Try it with demo data".

## Ground rules

- Never commit real ring data, keys, exports or access logs. `.gitignore` blocks the usual names; check anyway.
- Anything that leaves the Mac goes through the grant check in `ringlibre/access.py` and is logged.
- Signals and readouts describe patterns. They don't name conditions or give medical advice.
- Claims about Oura in docs need a source link.
- Keep the web app free of third-party requests: no CDNs, web fonts or analytics.

## Pull requests

Keep each one to a single change, with a test when it touches behavior. Describe what changed and how you checked it.

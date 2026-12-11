# Spirotech-MCP

Unofficial MCP server and command line client for **Spirotech i-connect**
(`i-connect.spirotech.com`), the portal a SpiroVent Superior vacuum degasser reports to. It lets
an AI agent, or a person at a terminal, answer "how is the degasser": state, error or warning,
system pressure, run time, work and fault history, alerts.

Read only. Nothing here sends a command to a device or changes the account.

## Why this exists

The portal's HTTPS certificate has been broken since April 2024: it expired then, and in
December 2026 the same expired certificate is still served. New ones have been issued every
year (they show in the certificate transparency logs) and never installed, so it seems no one
is planning to fix it. A browser stops at a warning page each time, and the only way past it is
to click through blindly.

So it is better to run this than to use the web page: the client accepts the one certificate
you have checked and named, by its fingerprint, and nothing else (see "The certificate" below).

Not affiliated with Spirotech. The portal has no published API; this talks to the same JSON
endpoints its own web page uses, as observed in December 2026 (`docs/protocol.md`).

Python 3.9+, standard library only.

## Install

```
git clone <this repository> && cd Spirotech-MCP
pip install .            # or run in place: python3 -m spirotech.client, python3 -m spirotech.server
mkdir -p ~/.config/spirotech-mcp
cp secrets.env.example ~/.config/spirotech-mcp/secrets.env && chmod 600 ~/.config/spirotech-mcp/secrets.env
```

Put the portal login in `secrets.env`. `settings.env` is optional (see `settings.env.example`).

## The certificate

The portal has served an expired certificate for long stretches. This client verifies the
certificate as usual and, when that fails, stops with an explanation instead of going on.

If you decide to use the portal anyway, run `spirotech cert`: it prints the SHA-256 fingerprint
of the certificate on offer without sending a login. Check that it is the portal's own (an
expired certificate that otherwise chains to a public CA, for instance with
`openssl verify -no_check_time`), then set `SPIROTECH_CERT_SHA256` to it. From then on a
connection that does not verify is accepted only if the server shows exactly that certificate,
and the check happens before anything is sent. Should the portal get a valid certificate again,
normal verification simply succeeds and the fingerprint is no longer used.

Plain `http://` is refused: the login would travel unprotected.

## Command line

```
spirotech devices            the devices of the login
spirotech status [device]    state, error/warning, pressure, totals, latest events
spirotech events [device]    work history: degassing, refill, pump test
spirotech faults [device]    fault history with the portal's codes (E19, W33)
spirotech values [device] [--match text]   every value of a live reading
spirotech stats [device]     degassing statistics
spirotech alerts             the portal's alerts and counters
spirotech whoami             who is logged in
spirotech cert               the certificate the portal shows
```

`device` is a serial number or a part of the name or address; with one device it can be left
out. Output is JSON.

## MCP server

```
claude mcp add spirotech -- spirotech-mcp
```

| Tool | Answers |
|---|---|
| `spirotech_whoami` | who is logged in, and how the certificate was accepted |
| `spirotech_devices` | devices with serial, name, type, address, online or not |
| `spirotech_status` | how one degasser is doing now |
| `spirotech_events` | work history, the page the device reports |
| `spirotech_faults` | fault history, the page the device reports |
| `spirotech_values` | every value of a reading by its code, labelled where known |
| `spirotech_statistics` | degassing statistics per week, month, year |
| `spirotech_alerts` | the portal's alerts and counters |

A reading is reused for 30 seconds (`SPIROTECH_CACHE`); `refresh=true` asks again.

## What it does not do

- **No commands.** The portal can change settings on the device; none of that is built.
- **One history page.** A device reports one page of its work and fault history (the newest, as
  a rule). Turning the page is a command to the device, so it is not done.
- **Many codes are unnamed.** A reading holds some 150 three-letter codes. The ones the portal's
  pages make plain carry a label; the rest are passed on as they are. The unit of the degassing
  statistics is not known either.
- **Alerts are passed through unshaped**: the account this was written against had none.
- Only the Superior degasser family has been seen. The portal also serves other device families.

## Tests

```
python3 -W error -m unittest discover -s tests -t .
```

The tests run against an imitation of the portal in `tests/stub_portal.py`; the site in
`tests/site_data.py` is invented.

## License

MIT

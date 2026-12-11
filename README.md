# Spirotech-MCP

Unofficial MCP server and command line client for **Spirotech i-connect**
(`i-connect.spirotech.com`), the portal a SpiroVent Superior vacuum degasser reports to. It lets
an AI agent, or a person at a terminal, answer "how is the degasser": state, error or warning,
system pressure, run time, work and fault history, alerts. Where you switch it on, it can also
change a setting or send a manual command, each after a preview and a yes.

Out of the box it only reads: changing a device is off until `SPIROTECH_WRITES=1` stands in the
settings file.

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
spirotech settings [device]  what can be changed, with value and range
spirotech set <setting> <value> [--device d]     change one setting
spirotech command <command> [--device d]         start_degassing, manual_stop, ...
spirotech log                what was sent from here
```

`events` and `faults` take `--page N`; any page but the first is a command to the device, so it
needs the switch below. `set` and `command` show the plan and send only after a
typed `yes` on a terminal.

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
| `spirotech_settings` | the settings that can be changed, with value, range and unit |
| `spirotech_set` | change one setting (preview, then the same call with the token) |
| `spirotech_command` | start degassing, manual stop, reset it, restart, power |
| `spirotech_mark_alerts_seen` | mark the portal's alerts as seen |
| `spirotech_write_log` | what was sent from here |

A reading is reused for 30 seconds (`SPIROTECH_CACHE`); `refresh=true` asks again.

## Changing a device

**Status: built and tested against the imitation portal, not proven on a real device.** The one
kind of command tried live in December 2026, turning the page of the fault history, was accepted
by the portal ("Command set") and never showed on the device, with or without the remote control
flag, over several of its reports. Whether that device takes any command from the portal is not
known. Until a change has been seen to arrive on your device, treat `verified: false` as the
likely outcome and check on the device itself.

Off by default. `SPIROTECH_WRITES=1` in `~/.config/spirotech-mcp/settings.env` switches it on;
the same variable in the environment does not, so a command line cannot switch it on in passing.

- **The model sees the token.** The yes of a person is enforced by your MCP client asking
  before it runs a changing tool, not by this server. Keep those tools out of any allow-list.
- **Two calls.** `spirotech_set` and `spirotech_command` first answer with a preview (the
  setting, its value now, the new one) and a `confirm_token`, and send nothing. The second call
  repeats the arguments with the token. The token is good once, for five minutes, for exactly
  that change; a newer preview retires it, and a setting that moved in between stops the send.
  The step in between is for a person to say yes. Keep these tools out of any allow-list.
- **Checked against the device's own page.** Ranges, steps and the scale of each value are the
  ones the portal's page uses for a Superior. A setting is offered only when the device reports
  a current value that fits them, so a device the table does not fit is refused, not guessed at.
  The three pressures must stay in order and inside the limits the device states.
- **Logged before it is sent.** One line per step in `~/.local/state/spirotech-mcp/writes.jsonl`:
  `sending`, then `accepted`, `refused` or `unknown`, then `seen` or `not_seen`. No line, no send.
- **Queued, not instant.** The portal answers "Command set" and the device fetches the command
  when it next reports. The tool watches for the new value; `verified: false` means "not seen
  yet", never "failed". Nothing is ever sent twice from here, and an answer that got lost is
  reported as unknown.
- **The remote control flag.** While it watches, the client holds the same flag (`setRCE`) the
  portal's own device page holds while it is open, and takes it down afterwards.

What can be set: the two daily degassing times, the weekdays and the five periods without
degassing, the three pressures, the refill alarms, system fluid, the common fault contact
(user menu), and the cycle timings of the installer menu (flush and vacuum phase, pump test,
pressure differences, refill times). `spirotech settings` lists them with their ranges.

The guards stop mistakes, not someone who runs code as you: whoever can edit your settings
file can switch changes on.

## What it does not do

- **Factory and identity settings**: factory reset, unit type, pressure sensor type, error
  detection, the warning and error timers, external pump, boiler interlock pressures, language,
  the clock, firmware upgrade. They exist in the portal and are left out on purpose or because
  their value format is not established.
- **The account**: sharing or giving away a device, adding one, messages, the profile.
- **Many codes are unnamed.** A reading holds some 150 three-letter codes. The ones the portal's
  pages make plain carry a label; the rest are passed on as they are. The unit of the degassing
  statistics is not known either, and their period cannot be turned from here.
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

# What the portal sends

Observed on `i-connect.spirotech.com` in December 2026 by reading what its own web page asks for.
No site data here; the examples are made up.

## Transport

- One Express application on HTTPS and, unhelpfully, the same on plain HTTP.
- The HTTPS certificate was expired at the time and came without its intermediate.

## Login

`POST /login` with JSON `{"username": ..., "password": ...}` answers `200 {"redirect": "/"}` and
sets the cookies `JSESSION` and `lang`. Every later request carries the cookies.

`GET /api/users/priviliges` (their spelling) answers `{"id", "roleid_fk", "email", "ownership_count"}`
and serves as the proof that the session is good. `GET /api/users/config` holds the contact
data of the account (`old_contact_data.company`).

A path the application does not know answers with its HTML page (status 404, or 200 without a
session), never with JSON.

## Devices

`GET /api/devices?page=1&page_size=50` answers
`{"results": [...], "count", "page", "items_per_page", "online", "offline", "all"}`. A row has
`id`, `serial`, `dtype` (S400), `device_type_name` (superior), `comment` (the name the owner gave
it), `address`, `firmware`, `connected`, `send_alarms`, `installer`, `enduser`.

**A device goes by its serial number in every path.** `GET /api/devices/<serial>` gives the row;
with the numeric `id`, or an unknown serial, the answer is `500 "Corrupted database"`.

## Live reading

`GET /api/devices/<serial>/live` answers one flat object, `{}` for an unknown device. Besides
`status` (online), `dtype`, `firmware` and `date` (epoch seconds, when the device last reported;
the device seen reported every 40 seconds) it
holds the device's values under three-letter codes with a `get` prefix, all as strings:

| Code | Meaning |
|---|---|
| `getWST` | state, as a key of the texts (`superior_states_dictionary_1_sup` = Standby) |
| `getMAW_full` | operating mode, as a key |
| `getALM`, `getALM_full` | current error number (0 = none) and its key |
| `getWRN`, `getWRN_full` | current warning number and its key |
| `getSPR` | system pressure, bar |
| `getMSP`, `getDSP`, `getREP` | max., desired and refill pressure, bar |
| `getTDT`, `getTRT`, `getRVO` | total degass time, total refill time, total refill volume |
| `getDT1_full`, `getDT2_full` | the two daily auto degass times (`22:00 - --:--`) |
| `getBK1_full` … `getBK5_full` | block times |
| `getDAT` | the device's clock, `HH:MM:SS DD.MM.YYYY` |
| `getWHP_py3`, `getWHP_page`, `getWHP_total_pages` | work history: `[{"date", "event", "id"}]`, newest first |
| `getEHP_py3`, `getEHP_page`, `getEHP_total_pages` | fault history: `[{"date", "error", "id", "isWarning"}]` |
| `getWDS`, `getMDS`, `getYDS` | statistics: 7 / 31 / 12 values, one unnamed number, then week+year / month+year / year |

The web page prints a fault as `E<id>` for an error and `W<id - 50>` for a warning.

Texts: the keys (`…_sup`) are translated by the page itself. The texts of the page's language
sit in the HTML of any page as `window.App = {"state": {"intl": {"locale", "messages": {locale: {key: text}}}}}`.

## Commands

`POST /api/devices/<serial>/set` with `{"deviceid": <serial>, "command", "value"}` answers
`200 {"info": "Command set"}`. That is the portal taking the command, not the device.

What the page sends, as read from its script:

- A setting: `set` + the three-letter code, the value as the page shows it. Scaled by 100:
  the pressures `MSP`, `DSP`, `REP`, and `LDP`, `UDP`, `MOP`, `MPD`, `FPS`, `BIL`, `BIH`.
  Scaled by 10: `MRT`, `S11`. (The page uses `parseInt(100 * x)`, which turns 2.3 into 229;
  this client rounds.)
- The daily degassing times are six codes each: `DE1` start enabled, `DH1` and `DM1` start hour
  and minute, `PE1`, `PH1`, `PM1` the same for the stop; `…2` for the second time. A block period
  is `BEn` enabled, `BDn`/`BMn` start day and month, `KDn`/`KMn` stop day and month. `DBW` is
  a bit per weekday, Monday = 1.
- Manual commands, each with the value 1: `setMDE` start degassing, `setMST` manual stop,
  `setMSR` reset the manual stop, `setMFC` critical system fill (types with refill), `setRST`
  restart, `setPWR` the power button.
- Pages: `setWHP` / `setEHP` with a page number, `setWDS` "week,year", `setMDS` "month,year",
  `setYDS` year.
- `setRCE` with the user's id every ten seconds while a device page is open, and `0` on leaving.
- `setGRS`, `setIDR`, `setFSR`: factory resets and removing a paired device. Never sent here.

**Observed on a real device:** `setEHP` 2 was answered "Command set" each time and the reading
kept showing page 1 over several reports, with `setRCE` held, without it, and with the commands
sent one at a time between reports. `setRCE` did not change how often the device reported
either. So far no command has been seen to take effect.

## Alerts

`GET /api/alerts?page=1&page_size=25` answers `{"results", "count", "page", "items_per_page"}`,
`GET /api/alerts/count` the unread and unseen counters. No alert row has been seen.

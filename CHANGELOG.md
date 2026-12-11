# Changelog

### 2026-12-11 (0.2.0)

- **Changing a device**, off unless `SPIROTECH_WRITES=1` stands in the settings file:
  `spirotech_settings` (what can be set, with value and range), `spirotech_set`,
  `spirotech_command` (start degassing, manual stop and its reset, restart, power),
  `spirotech_mark_alerts_seen`, `spirotech_write_log`; on the command line `settings`, `set`,
  `command`, `log`. A change is a preview and a `confirm_token` first, is checked against the
  ranges of the portal's own page, is logged before it is sent and is never sent twice.
- **History pages**: `page` on `spirotech_events` and `spirotech_faults` asks the device to turn
  to a page and turns it back afterwards.
- **Known issue**: no command has been seen to take effect on a real device. The page command,
  the only one tried, was accepted by the portal and ignored by the device. The write path is
  proven against the imitation portal only.
- `read_at_utc` is now `reported_at_utc`: the stamp is when the device last reported (every
  40 seconds on the device seen), not when the portal answered.

### 2026-12-11 (0.1.0)

- **First version, read only**: client and CLI (`spirotech`) and MCP server (`spirotech-mcp`) for the
  Spirotech i-connect portal. Eight tools: whoami, devices, status, events, faults, values,
  statistics, alerts.
- **Certificate pinning for a portal with an expired certificate**: normal verification first;
  when it fails, `SPIROTECH_CERT_SHA256` names the one certificate to accept, checked before
  anything is sent. `spirotech cert` prints the fingerprint on offer.
- **Why this exists** is now in the README: the portal's certificate has been broken since April 2024 with no sign of a fix.
- **Not built**: any command to a device, which includes turning the page of a history.

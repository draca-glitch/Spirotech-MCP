# Changelog

### 2026-12-11 (0.1.0)

- **First version, read only**: client and CLI (`spirotech`) and MCP server (`spirotech-mcp`) for the
  Spirotech i-connect portal. Eight tools: whoami, devices, status, events, faults, values,
  statistics, alerts.
- **Certificate pinning for a portal with an expired certificate**: normal verification first;
  when it fails, `SPIROTECH_CERT_SHA256` names the one certificate to accept, checked before
  anything is sent. `spirotech cert` prints the fingerprint on offer.
- **Why this exists** is now in the README: the portal's certificate has been broken since April 2024 with no sign of a fix.
- **Not built**: any command to a device, which includes turning the page of a history.

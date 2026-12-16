# Security

## Threat model

The system runs on a Raspberry Pi on a private network: a home router or the
phone's own hotspot. It is **not** meant to be exposed to the internet.

| Area | Protection |
|------|------------|
| State-changing API calls (start/stop, reference point, delete) | Control PIN in the `X-Control-Token` header, compared in constant time; wrong PINs are delayed |
| Read-only API (map, stats, export) | Open on the local network by design |
| Web server | Waitress (production WSGI server); the Flask debugger is never enabled |
| Browser | Strict Content-Security-Policy (`'self'` only; Leaflet is vendored, no CDN), `X-Frame-Options: DENY`, `nosniff`, no referrer |
| Input | All SQL is parameterised; query parameters are range-checked; user text is HTML-escaped in the UI; CSV export neutralises spreadsheet formulas |
| Services | systemd units run as the normal user with `NoNewPrivileges` and a read-only file system except `data/` |
| Secrets | Only in `.env` (git-ignored, mode 600). `.env.example` contains no secrets |
| Supply chain | CI runs Bandit, pip-audit and Gitleaks on every push; Dependabot keeps dependencies current |

Known limitation: traffic is plain HTTP, so the PIN is visible to anyone who can
sniff the same Wi-Fi network. Use a WPA2/WPA3-protected network (the hotspot) only.

## Location data

Measurements contain precise GPS positions. Real field data is never committed:
`data/`, `*.db`, `*.csv` and `*.geojson` are git-ignored. Only use generated mock
data in public examples.

## Third-party service

The collector asks Open-Meteo for the current weather about every 10 minutes. Only coordinates rounded to
2 decimals (about 1 km) are sent; the exact survey position never leaves the device. Set `RF_WEATHER=off`
in `.env` to disable it.

## Reporting a vulnerability

Please open a private security advisory on GitHub (Security → Advisories → Report a vulnerability)
instead of a public issue.

# Market Scan Lite

Free CRE property quick scan — enter an address, get a one-page market snapshot.

## Usage

```bash
# Basic scan (markdown output)
python3 market-scan-lite.py "400 S Tryon St, Charlotte NC"

# With HTML output
python3 market-scan-lite.py "2011 Broadbank Ct, Ridgeville SC" --html

# Custom output path
python3 market-scan-lite.py "123 Main St, Nashville TN" -o /tmp/scan.md

# With raw search data dump
python3 market-scan-lite.py "456 Commerce Blvd, Atlanta GA" --json-out
```

## What It Produces

1. **Property Snapshot** — type, size, zoning from public records
2. **Market Context** — vacancy, cap rates, supply/demand
3. **Comparable Activity** — 2-5 recent sales/listings
4. **Economic Drivers** — employers, development, growth
5. **Risk Signals** — flood, environmental, regulatory
6. **Quick Take** — worth a deeper look?
7. **CTA** — upgrade to full $750 brief

## Cost Per Scan

~$0.005 (5 Brave searches + 1 Gemini Flash call)

## Requirements

- Python 3.10+
- Brave Search API key
- Google AI API key

Keys loaded from `~/.openclaw/openclaw.json` automatically, or set `BRAVE_API_KEY` and `GOOGLE_API_KEY` env vars.

## Architecture

```
Address → Brave Search (5 categories) → Gemini 2.5 Flash (synthesis) → Markdown + HTML
```

## Part of EXP-012

See `02-experiments/EXP-012-market-scan-lite.md` for the full experiment spec.

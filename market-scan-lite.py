#!/usr/bin/env python3
"""
LeveeTech Market Scan Lite — Free CRE property quick scan.

Input: Property address
Output: One-page market snapshot (markdown)

This is the lead-gen version of our full $750 deal analysis.
Shows enough value to hook prospects, with a clear CTA for the full brief.

Usage:
    python3 market-scan-lite.py "2011 Broadbank Ct, Ridgeville SC"
    python3 market-scan-lite.py "123 Main St, Charlotte NC" --output report.md
    python3 market-scan-lite.py "123 Main St, Charlotte NC" --html

Requires:
    BRAVE_API_KEY env var (or reads from openclaw config)
    GOOGLE_API_KEY env var (or reads from openclaw config)
"""

import argparse
import json
import os
import re
import sys
import urllib.request
import urllib.parse
import urllib.error
from datetime import datetime
from pathlib import Path
from textwrap import dedent

# --- Config ---

OPENCLAW_CONFIG = Path.home() / ".openclaw" / "openclaw.json"
OUTPUT_DIR = Path(__file__).parent / "scans"
GEMINI_MODEL = "gemini-2.5-flash"  # Cheapest viable model for synthesis
GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models"

LANDING_URL = "https://levee-tech.github.io/leveetech/"
CONTACT_EMAIL = "henry@leveetech.com"  # Placeholder — update when real

CTA_BLOCK = f"""
---

## Want the Full Analysis?

This Market Scan Lite is a quick snapshot — our **full Investment Brief ($750)** includes:
- ✅ 20+ comparable properties with ownership analysis
- ✅ Detailed risk assessment with confidence-rated data points
- ✅ Investment memo with buy/pass recommendation
- ✅ Market intelligence report with trend projections
- ✅ 48-hour turnaround

**→ [Get a Full Brief]({LANDING_URL})**

*LeveeTech — AI-powered CRE deal analysis for independent investors.*
"""

DISCLAIMER = """
---
*This scan is for informational purposes only and does not constitute financial,
investment, or legal advice. Data sourced from public records and web search
results. Verify all information independently before making investment decisions.*
"""


def load_api_keys():
    """Load API keys from env vars or openclaw config."""
    brave_key = os.environ.get("BRAVE_API_KEY")
    google_key = os.environ.get("GOOGLE_API_KEY")

    if not (brave_key and google_key) and OPENCLAW_CONFIG.exists():
        try:
            with open(OPENCLAW_CONFIG) as f:
                config = json.load(f)
            if not brave_key:
                brave_key = config.get("tools", {}).get("web", {}).get("search", {}).get("apiKey")
            if not google_key:
                google_key = config.get("models", {}).get("providers", {}).get("google", {}).get("apiKey")
        except (json.JSONDecodeError, KeyError):
            pass

    if not brave_key:
        print("ERROR: No Brave API key found. Set BRAVE_API_KEY or configure openclaw.json", file=sys.stderr)
        sys.exit(1)
    if not google_key:
        print("ERROR: No Google API key found. Set GOOGLE_API_KEY or configure openclaw.json", file=sys.stderr)
        sys.exit(1)

    return brave_key, google_key


def brave_search(query: str, api_key: str, count: int = 5) -> list[dict]:
    """Run a Brave Search API query. Returns list of {title, url, snippet}."""
    params = urllib.parse.urlencode({"q": query, "count": count})
    url = f"https://api.search.brave.com/res/v1/web/search?{params}"
    req = urllib.request.Request(url, headers={
        "Accept": "application/json",
        "Accept-Encoding": "gzip",
        "X-Subscription-Token": api_key,
    })
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            import gzip
            if resp.headers.get("Content-Encoding") == "gzip":
                data = gzip.decompress(resp.read())
            else:
                data = resp.read()
            results = json.loads(data)
            web_results = results.get("web", {}).get("results", [])
            return [
                {"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("description", "")}
                for r in web_results
            ]
    except Exception as e:
        print(f"  ⚠ Search failed for '{query[:50]}...': {e}", file=sys.stderr)
        return []


def gemini_synthesize(prompt: str, api_key: str) -> str:
    """Call Gemini Flash to synthesize search results into a report section."""
    url = f"{GEMINI_ENDPOINT}/{GEMINI_MODEL}:generateContent?key={api_key}"
    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.3,
            "maxOutputTokens": 4096,
        }
    }).encode()
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            result = json.loads(resp.read())
            return result["candidates"][0]["content"]["parts"][0]["text"]
    except Exception as e:
        print(f"  ⚠ Gemini synthesis failed: {e}", file=sys.stderr)
        return "*[Synthesis unavailable — raw search data provided below]*"


def parse_address(address: str) -> dict:
    """Simple address parser — extracts city, state, street."""
    parts = [p.strip() for p in address.split(",")]
    result = {"full": address, "street": parts[0] if parts else address}
    if len(parts) >= 2:
        # Last part might be "State ZIP" or just "State"
        state_part = parts[-1].strip()
        state_tokens = state_part.split()
        result["state"] = state_tokens[0] if state_tokens else ""
        result["zip"] = state_tokens[1] if len(state_tokens) > 1 else ""
        result["city"] = parts[-2].strip() if len(parts) >= 3 else parts[-1].strip().split()[0]
    if len(parts) >= 3:
        result["city"] = parts[1].strip()
    return result


def run_searches(address: str, brave_key: str) -> dict:
    """Run all search queries for the property. Returns categorized results."""
    addr = parse_address(address)
    city = addr.get("city", "")
    state = addr.get("state", "")
    location = f"{city} {state}".strip()

    print(f"🔍 Scanning: {address}")
    searches = {}

    # 1. Property-specific search
    print("  → Property data...")
    searches["property"] = brave_search(
        f'"{addr["street"]}" {location} property records real estate',
        brave_key, count=8
    )

    # 2. Market overview
    print("  → Market conditions...")
    searches["market"] = brave_search(
        f"{location} commercial real estate market 2025 2026 trends vacancy rates",
        brave_key, count=8
    )

    # 3. Recent comparable sales
    print("  → Comparable sales...")
    searches["comps"] = brave_search(
        f"{location} commercial property sales recent cap rate",
        brave_key, count=8
    )

    # 4. Economic drivers
    print("  → Economic context...")
    searches["economic"] = brave_search(
        f"{location} major employers economic development new construction",
        brave_key, count=6
    )

    # 5. Risk factors
    print("  → Risk signals...")
    searches["risk"] = brave_search(
        f"{location} commercial real estate risks flood zone environmental zoning changes",
        brave_key, count=5
    )

    total = sum(len(v) for v in searches.values())
    print(f"  ✅ {total} search results collected across 5 categories")
    return searches


def format_search_context(searches: dict) -> str:
    """Format search results as context for LLM synthesis."""
    sections = []
    for category, results in searches.items():
        if results:
            lines = [f"\n### {category.upper()} SEARCH RESULTS"]
            for r in results:
                lines.append(f"- **{r['title']}** ({r['url']})")
                if r['snippet']:
                    lines.append(f"  {r['snippet']}")
            sections.append("\n".join(lines))
    return "\n\n".join(sections)


def generate_report(address: str, searches: dict, google_key: str) -> str:
    """Use Gemini to synthesize search results into a structured market scan."""
    addr = parse_address(address)
    context = format_search_context(searches)
    timestamp = datetime.now().strftime("%B %d, %Y at %I:%M %p")

    prompt = dedent(f"""\
    You are a commercial real estate analyst producing a Market Scan Lite report.
    This is a FREE quick-look report — concise, factual, useful. Not a full investment memo.

    PROPERTY: {address}

    Below are web search results about this property, market, comparables, economics, and risks.
    Synthesize them into a structured report. Follow these rules:

    1. ONLY use information from the search results below. Never fabricate data.
    2. If data isn't available, say "Not available from public sources" — don't guess.
    3. Be specific: use numbers, dates, names when the search results provide them.
    4. Keep the tone professional but accessible — this is for independent CRE investors.
    5. Keep it to ~600-800 words total. This is a quick scan, not a thesis.

    OUTPUT FORMAT (use these exact markdown headers):

    ## 📍 Property Snapshot
    What we know about this specific property from public records/listings.
    (Address, building type, size, zoning, last sale if known, assessed value if found)

    ## 📊 Market Context
    The submarket/MSA this property sits in.
    (Vacancy trends, absorption, cap rate ranges, supply pipeline, demand drivers)

    ## 🏢 Comparable Activity
    Recent sales or listings in the area that inform valuation.
    (2-5 relevant comps with prices/cap rates if available)

    ## 💼 Economic Drivers
    What's powering demand in this market.
    (Major employers, new development, infrastructure projects, population/job growth)

    ## ⚠️ Risk Signals
    Things an investor should investigate further.
    (Environmental, regulatory, market oversupply, tenant concentration, infrastructure dependencies)

    ## 🎯 Quick Take
    2-3 sentence summary: Is this market/property worth a deeper look? What would you investigate next?

    SEARCH CONTEXT:
    {context}
    """)

    print("🤖 Synthesizing report with Gemini Flash...")
    report_body = gemini_synthesize(prompt, google_key)
    print("  ✅ Report synthesized")

    # Assemble final document
    report = f"""# Market Scan Lite: {address}
*Generated {timestamp} by LeveeTech*
*Scan ID: MSL-{datetime.now().strftime('%Y%m%d-%H%M%S')}*

{report_body}

{CTA_BLOCK}

{DISCLAIMER}
"""
    return report


def generate_html(report_md: str, address: str) -> str:
    """Wrap markdown report in a clean HTML page."""
    # Simple markdown-to-HTML (headers, bold, italic, lists, links, hr)
    html_body = report_md
    # Headers
    html_body = re.sub(r'^######\s+(.+)$', r'<h6>\1</h6>', html_body, flags=re.MULTILINE)
    html_body = re.sub(r'^#####\s+(.+)$', r'<h5>\1</h5>', html_body, flags=re.MULTILINE)
    html_body = re.sub(r'^####\s+(.+)$', r'<h4>\1</h4>', html_body, flags=re.MULTILINE)
    html_body = re.sub(r'^###\s+(.+)$', r'<h3>\1</h3>', html_body, flags=re.MULTILINE)
    html_body = re.sub(r'^##\s+(.+)$', r'<h2>\1</h2>', html_body, flags=re.MULTILINE)
    html_body = re.sub(r'^#\s+(.+)$', r'<h1>\1</h1>', html_body, flags=re.MULTILINE)
    # Bold and italic
    html_body = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', html_body)
    html_body = re.sub(r'\*(.+?)\*', r'<em>\1</em>', html_body)
    # Links
    html_body = re.sub(r'\[(.+?)\]\((.+?)\)', r'<a href="\2">\1</a>', html_body)
    # List items
    html_body = re.sub(r'^- (.+)$', r'<li>\1</li>', html_body, flags=re.MULTILINE)
    html_body = re.sub(r'^✅ (.+)$', r'<li>✅ \1</li>', html_body, flags=re.MULTILINE)
    # Horizontal rules
    html_body = re.sub(r'^---$', r'<hr>', html_body, flags=re.MULTILINE)
    # Paragraphs (simple: double newline = paragraph break)
    html_body = re.sub(r'\n\n', r'</p><p>', html_body)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Market Scan Lite: {address} | LeveeTech</title>
    <style>
        :root {{
            --bg: #0f1117;
            --surface: #1a1d27;
            --border: #2a2d3a;
            --text: #e4e4e7;
            --text-muted: #8b8d97;
            --accent: #3b82f6;
            --accent-hover: #60a5fa;
            --green: #22c55e;
            --yellow: #eab308;
            --red: #ef4444;
        }}
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: var(--bg);
            color: var(--text);
            line-height: 1.7;
            padding: 2rem;
            max-width: 800px;
            margin: 0 auto;
        }}
        h1 {{
            font-size: 1.8rem;
            margin-bottom: 0.25rem;
            color: white;
        }}
        h2 {{
            font-size: 1.3rem;
            margin: 2rem 0 0.75rem;
            color: var(--accent);
            border-bottom: 1px solid var(--border);
            padding-bottom: 0.5rem;
        }}
        h3 {{ font-size: 1.1rem; margin: 1.5rem 0 0.5rem; }}
        p {{ margin: 0.75rem 0; }}
        li {{
            margin: 0.4rem 0 0.4rem 1.5rem;
            list-style: disc;
        }}
        hr {{
            border: none;
            border-top: 1px solid var(--border);
            margin: 2rem 0;
        }}
        a {{
            color: var(--accent);
            text-decoration: none;
        }}
        a:hover {{ color: var(--accent-hover); text-decoration: underline; }}
        em {{ color: var(--text-muted); font-style: italic; }}
        strong {{ color: white; }}
        .header-meta {{
            color: var(--text-muted);
            font-size: 0.85rem;
            margin-bottom: 2rem;
        }}
        .cta-box {{
            background: var(--surface);
            border: 1px solid var(--accent);
            border-radius: 8px;
            padding: 1.5rem;
            margin: 2rem 0;
        }}
        .cta-box h2 {{ border: none; margin-top: 0; }}
        .disclaimer {{
            font-size: 0.75rem;
            color: var(--text-muted);
            margin-top: 2rem;
            padding-top: 1rem;
            border-top: 1px solid var(--border);
        }}
        @media print {{
            body {{ background: white; color: #1a1a1a; }}
            h2 {{ color: #1a1a1a; }}
            a {{ color: #3b82f6; }}
        }}
    </style>
</head>
<body>
    {html_body}
</body>
</html>"""


def main():
    parser = argparse.ArgumentParser(description="LeveeTech Market Scan Lite — Free CRE property quick scan")
    parser.add_argument("address", help="Property address to scan")
    parser.add_argument("--output", "-o", help="Output file path (default: auto-generated)")
    parser.add_argument("--html", action="store_true", help="Also generate HTML version")
    parser.add_argument("--json-out", action="store_true", help="Also save raw search data as JSON")
    args = parser.parse_args()

    # Load keys
    brave_key, google_key = load_api_keys()

    # Run searches
    searches = run_searches(args.address, brave_key)

    # Generate report
    report = generate_report(args.address, searches, google_key)

    # Determine output path
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r'[^a-z0-9]+', '-', args.address.lower()).strip('-')[:60]
    date_prefix = datetime.now().strftime("%Y%m%d")
    base_name = f"{date_prefix}-{slug}"

    if args.output:
        out_path = Path(args.output)
    else:
        out_path = OUTPUT_DIR / f"{base_name}.md"

    # Write markdown
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report)
    print(f"\n📄 Report saved: {out_path}")

    # Write HTML if requested
    if args.html:
        html_path = out_path.with_suffix(".html")
        html_content = generate_html(report, args.address)
        html_path.write_text(html_content)
        print(f"🌐 HTML saved: {html_path}")

    # Write JSON data if requested
    if args.json_out:
        json_path = out_path.with_suffix(".json")
        json_path.write_text(json.dumps({
            "address": args.address,
            "parsed": parse_address(args.address),
            "searches": searches,
            "generated": datetime.now().isoformat(),
        }, indent=2))
        print(f"📊 Raw data: {json_path}")

    print(f"\n✅ Market Scan Lite complete for: {args.address}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

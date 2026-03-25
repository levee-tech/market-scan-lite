#!/usr/bin/env python3
"""
LeveeTech Market Scan Lite — Web Interface
Phase 2: Flask web wrapper around the CLI scan engine.

Run: python3 app.py
Visit: http://localhost:8090
"""

import json
import os
import re
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from textwrap import dedent

from flask import Flask, render_template_string, request, jsonify

# Import scan engine functions from CLI
sys.path.insert(0, str(Path(__file__).parent))
from importlib import import_module

# We'll re-use core functions but define them inline to keep this self-contained

OPENCLAW_CONFIG = Path.home() / ".openclaw" / "openclaw.json"
OUTPUT_DIR = Path(__file__).parent / "scans"
GEMINI_MODEL = "gemini-2.5-flash"
GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models"
LANDING_URL = "https://levee-tech.github.io/leveetech/"

app = Flask(__name__)

# In-memory scan job store (good enough for single-server)
jobs = {}


def load_api_keys():
    """Load API keys from env vars or openclaw config."""
    import urllib.request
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

    return brave_key, google_key


def brave_search(query, api_key, count=5):
    import urllib.request, urllib.parse, gzip
    params = urllib.parse.urlencode({"q": query, "count": count})
    url = f"https://api.search.brave.com/res/v1/web/search?{params}"
    req = urllib.request.Request(url, headers={
        "Accept": "application/json",
        "Accept-Encoding": "gzip",
        "X-Subscription-Token": api_key,
    })
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = gzip.decompress(resp.read()) if resp.headers.get("Content-Encoding") == "gzip" else resp.read()
            results = json.loads(data)
            return [
                {"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("description", "")}
                for r in results.get("web", {}).get("results", [])
            ]
    except Exception:
        return []


def gemini_synthesize(prompt, api_key):
    import urllib.request
    url = f"{GEMINI_ENDPOINT}/{GEMINI_MODEL}:generateContent?key={api_key}"
    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.3, "maxOutputTokens": 4096}
    }).encode()
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            result = json.loads(resp.read())
            return result["candidates"][0]["content"]["parts"][0]["text"]
    except Exception as e:
        return f"*Synthesis unavailable: {e}*"


def parse_address(address):
    parts = [p.strip() for p in address.split(",")]
    result = {"full": address, "street": parts[0] if parts else address}
    if len(parts) >= 2:
        state_part = parts[-1].strip()
        state_tokens = state_part.split()
        result["state"] = state_tokens[0] if state_tokens else ""
        result["zip"] = state_tokens[1] if len(state_tokens) > 1 else ""
        result["city"] = parts[-2].strip() if len(parts) >= 3 else parts[-1].strip().split()[0]
    if len(parts) >= 3:
        result["city"] = parts[1].strip()
    return result


def run_scan(job_id, address):
    """Background scan worker."""
    jobs[job_id]["status"] = "searching"
    jobs[job_id]["progress"] = "Loading API keys..."

    brave_key, google_key = load_api_keys()
    if not brave_key or not google_key:
        jobs[job_id]["status"] = "error"
        jobs[job_id]["error"] = "API keys not configured"
        return

    addr = parse_address(address)
    city = addr.get("city", "")
    state = addr.get("state", "")
    location = f"{city} {state}".strip()

    searches = {}
    search_queries = [
        ("property", f'"{addr["street"]}" {location} property records real estate', 8),
        ("market", f"{location} commercial real estate market 2025 2026 trends vacancy rates", 8),
        ("comps", f"{location} commercial property sales recent cap rate", 8),
        ("economic", f"{location} major employers economic development new construction", 6),
        ("risk", f"{location} commercial real estate risks flood zone environmental zoning", 5),
    ]

    for i, (cat, query, count) in enumerate(search_queries):
        labels = {"property": "Property data", "market": "Market conditions",
                  "comps": "Comparable sales", "economic": "Economic context", "risk": "Risk signals"}
        jobs[job_id]["progress"] = f"Searching: {labels.get(cat, cat)}... ({i+1}/5)"
        searches[cat] = brave_search(query, brave_key, count)

    total = sum(len(v) for v in searches.values())
    jobs[job_id]["progress"] = f"Collected {total} results. Synthesizing with AI..."
    jobs[job_id]["status"] = "synthesizing"

    # Format context
    sections = []
    for category, results in searches.items():
        if results:
            lines = [f"\n### {category.upper()} SEARCH RESULTS"]
            for r in results:
                lines.append(f"- **{r['title']}** ({r['url']})")
                if r['snippet']:
                    lines.append(f"  {r['snippet']}")
            sections.append("\n".join(lines))
    context = "\n\n".join(sections)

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
    4. Keep the tone professional but accessible — for independent CRE investors.
    5. Keep it to ~600-800 words total.

    OUTPUT FORMAT (use these exact markdown headers):

    ## 📍 Property Snapshot
    What we know about this specific property from public records/listings.

    ## 📊 Market Context
    The submarket/MSA this property sits in.

    ## 🏢 Comparable Activity
    Recent sales or listings in the area that inform valuation.

    ## 💼 Economic Drivers
    What's powering demand in this market.

    ## ⚠️ Risk Signals
    Things an investor should investigate further.

    ## 🎯 Quick Take
    2-3 sentence summary: worth a deeper look?

    SEARCH CONTEXT:
    {context}
    """)

    report_body = gemini_synthesize(prompt, google_key)

    # Build scan ID
    scan_id = f"MSL-{datetime.now().strftime('%Y%m%d-%H%M%S')}"

    jobs[job_id]["status"] = "complete"
    jobs[job_id]["progress"] = "Done"
    jobs[job_id]["report_md"] = report_body
    jobs[job_id]["scan_id"] = scan_id
    jobs[job_id]["timestamp"] = timestamp
    jobs[job_id]["search_count"] = total
    jobs[job_id]["completed_at"] = datetime.now().isoformat()

    # Save to disk
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r'[^a-z0-9]+', '-', address.lower()).strip('-')[:60]
    date_prefix = datetime.now().strftime("%Y%m%d")
    out_path = OUTPUT_DIR / f"{date_prefix}-{slug}.md"
    full_report = f"# Market Scan Lite: {address}\n*Generated {timestamp} by LeveeTech*\n*{scan_id}*\n\n{report_body}"
    out_path.write_text(full_report)


# --- HTML Template ---

INDEX_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Market Scan Lite — LeveeTech</title>
    <style>
        :root {
            --bg: #0a0b0f;
            --surface: #13151c;
            --surface-2: #1a1d27;
            --border: #252836;
            --text: #e4e4e7;
            --text-muted: #71737e;
            --accent: #3b82f6;
            --accent-glow: rgba(59,130,246,0.15);
            --green: #22c55e;
            --yellow: #eab308;
            --red: #ef4444;
        }
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Inter, Roboto, sans-serif;
            background: var(--bg);
            color: var(--text);
            min-height: 100vh;
            display: flex;
            flex-direction: column;
            align-items: center;
        }

        /* Hero Section */
        .hero {
            text-align: center;
            padding: 4rem 1.5rem 2rem;
            max-width: 700px;
        }
        .hero-badge {
            display: inline-block;
            background: var(--accent-glow);
            color: var(--accent);
            border: 1px solid rgba(59,130,246,0.3);
            border-radius: 999px;
            padding: 0.3rem 1rem;
            font-size: 0.8rem;
            font-weight: 500;
            letter-spacing: 0.05em;
            margin-bottom: 1.5rem;
        }
        .hero h1 {
            font-size: 2.5rem;
            font-weight: 700;
            line-height: 1.2;
            margin-bottom: 1rem;
            background: linear-gradient(135deg, #fff 0%, #94a3b8 100%);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }
        .hero p {
            color: var(--text-muted);
            font-size: 1.1rem;
            line-height: 1.6;
            max-width: 550px;
            margin: 0 auto;
        }

        /* Search Form */
        .search-container {
            width: 100%;
            max-width: 640px;
            padding: 0 1.5rem;
            margin-top: 2rem;
        }
        .search-box {
            display: flex;
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 12px;
            overflow: hidden;
            transition: border-color 0.2s, box-shadow 0.2s;
        }
        .search-box:focus-within {
            border-color: var(--accent);
            box-shadow: 0 0 0 3px var(--accent-glow);
        }
        .search-box input {
            flex: 1;
            background: transparent;
            border: none;
            color: var(--text);
            font-size: 1.05rem;
            padding: 1rem 1.25rem;
            outline: none;
        }
        .search-box input::placeholder { color: var(--text-muted); }
        .search-box button {
            background: var(--accent);
            color: white;
            border: none;
            padding: 1rem 1.75rem;
            font-size: 1rem;
            font-weight: 600;
            cursor: pointer;
            transition: background 0.2s;
            white-space: nowrap;
        }
        .search-box button:hover { background: #2563eb; }
        .search-box button:disabled {
            background: var(--border);
            cursor: not-allowed;
        }
        .search-hint {
            text-align: center;
            color: var(--text-muted);
            font-size: 0.8rem;
            margin-top: 0.75rem;
        }

        /* Progress */
        .progress-container {
            width: 100%;
            max-width: 640px;
            padding: 0 1.5rem;
            margin-top: 2rem;
            display: none;
        }
        .progress-box {
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 12px;
            padding: 1.5rem;
        }
        .progress-bar-track {
            background: var(--surface-2);
            border-radius: 6px;
            height: 6px;
            margin-bottom: 1rem;
            overflow: hidden;
        }
        .progress-bar-fill {
            height: 100%;
            background: var(--accent);
            border-radius: 6px;
            width: 0%;
            transition: width 0.5s ease;
        }
        .progress-text {
            color: var(--text-muted);
            font-size: 0.9rem;
            display: flex;
            align-items: center;
            gap: 0.5rem;
        }
        .spinner {
            width: 16px; height: 16px;
            border: 2px solid var(--border);
            border-top-color: var(--accent);
            border-radius: 50%;
            animation: spin 0.8s linear infinite;
        }
        @keyframes spin { to { transform: rotate(360deg); } }

        /* Results */
        .result-container {
            width: 100%;
            max-width: 800px;
            padding: 0 1.5rem 4rem;
            margin-top: 2rem;
            display: none;
        }
        .result-card {
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 12px;
            padding: 2rem;
        }
        .result-card h1 {
            font-size: 1.6rem;
            background: none;
            -webkit-text-fill-color: white;
            margin-bottom: 0.25rem;
        }
        .result-meta {
            color: var(--text-muted);
            font-size: 0.8rem;
            margin-bottom: 1.5rem;
            padding-bottom: 1rem;
            border-bottom: 1px solid var(--border);
        }
        .result-card h2 {
            font-size: 1.15rem;
            color: var(--accent);
            margin: 1.75rem 0 0.75rem;
            padding-bottom: 0.4rem;
            border-bottom: 1px solid var(--border);
        }
        .result-card h3 {
            font-size: 1rem;
            margin: 1rem 0 0.5rem;
            color: #cbd5e1;
        }
        .result-card p { margin: 0.6rem 0; line-height: 1.7; }
        .result-card ul { margin: 0.5rem 0 0.5rem 1.25rem; }
        .result-card li { margin: 0.3rem 0; line-height: 1.6; }
        .result-card strong { color: white; }
        .result-card em { color: var(--text-muted); }
        .result-card a { color: var(--accent); text-decoration: none; }
        .result-card a:hover { text-decoration: underline; }
        .result-card hr {
            border: none;
            border-top: 1px solid var(--border);
            margin: 1.5rem 0;
        }

        /* CTA */
        .cta-box {
            background: linear-gradient(135deg, rgba(59,130,246,0.08), rgba(59,130,246,0.02));
            border: 1px solid rgba(59,130,246,0.25);
            border-radius: 10px;
            padding: 1.5rem;
            margin-top: 2rem;
        }
        .cta-box h3 {
            color: var(--accent) !important;
            font-size: 1.1rem;
            margin-bottom: 0.75rem !important;
        }
        .cta-box ul { margin-top: 0.5rem; }
        .cta-btn {
            display: inline-block;
            background: var(--accent);
            color: white;
            padding: 0.75rem 1.5rem;
            border-radius: 8px;
            font-weight: 600;
            text-decoration: none;
            margin-top: 1rem;
            transition: background 0.2s;
        }
        .cta-btn:hover { background: #2563eb; text-decoration: none !important; }

        /* Footer */
        .disclaimer {
            color: var(--text-muted);
            font-size: 0.7rem;
            margin-top: 1.5rem;
            padding-top: 1rem;
            border-top: 1px solid var(--border);
            line-height: 1.5;
        }

        .scan-again {
            text-align: center;
            margin-top: 1.5rem;
        }
        .scan-again button {
            background: transparent;
            color: var(--accent);
            border: 1px solid var(--accent);
            padding: 0.6rem 1.25rem;
            border-radius: 8px;
            font-size: 0.9rem;
            cursor: pointer;
            transition: all 0.2s;
        }
        .scan-again button:hover {
            background: var(--accent-glow);
        }

        /* Features */
        .features {
            display: grid;
            grid-template-columns: repeat(3, 1fr);
            gap: 1rem;
            max-width: 700px;
            padding: 2rem 1.5rem;
            margin-top: 1rem;
        }
        .feature {
            text-align: center;
            padding: 1rem;
        }
        .feature-icon {
            font-size: 1.5rem;
            margin-bottom: 0.5rem;
        }
        .feature-title {
            font-size: 0.85rem;
            font-weight: 600;
            margin-bottom: 0.25rem;
        }
        .feature-desc {
            font-size: 0.75rem;
            color: var(--text-muted);
        }

        @media (max-width: 600px) {
            .hero h1 { font-size: 1.8rem; }
            .features { grid-template-columns: 1fr; }
            .search-box { flex-direction: column; }
            .search-box button { padding: 0.75rem; }
        }
    </style>
</head>
<body>
    <div class="hero">
        <span class="hero-badge">FREE TOOL • ~30 SECONDS</span>
        <h1>Instant Property<br>Market Scan</h1>
        <p>Enter any commercial property address. Get a one-page market snapshot with comps, economic drivers, and risk signals — powered by AI.</p>
    </div>

    <div class="search-container" id="searchSection">
        <div class="search-box">
            <input type="text" id="addressInput" placeholder="123 Main St, Charlotte NC"
                   autocomplete="off" autofocus>
            <button id="scanBtn" onclick="startScan()">Scan</button>
        </div>
        <p class="search-hint">Works best with commercial properties. Include city and state.</p>
    </div>

    <div class="features" id="featuresSection">
        <div class="feature">
            <div class="feature-icon">📍</div>
            <div class="feature-title">Property Data</div>
            <div class="feature-desc">Public records, zoning, assessed value</div>
        </div>
        <div class="feature">
            <div class="feature-icon">📊</div>
            <div class="feature-title">Market Context</div>
            <div class="feature-desc">Vacancy, cap rates, supply trends</div>
        </div>
        <div class="feature">
            <div class="feature-icon">🏢</div>
            <div class="feature-title">Comps</div>
            <div class="feature-desc">Recent sales and listings nearby</div>
        </div>
        <div class="feature">
            <div class="feature-icon">💼</div>
            <div class="feature-title">Economic Drivers</div>
            <div class="feature-desc">Employers, development, growth</div>
        </div>
        <div class="feature">
            <div class="feature-icon">⚠️</div>
            <div class="feature-title">Risk Signals</div>
            <div class="feature-desc">Flood, environmental, regulatory</div>
        </div>
        <div class="feature">
            <div class="feature-icon">🎯</div>
            <div class="feature-title">Quick Take</div>
            <div class="feature-desc">Worth a deeper look?</div>
        </div>
    </div>

    <div class="progress-container" id="progressSection">
        <div class="progress-box">
            <div class="progress-bar-track">
                <div class="progress-bar-fill" id="progressBar"></div>
            </div>
            <div class="progress-text">
                <div class="spinner"></div>
                <span id="progressText">Starting scan...</span>
            </div>
        </div>
    </div>

    <div class="result-container" id="resultSection">
        <div class="result-card" id="resultCard"></div>
        <div class="scan-again">
            <button onclick="resetScan()">← Scan Another Property</button>
        </div>
    </div>

    <script>
    const POLL_INTERVAL = 1500;
    let pollTimer = null;

    function startScan() {
        const address = document.getElementById('addressInput').value.trim();
        if (!address) return;

        const btn = document.getElementById('scanBtn');
        btn.disabled = true;
        btn.textContent = 'Scanning...';

        document.getElementById('featuresSection').style.display = 'none';
        document.getElementById('progressSection').style.display = 'block';
        document.getElementById('resultSection').style.display = 'none';

        fetch('/api/scan', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({address})
        })
        .then(r => r.json())
        .then(data => {
            if (data.job_id) {
                pollStatus(data.job_id);
            } else {
                showError(data.error || 'Failed to start scan');
            }
        })
        .catch(err => showError(err.message));
    }

    function pollStatus(jobId) {
        clearInterval(pollTimer);
        pollTimer = setInterval(() => {
            fetch(`/api/scan/${jobId}`)
            .then(r => r.json())
            .then(data => {
                updateProgress(data);
                if (data.status === 'complete') {
                    clearInterval(pollTimer);
                    showResult(data);
                } else if (data.status === 'error') {
                    clearInterval(pollTimer);
                    showError(data.error);
                }
            })
            .catch(() => {});
        }, POLL_INTERVAL);
    }

    function updateProgress(data) {
        const bar = document.getElementById('progressBar');
        const text = document.getElementById('progressText');
        text.textContent = data.progress || 'Working...';

        const widths = {
            'searching': '30',
            'synthesizing': '75',
            'complete': '100'
        };
        bar.style.width = (widths[data.status] || '15') + '%';
    }

    function showResult(data) {
        document.getElementById('progressSection').style.display = 'none';
        document.getElementById('resultSection').style.display = 'block';

        const address = document.getElementById('addressInput').value.trim();
        const card = document.getElementById('resultCard');

        // Convert markdown to HTML (basic)
        let html = data.report_md || '';
        html = html.replace(/^#### (.+)$/gm, '<h4>$1</h4>');
        html = html.replace(/^### (.+)$/gm, '<h3>$1</h3>');
        html = html.replace(/^## (.+)$/gm, '<h2>$1</h2>');
        html = html.replace(/^# (.+)$/gm, '<h1>$1</h1>');
        html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
        html = html.replace(/(?<!\*)\*([^*]+?)\*(?!\*)/g, '<em>$1</em>');
        html = html.replace(/\[(.+?)\]\((.+?)\)/g, '<a href="$2" target="_blank">$1</a>');
        html = html.replace(/^[-•] (.+)$/gm, '<li>$1</li>');
        html = html.replace(/^---$/gm, '<hr>');
        // Wrap consecutive <li> in <ul>
        html = html.replace(/((?:<li>.*<\/li>\n?)+)/g, '<ul>$1</ul>');
        // Wrap remaining text blocks in <p>
        html = html.replace(/\n\n/g, '</p><p>');

        card.innerHTML = `
            <h1>Market Scan Lite: ${escapeHtml(address)}</h1>
            <div class="result-meta">
                Generated ${data.timestamp || 'just now'} by LeveeTech &bull;
                ${data.scan_id || ''} &bull;
                ${data.search_count || 0} data points analyzed
            </div>
            ${html}
            <div class="cta-box">
                <h3>Want the Full Analysis?</h3>
                <p>This scan is a quick snapshot. Our <strong>full Investment Brief</strong> includes:</p>
                <ul>
                    <li>20+ comparable properties with ownership analysis</li>
                    <li>Detailed risk assessment with confidence-rated data points</li>
                    <li>Investment memo with buy/pass recommendation</li>
                    <li>Market intelligence report with trend projections</li>
                    <li>48-hour turnaround</li>
                </ul>
                <a href="${LANDING_URL}" target="_blank" class="cta-btn">Get a Full Brief →</a>
            </div>
            <div class="disclaimer">
                This scan is for informational purposes only and does not constitute financial,
                investment, or legal advice. Data sourced from public records and web search
                results. Verify all information independently before making investment decisions.
            </div>
        `;
    }

    function showError(msg) {
        document.getElementById('progressSection').style.display = 'none';
        document.getElementById('resultSection').style.display = 'block';
        document.getElementById('resultCard').innerHTML = `
            <h2 style="color: var(--red);">Scan Failed</h2>
            <p>${escapeHtml(msg)}</p>
        `;
        resetBtn();
    }

    function resetScan() {
        document.getElementById('addressInput').value = '';
        document.getElementById('searchSection').style.display = '';
        document.getElementById('featuresSection').style.display = '';
        document.getElementById('progressSection').style.display = 'none';
        document.getElementById('resultSection').style.display = 'none';
        resetBtn();
        document.getElementById('addressInput').focus();
    }

    function resetBtn() {
        const btn = document.getElementById('scanBtn');
        btn.disabled = false;
        btn.textContent = 'Scan';
    }

    function escapeHtml(str) {
        const div = document.createElement('div');
        div.textContent = str;
        return div.innerHTML;
    }

    // Allow Enter key to trigger scan
    document.getElementById('addressInput').addEventListener('keydown', e => {
        if (e.key === 'Enter') startScan();
    });
    </script>
</body>
</html>"""


@app.route("/")
def index():
    return render_template_string(INDEX_HTML)


@app.route("/api/scan", methods=["POST"])
def start_scan():
    data = request.get_json()
    address = data.get("address", "").strip()
    if not address:
        return jsonify({"error": "Address is required"}), 400
    if len(address) > 200:
        return jsonify({"error": "Address too long"}), 400

    job_id = str(uuid.uuid4())[:8]
    jobs[job_id] = {
        "status": "queued",
        "progress": "Starting scan...",
        "address": address,
        "created_at": datetime.now().isoformat(),
    }

    thread = threading.Thread(target=run_scan, args=(job_id, address), daemon=True)
    thread.start()

    return jsonify({"job_id": job_id, "status": "queued"})


@app.route("/api/scan/<job_id>")
def scan_status(job_id):
    job = jobs.get(job_id)
    if not job:
        return jsonify({"error": "Job not found"}), 404
    return jsonify(job)


@app.route("/health")
def health():
    brave_key, google_key = load_api_keys()
    return jsonify({
        "status": "ok",
        "brave_api": bool(brave_key),
        "google_api": bool(google_key),
        "jobs_active": sum(1 for j in jobs.values() if j["status"] in ("queued", "searching", "synthesizing")),
        "jobs_total": len(jobs),
    })


if __name__ == "__main__":
    print("🌐 Market Scan Lite — Web Interface")
    print("   http://localhost:8090")
    print("   Press Ctrl+C to stop\n")
    app.run(host="0.0.0.0", port=8090, debug=False)

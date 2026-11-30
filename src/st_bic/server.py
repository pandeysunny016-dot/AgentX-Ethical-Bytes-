"""Localhost HTTP + Server-Sent Events (SSE) live dashboard for ST-BIC (FR-17).

Per PRD Section 5.3 & FR-17:
The UI consumes events directly from `STBICStreamEngine` and contains zero duplicate
parsing, ranking, or commitment business logic.
"""
from __future__ import annotations

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import time
import urllib.parse

from st_bic.evaluator_adapter import (
    evaluate_requests,
    load_dev_requests,
    resolve_starter_files,
)
from st_bic.stream import STBICStreamEngine
from st_bic.constraints import StreamEvent

DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>ST-BIC — Anticipatory Commerce Live Engine</title>
  <style>
    :root {
      --bg: #0b0f19;
      --panel: #111827;
      --panel-2: #1f2937;
      --border: #374151;
      --text: #f3f4f6;
      --muted: #9ca3af;
      --accent: #38bdf8;
      --commit: #10b981;
      --prefetch: #f59e0b;
      --wait: #6366f1;
      --danger: #ef4444;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, monospace;
      background: var(--bg);
      color: var(--text);
      line-height: 1.45;
    }
    header {
      padding: 18px 28px;
      border-bottom: 1px solid var(--border);
      background: linear-gradient(90deg, #0f172a, #1e1b4b);
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 12px;
    }
    .title-block h1 {
      margin: 0;
      font-size: 1.25rem;
      letter-spacing: 0.4px;
      color: #fff;
    }
    .title-block p {
      margin: 4px 0 0;
      font-size: 0.82rem;
      color: var(--muted);
    }
    .badge {
      padding: 5px 11px;
      border-radius: 999px;
      font-size: 0.75rem;
      font-weight: 700;
      text-transform: uppercase;
      background: rgba(245, 158, 11, 0.16);
      color: #fbbf24;
      border: 1px solid rgba(245, 158, 11, 0.4);
    }
    main {
      max-width: 1400px;
      margin: 0 auto;
      padding: 20px 24px 40px;
      display: grid;
      grid-template-columns: 1fr 390px;
      gap: 20px;
    }
    @media (max-width: 1050px) {
      main { grid-template-columns: 1fr; }
    }
    .card {
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 18px;
      margin-bottom: 18px;
    }
    .card h2 {
      margin: 0 0 12px;
      font-size: 0.95rem;
      text-transform: uppercase;
      letter-spacing: 0.7px;
      color: var(--accent);
    }
    .controls-row {
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
      margin-bottom: 12px;
    }
    input[type="text"], select, input[type="number"] {
      background: var(--panel-2);
      border: 1px solid var(--border);
      color: var(--text);
      padding: 10px 12px;
      border-radius: 6px;
      font-size: 0.9rem;
    }
    #queryInput { flex: 1; min-width: 280px; }
    button {
      background: var(--accent);
      color: #0b0f19;
      border: none;
      padding: 10px 16px;
      border-radius: 6px;
      font-weight: 700;
      cursor: pointer;
      font-size: 0.88rem;
      transition: opacity 0.15s;
    }
    button:hover { opacity: 0.9; }
    button.secondary {
      background: var(--panel-2);
      color: var(--text);
      border: 1px solid var(--border);
    }
    .preset-pills {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      margin-top: 8px;
    }
    .pill {
      background: var(--panel-2);
      border: 1px solid var(--border);
      color: #cbd5e1;
      padding: 5px 10px;
      border-radius: 6px;
      font-size: 0.78rem;
      cursor: pointer;
    }
    .pill:hover { border-color: var(--accent); color: #fff; }
    .token-stream {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      min-height: 46px;
      padding: 12px;
      background: #090d16;
      border-radius: 8px;
      border: 1px solid var(--border);
      align-items: center;
    }
    .tok-chip {
      padding: 6px 11px;
      border-radius: 6px;
      font-size: 0.9rem;
      font-weight: 600;
      background: var(--panel-2);
      border: 1px solid var(--border);
    }
    .tok-chip.COMMIT { background: rgba(16, 185, 129, 0.22); border-color: var(--commit); color: #6ee7b7; }
    .tok-chip.PREFETCH { background: rgba(245, 158, 11, 0.2); border-color: var(--prefetch); color: #fcd34d; }
    .tok-chip.FINALIZE { background: rgba(56, 189, 248, 0.2); border-color: var(--accent); color: #bae6fd; }
    .slots-grid {
      display: grid;
      grid-template-columns: repeat(5, 1fr);
      gap: 10px;
      margin-top: 12px;
    }
    .slot-box {
      background: var(--panel-2);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 10px;
      text-align: center;
    }
    .slot-box.active { border-color: var(--accent); background: rgba(56, 189, 248, 0.1); }
    .slot-label { font-size: 0.72rem; color: var(--muted); text-transform: uppercase; }
    .slot-val { font-size: 0.95rem; font-weight: 700; margin-top: 4px; color: #fff; }
    .slot-risk { font-size: 0.72rem; color: #fbbf24; margin-top: 3px; }
    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 10px;
      margin-bottom: 14px;
    }
    .kpi {
      background: var(--panel-2);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 12px;
    }
    .kpi .k-label { font-size: 0.73rem; color: var(--muted); }
    .kpi .k-val { font-size: 1.25rem; font-weight: 800; margin-top: 4px; }
    table {
      width: 100%;
      border-collapse: collapse;
      font-size: 0.8rem;
    }
    th, td {
      text-align: left;
      padding: 8px 10px;
      border-bottom: 1px solid var(--border);
    }
    th { color: var(--muted); font-weight: 600; background: #0d1322; }
    .act-badge {
      padding: 3px 8px;
      border-radius: 4px;
      font-weight: 700;
      font-size: 0.72rem;
    }
    .act-WAIT { background: rgba(99, 102, 241, 0.2); color: #a5b4fc; }
    .act-PREFETCH { background: rgba(245, 158, 11, 0.2); color: #fcd34d; }
    .act-COMMIT { background: rgba(16, 185, 129, 0.25); color: #6ee7b7; }
    .act-FINALIZE { background: rgba(56, 189, 248, 0.25); color: #7dd3fc; }
    .risk-bar-wrap {
      width: 100%;
      height: 18px;
      background: #090d16;
      border-radius: 999px;
      overflow: hidden;
      border: 1px solid var(--border);
      position: relative;
      margin-top: 6px;
    }
    .risk-bar-fill {
      height: 100%;
      transition: width 0.2s ease, background 0.2s ease;
    }
  </style>
</head>
<body>
  <header>
    <div class="title-block">
      <h1>ST-BIC: Speculative Tri-Gram Trie with Bayesian Intent Commitment</h1>
      <p>Techfest 2026-27 AgentX Challenge 1 — Anticipatory Commerce Live Streaming Engine</p>
    </div>
    <div id="datasetBadge" class="badge">Loading dataset mode...</div>
  </header>

  <main>
    <div>
      <div class="card">
        <h2>1. Live Word-by-Word Request Streamer (SSE)</h2>
        <div class="controls-row">
          <input type="text" id="queryInput" value="black running shoes — no wait, white running shoes size nine under 2000 from nike" />
          <label style="display:flex;align-items:center;gap:6px;font-size:0.82rem;color:var(--muted);">
            &tau;:
            <input type="number" id="tauInput" value="0.15" step="0.01" min="0.01" max="0.50" style="width:74px;" />
          </label>
          <label style="display:flex;align-items:center;gap:6px;font-size:0.82rem;color:var(--muted);">
            Delay (ms):
            <input type="number" id="delayInput" value="180" step="50" min="0" max="1000" style="width:80px;" />
          </label>
          <button id="streamBtn" onclick="startStream()">Stream Tokens Live</button>
        </div>
        <div class="preset-pills">
          <span class="pill" onclick="setPreset('black running shoes size nine under two thousand from nike please')">Progressive Early Commit (SHO-001)</span>
          <span class="pill" onclick="setPreset('black running shoes — no wait, white running shoes size nine under 2000 from nike')">Mid-Stream Colour Correction (SHO-005)</span>
          <span class="pill" onclick="setPreset('nike sneakers scratch that adidas white sneakers size nine under two thousand')">Brand Correction "scratch that" (SNK-002)</span>
          <span class="pill" onclick="setPreset('formal shirt actually make it casual shirt in blue size medium from levis under 1200')">Category Revision "actually make it" (CSH-001)</span>
          <span class="pill" onclick="setPreset('not running shoes formal shoes in black size nine from zara under 2700')">Negation "not running shoes" (FRM-001)</span>
          <span class="pill" onclick="setPreset('nike black running shoes size nine forget the size under 2000')">Slot Removal "forget the size"</span>
        </div>

        <div style="margin-top:14px;">
          <div style="font-size:0.78rem;color:var(--muted);margin-bottom:6px;">Incoming Token Stream:</div>
          <div id="tokenStreamBox" class="token-stream"></div>
        </div>

        <div class="slots-grid" id="slotsGrid">
          <div class="slot-box" id="slot-category"><div class="slot-label">Category</div><div class="slot-val">?</div><div class="slot-risk"></div></div>
          <div class="slot-box" id="slot-colour"><div class="slot-label">Colour</div><div class="slot-val">?</div><div class="slot-risk"></div></div>
          <div class="slot-box" id="slot-size"><div class="slot-label">Size</div><div class="slot-val">?</div><div class="slot-risk"></div></div>
          <div class="slot-box" id="slot-budget"><div class="slot-label">Budget</div><div class="slot-val">?</div><div class="slot-risk"></div></div>
          <div class="slot-box" id="slot-brand"><div class="slot-label">Brand</div><div class="slot-val">?</div><div class="slot-risk"></div></div>
        </div>
      </div>

      <div class="card">
        <h2>2. Real-Time State, Speculative Prefetch & Bayesian Commitment Gate</h2>
        <div class="kpi-grid">
          <div class="kpi">
            <div class="k-label">Candidate Pool</div>
            <div class="k-val" id="kpiCandidates">-</div>
          </div>
          <div class="kpi">
            <div class="k-label">Prefetched Winner</div>
            <div class="k-val" id="kpiWinner" style="color:var(--accent);">-</div>
          </div>
          <div class="kpi">
            <div class="k-label">P(Winner Changes)</div>
            <div class="k-val" id="kpiRisk">-</div>
          </div>
          <div class="kpi">
            <div class="k-label">Gate Decision / Commit</div>
            <div class="k-val" id="kpiDecision">-</div>
          </div>
        </div>

        <div>
          <div style="display:flex;justify-content:space-between;font-size:0.78rem;color:var(--muted);">
            <span>Bayesian Posterior Change Risk P(winner &ne; target | prefix)</span>
            <span id="riskBarLabel">1.0000 vs &tau;=0.15</span>
          </div>
          <div class="risk-bar-wrap">
            <div id="riskBarFill" class="risk-bar-fill" style="width:100%;background:var(--danger);"></div>
          </div>
        </div>
      </div>

      <div class="card">
        <h2>3. Per-Token Execution & Telemetry Trace</h2>
        <div style="overflow-x:auto;">
          <table>
            <thead>
              <tr>
                <th>#</th>
                <th>Token</th>
                <th>State v</th>
                <th>Slot Operation</th>
                <th>Candidates</th>
                <th>Top Prefetched</th>
                <th>Prefetch Cache</th>
                <th>P(change)</th>
                <th>Decision</th>
                <th>Latency</th>
              </tr>
            </thead>
            <tbody id="traceTableBody"></tbody>
          </table>
        </div>
      </div>
    </div>

    <div>
      <div class="card">
        <h2>Benchmark Comparison</h2>
        <p style="font-size:0.78rem;color:var(--muted);margin-top:0;">
          Live evaluation across development requests comparing Wait-Until-End Baseline vs. ST-BIC.
        </p>
        <div id="benchmarkBox">Loading benchmark summary...</div>
      </div>

      <div class="card">
        <h2>Selected / Committed SKU Details</h2>
        <div id="skuCardBox" style="font-size:0.84rem;color:var(--muted);">
          Stream a request to inspect the prefetched and committed product attributes.
        </div>
      </div>
    </div>
  </main>

  <script>
    let activeSource = null;

    function setPreset(q) {
      document.getElementById('queryInput').value = q;
      startStream();
    }

    function updateSlotsUI(slots, risks) {
      ['category', 'colour', 'size', 'budget', 'brand'].forEach(s => {
        const box = document.getElementById('slot-' + s);
        const val = slots[s];
        const r = risks && risks[s] !== undefined ? risks[s] : null;
        box.className = 'slot-box' + (val ? ' active' : '');
        box.querySelector('.slot-val').textContent = val || '?';
        box.querySelector('.slot-risk').textContent = (!val && r !== null) ? ('hazard: ' + (r * 100).toFixed(1) + '%') : (val ? 'locked' : '');
      });
    }

    function startStream() {
      if (activeSource) {
        activeSource.close();
        activeSource = null;
      }
      const q = document.getElementById('queryInput').value.trim();
      const tau = document.getElementById('tauInput').value;
      const delay = document.getElementById('delayInput').value;
      if (!q) return;

      document.getElementById('tokenStreamBox').innerHTML = '';
      document.getElementById('traceTableBody').innerHTML = '';
      document.getElementById('kpiCandidates').textContent = '-';
      document.getElementById('kpiWinner').textContent = '-';
      document.getElementById('kpiRisk').textContent = '-';
      document.getElementById('kpiDecision').textContent = 'STREAMING...';

      const url = `/api/stream?query=${encodeURIComponent(q)}&tau=${encodeURIComponent(tau)}&delay_ms=${encodeURIComponent(delay)}`;
      activeSource = new EventSource(url);

      activeSource.addEventListener('token', (e) => {
        const tr = JSON.parse(e.data);
        const chip = document.createElement('span');
        chip.className = 'tok-chip ' + tr.decision_action;
        chip.textContent = `${tr.token_index + 1}. ${tr.raw_token}`;
        document.getElementById('tokenStreamBox').appendChild(chip);

        updateSlotsUI(tr.active_slots, tr.slot_risks);

        document.getElementById('kpiCandidates').textContent = tr.candidate_count;
        document.getElementById('kpiWinner').textContent = tr.current_winner_sku || 'NONE';
        const p = tr.p_winner_changes !== null ? tr.p_winner_changes : 1.0;
        const t = tr.threshold_tau !== null ? tr.threshold_tau : 0.15;
        document.getElementById('kpiRisk').textContent = p.toFixed(4);
        document.getElementById('kpiDecision').textContent = tr.committed_sku ? `${tr.decision_action} (${tr.committed_sku})` : tr.decision_action;

        const pct = Math.min(100, Math.max(2, p * 100));
        const fill = document.getElementById('riskBarFill');
        fill.style.width = pct + '%';
        fill.style.background = (p <= t) ? 'var(--commit)' : (p <= 0.45 ? 'var(--prefetch)' : 'var(--danger)');
        document.getElementById('riskBarLabel').textContent = `P(change)=${p.toFixed(4)} vs tau=${t.toFixed(2)}`;

        const opText = (tr.slot_updates && tr.slot_updates.length > 0)
          ? tr.slot_updates.map(u => `${u.op_type} ${u.slot}: ${u.old_value || '∅'} → ${u.new_value || '∅'}`).join('; ')
          : '-';

        const row = document.createElement('tr');
        row.innerHTML = `
          <td>${tr.token_index + 1}</td>
          <td><strong>${tr.raw_token}</strong></td>
          <td>v${tr.state_version}</td>
          <td style="color:#fbbf24;">${opText}</td>
          <td>${tr.candidate_count}</td>
          <td>${(tr.top_candidates || []).slice(0, 3).join(', ') || '-'}</td>
          <td>${tr.prefetch_status} (s=${tr.searches_used}, dup=${tr.duplicate_avoided})</td>
          <td>${p.toFixed(4)}</td>
          <td><span class="act-badge act-${tr.decision_action}">${tr.decision_action}${tr.committed_sku && tr.decision_action === 'COMMIT' ? ' → ' + tr.committed_sku : ''}</span></td>
          <td>${tr.total_latency_ms.toFixed(3)} ms</td>
        `;
        document.getElementById('traceTableBody').appendChild(row);

        if (tr.product_detail) {
          const pdet = tr.product_detail;
          document.getElementById('skuCardBox').innerHTML = `
            <div style="padding:10px;background:var(--panel-2);border-radius:8px;border:1px solid var(--border);">
              <div style="font-size:1.05rem;font-weight:800;color:var(--accent);">${pdet.sku}</div>
              <div style="margin-top:6px;color:#fff;">
                <strong>Category:</strong> ${pdet.category}<br/>
                <strong>Brand:</strong> ${pdet.brand}<br/>
                <strong>Colour:</strong> ${pdet.colour}<br/>
                <strong>Size:</strong> ${pdet.size}<br/>
                <strong>Price:</strong> ₹${pdet.price}
              </div>
            </div>
          `;
        }
      });

      activeSource.addEventListener('summary', (e) => {
        const sum = JSON.parse(e.data);
        activeSource.close();
        activeSource = null;
      });

      activeSource.onerror = () => {
        if (activeSource) {
          activeSource.close();
          activeSource = null;
        }
      };
    }

    async function loadBenchmarkSummary() {
      const res = await fetch('/api/benchmark');
      const data = await res.json();
      const badge = document.getElementById('datasetBadge');
      badge.textContent = data.is_synthetic_fixture ? 'Synthetic Dev Fixture (62 SKUs / 40 Queries)' : 'Official Starter Kit';

      const b = data.baseline;
      const s = data.st_bic;
      document.getElementById('benchmarkBox').innerHTML = `
        <table>
          <thead>
            <tr>
              <th>Metric</th>
              <th>Baseline</th>
              <th>ST-BIC (&tau;=${s.threshold_tau})</th>
            </tr>
          </thead>
          <tbody>
            <tr><td>Accuracy</td><td>${(b.accuracy * 100).toFixed(1)}%</td><td style="color:var(--commit);font-weight:700;">${(s.accuracy * 100).toFixed(1)}%</td></tr>
            <tr><td>Wrong Commits</td><td>${b.wrong_commits}</td><td style="color:var(--commit);font-weight:700;">${s.wrong_commits}</td></tr>
            <tr><td>Early Commits</td><td>${b.early_commit_count}/${b.total_requests}</td><td style="color:var(--accent);font-weight:700;">${s.early_commit_count}/${s.total_requests}</td></tr>
            <tr><td>Mean Words Saved</td><td>${b.mean_words_saved.toFixed(2)}</td><td style="color:var(--accent);font-weight:700;">${s.mean_words_saved.toFixed(2)} words</td></tr>
            <tr><td>Mean Earliness %</td><td>${(b.mean_earliness_fraction * 100).toFixed(1)}%</td><td style="color:var(--accent);font-weight:700;">${(s.mean_earliness_fraction * 100).toFixed(1)}%</td></tr>
            <tr><td>Dup Searches Saved</td><td>${b.duplicate_searches_avoided}</td><td>${s.duplicate_searches_avoided}</td></tr>
            <tr><td>Correction Success</td><td>${(b.correction_success_rate * 100).toFixed(0)}%</td><td style="color:var(--commit);font-weight:700;">${(s.correction_success_rate * 100).toFixed(0)}%</td></tr>
            <tr><td>p50 Token Latency</td><td>${b.p50_token_latency_ms.toFixed(4)} ms</td><td>${s.p50_token_latency_ms.toFixed(4)} ms</td></tr>
          </tbody>
        </table>
      `;
    }

    window.addEventListener('DOMContentLoaded', () => {
      loadBenchmarkSummary();
      startStream();
    });
  </script>
</body>
</html>
"""


class STBICDashboardHandler(BaseHTTPRequestHandler):
    workspace_root: Path = Path(__file__).resolve().parents[2]
    cat_path: Path
    dev_path: Path
    is_synthetic: bool
    dev_requests: list[dict[str, object]]
    cached_benchmark: dict[str, object] | None = None

    def log_message(self, format: str, *args: object) -> None:
        # Keep stdout clean
        pass

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            body = DASHBOARD_HTML.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/api/benchmark":
            if STBICDashboardHandler.cached_benchmark is None:
                eng = STBICStreamEngine.from_paths(
                    catalogue_path=self.cat_path,
                    aliases_path=self.workspace_root / "config" / "aliases.json",
                    config_path=self.workspace_root / "config" / "default.toml",
                )
                eng.risk_estimator.fit_priors_from_dev_requests(self.dev_requests)
                eng.commitment_gate.threshold_tau = 0.15
                b_sum, _ = evaluate_requests(
                    eng, self.dev_requests, is_synthetic_fixture=self.is_synthetic, baseline_wait_until_end=True
                )
                s_sum, _ = evaluate_requests(
                    eng, self.dev_requests, is_synthetic_fixture=self.is_synthetic, baseline_wait_until_end=False
                )
                STBICDashboardHandler.cached_benchmark = {
                    "is_synthetic_fixture": self.is_synthetic,
                    "baseline": b_sum.to_dict(),
                    "st_bic": s_sum.to_dict(),
                }
            payload = json.dumps(STBICDashboardHandler.cached_benchmark).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        if parsed.path == "/api/stream":
            params = urllib.parse.parse_qs(parsed.query)
            query = (params.get("query", [""])[0]).strip()
            try:
                tau = float(params.get("tau", ["0.15"])[0])
            except ValueError:
                tau = 0.15
            try:
                delay_ms = max(0, min(1000, int(params.get("delay_ms", ["150"])[0])))
            except ValueError:
                delay_ms = 150

            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()

            eng = STBICStreamEngine.from_paths(
                catalogue_path=self.cat_path,
                aliases_path=self.workspace_root / "config" / "aliases.json",
                config_path=self.workspace_root / "config" / "default.toml",
            )
            eng.risk_estimator.fit_priors_from_dev_requests(self.dev_requests)
            eng.commitment_gate.threshold_tau = tau
            eng.start_request()

            words = query.split()
            n = len(words)
            for idx, word in enumerate(words):
                ev = StreamEvent(
                    request_id="LIVE-UI",
                    token_index=idx,
                    raw_token=word,
                    is_end_of_stream=(idx == n - 1),
                )
                _, tr = eng.process_event(ev)
                tr_dict = tr.to_dict()
                sku_to_show = tr.committed_sku or tr.current_winner_sku
                if sku_to_show and sku_to_show in eng.indexes.sku_to_product:
                    p = eng.indexes.sku_to_product[sku_to_show]
                    tr_dict["product_detail"] = {
                        "sku": p.sku,
                        "category": p.category,
                        "colour": p.colour,
                        "size": p.size,
                        "price": p.price,
                        "brand": p.brand,
                    }
                msg = f"event: token\ndata: {json.dumps(tr_dict)}\n\n"
                self.wfile.write(msg.encode("utf-8"))
                self.wfile.flush()
                if delay_ms > 0 and idx < n - 1:
                    time.sleep(delay_ms / 1000.0)

            summary_msg = {
                "selected_sku": eng.commitment_gate.committed_sku,
                "commit_token_index": eng.commitment_gate.committed_token_index,
                "total_tokens": n,
            }
            self.wfile.write(f"event: summary\ndata: {json.dumps(summary_msg)}\n\n".encode("utf-8"))
            self.wfile.flush()
            return

        self.send_error(HTTPStatus.NOT_FOUND, "Not Found")


def run_server(host: str = "127.0.0.1", port: int = 8765) -> None:
    root = Path(__file__).resolve().parents[2]
    cat_path, dev_path, is_synthetic = resolve_starter_files(root)
    STBICDashboardHandler.workspace_root = root
    STBICDashboardHandler.cat_path = cat_path
    STBICDashboardHandler.dev_path = dev_path
    STBICDashboardHandler.is_synthetic = is_synthetic
    STBICDashboardHandler.dev_requests = load_dev_requests(dev_path)

    server = ThreadingHTTPServer((host, port), STBICDashboardHandler)
    print(f"ST-BIC Live SSE Dashboard running at http://{host}:{port}")
    server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Start ST-BIC Live Localhost Dashboard")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    run_server(host=args.host, port=args.port)

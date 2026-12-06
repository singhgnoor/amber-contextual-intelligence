import React, { useEffect, useState } from "react";
import { api } from "../api.js";

export default function CostPanel({ project, version, health }) {
  const [res, setRes] = useState(null);
  useEffect(() => { api.cost(project).then(setRes).catch(() => setRes(null)); }, [project, version]);
  if (!res) return <p className="sub">Loading…</p>;
  const r = res.result;
  const usd = (v) => `$${(v || 0).toFixed(5)}`;
  return (
    <div>
      {(() => {
        const runs = Object.values(r.by_kind).reduce((n, v) => n + v.runs, 0);
        // Spent counts live calls only: a replayed (recorded) answer costs nothing now, so it is shown apart.
        const money = (v) => `$${(v || 0).toFixed((v || 0) < 1 ? 4 : 2)}`;
        return (
          <div className="big-stat">
            <span><b>{money(r.spent_usd)}</b> spent on AI so far</span>
            <span><b>{runs}</b> site captures and questions</span>
            {r.recorded_usd > 0 && <span><b>{money(r.recorded_usd)}</b> what the recorded answers cost when first run live</span>}
          </div>
        );
      })()}
      {health && <p className="sub">AI mode: {health.llm_mode === "replay" ? "recorded answers (offline, free)" : "live"}. Models: {[...new Set(Object.values(health.models || {}))].join(", ")}.</p>}
      <p className="sub">Every model call is logged with tokens, audio seconds, cost and latency. Prices from pricing.yaml (checked: {r.pricing_checked_on}).</p>
      <p className="sub">Spent: {usd(r.spent_usd)}{r.replay_note ? ` · Recorded: ${usd(r.recorded_usd)}. ${r.replay_note}` : ""}</p>
      <h3>Per run, by input</h3>
      <table className="cost"><thead><tr><th>Input</th><th>Runs</th><th>Avg cost</th><th>Avg latency</th></tr></thead><tbody>
        {Object.entries(r.by_kind).map(([k, v]) => <tr key={k}><td>{k}</td><td>{v.runs}</td><td>{usd(v.avg_cost_usd)}</td><td>{v.avg_latency_ms} ms</td></tr>)}
      </tbody></table>
      <h3>By model</h3>
      <table className="cost"><thead><tr><th>Model</th><th>Purpose</th><th>Calls</th><th>Tokens in/out</th><th>Cost</th></tr></thead><tbody>
        {r.by_model.map((m) => <tr key={m.model + m.purpose}><td className="mono">{m.model}</td><td>{m.purpose}</td><td>{m.calls}</td><td>{m.input_tokens}/{m.output_tokens}</td><td>{usd(m.cost_usd)}</td></tr>)}
      </tbody></table>
      <h3>Runs</h3>
      <table className="cost"><thead><tr><th>Run</th><th>Trigger</th><th>Calls</th><th>Cost</th><th>Latency</th></tr></thead><tbody>
        {r.per_run.slice(-30).reverse().map((x) => <tr key={x.id}><td className="mono">{x.id}</td><td>{x.kind || x.trigger}</td><td>{x.calls}</td><td>{usd(x.cost_usd)}</td><td>{x.latency_ms || 0} ms</td></tr>)}
      </tbody></table>
    </div>
  );
}

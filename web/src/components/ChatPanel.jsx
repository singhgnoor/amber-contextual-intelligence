import React, { useEffect, useRef, useState } from "react";
import { api } from "../api.js";

const SUGGESTIONS = {
  "test-dc": ["What issues are open?", "Show the history of L2-UPS-2", "Which revisions are waiting for approval?", "Any recent updates?"],
  default: ["What problems are open?", "What is waiting for approval?", "Any recent updates?", "Show the history of DB-3C"],
};
const REFUSED = { prompt_manipulation: "Refused: tries to change the rules", off_topic: "Refused: not about this project",
  needs_person: "Needs a person", too_long: "Too long", empty: "Empty" };

// Ask Amber. Answers come only from this project's records; anything that needs approving goes to a person.
const PROJECTS = [["alpha-l3", "Project Alpha"], ["test-dc", "Test Data Centre"]];
const MODES = [["auto", "Auto (OpenAI if a key is set, else local)"], ["openai", "OpenAI API"], ["ollama", "Local model (Ollama)"],
  ["records", "Records only (no AI)"]];
// The engineer's choices stay in this browser. The OpenAI key is kept for this browser tab only and sent to this
// server with each question; the server uses it for that call and never stores it.
const saved = (k, d) => localStorage.getItem(`amber-chat-${k}`) ?? d;

export default function ChatPanel({ project: initial, onReview, subject }) {
  const [project, setProject] = useState(initial);
  const [log, setLog] = useState([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [opts, setOpts] = useState(null);
  const [mode, setMode] = useState(saved("mode", "auto"));
  const [model, setModel] = useState(saved("model", ""));
  const [key, setKey] = useState(sessionStorage.getItem("amber-chat-key") || "");
  const end = useRef(null);
  useEffect(() => { api.chatOptions().then(setOpts).catch(() => setOpts(null)); }, []);
  useEffect(() => { localStorage.setItem("amber-chat-mode", mode); localStorage.setItem("amber-chat-model", model); }, [mode, model]);
  useEffect(() => { key ? sessionStorage.setItem("amber-chat-key", key) : sessionStorage.removeItem("amber-chat-key"); }, [key]);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [log, busy]);

  const send = async (msg) => {
    msg = (msg ?? text).trim();
    if (!msg || busy) return;
    const history = log.slice(-4).map((m) => ({ role: m.role, content: m.role === "user" ? m.text : m.reply.answer }));
    setLog((l) => [...l, { role: "user", text: msg }]);
    setText("");
    setBusy(true);
    try {
      const reply = await api.chat(project, subject ? subject + " · " + msg : msg, history, { mode, model: model || undefined, api_key: mode !== "ollama" && key ? key : undefined });
      setLog((l) => [...l, { role: "assistant", reply }]);
    } catch (e) {
      setLog((l) => [...l, { role: "assistant", reply: { answer: `Couldn't reach Amber: ${e.message}`, facts: [], proposals: [], notes: [] } }]);
    } finally { setBusy(false); }
  };

  return (
    <div className="chat">
      <label className="field">About
        <select disabled={!!subject} value={project} onChange={(e) => { setProject(e.target.value); setLog([]); }}>
          {PROJECTS.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select>
      </label>
      <details className="chat-settings" open={!opts || (mode === "ollama" && !opts.ollama.running)}>
        <summary>AI: {MODES.find(([m]) => m === mode)?.[1]}{model ? ` · ${model}` : ""} · check: {opts?.grounding || "…"}</summary>
        <label className="field">Mode
          <select value={mode} onChange={(e) => { setMode(e.target.value); setModel(""); }}>
            {MODES.map(([m, label]) => <option key={m} value={m}>{label}</option>)}
          </select>
        </label>
        {mode === "ollama" && (
          <label className="field">Local model {opts && !opts.ollama.running && <span className="err">Ollama isn't running at {opts.url}: start the Ollama app.</span>}
            <select value={model} onChange={(e) => setModel(e.target.value)}>
              <option value="">{opts?.ollama_default || "llama3.2:3b"} (default)</option>
              {(opts?.ollama.models || []).map((m) => <option key={m} value={m}>{m}</option>)}
            </select>
          </label>
        )}
        {(mode === "openai" || mode === "auto") && (
          <>
            <label className="field">OpenAI API key {opts?.openai.key_on_server && <span className="sub-n">(the server has one; leave empty to use it)</span>}
              <input type="password" autoComplete="off" value={key} placeholder="sk-…" onChange={(e) => setKey(e.target.value.trim())} />
            </label>
            {mode === "openai" && <label className="field">OpenAI model
              <input value={model} placeholder={opts?.openai.default_model || "gpt-6.1-terra"} onChange={(e) => setModel(e.target.value.trim())} />
            </label>}
          </>
        )}
        <p className="sub-n">Every model answer is checked against the records (LettuceDetect plus number and tag checks). Unsupported sentences are removed; if none survive, the records are shown instead.</p>
      </details>
      <p className="sub">Answers come only from this project's records, with the facts they used. Amber can't approve anything: a person does that.</p>
      {!log.length && (
        <div className="row">{(subject ? ["Which issues need resolution?", "Show the equipment history"] : SUGGESTIONS[project] || SUGGESTIONS.default).map((s) => (
          <button key={s} className="btn small" onClick={() => send(s)}>{s}</button>))}</div>
      )}
      <div className="chat-log">
        {log.map((m, i) => m.role === "user"
          ? <div key={i} className="msg user">{m.text}</div>
          : <Reply key={i} r={m.reply} onReview={onReview} />)}
        {busy && <div className="msg bot sub">Amber is checking the records…</div>}
        <div ref={end} />
      </div>
      <form className="chat-input" onSubmit={(e) => { e.preventDefault(); send(); }}>
        <textarea rows={2} value={text} maxLength={800} placeholder="Ask about equipment, rooms, issues, updates…"
                  onChange={(e) => setText(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
        <button className="btn primary" disabled={busy || !text.trim()}>Ask</button>
      </form>
    </div>
  );
}

function Reply({ r, onReview }) {
  const STATUS = { verified: ["ok", "Checked: supported by the records"], flagged: ["warn", "Checked: partly supported"],
    records: ["info", "The records themselves"] };
  const [cls, text] = STATUS[r.status] || (r.verified ? STATUS.verified : ["warn", "Model answer not shown"]);
  const badge = r.refused ? <span className="chip warn">{REFUSED[r.refused] || r.refused}</span> : <span className={`chip ${cls}`}>{text}</span>;
  return (
    <div className="msg bot">
      <div className="row">{badge}{r.provider && <span className="sub-n">{r.provider} · {r.model}</span>}
        {r.grounding && <span className="sub-n">{r.grounding.detector.startsWith("lettucedetect") ? "LettuceDetect" : "literal checks"} · risk {r.grounding.risk}</span>}
        {!r.provider && !r.refused && <span className="sub-n">no model: records shown directly</span>}</div>
      <div className="answer">{r.answer}</div>
      {r.proposals?.length > 0 && (
        <div className="proposals">
          <div className="sub">Waiting for a person's decision:</div>
          {r.proposals.map((p) => (
            <div key={p.id} className="row"><b>{p.id}</b><span className="grow">{p.title}</span>
              {onReview && p.kind === "action" && <button className="btn small" onClick={() => onReview(p)}>Review</button>}</div>))}
        </div>
      )}
      {r.facts?.length > 0 && (
        <details><summary>{r.facts.length} facts used</summary>
          <ul className="facts">{r.facts.map((f) => <li key={f.id}><b>{f.id}</b> {f.text} <span className="sub-n">({f.source})</span></li>)}</ul>
        </details>
      )}
      {r.notes?.length > 0 && <div className="sub-n">{r.notes.join(" · ")}</div>}
    </div>
  );
}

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

export default function ChatPanel({ project: initial, onReview }) {
  const [project, setProject] = useState(initial);
  const [log, setLog] = useState([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [log, busy]);

  const send = async (msg) => {
    msg = (msg ?? text).trim();
    if (!msg || busy) return;
    const history = log.slice(-4).map((m) => ({ role: m.role, content: m.role === "user" ? m.text : m.reply.answer }));
    setLog((l) => [...l, { role: "user", text: msg }]);
    setText("");
    setBusy(true);
    try {
      const reply = await api.chat(project, msg, history);
      setLog((l) => [...l, { role: "assistant", reply }]);
    } catch (e) {
      setLog((l) => [...l, { role: "assistant", reply: { answer: `Couldn't reach Amber: ${e.message}`, facts: [], proposals: [], notes: [] } }]);
    } finally { setBusy(false); }
  };

  return (
    <div className="chat">
      <label className="field">About
        <select value={project} onChange={(e) => { setProject(e.target.value); setLog([]); }}>
          {PROJECTS.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select>
      </label>
      <p className="sub">Answers come only from this project's records, with the facts they used. Amber can't approve anything: a person does that.</p>
      {!log.length && (
        <div className="row">{(SUGGESTIONS[project] || SUGGESTIONS.default).map((s) => (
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
  const badge = r.refused ? <span className="chip warn">{REFUSED[r.refused] || r.refused}</span>
    : r.verified ? <span className="chip ok">From the records</span> : <span className="chip warn">Model answer not shown</span>;
  return (
    <div className="msg bot">
      <div className="row">{badge}{r.provider && <span className="sub-n">{r.provider} · {r.model}</span>}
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

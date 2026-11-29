import React, { useEffect, useState } from "react";
import QRCode from "qrcode";

const LOCAL = new Set(["localhost", "127.0.0.1", "[::1]", "::1", "0.0.0.0"]);
const KEY = "amber.publicUrl";

function readSaved() {
  try { return localStorage.getItem(KEY) || ""; } catch { return ""; }
}
function save(v) {
  try { v ? localStorage.setItem(KEY, v) : localStorage.removeItem(KEY); } catch { /* storage blocked: fine */ }
}

export function cleanBase(raw) {
  let v = (raw || "").trim();
  if (!v) return "";
  if (!/^https?:\/\//i.test(v)) v = `https://${v}`;
  try { const u = new URL(v); return `${u.protocol}//${u.host}`; } catch { return ""; }
}

// The address phones should use. Phones can't reach "localhost", so when the dashboard is opened locally we use
// AMBER_PUBLIC_URL from the server, or a tunnel URL the manager pastes here.
export default function ConnectPhones({ health, project, onClose }) {
  const fromPage = LOCAL.has(location.hostname) ? "" : location.origin;
  const [typed, setTyped] = useState(readSaved);
  const base = health?.public_url || fromPage || cleanBase(typed);
  const link = base ? `${base}/upload${project !== (health?.project || "alpha-l3") ? `?project=${encodeURIComponent(project)}` : ""}` : "";
  const [svg, setSvg] = useState("");

  useEffect(() => {
    if (!link) { setSvg(""); return; }
    QRCode.toString(link, { type: "svg", margin: 1, errorCorrectionLevel: "M", color: { dark: "#000000", light: "#ffffff" } })
      .then(setSvg).catch(() => setSvg(""));
  }, [link]);

  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="modal-back" onClick={onClose}>
      <div className="modal" role="dialog" aria-modal="true" aria-label="Connect phones" onClick={(e) => e.stopPropagation()}>
        <div className="card-head"><h2>Connect phones</h2><button className="btn" onClick={onClose}>Close</button></div>
        <p className="sub">Workers open <b>Eyes of Amber</b>, tap <b>Scan the portal QR code</b> and point it here. Without the app, the phone camera opens the same link as a web form.</p>
        {svg ? (
          <>
            <div className="qr" dangerouslySetInnerHTML={{ __html: svg }} />
            <p className="mono qr-link">{link}</p>
            {health?.apk_available && <p className="sub">Android app for workers: <a href={`${base}/app.apk`}>{base}/app.apk</a></p>}
          </>
        ) : (
          <div className="callout">Phones can't reach <span className="mono">localhost</span>. Start a tunnel on this computer:
            <pre className="mono">cloudflared tunnel --url localhost:8000</pre>
            then paste the <span className="mono">https://….trycloudflare.com</span> address below (or set <span className="mono">AMBER_PUBLIC_URL</span>).</div>
        )}
        {!health?.public_url && !fromPage && (
          <label className="field">Tunnel address
            <input value={typed} placeholder="https://something.trycloudflare.com"
                   onChange={(e) => { setTyped(e.target.value); save(cleanBase(e.target.value)); }} />
          </label>
        )}
      </div>
    </div>
  );
}

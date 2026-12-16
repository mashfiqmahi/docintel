"use client";
import { useEffect, useState, useCallback } from "react";
import Link from "next/link";
import { api, getToken } from "@/lib/api";

function Login({ onDone }) {
  const [u, setU] = useState("");
  const [p, setP] = useState("");
  const [err, setErr] = useState("");
  const go = async (kind) => {
    setErr("");
    try {
      const r = await api(`/api/auth/${kind}/`, { method: "POST", json: { username: u, password: p } });
      localStorage.setItem("token", r.token);
      onDone();
    } catch (e) { setErr(e.message); }
  };
  return (
    <div className="card" style={{ maxWidth: 360 }}>
      <h3>Sign in</h3>
      <div className="row" style={{ flexDirection: "column", alignItems: "stretch" }}>
        <input placeholder="username" value={u} onChange={(e) => setU(e.target.value)} />
        <input placeholder="password (8+ chars)" type="password" value={p} onChange={(e) => setP(e.target.value)} />
        <div className="row">
          <button onClick={() => go("login")}>Login</button>
          <button onClick={() => go("register")}>Register</button>
        </div>
        {err && <div className="err">{err}</div>}
      </div>
    </div>
  );
}

function Dashboard() {
  const [docs, setDocs] = useState([]);
  const [stats, setStats] = useState(null);
  const [files, setFiles] = useState([]);
  const [msgs, setMsgs] = useState([]);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setDocs((await api("/api/documents/")).results);
      setStats(await api("/api/metrics/"));
    } catch {}
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [load]);

  const upload = async () => {
    setBusy(true);
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    try {
      const r = await api("/api/documents/", { method: "POST", body: fd });
      setMsgs(r.results.map((x) =>
        x.error ? `${x.filename}: ${x.error}` : x.duplicate_of ? `${x.filename}: duplicate file, skipped` : `${x.filename}: queued`));
      setFiles([]);
      load();
    } catch (e) { setMsgs([e.message]); }
    setBusy(false);
  };

  return (
    <>
      <div className="card">
        <h3>Upload documents</h3>
        <div className="row">
          <input type="file" multiple accept=".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv"
                 onChange={(e) => setFiles([...e.target.files])} />
          <button disabled={!files.length || busy} onClick={upload}>
            {busy ? "Uploading..." : `Upload ${files.length || ""} file(s)`}
          </button>
        </div>
        {msgs.map((m, i) => <div key={i} className="muted">{m}</div>)}
      </div>

      {stats && (
        <div className="card row">
          <span>Total: <b>{stats.total}</b></span>
          <span>Success rate: <b>{stats.success_rate ?? "-"}</b></span>
          <span>Failure rate: <b>{stats.failure_rate ?? "-"}</b></span>
          {Object.entries(stats.by_status).map(([k, v]) => <span key={k} className={`badge ${k}`}>{k} {v}</span>)}
        </div>
      )}

      <div className="card">
        <table>
          <thead><tr><th>File</th><th>Status</th><th>Stage</th><th>Progress</th><th></th></tr></thead>
          <tbody>
            {docs.map((d) => (
              <tr key={d.id}>
                <td><Link href={`/doc/${d.id}`}>{d.filename}</Link>
                  {d.error_code && <div className="err muted">{d.error_code}: {d.error_message.slice(0, 80)}</div>}
                  {d.warnings?.map((w, i) => <div key={i} className="muted">{w}</div>)}</td>
                <td><span className={`badge ${d.status}`}>{d.status}</span></td>
                <td>{d.stage}</td>
                <td><div className="bar"><div style={{ width: `${d.progress}%` }} /></div></td>
                <td>{d.status === "FAILED" && (
                  <button onClick={async () => { await api(`/api/documents/${d.id}/reprocess/`, { method: "POST" }); load(); }}>
                    Reprocess</button>)}</td>
              </tr>
            ))}
            {!docs.length && <tr><td colSpan="5" className="muted">No documents yet.</td></tr>}
          </tbody>
        </table>
      </div>
    </>
  );
}

export default function Home() {
  const [authed, setAuthed] = useState(null);
  useEffect(() => setAuthed(!!getToken()), []);
  if (authed === null) return null;
  return authed ? <Dashboard /> : <Login onDone={() => setAuthed(true)} />;
}

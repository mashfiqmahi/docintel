"use client";
import { useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";

export default function Search() {
  const [q, setQ] = useState("");
  const [mode, setMode] = useState("hybrid");
  const [res, setRes] = useState(null);
  const [err, setErr] = useState("");

  const go = async (e) => {
    e.preventDefault();
    setErr("");
    try { setRes((await api(`/api/search/?q=${encodeURIComponent(q)}&mode=${mode}`)).results); }
    catch (x) { setErr(x.message); }
  };

  return (
    <div className="card">
      <form className="row" onSubmit={go}>
        <input style={{ flex: 1 }} placeholder="Search supplier, invoice number, text..." value={q} onChange={(e) => setQ(e.target.value)} />
        <select value={mode} onChange={(e) => setMode(e.target.value)}>
          <option value="hybrid">Hybrid</option><option value="keyword">Keyword</option><option value="semantic">Semantic</option>
        </select>
        <button disabled={!q.trim()}>Search</button>
      </form>
      {err && <div className="err">{err}</div>}
      {res && (
        <table style={{ marginTop: 12 }}>
          <tbody>
            {res.map((d) => (
              <tr key={d.id}><td><Link href={`/doc/${d.id}`}>{d.filename}</Link></td>
                <td><span className={`badge ${d.status}`}>{d.status}</span></td><td className="muted">score {d.score}</td></tr>
            ))}
            {!res.length && <tr><td className="muted">No matches.</td></tr>}
          </tbody>
        </table>
      )}
    </div>
  );
}

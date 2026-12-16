"use client";
import { useEffect, useState, useCallback } from "react";
import { useParams } from "next/navigation";
import { api } from "@/lib/api";
import { Suspense } from "react";

const FIELDS = ["invoice_number", "invoice_date", "supplier_name", "customer_name",
                "subtotal", "tax", "total", "currency"];
const cls = (c) => (c >= 0.9 ? "conf-hi" : c >= 0.7 ? "conf-mid" : "conf-lo");

export default function DetailInner() {
  const { id } = useParams();
  const [doc, setDoc] = useState(null);
  const [segs, setSegs] = useState([]);
  const [seg, setSeg] = useState(0);
  const [edits, setEdits] = useState({});
  const [msg, setMsg] = useState("");

  const load = useCallback(async () => {
    try {
      setDoc(await api(`/api/documents/${id}/`));
      setSegs(await api(`/api/documents/${id}/result/`));
    } catch (e) { setMsg(e.message); }
  }, [id]);

  useEffect(() => {
    load();
    const t = setInterval(() => { if (!doc || ["UPLOADED", "PROCESSING"].includes(doc.status)) load(); }, 3000);
    return () => clearInterval(t);
  }, [load, doc?.status]);

  const save = async () => {
    try {
      const r = await api(`/api/documents/${id}/result/`, { method: "PATCH", json: { segment: segs[seg].segment, fields: edits } });
      setSegs(r); setEdits({}); setMsg("Saved. Validation re-run.");
      setDoc(await api(`/api/documents/${id}/`));
    } catch (e) { setMsg(e.message); }
  };

  if (!doc) return <div className="muted">{msg || "Loading..."}</div>;
  const r = segs[seg];

  return (
    <>
      <div className="card">
        <h3>{doc.filename} <span className={`badge ${doc.status}`}>{doc.status}</span></h3>
        <div className="muted">{doc.kind} - {doc.page_count} pages - stage {doc.stage} ({doc.progress}%)</div>
        {doc.error_code && <div className="err">{doc.error_code}: {doc.error_message}</div>}
      </div>

      {!r && <div className="card muted">
        {doc.kind === "spreadsheet" ? "Spreadsheets are ledgers used for reconciliation, so there are no invoice fields."
          : "No extraction results yet."}</div>}

      {r && (
        <>
          {segs.length > 1 && (
            <div className="card row">
              <span>Invoice segment:</span>
              <select value={seg} onChange={(e) => { setSeg(+e.target.value); setEdits({}); }}>
                {segs.map((s, i) => <option key={i} value={i}>
                  #{s.segment + 1} (pages {s.pages[0]}-{s.pages[1]}){s.needs_review ? " - review" : ""}</option>)}
              </select>
            </div>
          )}

          <div className="card">
            <h3>Extracted fields {r.is_corrected && <span className="muted">(corrected, v{r.version})</span>}</h3>
            {r.error && <div className="err">Extraction error: {r.error}</div>}
            <div className="grid">
              {FIELDS.map((f) => {
                const fd = r.data[f] || {};
                const issue = r.issues.some((i) => i.field === f && i.severity === "error");
                return [
                  <label key={f + "l"}>{f}</label>,
                  <div key={f + "i"}>
                    <input style={{ width: "100%", borderColor: issue ? "#c62828" : undefined }}
                      placeholder={fd.flag ? `not trusted: ${fd.flag}` : "missing"}
                      value={edits[f] ?? fd.value ?? ""}
                      onChange={(e) => setEdits({ ...edits, [f]: e.target.value })} />
                    {fd.evidence && <div className="muted">evidence: {fd.evidence}</div>}
                  </div>,
                  <span key={f + "c"} className={cls(fd.confidence ?? 0)}>{Math.round((fd.confidence ?? 0) * 100)}%</span>,
                ];
              })}
            </div>
            <div className="row" style={{ marginTop: 12 }}>
              <button disabled={!Object.keys(edits).length} onClick={save}>Save corrections</button>
              {msg && <span className="muted">{msg}</span>}
            </div>
          </div>

          <div className="card">
            <h3>Line items</h3>
            <table>
              <thead><tr><th>Description</th><th>Qty</th><th>Unit price</th><th>Amount</th><th></th></tr></thead>
              <tbody>
                {(r.data.line_items || []).map((it, i) => (
                  <tr key={i}><td>{it.description}</td><td>{it.qty}</td><td>{it.unit_price}</td><td>{it.amount}</td>
                    <td className="err">{(it.flags || []).join(", ")}</td></tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="card">
            <h3>Validation</h3>
            {r.issues.length === 0 && <div className="muted">No issues.</div>}
            {r.issues.map((i, k) => (
              <div key={k} className={`issue ${i.severity}`}><b>{i.code}</b> {i.field && `(${i.field})`}: {i.message}</div>
            ))}
            {r.reconciliation.map((c, k) => (
              <div key={k} className="muted">Reconciliation {c.kind}: <b>{c.status}</b> {c.differences.length > 0 && JSON.stringify(c.differences)}</div>
            ))}
          </div>

          {r.corrections.length > 0 && (
            <div className="card">
              <h3>Correction history</h3>
              {r.corrections.map((c, k) => (
                <div key={k} className="muted">{new Date(c.at).toLocaleString()} - {c.field}: {c.old || "empty"} to {c.new}</div>
              ))}
            </div>
          )}
        </>
      )}
    </>
  );
}


function Detail() {
  return <Suspense fallback={<div className="muted">Loading...</div>}><DetailInner /></Suspense>;
}
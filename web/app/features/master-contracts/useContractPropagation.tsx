"use client";

import { useState, useEffect } from "react";
import styles from "./MasterContractsModule.module.css";

type Preview = {
  token: string; count: number; skipped: number;
  items: { isrc: string; title: string; closed: boolean; reason?: string }[];
};

export function useContractPropagation(number: number | null | undefined, draft: unknown, saving: boolean) {
  const [mode, setMode] = useState("only");
  const [month, setMonth] = useState("");
  const [review, setReview] = useState<{ key: string; preview: Preview }>();
  const key = JSON.stringify([draft, mode, month]);
  const preview = review?.key === key ? review.preview : undefined;
  const bulk = !!number && mode !== "only";
  useEffect(() => { setMode("only"); setReview(undefined); setMonth(""); }, [number]);

  async function submit(path: string, contract: object) {
    const response = await fetch(bulk ? "/api/master-contract-propagation" : path, {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(bulk ? { contract, mode, month: mode === "month" ? month : null, token: preview?.token } : contract),
    });
    const data = await response.json();
    setReview(undefined);
    if (!response.ok) throw new Error(typeof data.error === "string" ? data.error : "Revisá los datos del contrato.");
    if (bulk && !preview) {
      if (!data.preview?.token) throw new Error("No se pudo verificar la vista previa.");
      setReview({ key, preview: data.preview });
      return null;
    }
    setMode("only");
    return data;
  }

  const fields = number ? <fieldset disabled={saving} style={{ border: "1px solid #667b7880", borderRadius: 8, padding: 14 }}>
    <legend>Aplicación de la nueva versión</legend>
    <label>¿Qué querés actualizar?
      <select value={mode} onChange={event => { setMode(event.target.value); setReview(undefined); }}>
        <option value="only">Solo el contrato · conservar las fichas actuales</option>
        <option value="history">Fichas vinculadas · desde el inicio de cada vigencia</option>
        <option value="month">Fichas vinculadas · desde un mes de statement</option>
      </select>
    </label>
    {mode === "month" && <label>Primer mes con el nuevo reparto<input type="month" required value={month}
      onChange={event => { setMonth(event.target.value); setReview(undefined); }} /></label>}
    {bulk && <p>Se incluyen las fichas cerradas. Se mantienen sus cuentas y límites de vigencia. Los repartos particulares y las revisiones pendientes quedan para revisión individual.</p>}
    {preview && <div role="status">
      <strong>{preview.count} fichas a actualizar · {preview.skipped} sin cambios</strong>
      <p>Todavía no se guardó ningún cambio.</p>
      {[true, false].map(skip => {
        const rows = preview.items.filter(item => !!item.reason === skip);
        return rows.length > 0 && <details key={String(skip)} open={skip}>
          <summary>{skip ? "Sin cambios y motivos" : "Fichas a actualizar"} ({rows.length})</summary>
          <ul style={{ maxHeight: 210, overflow: "auto" }}>{rows.map(item =>
            <li key={item.isrc}>{item.title} · {item.isrc} · {item.closed ? "cerrada" : "abierta"} {item.reason && " — " + item.reason}</li>)}</ul>
        </details>;
      })}
    </div>}
  </fieldset> : null;
  return { fields, submit, label: bulk ? preview ? `Confirmar y actualizar ${preview.count} fichas` : "Revisar fichas vinculadas" : null,
    blocked: bulk && preview?.count === 0 };
}

export function savedMessage(data: { number?: number; propagation?: Preview }) {
  const p = data.propagation;
  return `Contrato ${data.number ?? ""} guardado. ` + (p ? `${p.count} fichas actualizadas y ${p.skipped} sin cambios.` : "Las fichas existentes conservan su reparto.");
}

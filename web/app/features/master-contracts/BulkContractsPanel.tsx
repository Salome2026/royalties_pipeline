"use client";

import { useEffect, useRef, useState } from "react";
import { ArrowLeft } from "lucide-react";
import type { ContractDetail, ContractItem, Split } from "./MasterContractsModule";
import { pendingAssociationCodes, type Association } from "./associationLogic";
import { agreementAllocation, beneficiaryKey, contractErrors, repartition, type MasterAgreement } from "./contractLogic";
import { applyContractModel, applyArtistToDetail, closingErrors, detailAgreements, matchingModelPeriods, modelErrors, participantDifference, participantSignature, type ContractModel } from "./bulkContractLogic";
import { MasterAgreementsEditor } from "./MasterAgreementsEditor";
import { DistributionContractPicker } from "./DistributionContractPicker";
import { PoolsAllocationEditor } from "./PoolsAllocationEditor";
import { ArtistContractsPanel } from "./ArtistContractsPanel";
import type { ArtistContractModel } from "./artistContractModelLogic";
import { ArtistContractModelPicker } from "./ArtistContractModelPicker";
import styles from "./MasterContractsModule.module.css";

type Selection = { index: number; from: string; until: string; accepted: boolean; enabled: boolean };
type Review = { detail: ContractDetail; split: Split; pending: number | null; reason: string; error: string };
type Result = { isrc: string; title: string; state: "closed" | "open" | "error"; message: string };
async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, { cache: "no-store", ...init });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || `Error ${response.status}`);
  return body as T;
}
const endpoint = (isrc: string) => `/api/master-contracts/${encodeURIComponent(isrc)}`;
async function mapLimited<T, U>(items: T[], fn: (item: T) => Promise<U>): Promise<U[]> {
  const output = new Array<U>(items.length); let index = 0;
  await Promise.all(Array.from({ length: Math.min(3, items.length) }, async () => {
    while (index < items.length) { const i = index++; output[i] = await fn(items[i]); }
  }));
  return output;
}

export function BulkContractsPanel({ items, canApprove, onBack, onOpen }: {
  items: ContractItem[]; canApprove: boolean; onBack: () => void; onOpen: (isrc: string) => void;
}) {
  const [details, setDetails] = useState<ContractDetail[]>([]);
  const [loadErrors, setLoadErrors] = useState<string[]>([]);
  const [modelIsrc, setModelIsrc] = useState("");
  const [modelIndex, setModelIndex] = useState(0);
  const [choice, setChoice] = useState<"define" | "existing" | "artist" | null>(null);
  const [artistModelNumber, setArtistModelNumber] = useState("");
  const [definedModel, setDefinedModel] = useState<ContractDetail | null>(null);
  const [closedModels, setClosedModels] = useState<ContractModel[]>([]);
  const [modelsLoaded, setModelsLoaded] = useState(false);
  const [editorOpen, setEditorOpen] = useState<string | null>(null);
  const [editingArtist, setEditingArtist] = useState<string | null>(null);
  const [selection, setSelection] = useState<Record<string, Selection>>({});
  const [reviews, setReviews] = useState<Review[] | null>(null);
  const [results, setResults] = useState<Result[] | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [progress, setProgress] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const mounted = useRef(true);
  const saving = useRef(false);
  useEffect(() => {
    mounted.current = true;
    void mapLimited(items, async (item) => {
      try { return { detail: await request<ContractDetail>(`${endpoint(item.isrc)}?include_income=false`), error: "" }; }
      catch (e) { return { detail: null, error: `${item.title}: ${e instanceof Error ? e.message : "No se pudo cargar"}` }; }
    }).then((loaded) => {
      if (!mounted.current) return;
      const data = loaded.flatMap((r) => r.detail ? [r.detail] : []);
      setDetails(data); setLoadErrors(loaded.flatMap((r) => r.error ? [r.error] : []));
      setSelection(Object.fromEntries(data.map((d) => { const a = detailAgreements(d)[0]; return [d.isrc,
        { index: 0, from: a.effective_from || "", until: a.effective_until || "", accepted: false, enabled: !d.closed }]; })));
      setBusy(false);
    });
    return () => { mounted.current = false; };
    // The selected page is fixed for the lifetime of this panel.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    if (!busy || !saving.current) return;
    const block = (event: BeforeUnloadEvent) => { event.preventDefault(); };
    window.addEventListener("beforeunload", block);
    return () => window.removeEventListener("beforeunload", block);
  }, [busy]);
  const targets = details.filter((d) => selection[d.isrc]?.enabled && !d.closed);
  const signature = targets.length ? participantSignature(targets[0], selection[targets[0].isrc].index) : "";
  const mixedParticipants = targets.some((d) => participantSignature(d, selection[d.isrc].index) !== signature);
  const artistModels = details[0]?.artist_contract_templates || [];
  const artistModel = artistModels.find(model => model.number === Number(artistModelNumber));
  const artistReference = artistModel && targets[0] ? { ...targets[0], split: { ...targets[0].split,
    agreements: [artistModel.agreement] } } : null;
  const mixedBlocked = mixedParticipants && choice !== "artist";
  const model = choice === "artist" ? artistReference : choice === "define" ? definedModel : closedModels.find((d) => d.isrc === modelIsrc);
  const source = model ? detailAgreements(model)[modelIndex] : undefined;
  const sourceErrors = model ? [...modelErrors(model, modelIndex, choice !== "existing"),
    ...(choice === "existing" && !matchingModelPeriods(model, signature).includes(modelIndex) ? ["Elegí de nuevo un contrato compatible con los participantes seleccionados."] : [])] : [];
  const preview = model && source ? repartition(source, agreementAllocation(source, model.split)) : null;
  function update(isrc: string, patch: Partial<Selection>) {
    setSelection((value) => ({ ...value, [isrc]: { ...value[isrc], ...patch } })); setReviews(null); setConfirmed(false);
  }
  function defineContract() {
    if (!targets.length || mixedParticipants || busy) return;
    const reference = targets[0], index = selection[reference.isrc].index;
    const agreement = { ...structuredClone(detailAgreements(reference)[index]),
      effective_from: selection[reference.isrc].from || null, effective_until: selection[reference.isrc].until || null };
    setDefinedModel({ ...structuredClone(reference), split: { ...structuredClone(reference.split), agreements: [agreement] } });
    setChoice("define"); setModelIndex(0); setEditorOpen(agreement.id); setReviews(null); setConfirmed(false); setError("");
  }
  function editModel(agreement: MasterAgreement) {
    if (!definedModel) return;
    const previous = detailAgreements(definedModel)[0];
    setDefinedModel({ ...definedModel, split: { ...definedModel.split, agreements: [agreement] } });
    // Dates edited in the reference's contract apply only to that reference.
    if (previous.effective_from !== agreement.effective_from || previous.effective_until !== agreement.effective_until)
      update(definedModel.isrc, { from: agreement.effective_from || "", until: agreement.effective_until || "" });
    else { setReviews(null); setConfirmed(false); }
  }
  async function findModels() {
    if (!signature || mixedParticipants || busy) return;
    setChoice("existing"); setBusy(true); setError(""); setModelsLoaded(false); setReviews(null); setConfirmed(false); setModelIsrc(""); setClosedModels([]);
    try {
      const loaded = await request<{ items: ContractModel[] }>("/api/master-contract-models");
      const matches = loaded.items.filter((d) => matchingModelPeriods(d, signature).length > 0);
      setClosedModels(matches); setModelsLoaded(true);
      if (matches.length) { setModelIsrc(matches[0].isrc); setModelIndex(matchingModelPeriods(matches[0], signature)[0]); }
    } catch (e) { setError(e instanceof Error ? e.message : "No se pudieron cargar los contratos cerrados. Volvé a intentar."); }
    finally { setBusy(false); }
  }
  async function prepare() {
    if (!model || sourceErrors.length || mixedBlocked || busy) return;
    setBusy(true); setError(""); setReviews(null); setConfirmed(false);
    try {
      const targets = details.filter((d) => selection[d.isrc]?.enabled && !d.closed);
      if (!targets.length) throw new Error("Seleccioná al menos un tema para aplicar el contrato.");
      const rows = await mapLimited(targets, async (detail): Promise<Review> => {
        const s = selection[detail.isrc], diff = participantDifference(model, modelIndex, detail, s.index);
        const split = choice === "artist" && artistModel ? applyArtistToDetail(artistModel, detail, s) :
          applyContractModel(model, modelIndex, detail, s.index, s.from || null, s.until || null);
        const errors = contractErrors(split.agreements || [], split);
        if (source?.allocation_model === "pools" && !detail.pool_contracts_supported) errors.push("Volvé a abrir la ficha: falta confirmar la compatibilidad del servicio.");
        if (source?.distribution_recipients != null && !detail.distribution_recipients_supported) errors.push("El servicio todavía no admite los destinatarios de este modelo.");
        if (choice !== "artist" && diff.missing.length) errors.push(`Faltan participantes: ${diff.missing.join(", ")}. Revisá este tema individualmente.`);
        if (choice !== "artist" && diff.extra.length && !s.accepted) errors.push("Confirmá los participantes distintos antes de aplicar.");
        if (choice === "artist" && artistModel) {
          const known = JSON.parse(participantSignature(detail, s.index)) as string[];
          if (!known.includes(beneficiaryKey(artistModel.artist_name))) errors.push("El artista del modelo no figura en este tema.");
          if ((artistModel.catalog_from || artistModel.catalog_until) && !s.accepted)
            errors.push("Confirmá que el lanzamiento corresponde al período de este contrato.");
        }
        if (errors.length) return { detail, split, pending: null, reason: "", error: errors.join(" ") };
        try {
          const a = await request<{ items: Association[]; version: number }>(`${endpoint(detail.isrc)}/associations?include_income=false`);
          if (a.version !== detail.version) return { detail, split, pending: null, reason: "", error: "La ficha cambió. Volvé al catálogo y prepará una nueva selección." };
          const pending = pendingAssociationCodes(a.items, detail.split.code_association_overrides || []).length;
          const reason = [...closingErrors(split), ...(pending ? [`${pending} códigos por validar`] : [])].join(" · ");
          return { detail, split, pending, reason, error: "" };
        } catch {
          return { detail, split, pending: null, reason: "No se pudieron verificar los códigos; se guardará abierto.", error: "" };
        }
      });
      setReviews(rows);
    } catch (e) { setError(e instanceof Error ? e.message : "No se pudo preparar la selección."); }
    finally { setBusy(false); }
  }
  async function apply(closeEligible: boolean) {
    if (!model || !reviews || !confirmed || saving.current || busy) return;
    saving.current = true; setBusy(true); setError(""); const done: Result[] = [];
    try {
      if (choice === "artist" && artistModel) {
        const current = await request<{ items: ArtistContractModel[] }>("/api/master-contract-templates");
        if (!current.items.some(item => item.number === artistModel.number && item.version === artistModel.version))
          throw new Error("El contrato de artista cambió. Volvé a preparar la selección.");
      } else {
        const current = await request<ContractDetail>(`${endpoint(model.isrc)}?include_income=false`);
        if (current.version !== model.version) throw new Error("El modelo cambió desde la revisión. Volvé a preparar la selección.");
        if (choice === "existing" && (!current.closed || !matchingModelPeriods(current, signature).includes(modelIndex))) throw new Error("El modelo ya no es un contrato cerrado compatible. Volvé a elegirlo.");
      }
      for (const row of reviews) {
        setProgress(`${done.length + 1} de ${reviews.length}: ${row.detail.title}`);
        if (row.error) { done.push({ isrc: row.detail.isrc, title: row.detail.title, state: "error", message: row.error }); continue; }
        const closed = closeEligible && canApprove && row.pending === 0 && !row.reason;
        const save = (close: boolean) => request<{ closed: boolean }>(endpoint(row.detail.isrc), {
          method: "PUT", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ split: row.split, closed: close, expected_version: row.detail.version,
            complete_association_review: false }),
        });
        try {
          let saved: { closed: boolean }; let reason = row.reason;
          try { saved = await save(closed); }
          catch (original) {
            if (!closed) throw original;
            // New evidence can arrive after preview. Only downgrade closure when that is the confirmed cause.
            const now = await request<{ items: Association[]; version: number }>(`${endpoint(row.detail.isrc)}/associations?include_income=false`);
            if (now.version !== row.detail.version || !pendingAssociationCodes(now.items, row.detail.split.code_association_overrides || []).length) throw original;
            saved = await save(false); reason = "Aparecieron códigos por validar después de la revisión.";
          }
          done.push({ isrc: row.detail.isrc, title: row.detail.title, state: saved.closed ? "closed" : "open", message: saved.closed ? "Contrato aplicado y cerrado" : reason || "Contrato aplicado; guardado abierto" });
        } catch (e) { done.push({ isrc: row.detail.isrc, title: row.detail.title, state: "error", message: e instanceof Error ? e.message : "No se pudo guardar" }); }
        setResults([...done]);
      }
      setResults([...done]);
    } catch (e) { setError(e instanceof Error ? e.message : "No se pudo aplicar el contrato."); }
    finally { saving.current = false; setBusy(false); setProgress(""); }
  }
  return <section className={styles.workspace} aria-label="Aplicar contrato a seleccionados">
    <button type="button" className={styles.secondaryButton} disabled={busy} onClick={onBack}><ArrowLeft size={16} />Volver al catálogo</button>
    <div className={styles.heading}><h1>Aplicar contrato a seleccionados</h1></div>
    <p className={styles.auditLine}>Definí un contrato para el grupo o elegí uno cerrado con los mismos participantes. Revisá las vigencias de cada tema antes de confirmar.</p>
    {error && <p className={styles.warning} role="alert">{error}</p>}
    {loadErrors.map((e) => <p key={e} className={styles.warning}>{e}</p>)}
    <p role="status" aria-live="polite">{progress || (busy ? "Cargando y verificando contratos…" : "")}</p>
    {results ? <>
      {!busy && <p role="status">{results.filter((r) => r.state !== "error").length} contratos aplicados: {results.filter((r) => r.state === "closed").length} cerrados y {results.filter((r) => r.state === "open").length} abiertos. {results.filter((r) => r.state === "error").length} sin aplicar.</p>}
      <div className={styles.tableWrap}><table className={styles.table}><thead><tr><th>Tema</th><th>ISRC</th><th>Resultado</th></tr></thead><tbody>{results.map((r) => <tr key={r.isrc}><td><button className={styles.titleButton} disabled={busy} onClick={() => onOpen(r.isrc)}>{r.title}</button></td><td>{r.isrc}</td><td>{r.message}</td></tr>)}</tbody></table></div>
    </> : <>
      <div className={styles.bulkToolbar}>
        <button className={styles.primaryButton} disabled={busy || !targets.length || mixedParticipants} onClick={defineContract}>Definir contrato</button>
        <button className={styles.secondaryButton} disabled={busy || !targets.length || mixedParticipants} onClick={() => void findModels()}>Usar uno existente</button>
        {!!artistModels.length && <button className={styles.secondaryButton} disabled={busy || !targets.length} onClick={() => {
          setChoice("artist"); setModelIndex(0); setReviews(null); setConfirmed(false);
        }}>Aplicar contrato de artista</button>}
      </div>
      {mixedBlocked && <p className={styles.warning} role="alert">La selección mezcla participantes distintos. Ajustá el grupo para copiar una ficha completa, o aplicá un contrato de artista conservando los invitados.</p>}
      {choice === "artist" && <div className={styles.band}><label>Contrato de artista<select value={artistModelNumber} disabled={busy} onChange={event => {
        setArtistModelNumber(event.target.value); setReviews(null); setConfirmed(false);
      }}><option value="">Elegir contrato</option>{artistModels.map(item => <option key={item.number} value={item.number}>{item.number} · {item.artist_name} · {item.sublabel}</option>)}</select></label>
        <p className={styles.fieldHint}>Los invitados de cada tema se conservan. Sus participaciones quedan pendientes de confirmar. Cada tema conserva sus vigencias, notas y asociaciones.</p>
      </div>}
      {choice === "existing" && !busy && modelsLoaded && !closedModels.length && <p className={styles.warning}>No hay contratos cerrados con exactamente los mismos participantes. Podés elegir «Definir contrato».</p>}
      {choice === "existing" && closedModels.length > 0 && <div className={styles.agreementFields}>
        <label>Contrato cerrado compatible<select value={modelIsrc} disabled={busy} onChange={(e) => { const next = closedModels.find((d) => d.isrc === e.target.value)!; setModelIsrc(next.isrc); setModelIndex(matchingModelPeriods(next, signature)[0]); setReviews(null); setConfirmed(false); }}>{closedModels.map((d) => <option key={d.isrc} value={d.isrc}>{d.title} · {d.isrc}</option>)}</select></label>
        {model && <label>Período del contrato modelo<select value={modelIndex} disabled={busy} onChange={(e) => { setModelIndex(Number(e.target.value)); setReviews(null); setConfirmed(false); }}>{matchingModelPeriods(model, signature).map((i) => { const a = detailAgreements(model)[i]; return <option key={a.id} value={i}>{a.label || `Contrato ${i + 1}`} · {a.effective_from || "Sin fecha"} a {a.effective_until || "actual"}</option>; })}</select></label>}
      </div>}
      {choice === "define" && definedModel && source && <section className={styles.band}>
        <div className={styles.sectionHeading}><h2>Contrato para el grupo</h2><span>Referencia: {definedModel.title}</span></div>
        <p className={styles.auditLine}>Configurá el contrato una vez. Los códigos pendientes de esta referencia no afectan el cierre de los demás temas.</p>
        <MasterAgreementsEditor agreements={[source]} fallbackAllocation={definedModel.split} canEdit={!busy} canAdd={false}
          artistOptions={definedModel.artist_suggestions.artists} firstStatementDate={definedModel.first_statement_date}
          openId={editorOpen} onOpenChange={setEditorOpen} onChange={(agreements) => editModel(agreements[0])} />
        {editorOpen && <>
          <ArtistContractModelPicker agreement={source} allocation={agreementAllocation(source, definedModel.split)}
            models={definedModel.artist_contract_templates || []} catalogArtists={definedModel.artist_suggestions.artists} canEdit={!busy} onChange={editModel} />
          {source?.commercialization === "distribution" && <DistributionContractPicker key={source.id}
            agreement={source} allocation={agreementAllocation(source, definedModel.split)} contracts={definedModel.distribution_contracts || []}
            canEdit={!busy} onChange={editModel} />}
          <PoolsAllocationEditor agreement={source} allocation={agreementAllocation(source, definedModel.split)} canEdit={!busy}
            distributionRecipientsSupported={definedModel.distribution_recipients_supported === true}
            artistOptions={[...new Set([...definedModel.artist_suggestions.artists, ...definedModel.artist_contracts.map((c) => c.artist_name)])]}
            artistContracts={definedModel.artist_contracts} onChange={editModel} onEditArtist={setEditingArtist}
            artistModels={definedModel.artist_contract_links_supported ? definedModel.artist_contract_templates : []} />
        </>}
      </section>}
      {model && sourceErrors.length > 0 && <p className={styles.warning}>{sourceErrors.join(" ")}</p>}
      {preview && <div className={styles.bulkPreview}><strong>Reparto que se aplicará · {source?.commercialization === "master" ? "Master" : "Distribución"}</strong>{preview.map((r) => <span key={r.artist}>{r.artist}: {r.percent.toLocaleString("es-AR", { maximumFractionDigits: 4 })}%</span>)}</div>}
      <div className={styles.tableWrap}><table className={`${styles.table} ${styles.bulkTable}`}><thead><tr><th>Aplicar</th><th>Tema / ISRC</th><th>Contrato a reemplazar</th><th>Vigencia desde</th><th>Hasta</th><th>Revisión</th></tr></thead><tbody>
        {details.map((d) => { const s = selection[d.isrc]; if (!s) return null; const diff = model ? participantDifference(model, modelIndex, d, s.index) : { missing: [], extra: [] }; const review = reviews?.find((r) => r.detail.isrc === d.isrc);
          return <tr key={d.isrc}><td><input aria-label={`Aplicar a ${d.title}`} type="checkbox" checked={s.enabled} disabled={busy || d.closed} onChange={(e) => update(d.isrc, { enabled: e.target.checked })} /></td>
            <td>{d.title}<small>{d.isrc}{d.closed ? " · Ya está cerrado: no se modificará" : d.version ? " · Reemplaza el reparto guardado del período elegido" : " · Sin reparto guardado"}</small></td>
            <td><select aria-label={`Contrato de ${d.title}`} disabled={busy} value={s.index} onChange={(e) => { const index = Number(e.target.value), a = detailAgreements(d)[index]; update(d.isrc, { index, from: a.effective_from || "", until: a.effective_until || "", accepted: false }); }}>{detailAgreements(d).map((a, i) => <option key={a.id} value={i}>{a.label || `Contrato ${i + 1}`}</option>)}</select>{detailAgreements(d).length > 1 && <small>Los otros períodos se conservan.</small>}</td>
            <td><input aria-label={`Vigente desde ${d.title}`} type="date" value={s.from.length === 7 ? `${s.from}-01` : s.from} disabled={busy} onChange={(e) => update(d.isrc, { from: e.target.value })} /></td>
            <td><input aria-label={`Vigente hasta ${d.title}`} type="date" value={s.until.length === 7 ? `${s.until}-${new Date(Number(s.until.slice(0, 4)), Number(s.until.slice(5, 7)), 0).getDate()}` : s.until} disabled={busy} onChange={(e) => update(d.isrc, { until: e.target.value })} /></td>
            <td>{choice !== "artist" && diff.missing.length > 0 && <small className={styles.warning}>Faltan en el modelo: {diff.missing.join(", ")}. Revisar individualmente.</small>}{choice !== "artist" && diff.extra.length > 0 && <label><input type="checkbox" checked={s.accepted} disabled={busy} onChange={(e) => update(d.isrc, { accepted: e.target.checked })} />Confirmo agregar: {diff.extra.join(", ")}</label>}
              {choice === "artist" && (artistModel?.catalog_from || artistModel?.catalog_until) && <label><input type="checkbox" checked={s.accepted} disabled={busy} onChange={e => update(d.isrc, { accepted: e.target.checked })} />Confirmo lanzamiento entre {artistModel.catalog_from || "el inicio"} y {artistModel.catalog_until || "la actualidad"}.</label>}
              {review && <small>{review.error || review.reason || "Listo para guardar y cerrar"}</small>}</td>
          </tr>;
        })}
      </tbody></table></div>
      <div className={styles.bulkToolbar}><button className={styles.secondaryButton} disabled={busy || !model || !!sourceErrors.length || mixedBlocked} onClick={() => void prepare()}>Revisar aplicación a los seleccionados</button>
        {reviews && <><label><input type="checkbox" checked={confirmed} disabled={busy} onChange={(e) => setConfirmed(e.target.checked)} />Confirmo el reparto y las vigencias de los temas seleccionados.</label>
          <button className={styles.secondaryButton} disabled={busy || !confirmed || reviews.every((r) => !!r.error)} onClick={() => void apply(false)}>Guardar abiertos</button>
          {canApprove && <button className={styles.primaryButton} disabled={busy || !confirmed || reviews.every((r) => !!r.error)} onClick={() => void apply(true)}>Guardar y cerrar los completos</button>}</>}
      </div>
    </>}
    {editingArtist && model && <div className={styles.modalBackdrop}><div className={styles.artistModal} role="dialog" aria-modal="true" aria-label={`Contrato de ${editingArtist}`}>
      <ArtistContractsPanel canEdit={!busy} initialArtist={editingArtist} onBack={() => setEditingArtist(null)}
        onMessage={(message) => { if (message?.type === "error") setError(message.text); }}
        onSaved={(contracts) => { if (definedModel) setDefinedModel({ ...definedModel, artist_contracts: contracts }); setEditingArtist(null); setReviews(null); setConfirmed(false); }} />
    </div></div>}
  </section>;
}

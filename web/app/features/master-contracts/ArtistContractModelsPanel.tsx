"use client";

import { useEffect, useState, type FormEvent } from "react";
import { ArrowLeft, Plus } from "lucide-react";
import { PoolsAllocationEditor } from "./PoolsAllocationEditor";
import { ContractConditionsEditor } from "./ContractConditionsEditor";
import { beneficiaryKey, contractErrors, repartition, type MasterAgreement } from "./contractLogic";
import type { ArtistContractModel } from "./artistContractModelLogic";
import type { ContractConditions } from "./distributionContractLogic";
import styles from "./MasterContractsModule.module.css";

type Draft = ContractConditions & { number: number | null; version: number; artist_name: string;
  name: string; notes: string; is_default: boolean; agreement: MasterAgreement };
function blank(artist = ""): Draft {
  return { number: null, version: 0, artist_name: artist, name: "", notes: "", is_default: false,
    agreement: { id: "principal", label: "Contrato del artista", commercialization: "master", allocation_model: "pools",
      contract_kind: "project", owners: [{ name: "Indyana", percent: null }], owner_split_mode: "percent",
      master_pool_percent: null, effective_from: null, effective_until: null,
      allocation: { principal: artist, principal_percent: null, indyana_percent: null, participants: [],
        principal_rule: { treatment: "direct" }, apply_guest_contracts: false } } };
}
function fromModel(model: ArtistContractModel): Draft {
  return { ...structuredClone(model), name: model.sublabel };
}

export function ArtistContractModelsPanel({ canEdit, onBack, onMessage, initialArtist, onSaved }: {
  canEdit: boolean; onBack: () => void; initialArtist?: string;
  onMessage: (message: { type: "ok" | "error"; text: string } | null) => void;
  onSaved?: (models: ArtistContractModel[]) => void;
}) {
  const [models, setModels] = useState<ArtistContractModel[]>([]);
  const [draft, setDraft] = useState(() => blank(initialArtist));
  const [query, setQuery] = useState(initialArtist || "");
  const [loaded, setLoaded] = useState(false);
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    let active = true;
    fetch("/api/master-contract-templates", { cache: "no-store" }).then(async response => {
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "No se pudieron cargar los modelos.");
      if (active) { setModels(data.items.filter((item: ArtistContractModel) => item.template_type === "artist")); setLoaded(true); }
    }).catch(error => onMessage({ type: "error", text: error.message }));
    return () => { active = false; };
  }, [onMessage]);
  const allocation = draft.agreement.allocation!;
  const selected = models.find(model => model.number === draft.number);
  const changed = JSON.stringify(draft) !== JSON.stringify(selected ? fromModel(selected) : blank(initialArtist));
  const errors = contractErrors([draft.agreement], allocation);
  const preview = repartition(draft.agreement, allocation);
  if (!preview) errors.push("Completá las bolsas, titulares y participaciones; el reparto debe sumar 100%.");
  if (draft.source_accounts && !draft.source_accounts.length) errors.push("Seleccioná el alcance del contrato.");
  function leave(action: () => void) {
    if (!changed || window.confirm("Hay cambios sin guardar. ¿Continuar?")) action();
  }
  async function save(event: FormEvent) {
    event.preventDefault();
    if (!loaded || saving || !canEdit || errors.length) return;
    setSaving(true);
    try {
      const response = await fetch("/api/master-contract-templates", { method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...draft, agreement: { ...draft.agreement, source_accounts: draft.source_accounts }, expected_version: draft.version }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "No se pudo guardar el contrato.");
      const updated = [...models.filter(model => model.number !== data.number), data].sort((a, b) => a.number - b.number);
      setModels(updated);
      setDraft(fromModel(data));
      onMessage({ type: "ok", text: `Contrato de artista ${data.number} guardado. Ya podés aplicarlo a las fichas.` });
      onSaved?.(updated);
    } catch (error) { onMessage({ type: "error", text: error instanceof Error ? error.message : "No se pudo guardar." }); }
    finally { setSaving(false); }
  }
  return <section className={styles.workspace}>
    <header className={styles.detailHeader}>
      <button className={styles.iconButton} disabled={saving} aria-label="Volver a contratos de artistas" onClick={() => leave(onBack)}><ArrowLeft size={19} /></button>
      <div className={styles.heading}><span>Contratos de artistas</span><h1>Master y participaciones</h1></div>
    </header>
    <div className={styles.artistLayout}>
      <div className={styles.artistList}>
        <div className={styles.artistListTools}>
          <input aria-label="Buscar contrato de artista" value={query} onChange={event => setQuery(event.target.value)} placeholder="Artista, contrato o número" />
          {canEdit && <button className={styles.iconButton} disabled={saving} aria-label="Nuevo modelo de artista" onClick={() => leave(() => setDraft(blank(initialArtist)))}><Plus size={18} /></button>}
        </div>
        {models.filter(model => beneficiaryKey(`${model.number} ${model.label} ${model.sublabel}`).includes(beneficiaryKey(query))).map(model =>
          <button key={model.number} className={`${styles.artistRow} ${draft.number === model.number ? styles.artistRowSelected : ""}`} disabled={saving}
            onClick={() => leave(() => setDraft(fromModel(model)))}>
            <span><strong>{model.number} · {model.artist_name}</strong><small>{model.sublabel}{model.is_default ? " · Habitual" : ""}</small></span>
          </button>)}
        {loaded && !models.length && <p className={styles.artistEmpty}>Todavía no hay contratos de master y participaciones.</p>}
      </div>
      <form className={styles.artistForm} onSubmit={save}>
        <div className={styles.sectionHeading}><h2>{draft.number ? `Contrato ${draft.number}` : "Nuevo contrato de artista"}</h2><span>{draft.version ? `Versión ${draft.version}` : "Número al guardar"}</span></div>
        <div className={styles.artistFormFields}>
          <label>Artista<input required disabled={!canEdit || saving} value={draft.artist_name} maxLength={200} onChange={event =>
            setDraft({ ...draft, artist_name: event.target.value, agreement: { ...draft.agreement,
              allocation: { ...allocation, principal: event.target.value } } })} /></label>
          <label>Nombre del contrato<input required disabled={!canEdit || saving} maxLength={200} value={draft.name}
            onChange={event => setDraft({ ...draft, name: event.target.value })} /></label>
        </div>
        <p className={styles.fieldHint}>Este modelo completa las bolsas y los titulares. La vigencia y los códigos se revisan en la ficha de cada tema.</p>
        <PoolsAllocationEditor agreement={draft.agreement} allocation={allocation} canEdit={canEdit && !saving}
          artistOptions={[draft.artist_name]} artistContracts={[]} distributionRecipientsSupported
          onChange={agreement => setDraft({ ...draft, agreement })} />
        <ContractConditionsEditor value={draft} onChange={patch => setDraft({ ...draft, ...patch })} disabled={!canEdit || saving} catalogConditions />
        <label className={styles.checkboxLine}><input type="checkbox" checked={draft.is_default} disabled={!canEdit || saving}
          onChange={event => setDraft({ ...draft, is_default: event.target.checked })} /><span>Usar como propuesta habitual para nuevas obras del artista</span></label>
        <label className={styles.notesLabel}>Notas<textarea disabled={!canEdit || saving} maxLength={3000} value={draft.notes} onChange={event => setDraft({ ...draft, notes: event.target.value })} /></label>
        {preview && <div className={styles.previewRows}>{preview.map(row => <div key={beneficiaryKey(row.artist)}><span>{row.artist}</span><strong>{row.percent.toLocaleString("es-AR", { maximumFractionDigits: 4 })}%</strong></div>)}</div>}
        {changed && errors.map(error => <p key={error} className={styles.warning}>{error}</p>)}
        {canEdit && <button className={styles.primaryButton} type="submit" disabled={!loaded || saving || !changed || errors.length > 0}>{saving ? "Guardando…" : "Guardar contrato de artista"}</button>}
      </form>
    </div>
  </section>;
}

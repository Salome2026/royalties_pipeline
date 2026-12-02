"use client";

import { useEffect, useState, type FormEvent } from "react";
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

export function ArtistContractModelEditor({ model, initialArtist, canEdit, onMessage, onSaved, onDirtyChange, onSavingChange, saveLabel }: {
  model?: ArtistContractModel; initialArtist?: string; canEdit: boolean;
  onMessage: (message: { type: "ok" | "error"; text: string } | null) => void;
  onSaved: (model: ArtistContractModel) => void;
  onDirtyChange: (changed: boolean) => void; onSavingChange: (saving: boolean) => void;
  saveLabel?: string;
}) {
  const [draft, setDraft] = useState(() => model ? fromModel(model) : blank(initialArtist));
  const [saving, setSaving] = useState(false);
  const allocation = draft.agreement.allocation!;
  const changed = JSON.stringify(draft) !== JSON.stringify(model ? fromModel(model) : blank(initialArtist));
  useEffect(() => onDirtyChange(changed), [changed, onDirtyChange]);
  useEffect(() => onSavingChange(saving), [saving, onSavingChange]);
  const errors = contractErrors([draft.agreement], allocation);
  const preview = repartition(draft.agreement, allocation);
  if (!preview) errors.push("Completá las bolsas, titulares y participaciones; el reparto debe sumar 100%.");
  if (draft.source_accounts && !draft.source_accounts.length) errors.push("Seleccioná el alcance del contrato.");
  async function save(event: FormEvent) {
    event.preventDefault();
    if (saving || !canEdit || errors.length) return;
    setSaving(true);
    try {
      const response = await fetch("/api/master-contract-templates", { method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...draft, agreement: { ...draft.agreement, source_accounts: draft.source_accounts }, expected_version: draft.version }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "No se pudo guardar el contrato.");
      setDraft(fromModel(data));
      onSaved(data);
      onMessage({ type: "ok", text: `Contrato de artista ${data.number} guardado. Ya podés aplicarlo a las fichas.` });
    } catch (error) { onMessage({ type: "error", text: error instanceof Error ? error.message : "No se pudo guardar." }); }
    finally { setSaving(false); }
  }
  return <form className={styles.artistForm} onSubmit={save}>
    <div className={styles.sectionHeading}><h2>{draft.number ? `Contrato ${draft.number} · ${draft.artist_name}` : "Nuevo contrato de artista"}</h2><span>{draft.version ? `Versión ${draft.version}` : "Número al guardar"}</span></div>
    <div className={styles.artistFormFields}>
      <label>Artista<input required disabled={!canEdit || saving} value={draft.artist_name} maxLength={200} onChange={event =>
        setDraft({ ...draft, artist_name: event.target.value, agreement: { ...draft.agreement,
          allocation: { ...allocation, principal: event.target.value } } })} /></label>
      <label>Nombre del contrato<input required disabled={!canEdit || saving} maxLength={200} value={draft.name}
        onChange={event => setDraft({ ...draft, name: event.target.value })} /></label>
    </div>
    <p className={styles.fieldHint}>Este contrato completa las bolsas y los titulares. La vigencia y los códigos se revisan en la ficha de cada tema.</p>
    <PoolsAllocationEditor agreement={draft.agreement} allocation={allocation} canEdit={canEdit && !saving}
      artistOptions={[draft.artist_name]} artistContracts={[]} distributionRecipientsSupported
      onChange={agreement => setDraft({ ...draft, agreement })} />
    <ContractConditionsEditor value={draft} onChange={patch => setDraft({ ...draft, ...patch })} disabled={!canEdit || saving} catalogConditions />
    <label className={styles.checkboxLine}><input type="checkbox" checked={draft.is_default} disabled={!canEdit || saving}
      onChange={event => setDraft({ ...draft, is_default: event.target.checked })} /><span>Usar como propuesta habitual para nuevas obras del artista</span></label>
    <label className={styles.notesLabel}>Notas<textarea disabled={!canEdit || saving} maxLength={3000} value={draft.notes} onChange={event => setDraft({ ...draft, notes: event.target.value })} /></label>
    {preview && <div className={styles.previewRows}>{preview.map(row => <div key={beneficiaryKey(row.artist)}><span>{row.artist}</span><strong>{row.percent.toLocaleString("es-AR", { maximumFractionDigits: 4 })}%</strong></div>)}</div>}
    {changed && errors.map(error => <p key={error} className={styles.warning}>{error}</p>)}
    {canEdit && <button className={styles.primaryButton} type="submit" disabled={saving || !changed || errors.length > 0}>{saving ? "Guardando…" : saveLabel || "Guardar contrato de artista"}</button>}
  </form>;
}

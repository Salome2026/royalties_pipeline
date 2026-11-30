"use client";

import { useEffect, useState } from "react";
import { artistModelBeneficiaries, artistModelParticipationRule, participationModelError, type ArtistContractModel } from "./artistContractModelLogic";
import { beneficiaryKey, type MasterAgreement, type ParticipationRule } from "./contractLogic";
import styles from "./MasterContractsModule.module.css";

export function ArtistParticipationContractPicker({ artist, agreement, rule, models, canEdit, onChange }: {
  artist: string; agreement: MasterAgreement; rule: ParticipationRule; models: ArtistContractModel[];
  canEdit: boolean; onChange: (rule: ParticipationRule) => void;
}) {
  const [number, setNumber] = useState(String(rule.contract_number || ""));
  useEffect(() => setNumber(String(rule.contract_number || "")), [artist, rule.contract_number]);
  const available = models.filter(model => beneficiaryKey(model.artist_name) === beneficiaryKey(artist));
  const selected = available.find(model => model.number === Number(number)) || (available.length === 1 ? available[0] : undefined);
  if (!available.length) return null;
  const error = selected ? participationModelError(selected, artist, agreement) : null;
  const beneficiaries = selected ? artistModelBeneficiaries(selected) : null;
  const applied = selected && rule.contract_number === selected.number && rule.contract_version === selected.version;
  return <div className={styles.ruleReference}>
    <label className={styles.conditionField}>Contrato para esta participación<select disabled={!canEdit} value={selected?.number || ""}
      onChange={event => setNumber(event.target.value)}>
      <option value="">Elegir contrato de artista</option>
      {available.map(model => <option key={model.number} value={model.number}>{model.number} · {model.artist_name} · {model.sublabel}</option>)}
    </select></label>
    {beneficiaries && <span>Sobre la participación de {artist}: {beneficiaries.map(row => `${row.name} ${row.percent?.toLocaleString("es-AR", { maximumFractionDigits: 4 })}%`).join(" · ")}</span>}
    {error && <small className={styles.warning}>{error}</small>}
    {selected && canEdit && !applied && <button type="button" className={styles.secondaryButton} disabled={!!error} onClick={() => {
      if ((selected.catalog_from || selected.catalog_until) && !window.confirm(`Este contrato corresponde a lanzamientos entre ${selected.catalog_from || "el inicio"} y ${selected.catalog_until || "la actualidad"}. ¿Confirmás que corresponde a esta obra?`)) return;
      onChange(artistModelParticipationRule(selected, artist, agreement));
    }}>Aplicar a esta participación</button>}
  </div>;
}

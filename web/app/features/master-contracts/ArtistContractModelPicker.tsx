"use client";

import { useEffect, useState } from "react";
import { applyArtistContractModel, type ArtistContractModel } from "./artistContractModelLogic";
import { beneficiaryKey, type Allocation, type MasterAgreement } from "./contractLogic";
import styles from "./MasterContractsModule.module.css";

export function ArtistContractModelPicker({ agreement, allocation, models, catalogArtists, canEdit, onChange }: {
  agreement: MasterAgreement; allocation: Allocation; models: ArtistContractModel[];
  catalogArtists: string[]; canEdit: boolean; onChange: (agreement: MasterAgreement) => void;
}) {
  const [number, setNumber] = useState(String(agreement.contract_number || ""));
  useEffect(() => { setNumber(String(agreement.contract_number || "")); }, [agreement.id, agreement.contract_number]);
  const names = new Set([allocation.principal, ...catalogArtists].map(beneficiaryKey));
  const available = models.filter(model => names.has(beneficiaryKey(model.artist_name)));
  const selected = available.find(model => model.number === Number(number));
  if (!available.length && !agreement.contract_number) return null;
  return <div className={styles.band}>
    <label className={styles.conditionField}>Contrato del artista para completar esta ficha<select value={number} disabled={!canEdit} onChange={event => setNumber(event.target.value)}>
      <option value="">Elegir contrato de artista</option>
      {available.map(model => <option key={model.number} value={model.number}>{model.number} · {model.artist_name} · {model.sublabel}</option>)}
    </select></label>
    {selected && (selected.catalog_from || selected.catalog_until) && <p className={styles.fieldHint}>Lanzamientos entre {selected.catalog_from || "el inicio"} y {selected.catalog_until || "la actualidad"}. Verificá la fecha de la obra original, incluso si migró de distribuidora.</p>}
    {selected && <button type="button" className={styles.secondaryButton} disabled={!canEdit}
      onClick={() => {
        if ((selected.catalog_from || selected.catalog_until) && !window.confirm("¿Confirmás que la fecha de lanzamiento de la obra original corresponde a las condiciones de este contrato?")) return;
        onChange(applyArtistContractModel(selected, agreement, allocation, catalogArtists));
      }}>Aplicar contrato del artista</button>}
    {agreement.contract_number && <p className={styles.fieldHint}>Contrato aplicado {agreement.contract_number} · versión {agreement.contract_version}.
      {canEdit && <button type="button" className={styles.isrcButton} onClick={() => onChange({ ...agreement, contract_number: undefined,
        contract_version: undefined })}> Desvincular y conservar los datos</button>}
    </p>}
  </div>;
}

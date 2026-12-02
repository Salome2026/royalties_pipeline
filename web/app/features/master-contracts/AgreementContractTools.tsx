"use client";

import { useState, type ReactNode } from "react";
import type { Allocation, MasterAgreement } from "./contractLogic";
import { ArtistContractModelPicker } from "./ArtistContractModelPicker";
import type { ArtistContractModel } from "./artistContractModelLogic";
import { DistributionContractPicker } from "./DistributionContractPicker";
import type { DistributionContract } from "./distributionContractLogic";
import styles from "./MasterContractsModule.module.css";

export function AgreementContractTools({ agreement, allocation, models, contracts, catalogArtists, canEdit, legacyArtist, onArtistChange, onDistributionChange, onCreate }: {
  agreement: MasterAgreement; allocation: Allocation; models: ArtistContractModel[]; contracts: DistributionContract[];
  catalogArtists: string[]; canEdit: boolean; legacyArtist?: ReactNode;
  onArtistChange: (agreement: MasterAgreement) => void; onDistributionChange: (agreement: MasterAgreement) => void;
  onCreate?: (kind: "distribution" | "artist") => void;
}) {
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState(agreement.contract_number ? "artist" : agreement.commercialization === "distribution" || (agreement.commercialization === "pending" && contracts.length) ? "distribution" : "artist");
  const number = agreement.contract_number || agreement.distribution_contract_number;
  const version = agreement.contract_number ? agreement.contract_version : agreement.distribution_contract_version;
  return <div className={styles.contractTools}>
    <span className={styles.contractToolsLabel}>Contrato aplicado</span>
    <div className={styles.appliedContractLine}>
      <strong>{number ? `${number} · versión ${version}` : "Carga manual"}</strong>
      {canEdit && <button type="button" className={styles.textAction} aria-expanded={open} aria-controls={`contract-tools-${agreement.id}`}
        onClick={() => setOpen(value => !value)}>{open ? "Ocultar opciones" : number ? "Cambiar contrato aplicado" : "Usar contrato guardado"}</button>}
    </div>
    {open && <div id={`contract-tools-${agreement.id}`} className={styles.contractToolsPanel}>
      <label className={styles.conditionField}>Tipo de contrato guardado<select value={kind} onChange={event => setKind(event.target.value)}>
        <option value="distribution">Distribución</option><option value="artist">Artista</option>
      </select></label>
      <p className={styles.fieldHint}>El contrato cargará su configuración en este acuerdo. Revisá el reparto antes de guardar. También podés completar todos los campos a mano.</p>
      {kind === "distribution" ? <DistributionContractPicker agreement={agreement} allocation={allocation} contracts={contracts}
        canEdit={canEdit} onChange={next => { onDistributionChange(next); setOpen(false); }} /> : <>
        <ArtistContractModelPicker agreement={agreement} allocation={allocation} models={models} catalogArtists={catalogArtists}
          canEdit={canEdit} onChange={next => { onArtistChange(next); setOpen(false); }} />
        {legacyArtist}
      </>}
      {onCreate && canEdit && <button type="button" className={styles.secondaryButton} onClick={() => onCreate(kind as "distribution" | "artist")}>Crear contrato de {kind === "distribution" ? "distribución" : "artista"} y usarlo</button>}
    </div>}
  </div>;
}

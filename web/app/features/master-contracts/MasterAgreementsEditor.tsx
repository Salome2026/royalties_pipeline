"use client";

import { ChevronDown, Plus, Trash2 } from "lucide-react";
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import styles from "./MasterContractsModule.module.css";
import { agreementAllocation, nextAgreementStart, periodBoundary, poolAgreement, type Allocation, type MasterAgreement } from "./contractLogic";
import { ContractConditionsEditor } from "./ContractConditionsEditor";
import { agreementHeading, agreementSummary } from "./agreementPresentation";
import { prepareAgreementChange } from "./agreementChangeLogic";
import type { SourceAccount } from "./contractLogic";
export type { MasterAgreement } from "./contractLogic";

export type MasterOwner = { name: string; percent: number | null };

type LegacySplit = {
  master_type: string;
  other_master_artist?: string | null;
  effective_from: string | null;
};

const numberOrNull = (value: string) => value.trim() === "" ? null : Number(value);

export function visibleAgreements(agreements: MasterAgreement[] | undefined, split: LegacySplit, firstStatementDate: string | null): MasterAgreement[] {
  if (agreements?.length) return agreements;
  const kind = split.master_type;
  const isDistribution = kind === "distribution" || kind === "distribution_mawz";
  const isMaster = ["indyana_master", "mawz_master", "indyana_and_other", "mawz_and_other"].includes(kind);
  const primary = kind.startsWith("mawz") || kind === "distribution_mawz" ? "Mawz" : "Indyana";
  return [{
    id: "principal", label: "Contrato principal",
    commercialization: isDistribution ? "distribution" : isMaster ? "master" : "pending",
    owners: isMaster ? [
      { name: primary, percent: null },
      ...((kind === "indyana_and_other" || kind === "mawz_and_other") && split.other_master_artist
        ? [{ name: split.other_master_artist, percent: null }] : []),
    ] : [],
    effective_from: split.effective_from || firstStatementDate,
    effective_until: null,
  }];
}

export function MasterAgreementsEditor({ agreements, fallbackAllocation, canEdit, artistOptions, firstStatementDate, openId, onOpenChange, onChange, canAdd = true, showConditions = true, songLayout = false, allowHistoryStart = false, renderContractTools, renderContent }: {
  agreements: MasterAgreement[];
  fallbackAllocation: Allocation;
  canEdit: boolean;
  artistOptions: string[];
  firstStatementDate: string | null;
  openId: string | null;
  onOpenChange: (id: string | null) => void;
  onChange: (agreements: MasterAgreement[]) => void;
  canAdd?: boolean;
  showConditions?: boolean;
  songLayout?: boolean;
  allowHistoryStart?: boolean;
  renderContractTools?: (agreement: MasterAgreement) => ReactNode;
  renderContent?: (agreement: MasterAgreement) => ReactNode;
}) {
  const [adding, setAdding] = useState(false);
  const [purpose, setPurpose] = useState<"account" | "date">("account");
  const [baseId, setBaseId] = useState("");
  const [from, setFrom] = useState("");
  const [newAccounts, setNewAccounts] = useState<SourceAccount[] | null>([]);
  const [copyTerms, setCopyTerms] = useState(false);
  const [addError, setAddError] = useState("");
  const openingToggle = useRef<HTMLButtonElement | null>(null);

  useLayoutEffect(() => {
    const toggle = openingToggle.current;
    openingToggle.current = null;
    // Collapsing the previous agreement moves this header above the viewport.
    // Position the chosen agreement after that layout change, before painting.
    if (toggle?.isConnected && toggle.getAttribute("aria-expanded") === "true") {
      toggle.scrollIntoView({ block: "start", behavior: "instant" });
    }
  }, [openId]);

  function update(index: number, patch: Partial<MasterAgreement>) {
    onChange(agreements.map((item, position) => position === index ? { ...item, ...patch } : item));
  }

  function updateOwner(index: number, ownerIndex: number, patch: Partial<MasterOwner>) {
    update(index, { owners: agreements[index].owners.map((owner, position) => position === ownerIndex ? { ...owner, ...patch } : owner) });
  }

  function addAgreement() {
    if (agreements.length >= 20) return;
    const id = `contract-${crypto.randomUUID()}`;
    const previous = agreements.at(-1);
    const template = previous ? structuredClone(poolAgreement(previous, agreementAllocation(previous, fallbackAllocation))) : undefined;
    onChange([...agreements, {
      ...template,
      id, label: `Contrato ${agreements.length + 1}`, commercialization: template?.commercialization || "pending", owners: template?.owners || [],
      effective_from: nextAgreementStart(agreements), effective_until: null,
    }]);
    onOpenChange(id);
  }

  const ownerOptions = [...new Set(["Indyana", "Mawz", ...artistOptions])];

  return (
    <section className={songLayout ? styles.songAgreements : styles.band}>
      <div className={styles.agreementList}>
        {agreements.map((agreement, index) => {
          const open = agreement.id === openId;
          const ownerTotal = agreement.owners.reduce((sum, owner) => sum + (owner.percent || 0), 0);
          const heading = songLayout ? agreementHeading(agreement, index, agreements.length) : agreement.label || (index === 0 ? "Contrato principal" : `Contrato ${index + 1}`);
          return <section className={`${styles.agreementItem} ${songLayout ? styles.songAgreement : ""} ${open && songLayout ? styles.songAgreementOpen : ""}`} key={agreement.id} aria-label={heading}>
            <div className={styles.agreementRow}>
              <button type="button" className={styles.agreementToggle} aria-expanded={open} aria-controls={`agreement-${agreement.id}`} onClick={(event) => {
                openingToggle.current = open ? null : event.currentTarget;
                onOpenChange(open ? null : agreement.id);
              }}>
                <ChevronDown size={17} className={open ? styles.chevronOpen : ""} />
                {songLayout ? <div className={styles.agreementHeading}><strong>{heading}</strong><small>{agreementSummary(agreement)}</small></div> : <>
                  <strong>{heading}</strong>
                  <span>{agreement.commercialization === "master" ? "Master" : agreement.commercialization === "distribution" ? "Distribución" : "Por definir"}</span>
                </>}
              </button>
              {canEdit && canAdd && index === 0 && !songLayout && <button type="button" className={styles.iconButton} title="Agregar contrato" aria-label="Agregar contrato" disabled={agreements.length >= 20} onClick={addAgreement}><Plus size={18} /></button>}
              {canEdit && index > 0 && <button type="button" className={styles.iconButton} title={`Quitar ${agreement.label}`} aria-label={`Quitar ${agreement.label}`} onClick={() => {
                if (!window.confirm(`¿Quitar ${agreement.label}?`)) return;
                onChange(agreements.filter((_, position) => position !== index));
                if (open) onOpenChange(null);
              }}><Trash2 size={16} /></button>}
            </div>
            {open && <div className={styles.agreementBody} id={`agreement-${agreement.id}`}>
              <div className={`${styles.agreementFields} ${songLayout ? styles.songAgreementFields : ""}`}>
                {index > 0 && !songLayout && <label>Nombre del contrato<input disabled={!canEdit} maxLength={120} value={agreement.label} onChange={(event) => update(index, { label: event.target.value })} /></label>}
                <label>{songLayout ? "Cómo se reparte este tema" : "Comercialización"}
                  <select disabled={!canEdit} value={agreement.commercialization} onChange={(event) => {
                    const commercialization = event.target.value as MasterAgreement["commercialization"];
                    const allocation = agreementAllocation(agreement, fallbackAllocation);
                    const resetProject = commercialization === "distribution" && (allocation.principal_rule?.treatment === "project_owners" || allocation.participants.some((row) => row.rule?.treatment === "project_owners"));
                    if (resetProject && !window.confirm("En distribución, las participaciones entre socios pasarán a cobro directo. ¿Continuar?")) return;
                    update(index, { commercialization,
                      ...(commercialization !== agreement.commercialization ? { contract_number: undefined, contract_version: undefined,
                        distribution_recipients: undefined, distribution_contract_number: undefined, distribution_contract_version: undefined } : {}),
                      ...(resetProject ? { contract_kind: "simple", allocation: { ...allocation,
                        principal_rule: allocation.principal_rule?.treatment === "project_owners" ? { treatment: "direct" } : allocation.principal_rule,
                        participants: allocation.participants.map((row) => row.rule?.treatment === "project_owners" ? { ...row, rule: { treatment: "direct" } } : row),
                      } } : {}),
                      owners: commercialization === "master" ? agreement.owners.length ? agreement.owners : [{ name: agreement.company_name || "Indyana", percent: agreement.allocation_model === "pools" ? 100 : null }] : [] });
                  }}>
                    <option value="pending">Por definir</option>
                    <option value="distribution">Distribución</option>
                    <option value="master">Master</option>
                  </select>
                </label>
                {renderContractTools?.(agreement)}
                <label>Vigente desde
                  {(allowHistoryStart || agreement.effective_from_history) && <select disabled={!canEdit} value={agreement.effective_from_history ? "history" : "date"} onChange={event => update(index, { effective_from_history: event.target.value === "history", effective_from: null })}>
                    <option value="date">Desde una fecha</option><option value="history">Desde el comienzo del historial</option>
                  </select>}
                  {!agreement.effective_from_history && <input type="date" disabled={!canEdit} value={periodBoundary(agreement.effective_from) || ""} onInput={(event) => update(index, { effective_from: event.currentTarget.value || null, effective_from_history: false })} />}
                  {agreement.effective_from_history && <span className={styles.fieldHint}>Incluye todo el historial de las cuentas elegidas. No establece una fecha de firma.</span>}
                </label>
                <label>Vigente hasta
                  <input type="date" disabled={!canEdit} value={periodBoundary(agreement.effective_until, true) || ""} onInput={(event) => update(index, { effective_until: event.currentTarget.value || null })} />
                  {!agreement.effective_until && <span className={styles.fieldHint}>Actual</span>}
                </label>
              </div>
              {showConditions && <ContractConditionsEditor value={agreement} onChange={patch => update(index, patch)} disabled={!canEdit} compact={songLayout} />}
              {index === 0 && firstStatementDate && !songLayout && <p className={styles.fieldHint}>Primer statement registrado: {firstStatementDate}</p>}
              {songLayout && index > 0 && <details className={styles.agreementName}><summary>Nombre interno del acuerdo</summary><label className={styles.conditionField}>Nombre del contrato<input disabled={!canEdit} maxLength={120} value={agreement.label} onChange={event => update(index, { label: event.target.value })} /></label></details>}
              {agreement.commercialization === "master" && agreement.contract_kind === "project" && agreement.allocation_model !== "pools" && <div className={styles.ownerSection}>
                <div className={styles.sectionHeading}><h3>Titulares del master</h3><span>Total master {ownerTotal.toLocaleString("es-AR", { maximumFractionDigits: 2 })}%</span></div>
                {agreement.owners.map((owner, ownerIndex) => <div className={styles.ownerRow} key={ownerIndex}>
                  <label>Titular<input list={`master-owner-options-${agreement.id}`} disabled={!canEdit} value={owner.name} onChange={(event) => updateOwner(index, ownerIndex, { name: event.target.value })} placeholder="Indyana, Mawz u otro" /></label>
                  <label>Porcentaje<input type="number" min="0" max="100" step="0.01" inputMode="decimal" disabled={!canEdit} value={owner.percent ?? ""} onChange={(event) => updateOwner(index, ownerIndex, { percent: numberOrNull(event.target.value) })} /></label>
                  {canEdit && agreement.owners.length > 1 && <button type="button" className={styles.iconButton} title="Quitar titular" aria-label="Quitar titular" onClick={() => update(index, { owners: agreement.owners.filter((_, position) => position !== ownerIndex) })}><Trash2 size={16} /></button>}
                </div>)}
                <datalist id={`master-owner-options-${agreement.id}`}>{ownerOptions.map((name) => <option key={name} value={name} />)}</datalist>
                {canEdit && <button type="button" className={styles.addButton} disabled={agreement.owners.length >= 12} onClick={() => update(index, { owners: [...agreement.owners, { name: "", percent: null }] })}><Plus size={16} /> Agregar titular</button>}
              </div>}
              {renderContent?.(agreement)}
            </div>}
          </section>;
        })}
      </div>
      {songLayout && canEdit && canAdd && !adding && <button type="button" className={styles.textAction} disabled={agreements.length >= 20} onClick={() => {
        setAdding(true); setBaseId(openId || agreements[0]?.id || ""); setFrom(""); setNewAccounts([]); setCopyTerms(false); setAddError("");
      }}><Plus size={16} />Agregar otro acuerdo</button>}
      {songLayout && canEdit && adding && <section className={styles.newAgreementForm} aria-label="Preparar otro acuerdo">
        <h3>¿Para qué agregás otro acuerdo?</h3>
        <label className={styles.checkboxLine}><input type="radio" name="agreement-purpose" checked={purpose === "account"} onChange={() => setPurpose("account")} />Para otra distribuidora o cuenta</label>
        <label className={styles.checkboxLine}><input type="radio" name="agreement-purpose" checked={purpose === "date"} onChange={() => setPurpose("date")} />Para cambiar las condiciones desde una fecha</label>
        <label className={styles.conditionField}>Acuerdo de referencia<select value={baseId} onChange={event => setBaseId(event.target.value)}>{agreements.map((item, index) => <option key={item.id} value={item.id}>{agreementHeading(item, index, agreements.length)} · {agreementSummary(item)}</option>)}</select></label>
        <label className={styles.conditionField}>Nuevo acuerdo vigente desde<input type="date" value={from} onInput={event => setFrom(event.currentTarget.value)} /></label>
        <p className={styles.fieldHint}>{purpose === "date" ? "Se conservará el reparto anterior hasta el día previo y se usará el nuevo desde esta fecha, para las mismas cuentas." : "El acuerdo anterior conserva sus fechas y cuentas. Elegí el alcance del nuevo para evitar superposiciones."} La vigencia se evalúa por mes de statement.</p>
        {purpose === "account" && <ContractConditionsEditor value={{ source_accounts: newAccounts }} onChange={patch => setNewAccounts(patch.source_accounts ?? null)} />}
        <label className={styles.checkboxLine}><input type="checkbox" checked={copyTerms} onChange={event => setCopyTerms(event.target.checked)} />Copiar el reparto y el contrato del acuerdo de referencia</label>
        <p className={styles.fieldHint}>Si dejás esta opción vacía, podrás completar a mano o usar otro contrato guardado.</p>
        {addError && <p className={styles.warning} role="alert">{addError}</p>}
        <div className={styles.actions}><button type="button" className={styles.secondaryButton} onClick={() => setAdding(false)}>Cancelar</button>
          <button type="button" className={styles.primaryButton} disabled={!from || agreements.length >= 20} onClick={() => {
            try {
              const id = `contract-${crypto.randomUUID()}`;
              const next = prepareAgreementChange(agreements, fallbackAllocation, { id, baseId, purpose, from, sourceAccounts: newAccounts, copyTerms });
              onChange(next); onOpenChange(id); setAdding(false);
            } catch (error) { setAddError(error instanceof Error ? error.message : "Revisá los datos del nuevo acuerdo."); }
          }}>Preparar acuerdo</button></div>
      </section>}
    </section>
  );
}

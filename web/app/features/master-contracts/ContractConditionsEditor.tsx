"use client";

import { useEffect, useState } from "react";
import type { SourceAccount } from "./contractLogic";
import type { ContractConditions } from "./distributionContractLogic";
import styles from "./MasterContractsModule.module.css";
import { agreementScopeLabel } from "./agreementPresentation";

export function ContractConditionsEditor({ value, onChange, disabled = false, catalogConditions = false, compact = false }: {
  value: ContractConditions;
  onChange: (patch: Partial<ContractConditions>) => void;
  disabled?: boolean;
  catalogConditions?: boolean;
  compact?: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const [options, setOptions] = useState<SourceAccount[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    fetch("/api/master-contract-templates", { cache: "no-store" }).then(async response => {
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "No se pudieron cargar las distribuidoras/cuentas.");
      if (active) setOptions(data.source_accounts || []);
    }).catch(reason => { if (active) setError(reason.message); });
    return () => { active = false; };
  }, []);
  const pairs = value.source_accounts;
  const available = [...options];
  for (const pair of pairs || []) {
    if (!available.some(option => option.source === pair.source && option.account === pair.account)) available.push(pair);
  }
  function toggle(pair: SourceAccount, checked: boolean) {
    onChange({ source_accounts: checked ? [...(pairs || []), pair]
      : (pairs || []).filter(option => option.source !== pair.source || option.account !== pair.account) });
  }
  return <div className={compact ? styles.compactConditions : styles.band}>
    {compact && <div className={styles.scopeSummary}><span>Ingresos: <strong>{agreementScopeLabel(value)}</strong></span>
      <button type="button" className={styles.textAction} aria-expanded={expanded} onClick={() => setExpanded(value => !value)}>{expanded ? "Ocultar alcance" : "Cambiar alcance"}</button></div>}
    {(!compact || expanded) && <>
    <label className={styles.conditionField}>Ingresos alcanzados<select disabled={disabled} value={pairs ? "selected" : "all"}
      onChange={event => onChange({ source_accounts: event.target.value === "all" ? null : [] })}>
      <option value="all">Todas las distribuidoras y cuentas</option>
      <option value="selected">Distribuidoras y cuentas seleccionadas</option>
    </select></label>
    {pairs && <div className={styles.conditionOptions}>
      {available.map(pair => <label key={`${pair.source}/${pair.account}`} className={styles.checkboxLine}>
        <input type="checkbox" disabled={disabled}
          checked={pairs.some(option => option.source === pair.source && option.account === pair.account)}
          onChange={event => toggle(pair, event.target.checked)} />
        <span>{pair.source.toUpperCase()} / {pair.account.replaceAll("_", " ")}</span>
      </label>)}
      {!pairs.length && <p className={styles.warning}>Seleccioná al menos una distribuidora/cuenta.</p>}
      {error && <p className={styles.warning}>{error}</p>}
    </div>}
    </>}
    {catalogConditions && <details>
      <summary>Condiciones de lanzamiento del catálogo</summary>
      <div className={styles.agreementFields}>
        <label>Publicado desde<input type="date" disabled={disabled} value={value.catalog_from || ""}
          onChange={event => onChange({ catalog_from: event.target.value || null })} /></label>
        <label>Publicado hasta<input type="date" disabled={disabled} value={value.catalog_until || ""}
          onChange={event => onChange({ catalog_until: event.target.value || null })} /></label>
      </div>
      <p className={styles.fieldHint}>Estas condiciones orientan la aplicación al catálogo. Cada tema conserva la vigencia de su acuerdo.</p>
    </details>}
  </div>;
}

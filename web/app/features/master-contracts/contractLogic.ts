export type ContractBeneficiary = { name: string; percent: number | null };

export type ParticipationRule = {
  contract_number?: number | null;
  treatment: "direct" | "artist_contract" | "project_owners";
  retained_percent?: number | null;
  retained_recipient?: string;
  contract_artist?: string | null;
  contract_version?: number | null;
  beneficiaries?: ContractBeneficiary[] | null;
};

export type Participant = {
  artist: string;
  percent: number | null;
  internal_contract_indyana_percent: number | null;
  rule?: ParticipationRule | null;
};

export type Allocation = {
  principal: string;
  indyana_percent: number | null;
  principal_percent: number | null;
  apply_guest_contracts: boolean;
  participants: Participant[];
  catalog_participant_exclusions?: string[] | null;
  principal_rule?: ParticipationRule | null;
};

export type MasterAgreement = {
  contract_number?: number | null;
  contract_version?: number | null;
  source_accounts?: SourceAccount[] | null;
  distribution_contract_number?: number | null;
  distribution_contract_version?: number | null;
  id: string;
  label: string;
  commercialization: "pending" | "distribution" | "master";
  allocation_model?: "flat" | "pools";
  contract_kind?: "simple" | "project";
  master_pool_percent?: number | null;
  company_name?: string;
  distribution_recipients?: ContractBeneficiary[] | null;
  owner_split_mode?: "percent" | "equal";
  owners: Array<{ name: string; percent: number | null }>;
  effective_from: string | null;
  effective_from_history?: boolean;
  effective_until: string | null;
  allocation?: Allocation | null;
};

export type SourceAccount = { source: string; account: string };
export type StatementIncome = { statement_month: string; amount_usd: number; source?: string; account?: string };

export function incomeMatchesAgreement(agreement: MasterAgreement, income: StatementIncome): boolean {
  const pairs = agreement.source_accounts;
  return !pairs || pairs.some(pair => pair.source === income.source && pair.account === income.account);
}

export function agreementScopesOverlap(left: MasterAgreement, right: MasterAgreement): boolean {
  return !left.source_accounts || !right.source_accounts || left.source_accounts.some(pair =>
    right.source_accounts!.some(other => pair.source === other.source && pair.account === other.account));
}
export const tolerance = 0.0001;

export function agreementAllocation(agreement: MasterAgreement | undefined, fallback: Allocation): Allocation {
  return agreement?.allocation || {
    principal: fallback.principal, indyana_percent: fallback.indyana_percent,
    principal_percent: fallback.principal_percent, apply_guest_contracts: fallback.apply_guest_contracts,
    participants: fallback.participants,
    principal_rule: fallback.principal_rule,
    catalog_participant_exclusions: fallback.catalog_participant_exclusions,
  };
}

export function allocationTotals(agreement: MasterAgreement | undefined, allocation: Allocation) {
  const master = agreement?.allocation_model === "pools" ? agreement.master_pool_percent || 0
    : agreement?.commercialization === "master" ? agreement.owners.reduce((sum, owner) => sum + (owner.percent || 0), 0) : 0;
  const participation = (allocation.principal_percent || 0)
    + allocation.participants.reduce((sum, item) => sum + (item.percent || 0), 0)
    + (agreement?.commercialization === "master" || agreement?.allocation_model === "pools" ? 0 : allocation.indyana_percent || 0);
  return { master, participation, general: master + participation };
}

export const beneficiaryKey = (name: string) => name.normalize("NFD").replace(/[\u0300-\u036f]/g, "").trim().replace(/\s+/g, " ").toLowerCase();

export function participantExclusions(allocation: Allocation, previous: string, next: string, knownNames: string[]): string[] {
  const oldKey = beneficiaryKey(previous), newKey = beneficiaryKey(next);
  const excluded = (allocation.catalog_participant_exclusions || []).filter((name) => beneficiaryKey(name) !== newKey);
  if (oldKey && oldKey !== newKey && knownNames.some((name) => beneficiaryKey(name) === oldKey)
    && !excluded.some((name) => beneficiaryKey(name) === oldKey)) excluded.push(previous);
  return excluded;
}

export function beneficiaryErrors(items: ContractBeneficiary[], minimum = 2, maximum = 12): string[] {
  const names = items.map((item) => beneficiaryKey(item.name));
  if (items.length < minimum || items.length > maximum || names.some((name) => !name) || new Set(names).size !== names.length)
    return [minimum === 2 && maximum === 12 ? "Cada beneficiario debe tener un nombre único; se admiten entre dos y doce."
      : `Cada beneficiario debe tener un nombre único; se admiten entre ${minimum} y ${maximum}.`];
  if (items.some((item) => item.percent === null || !Number.isFinite(item.percent) || item.percent < 0 || item.percent > 100))
    return ["Completá los porcentajes de los beneficiarios entre 0 y 100."];
  return Math.abs(items.reduce((sum, item) => sum + (item.percent || 0), 0) - 100) > tolerance
    ? ["Los beneficiarios del contrato deben sumar 100%."] : [];
}

export function ownershipTotal(agreement: MasterAgreement): number {
  return agreement.owner_split_mode === "equal" && agreement.owners.length ? 100
    : agreement.owners.reduce((sum, owner) => sum + (owner.percent || 0), 0);
}

export function distributionRecipients(agreement: MasterAgreement): ContractBeneficiary[] {
  const rows = agreement.distribution_recipients;
  if (rows == null) return [{ name: agreement.company_name ?? "Indyana", percent: agreement.master_pool_percent ?? null }];
  return rows.length === 1 ? [{ name: rows[0].name, percent: agreement.master_pool_percent ?? null }] : rows;
}

export function withDistributionRecipients(agreement: MasterAgreement, rows: ContractBeneficiary[]): MasterAgreement {
  if (rows.length === 1) return { ...agreement, company_name: rows[0].name, distribution_recipients: undefined };
  return { ...agreement, distribution_recipients: rows };
}

export function distributionRecipientErrors(agreement: MasterAgreement, complete = false): string[] {
  if (agreement.distribution_recipients == null) return [];
  if (agreement.commercialization !== "distribution" || agreement.allocation_model !== "pools")
    return ["Los destinatarios multiples corresponden a distribucion con reparto inicial."];
  const rows = distributionRecipients(agreement), pool = agreement.master_pool_percent;
  if (pool != null && (!Number.isFinite(pool) || pool < 0 || pool > 100))
    return ["El porcentaje de comercializacion debe estar entre 0 y 100."];
  if (rows.length < 1 || rows.length > 12) return ["Se admiten entre uno y doce destinatarios de distribucion."];
  const names = rows.map(row => beneficiaryKey(row.name)).filter(Boolean);
  if (new Set(names).size !== names.length) return ["Hay destinatarios de distribucion repetidos."];
  if (rows.some(row => row.percent != null && (!Number.isFinite(row.percent) || row.percent < 0 || row.percent > 100)))
    return ["Los porcentajes de los destinatarios deben estar entre 0 y 100."];
  const total = rows.reduce((sum, row) => sum + (row.percent || 0), 0);
  if (pool != null && total > pool + tolerance) return ["Los destinatarios superan el porcentaje de comercializacion."];
  if (complete && (rows.some(row => !row.name.trim() || row.percent == null) || pool == null || Math.abs(total - pool) > tolerance))
    return ["Completa los destinatarios; sus porcentajes deben sumar exactamente el porcentaje de comercializacion."];
  return [];
}

export function poolAgreement(agreement: MasterAgreement, allocation: Allocation): MasterAgreement {
  if (agreement.allocation_model === "pools") return agreement;
  const pool = agreement.commercialization === "master"
    ? agreement.owners.reduce((sum, owner) => sum + (owner.percent || 0), 0) : allocation.indyana_percent;
  return {
    ...agreement, allocation_model: "pools", contract_kind: "simple", master_pool_percent: pool,
    company_name: "Indyana", owner_split_mode: "percent",
    // Legacy owners held points of total income; convert only on explicit operator action.
    owners: agreement.owners.map((owner) => ({ ...owner, percent: owner.percent === null ? null
      : pool ? owner.percent * 100 / pool : agreement.owners.length === 1 ? 100 : null })),
    allocation: { ...allocation, principal_rule: { treatment: "direct" }, participants: allocation.participants.map((item) => ({
      ...item, rule: allocation.apply_guest_contracts && item.internal_contract_indyana_percent !== null
        ? { treatment: "artist_contract", retained_percent: item.internal_contract_indyana_percent, retained_recipient: "Indyana" }
        : { treatment: "direct" },
    })) },
  };
}

export function periodBoundary(value: string | null, end = false): string | null {
  if (!value || !/^\d{4}-(0[1-9]|1[0-2])(?:-\d{2})?$/.test(value)) return null;
  const [year, month, day] = value.split("-").map(Number);
  const date = new Date(0);
  date.setUTCFullYear(year, month - 1, day || 1);
  date.setUTCHours(0, 0, 0, 0);
  if (value.length === 7 && end) date.setUTCMonth(month, 0);
  const normalized = date.toISOString().slice(0, 10);
  return (value.length === 7 ? normalized.slice(0, 7) : normalized) === value ? normalized : null;
}

export function nextAgreementStart(agreements: MasterAgreement[]): string | null {
  if (agreements.some((item) => !item.effective_until)) return null;
  const ends = agreements.map((item) => periodBoundary(item.effective_until, true));
  if (ends.some((value) => !value)) return null;
  const last = ends.filter((value): value is string => !!value).sort().at(-1);
  if (!last) return null;
  const date = new Date(`${last}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + 1);
  return date.toISOString().slice(0, 10);
}

export function contractErrors(agreements: MasterAgreement[], fallback: Allocation): string[] {
  const errors: string[] = [];
  const intervals: Array<{ start: string; end: string; label: string; agreement: MasterAgreement }> = [];
  for (const agreement of agreements) {
    const label = agreement.label || "Contrato";
    errors.push(...distributionRecipientErrors(agreement).map(error => `${label}: ${error}`));
    const start = agreement.effective_from_history ? "0001-01-01" : periodBoundary(agreement.effective_from);
    if (agreement.effective_from_history && agreement.effective_from) errors.push(`${label}: elegí desde el comienzo del historial o desde una fecha, no ambos.`);
    const end = periodBoundary(agreement.effective_until, true);
    if ((agreement.effective_from && !start) || (agreement.effective_until && !end)) errors.push(`${label}: fecha inválida.`);
    if (start && end && start > end) errors.push(`${label}: Hasta es anterior a Desde.`);
    if (start) intervals.push({ start, end: end || "9999-12-31", label, agreement });
    if (agreement.source_accounts && (!agreement.source_accounts.length || agreement.source_accounts.length > 200
      || agreement.source_accounts.some(pair => !/^[a-z0-9_-]{1,100}$/.test(pair.source) || !/^[a-z0-9_-]{1,100}$/.test(pair.account))
      || new Set(agreement.source_accounts.map(pair => `${pair.source}/${pair.account}`)).size !== agreement.source_accounts.length))
      errors.push(`${label}: completá la distribuidora y la cuenta del alcance.`);
    const allocation = agreementAllocation(agreement, fallback);
    const values = [allocation.principal_percent, ...allocation.participants.flatMap((item) => [item.percent, item.internal_contract_indyana_percent]),
      ...(agreement.commercialization === "master" ? agreement.owners.map((owner) => owner.percent) : [allocation.indyana_percent]),
      ...(agreement.allocation_model === "pools" ? [agreement.master_pool_percent ?? null, allocation.principal_rule?.retained_percent ?? null,
        ...allocation.participants.map((item) => item.rule?.retained_percent ?? null)] : [])];
    if (values.some((value) => value !== null && (!Number.isFinite(value) || value < 0 || value > 100))) errors.push(`${label}: los porcentajes deben estar entre 0 y 100.`);
    const total = allocationTotals(agreement, allocation).general;
    if (total > 100 + tolerance) errors.push(`${label}: master y participaciones suman ${total.toLocaleString("es-AR", { maximumFractionDigits: 2 })}%; no pueden superar 100%.`);
    if (agreement.allocation_model === "pools") {
      if (agreement.commercialization === "master" && ownershipTotal(agreement) > 100 + tolerance) errors.push(`${label}: los titulares de la bolsa master superan 100%.`);
      const ownerKeys = agreement.owners.map((item) => beneficiaryKey(item.name)).filter(Boolean);
      if (new Set(ownerKeys).size !== ownerKeys.length) errors.push(`${label}: hay titulares repetidos.`);
      const rows = [{ artist: allocation.principal, rule: allocation.principal_rule }, ...allocation.participants];
      for (const row of rows) {
        if (row.rule?.treatment === "artist_contract" && row.rule.beneficiaries != null) {
          errors.push(...beneficiaryErrors(row.rule.beneficiaries, row.rule.contract_number ? 1 : 2, row.rule.contract_number ? 23 : 12).map((error) => `${label}: ${error}`));
          if (!row.rule.beneficiaries.some((item) => beneficiaryKey(item.name) === beneficiaryKey(row.artist)))
            errors.push(`${label}: el artista debe estar incluido en su contrato.`);
        }
      }
      const keys = rows.map((item) => beneficiaryKey(item.artist)).filter(Boolean);
      if (new Set(keys).size !== keys.length) errors.push(`${label}: hay participantes repetidos.`);
      if (rows.some((row) => row.rule?.treatment === "project_owners")
        && (agreement.commercialization === "distribution" || agreement.contract_kind !== "project")) errors.push(`${label}: el reparto entre socios requiere un proyecto con master.`);
    }
  }
  intervals.sort((a, b) => a.start.localeCompare(b.start));
  for (let index = 0; index < intervals.length; index++) {
    for (const previous of intervals.slice(0, index)) {
      if (intervals[index].start <= previous.end && agreementScopesOverlap(previous.agreement, intervals[index].agreement))
        errors.push(`${previous.label} y ${intervals[index].label}: las vigencias se superponen para la misma distribuidora/cuenta.`);
    }
  }
  return errors;
}

export function agreementIncome(agreement: MasterAgreement | undefined, income: StatementIncome[], today: string): number | null {
  const start = agreement?.effective_from_history ? "0001-01-01" : periodBoundary(agreement?.effective_from || null);
  const end = agreement?.effective_until ? periodBoundary(agreement.effective_until, true) : today;
  if (!start || !end || start > end) return null;
  // Statements are monthly in the published mart and use the first day as their canonical date.
  return income.reduce((sum, item) => {
    const date = `${item.statement_month}-01`;
    return sum + (date >= start && date <= end && (!agreement || incomeMatchesAgreement(agreement, item)) ? item.amount_usd : 0);
  }, 0);
}

export type PreviewRow = { artist: string; percent: number; amount: number; origins: Array<{ label: string; percent: number }> };

export function previewAllocation(agreement: MasterAgreement, allocation: Allocation, amount: number): PreviewRow[] | null {
  const shares = repartition(agreement, allocation);
  return shares ? assignAmounts(shares.map(row => ({ ...row, amount: 0 })), amount) : null;
}

export type RepartitionRow = Omit<PreviewRow, "amount">;
const factorPercent = (value: number) => value.toLocaleString("es-AR", { maximumFractionDigits: 4 });
export function repartition(agreement: MasterAgreement, allocation: Allocation): RepartitionRow[] | null {
  if (contractErrors([agreement], allocation).length) return null;
  if (!allocation.principal.trim() || allocation.principal_percent === null
    || allocation.participants.some((item) => !item.artist.trim() || item.percent === null)
    || Math.abs(allocationTotals(agreement, allocation).general - 100) > tolerance) return null;
  if (agreement.commercialization === "pending") return null;
  if (agreement.commercialization === "master"
    ? !agreement.owners.length || agreement.owners.some((owner) => !owner.name.trim()
      || (agreement.owner_split_mode !== "equal" && owner.percent === null))
    : agreement.allocation_model !== "pools" && allocation.indyana_percent === null) return null;
  if (agreement.allocation_model === "pools") return previewPools(agreement, allocation);
  const rows = agreement.commercialization === "master"
    ? agreement.owners.map((owner) => ({ artist: owner.name, percent: owner.percent || 0, label: "Titular del master" }))
    : [{ artist: "Indyana", percent: allocation.indyana_percent || 0, label: "Distribución inicial" }];
  const guests = allocation.participants.map((item) => {
    const base = item.percent || 0;
    const retainedPercent = allocation.apply_guest_contracts ? item.internal_contract_indyana_percent || 0 : 0;
    const retention = base * retainedPercent / 100;
    if (retention) rows.push({ artist: "Indyana", percent: retention, label: `Contrato de ${item.artist} (${factorPercent(base)}% × ${factorPercent(retainedPercent)}%)` });
    return { artist: item.artist, percent: base - retention,
      label: retainedPercent ? `Participación de ${item.artist} (${factorPercent(base)}% × ${factorPercent(100 - retainedPercent)}%)` : "Participación directa" };
  });
  return settleRows([...rows, { artist: allocation.principal, percent: allocation.principal_percent, label: "Participación directa" }, ...guests]);
}

function previewPools(agreement: MasterAgreement, allocation: Allocation): RepartitionRow[] | null {
  if (agreement.master_pool_percent == null || (agreement.commercialization === "master"
    && Math.abs(ownershipTotal(agreement) - 100) > tolerance)) return null;
  if (agreement.commercialization === "distribution" && (agreement.distribution_recipients == null
    ? !((agreement.company_name ?? "Indyana").trim()) : distributionRecipientErrors(agreement, true).length > 0)) return null;
  const rows: Array<{ artist: string; percent: number; label: string }> = [];
  function owners(base: number, label: string) {
    const total = ownershipTotal(agreement);
    agreement.owners.forEach((owner) => rows.push({ artist: owner.name, label: `${label} (${factorPercent(base)}% × ${factorPercent(agreement.owner_split_mode === "equal" ? 100 / agreement.owners.length : owner.percent || 0)}%)`,
      percent: base * (agreement.owner_split_mode === "equal" ? 1 / agreement.owners.length : (owner.percent || 0) / total) }));
  }
  if (agreement.commercialization === "master") owners(agreement.master_pool_percent, "Titular del master");
  else distributionRecipients(agreement).forEach(recipient => rows.push({ artist: recipient.name,
    percent: recipient.percent || 0, label: "Distribución" }));
  const participants = [{ artist: allocation.principal, percent: allocation.principal_percent, rule: allocation.principal_rule }, ...allocation.participants];
  for (const row of participants) {
    const base = row.percent || 0;
    const rule = row.rule || { treatment: "direct" };
    if (rule.treatment === "project_owners") owners(base, `Participación de ${row.artist}`);
    else if (rule.treatment === "artist_contract") {
      if (rule.beneficiaries != null) {
        for (const beneficiary of rule.beneficiaries) rows.push({ artist: beneficiary.name,
          percent: base * (beneficiary.percent || 0) / 100, label: `Contrato de ${row.artist} (${factorPercent(base)}% × ${factorPercent(beneficiary.percent || 0)}%)` });
        continue;
      }
      if (rule.retained_percent == null || !rule.retained_recipient?.trim()) return null;
      const retained = base * rule.retained_percent / 100;
      rows.push({ artist: rule.retained_recipient, percent: retained, label: `Contrato de ${row.artist} (${factorPercent(base)}% × ${factorPercent(rule.retained_percent)}%)` });
      rows.push({ artist: row.artist, percent: base - retained, label: `Participación de ${row.artist} (${factorPercent(base)}% × ${factorPercent(100 - rule.retained_percent)}%)` });
    } else rows.push({ artist: row.artist, percent: base, label: "Participación directa" });
  }
  return settleRows(rows);
}

function settleRows(rows: Array<{ artist: string; percent: number; label: string }>): RepartitionRow[] {
  const grouped = new Map<string, RepartitionRow>();
  for (const row of rows) {
    const key = beneficiaryKey(row.artist);
    const result = grouped.get(key) || { artist: row.artist.trim(), percent: 0, origins: [] };
    result.percent += row.percent;
    result.origins.push({ label: row.label, percent: row.percent });
    grouped.set(key, result);
  }
  return [...grouped.values()];
}

function assignAmounts(result: PreviewRow[], amount: number): PreviewRow[] {
  const totalPercent = result.reduce((sum, row) => sum + row.percent, 0);
  // Round once, after consolidation; largest remainders assign every cent, including adjustments.
  const cents = Math.round(Math.abs(amount) * 100 + 1e-8);
  const exact = result.map((row) => cents * row.percent / totalPercent);
  const floor = exact.map((value) => Math.floor(value + 1e-8));
  const order = result.map((_, index) => index).sort((a, b) => (exact[b] - floor[b]) - (exact[a] - floor[a]) || a - b);
  const remaining = cents - floor.reduce((sum, value) => sum + value, 0);
  order.slice(0, remaining).forEach((index) => floor[index]++);
  result.forEach((row, index) => { row.amount = (amount < 0 ? -1 : 1) * floor[index] / 100; });
  return result;
}


// A simple master has one visible 100% allocation. Projects keep their pools.
export function simpleMasterAgreement(agreement: MasterAgreement, allocation: Allocation,
  proposed?: ContractBeneficiary[]): MasterAgreement | null {
  const preview = proposed ? null : previewAllocation(agreement, allocation, 100)
    || (agreement.allocation_model === "pools" ? previewPools(agreement, allocation) : null);
  if (!proposed && agreement.allocation_model === "pools" && !preview) return null;
  const amounts = new Map<string, { name: string; percent: number | null }>();
  const add = (name: string, value: number | null) => {
    const key = beneficiaryKey(name);
    if (!key) return;
    const old = amounts.get(key);
    amounts.set(key, { name, percent: old ? old.percent === null || value === null ? null : old.percent + value : value });
  };
  if (proposed) proposed.forEach((row) => add(row.name, row.percent));
  else if (preview) preview.forEach((row) => add(row.artist, row.percent));
  else {
    agreement.owners.forEach((row) => add(row.name, row.percent));
    add(allocation.principal, allocation.principal_percent);
    allocation.participants.forEach((row) => add(row.artist, row.percent));
  }
  const artistNames = [allocation.principal, ...allocation.participants.map((row) => row.artist)];
  const artistKeys = new Set(artistNames.map(beneficiaryKey));
  const undefinedArtists = new Set(!proposed ? [{ artist: allocation.principal, percent: allocation.principal_percent }, ...allocation.participants]
    .filter((row) => row.percent === null).map((row) => beneficiaryKey(row.artist)) : []);
  const value = (name: string) => undefinedArtists.has(beneficiaryKey(name)) ? null : amounts.get(beneficiaryKey(name))?.percent ?? null;
  return { ...agreement, commercialization: "master", contract_kind: "simple", allocation_model: "flat",
    owner_split_mode: "percent", master_pool_percent: null,
    owners: [...amounts].filter(([key]) => !artistKeys.has(key)).map(([, row]) => row),
    allocation: { ...allocation, indyana_percent: null, apply_guest_contracts: false,
      principal_percent: value(allocation.principal), principal_rule: { treatment: "direct" },
      participants: allocation.participants.map((row) => ({ ...row, percent: value(row.artist),
        internal_contract_indyana_percent: null, rule: { treatment: "direct" } })) },
  };
}

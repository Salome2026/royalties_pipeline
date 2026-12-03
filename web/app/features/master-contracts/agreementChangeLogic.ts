import { agreementAllocation, periodBoundary, type Allocation, type MasterAgreement, type SourceAccount } from "./contractLogic";

export function prepareAgreementChange(agreements: MasterAgreement[], fallback: Allocation, options: {
  id: string; baseId: string; purpose: "account" | "date"; from: string;
  sourceAccounts: SourceAccount[] | null; copyTerms: boolean;
}): MasterAgreement[] {
  const base = agreements.find(item => item.id === options.baseId);
  if (!base || !/^\d{4}-\d{2}-\d{2}$/.test(options.from) || !Number.isFinite(Date.parse(options.from))
    || new Date(options.from).toISOString().slice(0, 10) !== options.from) throw new Error("Elegí el acuerdo de referencia y una fecha válida.");
  if (options.purpose === "account" && !options.sourceAccounts?.length) throw new Error("Elegí la distribuidora y cuenta del nuevo acuerdo.");
  if (options.purpose === "date" && !base.effective_from_history && (!base.effective_from || options.from <= periodBoundary(base.effective_from)!)) throw new Error("La nueva vigencia debe comenzar después del inicio del acuerdo anterior.");
  const allocation = agreementAllocation(base, fallback);
  const next: MasterAgreement = options.copyTerms ? structuredClone({ ...base, allocation }) : {
    id: options.id, label: "Nuevo acuerdo", commercialization: "pending", allocation_model: "pools", owners: [],
    master_pool_percent: null, company_name: "Indyana", effective_from: null, effective_until: null,
    allocation: { principal: allocation.principal, principal_percent: null, indyana_percent: null,
      participants: allocation.participants.map(row => ({ artist: row.artist, percent: null, internal_contract_indyana_percent: null, rule: { treatment: "direct" } })),
      apply_guest_contracts: false, principal_rule: { treatment: "direct" },
      catalog_participant_exclusions: structuredClone(allocation.catalog_participant_exclusions) },
  };
  next.id = options.id; next.label = `Acuerdo ${agreements.length + 1}`;
  next.effective_from = options.from; next.effective_until = null;
  next.effective_from_history = false;
  next.source_accounts = structuredClone(options.purpose === "date" ? base.source_accounts : options.sourceAccounts);
  const previousDay = new Date(`${options.from}T00:00:00Z`); previousDay.setUTCDate(previousDay.getUTCDate() - 1);
  const result = agreements.map(item => options.purpose === "date" && item.id === base.id && (!item.effective_until || periodBoundary(item.effective_until, true)! >= options.from)
    ? { ...item, effective_until: previousDay.toISOString().slice(0, 10) } : item);
  return [...result, next];
}

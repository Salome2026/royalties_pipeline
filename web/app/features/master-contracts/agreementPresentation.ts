import type { MasterAgreement, SourceAccount } from "./contractLogic";

const sources: Record<string, string> = { onerpm: "ONErpm", fuga: "FUGA", dashgo: "DashGo" };
const accounts: Record<string, string> = { gusty_dj: "Gusty DJ", indyana_records: "Indyana Records", mawzrecords: "Mawz Records" };

export const sourceAccountLabel = (pair: SourceAccount) =>
  `${sources[pair.source] || pair.source.toUpperCase()} / ${accounts[pair.account] || pair.account.replaceAll("_", " ")}`;

export const agreementScopeLabel = (agreement: Pick<MasterAgreement, "source_accounts">) =>
  agreement.source_accounts == null ? "Todas las distribuidoras y cuentas"
    : agreement.source_accounts.length ? agreement.source_accounts.map(sourceAccountLabel).join(" · ") : "Cuentas por definir";

export function agreementHeading(agreement: MasterAgreement, index: number, total: number): string {
  if (agreement.source_accounts != null) return agreementScopeLabel(agreement);
  if (total === 1) return "Acuerdo del tema";
  return agreement.label && agreement.label !== "Contrato principal" ? agreement.label : "Todas las distribuidoras y cuentas";
}

export function agreementSummary(agreement: MasterAgreement): string {
  const kind = agreement.commercialization === "master" ? "Master" : agreement.commercialization === "distribution" ? "Distribución" : "Por definir";
  const number = agreement.contract_number || agreement.distribution_contract_number;
  const from = agreement.effective_from_history ? "Comienzo del historial" : agreement.effective_from ? agreement.effective_from.split("-").reverse().join("/") : "Sin definir";
  const until = agreement.effective_until ? agreement.effective_until.split("-").reverse().join("/") : "Actual";
  return [kind, number ? `Contrato ${number}` : "Carga manual", `${from} a ${until}`].join(" · ");
}

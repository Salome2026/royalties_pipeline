import { agreementAllocation, beneficiaryKey, beneficiaryErrors, repartition, type MasterAgreement, type ParticipationRule } from "./contractLogic";
import type { ContractConditions } from "./distributionContractLogic";

export type ArtistContractModel = ContractConditions & {
  template_type: "artist";
  number: number;
  version: number;
  label: string;
  sublabel: string;
  artist_name: string;
  agreement: MasterAgreement;
  is_default: boolean;
  notes: string;
};

export function artistModelBeneficiaries(model: ArtistContractModel) {
  const allocation = model.agreement.allocation;
  const shares = allocation ? repartition(model.agreement, allocation) : null;
  if (!shares) return null;
  const beneficiaries = shares.map(row => ({ name: row.artist, percent: row.percent }));
  return beneficiaryErrors(beneficiaries, 1, 23).length ? null : beneficiaries;
}

export function participationModelError(model: ArtistContractModel, artist: string, agreement: MasterAgreement): string | null {
  if (beneficiaryKey(model.artist_name) !== beneficiaryKey(artist)) return "El contrato corresponde a otro artista.";
  if (agreement.allocation_model !== "pools") return "Usá el editor con bolsas para aplicar el contrato a esta participación.";
  if (agreement.contract_number === model.number) return "Este contrato ya define el master y las participaciones del tema. La parte del artista se suma a su master.";
  const scope = model.source_accounts;
  if (scope && (!agreement.source_accounts || agreement.source_accounts.some(pair => !scope.some(allowed =>
    allowed.source === pair.source && allowed.account === pair.account))))
    return "Revisá los ingresos alcanzados del acuerdo: deben estar comprendidos en las cuentas de este contrato.";
  return artistModelBeneficiaries(model) ? null : "El contrato del artista necesita un reparto completo.";
}

export function artistModelParticipationRule(model: ArtistContractModel, artist: string, agreement: MasterAgreement): ParticipationRule {
  const error = participationModelError(model, artist, agreement);
  if (error) throw new Error(error);
  return { treatment: "artist_contract", contract_number: model.number, contract_version: model.version,
    contract_artist: model.artist_name, beneficiaries: structuredClone(artistModelBeneficiaries(model)!) };
}

export function applyArtistContractModel(model: ArtistContractModel, target: MasterAgreement,
  fallback: Parameters<typeof agreementAllocation>[1], catalogArtists: string[]): MasterAgreement {
  const source = structuredClone(model.agreement);
  const allocation = source.allocation!;
  const prior = agreementAllocation(target, fallback);
  const exclusions = new Set((prior.catalog_participant_exclusions || []).map(beneficiaryKey));
  const represented = new Set([allocation.principal, ...allocation.participants.map(row => row.artist),
    ...source.owners.map(row => row.name)].map(beneficiaryKey));
  const additional = [...new Set([...catalogArtists, prior.principal, ...prior.participants.map(row => row.artist)]
    .filter(name => name && !exclusions.has(beneficiaryKey(name)) && !represented.has(beneficiaryKey(name))))];
  const unique = new Map(additional.map(name => [beneficiaryKey(name), name]));
  if (unique.size) {
    allocation.principal_percent = null;
    allocation.participants.push(...[...unique.values()].map(artist => {
      const saved = prior.participants.find(row => beneficiaryKey(row.artist) === beneficiaryKey(artist));
      return { artist, percent: saved?.percent ?? null, internal_contract_indyana_percent: null,
        rule: structuredClone(saved?.rule || { treatment: "direct" as const }) };
    }));
  }
  allocation.catalog_participant_exclusions = structuredClone(prior.catalog_participant_exclusions);
  return { ...source, id: target.id, label: target.label, effective_from: target.effective_from,
    effective_from_history: target.effective_from_history,
    effective_until: target.effective_until, source_accounts: structuredClone(model.source_accounts),
    contract_number: model.number, contract_version: model.version,
    distribution_contract_number: undefined, distribution_contract_version: undefined, allocation };
}

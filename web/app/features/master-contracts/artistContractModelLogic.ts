import { agreementAllocation, beneficiaryKey, type MasterAgreement } from "./contractLogic";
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
    effective_until: target.effective_until, source_accounts: structuredClone(model.source_accounts),
    contract_number: model.number, contract_version: model.version,
    distribution_contract_number: undefined, distribution_contract_version: undefined, allocation };
}

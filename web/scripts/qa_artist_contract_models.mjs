import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";
const directory = new URL("../app/features/master-contracts/", import.meta.url);
const source = name => readFileSync(new URL(name, directory), "utf8");
const compile = text => ts.transpileModule(text, { compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext } }).outputText;
const uri = text => `data:text/javascript;base64,${Buffer.from(text).toString("base64")}`;
const logicUrl = uri(compile(source("contractLogic.ts")));
const artistUrl = uri(compile(source("artistContractModelLogic.ts")).replace('"./contractLogic"', JSON.stringify(logicUrl)));
const editor = source("MasterAgreementsEditor.tsx");
const visible = editor.slice(editor.indexOf("export function visibleAgreements"), editor.indexOf("export function MasterAgreementsEditor"));
const bulkUrl = uri(compile(source("bulkContractLogic.ts")).replace('"./contractLogic"', JSON.stringify(logicUrl))
  .replace('"./MasterAgreementsEditor"', JSON.stringify(uri(compile(visible)))).replace('"./artistContractModelLogic"', JSON.stringify(artistUrl)));
const { repartition, contractErrors } = await import(logicUrl);
const { applyArtistToDetail, closingErrors } = await import(bulkUrl);
const allocation = { principal: "Gusty DJ", principal_percent: 30, participants: [], apply_guest_contracts: false, principal_rule: { treatment: "direct" } };
const agreement = { id: "model", label: "Modelo", commercialization: "master", allocation_model: "pools", contract_kind: "project",
  master_pool_percent: 70, owner_split_mode: "equal", owners: [{ name: "Indyana", percent: null }, { name: "Gusty DJ", percent: null }],
  effective_from: null, effective_until: null, allocation };
const model = { template_type: "artist", number: 10016, version: 2, artist_name: "Gusty DJ", agreement };
const target = { isrc: "EXAMPLE", version: 3, first_statement_date: "2026-02-01", artist_suggestions: { artists: ["Gusty DJ"] },
  split: { ...structuredClone(allocation), notes: "Nota individual", agreements: [{ ...structuredClone(agreement), id: "old", effective_until: "2025-12-31", effective_from: "2025-01-01" },
    { ...structuredClone(agreement), id: "active", distribution_contract_number: 10014, distribution_contract_version: 1 }],
    code_association_overrides: [{ key: "individual", included: false, evidence_signature: "signature" }] } };
const before = structuredClone(target), modelBefore = structuredClone(model);
const selection = { index: 1, from: "2026-02-01", until: "" };
const result = applyArtistToDetail(model, target, selection);
assert.deepEqual(target, before); assert.deepEqual(model, modelBefore);
assert.deepEqual(result.agreements[0], before.split.agreements[0]);
assert.equal(result.agreements[1].id, "active");
assert.equal(result.agreements[1].contract_number, 10016);
assert.equal(result.agreements[1].contract_version, 2);
assert.equal(result.agreements[1].distribution_contract_number, undefined);
assert.deepEqual(result.code_association_overrides, before.split.code_association_overrides);
assert.equal(result.notes, before.split.notes);
assert.deepEqual(closingErrors(result), []);
assert.deepEqual(Object.fromEntries(repartition(result.agreements[1], result).map(row => [row.artist, row.percent])), { Indyana: 35, "Gusty DJ": 65 });
const invited = structuredClone(target); invited.artist_suggestions.artists.push("Invitado");
const withGuest = applyArtistToDetail(model, invited, selection);
assert.equal(withGuest.agreements[1].allocation.principal_percent, null);
assert.equal(withGuest.agreements[1].allocation.participants[0].artist, "Invitado");
assert.equal(withGuest.agreements[1].allocation.participants[0].percent, null);
assert(closingErrors(withGuest).some(message => message.includes("sin reparto completo")));
const guestAgreement = withGuest.agreements[1];
guestAgreement.allocation.principal_percent = 20; guestAgreement.allocation.participants[0].percent = 10;
assert.deepEqual(Object.fromEntries(repartition(guestAgreement, guestAgreement.allocation).map(row => [row.artist, row.percent])), { Indyana: 35, "Gusty DJ": 55, Invitado: 10 });
const excluded = structuredClone(invited); excluded.split.agreements[1].allocation.catalog_participant_exclusions = ["Invitado"];
assert.deepEqual(applyArtistToDetail(model, excluded, selection).agreements[1].allocation.participants, []);
const scopes = [{ ...agreement, id: "one", effective_from: "2026-01-01", source_accounts: [{ source: "onerpm", account: "gusty_dj" }] },
  { ...agreement, id: "fuga", effective_from: "2026-01-01", source_accounts: [{ source: "fuga", account: "indy" }] }];
assert.deepEqual(contractErrors(scopes, allocation), []);
assert(contractErrors([...scopes, { ...scopes[0], id: "other", effective_from: "2026-02-01" }], allocation).some(message => message.includes("superponen")));
console.log("Artist models: existing editor, 35/65, guests pending then 35/55/10, source scopes, references, dates, notes, associations and immutable inputs: PASS");
const { artistModelParticipationRule, participationModelError } = await import(artistUrl);
const otherAgreement = { ...structuredClone(agreement), id: "other-master", effective_from: "2026-02-01", master_pool_percent: 70,
  owners: [{ name: "Indyana", percent: 100 }], owner_split_mode: "percent",
  allocation: { ...structuredClone(allocation), principal: "Otro artista", principal_percent: 0, participants: [{ artist: "Gusty DJ", percent: 30, internal_contract_indyana_percent: null }] } };
const rule = artistModelParticipationRule(model, "Gusty DJ", otherAgreement);
assert.equal(rule.contract_number, model.number); assert.equal(rule.contract_version, model.version);
assert.deepEqual(rule.beneficiaries, [{ name: "Indyana", percent: 35 }, { name: "Gusty DJ", percent: 65 }]);
otherAgreement.allocation.participants[0].rule = rule;
assert.deepEqual(Object.fromEntries(repartition(otherAgreement, otherAgreement.allocation).map(row => [row.artist, row.percent])), { Indyana: 80.5, "Otro artista": 0, "Gusty DJ": 19.5 });
assert(participationModelError(model, "Otro artista", otherAgreement));
assert(participationModelError(model, "Gusty DJ", { ...otherAgreement, contract_number: model.number }));
assert(participationModelError({ ...model, source_accounts: [{ source: "fuga", account: "indy" }] }, "Gusty DJ", otherAgreement));
assert.equal(participationModelError({ ...model, source_accounts: [{ source: "fuga", account: "indy" }] }, "Gusty DJ",
  { ...otherAgreement, source_accounts: [{ source: "fuga", account: "indy" }] }), null);
assert.deepEqual(model, modelBefore);
console.log("One numbered artist contract reused for the whole master and a 30% guest share, pinned versions and scope checks: PASS");

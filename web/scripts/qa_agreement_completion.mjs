import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";
const directory = new URL("../app/features/master-contracts/", import.meta.url);
const uri = source => `data:text/javascript;base64,${Buffer.from(source).toString("base64")}`;
const compile = name => ts.transpileModule(readFileSync(new URL(name, directory), "utf8"), {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext },
}).outputText;
const logicUrl = uri(compile("contractLogic.ts"));
const presentationUrl = uri(compile("agreementPresentation.ts"));
const { agreementCompletionIssues } = await import(uri(compile("agreementCompletion.ts")
  .replace('"./contractLogic"', JSON.stringify(logicUrl)).replace('"./agreementPresentation"', JSON.stringify(presentationUrl))));
const { repartition, agreementAllocation } = await import(logicUrl);
const allocation = { principal: "Gusty DJ", principal_percent: 100, participants: [
  { artist: "ECKO", percent: null, internal_contract_indyana_percent: null, rule: { treatment: "direct" } },
], indyana_percent: null, apply_guest_contracts: false, principal_rule: { treatment: "direct" } };
const one = { id: "one", label: "Principal", commercialization: "distribution", allocation_model: "pools",
  master_pool_percent: 0, company_name: "Indyana", owners: [], effective_from: null, effective_from_history: true,
  effective_until: null, source_accounts: [{ source: "onerpm", account: "gusty_dj" }], allocation };
const fuga = { ...structuredClone(one), id: "fuga", label: "FUGA", master_pool_percent: 20,
  source_accounts: [{ source: "fuga", account: "indyana_records" }], allocation: { ...structuredClone(allocation), principal_percent: 80 } };
const before = structuredClone([one, fuga]);
const pending = agreementCompletionIssues([one, fuga], allocation);
assert.deepEqual(pending, ["ONErpm / Gusty DJ: falta completar el porcentaje de ECKO.",
  "FUGA / Indyana Records: falta completar el porcentaje de ECKO."]);
assert.ok(!pending.some(message => /desde|vigencia/i.test(message)));
const complete = [one, fuga].map(a => ({ ...a, allocation: { ...a.allocation,
  participants: a.allocation.participants.map(p => ({ ...p, percent: 0 })) } }));
assert.deepEqual(agreementCompletionIssues(complete, allocation), []);
const noStart = { ...complete[0], effective_from_history: false };
assert.deepEqual(agreementCompletionIssues([noStart], allocation), ["ONErpm / Gusty DJ: falta definir desde cuándo rige el acuerdo."]);
const dated = { ...noStart, effective_from: "2022-12-01" };
assert.deepEqual(agreementCompletionIssues([dated], allocation), []);
for (const example of [[one, fuga], complete, [noStart], [dated]]) {
  const originalIncomplete = example.some(a => (!a.effective_from && !a.effective_from_history) || !repartition(a, agreementAllocation(a, allocation)));
  assert.equal(agreementCompletionIssues(example, allocation).length > 0, originalIncomplete);
}
assert.deepEqual([one, fuga], before);
console.log("PASS: history is a defined start; ECKO null is named in both accounts, zero completes the share, date-only warning is distinct, closing conditions and inputs are unchanged.");

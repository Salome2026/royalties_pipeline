import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import ts from "typescript";
const directory = new URL("../app/features/master-contracts/", import.meta.url);
const uri = source => `data:text/javascript;base64,${Buffer.from(source).toString("base64")}`;
const compile = name => ts.transpileModule(readFileSync(new URL(name, directory), "utf8"), {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext },
}).outputText;
const logicUrl = uri(compile("contractLogic.ts"));
const { contractErrors, repartition, agreementIncome } = await import(logicUrl);
const { prepareAgreementChange } = await import(uri(compile("agreementChangeLogic.ts").replace('"./contractLogic"', JSON.stringify(logicUrl))));
const allocation = { principal: "Artista", principal_percent: 70, indyana_percent: null, participants: [], apply_guest_contracts: false };
const base = { id: "one", label: "Histórico", commercialization: "distribution", allocation_model: "pools", master_pool_percent: 30,
  owners: [], company_name: "Indyana", distribution_contract_number: 10013, distribution_contract_version: 1,
  effective_from: "2025-01-01", effective_until: null, source_accounts: [{ source: "onerpm", account: "artista" }], allocation };
const before = structuredClone(base);
const options = { id: "next", baseId: "one", purpose: "account", from: "2026-06-01", sourceAccounts: [{ source: "fuga", account: "indy" }], copyTerms: false };
const separate = prepareAgreementChange([base], allocation, options);
assert.deepEqual(separate[0], base);
assert.equal(separate[1].distribution_contract_number, undefined);
assert.equal(separate[1].master_pool_percent, null);
assert.equal(separate[1].allocation.principal_percent, null);
assert.deepEqual(separate[1].source_accounts, options.sourceAccounts);
const copied = prepareAgreementChange([base], allocation, { ...options, copyTerms: true });
assert.equal(copied[1].distribution_contract_number, 10013); assert.equal(copied[1].distribution_contract_version, 1);
assert.deepEqual(copied[1].allocation, allocation);
assert.deepEqual(contractErrors(copied, allocation), []);
const period = prepareAgreementChange([base], allocation, { ...options, purpose: "date", copyTerms: true });
assert.equal(period[0].effective_until, "2026-05-31");
assert.deepEqual(period[1].source_accounts, base.source_accounts);
assert.deepEqual(contractErrors(period, allocation), []);
assert.deepEqual(repartition(period[0], allocation), repartition(base, allocation));
const monthBoundary = prepareAgreementChange([{ ...base, effective_until: "2026-06" }], allocation, { ...options, purpose: "date", copyTerms: true });
assert.equal(monthBoundary[0].effective_until, "2026-05-31");
assert.throws(() => prepareAgreementChange([base], allocation, { ...options, from: "2025-01-01", purpose: "date" }), /después/);
assert.throws(() => prepareAgreementChange([base], allocation, { ...options, sourceAccounts: [] }), /cuenta/);
assert.throws(() => prepareAgreementChange([base], allocation, { ...options, from: "2026-02-30" }), /válida/);
assert.deepEqual(base, before);
const history = { ...base, effective_from: null, effective_from_history: true };
assert.deepEqual(contractErrors([history], allocation), []);
assert.equal(agreementIncome(history, [{ statement_month: "2022-05", amount_usd: 100, source: "onerpm", account: "artista" }], "2026-12-03"), 100);
assert.ok(contractErrors([history, { ...history, id: "duplicate" }], allocation).some(value => value.includes("superponen")));
assert.ok(contractErrors([{ ...history, effective_from: "2025-01-01" }], allocation).length);
const changeFromHistory = prepareAgreementChange([history], allocation, { ...options, purpose: "date", copyTerms: true });
assert.equal(changeFromHistory[0].effective_from_history, true);
assert.equal(changeFromHistory[0].effective_until, "2026-05-31");
assert.equal(changeFromHistory[1].effective_from_history, false);
assert.deepEqual(contractErrors(changeFromHistory, allocation), []);
console.log("Agreement creation: explicit purpose/copy, separate scopes, dated replacement, historical month dates and unchanged input/previous shares: PASS");

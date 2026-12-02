// Render the real editor without a browser or API. These are presentation checks;
// arithmetic and persistence remain covered by the existing contract suites.
import assert from "node:assert/strict";
import { readFileSync, existsSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

const require = createRequire(import.meta.url), cache = new Map();
function load(file) {
  if (cache.has(file)) return cache.get(file).exports;
  const module = { exports: {} }; cache.set(file, module);
  const source = ts.transpileModule(readFileSync(file, "utf8"), { compilerOptions: {
    target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true,
  } }).outputText;
  const localRequire = name => {
    if (name.endsWith(".css")) return { __esModule: true, default: new Proxy({}, { get: (_, key) => String(key) }) };
    if (!name.startsWith(".")) return require(name);
    const base = path.resolve(path.dirname(file), name);
    const resolved = [base, base + ".ts", base + ".tsx"].find(existsSync);
    assert(resolved, `Missing local dependency ${base}`);
    return load(resolved);
  };
  new Function("require", "module", "exports", source)(localRequire, module, module.exports);
  return module.exports;
}
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../app/features/master-contracts");
const { MasterAgreementsEditor } = load(path.join(root, "MasterAgreementsEditor.tsx"));
const { AgreementContractTools } = load(path.join(root, "AgreementContractTools.tsx"));
const allocation = { principal: "Gusty DJ", principal_percent: null, indyana_percent: null, participants: [], apply_guest_contracts: false };
const agreements = [
  { id: "principal", label: "Contrato principal", commercialization: "distribution", allocation_model: "pools", owners: [],
    effective_from: "2022-08-01", effective_until: null, source_accounts: [{ source: "onerpm", account: "gusty_dj" }],
    distribution_contract_number: 10014, distribution_contract_version: 3, master_pool_percent: 0, allocation },
  { id: "fuga", label: "Distribucion FUGA", commercialization: "distribution", allocation_model: "pools", owners: [],
    effective_from: "2025-09-01", effective_until: null, source_accounts: [{ source: "fuga", account: "indyana_records" }],
    distribution_contract_number: 10015, distribution_contract_version: 2, master_pool_percent: 20, allocation },
];
const original = JSON.stringify(agreements);
for (const selected of agreements) {
  const output = renderToStaticMarkup(React.createElement(MasterAgreementsEditor, {
    agreements, fallbackAllocation: allocation, canEdit: true, artistOptions: ["Gusty DJ"], firstStatementDate: "2022-08-01",
    openId: selected.id, onOpenChange() {}, onChange() { throw new Error("Reading the screen must not change data"); }, songLayout: true,
    renderContent: agreement => React.createElement("input", { "aria-label": "Reparto editable", defaultValue: agreement.master_pool_percent }),
  }));
  const selectedStart = output.indexOf(`id="agreement-${selected.id}"`), input = output.indexOf('aria-label="Reparto editable"');
  assert(selectedStart >= 0 && input > selectedStart, "The editable allocation belongs inside the selected agreement");
  if (selected.id === "principal") assert(input < output.indexOf('aria-label="FUGA / Indyana Records"'));
  assert.match(output, /ONErpm \/ Gusty DJ/); assert.match(output, /Contrato 10014/); assert.match(output, /Contrato 10015/);
  assert.match(output, /01\/08\/2022 a Actual/); assert.match(output, /Agregar otro acuerdo/);
  assert.equal(JSON.stringify(agreements), original, "Presentation must preserve names, numbers, allocations, dates and scopes");
}
const tools = renderToStaticMarkup(React.createElement(AgreementContractTools, { agreement: agreements[0], allocation, models: [], contracts: [],
  catalogArtists: [], canEdit: true, onArtistChange() {}, onDistributionChange() {} }));
assert.match(tools, /10014 · versión 3/); assert.match(tools, /Cambiar contrato aplicado/);
assert.doesNotMatch(tools, /<select/, "The saved-contract helpers are secondary and initially closed");
const manual = renderToStaticMarkup(React.createElement(AgreementContractTools, { agreement: { ...agreements[0], distribution_contract_number: undefined },
  allocation, models: [], contracts: [], catalogArtists: [], canEdit: true, onArtistChange() {}, onDistributionChange() {} }));
assert.match(manual, /Carga manual/); assert.match(manual, /Usar contrato guardado/);
console.log("Contract sheet: selected allocation stays inside its agreement, account/contract/date headings, unchanged inputs, secondary helpers and manual entry: PASS");

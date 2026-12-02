"use client";
// Isolated browser fixture; API requests never leave this component.
import { useCallback, useEffect, useState } from "react";
import { MasterContractsModule } from "../app/features/master-contracts/MasterContractsModule";

const allocation = { principal: "Artista de prueba", principal_percent: 70, indyana_percent: null, participants: [], apply_guest_contracts: false, principal_rule: { treatment: "direct" } };
const terms = { id: "principal", label: "Acuerdo", commercialization: "distribution", allocation_model: "pools", master_pool_percent: 30,
  company_name: "Indyana", owners: [], effective_from: "2025-01-01", effective_until: null, allocation };
function fixture(isrc: string, title: string, closed: boolean) {
  return { isrc, title, closed, version: closed ? 4 : 0, contract_changes_supported: true, contract_change: null,
    artists_informed: "Artista de prueba", sources: "onerpm", first_month: "2025-01", last_month: "2026-11", amount_usd: 100,
    isrc_amount_usd: 100, associated_amount_usd: 0, associated_income_groups: [], first_statement_date: "2025-01-01", statement_income: [],
    artist_suggestions: { artists: ["Artista de prueba"], evidence: [], warnings: [] }, artist_contracts: [], artist_contract_templates: [],
    distribution_contracts: [], artist_contract_links_supported: true, pool_contracts_supported: true, distribution_recipients_supported: true,
    updated_by: "qa", updated_at: closed ? "2026-12-01" : null,
    split: { ...allocation, notes: "Nota original", master_type: "distribution", has_contract: true, agreement_confirmed: true,
      effective_from: "2025-01-01", code_association_overrides: [], agreements: [terms] } };
}

export default function ContractIntegralFixture() {
  const [ready, setReady] = useState(false), [message, setMessage] = useState<any>(null), [audit, setAudit] = useState<any>({ writes: [] });
  const onMessage = useCallback((value: any) => setMessage(value), []);
  useEffect(() => {
    const originalFetch = window.fetch;
    const details: Record<string, any> = structuredClone({
      ARDL12600997: fixture("ARDL12600997", "Ficha cerrada conservada", true),
      ARDL12600998: fixture("ARDL12600998", "Nuevo artista", false),
      ARDL12600999: fixture("ARDL12600999", "Nuevo distribución", false),
    });
    const initial = structuredClone(details), writes: any[] = [], contracts: any[] = [], models: any[] = [];
    const source_accounts = [{ source: "onerpm", account: "artista" }, { source: "fuga", account: "indy" }];
    const record = (kind: string, body: any) => {
      writes.push({ kind, ...body }); setAudit({ writes: structuredClone(writes),
        closed_preserved: JSON.stringify(initial.ARDL12600997.split) === JSON.stringify(details.ARDL12600997.split) && details.ARDL12600997.closed,
        closed_version: details.ARDL12600997.version,
        closed_split: details.ARDL12600997.split, change: details.ARDL12600997.contract_change });
    };
    window.fetch = async (input, init) => {
      const url = new URL(typeof input === "string" ? input : input instanceof URL ? input.href : input.url, location.origin);
      const reply = (body: any) => new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
      const body = init?.body ? JSON.parse(String(init.body)) : {};
      if (url.pathname === "/api/master-contract-templates") {
        if (init?.method === "PUT") {
          const model = { ...body, number: 10120 + models.length, version: 1, template_type: "artist", sublabel: body.name, label: body.artist_name };
          models.push(model); record("artist-created", model); return reply(model);
        }
        return reply({ items: models, source_accounts });
      }
      if (url.pathname === "/api/master-contract-artists") return reply({ items: [] });
      if (url.pathname === "/api/master-contract-distribution") {
        if (init?.method === "PUT") { const contract = { ...body, number: 10110 + contracts.length, version: 1 }; contracts.push(contract); record("distribution-created", contract); return reply(contract); }
        return reply({ items: contracts });
      }
      if (url.pathname === "/api/master-contracts") return reply({ items: Object.values(details), total: 3, source_accounts, offset: 0, summary: { open: 2, closed: 1 }, commercialization_filter_supported: true });
      const match = url.pathname.match(/^\/api\/master-contracts\/([^/]+)(\/associations|\/change)?$/);
      if (match && details[match[1]]) {
        const item = details[match[1]];
        if (match[2] === "/associations") return reply({ items: [], version: item.version });
        if (match[2] === "/change") {
          item.contract_change = init?.method === "DELETE" ? { ...item.contract_change, status: "discarded", version: item.contract_change.version + 1 }
            : { ...body, status: "pending", version: (item.contract_change?.version || 0) + 1, updated_by: "qa", updated_at: "2026-12-02" };
          record("proposal", { isrc: item.isrc, change: item.contract_change }); return reply(item.contract_change);
        }
        if (init?.method === "PUT") {
          Object.assign(item, { split: body.split, closed: body.closed, version: item.version + 1 });
          if (body.change_draft_version) item.contract_change = { ...item.contract_change, status: "applied", version: item.contract_change.version + 1 };
          record("approved", { isrc: item.isrc, ...body });
        }
        return reply(item);
      }
      throw new Error("Blocked unexpected fixture request: " + url.pathname);
    };
    setReady(true);
    return () => { window.fetch = originalFetch; };
  }, []);
  return <div style={{ background: "#101716", color: "#edf4f5", minHeight: "100vh" }}>
    <p style={{ padding: 16 }}>Prueba aislada: todos los guardados están en memoria.</p>
    {message && <p role="status" style={{ padding: 16 }}>{message.text}</p>}
    {ready && <MasterContractsModule canEdit canApprove onMessage={onMessage} />}
    <pre id="qa-contract-audit" style={{ padding: 16, whiteSpace: "pre-wrap" }}>{JSON.stringify(audit, null, 2)}</pre>
  </div>;
}

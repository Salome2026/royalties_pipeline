"use client";
import { selectedRoyaltyScope } from "../wml/WmlScopeControl";
import { WmlReferences } from "../wml/WmlReferences";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { ArrowLeft, Check, ChevronDown, ChevronLeft, ChevronRight, Disc3, FilePenLine, Link2, RefreshCw, Search, X } from "lucide-react";
import styles from "./MasterContractsModule.module.css";
import { DistributionContractsPanel } from "./DistributionContractsPanel";
import { AgreementContractTools } from "./AgreementContractTools";
import { applyDistributionContract } from "./distributionContractLogic";
import { applyArtistContractModel } from "./artistContractModelLogic";
import type { ArtistContractModel } from "./artistContractModelLogic";
import type { DistributionContract } from "./distributionContractLogic";
import { ArtistContractsPanel, artistBeneficiaries, type ArtistContract } from "./ArtistContractsPanel";
import { MasterAgreementsEditor, visibleAgreements, type MasterAgreement } from "./MasterAgreementsEditor";
import { PoolsAllocationEditor } from "./PoolsAllocationEditor";
import { ContractAssociationsPanel, type AssociationChoice, type AssociationValidation } from "./ContractAssociationsPanel";
import { UnidentifiedIncomeTable, type UnidentifiedIncome } from "./UnidentifiedIncomeTable";
import { AssociateIncomeDialog } from "./AssociateIncomeDialog";
import { BulkContractsPanel } from "./BulkContractsPanel";
import { simpleMasterAgreement, agreementAllocation, allocationTotals, contractErrors, repartition, type Allocation, type StatementIncome } from "./contractLogic";
import { agreementCompletionIssues } from "./agreementCompletion";

export type Split = Allocation & {
  code_association_overrides?: AssociationChoice[] | null;
  agreements?: MasterAgreement[];
  master_type: "pending" | "indyana_master" | "distribution" | "mawz_master" | "distribution_mawz" | "indyana_and_other" | "mawz_and_other";
  other_master_artist?: string | null;
  has_contract: boolean | null;
  agreement_confirmed: boolean;
  effective_from: string | null;
  notes: string;
};

export type ContractItem = {
  isrc: string;
  title: string;
  artists_informed: string | null;
  amount_usd: number;
  isrc_amount_usd: number;
  associated_amount_usd: number;
  first_month: string | null;
  last_month: string | null;
  sources: string | null;
  closed: boolean;
  version: number;
  association_review_pending?: boolean;
  association_pending_count?: number;
  commercialization_types?: Array<"master" | "distribution" | "pending">;
};

type ContractList = {
  items: ContractItem[];
  total: number;
  summary: { open: number; closed: number; review?: number };
  offset: number;
  source_accounts: Array<{ source: string; account: string }>;
  commercialization_filter_supported?: boolean;
  unidentified_items?: UnidentifiedIncome[];
  unidentified_summary?: { amount_usd: number; with_candidates: number; without_candidates: number };
};

export type ContractDetail = ContractItem & {
  contract_changes_supported?: boolean;
  contract_history_start_supported?: boolean;
  contract_change?: ContractChange | null;
  associated_income_groups: Array<{ codes: Array<{ kind: string; code: string; source: string; account: string }>; amount_usd: number }>;
  accounts: string | null;
  artist_suggestions: {
    artists: string[];
    evidence: Array<{ source: string; field: string; raw: string; used?: boolean }>;
    warnings: string[];
  };
  artist_contracts: ArtistContract[];
  distribution_contracts?: DistributionContract[];
  artist_contract_templates?: ArtistContractModel[];
  artist_contract_links_supported?: boolean;
  artist_model_proposal?: { numbers: number[]; message: string } | null;
  first_sale_date: string | null;
  first_sale_precision: "day" | "month" | null;
  first_statement_date: string | null;
  statement_income: StatementIncome[];
  split: Split;
  updated_by: string | null;
  updated_at: string | null;
  reports_effective: boolean;
  pool_contracts_supported?: boolean;
  participant_proposal?: { status: string; added: Record<string, string[]>; capacity_exceeded: boolean } | null;
  distribution_recipients_supported?: boolean;
};

type ContractChange = { split: Split; base_version: number; version: number;
  status: "pending" | "applied" | "discarded"; updated_by: string; updated_at: string };
type Message = { type: "ok" | "error"; text: string };
type Props = {
  canEdit: boolean;
  canApprove: boolean;
  onMessage: (message: Message | null) => void;
  onOpenDashboard?: (track: { isrc: string; title: string }) => void;
};

const PAGE_SIZE = 50;
const CONTRACT_TYPES = [
  { value: "all", label: "Todos" },
  { value: "master", label: "Máster" },
  { value: "distribution", label: "Distribución" },
  { value: "pending", label: "Por definir" },
] as const;
type ContractType = typeof CONTRACT_TYPES[number]["value"];
const ACCOUNT_LABELS: Record<string, string> = { indyana_records: "INDYANA", mawzrecords: "MAWZ", gusty_dj: "GUSTY", henry_remix: "HENRY" };
const accountLabel = (account: string) => ACCOUNT_LABELS[account] || account.replace(/_/g, " ").toUpperCase();
const money = (value: number) => new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 2 }).format(value || 0);
const percent = (value: number) => new Intl.NumberFormat("es-AR", { maximumFractionDigits: 4 }).format(value);
const artistKey = (value: string) => value.normalize("NFD").replace(/[\u0300-\u036f]/g, "").trim().replace(/\s+/g, " ").toLocaleLowerCase();

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, { cache: "no-store", ...init });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof body.error === "string" ? body.error : `Error ${response.status}`);
  return body as T;
}

export function MasterContractsModule({ canEdit, canApprove, onMessage, onOpenDashboard }: Props) {
  const [mode, setMode] = useState<"isrc" | "artists" | "distribution">("isrc");
  const [keyword, setKeyword] = useState("");
  const [appliedKeyword, setAppliedKeyword] = useState("");
  const [status, setStatus] = useState<"all" | "open" | "closed" | "review" | "unidentified">("all");
  const [sourceAccount, setSourceAccount] = useState("");
  const [contractType, setContractType] = useState<ContractType>("all");
  const [sourceAccounts, setSourceAccounts] = useState<ContractList["source_accounts"]>([]);
  const [typeFilterSupported, setTypeFilterSupported] = useState(false);
  const [offset, setOffset] = useState(0);
  const [list, setList] = useState<ContractList | null>(null);
  const [listError, setListError] = useState("");
  const listRequest = useRef(0);
  const unidentified = status === "unidentified";
  const [wml,setWml]=useState(false);
  useEffect(() => setWml(selectedRoyaltyScope() === "wml"),[]);
  const [detail, setDetail] = useState<ContractDetail | null>(null);
  const [draft, setDraft] = useState<Split | null>(null);
  const [openAgreementId, setOpenAgreementId] = useState<string | null>(null);
  const [closed, setClosed] = useState(false);
  const [preparingChange, setPreparingChange] = useState(false);
  const [creatingContract, setCreatingContract] = useState<{ kind: "distribution" | "artist"; agreementId: string } | null>(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [editingArtist, setEditingArtist] = useState<string | null>(null);
  const [leaveForDashboard, setLeaveForDashboard] = useState(false);
  const [createdVideo, setCreatedVideo] = useState("");
  const [associating, setAssociating] = useState<UnidentifiedIncome | null>(null);
  const [associationValidation, setAssociationValidation] = useState<AssociationValidation>({ loading: true, pending: 0, error: "" });
  const [associationRefresh, setAssociationRefresh] = useState(0);
  const [selectedIsrcs, setSelectedIsrcs] = useState<string[]>([]);
  const [bulkOpen, setBulkOpen] = useState(false);
  const selectable = canEdit && !wml && status === "open";
  const hasFilters = Boolean(appliedKeyword || sourceAccount || status !== "all" || contractType !== "all");
  useEffect(() => { setSelectedIsrcs([]); }, [appliedKeyword, sourceAccount, status, contractType, offset]);

  const loadList = useCallback(async () => {
    const requestId = ++listRequest.current;
    setLoading(true);
    setList(null);
    setListError("");
    try {
      const params = new URLSearchParams({ include_income: "false", status, commercialization: contractType, limit: String(PAGE_SIZE), offset: String(offset) });
      if (appliedKeyword) params.set("keyword", appliedKeyword);
      if (sourceAccount) {
        const [source, account] = sourceAccount.split("/");
        params.set("source", source);
        params.set("account", account);
      }
      const result = await requestJson<ContractList>(`/api/master-contracts?${params}`);
      if (requestId === listRequest.current) {
        setList(result);
        setSourceAccounts(result.source_accounts || []);
        if (status !== "unidentified") setTypeFilterSupported(result.commercialization_filter_supported === true);
      }
    } catch (error) {
      if (requestId === listRequest.current) {
        const message = error instanceof Error ? error.message : "No se pudo cargar Contratos.";
        setListError(message);
        onMessage({ type: "error", text: message });
      }
    } finally {
      if (requestId === listRequest.current) setLoading(false);
    }
  }, [appliedKeyword, contractType, offset, onMessage, sourceAccount, status]);

  useEffect(() => { void loadList(); }, [loadList]);
  useEffect(() => {
    if (!editingArtist && !leaveForDashboard && !creatingContract) return;
    const previousFocus = document.activeElement as HTMLElement | null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const frame = requestAnimationFrame(() => document.querySelector<HTMLElement>('[role="dialog"] button')?.focus());
    function trapFocus(event: KeyboardEvent) {
      if (event.key === "Escape" && leaveForDashboard && !saving) { setLeaveForDashboard(false); return; }
      if (event.key !== "Tab") return;
      const controls = [...(document.querySelector('[role="dialog"]')?.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled)') || [])].filter((item) => item.offsetParent !== null);
      const first = controls[0], last = controls.at(-1);
      if ((event.shiftKey && document.activeElement === first) || (!event.shiftKey && document.activeElement === last)) {
        event.preventDefault(); (event.shiftKey ? last : first)?.focus();
      }
    }
    document.addEventListener("keydown", trapFocus);
    return () => {
      cancelAnimationFrame(frame); document.removeEventListener("keydown", trapFocus);
      document.body.style.overflow = overflow; previousFocus?.focus();
    };
  }, [editingArtist, leaveForDashboard, creatingContract, saving]);

  async function openDetail(isrc: string) {
    setLoading(true);
    try {
      const loaded = await requestJson<ContractDetail>(`/api/master-contracts/${encodeURIComponent(isrc)}?include_income=false`);
      loaded.isrc_amount_usd ??= loaded.amount_usd;
      loaded.associated_amount_usd ??= 0;
      loaded.associated_income_groups ??= [];
      setDetail(loaded);
      setDraft(structuredClone(loaded.split));
      setOpenAgreementId(visibleAgreements(loaded.split.agreements, loaded.split, loaded.first_statement_date)[0]?.id || null);
      setClosed(loaded.closed);
      setPreparingChange(false);
      setAssociationValidation({ loading: true, pending: 0, error: "" });
    } catch (error) {
      onMessage({ type: "error", text: error instanceof Error ? error.message : "No se pudo abrir el ISRC." });
    } finally {
      setLoading(false);
    }
  }

  const dirty = detail && draft && (
    JSON.stringify(draft) !== JSON.stringify(preparingChange && detail.contract_change?.status === "pending" ? detail.contract_change.split : detail.split)
    || closed !== detail.closed
    || (!detail.closed && detail.version > 0 && Object.keys(detail.participant_proposal?.added || {}).length > 0)
  );
  const canEditCurrent = canEdit && (!closed || preparingChange || (!detail?.contract_changes_supported && canApprove));
  const agreements = draft ? visibleAgreements(draft.agreements, draft, detail?.first_statement_date || null) : [];
  const activeAgreement = agreements.find((item) => item.id === openAgreementId);
  const allocation = draft ? agreementAllocation(activeAgreement, draft) : null;
  const totals = allocation ? allocationTotals(activeAgreement, allocation) : { master: 0, participation: 0, general: 0 };
  const errors = draft ? [...contractErrors(agreements, draft), ...(agreements.some((agreement) => agreementAllocation(agreement, draft).participants.length > 10)
    ? ["La ficha supera diez participantes adicionales. Quitá los que no correspondan antes de guardar."] : []),
    ...(detail?.distribution_recipients_supported !== true && agreements.some(agreement => agreement.distribution_recipients != null)
      ? ["La version del servicio no admite estos destinatarios. Volve a abrir la ficha antes de guardar."] : [])] : [];
  const associationsIncomplete = associationValidation.loading || !!associationValidation.error || associationValidation.pending > 0;
  const completionIssues = draft ? agreementCompletionIssues(agreements, draft) : [];

  function returnToList() {
    if (dirty && !window.confirm("Hay cambios sin guardar. ¿Volver al catálogo?")) return;
    setDetail(null);
    setDraft(null);
    setOpenAgreementId(null);
    void loadList();
  }

  function updateDraft(patch: Partial<Split>) {
    setDraft((current) => current ? { ...current, ...patch } : current);
  }

  function prepareChange() {
    if (!detail) return;
    const change = detail.contract_change;
    if (change?.status === "pending" && change.base_version !== detail.version) {
      onMessage({ type: "error", text: "La ficha aprobada cambió. Descartá el cambio anterior y preparalo sobre la versión vigente." }); return;
    }
    setDraft(structuredClone(change?.status === "pending" ? change.split : detail.split));
    setPreparingChange(true);
  }

  async function discardChange() {
    if (!detail || !window.confirm("¿Descartar el cambio en preparación? La ficha aprobada seguirá igual.")) return;
    setSaving(true);
    try {
      const change = detail.contract_change;
      if (change?.status === "pending") {
        const result = await requestJson<ContractChange>(`/api/master-contracts/${encodeURIComponent(detail.isrc)}/change?expected_version=${change.version}`, { method: "DELETE" });
        setDetail({ ...detail, contract_change: result });
      }
      setDraft(structuredClone(detail.split)); setPreparingChange(false);
      onMessage({ type: "ok", text: "Cambio descartado. La ficha aprobada sigue cerrada y sin modificaciones." });
    } catch (error) { onMessage({ type: "error", text: error instanceof Error ? error.message : "No se pudo descartar el cambio." }); }
    finally { setSaving(false); }
  }

  function contractFor(artist: string): ArtistContract | undefined {
    return detail?.artist_contracts.find((item) => artistKey(item.artist_name) === artistKey(artist));
  }

  function applyPrincipalContract(contract: ArtistContract) {
    if (!draft || !activeAgreement || !allocation) return;
    if (activeAgreement.commercialization === "master" && activeAgreement.contract_kind !== "project") {
      const simple = simpleMasterAgreement(activeAgreement, allocation, artistBeneficiaries(contract));
      if (simple?.allocation) simple.allocation.principal_rule = { treatment: "direct", contract_artist: contract.artist_name, contract_version: contract.version };
      if (simple) updateDraft({ has_contract: contract.has_contract,
        agreements: agreements.map((item) => item.id === activeAgreement.id ? simple : item) });
      return;
    }
    if (contract.beneficiaries != null || !contract.is_project) {
      const solo = allocation.participants.length === 0;
      updateDraft({ has_contract: contract.has_contract, agreements: agreements.map((item) => item.id === activeAgreement.id
        ? { ...item, contract_kind: solo ? "simple" : item.contract_kind, master_pool_percent: solo ? 0 : item.master_pool_percent, allocation: {
          ...allocation, principal_percent: solo ? 100 : allocation.principal_percent,
          principal_rule: { treatment: "artist_contract", beneficiaries: structuredClone(artistBeneficiaries(contract)),
            contract_artist: contract.artist_name, contract_version: contract.version },
        } } : item) });
      return;
    }
    const nextAllocation = {
      ...allocation, indyana_percent: contract.indyana_percent,
      principal_percent: allocation.participants.length === 0 ? 100 - contract.indyana_percent : allocation.principal_percent,
      apply_guest_contracts: contract.is_project,
      principal_rule: { treatment: contract.is_project && activeAgreement.commercialization !== "distribution" ? "project_owners" as const : "direct" as const },
    };
    updateDraft({
      has_contract: contract.has_contract,
      agreements: agreements.map((item) => item.id === activeAgreement.id
        ? { ...item, allocation: nextAllocation, master_pool_percent: contract.indyana_percent,
          contract_kind: contract.is_project && item.commercialization !== "distribution" ? "project" : "simple" } : item),
    });
  }

  async function save(nextClosed = closed, completeReview = false, approveChange = false) {
    if (!detail || !draft || (!canEditCurrent && !(canEdit && canApprove && detail.closed))) return;
    if (errors.length) { onMessage({ type: "error", text: errors[0] }); return; }
    if ((completeReview || approveChange || (nextClosed && !detail.closed)) && associationsIncomplete) {
      onMessage({ type: "error", text: associationValidation.error || (associationValidation.loading
        ? "Esperá a que termine la validación de códigos asociados."
        : `Hay ${associationValidation.pending} códigos por validar. Incluí o descartá las propuestas antes de cerrar.`) });
      return;
    }
    setSaving(true);
    try {
      let changeVersion: number | undefined;
      if (preparingChange) {
        const change = await requestJson<ContractChange>(`/api/master-contracts/${encodeURIComponent(detail.isrc)}/change`, {
          method: "PUT", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ split: { ...draft, agreements }, base_version: detail.version,
            expected_version: detail.contract_change?.version || 0 }),
        });
        setDetail(current => current ? { ...current, contract_change: change } : current);
        setDraft(structuredClone(change.split));
        if (!approveChange) {
          onMessage({ type: "ok", text: "Cambio guardado en preparación. La ficha aprobada sigue cerrada y se usa en las liquidaciones." });
          return true;
        }
        changeVersion = change.version;
      }
      if (agreements.some((item) => item.allocation_model === "pools") && !detail.pool_contracts_supported) {
        const current = await requestJson<ContractDetail>(`/api/master-contracts/${encodeURIComponent(detail.isrc)}?include_income=false`);
        if (!current.pool_contracts_supported) throw new Error("El servicio de contratos se está actualizando. Tu borrador no se guardó; volvé a intentar en unos minutos.");
        setDetail((value) => value ? { ...value, pool_contracts_supported: true } : value);
      }
      const saved = await requestJson<{
        split: Split; closed: boolean; version: number;
        updated_by: string; updated_at: string;
        association_review_pending?: boolean; association_pending_count?: number; contract_change?: ContractChange;
      }>(`/api/master-contracts/${encodeURIComponent(detail.isrc)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          split: { ...draft, agreements },
          closed: nextClosed,
          expected_version: detail.version,
          complete_association_review: completeReview,
          change_draft_version: changeVersion,
        }),
      });
      setDetail({ ...detail, ...saved, participant_proposal: null });
      setDraft(structuredClone(saved.split));
      setClosed(saved.closed);
      setPreparingChange(false);
      onMessage({ type: "ok", text: saved.closed ? "Reparto guardado y cerrado. Se usa automáticamente en dashboards y reportes contractuales." : "Borrador guardado." });
      void loadList();
      return true;
    } catch (error) {
      if (nextClosed || completeReview || approveChange) {
        // Keep the operator's draft, but do not keep a stale "validation complete"
        // indicator after the server rejected a closing or association review.
        setAssociationValidation({ loading: true, pending: 0, error: "" });
        setAssociationRefresh(value => value + 1);
      }
      onMessage({ type: "error", text: error instanceof Error ? error.message : "No se pudo guardar el reparto." });
      return false;
    } finally {
      setSaving(false);
    }
  }

  function openDashboard() {
    if (!detail || !onOpenDashboard) return;
    if (dirty) { setLeaveForDashboard(true); return; }
    onOpenDashboard({ isrc: detail.isrc, title: detail.title });
  }

  function submitSearch(event: FormEvent) {
    event.preventDefault();
    setOffset(0);
    setAppliedKeyword(keyword.trim());
    if (keyword.trim() === appliedKeyword && offset === 0) void loadList();
  }

  if (mode === "distribution") return <DistributionContractsPanel canEdit={canEdit} onBack={() => setMode("isrc")} onMessage={onMessage} />;
  if (mode === "artists") return <ArtistContractsPanel canEdit={canEdit} onBack={() => setMode("isrc")} onMessage={onMessage} />;
  if (bulkOpen) return <BulkContractsPanel items={(list?.items || []).filter((item) => selectedIsrcs.includes(item.isrc))}
    canApprove={canApprove} onBack={() => { setBulkOpen(false); setSelectedIsrcs([]); void loadList(); }}
    onOpen={(isrc) => { setBulkOpen(false); void openDetail(isrc); }} />;

  if (detail && draft && allocation) {
    const artistOptions = [...new Set([...detail.artist_suggestions.artists, ...detail.artist_contracts.map((item) => item.artist_name)])];
    return (
      <section className={`${styles.workspace} ${styles.contractSheet}`}>
        <header className={styles.detailHeader}>
          <button type="button" className={styles.iconButton} title="Volver al catálogo" aria-label="Volver al catálogo" onClick={returnToList}><ArrowLeft size={19} /></button>
          <div className={styles.heading}>
            <span>Contratos / {detail.isrc}</span>
            <h1>{onOpenDashboard ? <button type="button" className={styles.dashboardTitle} title="Ver ingresos de este tema en el dashboard" onClick={openDashboard}>{detail.title || "Sin título"}<Link2 size={16} /></button> : detail.title || "Sin título"}</h1>
            <p>{detail.artist_suggestions.artists.join(", ") || "Participantes por confirmar"}</p>
          </div>
          <span className={`${styles.status} ${closed && !associationValidation.pending ? styles.closed : styles.open}`}>{associationValidation.pending ? "Revisión pendiente" : closed ? "Cerrado" : "Abierto"}</span>
        </header>
        {detail.artist_model_proposal && !detail.version && <p className={styles.fieldHint} role="status">{detail.artist_model_proposal.message}</p>}
        <div className={styles.identityLine}>
          <div><span>{detail.isrc.startsWith("VIDEO:") ? "ID de video" : "ISRC"}</span><strong>{detail.isrc.replace(/^VIDEO:/, "")}</strong></div>
          <div><span>Período de reportes</span><strong>{detail.first_month || "-"} a {detail.last_month || "-"}</strong></div>
          <div><span>Distribuidoras</span><strong>{detail.sources || "-"}</strong></div>
        </div>

        {wml && <WmlReferences isrc={detail.isrc} />}
        {!wml && closed && associationValidation.pending > 0 && <p className={styles.warning} role="status">Hay {associationValidation.pending} códigos por validar. La revisión de asociaciones está abierta; el reparto aprobado sigue vigente para los ingresos ya identificados.</p>}
        {!wml && detail.closed && detail.contract_changes_supported && <section className={styles.changeNotice} aria-label="Versión aprobada">
          <div><strong>Ficha cerrada · versión {detail.version}</strong><p>{preparingChange
            ? "Estás preparando un cambio. Las liquidaciones siguen usando la versión aprobada hasta que confirmes el cambio."
            : detail.contract_change?.status === "pending" ? "Hay un cambio en preparación. La versión aprobada sigue vigente."
            : "Podés preparar otro acuerdo o corregir esta ficha conservando la versión aprobada."}</p></div>
          {canEdit && !preparingChange && <button type="button" className={styles.secondaryButton} disabled={saving} onClick={prepareChange}>{detail.contract_change?.status === "pending" ? "Continuar cambio" : "Preparar cambio"}</button>}
          {canEdit && (preparingChange || detail.contract_change?.status === "pending") && <button type="button" className={styles.textAction} disabled={saving} onClick={() => void discardChange()}>Descartar cambio</button>}
        </section>}
        <ContractAssociationsPanel key={detail.isrc} isrc={detail.isrc} version={detail.version} canEdit={(canEditCurrent || (canEdit && canApprove)) && !saving}
          refreshRevision={associationRefresh}
          choices={draft.code_association_overrides || []} onChange={(choices) => updateDraft({ code_association_overrides: choices })}
          onValidationChange={setAssociationValidation} />
        {!wml && closed && !preparingChange && (detail.association_review_pending || dirty) && canEdit && canApprove && <button type="button" className={styles.primaryButton} disabled={saving || associationsIncomplete || errors.length > 0} onClick={() => void save(closed, true)}>Finalizar revisión de asociaciones</button>}

        <div className={styles.contractSheetBody}>
          <div className={styles.formColumn}>
            {errors.length > 0 && <div className={styles.validationErrors} role="alert">{errors.map((error) => <p key={error}>{error}</p>)}</div>}
            <MasterAgreementsEditor
              allowHistoryStart={detail.contract_history_start_supported}
              songLayout
              showConditions={!wml}
              agreements={agreements}
              fallbackAllocation={draft}
              canEdit={canEditCurrent}
              artistOptions={artistOptions}
              firstStatementDate={detail.first_statement_date}
              openId={openAgreementId}
              onOpenChange={setOpenAgreementId}
              onChange={(next) => updateDraft({ agreements: next })}
              renderContractTools={!wml ? agreement => <AgreementContractTools key={agreement.id} agreement={agreement} allocation={allocation}
                models={detail.artist_contract_templates || []} catalogArtists={detail.artist_suggestions.artists} canEdit={canEditCurrent}
                contracts={detail.distribution_contracts || []}
                onCreate={kind => setCreatingContract({ kind, agreementId: agreement.id })}
                onArtistChange={next => updateDraft({ has_contract: true,
                  agreement_confirmed: !!repartition(next, agreementAllocation(next, draft)),
                  agreements: agreements.map(item => item.id === next.id ? next : item) })}
                onDistributionChange={next => updateDraft({ has_contract: true, agreements: agreements.map(item => item.id === next.id ? next : item) })}
                legacyArtist={(agreement.allocation_model === "pools" || (agreement.commercialization === "master" && agreement.contract_kind !== "project")) && contractFor(allocation.principal) ? <div className={styles.contractReference}>
                <span>Contrato de {contractFor(allocation.principal)?.artist_name}: {artistBeneficiaries(contractFor(allocation.principal)!).map((item) => `${item.name}: ${percent(item.percent || 0)}%`).join(" · ")}</span>
                {canEditCurrent && <button type="button" className={styles.secondaryButton} onClick={() => applyPrincipalContract(contractFor(allocation.principal)!)}>Usar propuesta</button>}
              </div> : null} /> : undefined}
              renderContent={agreement => <>
              <PoolsAllocationEditor agreement={agreement} allocation={allocation} canEdit={canEditCurrent}
                distributionRecipientsSupported={detail.distribution_recipients_supported === true}
                artistOptions={artistOptions} artistContracts={detail.artist_contracts} onEditArtist={setEditingArtist}
                artistModels={detail.artist_contract_links_supported ? detail.artist_contract_templates : []}
                onChange={(next) => updateDraft({ agreements: agreements.map((item) => item.id === next.id ? next : item) })} />
              <div className={styles.totalsGrid}>
                {!(activeAgreement?.commercialization === "master" && activeAgreement.contract_kind !== "project") && <>
                <div><span>{activeAgreement?.allocation_model === "pools" && activeAgreement.commercialization === "distribution" ? "Total comercialización" : "Total master"}</span><strong>{percent(totals.master)}%</strong></div>
                <div><span>Total participaciones</span><strong>{percent(totals.participation)}%</strong></div>
                </>}
                <div className={Math.abs(totals.general - 100) < .0001 ? styles.totalOk : totals.general > 100 ? styles.totalError : styles.totalPending}><span>Total general</span><strong>{percent(totals.general)}%</strong><small>{Math.abs(totals.general - 100) < .0001 ? "Cuadra" : totals.general < 100 ? `Faltan ${percent(100 - totals.general)} puntos` : `Excede ${percent(totals.general - 100)} puntos`}</small></div>
              </div>
              <details className={styles.inlineRepartition}>
                <summary>Ver reparto final</summary>
                {(() => {
                  const shares = repartition(agreement, allocation);
                  return shares ? <div className={styles.previewRows}>
                    {shares.map(item => <div key={artistKey(item.artist)}><span>{item.artist}</span><strong>{percent(item.percent)}%</strong>
                      <details className={styles.previewOrigins}><summary>Ver cómo se calcula</summary>{item.origins.map((origin, position) => <p key={position}>{origin.label}: {percent(origin.percent)}% del total</p>)}</details>
                    </div>)}
                    <div className={styles.previewTotal}><span>Total del reparto</span><strong>{percent(shares.reduce((sum, item) => sum + item.percent, 0))}%</strong></div>
                  </div> : <p className={styles.fieldHint}>Completá los participantes y un reparto que sume 100% para ver los porcentajes finales.</p>;
                })()}
              </details>
              </>}
            />

            <section className={styles.contractSheetFooter}>
              <label className={styles.checkboxLine}>
                <input type="checkbox" disabled={!canEditCurrent} checked={draft.agreement_confirmed} onChange={(event) => updateDraft({ agreement_confirmed: event.target.checked })} />
                <span>Acuerdo y porcentajes confirmados</span>
              </label>
              <details className={styles.agreementName}><summary>Notas del tema</summary><label className={styles.notesLabel}>Notas del acuerdo<textarea disabled={!canEditCurrent} rows={3} value={draft.notes} onChange={(event) => updateDraft({ notes: event.target.value })} /></label></details>
              <p className={styles.sheetPending} role="status">{associationValidation.loading ? "Verificando códigos asociados..." : associationValidation.error || (associationValidation.pending ? `${associationValidation.pending} códigos por validar.`
                : completionIssues.length ? completionIssues.join(" ")
                : !draft.agreement_confirmed ? "Falta confirmar el acuerdo y los porcentajes." : preparingChange ? "Cambio completo y códigos validados. Podés confirmar y aplicar el cambio." : closed ? "Reparto cerrado." : "Reparto completo y códigos validados. Podés cerrar la ficha.")}</p>
              {detail.updated_at && <p className={styles.auditLine}>Último guardado: {detail.updated_at} por {detail.updated_by || "-"}.</p>}
              <div className={styles.actions}>
                {canEditCurrent && <button type="button" className={styles.secondaryButton} disabled={saving || errors.length > 0 || (!dirty && detail.version > 0)} onClick={() => void save()}><FilePenLine size={16} />{saving ? "Guardando..." : preparingChange ? "Guardar cambio en preparación" : "Guardar"}</button>}
                {canApprove && canEdit && (!closed || preparingChange || !detail.contract_changes_supported) && <button type="button" className={styles.primaryButton} disabled={saving || errors.length > 0 || ((!closed || preparingChange) && (associationsIncomplete || !draft.agreement_confirmed
                  || agreements.some(item => (!item.effective_from && !item.effective_from_history) || !repartition(item, agreementAllocation(item, draft)))))} onClick={() => {
                    if (preparingChange && !window.confirm("¿Confirmar y aplicar este cambio? Las liquidaciones nuevas usarán las vigencias y repartos que revisaste. Se conservará el historial anterior.")) return;
                    void save(preparingChange || !closed, false, preparingChange);
                  }}><Check size={16} />{preparingChange ? "Confirmar y aplicar cambio" : closed ? "Reabrir" : "Cerrar reparto"}</button>}
              </div>
              {detail.closed && !preparingChange && detail.contract_changes_supported && canApprove && <details className={styles.agreementName}><summary>Retirar aprobación</summary>
                <p className={styles.fieldHint}>Usá esta opción solo si el reparto aprobado deja de ser válido. Los ingresos quedarán pendientes hasta volver a cerrar la ficha.</p>
                <button type="button" className={styles.textAction} disabled={saving || !!dirty} onClick={() => {
                  if (window.confirm("¿Reabrir la ficha y retirar su reparto de las liquidaciones? Para preparar otro acuerdo sin retirar el actual, elegí Preparar cambio.")) void save(false);
                }}>Reabrir ficha</button>
              </details>}
            </section>
          </div>

            <details className={styles.evidenceBand}>
              <summary>Participantes informados en el catálogo</summary>
              <p>{detail.artist_suggestions.artists.join(", ") || "Sin nombres detectados"}</p>
              {detail.artist_suggestions.warnings.map((warning) => <p className={styles.warning} key={warning}>{warning}</p>)}
              <details><summary>Ver campos de origen</summary>
                {detail.artist_suggestions.evidence.map((item, index) => <div className={styles.evidenceRow} key={index}><strong>{item.source} · {item.field}{item.used === false ? " (contexto)" : ""}</strong><span>{item.raw}</span></div>)}
              </details>
            </details>
        </div>
        {leaveForDashboard && <div className={styles.modalBackdrop}>
          <div className={styles.leaveDialog} role="dialog" aria-modal="true" aria-labelledby="leave-contract-title">
            <h2 id="leave-contract-title">Hay cambios sin guardar</h2>
            <p>Guardá el contrato antes de ver los ingresos del tema.</p>
            <div className={styles.actions}>
              <button type="button" className={styles.secondaryButton} disabled={saving} onClick={() => setLeaveForDashboard(false)}>Seguir en el contrato</button>
              <button type="button" className={styles.primaryButton} disabled={saving || errors.length > 0} onClick={async () => {
                if (await save()) { setLeaveForDashboard(false); onOpenDashboard?.({ isrc: detail.isrc, title: detail.title }); }
              }}>{saving ? "Guardando..." : "Guardar y ver ingresos"}</button>
            </div>
          </div>
        </div>}
        {editingArtist && <div className={styles.modalBackdrop}>
          <div className={styles.artistModal} role="dialog" aria-modal="true" aria-label={`Contrato de ${editingArtist}`}>
            <ArtistContractsPanel canEdit={canEditCurrent} initialArtist={editingArtist} onBack={() => setEditingArtist(null)} onMessage={onMessage}
              onSaved={(items) => setDetail((current) => current ? { ...current, artist_contracts: items.filter((item) => item.is_active) } : current)}
              onModelsSaved={items => setDetail(current => current ? { ...current, artist_contract_templates: items } : current)} />
          </div>
        </div>}
        {creatingContract && <div className={styles.modalBackdrop}>
          <div className={styles.artistModal} role="dialog" aria-modal="true" aria-label="Crear contrato sin salir del tema">
            <p className={styles.fieldHint}>El tema conserva lo que estás cargando. Al guardar el contrato, se completará el acuerdo que elegiste; después podés revisar y guardar la ficha.</p>
            {creatingContract.kind === "distribution" ? <DistributionContractsPanel createOnly initialName={allocation.principal} canEdit={canEditCurrent}
              onBack={() => setCreatingContract(null)} onMessage={onMessage} onUse={contract => {
                const target = agreements.find(item => item.id === creatingContract.agreementId);
                if (target) updateDraft({ has_contract: true, agreements: agreements.map(item => item.id === target.id
                  ? applyDistributionContract(target, agreementAllocation(target, draft), contract) : item) });
                setDetail(current => current ? { ...current, distribution_contracts: [...(current.distribution_contracts || []), contract] } : current);
                setCreatingContract(null);
              }} /> : <ArtistContractsPanel createOnly initialArtist={allocation.principal} canEdit={canEditCurrent}
              onBack={() => setCreatingContract(null)} onMessage={onMessage}
              onSaved={items => setDetail(current => current ? { ...current, artist_contracts: items.filter(item => item.is_active) } : current)}
              onModelsSaved={items => setDetail(current => current ? { ...current, artist_contract_templates: items } : current)}
              onUseArtist={contract => { applyPrincipalContract(contract); setCreatingContract(null); }}
              onUseModel={model => {
                const target = agreements.find(item => item.id === creatingContract.agreementId);
                if (target) updateDraft({ has_contract: true, agreements: agreements.map(item => item.id === target.id
                  ? applyArtistContractModel(model, target, agreementAllocation(target, draft), detail.artist_suggestions.artists) : item) });
                setCreatingContract(null);
              }} />}
          </div>
        </div>}
      </section>
    );
  }

  return (
    <section className={styles.workspace}>
      <header className={styles.listHeader}>
        <div className={styles.heading}><span>Catálogo y distribución</span><h1>Contratos</h1><p>Participantes, porcentajes y códigos asociados por ISRC.</p></div>
        {!wml && <><button type="button" className={styles.secondaryButton} onClick={() => setMode("artists")}>Contratos de artistas</button>
        <button type="button" className={styles.secondaryButton} onClick={() => setMode("distribution")}>Contratos de distribución</button></>}
        <button type="button" className={styles.iconButton} title="Actualizar catálogo" aria-label="Actualizar catálogo" disabled={loading} onClick={() => void loadList()}><RefreshCw size={18} /></button>
      </header>
      <form className={styles.toolbar} onSubmit={submitSearch}>
        <div className={styles.searchRow}>
          <div className={styles.searchBox}><Search size={18} aria-hidden="true" /><input aria-label={unidentified ? "Buscar tema, artista o código" : "Buscar tema, artista o ISRC"} value={keyword} onChange={(event) => setKeyword(event.target.value)} placeholder={unidentified ? "Buscar tema, artista o código" : "Buscar tema, artista o ISRC"} /></div>
          <button type="submit" className={styles.secondaryButton}>Buscar</button>
          <select className={styles.sourceFilter} aria-label="Distribuidora y cuenta" title="Distribuidora y cuenta" value={sourceAccount} disabled={loading} onChange={(event) => { setSourceAccount(event.target.value); setOffset(0); }}>
            <option value="">Distribuidoras: todas</option>
            {sourceAccounts.map(({ source, account }) => <option key={`${source}/${account}`} value={`${source}/${account}`}>{source.toUpperCase()} / {accountLabel(account)}</option>)}
          </select>
        </div>
        <div className={styles.filterRow}>
          <div className={styles.filterGroup} role="group" aria-labelledby="contract-status-label">
            <span className={styles.filterLabel} id="contract-status-label">Estado del reparto</span>
            <div className={styles.segmented}>
              {(["all", "open", "closed", "review", "unidentified"] as const).filter((value) => !wml || (value !== "review" && value !== "unidentified")).map((value) => <button type="button" key={value} aria-pressed={status === value} className={status === value ? styles.selected : ""} onClick={() => { setStatus(value); setOffset(0); if (value === "unidentified") setContractType("all"); }}>{value === "all" ? "Todos" : value === "open" ? "Abiertos" : value === "review" ? "Por revisar" : value === "unidentified" ? "Sin identificar" : "Cerrados"}</button>)}
            </div>
          </div>
          <div className={styles.filterGroup} role="group" aria-labelledby="contract-type-label" title={unidentified ? "Disponible para temas identificados" : "Tipos registrados en la ficha, incluidas sus distintas vigencias"}>
            <span className={styles.filterLabel} id="contract-type-label"><Disc3 size={13} aria-hidden="true" />Tipo de contrato</span>
            <div className={`${styles.segmented} ${styles.typeSegmented}`}>
              {CONTRACT_TYPES.map(({ value, label }) => <button type="button" key={value} disabled={unidentified || !typeFilterSupported} aria-pressed={contractType === value} className={contractType === value ? styles.selected : ""} onClick={() => { setContractType(value); setOffset(0); }}>{label}</button>)}
            </div>
          </div>
          {hasFilters && <button type="button" className={styles.clearFilters} onClick={() => { setKeyword(""); setAppliedKeyword(""); setSourceAccount(""); setStatus("all"); setContractType("all"); setOffset(0); }}><X size={14} aria-hidden="true" />Limpiar filtros</button>}
        </div>
      </form>
      {unidentified ? <>
        <p className={styles.auditLine}>Ingresos del historial publicado sin destino válido. Las propuestas y los descartes siguen aquí hasta una inclusión válida. Los importes son los informados en el catálogo, en USD.</p>
        {listError && <p className={styles.warning} role="alert">{listError}</p>}
        <div className={styles.listMeta} aria-live="polite"><span>{list ? `${list.total.toLocaleString("es-AR")} referencias sin identificar` : listError ? "No se pudo verificar la lista" : "Verificando ingresos..."}</span>
          {list?.unidentified_summary && <span>{money(list.unidentified_summary.amount_usd)} · {list.unidentified_summary.with_candidates} con posibles destinos · {list.unidentified_summary.without_candidates} sin coincidencia</span>}</div>
        <UnidentifiedIncomeTable items={list?.unidentified_items || []} loading={loading || !list} onOpen={(isrc) => void openDetail(isrc)}
          onAssociate={canEdit ? setAssociating : undefined} />
        {createdVideo && <button type="button" className={styles.secondaryButton}
          onClick={() => void openDetail(createdVideo)}>Abrir ficha de video · {createdVideo.slice(6)}</button>}
        {associating && <AssociateIncomeDialog reference={associating} canApprove={canApprove} onClose={() => setAssociating(null)} onSaved={(isrc, created) => {
          setCreatedVideo(created ? isrc : ""); setAssociating(null); onMessage({ type: "ok", text: created ? "Ficha de video disponible. Reparto pendiente." : `Referencia asociada a ${isrc}. Contrato abierto para revision.` }); void loadList();
        }} />}
      </> : <><div className={styles.listMeta}><span>{list ? `${list.total.toLocaleString("es-AR")} fichas` : "Cargando catálogo..."}</span><span>{list?.summary.open.toLocaleString("es-AR") || "0"} abiertos · {list?.summary.closed.toLocaleString("es-AR") || "0"} repartos cerrados{!wml && ` · ${list?.summary.review || 0} por revisar`}</span></div>
      {selectable && <div className={styles.bulkToolbar}>
        <label><input type="checkbox" aria-label="Seleccionar todos los temas visibles" disabled={loading || !list?.items.length}
          checked={!!list?.items.length && list.items.every((item) => selectedIsrcs.includes(item.isrc))}
          onChange={(event) => setSelectedIsrcs(event.target.checked ? (list?.items || []).map((item) => item.isrc) : [])} />Seleccionar los visibles</label>
        <span>{selectedIsrcs.length} seleccionados</span>
        <button type="button" className={styles.primaryButton} disabled={loading || selectedIsrcs.length < 2} onClick={() => setBulkOpen(true)}>Aplicar contrato a seleccionados</button>
      </div>}
      <div className={styles.tableWrap}><table className={`${styles.table} ${selectable ? styles.selectTable : ""}`}>
        <thead><tr>{selectable && <th>Elegir</th>}<th>Tema</th><th>ISRC / Video</th><th>Crédito en catálogo</th><th>Estado</th></tr></thead>
        <tbody>
          {!loading && list?.items.length === 0 && <tr><td colSpan={selectable ? 5 : 4} className={styles.empty}>No hay ISRC para este filtro.</td></tr>}
          {(list?.items || []).map((item) => <tr key={item.isrc}>
            {selectable && <td><input type="checkbox" aria-label={`Seleccionar ${item.title || item.isrc}`} checked={selectedIsrcs.includes(item.isrc)} onChange={(event) => setSelectedIsrcs((current) => event.target.checked ? [...current, item.isrc] : current.filter((isrc) => isrc !== item.isrc))} /></td>}
            <td><button type="button" className={styles.titleButton} onClick={() => void openDetail(item.isrc)}>{item.title || "Sin título"}</button>{item.commercialization_types?.some((kind) => kind !== "pending") && <small className={styles.typeBadge}>{item.commercialization_types.filter((kind) => kind !== "pending").map((kind) => kind === "master" ? "Máster" : "Distribución").join(" · ")}</small>}</td>
            <td><button type="button" className={styles.isrcButton} onClick={() => void openDetail(item.isrc)}>{item.isrc}</button></td>
            <td className={styles.artistCell} title={item.artists_informed || ""}>{item.artists_informed || "-"}</td>

            <td><span className={`${styles.status} ${item.closed && !item.association_review_pending ? styles.closed : styles.open}`}>{item.association_review_pending ? "Revisión pendiente" : item.closed ? "Cerrado" : "Abierto"}</span>{item.association_review_pending && <small className={styles.futureNote}>{item.association_pending_count} códigos por validar{item.closed ? " · Reparto aprobado" : ""}</small>}</td>
          </tr>)}
        </tbody>
      </table></div></>}
      <div className={styles.pagination}>
        <span>{list ? `${list.offset + ((unidentified ? list.unidentified_items?.length : list.items.length) ? 1 : 0)}–${list.offset + (unidentified ? list.unidentified_items?.length || 0 : list.items.length)} de ${list.total}` : ""}</span>
        <button type="button" className={styles.iconButton} title="Página anterior" aria-label="Página anterior" disabled={loading || (list?.offset ?? offset) === 0} onClick={() => setOffset(Math.max(0, (list?.offset ?? offset) - PAGE_SIZE))}><ChevronLeft size={18} /></button>
        <button type="button" className={styles.iconButton} title="Página siguiente" aria-label="Página siguiente" disabled={loading || !list || list.offset + PAGE_SIZE >= list.total} onClick={() => setOffset((list?.offset ?? offset) + PAGE_SIZE)}><ChevronRight size={18} /></button>
      </div>
    </section>
  );
}

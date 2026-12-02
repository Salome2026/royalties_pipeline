"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { ArrowLeft, FilePenLine, Plus, RefreshCw, Search, Trash2 } from "lucide-react";
import styles from "./MasterContractsModule.module.css";
import { beneficiaryErrors, beneficiaryKey, type ContractBeneficiary } from "./contractLogic";
import { ArtistContractModelEditor } from "./ArtistContractModelEditor";
import { artistModelBeneficiaries, type ArtistContractModel } from "./artistContractModelLogic";

export type ArtistContract = {
  number?: number | null;
  artist_key: string;
  artist_name: string;
  indyana_percent: number;
  beneficiaries?: ContractBeneficiary[] | null;
  has_contract: boolean;
  effective_from: string | null;
  is_project: boolean;
  is_active: boolean;
  notes: string;
  version: number;
  updated_by: string;
  updated_at: string;
};

type Draft = Pick<ArtistContract, "artist_name" | "effective_from" | "is_project" | "is_active" | "notes"> & {
  indyana_percent: number | null;
  beneficiaries: ContractBeneficiary[];
  has_contract: boolean | null;
  version: number;
};
type Message = { type: "ok" | "error"; text: string };

const blankDraft = (): Draft => ({
  artist_name: "", indyana_percent: null, has_contract: null,
  beneficiaries: [{ name: "Indyana", percent: null }, { name: "", percent: null }],
  effective_from: null, is_project: false, is_active: true, notes: "", version: 0,
});

export const artistBeneficiaries = (item: ArtistContract): ContractBeneficiary[] =>
  item.beneficiaries ?? [{ name: "Indyana", percent: item.indyana_percent },
    { name: item.artist_name, percent: 100 - item.indyana_percent }];

function contractDraft(item: ArtistContract): Draft {
  return { ...item, beneficiaries: structuredClone(artistBeneficiaries(item)) };
}

export function ArtistContractsPanel({ canEdit, onBack, onMessage, initialArtist, onSaved, onModelsSaved, createOnly = false, onUseModel, onUseArtist }: {
  canEdit: boolean;
  onBack: () => void;
  onMessage: (message: Message | null) => void;
  initialArtist?: string;
  onSaved?: (items: ArtistContract[]) => void;
  onModelsSaved?: (models: ArtistContractModel[]) => void;
  createOnly?: boolean;
  onUseModel?: (model: ArtistContractModel) => void;
  onUseArtist?: (artist: ArtistContract) => void;
}) {
  const [items, setItems] = useState<ArtistContract[]>([]);
  const [models, setModels] = useState<ArtistContractModel[]>([]);
  const [kind, setKind] = useState<"beneficiaries" | "pools">("beneficiaries");
  const [modelDirty, setModelDirty] = useState(false);
  const [modelSaving, setModelSaving] = useState(false);
  const [editorRevision, setEditorRevision] = useState(0);
  const [query, setQuery] = useState("");
  const [draft, setDraft] = useState<Draft>(blankDraft);
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [saving, setSaving] = useState(false);
  const initialized = useRef(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const responses = await Promise.all([fetch("/api/master-contract-artists", { cache: "no-store" }),
        fetch("/api/master-contract-templates", { cache: "no-store" })]);
      const [data, templates] = await Promise.all(responses.map(response => response.json()));
      const modelsUnsupported = data.reports_effective === false && responses[1].status === 400;
      if (!responses[0].ok || (!responses[1].ok && !modelsUnsupported)) throw new Error(data.error || templates.error || "No se pudieron cargar los contratos.");
      setItems(data.items);
      setModels(modelsUnsupported ? [] : templates.items.filter((item: ArtistContractModel) => item.template_type === "artist"));
      setLoaded(true);
      return data.items as ArtistContract[];
    } catch (error) {
      onMessage({ type: "error", text: error instanceof Error ? error.message : "No se pudieron cargar los contratos." });
    } finally {
      setLoading(false);
    }
  }, [onMessage]);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!loaded || loading || initialized.current) return;
    initialized.current = true;
    if (createOnly) {
      setSelectedKey(null); setKind("pools");
      setDraft({ ...blankDraft(), artist_name: initialArtist || "", beneficiaries: [{ name: "Indyana", percent: null }, { name: initialArtist || "", percent: null }] });
      return;
    }
    const item = initialArtist ? items.find((row) => beneficiaryKey(row.artist_name) === beneficiaryKey(initialArtist)) : items[0];
    const model = initialArtist ? models.find(row => beneficiaryKey(row.artist_name) === beneficiaryKey(initialArtist)) : !item ? models[0] : undefined;
    if (initialArtist) setQuery(initialArtist);
    setSelectedKey(item ? `artist:${item.artist_key}` : model ? `model:${model.number}` : null);
    setKind(!item && model ? "pools" : "beneficiaries");
    setDraft(item ? contractDraft(item) : { ...blankDraft(), artist_name: initialArtist || "",
      beneficiaries: [{ name: "Indyana", percent: null }, { name: initialArtist || "", percent: null }] });
  }, [initialArtist, items, models, loaded, loading, createOnly]);

  const filtered = useMemo(() => [
    ...items.map(item => ({ key: `artist:${item.artist_key}`, name: item.artist_name, number: item.number,
      detail: `${item.is_project ? "Proyecto" : "Artista"} · ${item.is_active ? "Activo" : "Inactivo"}`, percent: item.indyana_percent, item, model: undefined as ArtistContractModel | undefined })),
    ...models.map(model => ({ key: `model:${model.number}`, name: model.artist_name, number: model.number,
      detail: `${model.sublabel}${model.is_default ? " · Habitual" : ""}`,
      percent: artistModelBeneficiaries(model)?.find(row => beneficiaryKey(row.name) === "indyana")?.percent,
      model, item: undefined as ArtistContract | undefined })),
  ].filter(row => beneficiaryKey(`${row.number || ""} ${row.name} ${row.detail}`).includes(beneficiaryKey(query)))
    .sort((a, b) => a.name.localeCompare(b.name, "es") || (a.number || 0) - (b.number || 0)), [items, models, query]);
  const selected = items.find((item) => `artist:${item.artist_key}` === selectedKey);
  const selectedModel = models.find(model => `model:${model.number}` === selectedKey);
  const changed = kind === "pools" ? modelDirty : selected
    ? draft.artist_name !== selected.artist_name || draft.indyana_percent !== selected.indyana_percent
      || draft.has_contract !== selected.has_contract || draft.effective_from !== selected.effective_from
      || draft.is_project !== selected.is_project || draft.is_active !== selected.is_active
      || draft.notes !== selected.notes
      || JSON.stringify(draft.beneficiaries) !== JSON.stringify(artistBeneficiaries(selected))
    : Boolean(draft.artist_name.trim());

  function select(item: ArtistContract) {
    if (changed && !window.confirm("Hay cambios sin guardar. ¿Abrir otro contrato?")) return;
    setSelectedKey(`artist:${item.artist_key}`);
    setKind("beneficiaries"); setModelDirty(false);
    setDraft(contractDraft(item));
  }

  function newContract() {
    if (changed && !window.confirm("Hay cambios sin guardar. ¿Crear otro contrato?")) return;
    setSelectedKey(null);
    setKind("beneficiaries"); setModelDirty(false);
    setDraft(blankDraft());
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!canEdit || errors.length || draft.has_contract === null) return;
    setSaving(true);
    try {
      const response = await fetch("/api/master-contract-artists", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...draft, indyana_percent: draft.beneficiaries.find((item) => beneficiaryKey(item.name) === "indyana")?.percent ?? 0, expected_version: draft.version }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "No se pudo guardar el contrato.");
      setSelectedKey(`artist:${data.artist_key}`);
      setDraft(contractDraft(data));
      onMessage({ type: "ok", text: "Contrato guardado. Solo se sugerirá en fichas nuevas; los repartos guardados no cambiaron." });
      const updated = await load();
      if (updated) onSaved?.(updated);
      onUseArtist?.(data);
    } catch (error) {
      onMessage({ type: "error", text: error instanceof Error ? error.message : "No se pudo guardar el contrato." });
    } finally {
      setSaving(false);
    }
  }

  const errors = beneficiaryErrors(draft.beneficiaries);
  if (!draft.beneficiaries.some((item) => beneficiaryKey(item.name) === beneficiaryKey(draft.artist_name)))
    errors.push("El artista debe estar incluido entre los beneficiarios.");
  const total = draft.beneficiaries.reduce((sum, item) => sum + (item.percent || 0), 0);
  function updateBeneficiary(index: number, patch: Partial<ContractBeneficiary>) {
    setDraft({ ...draft, beneficiaries: draft.beneficiaries.map((item, position) => position === index ? { ...item, ...patch } : item) });
  }

  const busy = saving || modelSaving;
  return (
    <section className={styles.workspace} onKeyDown={(event) => {
      if (initialArtist && event.key === "Escape") {
        event.preventDefault(); event.stopPropagation();
        if (busy) return;
        if (!changed || window.confirm("Hay cambios sin guardar. ¿Cerrar el contrato?")) onBack();
      }
    }}>
      <header className={styles.detailHeader}>
        <button type="button" className={styles.iconButton} disabled={busy} title="Volver a repartos por ISRC" aria-label="Volver a repartos por ISRC" onClick={() => {
          if (!changed || window.confirm("Hay cambios sin guardar. ¿Volver al catálogo?")) onBack();
        }}><ArrowLeft size={19} /></button>
        <div className={styles.heading}><span>Contratos</span><h1>Contratos de artistas</h1></div>
        <button type="button" className={styles.iconButton} title="Actualizar contratos" aria-label="Actualizar contratos" disabled={busy || loading} onClick={() => {
          if (!changed || window.confirm("Hay cambios sin guardar. ¿Actualizar los contratos?")) void load().then(updated => {
            const current = updated?.find(row => `artist:${row.artist_key}` === selectedKey);
            if (current) setDraft(contractDraft(current));
            setEditorRevision(value => value + 1); setModelDirty(false);
          });
        }}><RefreshCw size={18} /></button>
      </header>
      <div className={createOnly ? styles.inlineContractForm : styles.artistLayout}>
        {!createOnly && <div className={styles.artistList}>
          <div className={styles.artistListTools}>
            <div className={styles.searchBox}><Search size={18} /><input aria-label="Buscar artista" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Artista o número" /></div>
            {canEdit && <button type="button" className={styles.iconButton} disabled={busy} title="Nuevo contrato" aria-label="Nuevo contrato" onClick={newContract}><Plus size={18} /></button>}
          </div>
          <div className={styles.listMeta}><span>{loading ? "Cargando..." : `${filtered.length} contratos`}</span></div>
          <div className={styles.artistRows}>
            {filtered.map((row) => <button type="button" key={row.key} disabled={busy} className={`${styles.artistRow} ${selectedKey === row.key ? styles.artistRowSelected : ""}`} onClick={() => {
              if (row.item) select(row.item);
              else if (!changed || window.confirm("Hay cambios sin guardar. ¿Abrir otro contrato?")) {
                setSelectedKey(row.key); setKind("pools"); setModelDirty(false);
              }
            }}>
              <span><strong>{row.number ? `${row.number} · ` : ""}{row.name}</strong><small>{row.detail}</small></span>
              {row.percent != null && <span className={styles.artistPercent}>{row.percent.toLocaleString("es-AR", { maximumFractionDigits: 4 })}%<small>Indyana</small></span>}
            </button>)}
            {!loading && filtered.length === 0 && <p className={styles.artistEmpty}>No hay contratos para esta búsqueda.</p>}
          </div>
        </div>}
        <div>
        {!selectedKey && canEdit && <label className={styles.conditionField}>Reparto del contrato<select disabled={busy || !loaded} value={kind} onChange={event => {
          if (!changed || window.confirm("Hay cambios sin guardar. ¿Cambiar el reparto del contrato?")) { setKind(event.target.value as typeof kind); setModelDirty(false); setDraft({ ...blankDraft(), artist_name: initialArtist || "", beneficiaries: [{ name: "Indyana", percent: null }, { name: initialArtist || "", percent: null }] }); }
        }}><option value="beneficiaries">Beneficiarios</option><option value="pools">Bolsas y titulares del master</option></select></label>}
        {kind === "pools" ? <ArtistContractModelEditor key={`${selectedKey || "new-model"}:${editorRevision}`} model={selectedModel} initialArtist={initialArtist} canEdit={canEdit && loaded}
          saveLabel={onUseModel ? "Guardar contrato y usar en el tema" : undefined}
          onMessage={onMessage} onDirtyChange={setModelDirty} onSavingChange={setModelSaving} onSaved={model => {
            const updated = [...models.filter(row => row.number !== model.number), model];
            setModels(updated); setSelectedKey(`model:${model.number}`); setModelDirty(false); onModelsSaved?.(updated);
            onUseModel?.(model);
          }} /> : <form className={styles.artistForm} onSubmit={(event) => void save(event)}>
          <div className={styles.sectionHeading}><h2>{selected ? `${selected.number ? `${selected.number} · ` : ""}${selected.artist_name}` : "Nuevo contrato"}</h2><span>{selected ? `Versión ${selected.version}` : "Número al guardar"}</span></div>
          <div className={styles.artistFormFields}>
            <label>Artista o proyecto<input required maxLength={200} disabled={!canEdit || Boolean(selected)} value={draft.artist_name} onChange={(event) => setDraft({ ...draft, artist_name: event.target.value, beneficiaries: draft.beneficiaries.map((item, index) => index === 1 ? { ...item, name: event.target.value } : item) })} placeholder="Nombre del artista" /></label>
            <label>¿Existe contrato?<select required disabled={!canEdit} value={draft.has_contract === null ? "unknown" : draft.has_contract ? "yes" : "no"} onChange={(event) => setDraft({ ...draft, has_contract: event.target.value === "unknown" ? null : event.target.value === "yes" })}><option value="unknown" disabled>Seleccionar</option><option value="yes">Sí</option><option value="no">No</option></select></label>
            <label>Vigente desde<input type="month" disabled={!canEdit} value={draft.effective_from || ""} onChange={(event) => setDraft({ ...draft, effective_from: event.target.value || null })} /></label>
          </div>
          <section className={styles.band}>
            <div className={styles.sectionHeading}><h2>Beneficiarios del contrato</h2><span>Total {total.toLocaleString("es-AR", { maximumFractionDigits: 4 })}%</span></div>
            <p className={styles.fieldHint}>Estos porcentajes reparten el importe que corresponde al artista en cada tema.</p>
            <div className={styles.ownerRows}>{draft.beneficiaries.map((item, index) => <div className={styles.ownerRow} key={index}>
              <label>Beneficiario {index + 1}<input required maxLength={200} disabled={!canEdit || index < 2} value={item.name} onChange={(event) => updateBeneficiary(index, { name: event.target.value })} /></label>
              <label>Porcentaje<input required type="number" min="0" max="100" step="any" disabled={!canEdit} value={item.percent ?? ""} onChange={(event) => updateBeneficiary(index, { percent: event.target.value === "" ? null : Number(event.target.value) })} /></label>
              {canEdit && index > 1 && <button type="button" className={styles.iconButton} aria-label={`Quitar beneficiario ${index + 1}`} onClick={() => setDraft({ ...draft, beneficiaries: draft.beneficiaries.filter((_, position) => position !== index) })}><Trash2 size={16} /></button>}
            </div>)}</div>
            {canEdit && <button type="button" className={styles.addButton} disabled={draft.beneficiaries.length >= 12} onClick={() => setDraft({ ...draft, beneficiaries: [...draft.beneficiaries, { name: "", percent: null }] })}><Plus size={16} />Agregar beneficiario</button>}
            {errors.map((error) => <p className={styles.warning} key={error}>{error}</p>)}
          </section>
          <label className={styles.checkboxLine}><input type="checkbox" disabled={!canEdit} checked={draft.is_project} onChange={(event) => setDraft({ ...draft, is_project: event.target.checked })} /><span>Proyecto con invitados que pueden tener contrato propio</span></label>
          <label className={styles.checkboxLine}><input type="checkbox" disabled={!canEdit} checked={draft.is_active} onChange={(event) => setDraft({ ...draft, is_active: event.target.checked })} /><span>Usar como propuesta en fichas nuevas</span></label>
          <label className={styles.notesLabel}>Notas<textarea rows={3} maxLength={3000} disabled={!canEdit} value={draft.notes} onChange={(event) => setDraft({ ...draft, notes: event.target.value })} /></label>
          <p className={styles.safetyNote}>Una ficha de ISRC puede tener un reparto distinto. Los repartos cerrados se usan automáticamente en dashboards y reportes contractuales.</p>
          {selected && <p className={styles.auditLine}>Último guardado: {selected.updated_at} por {selected.updated_by}.</p>}
          {canEdit && <div className={styles.actions}><button type="submit" className={styles.primaryButton} disabled={saving || !changed || errors.length > 0 || draft.has_contract === null}><FilePenLine size={16} />{saving ? "Guardando..." : onUseArtist ? "Guardar contrato y usar en el tema" : "Guardar contrato"}</button></div>}
        </form>}
        </div>
      </div>
    </section>
  );
}

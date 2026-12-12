"use client";

import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { AlertCircle, CheckCircle2, Clock3, Download, ExternalLink, FileSpreadsheet, FileText, Globe2, LoaderCircle, Plus, Rows3, Search, SlidersHorizontal, X } from "lucide-react";
import { PeriodControl } from "../../components/PeriodControl";
import { isResolvedPeriodInvalid, resolvePeriod, type PeriodSelection } from "../../lib/period";
import { prepareContractArtists, resolveContractArtist } from "./contractArtistSelection";
import { ContractNumberFilter } from "./ContractNumberFilter";
import { parseContractNumbers } from "./contractNumberSelection";
import {
  createRoyaltyReportJob,
  requestRecentRoyaltyReportJobs,
  requestRoyaltyDetailCount,
  requestRoyaltyReportOptions,
  requestContractReportArtists,
  requestRoyaltyReportJob,
  royaltyReportJobDownloadUrl,
  type RoyaltyMatchMode,
  type RoyaltyDetailMode,
  type RoyaltyPeriodBasis,
  type RoyaltyReportJob,
  type RoyaltyReportOptions,
  type RoyaltyReportOutput,
  type RoyaltyReportPayload,
} from "./api";
import styles from "./RoyaltyReportModule.module.css";
import { selectedRoyaltyScope } from '../wml/WmlScopeControl';

type Message = { type: "ok" | "error"; text: string };

type Props = {
  onMessage: (message: Message | null) => void;
};

function ReportDownloadLinks({ job }: { job: RoyaltyReportJob }) {
  const files = job.download_files ?? [{ part: "primary" as const, name: job.result_filename || "" }];
  return (
    <span className={styles.downloadLinks}>
      {files.map((file) => (
        <a key={file.part} href={royaltyReportJobDownloadUrl(job.id, file.part)} title={file.name}>
          <Download size={16} aria-hidden="true" />
          {file.part === "detail" ? "CSV de detalle" : job.output_format === "executive_pdf" ? "PDF" : "Excel"}
        </a>
      ))}
    </span>
  );
}

export function RoyaltyReportModule({ onMessage }: Props) {
  const [output, setOutput] = useState<RoyaltyReportOutput>("excel");
  const [executiveMode, setExecutiveMode] = useState<"income" | "contractual" | "artist_settlement">("income");
  const [includeContracts, setIncludeContracts] = useState(false);
  const [includeAssociated, setIncludeAssociated] = useState(false);
  const [contractColumns, setContractColumns] = useState<"matching" | "all">("all");
  const [contractArtists, setContractArtists] = useState<string[]>([]);
  const [artistOptions, setArtistOptions] = useState<string[]>([]);
  const [artistSearch, setArtistSearch] = useState("");
  const [artistError, setArtistError] = useState("");
  const individual = output === "executive_pdf" && executiveMode === "artist_settlement";
  const contractual = output === "executive_pdf" && executiveMode !== "income";
  const [keywords, setKeywords] = useState("");
  const [contractNumbers, setContractNumbers] = useState("");
  const [period, setPeriod] = useState<PeriodSelection>({ mode: "all" });
  const [periodBasis, setPeriodBasis] = useState<RoyaltyPeriodBasis>("transaction_month");
  const [wml,setWml] = useState(false);
  useEffect(() => { if (selectedRoyaltyScope() === 'wml') { setWml(true); setPeriodBasis('statement_period'); } },[]);
  const [matchMode, setMatchMode] = useState<RoyaltyMatchMode>("any");
  const [rawLimit, setRawLimit] = useState("5000");
  const [detailMode, setDetailMode] = useState<RoyaltyDetailMode>("limited");
  const [options, setOptions] = useState<RoyaltyReportOptions | null>(null);
  const [source, setSource] = useState("");
  const [account, setAccount] = useState("");
  const [loading, setLoading] = useState(false);
  const [countingRows, setCountingRows] = useState(false);
  const [pendingFullReport, setPendingFullReport] = useState<{
    payload: RoyaltyReportPayload;
    output: RoyaltyReportOutput | "google_sheet";
    rows: number;
  } | null>(null);
  const [activeJob, setActiveJob] = useState<RoyaltyReportJob | null>(null);
  const [recentJobs, setRecentJobs] = useState<RoyaltyReportJob[]>([]);
  const [lastFile, setLastFile] = useState("");
  const [lastSheetUrl, setLastSheetUrl] = useState("");
  const downloadedJobs = useRef(new Set<number>());

  useEffect(() => {
    if (!contractual) return;
    let active = true;
    requestContractReportArtists().then((names) => {
      if (!active) return;
      setArtistOptions(names);
      setArtistError("");
    }).catch((error) => { if (active) setArtistError(error.message); });
    return () => { active = false; };
  }, [contractual]);

  useEffect(() => {
    let active = true;
    requestRoyaltyReportOptions()
      .then((data) => {
        if (active) setOptions(data);
      })
      .catch((error) => {
        if (active) onMessage({ type: "error", text: error instanceof Error ? error.message : "No se pudieron cargar las distribuidoras." });
      });
    return () => {
      active = false;
    };
  }, [onMessage]);

  useEffect(() => {
    let active = true;
    requestRecentRoyaltyReportJobs()
      .then((items) => {
        if (active) setRecentJobs(items);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!activeJob || !["queued", "running"].includes(activeJob.status)) return;
    const jobId = activeJob.id;
    let active = true;
    let timer: ReturnType<typeof setTimeout> | null = null;

    async function poll() {
      try {
        const job = await requestRoyaltyReportJob(jobId);
        if (!active) return;
        setActiveJob(job);
        setRecentJobs((items) => [job, ...items.filter((item) => item.id !== job.id)].slice(0, 8));
        if (job.status === "completed") return;
        if (job.status === "failed") {
          onMessage({ type: "error", text: job.error_message || "El reporte no pudo completarse." });
          return;
        }
        timer = setTimeout(poll, 3000);
      } catch (error) {
        if (!active) return;
        onMessage({ type: "error", text: error instanceof Error ? error.message : "No se pudo consultar el reporte." });
        timer = setTimeout(poll, 6000);
      }
    }

    timer = setTimeout(poll, 1500);
    return () => {
      active = false;
      if (timer) clearTimeout(timer);
    };
  }, [activeJob?.id, activeJob?.status, onMessage]);

  useEffect(() => {
    if (!activeJob || activeJob.status !== "completed" || downloadedJobs.current.has(activeJob.id)) return;
    downloadedJobs.current.add(activeJob.id);
    if (activeJob.output_format === "google_sheet" && activeJob.result_url) {
      setLastSheetUrl(activeJob.result_url);
      onMessage({ type: "ok", text: "Google Sheet terminado y disponible." });
      return;
    }
    setLastFile(activeJob.result_filename || "Reporte listo");
    onMessage({ type: "ok", text: "Reporte terminado. La descarga ya está disponible." });
    const files = activeJob.download_files ?? [{ part: "primary" as const, name: activeJob.result_filename || "" }];
    for (const file of files) {
      const link = document.createElement("a");
      link.href = royaltyReportJobDownloadUrl(activeJob.id, file.part);
      link.download = file.name;
      document.body.appendChild(link);
      link.click();
      link.remove();
    }
  }, [activeJob, onMessage]);

  useEffect(() => {
    if (!pendingFullReport) return;
    const previousOverflow = document.body.style.overflow;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setPendingFullReport(null);
    };
    document.body.style.overflow = "hidden";
    window.addEventListener("keydown", closeOnEscape);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener("keydown", closeOnEscape);
    };
  }, [pendingFullReport]);

  const accountOptions = useMemo(() => {
    if (!options || !source) return [];
    return options.source_accounts.filter((item) => item.source === source);
  }, [options, source]);

  const pendingArtist = resolveContractArtist(artistSearch, artistOptions);

  function addContractArtist() {
    const selection = prepareContractArtists(contractArtists, artistSearch, artistOptions);
    if (selection.error) {
      onMessage({ type: "error", text: selection.error });
      return;
    }
    if (individual && selection.artists.length > 1) {
      onMessage({ type: "error", text: "Elegí un solo artista para la liquidación individual." });
      return;
    }
    setContractArtists(selection.artists);
    setArtistSearch("");
    onMessage(null);
  }

  const bigQueryExcel = options?.bigquery_outputs?.includes("excel") ?? false;

  function buildPayload(): RoyaltyReportPayload | null {
    const resolved = resolvePeriod(period, "monthly_report");
    if (isResolvedPeriodInvalid(resolved)) {
      onMessage({ type: "error", text: "El período desde no puede ser mayor que hasta." });
      return null;
    }
    const terms = keywords.split(/[;,]/).map((item) => item.trim()).filter(Boolean);
    const expandAssociations = output === "excel" && !wml && includeContracts && includeAssociated
      && options?.excel_associated_search_supported;
    if (expandAssociations && !terms.some((term) => /^[A-Z]{2}[A-Z0-9]{3}[0-9]{7}$/i.test(term))) {
      onMessage({ type: "error", text: "Ingresá un ISRC completo en Palabras clave para incluir sus asociados." });
      return null;
    }
    const contracts = parseContractNumbers(wml ? "" : contractNumbers);
    if (contracts.error) {
      onMessage({ type: "error", text: contracts.error });
      return null;
    }
    if (output === "excel" && !wml && includeContracts && !options?.excel_contracts_supported) {
      onMessage({ type: "error", text: "La opción de contratos todavía no está disponible. Recargá la pantalla." });
      return null;
    }
    if (individual && !options?.artist_settlement_supported) {
      onMessage({ type: "error", text: "La liquidación individual todavía no está disponible. Recargá la pantalla." });
      return null;
    }
    let artists = contractArtists;
    if (contractual) {
      const selection = prepareContractArtists(contractArtists, artistSearch, artistOptions);
      if (artistError || selection.error || !selection.artists.length) {
        onMessage({ type: "error", text: artistError || selection.error || "Elegí al menos un artista o proyecto." });
        return null;
      }
      if (individual && selection.artists.length !== 1) {
        onMessage({ type: "error", text: "Elegí un solo artista para la liquidación individual." });
        return null;
      }
      artists = selection.artists;
    }
    if (output === "excel" && terms.length === 0 && !contracts.numbers.length && !wml) {
      onMessage({ type: "error", text: "Ingresá una palabra clave o un número de contrato para el Excel detallado." });
      return null;
    }
    const parsedRawLimit = Number(rawLimit);
    if (
      output === "excel"
      && detailMode === "limited"
      && (!Number.isInteger(parsedRawLimit) || parsedRawLimit < 0 || parsedRawLimit > 50000)
    ) {
      onMessage({ type: "error", text: "La cantidad máxima debe ser un número entero entre 0 y 50.000." });
      return null;
    }
    if (contractual) {
      setContractArtists(artists);
      setArtistSearch("");
    }
    return {
      keywords: terms,
      ...(contracts.numbers.length ? { distribution_contract_numbers: contracts.numbers } : {}),
      start_month: resolved.startMonth,
      end_month: resolved.endMonth,
      period_basis: contractual ? "statement_period" : periodBasis,
      ...(contractual ? { executive_mode: executiveMode, contract_artists: artists } : {}),
      ...(output === "excel" && !wml && includeContracts ? { include_contracts: true, contract_columns: contractColumns } : {}),
      ...(expandAssociations ? { include_associated: true } : {}),
      mode: matchMode,
      raw_limit: Number.isFinite(parsedRawLimit) ? parsedRawLimit : 0,
      detail_mode: output === "excel" ? detailMode : "limited",
      source: source || null,
      account: account || null,
    };
  }

  function resetResults() {
    onMessage(null);
    setLastFile("");
    setLastSheetUrl("");
  }

  async function startReport(
    payload: RoyaltyReportPayload,
    requestedOutput: RoyaltyReportOutput | "google_sheet",
  ) {
    setLoading(true);
    try {
      const job = await createRoyaltyReportJob(payload, requestedOutput);
      setActiveJob(job);
      setRecentJobs((items) => [job, ...items.filter((item) => item.id !== job.id)].slice(0, 8));
      onMessage({
        type: "ok",
        text: requestedOutput === "google_sheet"
          ? "Google Sheet recibido. Podés salir de esta pantalla y volver más tarde."
          : "Reporte recibido. Podés salir de esta pantalla y volver más tarde.",
      });
    } catch (error) {
      onMessage({
        type: "error",
        text: error instanceof Error
          ? error.message
          : requestedOutput === "google_sheet"
            ? "No se pudo iniciar el Google Sheet."
            : "No se pudo iniciar el reporte.",
      });
    } finally {
      setLoading(false);
    }
  }

  async function requestReport(
    payload: RoyaltyReportPayload,
    requestedOutput: RoyaltyReportOutput | "google_sheet",
  ) {
    if (payload.detail_mode !== "full" || options?.bigquery_outputs?.includes(requestedOutput)) {
      await startReport(payload, requestedOutput);
      return;
    }

    setCountingRows(true);
    try {
      const count = await requestRoyaltyDetailCount(payload, requestedOutput);
      if (count.exceeds_excel_limit) {
        onMessage({
          type: "error",
          text: `No se puede generar el detalle completo. Contiene ${count.rows.toLocaleString("es-AR")} filas y supera el máximo permitido por Excel de ${count.excel_max_data_rows.toLocaleString("es-AR")}. Reducí el período o aplicá más filtros.`,
        });
        return;
      }
      setPendingFullReport({ payload, output: requestedOutput, rows: count.rows });
    } catch (error) {
      onMessage({ type: "error", text: error instanceof Error ? error.message : "No se pudo calcular la cantidad de filas." });
    } finally {
      setCountingRows(false);
    }
  }

  async function submitReport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    resetResults();
    const payload = buildPayload();
    if (!payload) return;
    await requestReport(payload, output);
  }

  async function createGoogleSheet() {
    resetResults();
    const payload = buildPayload();
    if (!payload) return;
    if (payload.include_contracts && !options?.google_sheet_contracts_supported) {
      onMessage({ type: "error", text: "El reparto en Google Sheets aún no está disponible. Recargá la pantalla." });
      return;
    }
    await requestReport(payload, "google_sheet");
  }

  const jobInProgress = Boolean(activeJob && ["queued", "running"].includes(activeJob.status));
  const stageLabel = activeJob ? ({
    queued: "En cola",
    preparing: "Preparando",
    reading_data: "Leyendo datos",
    building: "Armando informe",
    uploading: "Guardando resultado",
    completed: "Listo",
    failed: "Con error",
  }[activeJob.progress_stage] || activeJob.progress_stage) : "";

  return (
    <section className={styles.workspace}>
      <header className={styles.intro}>
        <div className={styles.icon} aria-hidden="true"><FileText size={22} /></div>
        <div>
          <span>Regalías digitales</span>
          <h1>Reporte de regalías</h1>
          <p>Buscá artistas, temas o identificadores y generá el entregable adecuado con las reglas vigentes.</p>
        </div>
      </header>

      <form className={styles.surface} onSubmit={submitReport}>
        <div className={styles.formatBand}>
          <div>
            <strong>Formato de salida</strong>
          </div>
          <div className={styles.segmented} role="group" aria-label="Formato del reporte">
            <button type="button" className={output === "excel" ? styles.active : ""} onClick={() => setOutput("excel")}>
              <FileSpreadsheet size={17} aria-hidden="true" /> Excel detallado
            </button>
            <button type="button" className={output === "executive_pdf" ? styles.active : ""} onClick={() => setOutput("executive_pdf")}>
              <FileText size={17} aria-hidden="true" /> PDF ejecutivo
            </button>
          </div>
        </div>

        <div className={styles.body}>
          <div className={styles.primaryFields}>
            <div className={styles.sectionTitle}>
              <Search size={18} aria-hidden="true" />
              <div><strong>Qué querés informar</strong><span>La búsqueda acepta artista, tema, ISRC u otros identificadores reconocidos.</span></div>
            </div>

            {output === "executive_pdf" && (
              <div className={styles.field}>
                <label htmlFor="royalty_pdf_type">Tipo de PDF</label>
                <select id="royalty_pdf_type" value={executiveMode} onChange={(event) => {
                  const value = event.target.value as "income" | "contractual" | "artist_settlement";
                  setExecutiveMode(value);
                  if (value === "artist_settlement") { setContractArtists((names) => names.slice(0, 1)); setArtistSearch(""); }
                }}>
                  <option value="income">Resumen de ingresos</option>
                  <option value="artist_settlement" disabled={wml || !options?.artist_settlement_supported}>Liquidación individual del artista</option>
                  <option value="contractual" disabled={wml}>Ingresos y reparto contractual</option>
                </select>
              </div>
            )}

            {contractual && (
              <div className={styles.field}>
                <label htmlFor="royalty_contract_artist">{individual ? "Artista de la liquidación" : "Artistas / proyectos"}</label>
                <div className={styles.artistEntry}>
                  <input id="royalty_contract_artist" list="royalty_contract_artists" value={artistSearch} onChange={(event) => setArtistSearch(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter" && artistSearch.trim()) { event.preventDefault(); addContractArtist(); } }} placeholder="Buscar artista o proyecto" />
                  <datalist id="royalty_contract_artists">{artistOptions.filter((name) => !contractArtists.includes(name)).map((name) => <option key={name} value={name} />)}</datalist>
                  <button type="button" title="Agregar artista" aria-label="Agregar artista" disabled={!pendingArtist || contractArtists.includes(pendingArtist) || contractArtists.length >= (individual ? 1 : 20)} onClick={addContractArtist}><Plus size={18} /></button>
                </div>
                <div className={styles.artistSelection}>
                  {contractArtists.map((name) => <span key={name}>{name}<button type="button" title={`Quitar ${name}`} aria-label={`Quitar ${name}`} onClick={() => setContractArtists((names) => names.filter((item) => item !== name))}><X size={14} /></button></span>)}
                </div>
                {individual && <small>Mismo formato de Indyana, con nombre de cobro, DNI y correo en blanco para completar en el PDF o al imprimir.</small>}
                {artistError && <small role="alert">{artistError}</small>}
              </div>
            )}

            <div className={styles.field}>
              <label htmlFor="royalty_keywords">{contractual ? "Tema / ISRC" : "Palabras clave"} {(wml || output === "executive_pdf") && <em>Opcional</em>}</label>
              <input
                id="royalty_keywords"
                value={keywords}
                onChange={(event) => setKeywords(event.target.value)}
                placeholder={wml ? "Todo WML o una búsqueda puntual" : contractual ? "Todos los temas o un ISRC puntual" : output === "executive_pdf" ? "Todo el alcance o una búsqueda puntual" : "Ej. Gusty DJ, ISRC, nombre del tema"}
                required={output === "excel" && !wml && !contractNumbers.trim()}
              />
              <small>{wml ? "Dejá vacío para incluir todo WML, respetando los demás filtros." : "Separá varias búsquedas con coma o punto y coma."}</small>
            </div>

            {!wml && <ContractNumberFilter value={contractNumbers} onChange={setContractNumbers} />}

            <div className={styles.periodField}>
              <PeriodControl
                id="royalty_period"
                label="Período"
                profile="monthly_report"
                selection={period}
                frequency={wml && periodBasis === "statement_period" ? "semiannual" : "monthly"}
                onChange={setPeriod}
                helperText={wml && periodBasis === 'statement_period' ? 'Cada cierre incluye el semestre completo. Las referencias no se descuentan del importe.' : 'Un mes incluye ese mes completo. Un rango incluye ambos meses completos.'}
              />
            </div>

            <div className={styles.field}>
              <label htmlFor="royalty_period_basis">Leer el período por</label>
              <select id="royalty_period_basis" value={contractual ? "statement_period" : periodBasis} disabled={contractual} onChange={(event) => {setPeriodBasis(event.target.value as RoyaltyPeriodBasis); if (wml) setPeriod({mode:"all"});}}>
                {!contractual && <option value="transaction_month">Mes de consumo / performance</option>}
                <option value="statement_period">Mes de statement / liquidación</option>
              </select>
              {!contractual && <small>Statement sirve para liquidaciones; consumo sirve para analizar cuándo ocurrió la actividad.</small>}
            </div>
            {output === "excel" && !wml && (
              <>
                <div className={styles.field}>
                  <label htmlFor="royalty_include_contracts">Incluir contratos</label>
                  <select id="royalty_include_contracts" value={includeContracts ? "yes" : "no"} onChange={(event) => {
                    const include = event.target.value === "yes";
                    setIncludeContracts(include);
                    if (!include) setIncludeAssociated(false);
                  }}>
                    <option value="no">No</option>
                    <option value="yes" disabled={!options?.excel_contracts_supported}>Sí</option>
                  </select>
                </div>
                {includeContracts && options?.excel_associated_search_supported && (
                  <div className={styles.field}>
                    <label htmlFor="royalty_include_associated">Incluir asociados</label>
                    <select id="royalty_include_associated" value={includeAssociated ? "yes" : "no"} onChange={(event) => setIncludeAssociated(event.target.value === "yes")}>
                      <option value="no">No</option>
                      <option value="yes">Sí</option>
                    </select>
                    <small>Incluye las referencias confirmadas para los ISRC de Palabras clave.</small>
                  </div>
                )}
                {includeContracts && (
                  <div className={styles.field}>
                    <label htmlFor="royalty_contract_columns">Mostrar reparto</label>
                    <select id="royalty_contract_columns" value={contractColumns} onChange={(event) => setContractColumns(event.target.value as "matching" | "all")}>
                      <option value="all">Todos los involucrados</option>
                      <option value="matching">Coincidentes con la búsqueda</option>
                    </select>
                  </div>
                )}
              </>
            )}
          </div>

          <aside className={styles.secondaryFields}>
            <div className={styles.sectionTitle}>
              <SlidersHorizontal size={18} aria-hidden="true" />
              <div><strong>{output === "excel" ? "Filtros y detalle" : "Alcance del PDF"}</strong><span>Solo aparecen las opciones necesarias para este formato.</span></div>
            </div>

            <div className={styles.field}>
              <label htmlFor="royalty_source">Distribuidora</label>
              <select id="royalty_source" value={source} onChange={(event) => { setSource(event.target.value); setAccount(""); }}>
                <option value="">Todas las distribuidoras</option>
                {(options?.sources || []).map((item) => <option value={item} key={item}>{item.toUpperCase()}</option>)}
              </select>
            </div>
            <div className={styles.field}>
              <label htmlFor="royalty_account">Cuenta</label>
              <select id="royalty_account" value={account} disabled={!source} onChange={(event) => setAccount(event.target.value)}>
                <option value="">Todas</option>
                {accountOptions.map((item) => <option value={item.account} key={`${item.source}:${item.account}`}>{item.display_name}</option>)}
              </select>
              <small>Elegí una distribuidora para filtrar también por cuenta.</small>
            </div>

            {output === "excel" && (
              <>
                <div className={styles.field}>
                  <label htmlFor="royalty_match_mode">Coincidencia</label>
                  <select id="royalty_match_mode" value={matchMode} onChange={(event) => setMatchMode(event.target.value as RoyaltyMatchMode)}>
                    <option value="any">Cualquier palabra</option>
                    <option value="all">Todas las palabras</option>
                  </select>
                </div>
                {!bigQueryExcel && (
                  <div className={styles.field}>
                    <label htmlFor="royalty_raw_limit">Cantidad máxima de filas</label>
                    <input
                      id="royalty_raw_limit"
                      type="number"
                      min="0"
                      max="50000"
                      step="1"
                      value={rawLimit}
                      disabled={detailMode !== "limited"}
                      onChange={(event) => setRawLimit(event.target.value)}
                    />
                    <small>Ingrese un valor entre 0 y 50.000. Use 0 para generar solo los resúmenes.</small>
                    {wml && <small>Los resúmenes incluyen todo el alcance elegido. Este límite solo recorta las filas del detalle.</small>}
                  </div>
                )}
                <div className={styles.detailOptions} aria-label="Opciones de detalle">
                  <label className={detailMode === "top_countries" ? styles.detailOptionActive : ""}>
                    <input
                      type="checkbox"
                      checked={detailMode === "top_countries"}
                      onChange={(event) => setDetailMode(event.target.checked ? "top_countries" : "limited")}
                    />
                    <Globe2 size={17} aria-hidden="true" />
                    <span>
                      <strong>Priorizar los 5 países con mayores ingresos</strong>
                      <small>Incluye Spotify y YouTube en detalle. Las demás plataformas y países se muestran consolidados.</small>
                    </span>
                  </label>
                  {!bigQueryExcel && (
                    <label className={detailMode === "full" ? styles.detailOptionActive : ""}>
                      <input
                        type="checkbox"
                        checked={detailMode === "full"}
                        onChange={(event) => setDetailMode(event.target.checked ? "full" : "limited")}
                      />
                      <Rows3 size={17} aria-hidden="true" />
                      <span>
                        <strong>Incluir todas las filas del detalle</strong>
                        <small>Genera el detalle completo, sin aplicar el límite indicado arriba.</small>
                      </span>
                    </label>
                  )}
                </div>
                {bigQueryExcel && <p className={styles.detailNote}>Si el detalle completo supera la capacidad de Excel, se descarga en un CSV junto al Excel de resúmenes.</p>}
              </>
            )}
          </aside>
        </div>

        {activeJob && (
          <div className={`${styles.jobStatus} ${styles[activeJob.status]}`}>
            <div className={styles.jobStatusIcon}>
              {activeJob.status === "completed" ? <CheckCircle2 size={20} aria-hidden="true" /> : activeJob.status === "failed" ? <AlertCircle size={20} aria-hidden="true" /> : <LoaderCircle size={20} aria-hidden="true" />}
            </div>
            <div>
              <strong>{stageLabel}</strong>
              <span>
                {activeJob.status === "failed"
                  ? activeJob.error_message || "No se pudo completar el reporte."
                  : activeJob.status === "completed"
                    ? activeJob.result_filename || "Resultado disponible"
                    : `Trabajo #${activeJob.id}. Podés salir y volver más tarde.`}
              </span>
            </div>
            {activeJob.status === "completed" && activeJob.output_format !== "google_sheet" && (
              <ReportDownloadLinks job={activeJob} />
            )}
            {activeJob.status === "completed" && activeJob.output_format === "google_sheet" && activeJob.result_url && (
              <a href={activeJob.result_url} target="_blank" rel="noreferrer"><ExternalLink size={16} aria-hidden="true" /> Abrir</a>
            )}
          </div>
        )}

        <footer className={styles.actions}>
          <div className={styles.result}>
            <strong>{lastSheetUrl ? "Google Sheet disponible" : lastFile ? "Último resultado" : "Listo para generar"}</strong>
            {lastSheetUrl ? (
              <a href={lastSheetUrl} target="_blank" rel="noreferrer">Abrir Google Sheet <ExternalLink size={14} aria-hidden="true" /></a>
            ) : (
              <span>{lastFile || (output === "excel" ? "Excel detallado" : individual ? "Liquidación individual del artista" : contractual ? "Ingresos y reparto contractual" : "PDF ejecutivo de una página")}</span>
            )}
          </div>
          <div className={styles.actionButtons}>
            {output === "excel" && (
              <button type="button" className={styles.secondaryAction} disabled={loading || countingRows || jobInProgress} onClick={() => void createGoogleSheet()}>
                <ExternalLink size={17} aria-hidden="true" /> Crear Google Sheet
              </button>
            )}
            <button type="submit" className={styles.primaryAction} disabled={loading || countingRows || jobInProgress}>
              {jobInProgress || countingRows ? <LoaderCircle size={18} aria-hidden="true" /> : <Download size={18} aria-hidden="true" />}
              {countingRows ? "Calculando detalle..." : loading ? "Solicitando..." : jobInProgress ? "Procesando" : output === "executive_pdf" ? "Generar PDF" : "Generar Excel"}
            </button>
          </div>
        </footer>
      </form>

      {recentJobs.length > 0 && (
        <section className={styles.recentJobs}>
          <header><Clock3 size={17} aria-hidden="true" /><div><strong>Reportes recientes</strong><span>Podés recuperar resultados aunque hayas salido de la pantalla.</span></div></header>
          <div className={styles.recentList}>
            {recentJobs.map((job) => (
              <div className={styles.recentRow} key={job.id}>
                <span className={`${styles.statusDot} ${styles[job.status]}`} aria-hidden="true" />
                <div>
                  <strong>{job.params.executive_mode === "artist_settlement" ? "Liquidación individual del artista" : job.params.executive_mode === "contractual" ? "PDF de reparto contractual" : job.output_format === "executive_pdf" ? "PDF ejecutivo" : job.output_format === "google_sheet" ? "Google Sheet" : "Excel detallado"}</strong>
                  <span>{job.params.custom_template === "dj_plaga" && "DJ Plaga · "}{job.params.distribution_contract_numbers?.length ? `Contratos ${job.params.distribution_contract_numbers.join(", ")}${job.params.keywords?.length ? ` · ${job.params.keywords.join(", ")}` : ""}` : job.params.contract_artists?.join(", ") || job.params.keywords?.join(", ") || "Todas las regalías"} · #{job.id}</span>
                </div>
                <span className={styles.recentState}>{job.status === "completed" ? "Listo" : job.status === "failed" ? "Error" : job.status === "running" ? "Procesando" : "En cola"}</span>
                {job.status === "completed" && job.output_format !== "google_sheet" && <ReportDownloadLinks job={job} />}
                {job.status === "completed" && job.output_format === "google_sheet" && job.result_url && <a href={job.result_url} target="_blank" rel="noreferrer" aria-label={`Abrir reporte ${job.id}`}><ExternalLink size={16} /></a>}
              </div>
            ))}
          </div>
        </section>
      )}

      {pendingFullReport && (
        <div className={styles.modalBackdrop} role="presentation">
          <div className={styles.confirmModal} role="dialog" aria-modal="true" aria-labelledby="full-detail-title">
            <div className={styles.confirmIcon} aria-hidden="true"><AlertCircle size={22} /></div>
            <div className={styles.confirmCopy}>
              <span>Confirmación</span>
              <h2 id="full-detail-title">Generar detalle completo</h2>
              <p>
                Este reporte contiene <strong>{pendingFullReport.rows.toLocaleString("es-AR")} filas de detalle</strong>.
                La generación puede llevar bastante tiempo.
              </p>
            </div>
            <div className={styles.modalActions}>
              <button type="button" className={styles.modalCancel} autoFocus onClick={() => setPendingFullReport(null)}>Cancelar</button>
              <button
                type="button"
                className={styles.modalConfirm}
                onClick={() => {
                  const pending = pendingFullReport;
                  setPendingFullReport(null);
                  void startReport(pending.payload, pending.output);
                }}
              >
                Generar igualmente
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

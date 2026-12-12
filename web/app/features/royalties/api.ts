export type RoyaltyReportOutput = "excel" | "executive_pdf";
export type RoyaltyReportJobOutput = RoyaltyReportOutput | "google_sheet";
export type RoyaltyPeriodBasis = "transaction_month" | "statement_period";
export type RoyaltyMatchMode = "any" | "all";
export type RoyaltyDetailMode = "limited" | "top_countries" | "full";
export type RoyaltyReportJobStatus = "queued" | "running" | "completed" | "failed";

export type RoyaltyReportSourceAccount = {
  source: string;
  account: string;
  display_name: string;
};

export type RoyaltyReportOptions = {
  bigquery_outputs?: (RoyaltyReportOutput | "google_sheet")[];
  excel_contracts_supported?: boolean;
  google_sheet_contracts_supported?: boolean;
  excel_associated_search_supported?: boolean;
  artist_settlement_supported?: boolean;
  sources: string[];
  source_accounts: RoyaltyReportSourceAccount[];
};

export type RoyaltyReportPayload = {
  custom_template?: "dj_plaga";
  include_boxindanga?: boolean;
  distribution_contract_numbers?: number[];
  include_contracts?: boolean;
  include_associated?: boolean;
  contract_columns?: "matching" | "all";
  executive_mode?: "income" | "contractual" | "artist_settlement";
  contract_artists?: string[];
  keywords: string[];
  start_month: string | null;
  end_month: string | null;
  period_basis: RoyaltyPeriodBasis;
  mode: RoyaltyMatchMode;
  raw_limit: number;
  detail_mode: RoyaltyDetailMode;
  source: string | null;
  account: string | null;
};

export type RoyaltyDetailCount = {
  rows: number;
  excel_max_data_rows: number;
  exceeds_excel_limit: boolean;
};

export type RoyaltyReportJob = {
  id: number;
  report_key: string;
  output_format: RoyaltyReportJobOutput;
  requested_by: string;
  params: RoyaltyReportPayload;
  status: RoyaltyReportJobStatus;
  progress_stage: string;
  result_filename: string | null;
  result_content_type: string | null;
  result_url: string | null;
  error_message: string | null;
  attempt_count: number;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  updated_at: string | null;
  expires_at: string | null;
  download_ready: boolean;
  download_files?: { part: "primary" | "detail"; name: string }[];
};

async function responseError(response: Response, fallback: string) {
  const data = await response.json().catch(() => ({ error: fallback }));
  return new Error(data.error || fallback);
}

export async function requestRoyaltyReportOptions(): Promise<RoyaltyReportOptions> {
  const response = await fetch("/api/report-options", { cache: "no-store" });
  if (!response.ok) throw await responseError(response, "No se pudieron cargar las distribuidoras.");
  return response.json();
}

export async function requestContractReportArtists(): Promise<string[]> {
  const response = await fetch("/api/report-contract-options", { cache: "no-store" });
  if (!response.ok) throw await responseError(response, "No se pudieron cargar los artistas de contratos.");
  return (await response.json()).artists || [];
}

export type DistributionReportContract = { number: number; label: string; sublabel: string; template_type?: "distribution" | "artist" | "artist_beneficiaries" };
export async function requestDistributionReportContracts(): Promise<DistributionReportContract[]> {
  const response = await fetch("/api/report-distribution-contracts", { cache: "no-store" });
  if (!response.ok) throw await responseError(response, "No se pudieron cargar los contratos.");
  return (await response.json()).items || [];
}

export async function createRoyaltyReportJob(payload: RoyaltyReportPayload, output: RoyaltyReportJobOutput) {
  const body = { ...payload, output };
  if (output === "executive_pdf") {
    delete body.include_contracts;
    delete body.contract_columns;
  }
  if (!body.include_contracts) delete body.include_associated;
  const response = await fetch("/api/report", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw await responseError(response, "No se pudo iniciar el reporte.");
  const data = await response.json();
  if (!data.item?.id) throw new Error("El servidor no devolvió un trabajo válido.");
  return data.item as RoyaltyReportJob;
}

export async function requestRoyaltyDetailCount(payload: RoyaltyReportPayload, output: RoyaltyReportJobOutput = "excel") {
  const response = await fetch("/api/report-detail-count", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...payload, output }),
  });
  if (!response.ok) throw await responseError(response, "No se pudo calcular la cantidad de filas.");
  return response.json() as Promise<RoyaltyDetailCount>;
}

export async function requestRoyaltyReportJob(jobId: number) {
  const response = await fetch(`/api/report?job_id=${encodeURIComponent(jobId)}`, { cache: "no-store" });
  if (!response.ok) throw await responseError(response, "No se pudo consultar el reporte.");
  const data = await response.json();
  return data.item as RoyaltyReportJob;
}

export async function requestRecentRoyaltyReportJobs(limit = 8) {
  const response = await fetch(`/api/report?limit=${encodeURIComponent(limit)}`, { cache: "no-store" });
  if (!response.ok) throw await responseError(response, "No se pudieron consultar los reportes recientes.");
  const data = await response.json();
  return (data.items || []) as RoyaltyReportJob[];
}

export function royaltyReportJobDownloadUrl(jobId: number, part: "primary" | "detail" = "primary") {
  return `/api/report?job_id=${encodeURIComponent(jobId)}&download=1&file=${part}`;
}

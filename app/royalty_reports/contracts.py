from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast


ReportOutputFormat = Literal["excel", "executive_pdf", "google_sheet"]
DetailMode = Literal["limited", "top_countries", "full"]

REPORT_FORMAT_BY_KEY: dict[str, ReportOutputFormat] = {
    "royalty_keyword": "excel",
    "royalty_executive": "executive_pdf",
    "royalty_google_sheet": "google_sheet",
}


@dataclass(frozen=True)
class ReportRequest:
    job_id: int
    report_key: str
    output_format: ReportOutputFormat
    keywords: tuple[str, ...]
    start_month: str | None
    end_month: str | None
    period_basis: str
    mode: str
    raw_limit: int
    detail_mode: DetailMode
    source: str | None
    account: str | None
    executive_mode: str = "income"
    royalty_scope: str = 'regular'
    include_contracts: bool = False
    include_associated: bool = False
    contract_columns: str = "all"
    distribution_contract_numbers: tuple[int, ...] = ()
    custom_template: str | None = None
    include_boxindanga: bool = False

    @classmethod
    def from_job(cls, job: dict[str, Any], *, keywords: list[str]) -> "ReportRequest":
        params = dict(job.get("params") or {})
        report_key = str(job.get("report_key") or "").strip()
        output_format = str(job.get("output_format") or "").strip()
        expected_format = REPORT_FORMAT_BY_KEY.get(report_key)
        if expected_format is None:
            raise ValueError(f"Tipo de reporte no soportado: {report_key or 'sin tipo'}.")
        if output_format != expected_format:
            raise ValueError(
                f"El formato {output_format or 'vacio'} no corresponde al reporte {report_key}."
            )

        start_month = params.get("start_month") or None
        end_month = params.get("end_month") or None
        if start_month and end_month and start_month > end_month:
            raise ValueError("El periodo desde no puede ser mayor que hasta.")
        royalty_scope = str(params.get('royalty_scope') or 'regular')
        from app.royalty_reports.contract_filter import normalize_numbers
        numbers = normalize_numbers(params.get('distribution_contract_numbers') or [])
        if numbers and royalty_scope != 'regular':
            raise ValueError('Los contratos de distribución corresponden al catálogo habitual.')
        if output_format in {"excel", "google_sheet"} and not keywords and not numbers and royalty_scope != 'wml':
            raise ValueError("El reporte requiere al menos una palabra clave.")
        executive_mode = str(params.get("executive_mode") or "income")
        if executive_mode not in {"income", "contractual", "artist_settlement"}:
            raise ValueError("Tipo de PDF no soportado.")
        if executive_mode in {"contractual", "artist_settlement"}:
            if output_format != "executive_pdf" or params.get("period_basis") != "statement_period":
                raise ValueError("El reparto contractual usa PDF y exclusivamente fecha de statement.")
        if executive_mode == "artist_settlement" and len(params.get("contract_artists") or []) != 1:
            raise ValueError("La liquidación individual requiere exactamente un artista.")
        include_contracts = params.get("include_contracts", False)
        include_associated = params.get("include_associated", False)
        contract_columns = params.get("contract_columns", "all")
        if not isinstance(include_contracts, bool) or contract_columns not in {"matching", "all"}:
            raise ValueError("La selección de contratos del reporte no es válida.")
        if include_contracts and (output_format not in {"excel", "google_sheet"} or royalty_scope != "regular" or executive_mode != "income"):
            raise ValueError("Las columnas contractuales están disponibles en Excel y Google Sheets de regalías habituales.")
        if not isinstance(include_associated, bool) or (include_associated and not include_contracts):
            raise ValueError("Incluir asociados requiere Incluir contratos.")
        if include_associated:
            from app.royalty_reports.keyword_associations import exact_isrc

            if not any(exact_isrc(keyword) for keyword in keywords):
                raise ValueError("Ingresá un ISRC completo en Palabras clave para incluir sus asociados.")

        detail_mode_value = str(params.get("detail_mode") or "limited")
        if detail_mode_value not in {"limited", "top_countries", "full"}:
            raise ValueError(f"Modo de detalle no soportado: {detail_mode_value}.")
        detail_mode = cast(DetailMode, detail_mode_value)

        return cls(
            job_id=int(job["id"]),
            report_key=report_key,
            output_format=expected_format,
            keywords=tuple(keywords),
            start_month=start_month,
            end_month=end_month,
            period_basis=str(params.get("period_basis") or "transaction_month"),
            mode=str(params.get("mode") or "any"),
            raw_limit=max(0, min(int(params.get("raw_limit") or 0), 50000)),
            detail_mode=detail_mode,
            source=(str(params.get("source") or "").strip().lower() or None),
            account=(str(params.get("account") or "").strip().lower() or None),
            executive_mode=executive_mode,
            royalty_scope=royalty_scope,
            include_contracts=include_contracts,
            include_associated=include_associated,
            contract_columns=contract_columns,
            distribution_contract_numbers=tuple(numbers),
            custom_template=params.get("custom_template"),
            include_boxindanga=bool(params.get("include_boxindanga")),
        )


@dataclass(frozen=True)
class ReportInputs:
    song_path: Path
    standardized_path: Path
    catalog_master_path: Path
    output_dir: Path
    contract_snapshot: dict[str, Any] | None = None


@dataclass(frozen=True)
class BuiltReport:
    output_path: Path | None = None
    content_type: str | None = None
    result_url: str | None = None


@dataclass(frozen=True)
class StoredArtifact:
    uri: str
    size_bytes: int
    sha256: str


@dataclass(frozen=True)
class ReportBuildResult:
    output_uri: str | None
    filename: str | None
    content_type: str | None
    result_url: str | None
    result_size_bytes: int | None = None
    result_sha256: str | None = None

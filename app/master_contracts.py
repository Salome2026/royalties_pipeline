from __future__ import annotations

import json
import math
import re
import unicodedata
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

import polars as pl

from app.operational_db import db_sql, is_postgres_connection
from scripts.lib.catalog_artist_dictionary import unique as unique_credit_names


ISRC_PATTERN = re.compile(r"^[A-Z]{2}[A-Z0-9]{3}[0-9]{7}$")
ARTIST_FIELDS = {
    "soundon": ("artist_catalog_style", "Track Artists"),
    "fuga": ("Asset Artist",),
    "onerpm": ("artists_raw",),
    "orchard": ("TRACK ARTIST",),
    "ada": ("artist_catalog_style", "Artist Name"),
    "dashgo": ("Track Artist",),
}
CONTEXT_FIELDS = {
    "soundon": ("soundon_artist_credit_status", "soundon_artist_credit_reference"),
    "ada": ("Project Title", "Catalogue Title", "artist_credit_status", "artist_credit_evidence_file"),
    "fuga": ("Product Artist",),
    "orchard": ("PRODUCT ARTIST",),
    "dashgo": ("Artist Name",),
}
KNOWN_ARTISTS = {
    "aneley": "Aneley",
    "candu dominguez": "Candu Dominguez",
    "g sony": "G Sony",
    "gusty dj": "Gusty DJ",
    "la juntada de los artistas": "La Juntada de los Artistas",
}


def clean_isrc(value: str) -> str:
    from app.contract_video import is_video_root
    if is_video_root(value):
        return value
    isrc = re.sub(r"[^A-Z0-9]", "", value.strip().upper())
    if not ISRC_PATTERN.fullmatch(isrc):
        raise ValueError("ISRC inválido.")
    return isrc


def artist_key(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.strip())
    unaccented = "".join(char for char in normalized if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", unaccented.casefold())


def canonical_artist(value: str) -> str:
    cleaned = re.sub(r"\s+", " ", value.strip())
    return KNOWN_ARTISTS.get(artist_key(cleaned), cleaned)


def parse_artists(raw: str, source: str) -> list[str]:
    if source == "onerpm":
        matches = re.findall(
            r"(?:^|,)\s*([^,]+?)\s*\(\s*(performer|featuring)\s*\)", raw, re.I
        )
        return [canonical_artist(name) for name, _role in matches]
    separator = {
        "orchard": r"\|",
        "soundon": r"\s*,\s*",
        "dashgo": r"(?!)",
        "fuga": r"\s*,\s*|\s+and\s+|\s+featuring\s+|\s+feat\.?\s+",
    }.get(source, r"\s*,\s*|\s+and\s+|\s+&\s+|\s+featuring\s+|\s+feat\.?\s+")
    parts = re.split(separator, raw, flags=re.I)
    return [canonical_artist(name) for name in parts if name.strip()]


def _ada_artists(raw: str, project_title: str) -> tuple[list[str], str | None]:
    del project_title
    parts = parse_artists(raw, "ada")
    if len(raw) == 30 and parts and (len(parts[-1]) <= 2 or raw.endswith(("&", ","))):
        return parts[:-1] if len(parts[-1]) <= 2 else parts, "Credito ADA posiblemente recortado; no se infieren participantes desde el titulo."
    return parts, None


@lru_cache(maxsize=512)
def _artist_suggestions(isrc: str, raw_path: str, file_mtime_ns: int) -> dict[str, Any]:
    del file_mtime_ns
    frame = pl.scan_parquet(raw_path)
    schema = set(frame.collect_schema().names())
    filtered = frame.filter(pl.col("asset_isrc") == isrc) if "asset_isrc" in schema else None
    first_sale_date = None
    first_sale_precision = None
    if filtered is not None:
        date_fields = [name for name in ("sale_start_date", "transaction_date") if name in schema]
        day_values = [
            pl.col(name).cast(pl.Utf8).str.extract(r"^(\d{4}-\d{2}-\d{2})", 1).str.strptime(pl.Date, "%Y-%m-%d", strict=False)
            for name in date_fields
        ]
        day_expr = pl.min_horizontal(day_values) if day_values else pl.lit(None).cast(pl.Date)
        month_expr = (
            pl.col("transaction_month").cast(pl.Utf8).str.extract(r"^(\d{4}-(?:0[1-9]|1[0-2]))$", 1)
            if "transaction_month" in schema else pl.lit(None).cast(pl.Utf8)
        )
        first = filtered.select(day_expr.min().alias("day"), month_expr.min().alias("month")).collect().row(0, named=True)
        day = first["day"].isoformat() if first["day"] else None
        month = first["month"]
        if month and (not day or month < day[:7]):
            first_sale_date, first_sale_precision = month, "month"
        elif day:
            first_sale_date, first_sale_precision = day, "day"
    columns = ["source"] + sorted({
        field for fields in (*ARTIST_FIELDS.values(), *CONTEXT_FIELDS.values())
        for field in fields if field in schema
    })
    if "asset_isrc" not in schema or len(columns) == 1:
        return {"artists": [], "evidence": [], "warnings": ["Sin campos de artistas en el crudo."],
                "first_sale_date": first_sale_date, "first_sale_precision": first_sale_precision}
    rows = (
        filtered
        .select(columns)
        .unique()
        .collect()
        .to_dicts()
    )
    rows.sort(key=lambda row: tuple(str(row.get(column) or "") for column in columns))
    evidence: list[dict[str, Any]] = []
    candidates: list[tuple[list[str], bool]] = []
    warnings: list[str] = []
    evidence_seen: set[tuple[str, str, str]] = set()
    for row in rows:
        source = str(row.get("source") or "").lower()
        for field in ARTIST_FIELDS.get(source, ()):
            raw = str(row.get(field) or "").strip()
            if not raw:
                continue
            if source == "ada":
                artists, warning = _ada_artists(raw, str(row.get("Project Title") or ""))
                used = field == "artist_catalog_style" or not row.get("artist_catalog_style")
                if row.get("artist_credit_status") in {"possible_truncation", "conflicting_prefix"}:
                    warning = warning or "Credito ADA posiblemente incompleto; se conserva la evidencia original."
            elif source == "soundon":
                artists, warning = parse_artists(raw, source), None
                used = field == "artist_catalog_style" or not row.get("artist_catalog_style")
                if row.get("soundon_artist_credit_status") in {"conflicting_participants", "principal_unresolved"}:
                    warning = "Credito SoundOn sin referencia ISRC univoca; no se decide el principal por UPC."
            else:
                artists, warning = parse_artists(raw, source), None
                used = True
            if warning and used:
                warnings.append(warning)
            if artists and used:
                candidates.append((unique_credit_names(artists), warning is None))
            evidence_key = (source, field, raw)
            if evidence_key not in evidence_seen:
                evidence.append({"source": source, "field": field, "raw": raw, "artists": artists, "used": used})
                evidence_seen.add(evidence_key)
        for field in CONTEXT_FIELDS.get(source, ()):
            raw = str(row.get(field) or "").strip()
            evidence_key = (source, field, raw)
            if raw and evidence_key not in evidence_seen:
                evidence.append({"source": source, "field": field, "raw": raw, "artists": [],
                                 "used": False})
                evidence_seen.add(evidence_key)
    complete = [names for names, reliable in candidates if reliable]
    comparable = complete or [names for names, _ in candidates]
    artists = max(comparable, key=len, default=[])
    principal_uncertain = False
    if any(row.get("soundon_artist_credit_status") in {"conflicting_participants", "principal_unresolved"} for row in rows):
        principal_uncertain = True
    if comparable:
        common = set.intersection(*(set(map(artist_key, names)) for names in comparable))
        if any(set(map(artist_key, names)) != common for names in comparable):
            artists = [name for name in artists if artist_key(name) in common]
            warnings.append("Las fuentes de pista discrepan; sugerimos solo los nombres comunes. Revisar antes de cerrar.")
        if len({artist_key(names[0]) for names in comparable if names}) > 1:
            principal_uncertain = True
            warnings.append("Las fuentes difieren en el artista principal; confirmar el orden manualmente.")
    if len(artists) > 11:
        warnings.append("Hay más de diez participantes sugeridos; revisar el crudo.")
    return {"artists": artists, "evidence": evidence, "warnings": list(dict.fromkeys(warnings)),
            "principal_uncertain": principal_uncertain,
            "first_sale_date": first_sale_date, "first_sale_precision": first_sale_precision}


def artist_suggestions(
    isrc: str, raw_path: Path | None, fallback: str | None,
    catalog_artists: list[str] | None = None, catalog_artist_evidence: str | None = None,
) -> dict[str, Any]:
    from scripts.lib.catalog_participant_resolution import resolution_from_evidence, native_records
    common = resolution_from_evidence(isrc, catalog_artists, catalog_artist_evidence)
    if common is not None:
        # Existing helpers still supply dates/principal confidence, never the membership list.
        original = json.dumps(native_records(json.loads(catalog_artist_evidence or "[]")), ensure_ascii=True)
        result = artist_suggestions(isrc, raw_path, fallback, common["original_artists"], original)
        result["artists"] = list(common["artists"] or [])
        result["artists_reported"] = list(common["artists"] or [])
        if not common["original_artists"] and len(result["artists"]) > 1:
            result["principal_uncertain"] = True
        result["participant_resolution_status"] = common["status"]
        result["participant_resolution_rule"] = common["rule"]
        result["participant_alternatives"] = common["claims"]
        result["evidence"] = [*result.get("evidence", []), common]
        if common["status"] in {"completed_from_native_track", "consistent", "manual_protected"}:
            obsolete = {"Las fuentes difieren en participantes; se conservan los nombres informados, sin asignar porcentajes.",
                        "Las fuentes de pista discrepan; sugerimos solo los nombres comunes. Revisar antes de cerrar."}
            result["warnings"] = [message for message in result.get("warnings", []) if message not in obsolete]
        if common["status"] in {"review_required", "conflicting_participants"}:
            result["warnings"] = [*result.get("warnings", []), "La evidencia de participantes requiere revision; se conserva la lista del catalogo sin completar por suposicion."]
        return result
    from scripts.lib.catalog_artist_extensions import contract_credit_base
    base = contract_credit_base(isrc, catalog_artists, catalog_artist_evidence)
    if base is not None:
        result = artist_suggestions(isrc, raw_path, fallback, base["artists"], base["evidence"])
        result["artists"] = catalog_artists
        result["evidence"] = [*result.get("evidence", []), *base["title_evidence"]]
        return result
    raw_result = None
    if raw_path and raw_path.exists():
        try:
            raw_result = _artist_suggestions(isrc, str(raw_path), raw_path.stat().st_mtime_ns)
            if raw_result["evidence"] and catalog_artists is None:
                return raw_result
        except (OSError, pl.PolarsError):
            pass
    fallback = fallback or ""
    artists = catalog_artists if catalog_artists is not None else parse_artists(fallback, "catalog")
    result = {
        "artists": artists,
        "evidence": [{"source": "catalog", "field": "artist_statement", "raw": fallback, "artists": artists, "used": True}],
        "warnings": ["Sugerencia basada en el catálogo; confirmar con el statement."],
        "principal_uncertain": False,
        "first_sale_date": raw_result.get("first_sale_date") if raw_result else None,
        "first_sale_precision": raw_result.get("first_sale_precision") if raw_result else None,
    }
    if catalog_artists is not None:
        result = dict(raw_result or result)
        evidence = json.loads(catalog_artist_evidence or "[]")
        from scripts.lib.catalog_artist_extensions import canonical, credit_identity_evidence
        evidence = credit_identity_evidence(evidence)
        identity_artists = [canonical(name) for name in catalog_artists]
        track_credits = [entry["artists"] for entry in evidence
                         if entry.get("field") == "Asset Artist" and entry.get("artists")]
        principal_keys = {artist_key(names[0]) for names in track_credits}
        result["artists"] = catalog_artists
        proposed_principal = {artist_key(identity_artists[0])} if identity_artists else set()
        result["principal_uncertain"] = (
            bool(result.get("principal_uncertain")) or len(principal_keys) != 1 or principal_keys != proposed_principal
        )
        from app.master_contract_participants import onerpm_principal
        source_principal = onerpm_principal(evidence, identity_artists, bool((raw_result or {}).get("principal_uncertain")))
        if source_principal is not None:
            result["principal_uncertain"] = source_principal
        from app.master_contract_participants import ada_principal
        ada_uncertain = ada_principal(evidence, identity_artists)
        if ada_uncertain is not None:
            result["principal_uncertain"] = ada_uncertain
        from app.master_contract_participants import orchard_principal
        orchard_uncertain = orchard_principal(evidence, identity_artists,
            bool((raw_result or {}).get("principal_uncertain")), isrc=isrc)
        if orchard_uncertain is not None:
            result["principal_uncertain"] = orchard_uncertain
        result["evidence"] = [*result.get("evidence", []), {
            "source": "catalog", "field": "catalog_artists", "raw": fallback,
            "artists": catalog_artists, "used": True,
        }]
        from app.master_contract_participants import soundon_suggestions
        soundon_result = soundon_suggestions(result, evidence, identity_artists, raw_result, isrc=isrc)
        if soundon_result is not None:
            result = soundon_result
        from app.master_contract_participants import dashgo_suggestions
        dashgo_result = dashgo_suggestions(result, evidence, identity_artists, raw_result, isrc=isrc)
        if dashgo_result is not None:
            result = dashgo_result
    return result


def contract_statement_baseline(summary: pl.LazyFrame, cutoff_month: str) -> pl.DataFrame:
    required = {"statement_period", "source", "account", "isrc", "amount_usd"}
    missing = required - set(summary.collect_schema().names())
    if missing:
        raise ValueError(f"Faltan columnas en la base de Contratos: {', '.join(sorted(missing))}.")
    return (
        summary
        .filter(
            (pl.col("statement_period") <= cutoff_month)
            & pl.col("isrc").fill_null("").str.contains(ISRC_PATTERN.pattern)
        )
        .group_by(["isrc", "source", "account"])
        .agg([
            pl.sum("amount_usd").alias("amount_usd"),
            pl.min("statement_period").alias("first_statement_month"),
            pl.max("statement_period").alias("last_statement_month"),
        ])
        .rename({"isrc": "asset_isrc"})
        .collect(engine="streaming")
    )


def contract_analysis_catalog(current: pl.DataFrame, baseline_net: pl.DataFrame) -> pl.DataFrame:
    if baseline_net.get_column("asset_isrc").n_unique() != baseline_net.height:
        raise ValueError("La base neta de Contratos tiene ISRC duplicados.")
    historical_amounts = baseline_net.select([
        "asset_isrc",
        pl.col("amount_usd").alias("_contract_analysis_amount_usd"),
        pl.col("first_statement_month").alias("_contract_first_statement_month"),
        pl.col("last_statement_month").alias("_contract_last_statement_month"),
    ])
    return (
        current
        .join(historical_amounts, on="asset_isrc", how="left")
        .with_columns(pl.col("_contract_analysis_amount_usd").fill_null(0.0).alias("amount_usd"))
        .drop("_contract_analysis_amount_usd")
        .sort(["amount_usd", "asset_isrc"], descending=[True, False])
    )


def suggested_split(
    artists: list[str], contracts: dict[str, dict[str, Any]] | None = None,
    first_statement_date: str | None = None,
    *, principal_uncertain: bool = False,
) -> dict[str, Any]:
    contracts = contracts or {}
    principal = artists[0] if artists and not principal_uncertain else ""
    main_contract = contracts.get(artist_key(principal))
    base = main_contract["indyana_percent"] if main_contract else None
    is_project = bool(main_contract and main_contract["is_project"])
    result = {
        "agreements": [{
            "id": "principal",
            "label": "Contrato principal",
            "commercialization": "pending",
            "allocation_model": "pools",
            "contract_kind": "project" if is_project else "simple",
            "master_pool_percent": base,
            "company_name": "Indyana",
            "owner_split_mode": "percent",
            "owners": [{"name": "Indyana", "percent": 100}],
            # First observed revenue is evidence, not an agreed contractual start.
            "effective_from": None,
            "effective_until": None,
        }],
        "master_type": "pending",
        "other_master_artist": None,
        "has_contract": main_contract["has_contract"] if main_contract else None,
        "agreement_confirmed": False,
        "effective_from": None,
        "principal": principal,
        "indyana_percent": base,
        "principal_percent": 100 - base if base is not None and len(artists) == 1 else None,
        "apply_guest_contracts": is_project,
        "principal_rule": {"treatment": "project_owners" if is_project else "direct"},
        "participants": [
            {
                "artist": artist,
                "percent": None,
                "internal_contract_indyana_percent": contracts.get(artist_key(artist), {}).get("indyana_percent"),
                "rule": {
                    "treatment": "artist_contract" if is_project and artist_key(artist) in contracts else "direct",
                    "retained_percent": contracts.get(artist_key(artist), {}).get("indyana_percent"),
                    "retained_recipient": "Indyana",
                    "contract_artist": contracts.get(artist_key(artist), {}).get("artist_name"),
                    "contract_version": contracts.get(artist_key(artist), {}).get("version"),
                    "beneficiaries": contract_beneficiaries(contracts[artist_key(artist)]) if is_project and artist_key(artist) in contracts else None,
                },
            }
            for artist in (artists[:10] if principal_uncertain else artists[1:11])
        ],
        "notes": "",
    }
    # Named artist beneficiaries take precedence over the historical project flag.
    if main_contract and main_contract.get("beneficiaries") is not None:
        result["agreements"][0]["master_pool_percent"] = 0
        if len(artists) == 1:
            result["agreements"][0]["contract_kind"] = "simple"
        result["principal_percent"] = 100 if len(artists) == 1 else None
        result["principal_rule"] = {
            "treatment": "artist_contract", "beneficiaries": contract_beneficiaries(main_contract),
            "contract_artist": main_contract["artist_name"], "contract_version": main_contract["version"],
        }
    return result


def ensure_sqlite_tables(conn: Any) -> None:
    if is_postgres_connection(conn):
        return
    conn.execute(
        """CREATE TABLE IF NOT EXISTS master_contract_splits (
            isrc TEXT PRIMARY KEY,
            payload_json TEXT NOT NULL,
            is_closed INTEGER NOT NULL DEFAULT 0,
            future_reports_selected INTEGER NOT NULL DEFAULT 0,
            version INTEGER NOT NULL,
            updated_by TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS master_contract_split_history (
            isrc TEXT NOT NULL,
            version INTEGER NOT NULL,
            payload_json TEXT NOT NULL,
            is_closed INTEGER NOT NULL,
            future_reports_selected INTEGER NOT NULL,
            updated_by TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (isrc, version)
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_master_contract_splits_closed ON master_contract_splits(is_closed)")


def ensure_artist_contract_tables(conn: Any) -> None:
    if is_postgres_connection(conn):
        return
    conn.execute(
        """CREATE TABLE IF NOT EXISTS master_artist_contracts (
            artist_key TEXT PRIMARY KEY, artist_name TEXT NOT NULL,
            indyana_percent REAL NOT NULL, has_contract INTEGER NOT NULL,
            effective_from TEXT, is_project INTEGER NOT NULL DEFAULT 0,
            is_active INTEGER NOT NULL DEFAULT 1, notes TEXT NOT NULL DEFAULT '',
            version INTEGER NOT NULL, updated_by TEXT NOT NULL, updated_at TEXT NOT NULL
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS master_artist_contract_history (
            artist_key TEXT NOT NULL, version INTEGER NOT NULL, payload_json TEXT NOT NULL,
            updated_by TEXT NOT NULL, updated_at TEXT NOT NULL,
            PRIMARY KEY (artist_key, version)
        )"""
    )


def contract_beneficiaries(contract: dict[str, Any]) -> list[dict[str, Any]]:
    """Legacy two-party contracts retain their meaning until explicitly edited."""
    if contract.get("beneficiaries") is not None:
        return contract["beneficiaries"]
    return [{"name": "Indyana", "percent": float(contract["indyana_percent"])},
            {"name": contract["artist_name"], "percent": 100 - float(contract["indyana_percent"])}]


def validate_contract_beneficiaries(items: list[dict[str, Any]], *, minimum: int = 2, maximum: int = 12) -> None:
    if not minimum <= len(items) <= maximum:
        raise ValueError("El contrato requiere entre dos y doce beneficiarios." if minimum == 2 and maximum == 12
                         else f"El contrato requiere entre {minimum} y {maximum} beneficiarios.")
    seen: set[str] = set()
    total = 0.0
    for item in items:
        name = str(item.get("name") or "").strip()
        key = artist_key(name)
        if not key or len(name) > 200 or key in seen:
            raise ValueError("Cada beneficiario debe tener un nombre válido y único.")
        seen.add(key)
        value = item.get("percent")
        if value is None or not math.isfinite(float(value)) or not 0 <= float(value) <= 100:
            raise ValueError("Completá los porcentajes de los beneficiarios entre 0 y 100.")
        total += float(value)
    if abs(total - 100) > 0.0001:
        raise ValueError("Los beneficiarios del contrato deben sumar 100%.")


def list_artist_contracts(conn: Any) -> list[dict[str, Any]]:
    ensure_artist_contract_tables(conn)
    rows = conn.execute("SELECT * FROM master_artist_contracts ORDER BY artist_name").fetchall()
    return [
        {
            "artist_key": row["artist_key"],
            "artist_name": row["artist_name"],
            "indyana_percent": float(row["indyana_percent"]),
            "beneficiaries": json.loads(row["beneficiaries_json"]) if "beneficiaries_json" in row.keys() and row["beneficiaries_json"] else None,
            "has_contract": bool(row["has_contract"]),
            "effective_from": row["effective_from"],
            "is_project": bool(row["is_project"]),
            "is_active": bool(row["is_active"]),
            "notes": row["notes"],
            "version": int(row["version"]),
            "updated_by": row["updated_by"],
            "updated_at": row["updated_at"],
        }
        for row in rows
    ]


def active_artist_contracts(conn: Any) -> dict[str, dict[str, Any]]:
    from app.royalty_scope import is_wml
    if is_wml():return {}
    return {row["artist_key"]: row for row in list_artist_contracts(conn) if row["is_active"]}


def save_artist_contract(
    conn: Any, contract: dict[str, Any], *, expected_version: int, actor: str,
) -> dict[str, Any]:
    ensure_artist_contract_tables(conn)
    name = canonical_artist(str(contract.get("artist_name") or ""))
    key = artist_key(name)
    if not key or len(name) > 200:
        raise ValueError("Indicá un nombre de artista válido.")
    beneficiaries = contract.get("beneficiaries")
    if beneficiaries is not None:
        if not is_postgres_connection(conn):
            raise ValueError("Los contratos con beneficiarios usan exclusivamente Cloud SQL Postgres.")
        validate_contract_beneficiaries(beneficiaries)
        if artist_key(name) not in {artist_key(item["name"]) for item in beneficiaries}:
            raise ValueError("El artista debe estar incluido entre los beneficiarios.")
        beneficiaries = [{"name": item["name"].strip(), "percent": float(item["percent"])} for item in beneficiaries]
        percent = next((item["percent"] for item in beneficiaries if artist_key(item["name"]) == "indyana"), 0.0)
    else:
        percent = float(contract["indyana_percent"])
    if not math.isfinite(percent) or percent < 0 or percent > 100:
        raise ValueError("El porcentaje de Indyana debe estar entre 0 y 100.")
    effective_from = contract.get("effective_from") or None
    if effective_from and not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", str(effective_from)):
        raise ValueError("La vigencia debe tener formato AAAA-MM.")
    notes = str(contract.get("notes") or "").strip()
    if len(notes) > 3000:
        raise ValueError("Las notas no pueden superar 3000 caracteres.")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    version = expected_version + 1
    values = (
        name, percent, int(bool(contract["has_contract"])), effective_from,
        int(bool(contract.get("is_project"))), int(bool(contract.get("is_active", True))),
        notes, version, actor, now, key,
    )
    if expected_version == 0:
        insert = """INSERT INTO master_artist_contracts
            (artist_name, indyana_percent, has_contract, effective_from, is_project,
             is_active, notes, version, updated_by, updated_at, artist_key)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(artist_key) DO NOTHING"""
        if is_postgres_connection(conn):
            cursor = conn.execute(db_sql(conn, f"WITH inserted AS ({insert} RETURNING artist_key) SELECT artist_key FROM inserted"), values)
            saved = cursor.fetchone() is not None
        else:
            saved = conn.execute(insert, values).rowcount == 1
    else:
        cursor = conn.execute(
            db_sql(conn, """UPDATE master_artist_contracts SET artist_name = ?, indyana_percent = ?,
                has_contract = ?, effective_from = ?, is_project = ?, is_active = ?,
                notes = ?, version = ?, updated_by = ?, updated_at = ?
                WHERE artist_key = ? AND version = ?"""), values + (expected_version,),
        )
        saved = cursor.rowcount == 1
    if not saved:
        raise ValueError("El contrato cambió desde que lo abriste. Actualizalo antes de guardar.")
    result = {
        "artist_key": key, "artist_name": name, "indyana_percent": percent,
        "has_contract": bool(contract["has_contract"]), "effective_from": effective_from,
        "is_project": bool(contract.get("is_project")), "is_active": bool(contract.get("is_active", True)),
        "notes": notes, "version": version, "updated_by": actor, "updated_at": now,
    }
    if beneficiaries is not None:
        conn.execute(db_sql(conn, "UPDATE master_artist_contracts SET beneficiaries_json = ? WHERE artist_key = ?"),
                     (json.dumps(beneficiaries, ensure_ascii=False), key))
    elif is_postgres_connection(conn):
        # Old clients cannot silently erase an existing multi-beneficiary contract.
        previous = conn.execute(db_sql(conn, "SELECT beneficiaries_json FROM master_artist_contracts WHERE artist_key = ?"), (key,)).fetchone()
        if previous and previous["beneficiaries_json"]:
            raise ValueError("Este contrato tiene beneficiarios. Actualizá la ficha antes de guardar.")
    result["beneficiaries"] = beneficiaries
    history_values = (key, version, json.dumps(result, ensure_ascii=False, sort_keys=True), actor, now)
    history_insert = """INSERT INTO master_artist_contract_history
        (artist_key, version, payload_json, updated_by, updated_at) VALUES (?, ?, ?, ?, ?)"""
    if is_postgres_connection(conn):
        conn.execute(db_sql(conn, f"WITH inserted AS ({history_insert} RETURNING artist_key) SELECT artist_key FROM inserted"), history_values)
    else:
        conn.execute(history_insert, history_values)
    return result


def read_split(conn: Any, isrc: str) -> dict[str, Any] | None:
    from app.royalty_scope import is_wml
    if is_wml():
        from app.royalty_workspace_store import records
        row=records('master_split',conn=conn).get(isrc)
        if not row:return None
        return {'isrc':isrc,**row['payload'],'version':row['version'],'updated_by':row['updated_by'],'updated_at':row['updated_at']}
    ensure_sqlite_tables(conn)
    row = conn.execute(
        db_sql(conn, "SELECT * FROM master_contract_splits WHERE isrc = ?"), (isrc,)
    ).fetchone()
    if row is None:
        return None
    return {
        "isrc": isrc,
        "split": json.loads(row["payload_json"]),
        "closed": bool(row["is_closed"]),
        "future_reports_selected": bool(row["future_reports_selected"]),
        "version": int(row["version"]),
        "updated_by": row["updated_by"],
        "updated_at": row["updated_at"],
    }


def contract_commercializations(split: dict[str, Any]) -> list[str]:
    agreements = split.get("agreements") or []
    if agreements:
        kinds = {agreement.get("commercialization") for agreement in agreements}
    else:
        legacy = split.get("master_type")
        kinds = ({"master"} if legacy in {"indyana_master", "mawz_master", "indyana_and_other", "mawz_and_other"}
                 else {"distribution"} if legacy in {"distribution", "distribution_mawz"} else set())
    return [kind for kind in ("master", "distribution") if kind in kinds] or ["pending"]


def read_split_statuses(conn: Any) -> dict[str, dict[str, Any]]:
    from app.royalty_scope import is_wml
    if is_wml():
        from app.royalty_workspace_store import records
        return {key:{'closed':r['payload'].get('closed',False),'future_reports_selected':r['payload'].get('future_reports_selected',False),
            'commercialization_types':contract_commercializations(r['payload'].get('split',{})),
            'version':r['version'],'updated_at':r['updated_at']} for key,r in records('master_split',conn=conn).items()}
    ensure_sqlite_tables(conn)
    rows = conn.execute(
        "SELECT isrc, payload_json, is_closed, future_reports_selected, version, updated_at FROM master_contract_splits"
    ).fetchall()
    return {
        row["isrc"]: {
            "commercialization_types": contract_commercializations(json.loads(row["payload_json"])),
            "closed": bool(row["is_closed"]),
            "future_reports_selected": bool(row["future_reports_selected"]),
            "version": int(row["version"]),
            "updated_at": row["updated_at"],
        }
        for row in rows
    }


def validate_split(split: dict[str, Any], closed: bool, future_reports_selected: bool) -> None:
    effective_from = split.get("effective_from")
    if effective_from:
        try:
            _period_start(str(effective_from))
        except ValueError as exc:
            raise ValueError("La fecha de vigencia no es válida.") from exc
    # Legacy report opt-in is ignored; consumers use closed, validated agreements.
    if closed and not split.get("agreement_confirmed"):
        raise ValueError("Para cerrar, confirmá el acuerdo y el artista principal.")
    agreements = split.get("agreements")
    if agreements:
        if len(agreements) > 20:
            raise ValueError("Se admiten hasta veinte contratos por ISRC.")
        ids: set[str] = set()
        intervals: list[tuple[date, date, str, dict]] = []
        from app.contract_scope import source_accounts, scopes_overlap, agreement_start
        for index, agreement in enumerate(agreements, start=1):
            source_accounts(agreement)
            agreement_id = str(agreement.get("id") or "").strip()
            if not agreement_id or agreement_id in ids:
                raise ValueError("Cada contrato debe tener un identificador único.")
            ids.add(agreement_id)
            label = str(agreement.get("label") or f"Contrato {index}").strip()
            commercialization = agreement.get("commercialization")
            if agreement.get("distribution_recipients") is not None:
                distribution_recipient_rows(agreement, closed=closed)
            if closed and commercialization not in {"distribution", "master"}:
                raise ValueError(f"{label}: elegí Distribución o Master.")
            start = agreement.get("effective_from")
            end = agreement.get("effective_until")
            if closed and not start and not agreement.get("effective_from_history"):
                raise ValueError(f"{label}: completá Vigente desde.")
            try:
                start_date = agreement_start(agreement)
                end_date = _period_end(str(end)) if end else None
            except ValueError as exc:
                raise ValueError(f"{label}: la vigencia debe ser una fecha o un mes válido.") from exc
            if start_date and end_date and start_date > end_date:
                raise ValueError(f"{label}: la vigencia hasta es anterior a la vigencia desde.")
            if start_date:
                intervals.append((start_date, end_date or date.max, label, agreement))
            owners = agreement.get("owners") or []
            if commercialization == "distribution" and owners:
                raise ValueError(f"{label}: una distribución no lleva titulares de master.")
            if commercialization == "master":
                if closed and not owners:
                    raise ValueError(f"{label}: agregá al menos un titular del master.")
                owner_keys = [artist_key(str(owner.get("name") or "")) for owner in owners]
                named_owners = [key for key in owner_keys if key]
                if (closed and any(not key for key in owner_keys)) or len(set(named_owners)) != len(named_owners):
                    raise ValueError(f"{label}: los titulares deben tener nombres únicos.")
            if agreement.get("allocation_model") == "pools":
                _validate_pool_allocation(agreement, agreement.get("allocation") or split, closed, label)
            else:
                _validate_allocation(agreement.get("allocation") or split, owners, commercialization, closed, label)
        intervals.sort(key=lambda interval: interval[0])
        for index, current in enumerate(intervals):
            for previous in intervals[:index]:
                if current[0] <= previous[1] and scopes_overlap(previous[3], current[3]):
                    raise ValueError(f"{previous[2]} y {current[2]}: las vigencias se superponen para la misma distribuidora/cuenta. El siguiente contrato debe comenzar después del último día del anterior.")
    else:
        if closed and (split.get("master_type") == "pending" or split.get("has_contract") is None):
            raise ValueError("Para cerrar, indicá el tipo de master y si existe contrato.")
        if closed and split.get("master_type") in {"indyana_and_other", "mawz_and_other"} and not str(split.get("other_master_artist") or "").strip():
            raise ValueError("Para cerrar, elegí el otro artista titular del master.")
        _validate_allocation(split, [], "distribution", closed, "Reparto")


def distribution_recipient_rows(agreement: dict[str, Any], *, closed: bool = True) -> list[dict[str, Any]]:
    recipients = agreement.get("distribution_recipients")
    pool = agreement.get("master_pool_percent")
    if recipients is None:
        return [{"name": agreement.get("company_name") or "Indyana", "percent": float(pool or 0)}]
    if agreement.get("commercialization") != "distribution" or agreement.get("allocation_model") != "pools":
        raise ValueError("Los destinatarios multiples corresponden a distribucion con reparto inicial.")
    if pool is not None and (not math.isfinite(float(pool)) or not 0 <= float(pool) <= 100):
        raise ValueError("El porcentaje de comercializacion debe estar entre 0 y 100.")
    if not isinstance(recipients, list) or not 1 <= len(recipients) <= 12 or any(not isinstance(row, dict) for row in recipients):
        raise ValueError("Se admiten entre uno y doce destinatarios de distribucion.")
    names = [artist_key(str(row.get("name") or "")) for row in recipients]
    named = [name for name in names if name]
    if len(named) != len(set(named)):
        raise ValueError("Hay destinatarios de distribucion repetidos.")
    for row in recipients:
        value = row.get("percent")
        if value is not None and (not math.isfinite(float(value)) or not 0 <= float(value) <= 100):
            raise ValueError("Los porcentajes de los destinatarios deben estar entre 0 y 100.")
    if len(recipients) == 1:
        rows = [{"name": str(recipients[0].get("name") or ""), "percent": pool}]
    else:
        rows = recipients
        if pool is not None and sum(float(row.get("percent") or 0) for row in rows) > float(pool) + .0001:
            raise ValueError("Los destinatarios superan el porcentaje de comercializacion.")
    if closed and (any(not name for name in names) or pool is None or any(row.get("percent") is None for row in rows)
                   or abs(sum(float(row.get("percent") or 0) for row in rows) - float(pool)) > .0001):
        raise ValueError("Completa los destinatarios; sus porcentajes deben sumar exactamente el porcentaje de comercializacion.")
    return [{"name": row.get("name") or "", "percent": row.get("percent")} for row in rows]


def _validate_pool_allocation(agreement: dict[str, Any], allocation: dict[str, Any], closed: bool, label: str) -> None:
    def check_percent(value: Any) -> None:
        if value is not None and (not math.isfinite(float(value)) or not 0 <= float(value) <= 100):
            raise ValueError(f"{label}: los porcentajes deben estar entre 0 y 100.")

    pool = agreement.get("master_pool_percent")
    check_percent(pool)
    if closed and agreement.get("commercialization") == "distribution" and agreement.get("distribution_recipients") is None and not str(agreement.get("company_name", "Indyana")).strip():
        raise ValueError(f"{label}: completá el destinatario de la comercialización.")
    owners = agreement.get("owners") or []
    if len(owners) > 12:
        raise ValueError(f"{label}: se admiten hasta doce titulares.")
    equal = agreement.get("owner_split_mode") == "equal"
    for owner in owners:
        check_percent(owner.get("percent"))
    ownership = 100 if equal and owners else sum(float(owner.get("percent") or 0) for owner in owners)
    if agreement.get("commercialization") == "master":
        if ownership > 100.0001:
            raise ValueError(f"{label}: los titulares de la bolsa master superan el 100%.")
        if closed and (abs(ownership - 100) > 0.0001 or (not equal and any(owner.get("percent") is None for owner in owners))):
            raise ValueError(f"{label}: los titulares de la bolsa master deben sumar 100%.")

    rows = [{"artist": allocation.get("principal"), "percent": allocation.get("principal_percent"),
             "rule": allocation.get("principal_rule")}, *(allocation.get("participants") or [])]
    if len(rows) > 11:
        raise ValueError(f"{label}: se admiten hasta diez participantes adicionales.")
    seen: set[str] = set()
    for row in rows:
        key = artist_key(str(row.get("artist") or ""))
        if (closed and not key) or (key and key in seen):
            raise ValueError(f"{label}: cada participante debe tener un nombre único.")
        if key:
            seen.add(key)
        check_percent(row.get("percent"))
        rule = row.get("rule") or {}
        treatment = rule.get("treatment", "direct")
        if treatment not in {"direct", "artist_contract", "project_owners"}:
            raise ValueError(f"{label}: tratamiento de participación inválido.")
        if treatment == "project_owners":
            if agreement.get("commercialization") == "distribution" or agreement.get("contract_kind") != "project":
                raise ValueError(f"{label}: repartir entre socios requiere un proyecto con titulares de master.")
        if treatment == "artist_contract":
            beneficiaries = rule.get("beneficiaries")
            if beneficiaries is not None:
                validate_contract_beneficiaries(beneficiaries, minimum=1 if rule.get("contract_number") else 2,
                                               maximum=23 if rule.get("contract_number") else 12)
                if key not in {artist_key(item["name"]) for item in beneficiaries}:
                    raise ValueError(f"{label}: el artista debe estar incluido en su contrato.")
                continue
            retained = rule.get("retained_percent")
            check_percent(retained)
            if closed and (retained is None or not str(rule.get("retained_recipient") or "").strip()):
                raise ValueError(f"{label}: completá el contrato y destinatario de la retención de {row.get('artist') or 'cada artista'}.")
    participation = sum(float(row.get("percent") or 0) for row in rows)
    total = float(pool or 0) + participation
    if total > 100.0001:
        raise ValueError(f"{label}: bolsa master/comercialización y participaciones superan el 100%.")
    if closed and (pool is None or any(row.get("percent") is None for row in rows) or abs(total - 100) > 0.0001):
        raise ValueError(f"{label}: completá las dos bolsas; master/comercialización y participaciones deben sumar 100%.")


def _validate_allocation(allocation: dict[str, Any], owners: list[dict[str, Any]], commercialization: str | None, closed: bool, label: str) -> None:
    principal = str(allocation.get("principal") or "").strip()
    if closed and not principal:
        raise ValueError(f"{label}: completá el artista principal.")
    participants = allocation.get("participants") or []
    if len(participants) > 10:
        raise ValueError("El piloto admite hasta diez participantes por ISRC.")
    seen = {artist_key(principal)} if principal else set()
    for item in participants:
        key = artist_key(str(item.get("artist") or ""))
        if not key or key in seen:
            raise ValueError(f"{label}: cada participante debe tener un nombre único y distinto del principal.")
        seen.add(key)
        retained = item.get("internal_contract_indyana_percent")
        if retained is not None and (not math.isfinite(float(retained)) or not 0 <= float(retained) <= 100):
            raise ValueError(f"{label}: los porcentajes deben estar entre 0 y 100.")
    percentages = [allocation.get("principal_percent")]
    percentages.extend(item.get("percent") for item in participants)
    # For a master, company shares belong to owners, not a second economic pool.
    if commercialization == "master":
        percentages.extend(owner.get("percent") for owner in owners)
    else:
        percentages.append(allocation.get("indyana_percent"))
    if any(value is not None and (not math.isfinite(float(value)) or not 0 <= float(value) <= 100) for value in percentages):
        raise ValueError(f"{label}: los porcentajes deben estar entre 0 y 100.")
    total = sum(float(value or 0) for value in percentages)
    if total > 100.0001:
        raise ValueError(f"{label}: el total general de master y participaciones ({total:g}%) supera el 100%.")
    if closed and any(value is None for value in percentages):
        raise ValueError(f"{label}: para cerrar, completá todos los porcentajes.")
    if closed and abs(total - 100) > 0.0001:
        raise ValueError(f"{label}: para cerrar, el total general de master y participaciones debe sumar 100%.")


def _period_start(value: str) -> date:
    if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value):
        return date.fromisoformat(value + "-01")
    if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])-\d{2}", value):
        return date.fromisoformat(value)
    raise ValueError("Fecha o mes inválido.")


def _period_end(value: str) -> date:
    if len(value) == 7:
        _period_start(value)
        from calendar import monthrange
        year, month = map(int, value.split("-"))
        return date(year, month, monthrange(year, month)[1])
    return _period_start(value)


def save_split(
    conn: Any,
    isrc: str,
    split: dict[str, Any],
    *,
    closed: bool,
    future_reports_selected: bool,
    expected_version: int,
    actor: str,
) -> dict[str, Any]:
    from app.distribution_contracts import validate_distribution_references
    from copy import deepcopy
    from app.contract_scope import source_accounts
    split = deepcopy(split)
    for agreement in split.get("agreements") or []:
        if agreement.get("source_accounts") is not None:
            agreement["source_accounts"] = source_accounts(agreement)
    validate_distribution_references(conn, split)
    future_reports_selected = False  # Retired field retained only for old history readers.
    if split.get("code_association_overrides") and not is_postgres_connection(conn):
        raise ValueError("Los códigos asociados usan exclusivamente Cloud SQL Postgres.")
    if any(agreement.get("allocation_model") == "pools" for agreement in split.get("agreements") or []) and not is_postgres_connection(conn):
        raise ValueError("Los contratos con bolsas usan exclusivamente Cloud SQL Postgres.")
    from app.royalty_scope import is_wml
    if is_wml():
        from app.royalty_workspace_store import save_record
        validate_split(split,closed,future_reports_selected)
        if split.get('code_association_overrides'):raise ValueError('WML conserva cada ISRC; sus referencias no crean asociaciones automáticas.')
        payload={'split':split,'closed':closed,'future_reports_selected':future_reports_selected}
        row=save_record('master_split',isrc,payload,expected_version=expected_version,actor=actor,conn=conn)
        return {'isrc':isrc,**payload,'version':row['version'],'updated_by':row['updated_by'],'updated_at':row['updated_at']}
    ensure_sqlite_tables(conn)
    validate_split(split, closed, future_reports_selected)
    payload = json.dumps(split, ensure_ascii=False, sort_keys=True)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    version = expected_version + 1
    values = (payload, int(closed), int(future_reports_selected), version, actor, now, isrc)
    if expected_version == 0:
        if is_postgres_connection(conn):
            cursor = conn.execute(
                db_sql(conn, """WITH inserted AS (
                    INSERT INTO master_contract_splits
                    (payload_json, is_closed, future_reports_selected, version, updated_by, updated_at, isrc)
                    VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(isrc) DO NOTHING RETURNING isrc
                ) SELECT isrc FROM inserted"""), values
            )
            saved = cursor.fetchone() is not None
        else:
            cursor = conn.execute(
                """INSERT INTO master_contract_splits
                (payload_json, is_closed, future_reports_selected, version, updated_by, updated_at, isrc)
                VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(isrc) DO NOTHING""", values
            )
            saved = cursor.rowcount == 1
    else:
        cursor = conn.execute(
            db_sql(conn, """UPDATE master_contract_splits SET
                payload_json = ?, is_closed = ?, future_reports_selected = ?, version = ?,
                updated_by = ?, updated_at = ? WHERE isrc = ? AND version = ?"""),
            values + (expected_version,),
        )
        saved = cursor.rowcount == 1
    if not saved:
        raise ValueError("La ficha cambió desde que la abriste. Actualizala antes de guardar.")
    history_values = (isrc, version, payload, int(closed), int(future_reports_selected), actor, now)
    if is_postgres_connection(conn):
        conn.execute(
            db_sql(conn, """WITH inserted AS (
                INSERT INTO master_contract_split_history
                (isrc, version, payload_json, is_closed, future_reports_selected, updated_by, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING isrc
            ) SELECT isrc FROM inserted"""), history_values,
        )
    else:
        conn.execute(
            """INSERT INTO master_contract_split_history
            (isrc, version, payload_json, is_closed, future_reports_selected, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)""", history_values,
        )
    return {
        "isrc": isrc,
        "split": split,
        "closed": closed,
        "future_reports_selected": future_reports_selected,
        "version": version,
        "updated_by": actor,
        "updated_at": now,
    }

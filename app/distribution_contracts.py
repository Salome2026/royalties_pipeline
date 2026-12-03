"""Reusable distribution initial allocations; saved songs retain their own copy."""
from __future__ import annotations

import json
import math
import re
from copy import deepcopy
from datetime import date
from datetime import datetime, timezone
from typing import Any

from app.master_contracts import artist_key, distribution_recipient_rows
from app.operational_db import db_sql, is_postgres_connection
from app.royalty_scope import is_wml
from app.contract_scope import source_accounts, contract_number, contract_version, scopes_overlap, contains_scope, participation_contracts


def validate_conditions(contract: dict) -> dict:
    result = {}
    pairs = source_accounts(contract)
    if pairs is not None:
        result["source_accounts"] = pairs
    for field in ("catalog_from", "catalog_until"):
        value = contract.get(field)
        if value:
            try:
                date.fromisoformat(value)
            except (TypeError, ValueError) as exc:
                raise ValueError("Las condiciones del catálogo deben ser fechas válidas.") from exc
            result[field] = value
    if result.get("catalog_from") and result.get("catalog_until") and result["catalog_from"] > result["catalog_until"]:
        raise ValueError("El período de lanzamiento del catálogo está invertido.")
    return result


def require_distribution_scope(conn: Any) -> None:
    if is_wml() or not is_postgres_connection(conn):
        raise ValueError("Los contratos de distribución corresponden al catálogo habitual en Cloud SQL Postgres.")


def validate_terms(contract: dict) -> dict:
    label = re.sub(r"\s+", " ", str(contract.get("label") or "")).strip()
    sublabel = re.sub(r"\s+", " ", str(contract.get("sublabel") or "")).strip()
    if not label or max(len(label), len(sublabel)) > 200:
        raise ValueError("Ingresá un nombre de contrato; nombre y variante admiten hasta 200 caracteres.")
    pool = contract.get("master_pool_percent")
    if pool is None or not math.isfinite(float(pool)) or not 0 <= float(pool) <= 100:
        raise ValueError("Completá el porcentaje de comercialización entre 0 y 100.")
    agreement = {"commercialization": "distribution", "allocation_model": "pools",
                 "master_pool_percent": float(pool), "company_name": str(contract.get("company_name") or "").strip(),
                 "distribution_recipients": contract.get("distribution_recipients")}
    rows = distribution_recipient_rows(agreement)
    if any(not row["name"].strip() or len(row["name"].strip()) > 200 for row in rows):
        raise ValueError("Completá los destinatarios; admiten hasta 200 caracteres.")
    if agreement["distribution_recipients"] is not None:
        cleaned = [{"name": row["name"].strip(), "percent": float(row["percent"])} for row in rows]
        if len(cleaned) == 1:
            agreement.update(company_name=cleaned[0]["name"], distribution_recipients=None)
        else:
            agreement["distribution_recipients"] = cleaned
    notes = str(contract.get("notes") or "").strip()
    if len(notes) > 3000:
        raise ValueError("Las notas no pueden superar 3000 caracteres.")
    return {"label": label, "sublabel": sublabel, "master_pool_percent": float(pool),
            "company_name": agreement["company_name"], "distribution_recipients": agreement["distribution_recipients"],
            "notes": notes, **validate_conditions(contract)}


def _record(row) -> dict:
    return {"number": int(row["number"]), **json.loads(row["payload_json"]), "version": int(row["version"]),
            "updated_by": row["updated_by"], "updated_at": row["updated_at"]}


def list_distribution_contracts(conn: Any) -> list[dict]:
    return [row for row in list_contract_templates(conn) if row.get("template_type", "distribution") == "distribution"]


def list_contract_templates(conn: Any) -> list[dict]:
    require_distribution_scope(conn)
    return [_record(row) for row in conn.execute("SELECT * FROM master_distribution_contracts ORDER BY number").fetchall()]


def artist_contract_numbers(conn: Any) -> dict[str, int]:
    """Number identity only; the existing artist record remains the sole terms source."""
    return {row["artist_key"]: row["number"] for row in list_contract_templates(conn)
            if row.get("template_type") == "artist_beneficiaries"}


def with_artist_contract_numbers(conn: Any, artists: list[dict]) -> list[dict]:
    numbers = artist_contract_numbers(conn)
    return [{**row, "number": numbers.get(row["artist_key"])} for row in artists]


def number_artist_contract(conn: Any, artist: dict, *, actor: str) -> int:
    require_distribution_scope(conn)
    conn.execute("SELECT singleton FROM master_distribution_contract_counter WHERE singleton = 1 FOR UPDATE").fetchone()
    existing = artist_contract_numbers(conn).get(artist["artist_key"])
    if existing is not None:
        return existing
    terms = {"template_type": "artist_beneficiaries", "artist_key": artist["artist_key"],
             "label": artist["artist_name"], "sublabel": "Beneficiarios"}
    return _save_template(conn, terms, number=None, expected_version=0, actor=actor)["number"]


def save_distribution_contract(conn: Any, contract: dict, *, number: int | None, expected_version: int, actor: str) -> dict:
    return _save_template(conn, validate_terms(contract), number=number, expected_version=expected_version, actor=actor)


def save_artist_template(conn: Any, contract: dict, *, number: int | None, expected_version: int, actor: str) -> dict:
    from app.master_contracts import validate_split

    require_distribution_scope(conn)
    artist = re.sub(r"\s+", " ", str(contract.get("artist_name") or "")).strip()
    name = re.sub(r"\s+", " ", str(contract.get("name") or "")).strip()
    if not artist or not name or max(len(artist), len(name)) > 200:
        raise ValueError("Completá el artista y el nombre del contrato; admiten hasta 200 caracteres.")
    agreement = deepcopy(contract.get("agreement") or {})
    if agreement.get("commercialization") != "master" or agreement.get("allocation_model") != "pools":
        raise ValueError("El modelo del artista debe usar Master y bolsas.")
    for field in ("contract_number", "contract_version", "distribution_contract_number", "distribution_contract_version"):
        agreement.pop(field, None)
    conditions = validate_conditions(contract)
    agreement["source_accounts"] = conditions.get("source_accounts")
    # Models contain terms; economic dates remain on each song's agreement.
    agreement.update(effective_from=None, effective_until=None)
    agreement.pop("effective_from_history", None)
    allocation = agreement.get("allocation") or {}
    if artist_key(allocation.get("principal") or "") != artist_key(artist):
        raise ValueError("El principal del modelo debe ser el artista del contrato.")
    validation = deepcopy(agreement)
    validation["effective_from"] = validation.get("effective_from") or "2000-01-01"
    validate_split({"principal": artist, "agreement_confirmed": True, "agreements": [validation]}, True, False)
    validate_distribution_references(conn, {"agreements": [agreement]})
    terms = {"template_type": "artist", "label": artist, "sublabel": name, "artist_name": artist,
             "agreement": agreement, "is_default": bool(contract.get("is_default")),
             "notes": str(contract.get("notes") or "").strip(), **conditions}
    if len(terms["notes"]) > 3000:
        raise ValueError("Las notas no pueden superar 3000 caracteres.")
    return _save_template(conn, terms, number=number, expected_version=expected_version, actor=actor)


def _save_template(conn: Any, terms: dict, *, number: int | None, expected_version: int, actor: str) -> dict:
    require_distribution_scope(conn)
    if number is None and expected_version != 0:
        raise ValueError("Un contrato nuevo debe comenzar en versión cero.")
    # Serialize number allocation, label uniqueness, and edits in one transaction.
    conn.execute("SELECT singleton FROM master_distribution_contract_counter WHERE singleton = 1 FOR UPDATE").fetchone()
    if terms.get("template_type") == "artist" and terms.get("is_default"):
        for existing in list_contract_templates(conn):
            if (existing["number"] != number and existing.get("template_type") == "artist"
                    and existing.get("is_default") and artist_key(existing["artist_name"]) == artist_key(terms["artist_name"])
                    and scopes_overlap(existing, terms)
                    and (existing.get("catalog_from") or "0001-01-01") <= (terms.get("catalog_until") or "9999-12-31")
                    and (terms.get("catalog_from") or "0001-01-01") <= (existing.get("catalog_until") or "9999-12-31")):
                raise ValueError(f"Ya hay un contrato habitual para ese artista y alcance: {existing['number']}.")
    if number is not None:
        current = next((row for row in list_contract_templates(conn) if row["number"] == number), None)
        if current and current.get("template_type", "distribution") != terms.get("template_type", "distribution"):
            raise ValueError("El tipo de un contrato numerado es permanente. Creá otro contrato para ese modelo.")
    duplicate = conn.execute(db_sql(conn, """SELECT number FROM master_distribution_contracts
        WHERE label_key = ? AND sublabel_key = ? AND number <> ?"""),
        (artist_key(terms["label"]), artist_key(terms["sublabel"]), number or 0)).fetchone()
    if duplicate:
        raise ValueError(f"El nombre y la variante ya pertenecen al contrato nro. {duplicate['number']}. Usá una variante diferente.")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    version = expected_version + 1
    payload = json.dumps(terms, ensure_ascii=False, sort_keys=True)
    if number is None:
        row = conn.execute("""UPDATE master_distribution_contract_counter SET last_number = last_number + 1
            WHERE singleton = 1 RETURNING last_number""").fetchone()
        if row is None:
            raise ValueError("Falta instalar la numeración de contratos de distribución.")
        number = int(row["last_number"])
        conn.execute(db_sql(conn, """INSERT INTO master_distribution_contracts
            (number, label_key, sublabel_key, payload_json, version, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)"""),
            (number, artist_key(terms["label"]), artist_key(terms["sublabel"]), payload, version, actor, now))
    else:
        cursor = conn.execute(db_sql(conn, """UPDATE master_distribution_contracts SET label_key = ?, sublabel_key = ?,
            payload_json = ?, version = ?, updated_by = ?, updated_at = ? WHERE number = ? AND version = ?"""),
            (artist_key(terms["label"]), artist_key(terms["sublabel"]), payload, version, actor, now, number, expected_version))
        if cursor.rowcount != 1:
            raise ValueError("El contrato cambió desde que lo abriste. Actualizalo antes de guardar.")
    conn.execute(db_sql(conn, """INSERT INTO master_distribution_contract_history
        (number, version, payload_json, updated_by, updated_at) VALUES (?, ?, ?, ?, ?)"""),
        (number, version, payload, actor, now))
    return {"number": number, **terms, "version": version, "updated_by": actor, "updated_at": now}


def _template_version(conn: Any, number: int, version: int) -> dict:
    require_distribution_scope(conn)
    if number is None or version is None:
        raise ValueError("La referencia al contrato aplicado debe tener número y versión completos.")
    identity = conn.execute(db_sql(conn, "SELECT payload_json FROM master_distribution_contracts WHERE number = ?"), (number,)).fetchone()
    identity = json.loads(identity["payload_json"]) if identity else {}
    if identity.get("template_type") == "artist_beneficiaries":
        row = conn.execute(db_sql(conn, "SELECT payload_json FROM master_artist_contract_history WHERE artist_key = ? AND version = ?"),
                           (identity["artist_key"], version)).fetchone()
        if row is None:
            raise ValueError("El contrato aplicado o su versión no existe. Volvé a seleccionarlo.")
        return {**json.loads(row["payload_json"]), "template_type": "artist_beneficiaries"}
    row = conn.execute(db_sql(conn, "SELECT number, payload_json FROM master_distribution_contract_history WHERE number = ? AND version = ?"),
                       (number, version)).fetchone()
    if row is None:
        raise ValueError("El contrato aplicado o su versión no existe. Volvé a seleccionarlo.")
    return json.loads(row["payload_json"])


def artist_template_beneficiaries(template: dict) -> list[dict]:
    from app.master_contracts import validate_split, validate_contract_beneficiaries
    if template.get("template_type") == "artist_beneficiaries":
        from app.master_contracts import contract_beneficiaries
        result = deepcopy(contract_beneficiaries(template))
        validate_contract_beneficiaries(result)
        return result
    from app.royalty_reports.contractual import allocation_rows
    agreement = deepcopy(template.get("agreement") or {})
    agreement["effective_from"] = "2000-01-01"  # Validation only; no economic dates are invented or saved.
    validate_split({"agreements": [agreement], "agreement_confirmed": True}, True, False)
    grouped = {}
    for row in allocation_rows(agreement, agreement.get("allocation") or {}):
        key = artist_key(row["artist"])
        item = grouped.setdefault(key, {"name": row["artist"], "percent": 0.0})
        item["percent"] += row["percent"]
    result = list(grouped.values())
    validate_contract_beneficiaries(result, minimum=1, maximum=23)
    return result


def validate_distribution_references(conn: Any, split: dict) -> None:
    from app.master_contracts import validate_contract_beneficiaries
    for agreement in split.get("agreements") or []:
        for number_key, version_key in (("contract_number", "contract_version"), ("distribution_contract_number", "distribution_contract_version")):
            if (agreement.get(number_key) is None) != (agreement.get(version_key) is None):
                raise ValueError("La referencia al contrato aplicado debe tener número y versión completos.")
        number, version = contract_number(agreement), contract_version(agreement)
        if number is not None:
            template = _template_version(conn, number, version)
            kind = template.get("template_type", "distribution")
            if agreement.get("commercialization") != ("master" if kind == "artist" else "distribution"):
                raise ValueError("El tipo del acuerdo debe coincidir con el contrato aplicado.")
            if agreement.get("distribution_contract_number") and (kind != "distribution" or
                    agreement.get("contract_number") not in (None, agreement["distribution_contract_number"]) or
                    agreement.get("contract_version") not in (None, agreement.get("distribution_contract_version"))):
                raise ValueError("Las referencias al contrato aplicado son inconsistentes.")
        for row in participation_contracts(agreement, split):
            rule = row["rule"]
            template = _template_version(conn, rule["contract_number"], rule.get("contract_version"))
            if (template.get("template_type") not in {"artist", "artist_beneficiaries"} or rule.get("treatment") != "artist_contract"
                    or agreement.get("allocation_model") != "pools"):
                raise ValueError("La participación debe aplicar un contrato de artista dentro del reparto con bolsas.")
            if (artist_key(row.get("artist") or "") != artist_key(template["artist_name"])
                    or artist_key(rule.get("contract_artist") or "") != artist_key(template["artist_name"])):
                raise ValueError("El contrato aplicado a la participación corresponde a otro artista.")
            if rule["contract_number"] == number:
                raise ValueError("El contrato del tema ya define el master y las participaciones; no se aplica nuevamente a su propia bolsa.")
            if not contains_scope(template, agreement):
                raise ValueError("Los ingresos del acuerdo deben estar comprendidos en las cuentas del contrato del participante.")
            beneficiaries = rule.get("beneficiaries") or []
            validate_contract_beneficiaries(beneficiaries, minimum=1, maximum=23)
            expected = {artist_key(item["name"]): item["percent"] for item in artist_template_beneficiaries(template)}
            actual = {artist_key(item["name"]): item["percent"] for item in beneficiaries}
            if (actual.keys() != expected.keys()
                    or any(not math.isclose(actual[key], value, abs_tol=.000001, rel_tol=0) for key, value in expected.items())):
                raise ValueError("Los beneficiarios no coinciden con la versión del contrato aplicada. Volvé a seleccionarlo.")

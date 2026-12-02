"""Proposed edits to approved contracts. Reports only read the approved split.

This store is Postgres-only and uses the caller's transaction. It never writes
master_contract_splits or association decisions; approval uses the existing API.
"""
from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

from app.master_contracts import read_split, validate_split
from app.operational_db import db_sql, is_postgres_connection
from app.royalty_scope import is_wml


def ensure_schema(conn: Any) -> None:
    if not is_postgres_connection(conn) or is_wml():
        raise ValueError("Los cambios en preparación usan Cloud SQL Postgres del catálogo habitual.")
    conn.execute("""CREATE TABLE IF NOT EXISTS master_contract_change_drafts (
        isrc TEXT PRIMARY KEY, base_version INTEGER NOT NULL,
        payload_json TEXT NOT NULL, version INTEGER NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('pending', 'applied', 'discarded')),
        updated_by TEXT NOT NULL, updated_at TEXT NOT NULL
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS master_contract_change_history (
        isrc TEXT NOT NULL, version INTEGER NOT NULL, base_version INTEGER NOT NULL,
        payload_json TEXT NOT NULL, status TEXT NOT NULL,
        updated_by TEXT NOT NULL, updated_at TEXT NOT NULL,
        PRIMARY KEY (isrc, version)
    )""")


def read_change(conn: Any, isrc: str) -> dict | None:
    ensure_schema(conn)
    row = conn.execute(db_sql(conn, "SELECT * FROM master_contract_change_drafts WHERE isrc = ?"), (isrc,)).fetchone()
    if not row:
        return None
    return {"isrc": row["isrc"], "base_version": row["base_version"],
            "split": json.loads(row["payload_json"]), "version": row["version"],
            "status": row["status"], "updated_by": row["updated_by"], "updated_at": row["updated_at"]}


def lock_change(conn: Any, isrc: str) -> None:
    ensure_schema(conn)
    # Covers the first insert too; a missing row cannot be locked FOR UPDATE.
    conn.execute(db_sql(conn, "SELECT pg_advisory_xact_lock(20261202, hashtext(?))"), (isrc,)).fetchone()


def check_change(conn: Any, isrc: str, *, base_version: int, expected_version: int) -> dict:
    lock_change(conn, isrc)
    current = read_change(conn, isrc)
    if not current or current["status"] != "pending" or current["version"] != expected_version:
        raise ValueError("El cambio en preparación cambió desde que lo abriste. Actualizá la ficha.")
    if current["base_version"] != base_version:
        raise ValueError("La ficha aprobada cambió desde que se preparó este cambio. Revisalo antes de aplicarlo.")
    return current


def _write(conn: Any, isrc: str, split: dict, base_version: int, version: int, status: str, actor: str) -> dict:
    payload = json.dumps(split, ensure_ascii=False, sort_keys=True)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    values = (isrc, base_version, payload, version, status, actor, now)
    conn.execute(db_sql(conn, """INSERT INTO master_contract_change_drafts
        (isrc, base_version, payload_json, version, status, updated_by, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (isrc) DO UPDATE SET
        base_version=EXCLUDED.base_version, payload_json=EXCLUDED.payload_json,
        version=EXCLUDED.version, status=EXCLUDED.status,
        updated_by=EXCLUDED.updated_by, updated_at=EXCLUDED.updated_at"""), values)
    conn.execute(db_sql(conn, """INSERT INTO master_contract_change_history
        (isrc, base_version, payload_json, version, status, updated_by, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)"""), values)
    return {"isrc": isrc, "base_version": base_version, "split": deepcopy(split), "version": version,
            "status": status, "updated_by": actor, "updated_at": now}


def save_change(conn: Any, isrc: str, split: dict, *, base_version: int, expected_version: int, actor: str) -> dict:
    lock_change(conn, isrc)
    # Lock the approved row as well so a concurrent legacy edit cannot change it
    # between checking the base version and persisting the proposal.
    conn.execute(db_sql(conn, "SELECT isrc FROM master_contract_splits WHERE isrc = ? FOR UPDATE"), (isrc,)).fetchone()
    approved = read_split(conn, isrc)
    if not approved or not approved["closed"]:
        raise ValueError("Preparar un cambio requiere una ficha cerrada. Usá el guardado habitual para las abiertas.")
    if approved["version"] != base_version:
        raise ValueError("La ficha aprobada cambió desde que la abriste. Actualizala antes de guardar.")
    current = read_change(conn, isrc)
    if (current or {}).get("version", 0) != expected_version:
        raise ValueError("El cambio en preparación cambió desde que lo abriste. Actualizá la ficha.")
    if current and current["status"] == "pending" and current["base_version"] != base_version:
        raise ValueError("La ficha aprobada cambió desde que se preparó este cambio. Descartalo y revisá la versión vigente.")
    proposed = deepcopy(split)
    # A proposal may be incomplete, but must never persist an ambiguous scope or
    # an impossible allocation. Approval applies the stronger closed validation.
    from app.distribution_contracts import validate_distribution_references
    validate_distribution_references(conn, proposed)
    validate_split(proposed, False, False)
    return _write(conn, isrc, proposed, base_version, expected_version + 1, "pending", actor)


def finish_change(conn: Any, isrc: str, *, expected_version: int, actor: str, status: str,
                  base_version: int | None = None, split: dict | None = None) -> dict:
    lock_change(conn, isrc)
    current = read_change(conn, isrc)
    if not current or current["status"] != "pending" or current["version"] != expected_version:
        raise ValueError("El cambio en preparación cambió desde que lo abriste. Actualizá la ficha.")
    if status not in {"applied", "discarded"}:
        raise ValueError("Estado de cambio inválido.")
    return _write(conn, isrc, current["split"] if split is None else split,
                  current["base_version"] if base_version is None else base_version,
                  expected_version + 1, status, actor)

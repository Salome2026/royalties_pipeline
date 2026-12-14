"""Explicit, versioned updates of linked agreements in the template's transaction."""
import hashlib
import json
from copy import deepcopy
from datetime import date, timedelta

from app.contract_scope import (agreement_start, contract_number, contract_numbers, contract_version,
                                participation_contracts, contains_scope)
from app.distribution_contracts import (_template_version, artist_template_beneficiaries,
                                        validate_distribution_references)
from app.master_contracts import artist_key, _period_end, save_split, validate_split


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def _artist_terms(agreement):
    allocation = agreement["allocation"]
    return (agreement.get("master_pool_percent"), agreement.get("owner_split_mode", "percent"),
            agreement.get("owners"), artist_key(allocation["principal"]), allocation.get("principal_percent"),
            allocation.get("principal_rule"), allocation.get("apply_guest_contracts"),
            [p for p in allocation.get("participants", []) if p.get("percent") != 0 or
             (p.get("rule") or {}).get("treatment", "direct") != "direct"])


def _replace(a, old, new):
    al = a.get("allocation")
    _check(a.get("allocation_model") == "pools" and al, "Reparto sin bolsas propias.")
    if new.get("template_type") == "artist":
        _check(_artist_terms(a) == _artist_terms(old["agreement"]), "Reparto de artista personalizado.")
        target = new["agreement"]
        _check(artist_key(al["principal"]) == artist_key(new["artist_name"]), "Cambió el artista principal.")
        updated = deepcopy(target["allocation"])
        names = {artist_key(p["artist"]) for p in updated["participants"]}
        for p in al["participants"]:
            if p.get("percent") == 0 and artist_key(p["artist"]) not in names:
                updated["participants"].append(p)
        _check(len(updated["participants"]) <= 10, "Más de diez participantes.")
        updated["catalog_participant_exclusions"] = al.get("catalog_participant_exclusions")
        for key in ("owners", "owner_split_mode", "master_pool_percent", "contract_kind", "company_name"):
            if key in target:
                a[key] = deepcopy(target[key])
        a["allocation"] = updated
    else:
        fields = ("master_pool_percent", "company_name", "distribution_recipients")
        _check(all(a.get(k) == old.get(k) for k in fields), "Comercialización personalizada.")
        _check(all(p.get("percent") == 0 for p in al.get("participants", [])) and
               (al.get("principal_rule") or {}).get("treatment", "direct") == "direct" and
               al.get("principal_percent") is not None and
               abs(al["principal_percent"] + old["master_pool_percent"] - 100) < 1e-6, "Participaciones personalizadas.")
        for key in fields:
            a[key] = deepcopy(new.get(key))
        if a.get("distribution_recipients") is None:
            a.pop("distribution_recipients", None)
        al["principal_percent"] = 100 - new["master_pool_percent"]
        if al.get("indyana_percent") == old["master_pool_percent"]:
            al["indyana_percent"] = new["master_pool_percent"]
    for field in ("contract_version", "distribution_contract_version"):
        if a.get(field) is not None:
            a[field] = new["version"]


def revise(split, new, previous, start=None):
    result = deepcopy(split)
    agreements = []
    number = new["number"]
    changed = False
    for a in result["agreements"]:
        if number not in contract_numbers(a, result) or (
                start and a.get("effective_until") and _period_end(a["effective_until"]) < start):
            agreements.append(a)
            continue
        since = agreement_start(a)
        _check(since, "Vigencia pendiente.")
        _check(contains_scope(new, a), "El nuevo alcance no cubre las cuentas de la ficha.")
        if start and since < start:
            agreements.append({**deepcopy(a), "effective_until": (start - timedelta(days=1)).isoformat()})
            a.update(id="period-" + hashlib.sha256(f"{a['id']}:{start}".encode()).hexdigest()[:24],
                     effective_from_history=False, effective_from=start.isoformat())
        if contract_number(a) == number:
            _replace(a, previous(contract_version(a)), new)
        else:
            _check(a.get("allocation"), "Participación sin reparto propio.")
            for row in participation_contracts(a):
                rule = row["rule"]
                if rule["contract_number"] == number:
                    rule.update(contract_version=new["version"], contract_artist=new["artist_name"],
                                beneficiaries=artist_template_beneficiaries(new))
        changed = True
        agreements.append(a)
    if not changed:
        return None
    _check(len(agreements) <= 20, "La actualización supera las 20 vigencias permitidas.")
    result["agreements"] = agreements
    if len(agreements) == 1 and contract_number(agreements[0]) == number:
        before = split["agreements"][0]["allocation"]
        for key, value in agreements[0]["allocation"].items():
            if key in result and result[key] == before.get(key):
                result[key] = deepcopy(value)
    return result

def propagate(conn, new, actor, month, token):
    from app.master_contract_changes import ensure_schema
    from app.master_contract_review import ensure_schema as ensure_reviews

    ensure_schema(conn)
    ensure_reviews(conn)
    start = date.fromisoformat(month + "-01") if month else None
    number = new["number"]
    history = {}

    def previous(version):
        if version not in history:
            history[version] = _template_version(conn, number, version)
        return history[version]

    updates, details = [], []
    candidates = conn.execute("""SELECT isrc, payload_json, version, is_closed
        FROM master_contract_splits WHERE payload_json::text LIKE %s ORDER BY isrc""",
        (f"%{number}%",)).fetchall()
    for row in candidates:
        split = json.loads(row["payload_json"])
        if not any(number in contract_numbers(a, split) for a in split.get("agreements") or []):
            continue
        code = row["isrc"]
        item = dict(isrc=code, version=row["version"], closed=bool(row["is_closed"]),
                    title=split.get("video_title") or split.get("principal") or "")
        details.append(item)
        if token:
            conn.execute("SELECT pg_advisory_xact_lock(20261202, hashtext(%s))", (code,)).fetchone()
        status = conn.execute("""SELECT EXISTS (SELECT 1 FROM master_contract_change_drafts
            WHERE isrc=%s AND status='pending') AS draft, EXISTS (SELECT 1 FROM
            master_contract_association_reviews WHERE isrc=%s AND pending_json <> '[]'::jsonb) AS pending""",
            (code, code)).fetchone()
        try:
            _check(not status["draft"], "Cambio en preparación.")
            _check(not status["pending"], "Asociaciones pendientes.")
            updated = revise(split, new, previous, start)
            _check(updated, "Vigencia anterior al corte.")
            validate_split(updated, item["closed"], False)
            validate_distribution_references(conn, updated)
        except ValueError as exc:
            item["reason"] = str(exc)
            continue
        updates.append((item, updated))

    signature = [{k:v for k,v in new.items() if k not in ("updated_by","updated_at")}, actor, month, details, updates]
    digest = hashlib.sha256(json.dumps(signature, sort_keys=True).encode()).hexdigest()
    summary = dict(token=digest, items=details, count=len(updates), skipped=len(details)-len(updates))
    if not token:
        return summary
    _check(digest == token, "La vista previa cambió desde la revisión. Volvé a revisar.")
    _check(updates, "Sin fichas compatibles. Elegí guardar solo el contrato.")
    for item, updated in updates:
        save_split(conn, item["isrc"], updated, actor=actor, closed=item["closed"],
                   expected_version=item["version"], future_reports_selected=False)
    return summary

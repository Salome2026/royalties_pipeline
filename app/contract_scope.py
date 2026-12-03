"""Source and account conditions shared by contract validation and consumers."""
from __future__ import annotations

import re


def source_accounts(agreement: dict) -> list[dict] | None:
    values = agreement.get("source_accounts")
    if values is None:
        return None
    if not isinstance(values, list) or not 1 <= len(values) <= 200:
        raise ValueError("Seleccioná entre una y doscientas distribuidoras/cuentas, o alcance general.")
    result = []
    seen = set()
    for value in values:
        if not isinstance(value, dict):
            raise ValueError("El alcance debe indicar distribuidora y cuenta.")
        pair = tuple(str(value.get(field) or "").strip().lower() for field in ("source", "account"))
        if any(not re.fullmatch(r"[a-z0-9_-]{1,100}", field) for field in pair):
            raise ValueError("Completá la distribuidora y la cuenta del contrato.")
        if pair in seen:
            raise ValueError("Hay distribuidoras/cuentas repetidas en el contrato.")
        seen.add(pair)
        result.append(dict(zip(("source", "account"), pair)))
    return result


def scopes_overlap(left: dict, right: dict) -> bool:
    left_pairs, right_pairs = source_accounts(left), source_accounts(right)
    if left_pairs is None or right_pairs is None:
        return True
    return bool({tuple(row.values()) for row in left_pairs} & {tuple(row.values()) for row in right_pairs})


def matches_source(agreement: dict, source: str | None, account: str | None) -> bool:
    pairs = source_accounts(agreement)
    return pairs is None or {"source": source, "account": account} in pairs


def matches_income(agreement: dict, row: dict, as_of: str) -> bool:
    from app.master_contracts import _period_start, _period_end

    month = row.get("statement_month") or row.get("statement_period")
    if not month:
        return False
    day = _period_start(str(month))
    start = agreement_start(agreement)
    if start is None:
        return False
    end = _period_end(agreement["effective_until"]) if agreement.get("effective_until") else _period_start(as_of)
    return start <= day <= end and matches_source(agreement, row.get("source"), row.get("account"))


def agreement_start(agreement: dict):
    """An explicit history scope has no lower bound; an incomplete date is still pending."""
    from datetime import date
    from app.master_contracts import _period_start

    history = agreement.get("effective_from_history", False)
    if not isinstance(history, bool) or (history and agreement.get("effective_from")):
        raise ValueError("Elegí desde el comienzo del historial o desde una fecha, no ambos.")
    if history:
        return date.min
    return _period_start(str(agreement["effective_from"])) if agreement.get("effective_from") else None


def contract_number(agreement: dict) -> int | None:
    return agreement.get("contract_number") or agreement.get("distribution_contract_number")


def contract_version(agreement: dict) -> int | None:
    return agreement.get("contract_version") or agreement.get("distribution_contract_version")


def contains_scope(container: dict, child: dict) -> bool:
    allowed, selected = source_accounts(container), source_accounts(child)
    return allowed is None or (selected is not None and all(pair in allowed for pair in selected))


def participation_contracts(agreement: dict, fallback: dict | None = None):
    allocation = agreement.get("allocation") or fallback or {}
    for row in [{"artist": allocation.get("principal"), "rule": allocation.get("principal_rule")},
                *(allocation.get("participants") or [])]:
        if (row.get("rule") or {}).get("contract_number") is not None:
            yield row


def contract_numbers(agreement: dict, fallback: dict | None = None) -> set[int]:
    values = {row["rule"]["contract_number"] for row in participation_contracts(agreement, fallback)}
    if contract_number(agreement) is not None:
        values.add(contract_number(agreement))
    return values

from __future__ import annotations

import json
from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timezone
from io import BytesIO
from zoneinfo import ZoneInfo

import polars as pl

from app.master_contracts import artist_key, parse_artists
from app.royalty_reports.manifests import require_manifest_object


def published_catalog_frame(client, manifest: dict) -> pl.DataFrame:
    entry = require_manifest_object(manifest, "catalog_master.parquet")
    payload = client.bucket(manifest["bucket"]).blob(entry["object"], generation=int(entry["generation"])).download_as_bytes()
    return pl.read_parquet(BytesIO(payload))


def contract_catalog_rows(frame: pl.DataFrame) -> list[dict]:
    from scripts.lib.catalog_artist_dictionary import display_credit
    frame = frame.filter(pl.col("asset_isrc").str.contains(r"^[A-Z]{2}[A-Z0-9]{3}[0-9]{7}$"))
    frame = frame.sort(["amount_usd", "asset_isrc"], descending=[True, False]).unique(subset=["asset_isrc"], keep="first", maintain_order=True)
    return [{"isrc": row["asset_isrc"], "title": row.get("track_title") or "Sin título",
             "artists_informed": display_credit(row.get("artist_statement") or ""), "artist_variants": row.get("artist_variants") or ""} for row in frame.to_dicts()]


def published_contract_catalog(client, manifest: dict) -> list[dict]:
    return contract_catalog_rows(published_catalog_frame(client, manifest))


def freeze_contract_associations(snapshot: dict, frame: pl.DataFrame, contracts: list[dict], release_id: str,
                                *, input_manifest: dict, ranking_guard: frozenset[str] | None = None,
                                unassigned_income=None, release_metadata=None) -> dict:
    from app.master_contract_income import associated_income_isrc, income_association_index, published_unassigned_income
    from app.master_contract_metadata import contract_evidence, with_external_titles
    from app.contract_text_reference import context
    from scripts.lib.catalog_report_filter import catalog_alias_lookup
    from app.royalty_reports.contract_identity import unsafe_ranking_slot_keys

    if not release_id:
        raise ValueError("Falta la version publicada para validar los codigos asociados.")
    if input_manifest.get("release_id") != release_id:
        raise ValueError("El detalle de identidades y el catalogo deben tener la misma version.")
    if unassigned_income is None:
        require_manifest_object(input_manifest, "standardized_raw_all_sources.parquet")
        unassigned_income = published_unassigned_income(release_id)
    elif ranking_guard is None:
        raise ValueError("Falta la validación de identidades de la publicación.")
    rows, evidence = unassigned_income
    aliases = {row["alias_catalog_key"]: row["catalog_key"]
               for row in catalog_alias_lookup(catalog=frame).to_dicts()}
    choices = {row["isrc"]: row["split"].get("code_association_overrides") or [] for row in contracts}
    claims = {choice["key"]: root for root, values in choices.items() for choice in values if choice.get("included")}
    catalog_rows = frame.to_dicts()
    metadata_entry = input_manifest.get("objects", {}).get("catalog_release_metadata.parquet")
    if release_metadata is None and metadata_entry:
        from google.cloud import storage
        metadata_bytes = storage.Client().bucket(input_manifest["bucket"]).blob(
            metadata_entry["object"], generation=int(metadata_entry["generation"])).download_as_bytes()
        release_metadata = pl.read_parquet(BytesIO(metadata_bytes))
    if release_metadata is not None:
        catalog_rows = with_external_titles(catalog_rows, release_metadata.to_dicts())
    index = income_association_index(contract_evidence(catalog_rows, evidence, aliases, choices, claims), aliases, choices, claims)
    codes: dict[str, set[tuple[str, str]]] = {}
    for row in evidence:
        if row["kind"] in {"VIDEO", "TRACK"}:
            key = json.dumps([row["code"].lower(), row["source"], row["account"]], separators=(",", ":"))
            codes.setdefault(key, set()).add((row["kind"], row["code"]))
            if " " in row["code"]:
                unsafe = json.dumps([row["code"].lower().partition(" ")[0], row["source"], row["account"]], separators=(",", ":"))
                codes.setdefault(unsafe, set()).update({("unsafe", ""), (row["kind"], row["code"])})
    search_codes = {key: list(next(iter(values))) if len(values) == 1 else None for key, values in codes.items()}
    roots: dict[str, set] = defaultdict(set)
    totals: dict[str, dict] = {}
    for row in rows:
        if not row.get("source") or not row.get("account"):
            continue
        slot = row.get("video_id") or row.get("track_id")
        code = slot or row.get("product_upc")
        reference = context(row)
        if (not code and not reference) or not row.get("statement_period"):
            continue
        values = [row["source"], row["account"], row.get("source_sheet") or "", row["statement_period"]]
        values += (["TEXT", reference["title"], reference["artist"], reference["channel_id"]] if reference else
                   ["ID" if slot else "UPC", code.lower() if slot else code])
        key = json.dumps(values, separators=(",", ":"))
        roots[key].add(associated_income_isrc(row, index))
        total = totals.setdefault(key, {"amount_usd": 0.0, "raw_rows": 0})
        total["amount_usd"] += float(row.get("amount_usd") or 0)
        total["raw_rows"] += int(row.get("raw_rows") or 0)
    selected = {row["isrc"] for row in snapshot["catalog"]}
    owners = {key: {"isrc": next(iter(values)), **totals[key]} for key, values in roots.items()
              if len(values) == 1 and next(iter(values)) in selected}
    if owners:
        include_upc = any(json.loads(key)[4] == "UPC" for key in owners)
        if ranking_guard is None:
            entry = require_manifest_object(input_manifest, "standardized_raw_all_sources.parquet")
            ranking_guard = unsafe_ranking_slot_keys(input_manifest["bucket"], entry["object"], int(entry["generation"]), include_upc=include_upc)
        unsafe = ranking_guard
        owners = {key: value for key, value in owners.items() if key not in unsafe}
    return {**snapshot, "schema_version": 3,
            "associations": {"release_id": release_id, "ranking_layout": "artist-title-isrc-upc-id-v1",
                             "search_codes": search_codes, "ranking_owners": owners, **index}}


def stored_contracts(conn) -> list[dict]:
    rows = conn.execute("SELECT isrc, payload_json, is_closed, version, updated_at FROM master_contract_splits ORDER BY isrc").fetchall()
    return [{"isrc": row["isrc"], "split": json.loads(row["payload_json"]), "is_closed": bool(row["is_closed"]),
             "version": int(row["version"]), "updated_at": str(row["updated_at"])} for row in rows]


def contract_artist_names(contracts: list[dict], catalog: list[dict]) -> list[str]:
    names: dict[str, str] = {}
    for row in catalog:
        for name in parse_artists(row["artists_informed"], "catalog"):
            names.setdefault(artist_key(name), name)
    for row in contracts:
        split = row["split"]
        for allocation in [split, *[(a.get("allocation") or split) for a in split.get("agreements") or []]]:
            for name in [allocation.get("principal"), *[p.get("artist") for p in allocation.get("participants") or []]]:
                if name:
                    names[artist_key(name)] = name
    return sorted([name for key, name in names.items() if key], key=artist_key)


def confirmed_participant_exclusions(artists: list[str], contracts: list[dict]) -> dict[str, list[str]]:
    """Keep explicit membership decisions, independently of percentages or closure.

    A conflicting allocation or a named beneficiary prevents a global exclusion.
    Missing membership data is not evidence that an artist does not participate.
    """
    from app.master_contract_participants import EXCLUSIONS, allocations, names

    selected = {artist_key(name): name for name in artists}
    result = {}
    for saved in contracts:
        split = saved.get("split") or {}
        decisions = []
        represented = set()
        for _, allocation in allocations(split):
            represented.update(artist_key(name) for name in names(allocation))
            for item in [{"rule": allocation.get("principal_rule")}, *(allocation.get("participants") or [])]:
                rule = item.get("rule") or {}
                represented.update(artist_key(part["name"]) for part in rule.get("beneficiaries") or [] if part.get("name"))
                if rule.get("retained_recipient"):
                    represented.add(artist_key(rule["retained_recipient"]))
            decisions.append({artist_key(name) for name in allocation.get(EXCLUSIONS) or []})
        represented.update(artist_key(owner["name"]) for agreement in split.get("agreements") or []
                           for owner in agreement.get("owners") or [] if owner.get("name"))
        excluded = set.intersection(*decisions) - represented if decisions else set()
        values = [name for key, name in selected.items() if key in excluded]
        if values:
            result[saved["isrc"]] = values
    return result


def catalog_with_contract_videos(catalog: list[dict], contracts: list[dict]) -> list[dict]:
    """Keep native tracks and add only explicitly created contractual video files."""
    from app.contract_video import is_video_root
    catalog = list(catalog)
    for record in contracts:
        if is_video_root(record["isrc"]):
            split = record["split"]
            catalog.append({"isrc": record["isrc"], "title": split.get("video_title") or record["isrc"],
                            "artists_informed": split.get("principal") or "", "artist_variants": ""})
    return catalog


def freeze_contract_snapshot(artists: list[str], catalog: list[dict], contracts: list[dict]) -> dict:
    catalog = catalog_with_contract_videos(catalog, contracts)
    known = {artist_key(name): name for name in contract_artist_names(contracts, catalog)}
    if any(artist_key(name) not in known for name in artists):
        raise ValueError("Elegí artistas o proyectos del catálogo.")
    selected = list(dict.fromkeys(known[artist_key(name)] for name in artists))
    keys = {artist_key(name) for name in selected}
    exclusions = confirmed_participant_exclusions(selected, contracts)
    by_isrc = {row["isrc"]: row for row in contracts}
    result = []
    for row in catalog:
        names = {artist_key(name) for name in parse_artists(row["artists_informed"], "catalog")}
        saved = by_isrc.get(row["isrc"], {}).get("split") or {}
        for allocation in [saved, *[(a.get("allocation") or saved) for a in saved.get("agreements") or []]]:
            names.update(artist_key(name) for name in [allocation.get("principal") or "", *[p.get("artist") or "" for p in allocation.get("participants") or []]])
        excluded = {artist_key(name) for name in exclusions.get(row["isrc"], [])}
        if (names & keys) - excluded:
            result.append(row)
    if not result:
        raise ValueError("Los artistas seleccionados no tienen ISRC en el catálogo.")
    isrcs = {row["isrc"] for row in result}
    return {"schema_version": 1, "template_version": "contractual-v1", "captured_at": datetime.now(timezone.utc).isoformat(),
            "as_of": datetime.now(ZoneInfo("America/New_York")).date().isoformat(), "artists": selected,
            "catalog": deepcopy(result), "contracts": deepcopy([row for row in contracts if row["isrc"] in isrcs]),
            "participant_exclusions": exclusions}

"""Read-only artist-model proposals for the existing per-song Contracts editor."""
from copy import deepcopy
from datetime import date

from app.master_contracts import artist_key


def propose_artist_model(split: dict, templates: list[dict], artists: list[str], *, release_date=None) -> tuple[dict, dict | None]:
    principal = artist_key(split.get("principal") or "")
    candidates = [row for row in templates if row.get("template_type") == "artist"
                  and row.get("is_default") and artist_key(row.get("artist_name") or "") == principal]
    eligible = []
    for model in candidates:
        if model.get("catalog_from") or model.get("catalog_until"):
            try:
                released = date.fromisoformat(str(release_date))
            except (ValueError, TypeError):
                continue
            if model.get("catalog_from") and released < date.fromisoformat(model["catalog_from"]):
                continue
            if model.get("catalog_until") and released > date.fromisoformat(model["catalog_until"]):
                continue
        eligible.append(model)
    if not eligible or len(eligible) > 20:
        return split, None
    from app.contract_scope import scopes_overlap
    # Different source accounts may coexist. Ambiguous overlapping models require a human choice.
    if any(scopes_overlap(left, right) for index, left in enumerate(eligible) for right in eligible[:index]):
        return split, None
    result = deepcopy(split)
    target = (result.get("agreements") or [{}])[0]
    prior = target.get("allocation") or result
    agreements = []
    for model in eligible:
        agreement = deepcopy(model["agreement"])
        allocation = agreement["allocation"]
        excluded = {artist_key(name) for name in prior.get("catalog_participant_exclusions") or []}
        represented = {artist_key(name) for name in [allocation["principal"],
                       *(row["artist"] for row in allocation.get("participants") or []),
                       *(row["name"] for row in agreement.get("owners") or [])]}
        names = [*artists, prior.get("principal"), *(row["artist"] for row in prior.get("participants") or [])]
        extra = {artist_key(name): name for name in names if name and artist_key(name) not in excluded | represented}
        if extra:
            allocation["principal_percent"] = None
            prior_rows = {artist_key(row["artist"]): row for row in prior.get("participants") or []}
            for key, name in extra.items():
                prior_row = prior_rows.get(key) or {}
                allocation.setdefault("participants", []).append({"artist": name, "percent": prior_row.get("percent"),
                    "internal_contract_indyana_percent": None,
                    "rule": deepcopy(prior_row.get("rule") or {"treatment": "direct"})})
        allocation["catalog_participant_exclusions"] = deepcopy(prior.get("catalog_participant_exclusions"))
        agreement.update(id=f"artist-{model['number']}", label=model["sublabel"],
            effective_from=target.get("effective_from"), effective_until=target.get("effective_until"),
            source_accounts=deepcopy(model.get("source_accounts")), contract_number=model["number"], contract_version=model["version"])
        if "effective_from_history" in target:
            agreement["effective_from_history"] = target["effective_from_history"]
        agreements.append(agreement)
    result.update(agreements=agreements, has_contract=True, agreement_confirmed=False)
    return result, {"numbers": [row["number"] for row in eligible],
        "message": "Propuesta del contrato habitual del artista. Revisá las vigencias, participaciones y códigos antes de guardar."}

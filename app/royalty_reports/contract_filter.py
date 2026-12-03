"""Pinned numbered-contract membership for every income report table."""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
import json

import polars as pl
from app.contract_scope import contract_number, contract_numbers, matches_source, participation_contracts


def _numbered_artist_references(agreement, fallback, numbers):
    """Resolve existing artist/version references in a frozen copy, never in saved songs."""
    from app.master_contracts import artist_key
    captured = deepcopy(agreement)
    allocation = captured.get('allocation') or {key: deepcopy(fallback.get(key)) for key in
        ('principal', 'principal_percent', 'principal_rule', 'participants', 'indyana_percent', 'apply_guest_contracts')}
    changed = False
    for rule in [allocation.get('principal_rule'), *((row.get('rule') for row in allocation.get('participants') or []))]:
        if (rule and rule.get('treatment') == 'artist_contract' and not rule.get('contract_number')
                and rule.get('contract_version') is not None and artist_key(rule.get('contract_artist') or '') in numbers):
            rule['contract_number'] = numbers[artist_key(rule['contract_artist'])]
            changed = True
    if changed:
        captured['allocation'] = allocation
    return captured

CURRENT = ContextVar('royalty_contract_filter', default=None)


def normalize_numbers(values):
    if not isinstance(values, (list, tuple)) or len(values) > 100:
        raise ValueError('Ingresá hasta 100 números de contrato.')
    if any(type(value) is not int or value < 10010 for value in values):
        raise ValueError('Ingresá solo números de contrato válidos, separados por comas.')
    return sorted(set(values))


def freeze_filter(numbers, templates, snapshot):
    numbers = normalize_numbers(numbers)
    known = {row['number']: row for row in templates}
    missing = set(numbers) - known.keys()
    if missing:
        raise ValueError('No existen los contratos: ' + ', '.join(map(str, sorted(missing))))
    artist_numbers = {row['artist_key']: row['number'] for row in templates
                      if row.get('template_type') == 'artist_beneficiaries' and row['number'] in numbers}
    agreements = []
    for row in snapshot["contracts"]:
        for agreement in row["split"].get("agreements") or []:
            if artist_numbers:
                agreement = _numbered_artist_references(agreement, row['split'], artist_numbers)
            if not set(numbers) & contract_numbers(agreement, row["split"]):
                continue
            captured = {"isrc": row["isrc"], **agreement}
            if not agreement.get("allocation") and list(participation_contracts(agreement, row["split"])):
                captured["allocation"] = {key: deepcopy(row["split"].get(key)) for key in
                    ("principal", "principal_percent", "principal_rule", "participants", "indyana_percent", "apply_guest_contracts")}
            agreements.append(captured)
    selected = sorted({row["isrc"] for row in agreements})
    if not selected:
        raise ValueError('Los contratos seleccionados no tienen temas vinculados.')
    scoped = any(a.get("source_accounts") or a.get("contract_number") or list(participation_contracts(a)) for a in agreements)
    return {'schema_version': 2 if scoped else 1, 'release_id': snapshot['release_id'],
            'numbers': numbers, 'isrcs': selected,
            'templates': deepcopy([known[n] for n in numbers]),
            'associations': deepcopy(snapshot['associations']),
            **({"agreements": deepcopy(agreements), "as_of": snapshot["as_of"]} if scoped else {})}


def require_filter(snapshot, numbers, release):
    if (not snapshot or snapshot.get('schema_version') not in {1, 2}
            or snapshot.get('numbers') != normalize_numbers(numbers)
            or snapshot.get('release_id') != release or not snapshot.get('isrcs')
            or any(not isinstance((snapshot.get('associations') or {}).get(k), dict)
                   for k in ('included', 'excluded'))):
        raise ValueError('Falta la selección de contratos de la versión publicada del reporte.')
    if snapshot.get('schema_version') == 2:
        from app.contract_scope import source_accounts, agreement_start
        from app.master_contracts import _period_start, _period_end
        agreements = snapshot.get('agreements')
        if not isinstance(agreements, list) or not agreements:
            raise ValueError('Faltan los acuerdos de la selección de contratos.')
        for agreement in agreements:
            if (not isinstance(agreement, dict) or agreement.get('isrc') not in snapshot['isrcs']
                    or not contract_numbers(agreement) & set(snapshot['numbers'])):
                raise ValueError('La selección de acuerdos está incompleta.')
            source_accounts(agreement)
            agreement_start(agreement)
            if agreement.get('effective_from'):
                _period_start(agreement['effective_from'])
            if agreement.get('effective_until'):
                _period_end(agreement['effective_until'])
    return snapshot


def includes_income(snapshot, root, row):
    if snapshot.get("schema_version") == 1:
        return root in snapshot["isrcs"]
    from app.master_contracts import _period_start, _period_end
    month = row.get('statement_month') or row.get('statement_period')
    for agreement in snapshot['agreements']:
        if agreement['isrc'] != root or not matches_source(agreement, row.get('source'), row.get('account')):
            continue
        # Selection retains incomplete/open agreements. Only allocation requires a complete contract.
        if agreement.get('effective_from') or agreement.get('effective_until'):
            if not month:
                continue
            day = _period_start(str(month))
            if agreement.get('effective_from') and day < _period_start(agreement['effective_from']):
                continue
            if agreement.get('effective_until') and day > _period_end(agreement['effective_until']):
                continue
        return True
    return False


@contextmanager
def use_filter(snapshot):
    token = CURRENT.set(snapshot)
    try:
        yield
    finally:
        CURRENT.reset(token)


def filter_income(frame):
    snapshot = CURRENT.get()
    if snapshot is None:
        return frame
    columns = set(frame.collect_schema().names())
    frame = frame.with_columns([pl.col(name).cast(pl.String, strict=False) for name in
        ('product_upc', 'video_id', 'track_id', 'source', 'account') if name in columns])
    selected = snapshot['isrcs']
    # Native ISRCs are authoritative. Never capture another song via a shared UPC.
    native = pl.col('asset_isrc').fill_null('').str.contains(r'^[A-Z]{2}[A-Z0-9]{3}[0-9]{7}$') if 'asset_isrc' in columns else pl.lit(False)
    included, excluded = [], []
    temporary = []
    if any(json.loads(key)[0] == 'TEXT' for mode in ('included', 'excluded') for key in snapshot['associations'][mode]):
        from app.contract_text_reference import with_reference_code
        frame = with_reference_code(frame)
        columns.add('_contract_text_code')
        temporary.append('_contract_text_code')
    for kind, field in [('UPC', 'product_upc'), ('VIDEO', 'video_id'), ('TRACK', 'track_id'), ('TEXT', '_contract_text_code')]:
        if field not in columns or not {'source', 'account'} <= columns:
            continue
        for mode, expressions in [('included', included), ('excluded', excluded)]:
            records = []
            for key, roots in snapshot['associations'][mode].items():
                code_kind, code, source, account = json.loads(key)
                if code_kind == kind:
                    records.append({field: code, 'source': source, 'account': account, '_roots': roots})
            if not records:
                continue
            name = f'_contract_{mode}_{kind}'
            lookup = pl.DataFrame(records, schema={field: pl.String, 'source': pl.String, 'account': pl.String, '_roots': pl.List(pl.String)}).rename({'_roots': name})
            frame = frame.join(lookup.lazy(), on=[field, 'source', 'account'], how='left', maintain_order='left')
            roots = pl.col(name).fill_null(pl.lit([], dtype=pl.List(pl.String)))
            if kind == 'UPC' and '_income_upc_pending' in columns:
                roots = pl.when(pl.col('_income_upc_pending').fill_null(False)).then(pl.lit([], dtype=pl.List(pl.String))).otherwise(roots)
            expressions.append(roots)
            temporary.append(name)
    empty = pl.lit([], dtype=pl.List(pl.String))
    candidates = pl.concat_list(included).list.unique() if included else empty
    denied = pl.concat_list(excluded).list.unique() if excluded else empty
    candidates = candidates.list.set_difference(denied)
    associated = (candidates.list.len() == 1) & candidates.list.first().is_in(selected)
    if '_income_product_pending' in columns:
        associated &= ~pl.col('_income_product_pending').fill_null(False)
    if 'catalog_number' in columns:
        associated &= ~((pl.col('source') == 'ada') & (pl.col('catalog_number').fill_null('') != ''))
    primary = pl.col('catalog_key').is_in(['ISRC:' + code for code in selected])
    if snapshot.get("schema_version") == 2:
        from app.master_contracts import _period_start, _period_end
        root = pl.when(native).then(pl.col("catalog_key").str.strip_prefix("ISRC:")).otherwise(candidates.list.first())
        month = pl.col("statement_period").cast(pl.String).str.slice(0, 7) + pl.lit("-01")
        day = month.str.to_date(strict=False)
        matching = pl.lit(False)
        for agreement in snapshot["agreements"]:
            condition = root == agreement["isrc"]
            from app.contract_scope import source_accounts
            pairs = source_accounts(agreement)
            if pairs:
                scope = pl.lit(False)
                for pair in pairs:
                    scope |= (pl.col("source") == pair["source"]) & (pl.col("account") == pair["account"])
                condition &= scope
            if agreement.get("effective_from"):
                condition &= day >= pl.lit(_period_start(agreement["effective_from"]))
            if agreement.get("effective_until"):
                condition &= day <= pl.lit(_period_end(agreement["effective_until"]))
            matching |= condition
        primary &= matching
        associated &= matching
    return frame.filter(pl.when(native).then(primary).otherwise(associated).fill_null(False)).drop(temporary)

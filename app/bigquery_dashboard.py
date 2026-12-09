from __future__ import annotations

import re
import os
import time
import json
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from functools import lru_cache
from threading import Lock
from typing import Any, Iterable

from google.cloud import bigquery
from google.api_core.exceptions import GoogleAPICallError

from app.dashboard_rank_page import RankPage, rank_snapshot
from scripts.lib.distributor_adjustment import adjustment_rules


DEFAULT_PROJECT = os.environ.get("VPO_BIGQUERY_PROJECT", "vpo-corp-royalties")
DEFAULT_DATASET = os.environ.get("VPO_BIGQUERY_DATASET", "royalties_analytics")
DEFAULT_LOCATION = os.environ.get("VPO_BIGQUERY_LOCATION", "US")
RANKING_CATEGORIES = [
    "sources",
    "dsp",
    "monetization",
    "content_origin",
    "territory",
    "sale_type",
    "artist",
    "title",
    "label",
]
YOUTUBE_RANKING_CATEGORIES = ["monetization", "content_origin", "title", "territory"]


def normalize_search_text(value: object) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", text).strip()


def sql_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")

def scoped_rankings_table(project: str,dataset: str) -> str:
    # An explicit immutable release prevents GCS/BQ versions crossing during publication.
    from app.royalty_scope import is_wml,RELEASE
    if is_wml():
        release=RELEASE.get()
        if not release or not re.fullmatch(r'wml-[a-f0-9]{24}',release):
            raise RuntimeError('Falta la versión WML publicada para consultar BigQuery.')
        return f"(SELECT * FROM `{project}.{dataset}.royalty_dashboard_rankings` WHERE release_id='{release}')"
    return f"`{project}.{dataset}.royalty_dashboard_current`"


def month_date(value: str | None) -> date | None:
    if not value:
        return None
    return date.fromisoformat(f"{value}-01")


def month_text(value: date | None) -> str | None:
    return value.strftime("%Y-%m") if value else None


def personalization_factor_sql(policy_document: dict[str, Any], *, row_alias: str = "") -> str:
    prefix = f"{row_alias}." if row_alias else ""
    clauses: list[str] = []
    for source, account, base, schedule in adjustment_rules(policy_document):
        factor = f"{1 - base / 100:.12f}"
        if schedule:
            effective = " ".join(
                f"WHEN {prefix}statement_month >= DATE '{item['from_statement']}-01' "
                f"THEN {1 - item['percent'] / 100:.12f}"
                for item in reversed(schedule)
            )
            factor = f"CASE {effective} ELSE {factor} END"
        clauses.append(
            f"WHEN {prefix}source = '{sql_string(source)}' AND {prefix}account = '{sql_string(account)}' THEN {factor}"
        )
    if not clauses:
        return "1.0"
    return "CASE " + " ".join(clauses) + " ELSE 1.0 END"


def dashboard_sql(
    *,
    project: str,
    dataset: str,
    period_basis: str,
    policy_document: dict[str, Any],
    refreshed_catalog: bool = False,
    rank_page: RankPage | None = None,
    search_enabled: bool = True,
    snapshot_table: str | None = None,
) -> str:
    if period_basis == "transaction_month":
        period_column = "transaction_month"
    elif period_basis == "statement_period":
        period_column = "statement_month"
    else:
        raise ValueError(f"Base temporal no soportada: {period_basis}")
    rank_position = "ROW_NUMBER() OVER (PARTITION BY category ORDER BY amount_usd DESC, name)"
    rank_filter = (rank_page.predicate(rank_position, "@ranking_limit") if rank_page else
                   f"(@full_catalog_rankings AND category IN ('artist', 'title')) OR {rank_position} <= @ranking_limit")
    output_filter = "WHERE section IN ('ranking', 'totals', 'selected_month')" if rank_page and rank_page.category else ""
    factor_sql = personalization_factor_sql(policy_document)
    table_name = "royalty_catalog_dashboard" if refreshed_catalog else "royalty_dashboard_rankings"
    table = f"`{snapshot_table or f'{project}.{dataset}.{table_name}'}`"
    search_sql = (r"REGEXP_REPLACE(NORMALIZE_AND_CASEFOLD(COALESCE(search_text, ''), NFD), r'\pM', '')"
                  if search_enabled else "''")
    ranking_unions = [
        ("sources", "source"),
        ("dsp", "dsp"),
        ("monetization", "monetization"),
        ("content_origin", "content_origin"),
        ("territory", "territory"),
        ("sale_type", "sale_type"),
        ("artist", "artist"),
        ("title", "title"),
        ("label", "label"),
    ]
    def expand_ranks(frame: str, categories: list[tuple[str, str]]) -> str:
        items = ", ".join(f"STRUCT('{category}' AS category, {field} AS name)" for category, field in categories)
        return (
            f"SELECT item.category, item.name, amount_usd, units, raw_rows "
            f"FROM {frame} CROSS JOIN UNNEST([{items}]) AS item"
        )

    main_categories = ranking_unions
    if rank_page and rank_page.category:
        main_categories = [(category, field) for category, field in ranking_unions if category == rank_page.category]
    ranking_sql = expand_ranks("scoped", main_categories)
    youtube_ranking_sql = expand_ranks(
        "youtube_scope", [(category, field) for category, field in ranking_unions if category in YOUTUBE_RANKING_CATEGORIES]
    )
    return rf"""
WITH option_base AS (
  SELECT source, account, {period_column} AS period_month
  FROM {table}
  WHERE release_id = @release_id
    AND (COALESCE(ARRAY_LENGTH(@artist_scope_tokens), 0) = 0
    OR EXISTS (
      SELECT 1
      FROM UNNEST(@artist_scope_tokens) AS token
      WHERE STRPOS(
        REGEXP_REPLACE(NORMALIZE_AND_CASEFOLD(COALESCE(artist, ''), NFD), r'\pM', ''),
        token
      ) > 0
        OR STRPOS(
          REGEXP_REPLACE(REGEXP_REPLACE(NORMALIZE_AND_CASEFOLD(COALESCE(artist, ''), NFD), r'\pM', ''), r'[\s_-]+', ''),
          REGEXP_REPLACE(token, r'[\s_-]+', '')
        ) > 0
    ))
),
base AS (
  SELECT
    {period_column} AS period_month,
    statement_month AS scan_statement_month,
    source,
    account,
    artist,
    title,
    dsp,
    monetization,
    content_origin,
    territory,
    sale_type,
    label,
    COALESCE(amount_usd, 0) * ({factor_sql}) AS amount_usd,
    COALESCE(units, 0) AS units,
    COALESCE(raw_rows, 0) AS raw_rows,
    {search_sql} AS normalized_search
  FROM {table}
  WHERE release_id = @release_id AND {period_column} IS NOT NULL
    AND (
      COALESCE(ARRAY_LENGTH(@artist_scope_tokens), 0) = 0
      OR EXISTS (
        SELECT 1
        FROM UNNEST(@artist_scope_tokens) AS token
        WHERE STRPOS(
          REGEXP_REPLACE(NORMALIZE_AND_CASEFOLD(COALESCE(artist, ''), NFD), r'\pM', ''),
          token
        ) > 0
          OR STRPOS(
            REGEXP_REPLACE(REGEXP_REPLACE(NORMALIZE_AND_CASEFOLD(COALESCE(artist, ''), NFD), r'\pM', ''), r'[\s_-]+', ''),
            REGEXP_REPLACE(token, r'[\s_-]+', '')
          ) > 0
      )
    )
),
filtered AS (
  SELECT *
  FROM base
  WHERE (@source IS NULL OR source = @source)
    AND (@account IS NULL OR account = @account)
    AND (@start_month IS NULL OR period_month >= @start_month)
    AND (@end_month IS NULL OR period_month <= @end_month)
    AND NOT EXISTS (
      SELECT 1
      FROM UNNEST(@search_tokens) AS token
      WHERE STRPOS(normalized_search, token) = 0
        AND STRPOS(REGEXP_REPLACE(normalized_search, r'[\s_-]+', ''), REGEXP_REPLACE(token, r'[\s_-]+', '')) = 0
    )
),
available_months AS (
  SELECT DISTINCT period_month FROM filtered
),
selected_months AS (
  SELECT period_month
  FROM available_months
  QUALIFY @use_all_months OR ROW_NUMBER() OVER (ORDER BY period_month DESC) <= @month_limit
),
scoped AS (
  SELECT filtered.*
  FROM filtered
  JOIN selected_months USING (period_month)
),
totals AS (
  SELECT
    ROUND(COALESCE(SUM(amount_usd), 0), 2) AS amount_usd,
    ROUND(COALESCE(SUM(units), 0), 0) AS units,
    COALESCE(SUM(raw_rows), 0) AS row_count,
    COUNT(DISTINCT period_month) AS month_count,
    COUNT(DISTINCT source) AS source_count,
    COUNT(DISTINCT account) AS account_count,
    COUNT(DISTINCT title) AS titles,
    COUNT(DISTINCT artist) AS artists,
    MIN(period_month) AS first_month,
    MAX(period_month) AS last_month
  FROM scoped
),
monthly AS (
  SELECT
    period_month AS month,
    ROUND(SUM(amount_usd), 2) AS amount_usd,
    ROUND(SUM(units), 0) AS units,
    SUM(raw_rows) AS row_count
  FROM scoped
  GROUP BY period_month
),
matrix_totals AS (
  SELECT
    source,
    account,
    ROUND(SUM(amount_usd), 2) AS amount_usd,
    ROUND(SUM(units), 0) AS units,
    SUM(raw_rows) AS row_count,
    COUNT(DISTINCT artist) AS artists,
    COUNT(DISTINCT title) AS titles
  FROM scoped
  GROUP BY source, account
),
matrix_months AS (
  SELECT source, account, period_month AS month, ROUND(SUM(amount_usd), 2) AS amount_usd
  FROM scoped
  GROUP BY source, account, period_month
),
ranking_expanded AS (
  {ranking_sql}
),
ranking_aggregated AS (
  SELECT
    category,
    name,
    ROUND(SUM(amount_usd), 2) AS amount_usd,
    ROUND(SUM(units), 0) AS units,
    SUM(raw_rows) AS row_count
  FROM ranking_expanded
  WHERE name IS NOT NULL AND name != ''
  GROUP BY category, name
),
ranking_totals AS (
  SELECT *
  FROM ranking_aggregated
  QUALIFY {rank_filter}
),
youtube_scope AS (
  SELECT * FROM scoped WHERE dsp = 'YouTube'
),
youtube_totals AS (
  SELECT
    ROUND(COALESCE(SUM(amount_usd), 0), 2) AS amount_usd,
    ROUND(COALESCE(SUM(units), 0), 0) AS units,
    COALESCE(SUM(raw_rows), 0) AS row_count,
    COUNT(DISTINCT title) AS titles,
    COUNT(DISTINCT artist) AS artists
  FROM youtube_scope
),
youtube_ranking_expanded AS (
  {youtube_ranking_sql}
),
youtube_ranking_aggregated AS (
  SELECT
    category,
    name,
    ROUND(SUM(amount_usd), 2) AS amount_usd,
    ROUND(SUM(units), 0) AS units,
    SUM(raw_rows) AS row_count
  FROM youtube_ranking_expanded
  WHERE name IS NOT NULL AND name != ''
  GROUP BY category, name
),
youtube_ranking_totals AS (
  SELECT *
  FROM youtube_ranking_aggregated
  QUALIFY ROW_NUMBER() OVER (PARTITION BY category ORDER BY amount_usd DESC, name) <= @ranking_limit
),
output AS (
  SELECT 'option_pair' AS section, CAST(NULL AS STRING) AS category, CAST(NULL AS STRING) AS name,
    source, account, CAST(NULL AS DATE) AS month, CAST(NULL AS FLOAT64) AS amount_usd,
    CAST(NULL AS FLOAT64) AS units, CAST(NULL AS INT64) AS row_count, CAST(NULL AS INT64) AS artists,
    CAST(NULL AS INT64) AS titles, CAST(NULL AS INT64) AS month_count, CAST(NULL AS INT64) AS source_count,
    CAST(NULL AS INT64) AS account_count, CAST(NULL AS DATE) AS first_month, CAST(NULL AS DATE) AS last_month
  FROM (SELECT DISTINCT source, account FROM option_base WHERE source IS NOT NULL AND account IS NOT NULL)
  UNION ALL
  SELECT 'option_bounds', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL,
    MIN(period_month), MAX(period_month) FROM option_base WHERE period_month IS NOT NULL
  UNION ALL
  SELECT 'selected_month', NULL, NULL, NULL, NULL, period_month, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL
  FROM selected_months
  UNION ALL
  SELECT 'totals', NULL, NULL, NULL, NULL, NULL, amount_usd, units, row_count, artists, titles, month_count,
    source_count, account_count, first_month, last_month FROM totals
  UNION ALL
  SELECT 'monthly', NULL, NULL, NULL, NULL, month, amount_usd, units, row_count, NULL, NULL, NULL, NULL, NULL, NULL, NULL
  FROM monthly
  UNION ALL
  SELECT 'matrix', NULL, NULL, source, account, NULL, amount_usd, units, row_count, artists, titles, NULL, NULL, NULL, NULL, NULL
  FROM matrix_totals
  UNION ALL
  SELECT 'matrix_month', NULL, NULL, source, account, month, amount_usd, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL
  FROM matrix_months
  UNION ALL
  SELECT 'ranking', category, name, NULL, NULL, NULL, amount_usd, units, row_count, NULL, NULL, NULL, NULL, NULL, NULL, NULL
  FROM ranking_totals
  UNION ALL
  SELECT 'youtube_totals', NULL, NULL, NULL, NULL, NULL, amount_usd, units, row_count, artists, titles, NULL, NULL, NULL, NULL, NULL
  FROM youtube_totals
  UNION ALL
  SELECT 'youtube_ranking', category, name, NULL, NULL, NULL, amount_usd, units, row_count, NULL, NULL, NULL, NULL, NULL, NULL, NULL
  FROM youtube_ranking_totals
)
SELECT * FROM output
{output_filter}
ORDER BY section, category, amount_usd DESC, month, source, account, name
""".strip()


@lru_cache(maxsize=4)
def dashboard_client(project: str, location: str) -> bigquery.Client:
    return bigquery.Client(project=project, location=location)


def royalty_isrc_income_bigquery(
    *, policy_document: dict[str, Any], end_month: str,
    project: str, dataset: str, location: str, maximum_bytes_billed: int | None,
    client: bigquery.Client | None = None,
) -> list[dict[str, Any]]:
    sql = f"""
SELECT
  isrc AS asset_isrc,
  SUM(COALESCE(amount_usd, 0) * ({personalization_factor_sql(policy_document)})) AS amount_usd,
  FORMAT_DATE('%Y-%m', MIN(statement_month)) AS first_statement_month,
  FORMAT_DATE('%Y-%m', MAX(statement_month)) AS last_statement_month
FROM `{project}.{dataset}.royalty_dashboard_current`
WHERE statement_month <= @end_month AND isrc IS NOT NULL AND isrc != ''
GROUP BY isrc
"""
    config = bigquery.QueryJobConfig(
        maximum_bytes_billed=maximum_bytes_billed,
        query_parameters=[bigquery.ScalarQueryParameter("end_month", "DATE", month_date(end_month))],
    )
    query_client = client or dashboard_client(project, location)
    return [dict(row.items()) for row in query_client.query(sql, job_config=config, location=location).result()]


def royalty_isrc_source_accounts_bigquery(
    *, project: str, dataset: str, location: str, maximum_bytes_billed: int | None,
    client: bigquery.Client | None = None,
) -> list[dict[str, Any]]:
    sql = f"""
SELECT DISTINCT isrc AS asset_isrc, source, account
FROM `{project}.{dataset}.royalty_dashboard_current`
WHERE isrc IS NOT NULL AND isrc != '' AND source IS NOT NULL AND account IS NOT NULL
"""
    config = bigquery.QueryJobConfig(maximum_bytes_billed=maximum_bytes_billed)
    query_client = client or dashboard_client(project, location)
    return [dict(row.items()) for row in query_client.query(sql, job_config=config, location=location).result()]


def royalty_isrc_statement_income_bigquery(
    *, isrc: str, policy_document: dict[str, Any],
    project: str, dataset: str, location: str, maximum_bytes_billed: int | None,
    client: bigquery.Client | None = None,
) -> list[dict[str, Any]]:
    sql = f"""
SELECT
  FORMAT_DATE('%Y-%m', statement_month) AS statement_month,
  SUM(COALESCE(amount_usd, 0) * ({personalization_factor_sql(policy_document)})) AS amount_usd
FROM `{project}.{dataset}.royalty_dashboard_current`
WHERE isrc = @isrc AND statement_month IS NOT NULL
GROUP BY statement_month
ORDER BY statement_month
"""
    config = bigquery.QueryJobConfig(
        maximum_bytes_billed=maximum_bytes_billed,
        query_parameters=[bigquery.ScalarQueryParameter("isrc", "STRING", isrc)],
    )
    query_client = client or dashboard_client(project, location)
    return [dict(row.items()) for row in query_client.query(sql, job_config=config, location=location).result()]


def is_query_budget_exceeded(exc: Exception) -> bool:
    return (any(error.get("reason") == "bytesBilledLimitExceeded" for error in getattr(exc, "errors", None) or [])
            or "Query exceeded limit for bytes billed" in str(exc))


def _bounded_dashboard_result(sql: str, config: bigquery.QueryJobConfig, client: bigquery.Client,
                              location: str, deadline: float) -> list[dict]:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("El dashboard superó el tiempo de consulta.")
    bounded_config = bigquery.QueryJobConfig.from_api_repr(config.to_api_repr())
    bounded_config.job_timeout_ms = max(1, min(45_000, int(remaining * 1000)))
    job = client.query(sql, job_config=bounded_config, location=location)
    try:
        return [dict(row.items()) for row in job.result(timeout=max(.001, deadline - time.monotonic()))]
    except TimeoutError:
        job.cancel()
        raise


def _dashboard_selection(sql: str, config: bigquery.QueryJobConfig, client: bigquery.Client,
                         location: str, deadline: float) -> dict:
    """Find matching months with the same filters, without a full-history text scan."""
    option_prefix = sql[:sql.index("\nbase AS (")].rstrip().removesuffix(",")
    option_prefix = option_prefix.replace(" AS period_month\n  FROM",
        " AS period_month, statement_month AS scan_statement_month\n  FROM", 1)
    candidate = """period_month IS NOT NULL
      AND (@source IS NULL OR source = @source)
      AND (@account IS NULL OR account = @account)
      AND (@start_month IS NULL OR period_month >= @start_month)
      AND (@end_month IS NULL OR period_month <= @end_month)"""
    # Options retain their original scope. Only candidate partitions use the form filters.
    metadata_sql = option_prefix + f"""
SELECT ARRAY_AGG(DISTINCT TO_JSON_STRING(STRUCT(source, account))) AS source_accounts,
  MIN(period_month) AS first_month, MAX(period_month) AS last_month,
  ARRAY_AGG(DISTINCT IF({candidate}, scan_statement_month, NULL) IGNORE NULLS) AS statements,
  COUNTIF(({candidate}) AND scan_statement_month IS NULL) > 0 AS undated
FROM option_base
"""
    metadata = _bounded_dashboard_result(metadata_sql, config, client, location, deadline)[0]
    parameters = {parameter.name: parameter.value for parameter in config.query_parameters
                  if isinstance(parameter, bigquery.ScalarQueryParameter)}
    filtered_prefix = sql[:sql.index("\navailable_months AS (")].rstrip().removesuffix(",")
    statement_period = "\n    statement_month AS period_month," in filtered_prefix
    all_months = parameters["use_all_months"]
    month_limit = int(parameters["month_limit"])
    matches: set[tuple] = set()
    partitioned = False
    selection_lock = Lock()

    def enough() -> bool:
        # Consumption months may occur in any statement partition, including later ones.
        return statement_period and not all_months and len({period for period, _ in matches}) >= month_limit

    def collect(days: list, *, undated: bool = False) -> None:
        nonlocal partitioned
        window = ("statement_month IS NULL" if undated else
                  f"statement_month BETWEEN DATE '{min(days).isoformat()}' AND DATE '{max(days).isoformat()}'")
        bounded = filtered_prefix.replace("WHERE release_id = @release_id AND",
            f"WHERE release_id = @release_id AND ({window}) AND", 1)
        query = bounded + "\nSELECT DISTINCT period_month, scan_statement_month FROM filtered"
        try:
            rows = _bounded_dashboard_result(query, config, client, location, deadline)
        except GoogleAPICallError as exc:
            if not is_query_budget_exceeded(exc) or undated or len(days) <= 1:
                raise
            with selection_lock:
                partitioned = True
            ordered = sorted(days, reverse=True)
            middle = (len(ordered) + 1) // 2
            for chunk in (ordered[:middle], ordered[middle:]):
                collect(chunk)
                if enough():
                    break
        else:
            with selection_lock:
                matches.update((row["period_month"], row["scan_statement_month"]) for row in rows)

    years: dict[int, list] = {}
    for day in metadata["statements"] or []:
        years.setdefault(day.year, []).append(day)
    if all_months or not statement_period:
        # Every candidate year is required in these modes. Only their small month
        # inventories run concurrently; financial rows are still aggregated once.
        with ThreadPoolExecutor(max_workers=3) as pool:
            pending = [pool.submit(collect, days) for _, days in sorted(years.items(), reverse=True)]
            if metadata["undated"]:
                pending.append(pool.submit(collect, [], undated=True))
            for future in pending:
                future.result()
    else:
        for _, days in sorted(years.items(), reverse=True):
            collect(days)
            if enough():
                break
        if metadata["undated"]:
            collect([], undated=True)
    months = sorted({period for period, _ in matches}, reverse=True)
    selected = set(months if all_months else months[:month_limit])
    pairs = [json.loads(pair) for pair in metadata["source_accounts"] or []]
    return {"source_accounts": sorted((pair for pair in pairs
                if pair["source"] is not None and pair["account"] is not None),
                key=lambda pair: (pair["source"], pair["account"])),
        "first_month": metadata["first_month"], "last_month": metadata["last_month"],
        "months": sorted(selected),
        "statements": sorted({statement for period, statement in matches if period in selected and statement is not None}),
        "undated": any(statement is None and period in selected for period, statement in matches),
        "partitioned": partitioned}


def bounded_dashboard_rows(sql: str, config: bigquery.QueryJobConfig, client: bigquery.Client, location: str,
                           *, selection=None, monthly: bool = False, deadline: float | None = None) -> list[dict]:
    """Keep the byte guard: discover the exact scope, read partitions, aggregate once."""
    # These boundaries belong to dashboard_sql, never to caller-supplied SQL.
    filtered_prefix = sql[:sql.index("\navailable_months AS (")].rstrip().removesuffix(",")
    # Leave time for the web proxy's 60-second deadline; each BQ job still has 45 seconds.
    deadline = deadline if deadline is not None else time.monotonic() + 50
    if selection is None:
        selection = _dashboard_selection(sql, config, client, location, deadline)
    monthly = monthly or selection.get("partitioned", False)
    partitions = {}
    for value in selection["statements"]:
        # Script statements share a byte budget: keep room for the remaining inserts.
        key = (value.year, value.month if monthly else 0)
        partitions.setdefault(key, []).append(value)
    windows = [f"statement_month BETWEEN DATE '{min(days).isoformat()}' AND DATE '{max(days).isoformat()}'"
               for _, days in sorted(partitions.items())]
    if selection["undated"]:
        windows.append("statement_month IS NULL")
    projection = "period_month, source, account, artist, title, dsp, monetization, content_origin, territory, sale_type, label, amount_usd, units, raw_rows"
    statements = []
    for index, window in enumerate(windows or ["FALSE"]):
        bounded = filtered_prefix.replace("WHERE release_id = @release_id AND",
            f"WHERE release_id = @release_id AND ({window}) AND", 1)
        command = "CREATE TEMP TABLE dashboard_filtered AS" if index == 0 else "INSERT INTO dashboard_filtered"
        statements.append(f"{command}\n{bounded}\nSELECT {projection} FROM filtered WHERE period_month IN UNNEST(@selected_months);")
    # No rounding or per-partition ranking: totals and pagination use every selected row together.
    statements.append("""WITH option_base AS (
  SELECT source, account, period_month FROM dashboard_filtered WHERE FALSE
), scoped AS (SELECT * FROM dashboard_filtered),
selected_months AS (SELECT DISTINCT period_month FROM scoped),
""" + sql[sql.index("\ntotals AS ("):])
    bounded_config = bigquery.QueryJobConfig.from_api_repr(config.to_api_repr())
    bounded_config.query_parameters = [*config.query_parameters,
        bigquery.ArrayQueryParameter("selected_months", "DATE", list(selection["months"]))]
    try:
        rows = _bounded_dashboard_result("\n".join(statements), bounded_config, client, location, deadline)
    except GoogleAPICallError as exc:
        if monthly or not is_query_budget_exceeded(exc):
            raise
        return bounded_dashboard_rows(sql, config, client, location, selection=selection, monthly=True, deadline=deadline)
    rows = [row for row in rows if row["section"] not in {"option_pair", "option_bounds"}]
    if "WHERE section IN ('ranking', 'totals', 'selected_month')" not in sql:
        columns = "section category name source account month amount_usd units row_count artists titles month_count source_count account_count first_month last_month".split()
        rows.extend({**dict.fromkeys(columns), "section": "option_pair", **dict(pair)} for pair in selection["source_accounts"])
        rows.append({**dict.fromkeys(columns), "section": "option_bounds",
            "first_month": selection["first_month"], "last_month": selection["last_month"]})
    return rows


def query_rows(
    *,
    sql: str,
    release_id: str,
    project: str,
    location: str,
    source: str | None,
    account: str | None,
    start_month: str | None,
    end_month: str | None,
    search_tokens: list[str],
    artist_scope_tokens: list[str],
    use_all_months: bool,
    month_limit: int,
    ranking_limit: int,
    maximum_bytes_billed: int | None,
    client: bigquery.Client | None = None,
    full_catalog_rankings: bool = False,
) -> list[dict[str, Any]]:
    deadline = time.monotonic() + 50
    query_client = client or dashboard_client(project, location)
    config = bigquery.QueryJobConfig(
        maximum_bytes_billed=maximum_bytes_billed,
        job_timeout_ms=45_000,
        query_parameters=[
            bigquery.ScalarQueryParameter("release_id", "STRING", release_id),
            bigquery.ScalarQueryParameter("source", "STRING", source),
            bigquery.ScalarQueryParameter("account", "STRING", account),
            bigquery.ScalarQueryParameter("start_month", "DATE", month_date(start_month)),
            bigquery.ScalarQueryParameter("end_month", "DATE", month_date(end_month)),
            bigquery.ArrayQueryParameter("search_tokens", "STRING", search_tokens),
            bigquery.ArrayQueryParameter("artist_scope_tokens", "STRING", artist_scope_tokens),
            bigquery.ScalarQueryParameter("use_all_months", "BOOL", use_all_months),
            bigquery.ScalarQueryParameter("month_limit", "INT64", month_limit),
            bigquery.ScalarQueryParameter("ranking_limit", "INT64", ranking_limit),
            bigquery.ScalarQueryParameter("full_catalog_rankings", "BOOL", full_catalog_rankings),
        ]
    )
    try:
        return [dict(row.items()) for row in query_client.query(sql, job_config=config, location=location).result()]
    except GoogleAPICallError as exc:
        if not is_query_budget_exceeded(exc):
            raise
    return bounded_dashboard_rows(sql, config, query_client, location, deadline=deadline)


def royalty_detail_count_bigquery(
    *,
    keywords: Iterable[str],
    mode: str,
    start_month: str | None,
    end_month: str | None,
    period_basis: str,
    source: str | None = None,
    account: str | None = None,
    project: str = DEFAULT_PROJECT,
    dataset: str = DEFAULT_DATASET,
    location: str = DEFAULT_LOCATION,
    maximum_bytes_billed: int | None = 5_000_000_000,
    client: bigquery.Client | None = None,
) -> int:
    if period_basis == "transaction_month":
        period_column = "transaction_month"
    elif period_basis == "statement_period":
        period_column = "statement_month"
    else:
        raise ValueError(f"Base temporal no soportada: {period_basis}")
    if mode not in {"any", "all"}:
        raise ValueError(f"Modo de coincidencia no soportado: {mode}")

    search_terms = [
        normalized
        for value in keywords
        for normalized in [normalize_search_text(value)]
        if normalized
    ]
    table = scoped_rankings_table(project,dataset)
    sql = rf"""
WITH scoped AS (
  SELECT
    COALESCE(raw_rows, 0) AS raw_rows,
    REGEXP_REPLACE(NORMALIZE_AND_CASEFOLD(COALESCE(search_text, ''), NFD), r'\pM', '') AS normalized_search
  FROM {table}
  WHERE (@source IS NULL OR source = @source)
    AND (@account IS NULL OR account = @account)
    AND (@start_month IS NULL OR {period_column} >= @start_month)
    AND (@end_month IS NULL OR {period_column} <= @end_month)
),
matched AS (
  SELECT raw_rows
  FROM scoped
  WHERE COALESCE(ARRAY_LENGTH(@search_terms), 0) = 0
    OR (
      @mode = 'all'
      AND NOT EXISTS (
        SELECT 1
        FROM UNNEST(@search_terms) AS term
        WHERE STRPOS(normalized_search, term) = 0
          AND STRPOS(
            REGEXP_REPLACE(normalized_search, r'[\s_-]+', ''),
            REGEXP_REPLACE(term, r'[\s_-]+', '')
          ) = 0
      )
    )
    OR (
      @mode = 'any'
      AND EXISTS (
        SELECT 1
        FROM UNNEST(@search_terms) AS term
        WHERE STRPOS(normalized_search, term) > 0
          OR STRPOS(
            REGEXP_REPLACE(normalized_search, r'[\s_-]+', ''),
            REGEXP_REPLACE(term, r'[\s_-]+', '')
          ) > 0
      )
    )
)
SELECT COALESCE(SUM(raw_rows), 0) AS row_count
FROM matched
""".strip()
    query_client = client or dashboard_client(project, location)
    config = bigquery.QueryJobConfig(
        maximum_bytes_billed=maximum_bytes_billed,
        query_parameters=[
            bigquery.ScalarQueryParameter("source", "STRING", source),
            bigquery.ScalarQueryParameter("account", "STRING", account),
            bigquery.ScalarQueryParameter("start_month", "DATE", month_date(start_month)),
            bigquery.ScalarQueryParameter("end_month", "DATE", month_date(end_month)),
            bigquery.ArrayQueryParameter("search_terms", "STRING", search_terms),
            bigquery.ScalarQueryParameter("mode", "STRING", mode),
        ],
    )
    rows = query_client.query(sql, job_config=config, location=location).result()
    first = next(iter(rows), None)
    return int(first["row_count"] or 0) if first is not None else 0


def rank_rows(rows: Iterable[dict[str, Any]], denominator: float) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for row in sorted(rows, key=lambda item: (-float(item.get("amount_usd") or 0.0), str(item.get("name") or ""))):
        amount = float(row.get("amount_usd") or 0.0)
        output.append(
            {
                "name": row.get("name") or "-",
                "amount_usd": amount,
                "units": float(row.get("units") or 0.0),
                "rows": int(row.get("row_count") or 0),
                "percentage": round(amount / denominator * 100, 2) if denominator else 0.0,
            }
        )
    return output


def format_dashboard_response(
    *,
    rows: list[dict[str, Any]],
    policy_document: dict[str, Any],
    period_basis: str,
    keyword: str,
) -> dict[str, Any]:
    personalization = policy_document.get("report_personalization") or {}
    personalization_state = {
        **personalization,
        "policy_version": policy_document.get("policy_version"),
        "updated_at": policy_document.get("updated_at"),
    }
    by_section: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_section.setdefault(str(row["section"]), []).append(row)

    option_pairs = sorted(
        ({"source": str(row["source"]), "account": str(row["account"])} for row in by_section.get("option_pair", [])),
        key=lambda item: (item["source"], item["account"]),
    )
    bounds = (by_section.get("option_bounds") or [{}])[0]
    options = {
        "sources": sorted({item["source"] for item in option_pairs}),
        "accounts": sorted({item["account"] for item in option_pairs}),
        "source_accounts": option_pairs,
        "first_month": month_text(bounds.get("first_month")),
        "last_month": month_text(bounds.get("last_month")),
    }
    months = sorted(month_text(row.get("month")) for row in by_section.get("selected_month", []) if row.get("month"))
    period_column = "transaction_month" if period_basis == "transaction_month" else "statement_period"
    empty_totals = {
        "amount_usd": 0.0,
        "units": 0.0,
        "rows": 0,
        "months": 0,
        "sources": 0,
        "accounts": 0,
        "titles": 0,
        "artists": 0,
        "first_month": None,
        "last_month": None,
    }
    if not months:
        return {
            "report_personalization": personalization_state,
            "period_basis": period_basis,
            "period_column": period_column,
            "period_months": [],
            "keyword": keyword,
            "totals": empty_totals,
            "monthly": [],
            "matrix": [],
            "rankings": {category: [] for category in RANKING_CATEGORIES},
            "youtube": {
                "totals": empty_totals,
                **{category: [] for category in YOUTUBE_RANKING_CATEGORIES},
            },
            "options": options,
        }

    total = (by_section.get("totals") or [{}])[0]
    totals = {
        "amount_usd": float(total.get("amount_usd") or 0.0),
        "units": float(total.get("units") or 0.0),
        "rows": int(total.get("row_count") or 0),
        "months": int(total.get("month_count") or 0),
        "sources": int(total.get("source_count") or 0),
        "accounts": int(total.get("account_count") or 0),
        "titles": int(total.get("titles") or 0),
        "artists": int(total.get("artists") or 0),
        "first_month": month_text(total.get("first_month")),
        "last_month": month_text(total.get("last_month")),
    }
    monthly = [
        {
            "month": month_text(row.get("month")),
            "amount_usd": float(row.get("amount_usd") or 0.0),
            "units": float(row.get("units") or 0.0),
            "rows": int(row.get("row_count") or 0),
        }
        for row in sorted(by_section.get("monthly", []), key=lambda item: item["month"])
    ]
    matrix_month_values = {
        (str(row["source"]), str(row["account"]), month_text(row["month"])): float(row.get("amount_usd") or 0.0)
        for row in by_section.get("matrix_month", [])
    }
    matrix = []
    for row in sorted(
        by_section.get("matrix", []),
        key=lambda item: (-float(item.get("amount_usd") or 0.0), str(item.get("source") or ""), str(item.get("account") or "")),
    ):
        source = str(row["source"])
        account = str(row["account"])
        matrix.append(
            {
                "source": source,
                "account": account,
                "months": {month: matrix_month_values.get((source, account, month), 0.0) for month in months},
                "amount_usd": float(row.get("amount_usd") or 0.0),
                "units": float(row.get("units") or 0.0),
                "rows": int(row.get("row_count") or 0),
                "artists": int(row.get("artists") or 0),
                "titles": int(row.get("titles") or 0),
            }
        )
    ranking_source = by_section.get("ranking", [])
    rankings = {
        category: rank_rows((row for row in ranking_source if row.get("category") == category), totals["amount_usd"])
        for category in RANKING_CATEGORIES
    }
    youtube_total = (by_section.get("youtube_totals") or [{}])[0]
    youtube_totals = {
        "amount_usd": float(youtube_total.get("amount_usd") or 0.0),
        "units": float(youtube_total.get("units") or 0.0),
        "rows": int(youtube_total.get("row_count") or 0),
        "titles": int(youtube_total.get("titles") or 0),
        "artists": int(youtube_total.get("artists") or 0),
    }
    youtube_ranking_source = by_section.get("youtube_ranking", [])
    youtube_rankings = {
        category: rank_rows(
            (row for row in youtube_ranking_source if row.get("category") == category),
            youtube_totals["amount_usd"],
        )
        for category in YOUTUBE_RANKING_CATEGORIES
    }
    return {
        "report_personalization": personalization_state,
        "period_basis": period_basis,
        "period_column": period_column,
        "period_months": months,
        "keyword": keyword,
        "totals": totals,
        "monthly": monthly,
        "matrix": matrix,
        "rankings": rankings,
        "youtube": {"totals": youtube_totals, **youtube_rankings},
        "options": options,
    }


def royalties_dashboard_bigquery(
    *,
    policy_document: dict[str, Any],
    catalog_state: dict | None = None,
    source: str | None = None,
    account: str | None = None,
    keyword: str | None = None,
    artist_keyword: str | None = None,
    artist_scope: Iterable[str] | None = None,
    start_month: str | None = None,
    end_month: str | None = None,
    period_basis: str = "statement_period",
    period_mode: str = "last_6_months",
    limit: int = 10,
    full_catalog_rankings: bool = False,
    rank_page: RankPage | None = None,
    project: str = DEFAULT_PROJECT,
    dataset: str = DEFAULT_DATASET,
    location: str = DEFAULT_LOCATION,
    maximum_bytes_billed: int | None = 5_000_000_000,
    client: bigquery.Client | None = None,
) -> dict[str, Any]:
    safe_limit = max(3, min(int(limit or 10), 50))
    search = normalize_search_text(keyword or artist_keyword or "")
    search_tokens = [part for part in search.split() if part]
    artist_scope_tokens = sorted({
        normalized
        for value in (artist_scope or [])
        for normalized in [normalize_search_text(value)]
        if normalized
    })
    use_all_months = bool(start_month or end_month or period_mode in {"single_month", "closed_range", "all"})
    month_limit = 12 if period_mode == "last_12_months" else 6
    query_client = client or dashboard_client(project, location)
    # Resolve a ready snapshot first so clustering can skip historical releases.
    release_sql=f"SELECT release_id FROM `{project}.{dataset}.current_release`"
    from app.royalty_scope import is_wml,RELEASE
    if is_wml():
        release_id=RELEASE.get()
        if not release_id or not re.fullmatch(r'wml-[a-f0-9]{24}',release_id):raise RuntimeError('Falta la versión WML publicada.')
        release_sql=f"SELECT release_id FROM `{project}.{dataset}.analytics_releases` WHERE release_id='{release_id}' AND status='ready'"
        catalog_state=None
    release_rows = query_client.query(
        release_sql,
        job_config=bigquery.QueryJobConfig(maximum_bytes_billed=maximum_bytes_billed),
        location=location,
    ).result()
    release = next(iter(release_rows), None)
    if release is None:
        raise RuntimeError("No hay una version analitica conciliada disponible.")
    dashboard_release = release["release_id"]
    refresh_status = "ready"
    snapshot_table = None
    if catalog_state is not None:
        from app.catalog_refresh import select_dashboard_release, dashboard_snapshot_table
        dashboard_release, refresh_status = select_dashboard_release(dashboard_release, catalog_state)
        ready = catalog_state.get("ready") or {}
        if dashboard_release == ready.get("dashboard_release_id") and ready.get("dashboard_table"):
            snapshot_table = dashboard_snapshot_table(project, dataset, dashboard_release)
            if ready["dashboard_table"] != snapshot_table:
                raise RuntimeError("La tabla del dashboard no corresponde a su versión publicada.")
    sql = dashboard_sql(
        project=project,
        dataset=dataset,
        period_basis=period_basis,
        policy_document=policy_document,
        refreshed_catalog=dashboard_release != release["release_id"],
        rank_page=rank_page,
        search_enabled=bool(search_tokens),
        snapshot_table=snapshot_table,
    )
    rows = query_rows(
        sql=sql,
        release_id=dashboard_release,
        project=project,
        location=location,
        source=source.strip() if source else None,
        account=account.strip() if account else None,
        start_month=start_month,
        end_month=end_month,
        search_tokens=search_tokens,
        artist_scope_tokens=artist_scope_tokens,
        use_all_months=use_all_months,
        month_limit=month_limit,
        ranking_limit=safe_limit,
        full_catalog_rankings=full_catalog_rankings,
        maximum_bytes_billed=maximum_bytes_billed,
        client=query_client,
    )
    result = format_dashboard_response(
        rows=rows,
        policy_document=policy_document,
        period_basis=period_basis,
        keyword=search,
    )
    result["catalog_refresh"] = {"status": refresh_status}
    if rank_page:
        result["ranking_snapshot"] = rank_snapshot(
            "bigquery", project, dataset, dashboard_release, policy_document, artist_scope_tokens,
            source, account, search, period_basis, period_mode, start_month, end_month,
        )
    return result

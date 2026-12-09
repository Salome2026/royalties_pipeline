"""Regression for budget failures before a keyword dashboard can select its months."""
from datetime import date
import json
import re
import time
import unittest

from google.api_core.exceptions import InternalServerError
from google.cloud import bigquery

from app.bigquery_dashboard import _bounded_dashboard_result, dashboard_sql, query_rows, royalties_dashboard_bigquery


def day(year, month):
    return date(year, month, 1)


class Job:
    def __init__(self, rows=(), error=None):
        self.rows, self.error, self.cancelled = rows, error, False

    def result(self, timeout=None):
        if self.error:
            raise self.error
        return self.rows

    def cancel(self):
        self.cancelled = True


def budget_error():
    return InternalServerError("Query exceeded limit for bytes billed: 5000000000")


class PartitionClient:
    def __init__(self, matches, *, undated=(), deny_month=None, max_window_months=1):
        self.matches, self.undated, self.deny_month = matches, undated, deny_month
        self.max_window_months = max_window_months
        self.calls, self.scans, self.scripts = [], [], []

    def query(self, sql, *, job_config, location):
        assert location == "US" and job_config.maximum_bytes_billed == 5_000_000_000
        assert 0 < int(job_config.job_timeout_ms) <= 45_000
        self.calls.append((sql, job_config))
        if "ARRAY_AGG(DISTINCT TO_JSON_STRING" in sql:
            assert "COALESCE(search_text" not in sql
            return Job([{"source_accounts": [json.dumps({"source": "fuga", "account": "indyana_records"}),
                                            json.dumps({"source": None, "account": None})],
                         "first_month": day(2024, 1), "last_month": day(2026, 11),
                         "statements": list(self.matches), "undated": bool(self.undated)}])
        if sql.startswith("CREATE TEMP TABLE"):
            self.scripts.append((sql, job_config))
            # Annual materialization is also too large: the monthly retry must retain every row.
            windows = re.findall(r"statement_month BETWEEN DATE '([^']+)' AND DATE '([^']+)'", sql)
            if any((date.fromisoformat(end) - date.fromisoformat(start)).days > 31 * (self.max_window_months - 1)
                   for start, end in windows):
                raise budget_error()
            return Job([{"section": "totals", "amount_usd": .01}])
        if sql.endswith("FROM filtered"):
            if "AND (statement_month IS NULL) AND" in sql:
                self.scans.append(None)
                return Job([{"period_month": period, "scan_statement_month": None} for period in self.undated])
            match = re.search(r"statement_month BETWEEN DATE '([^']+)' AND DATE '([^']+)'", sql)
            assert match, "Keyword discovery must always name its statement partition."
            start, end = (date.fromisoformat(value) for value in match.groups())
            self.scans.append((start, end))
            if ((end - start).days > 31 * (self.max_window_months - 1)
                    or self.deny_month is not None and start <= self.deny_month <= end):
                raise budget_error()
            return Job([{"period_month": period, "scan_statement_month": statement}
                        for statement, periods in self.matches.items() if start <= statement <= end for period in periods])
        raise budget_error()  # The original full-history query cannot run.


class DashboardDiscoveryTests(unittest.TestCase):
    def test_reader_uses_only_the_validated_physical_snapshot(self):
        class Client:
            def __init__(self):
                self.calls = []
            def query(self, sql, **kwargs):
                self.calls.append((sql, kwargs["job_config"]))
                return Job([{"release_id": "base"}]) if "SELECT release_id FROM" in sql else Job()
        refresh = "catalog-" + "a" * 24
        table = "test.analytics.royalty_catalog_snapshot_" + "a" * 24
        ready = {"base_release_id": "base", "catalog_generation": "1",
                 "dashboard_release_id": refresh, "dashboard_table": table}
        client = Client()
        result = royalties_dashboard_bigquery(policy_document={}, project="test", dataset="analytics",
            catalog_state={"catalog_generation": "2", "ready": ready}, client=client)
        self.assertEqual(result["catalog_refresh"]["status"], "pending")
        self.assertIn(f"FROM `{table}`", client.calls[-1][0])
        self.assertNotIn("royalty_catalog_dashboard`", client.calls[-1][0])
        self.assertTrue(all(cfg.maximum_bytes_billed == 5_000_000_000 for _, cfg in client.calls))
        ready["dashboard_table"] = "test.analytics.royalty_catalog_snapshot_" + "b" * 24
        with self.assertRaisesRegex(RuntimeError, "versión publicada"):
            royalties_dashboard_bigquery(policy_document={}, project="test", dataset="analytics",
                catalog_state={"catalog_generation": "1", "ready": ready}, client=Client())

    def run_dashboard(self, client, *, basis="statement_period", all_months=False, limit=2):
        sql = dashboard_sql(project="test", dataset="analytics", period_basis=basis,
                            policy_document={}, refreshed_catalog=True)
        return query_rows(sql=sql, release_id="catalog-immutable", project="test", location="US",
            source="fuga", account="indyana_records", start_month=None, end_month=None,
            search_tokens=["mamiyosoyelth"], artist_scope_tokens=["allowed artist"],
            use_all_months=all_months, month_limit=limit, ranking_limit=10,
            maximum_bytes_billed=5_000_000_000, client=client)

    def test_sparse_statement_months_keep_options_and_skip_unneeded_history(self):
        client = PartitionClient({day(2025, 12): [day(2025, 12)], day(2026, 9): [day(2026, 9)],
                                  day(2026, 10): [], day(2026, 11): [day(2026, 11)]})
        rows = self.run_dashboard(client)
        self.assertNotIn((day(2025, 12), day(2025, 12)), client.scans)
        script, config = client.scripts[-1]
        self.assertEqual(len(client.scripts), 1)  # Reuse the known bounded partitions.
        selected = next(p.values for p in config.query_parameters if p.name == "selected_months")
        self.assertEqual(selected, [day(2026, 9), day(2026, 11)])
        self.assertEqual(script.count("\ntotals AS ("), 1)
        self.assertEqual(script.count("INSERT INTO dashboard_filtered"), 1)
        self.assertNotIn("ROUND(", script[:script.index("\ntotals AS (")])
        options = next(row for row in rows if row["section"] == "option_bounds")
        self.assertEqual(options["first_month"], day(2024, 1))
        self.assertEqual(options["last_month"], day(2026, 11))
        for sql, config in client.calls:
            params = {p.name: p for p in config.query_parameters}
            self.assertEqual(params["artist_scope_tokens"].values, ["allowed artist"])
            self.assertEqual(params["search_tokens"].values, ["mamiyosoyelth"])
            self.assertEqual(params["source"].value, "fuga")
            self.assertIn("release_id = @release_id", sql)

    def test_all_months_does_not_stop_after_the_first_matching_year(self):
        client = PartitionClient({day(2024, 12): [day(2024, 12)], day(2025, 12): [day(2025, 12)], day(2026, 10): [day(2026, 10)],
                                  day(2026, 11): [day(2026, 11)]})
        self.run_dashboard(client, all_months=True, limit=1)
        selected = next(p.values for p in client.scripts[-1][1].query_parameters if p.name == "selected_months")
        self.assertEqual(selected, [day(2024, 12), day(2025, 12), day(2026, 10), day(2026, 11)])

    def test_discovery_bisects_large_years_without_querying_every_month(self):
        client = PartitionClient({day(2026, m): [day(2026, m)] for m in range(1, 12)}, max_window_months=3)
        self.run_dashboard(client, limit=6)
        self.assertLess(len(client.scans), 8)
        selected = next(p.values for p in client.scripts[-1][1].query_parameters if p.name == "selected_months")
        self.assertEqual(selected, [day(2026, m) for m in range(6, 12)])
        self.assertEqual(len(client.scripts), 1)

    def test_consumption_months_search_every_statement_and_undated_income(self):
        client = PartitionClient({day(2025, 12): [day(2025, 12)], day(2026, 11): [day(2025, 1)]},
                                  undated=[day(2026, 2)])
        self.run_dashboard(client, basis="transaction_month", limit=1)
        self.assertIn((day(2025, 12), day(2025, 12)), client.scans)
        self.assertIn(None, client.scans)
        script, config = client.scripts[-1]
        self.assertIn("AND (statement_month IS NULL) AND", script)
        selected = next(p.values for p in config.query_parameters if p.name == "selected_months")
        self.assertEqual(selected, [day(2026, 2)])

    def test_unreadable_month_fails_instead_of_omitting_its_income(self):
        client = PartitionClient({day(2026, 11): [day(2026, 11)]}, deny_month=day(2026, 11))
        with self.assertRaises(InternalServerError):
            self.run_dashboard(client)
        self.assertFalse(client.scripts)

    def test_full_history_propagates_a_failed_partition_without_a_partial_total(self):
        client = PartitionClient({day(2025, 11): [day(2025, 11)], day(2026, 11): [day(2026, 11)]},
                                  deny_month=day(2025, 11))
        with self.assertRaises(InternalServerError):
            self.run_dashboard(client, all_months=True)
        self.assertFalse(client.scripts)

    def test_empty_match_keeps_options_and_returns_a_complete_empty_scope(self):
        client = PartitionClient({day(2026, 11): []})
        rows = self.run_dashboard(client)
        self.assertTrue(any(r["section"] == "option_pair" for r in rows))
        selected = next(p.values for p in client.scripts[-1][1].query_parameters if p.name == "selected_months")
        self.assertEqual(selected, [])
        self.assertIn("AND (FALSE) AND", client.scripts[-1][0])

    def test_timeout_cancels_the_query_and_preserves_the_byte_guard(self):
        job = Job(error=TimeoutError("deadline"))
        class Client:
            def query(self, sql, *, job_config, location):
                self.config = job_config
                return job
        client = Client()
        config = bigquery.QueryJobConfig(maximum_bytes_billed=5_000_000_000)
        with self.assertRaises(TimeoutError):
            _bounded_dashboard_result("SELECT 1", config, client, "US", time.monotonic() + 1)
        self.assertTrue(job.cancelled)
        self.assertEqual(client.config.maximum_bytes_billed, 5_000_000_000)
        self.assertLessEqual(int(client.config.job_timeout_ms), 1000)


if __name__ == "__main__":
    unittest.main()

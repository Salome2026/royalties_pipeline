"""Contractual PDF reads retain frozen financial scope under a bounded query budget."""
import copy
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from google.api_core.exceptions import Forbidden, InternalServerError
from google.cloud import bigquery

from app.catalog_refresh import pin_report_dashboard, dashboard_snapshot_table
from app.royalty_reports.contract_query import contract_income_rows, query_contract_income, PARTITION_SCOPE
from scripts.qa.qa_contractual_associations import request, snapshot, row, ISRC
from app.master_contract_associations import identity_evidence


class ContractIncomeBudgetTests(unittest.TestCase):
    release = "catalog-" + "a" * 24

    def test_new_request_pins_only_the_selected_validated_table(self):
        table = dashboard_snapshot_table("test", "dataset", self.release)
        ready = {"base_release_id": "release-a", "catalog_generation": "123",
                 "dashboard_release_id": self.release, "dashboard_table": table}
        manifest = {"release_id": "release-a", "objects": {"catalog_status.parquet": {"generation": 123}}}
        with patch("app.catalog_refresh.enabled", return_value=True), \
             patch("app.catalog_refresh.dashboard_state", return_value={"ready": ready}), \
             patch.dict("os.environ", {"VPO_BIGQUERY_PROJECT": "test", "VPO_BIGQUERY_DATASET": "dataset"}):
            pin_report_dashboard(manifest)
        self.assertEqual(manifest["catalog_dashboard"], {
            "release_id": self.release, "catalog_generation": "123", "table": table})
        ready["dashboard_table"] = "test.dataset.other_version"
        with patch("app.catalog_refresh.enabled", return_value=True), \
             patch("app.catalog_refresh.dashboard_state", return_value={"ready": ready}), \
             patch.dict("os.environ", {"VPO_BIGQUERY_PROJECT": "test", "VPO_BIGQUERY_DATASET": "dataset"}):
            with self.assertRaisesRegex(RuntimeError, "versión publicada"):
                pin_report_dashboard(manifest)

    def test_report_reads_pinned_table_without_resolving_live_state(self):
        table = dashboard_snapshot_table("test", "dataset", self.release)
        manifest = {"release_id": "release-a", "contract_snapshot": snapshot(),
                    "catalog_dashboard": {"release_id": self.release, "table": table}}
        original = copy.deepcopy(manifest)
        client = MagicMock()
        client.query.return_value.result.return_value = [row()]
        with patch("app.royalty_reports.contract_query.bigquery.Client", return_value=client), \
             patch.dict("os.environ", {"VPO_BIGQUERY_PROJECT": "test", "VPO_BIGQUERY_DATASET": "dataset"}), \
             patch("app.catalog_refresh.dashboard_state", side_effect=AssertionError("No live pointer")):
            result = query_contract_income(request(), manifest, {})
        self.assertEqual(result[0]["isrc"], ISRC)
        self.assertIn(f"FROM `{table}`", client.query.call_args.args[0])
        self.assertNotIn("royalty_catalog_dashboard`", client.query.call_args.args[0])
        self.assertEqual(client.query.call_args.kwargs["job_config"].maximum_bytes_billed, 5_000_000_000)
        self.assertEqual(manifest, original)
        manifest["catalog_dashboard"]["table"] = "test.dataset.other_version"
        with patch("app.royalty_reports.contract_query.bigquery.Client", return_value=client), \
             patch.dict("os.environ", {"VPO_BIGQUERY_PROJECT": "test", "VPO_BIGQUERY_DATASET": "dataset"}):
            with self.assertRaisesRegex(ValueError, "versión congelada"):
                query_contract_income(request(), manifest, {})

    def partitioned_client(self, *, failure=None):
        rows = [{"statement_month": "2026-01", "amount_usd": 100., "units": 7., "raw_rows": 9},
                {"statement_month": "2026-02", "amount_usd": -5., "units": 3., "raw_rows": 2},
                {"statement_month": None, "amount_usd": 2., "units": 1., "raw_rows": 1}]
        calls = []

        def query(sql, job_config):
            self.assertEqual(job_config.maximum_bytes_billed, 5_000_000_000)
            calls.append(sql)
            if "INFORMATION_SCHEMA.PARTITIONS" in sql:
                values = [{"partition_id": value} for value in ["20260101", "20260201", "__NULL__"]]
            elif "statement_month IS NULL" in sql:
                values = [rows[2]]
            elif "BETWEEN DATE '2026-01-01' AND DATE '2026-01-01'" in sql:
                values = [rows[0]]
            elif "BETWEEN DATE '2026-02-01' AND DATE '2026-02-01'" in sql:
                if failure:
                    raise failure
                values = [rows[1]]
            else:
                raise InternalServerError("Query exceeded limit for bytes billed")
            return SimpleNamespace(result=lambda **kwargs: values)
        return SimpleNamespace(query=query), rows, calls

    def test_old_request_reads_every_partition_before_returning_negative_and_undated_income(self):
        client, expected, calls = self.partitioned_client()
        sql = f"SELECT * FROM `test.dataset.history` WHERE release_id=@release_id {PARTITION_SCOPE}"
        params = [bigquery.ScalarQueryParameter("release_id", "STRING", "frozen-old-release")]
        result = contract_income_rows(client, sql, params, "test.dataset.history", 5_000_000_000)
        self.assertEqual(result, [expected[2], expected[0], expected[1]])
        self.assertEqual(sum(r["amount_usd"] for r in result), 97)
        self.assertEqual(sum(r["units"] for r in result), 11)
        self.assertEqual(sum(r["raw_rows"] for r in result), 12)
        self.assertTrue(all("release_id=@release_id" in sql for sql in calls if "SELECT *" in sql))

    def test_unreadable_partition_never_returns_partial_income(self):
        client, _, _ = self.partitioned_client(failure=InternalServerError("Query exceeded limit for bytes billed"))
        with self.assertRaises(InternalServerError):
            contract_income_rows(client, "SELECT * WHERE TRUE " + PARTITION_SCOPE, [], "test.dataset.history", 5_000_000_000)

    def test_permission_failures_are_not_reinterpreted_as_budget_failures(self):
        client = MagicMock()
        client.query.side_effect = Forbidden("Access denied")
        with self.assertRaises(Forbidden):
            contract_income_rows(client, "SELECT * " + PARTITION_SCOPE, [], "test.dataset.history", 5_000_000_000)
        self.assertEqual(client.query.call_count, 1)

    def test_partition_inventory_preserves_monthly_bounds_and_rejects_unknown_partitions(self):
        client, _, calls = self.partitioned_client()
        params = [bigquery.ScalarQueryParameter("start_month", "DATE", date(2026, 2, 1))]
        # The SQL retains the original temporal predicates, including their NULL semantics.
        sql = "SELECT * WHERE (@start_month IS NULL OR statement_month>=@start_month) " + PARTITION_SCOPE
        contract_income_rows(client, sql, params, "test.dataset.history", 5_000_000_000)
        self.assertFalse(any("2026-01-01' AND DATE '2026-01-01" in sql for sql in calls))
        bad = SimpleNamespace(query=lambda *args, **kwargs: SimpleNamespace(result=lambda **kwargs: [{"partition_id": "__UNPARTITIONED__"}]))
        attempts = iter([InternalServerError("Query exceeded limit for bytes billed"), None])
        def query(*args, **kwargs):
            error = next(attempts)
            if error: raise error
            return bad.query(*args, **kwargs)
        with self.assertRaisesRegex(RuntimeError, "inventario"):
            contract_income_rows(SimpleNamespace(query=query), sql, params, "test.dataset.history", 5_000_000_000)

    def test_association_review_preserves_shared_and_undated_evidence_across_windows(self):
        calls = []
        def query(sql, job_config, location):
            self.assertEqual(job_config.maximum_bytes_billed, 5_000_000_000)
            params = {p.name: p for p in job_config.query_parameters}
            self.assertEqual(params['release_id'].value, 'frozen-release')
            calls.append((sql, params))
            if 'SELECT DISTINCT DATE_TRUNC(statement_month' in sql:
                values = [{'month': date(2025, 12, 1)}, {'month': date(2026, 1, 1)}]
            elif 'window_start' not in params and 'statement_month IS NULL' not in sql:
                raise InternalServerError('Query exceeded limit for bytes billed: 5000000000')
            elif 'SELECT DISTINCT c.kind, c.value' in sql:
                # The seed only exists in 2025. Its other occurrences must still
                # be read in 2026 and in the undated partition.
                values = [{'kind': 'VIDEO', 'value': 'shared-video', 'scope_source': '', 'scope_account': ''}] if params.get('window_start') and params['window_start'].value.year == 2025 else []
            else:
                seeds = params['seed_codes'].values
                normalized = [tuple(p.struct_values[n] for n in ('kind','value','scope_source','scope_account')) for p in seeds]
                self.assertIn(('VIDEO','shared-video','',''), normalized)
                self.assertIn(('TRACK','saved-track','fuga','account'), normalized)
                self.assertIn(('UPC','catalog-upc','',''), normalized)
                undated = 'statement_month IS NULL' in sql
                old = not undated and params['window_start'].value.year == 2025
                values = [{'kind':'VIDEO','code':'shared-video','source':'fuga','account':'account',
                    'isrcs':['first-isrc'] if old else ['other-isrc'] if not undated else [],
                    'titles':['old title'] if old else ['new title'], 'artists':['Artist'],
                    'content_origins':['UGC / Content ID'] if old else ['Official'],
                    'source_contexts':['old'] if old else ['new'], 'only_ugc_rows':old,
                    'has_identified_rows':not undated, 'has_unassigned_rows':undated,
                    'native_ada_product':False}]
            return SimpleNamespace(result=lambda **kwargs: values)
        seeds={'isrcs':[ISRC], 'upcs':['catalog-upc'], 'videos':[],
               'saved_codes':[('TRACK','saved-track','fuga','account')]}
        rows=identity_evidence('',{},client=SimpleNamespace(query=query),release_id='frozen-release',_review_seeds=seeds)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['isrcs'],['first-isrc','other-isrc'])
        self.assertEqual(rows[0]['titles'],['new title','old title'])
        self.assertEqual(rows[0]['content_origins'],['Official','UGC / Content ID'])
        self.assertFalse(rows[0]['only_ugc_rows'])
        self.assertTrue(rows[0]['has_identified_rows'])
        self.assertTrue(rows[0]['has_unassigned_rows'])
        self.assertEqual(rows[0]['source_contexts'],['new','old'])
        self.assertTrue(any('s.statement_month IS NULL' in sql for sql,_ in calls))
        self.assertTrue(any('c.statement_month IS NULL' in sql for sql,_ in calls))

    def test_association_review_does_not_hide_permission_or_partition_failures(self):
        client=MagicMock();client.query.side_effect=Forbidden('Access denied')
        with self.assertRaises(Forbidden):identity_evidence(ISRC,{},client=client,release_id='release')
        self.assertEqual(client.query.call_count,1)
        with patch('app.master_contract_associations._partitioned_identity_evidence',side_effect=Forbidden('Unreadable month')):
            client.query.side_effect=InternalServerError('Query exceeded limit for bytes billed: 5000000000')
            with self.assertRaisesRegex(Forbidden,'Unreadable month'):
                identity_evidence(ISRC,{},client=client,release_id='release')


if __name__ == "__main__":
    unittest.main()

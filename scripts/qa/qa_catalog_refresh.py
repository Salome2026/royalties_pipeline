import tempfile
import json
import shutil
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import polars as pl

from app.catalog_refresh import (select_dashboard_release, snapshot_id, receive_change_event,
    dashboard_snapshot_table, verify_dashboard_metrics, publish_dashboard_snapshot,
    ensure_ready_dashboard_snapshot, verify_dashboard_rows)
from google.api_core.exceptions import NotFound, InternalServerError
from fastapi import HTTPException
from app import vpo_corp_api as api


class CatalogRefreshTests(unittest.TestCase):
    def test_snapshot_requires_every_financial_quantity_to_match(self):
        expected = (2, 25.25, 7, 11)
        actual = {"row_count": 2, "amount": 25.25, "units": 7, "raw_rows": 11}
        verify_dashboard_metrics(actual, expected)
        for key in actual:
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                verify_dashboard_metrics({**actual, key: actual[key] + 1}, expected)
        with self.assertRaises(ValueError):
            dashboard_snapshot_table("test", "dataset", "not-an-immutable-release")

    def test_snapshot_load_is_immutable_and_partitioned(self):
        class Job:
            def __init__(self, rows=()): self.rows = rows
            def result(self): return self.rows
        class Client:
            def __init__(self): self.loaded = False; self.loads = []
            def get_table(self, table):
                if not self.loaded: raise NotFound("missing")
                return SimpleNamespace(expires=None)
            def load_table_from_file(self, stream, table, **kwargs):
                self.loaded = True
                self.loads.append((stream.read(), table, kwargs["job_config"]))
                return Job()
            def query(self, sql, **kwargs):
                self.config = kwargs["job_config"]
                return Job([{"row_count": 2, "amount": 25.25, "units": 7, "raw_rows": 11}])
        with tempfile.TemporaryDirectory() as directory:
            prepared = Path(directory) / "ready.parquet"
            prepared.write_bytes(b"immutable prepared input")
            client = Client()
            for _ in range(2):
                table = publish_dashboard_snapshot(client, prepared, "catalog-" + "a" * 24,
                    project="test", dataset="dataset", location="US", expected=(2, 25.25, 7, 11))
            self.assertEqual(len(client.loads), 1)
            self.assertEqual(client.loads[0][1], table)
            config = client.loads[0][2]
            self.assertEqual(config.write_disposition, "WRITE_EMPTY")
            self.assertEqual(config.time_partitioning.field, "statement_month")
            self.assertEqual(client.config.maximum_bytes_billed, 5_000_000_000)

    def test_ready_backfill_pins_source_and_pointer_without_contract_writes(self):
        refresh = "catalog-" + "a" * 24
        ready = {"base_release_id": "base", "catalog_generation": "1", "dashboard_release_id": refresh,
                 "summary_object": "immutable/dashboard.parquet", "summary_generation": "7", "rows": 2}
        audited = []
        class Pointer:
            generation = "42"
            def reload(self): pass
            def download_as_bytes(self, **kwargs):
                assert kwargs["if_generation_match"] == 42
                return json.dumps(ready).encode()
            def upload_from_string(self, content, **kwargs):
                assert audited and kwargs["if_generation_match"] == 42
                self.saved = json.loads(content)
        pointer = Pointer()
        class Bucket:
            def blob(self, name, **kwargs):
                if name.endswith("catalog_dashboard_ready.json"): return pointer
                assert name == ready["summary_object"] and kwargs["generation"] == 7
                return SimpleNamespace(download_to_filename=lambda target: shutil.copyfile(source, target))
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.parquet"
            pl.DataFrame({"amount_usd": [30.25, -5.0], "units": [3, 4], "raw_rows": [5, 6]}).write_parquet(source)
            with patch.dict("os.environ", {"GCS_BUCKET": "test", "GCS_PREFIX": "marts", "VPO_BIGQUERY_DATASET": "dataset"}), \
                 patch("scripts.load_bigquery_release.build_dashboard", side_effect=lambda s, t, r: shutil.copyfile(s, t)), \
                 patch("app.catalog_refresh.checked_dashboard_metrics", return_value={"row_count": 2, "amount": 25.25, "units": 7, "raw_rows": 11}), \
                 patch("app.catalog_refresh.publish_dashboard_snapshot") as publish, \
                 patch("app.catalog_refresh.verify_dashboard_rows", side_effect=lambda *args: audited.append(True)), \
                 patch("app.operational_db.operational_connect", side_effect=AssertionError("Contract storage must not be opened")):
                result = ensure_ready_dashboard_snapshot(client=SimpleNamespace(bucket=lambda _: Bucket()), bq=SimpleNamespace(project="test"))
            self.assertEqual({k: result[k] for k in ready}, ready)
            self.assertEqual(result["dashboard_table"], dashboard_snapshot_table("test", "dataset", refresh))
            self.assertEqual(pointer.saved, result)
            self.assertEqual(publish.call_args.kwargs["expected"], (2, 25.25, 7, 11))

    def test_detail_audit_detects_changes_with_equal_money_and_counts(self):
        class Job:
            def __init__(self, rows): self.rows = rows
            def result(self): return self.rows
        class Client:
            def get_table(self, name):
                return SimpleNamespace(schema=[SimpleNamespace(name="amount_usd", field_type="FLOAT")])
            def query(self, sql, **kwargs):
                assert kwargs["job_config"].maximum_bytes_billed == 5_000_000_000
                if "SELECT DISTINCT statement_month" in sql:
                    return Job([{"statement_month": date(2026, 1, 1)}, {"statement_month": date(2026, 11, 1)}])
                if "2026-01-01' AND DATE '2026-11-01" in sql:
                    raise InternalServerError("Query exceeded limit for bytes billed")
                return Job([{"side": "historical", "row_count": 1, "hash_xor": 2, "hash_sum": 2},
                            {"side": "snapshot", "row_count": 1, "hash_xor": 3, "hash_sum": 3}])
        with self.assertRaisesRegex(RuntimeError, "detalle publicado"):
            verify_dashboard_rows(Client(), "old", "new", "catalog-" + "a" * 24, "US")

    def test_durable_event_authentication_and_redelivery(self):
        environment = {"VPO_CATALOG_EVENT_AUDIENCE": "https://api/catalog/refresh-event",
                       "VPO_CATALOG_EVENT_SERVICE_ACCOUNT": "worker@example.test", "GCS_BUCKET": "bucket", "GCS_PREFIX": "marts"}
        payload = {"message": {"attributes": {"bucketId": "bucket", "eventType": "OBJECT_FINALIZE", "objectId": "marts/catalog_status.parquet"}}}
        with patch.dict("os.environ", environment), \
             patch("google.oauth2.id_token.verify_oauth2_token", return_value={"email": "worker@example.test", "email_verified": True}), \
             patch("app.catalog_refresh.launch_refresh", return_value="operations/test") as launch:
            with self.assertRaises(HTTPException) as caught:
                receive_change_event(payload, None)
            self.assertEqual(caught.exception.status_code, 401)
            launch.assert_not_called()
            self.assertTrue(receive_change_event(payload, "Bearer test")["queued"])
            launch.side_effect = RuntimeError("temporary outage")
            with self.assertRaises(HTTPException) as caught:
                receive_change_event(payload, "Bearer test")
            self.assertEqual(caught.exception.status_code, 503)

    def test_ready_requires_exact_catalog_generation_and_base_release(self):
        ready = {"base_release_id": "base", "catalog_generation": "123", "dashboard_release_id": "snapshot"}
        self.assertEqual(select_dashboard_release("base", {"catalog_generation": "123", "ready": ready}), ("snapshot", "ready"))
        self.assertEqual(select_dashboard_release("base", {"catalog_generation": "124", "ready": ready}), ("snapshot", "pending"))
        self.assertEqual(select_dashboard_release("new-base", {"catalog_generation": "123", "ready": ready}), ("new-base", "pending"))

    def test_snapshot_identity_covers_both_inputs(self):
        self.assertEqual(snapshot_id("base", "1"), snapshot_id("base", "1"))
        self.assertNotEqual(snapshot_id("base", "1"), snapshot_id("base", "2"))
        self.assertNotEqual(snapshot_id("base", "1"), snapshot_id("new-base", "1"))

    def test_full_source_restores_inactive_income_and_preserves_other_track(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.parquet"
            catalog = root / "catalog.parquet"
            status = root / "status.parquet"
            rows = [{"source": "test", "account": "test", "revenue_basis": "generation",
                     "statement_period": "2026-01", "transaction_month": "2025-12",
                     "amount_usd": amount, "units": 1, "asset_isrc": isrc,
                     "track_statement_style": title, "artist_statement_style": "Artist",
                     "dsp_normalized": "Spotify", "monetization_normalized": "streaming",
                     "content_origin_normalized": "official", "classification_status": "classified",
                     "store_report_label": "Spotify"}
                    for isrc, title, amount in [("ARAAA2600001", "Boxindanga", 25.25), ("ARAAA2600002", "Other", 10.50)]]
            pl.DataFrame(rows).write_parquet(source)
            pl.DataFrame({"catalog_key": ["ISRC:ARAAA2600001", "ISRC:ARAAA2600002"],
                          "asset_isrc": ["ARAAA2600001", "ARAAA2600002"]}).write_parquet(catalog)
            with patch.dict("os.environ", {"VPO_CATALOG_STATUS_PATH": str(status), "VPO_CATALOG_MASTER_PATH": str(catalog)}), \
                 patch.object(api, "BASE", root), \
                 patch("scripts.lib.catalog_report_filter.load_distributor_policy_document", return_value={"entries": [{"source": "test", "account": "test", "sheet_rules": {"": {"catalog_view": True, "statement_view": True, "revenue_basis": "generation"}}}]}), \
                 patch("lib.catalog_report_filter.load_distributor_policy_document", return_value={"entries": [{"source": "test", "account": "test", "sheet_rules": {"": {"catalog_view": True, "statement_view": True, "revenue_basis": "generation"}}}]}):
                for active, expected in [(False, 10.50), (True, 35.75), (False, 10.50)]:
                    pl.DataFrame({"catalog_key": ["ISRC:ARAAA2600001"], "active": [active],
                                  "include_in_reports": [active]}).write_parquet(status)
                    result = api.build_royalties_dashboard_summary_mart(source, refresh_cache=True,
                        output_path=root / "summary.parquet", partition_large_input=False)
                    self.assertAlmostEqual(pl.read_parquet(result)["amount_usd"].sum(), expected)
                    # The bounded-memory path must retain the same governance,
                    # money, quantities and classifications as the single scan.
                    multi = pl.concat([pl.DataFrame(rows), pl.DataFrame(rows).with_columns(
                        pl.lit('2026-02').alias('statement_period'),
                        (-pl.col('amount_usd')).alias('amount_usd'),
                        pl.lit(7, dtype=pl.Int64).alias('units'))])
                    multi.with_columns(pl.lit('unrelated payload').alias('unrelated_native_field')).write_parquet(source)
                    direct = api.build_royalties_dashboard_summary_mart(source, refresh_cache=True,
                        output_path=root / 'direct.parquet', partition_large_input=False)
                    partitioned = api.build_partitioned_royalties_dashboard_summary_mart(source, root / 'partitioned.parquet')
                    left, right = pl.read_parquet(direct), pl.read_parquet(partitioned)
                    self.assertEqual(left.columns, right.columns)
                    self.assertEqual(sorted(left.rows()), sorted(right.rows()))
                    pl.DataFrame(rows).write_parquet(source)


if __name__ == "__main__":
    unittest.main()

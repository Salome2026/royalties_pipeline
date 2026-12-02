"""Contract change lifecycle. PostgreSQL checks use session-local tables only.

Set VPO_QA_POSTGRES_CONTRACT_CHANGES=1 with the normal operational connection
settings to exercise real transactions. No public contract or decision is written.
"""
from contextlib import contextmanager
from copy import deepcopy
import os
import unittest
from unittest.mock import patch

import polars as pl

from app import master_contract_changes as changes
from app.master_contracts import read_split, save_split
from app.operational_db import operational_connect, close_operational_db_pool
from app.royalty_reports.contract_snapshot import stored_contracts
from app.royalty_reports.contractual import analyze_contractual_income

ISRC = "ARDL12600001"


def split():
    allocation = {"principal": "Artista", "principal_percent": 70, "indyana_percent": None,
                  "participants": [], "apply_guest_contracts": False, "principal_rule": {"treatment": "direct"}}
    return {**allocation, "agreement_confirmed": True, "notes": "Aprobado", "master_type": "distribution",
            "agreements": [{"id": "principal", "label": "Acuerdo", "commercialization": "distribution",
                "allocation_model": "pools", "owners": [], "company_name": "Indyana", "master_pool_percent": 30,
                "effective_from": "2025-01-01", "effective_until": None, "allocation": allocation}]}


class ScopeTests(unittest.TestCase):
    def test_no_sqlite_or_other_workspace_fallback(self):
        with patch.object(changes, "is_postgres_connection", return_value=False):
            with self.assertRaisesRegex(ValueError, "Cloud SQL Postgres"):
                changes.ensure_schema(None)
        with patch.object(changes, "is_postgres_connection", return_value=True), patch.object(changes, "is_wml", return_value=True):
            with self.assertRaisesRegex(ValueError, "catálogo habitual"):
                changes.ensure_schema(None)


@unittest.skipUnless(os.environ.get("VPO_QA_POSTGRES_CONTRACT_CHANGES") == "1", "Requires explicit PostgreSQL QA configuration")
class PostgresLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.scope = operational_connect(); self.conn = self.scope.__enter__()
        self.addCleanup(self.cleanup_connection)
        for name in ("master_contract_splits", "master_contract_split_history"):
            self.conn.execute(f"CREATE TEMP TABLE {name} (LIKE public.{name} INCLUDING ALL) ON COMMIT DROP")
        schema = "isrc TEXT PRIMARY KEY, base_version INTEGER NOT NULL, payload_json TEXT NOT NULL, version INTEGER NOT NULL, status TEXT NOT NULL, updated_by TEXT NOT NULL, updated_at TEXT NOT NULL"
        self.conn.execute(f"CREATE TEMP TABLE master_contract_change_drafts ({schema}) ON COMMIT DROP")
        self.conn.execute("CREATE TEMP TABLE master_contract_change_history (isrc TEXT, base_version INTEGER, payload_json TEXT, version INTEGER, status TEXT, updated_by TEXT, updated_at TEXT, PRIMARY KEY (isrc, version)) ON COMMIT DROP")
        self.original = save_split(self.conn, ISRC, split(), closed=True, future_reports_selected=False, expected_version=0, actor="qa")

    def cleanup_connection(self):
        self.conn.rollback()  # All test rows, DDL and history are session-local and rolled back.
        self.scope.__exit__(None, None, None)

    def proposal(self):
        proposed = deepcopy(self.original["split"])
        proposed["notes"] = "Propuesta"
        proposed["agreements"][0]["master_pool_percent"] = 20
        proposed["agreements"][0]["allocation"]["principal_percent"] = 80
        return proposed

    def save_change(self, **kwargs):
        return changes.save_change(self.conn, ISRC, self.proposal(), base_version=1,
            expected_version=kwargs.get("expected_version", 0), actor="qa")

    def test_save_resume_discard_preserves_approved_snapshot_and_money(self):
        before = stored_contracts(self.conn)
        snapshot = {"as_of": "2026-12-02", "contracts": before, "artists": ["Artista"], "catalog": [{"isrc": ISRC, "title": "Ejemplo"}], "associations": {"included": {}, "excluded": {}}}
        income = [{"isrc": ISRC, "statement_month": "2026-06", "source": "fuga", "account": "indy", "amount_usd": 100, "units": 10, "raw_rows": 2}]
        financial = analyze_contractual_income(snapshot, income)
        change = self.save_change()
        self.assertEqual(stored_contracts(self.conn), before)
        self.assertEqual(changes.read_change(self.conn, ISRC), change)
        self.assertEqual(financial, analyze_contractual_income({**snapshot, "contracts": stored_contracts(self.conn)}, income))
        self.assertEqual({r["artist"]: r["amount"] for r in financial["recipients"]}, {"Indyana": 30, "Artista": 70})
        changes.finish_change(self.conn, ISRC, expected_version=1, actor="qa", status="discarded")
        self.assertEqual(stored_contracts(self.conn), before)
        restarted = self.save_change(expected_version=2)
        self.assertEqual(restarted["version"], 3)
        self.assertEqual(self.conn.execute("SELECT count(*) AS n FROM master_contract_change_history").fetchone()["n"], 3)

    def test_stale_proposals_and_two_editors_cannot_overwrite(self):
        self.save_change()
        with self.assertRaisesRegex(ValueError, "cambió desde"):
            self.save_change()
        self.assertEqual(changes.read_change(self.conn, ISRC)["version"], 1)
        save_split(self.conn, ISRC, self.original["split"], closed=True, future_reports_selected=False, expected_version=1, actor="other")
        with self.assertRaisesRegex(ValueError, "aprobada cambió"):
            changes.check_change(self.conn, ISRC, base_version=2, expected_version=1)

    def test_edit_permission_can_prepare_but_guest_percentages_block_approval(self):
        from app import vpo_corp_api as api
        proposed = self.proposal()
        proposed["agreements"][0]["allocation"].update(principal_percent=None,
            participants=[{"artist": "Invitado", "percent": None, "internal_contract_indyana_percent": None}])
        with self.api_context(approve=False):
            change = api.put_master_contract_change(ISRC, api.MasterContractChangeRequest(
                split=proposed, base_version=1, expected_version=0))
        self.assertEqual(change["status"], "pending")
        self.assertEqual(read_split(self.conn, ISRC), self.original)
        with self.api_context():
            with self.assertRaises(api.HTTPException):
                api.put_master_contract(ISRC, api.MasterContractSaveRequest(split=proposed, closed=True,
                    expected_version=1, change_draft_version=1))
        self.assertEqual(read_split(self.conn, ISRC), self.original)

    def api_context(self, *, approve=True, pending_codes=False):
        from app import vpo_corp_api as api
        @contextmanager
        def connection():
            with self.conn.transaction():
                yield self.conn
        def permission(conn, user, action):
            if action == "approve" and not approve:
                raise api.HTTPException(status_code=403, detail="Sin permiso para aprobar")
            return "qa"
        class Cache:
            def status(self): return {"active_release_id": "qa"}
        from contextlib import ExitStack
        stack = ExitStack()
        for name, value in {"operational_connect": connection, "require_api_key": lambda key: None,
            "require_master_contract_user": permission, "master_contract_catalog": lambda **kw: pl.DataFrame({"asset_isrc": [ISRC]}),
            "read_contract_association_claims": lambda conn: {}, "master_contract_associations": lambda *args: [],
            "save_association_review": lambda *args: {}, "mart_release_cache": lambda: Cache()}.items():
            stack.enter_context(patch.object(api, name, value))
        stack.enter_context(patch("app.master_contract_review.ensure_schema", lambda conn: None))
        if pending_codes:
            def reject(*args): raise ValueError("Hay códigos por validar")
            stack.enter_context(patch.object(api, "validate_contract_association_closure", reject))
        return stack

    def test_existing_approval_endpoint_keeps_closed_and_applies_atomically(self):
        from app import vpo_corp_api as api
        self.save_change()
        with self.api_context():
            saved = api.put_master_contract(ISRC, api.MasterContractSaveRequest(split=self.proposal(), closed=True,
                expected_version=1, change_draft_version=1))
        self.assertTrue(saved["closed"])
        self.assertEqual(saved["version"], 2)
        self.assertEqual(saved["contract_change"]["status"], "applied")
        self.assertEqual(read_split(self.conn, ISRC)["split"]["agreements"][0]["master_pool_percent"], 20)
        self.assertEqual(self.conn.execute("SELECT count(*) AS n FROM master_contract_split_history").fetchone()["n"], 2)

    def test_pending_codes_or_missing_approval_permission_keep_base_unchanged(self):
        from app import vpo_corp_api as api
        self.save_change()
        for options, status in [({"approve": False}, 403), ({"pending_codes": True}, 400)]:
            with self.api_context(**options):
                with self.assertRaises(api.HTTPException) as caught:
                    api.put_master_contract(ISRC, api.MasterContractSaveRequest(split=self.proposal(), closed=True,
                        expected_version=1, change_draft_version=1))
            self.assertEqual(caught.exception.status_code, status)
            self.assertEqual(read_split(self.conn, ISRC), self.original)
            self.assertEqual(changes.read_change(self.conn, ISRC)["status"], "pending")

    def test_failure_after_approved_write_rolls_back_both_stores(self):
        from app import vpo_corp_api as api
        self.save_change()
        with self.api_context(), patch.object(changes, "finish_change", side_effect=ValueError("Fallo de prueba")):
            with self.assertRaises(api.HTTPException):
                api.put_master_contract(ISRC, api.MasterContractSaveRequest(split=self.proposal(), closed=True,
                    expected_version=1, change_draft_version=1))
        self.assertEqual(read_split(self.conn, ISRC), self.original)
        self.assertEqual(changes.read_change(self.conn, ISRC)["status"], "pending")


if __name__ == "__main__":
    try:
        unittest.main()
    finally:
        close_operational_db_pool()

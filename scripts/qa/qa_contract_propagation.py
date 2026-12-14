"""Linked contract updates. No live statements or database required."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import date
import json
import unittest
from unittest.mock import patch

from app import vpo_corp_api as api
from app import distribution_contracts as store
from app.contract_propagation import revise
from app.master_contracts import validate_split
from app.royalty_reports.contractual import allocation_rows
from scripts.qa.qa_distribution_contracts import PersistenceFixture


class ContractUpdates(unittest.TestCase):
    def setUp(self):
        self.old = dict(label="Sello", company_name="Indyana", master_pool_percent=30)
        self.new = dict(self.old, number=10010, version=2, master_pool_percent=20)
        self.a = dict(id="a", commercialization="distribution", allocation_model="pools",
                      distribution_contract_number=10010, distribution_contract_version=1,
                      effective_from_history=True, company_name="Indyana", master_pool_percent=30,
                      allocation=dict(principal="Sol", principal_percent=70,
                                      participants=[dict(artist="Invitado", percent=0)]))
        self.s = dict(principal="Sol", agreements=[self.a], agreement_confirmed=True)

    def test_month(self):
        original = deepcopy(self.s)
        result = revise(self.s, self.new, lambda _: self.old, date(2024, 3, 1))
        validate_split(result, True, False)
        before, after = result["agreements"]
        self.assertEqual(before["effective_until"], "2024-02-29")
        self.assertEqual(after["effective_from"], "2024-03-01")
        self.assertEqual(after["allocation"]["participants"], self.a["allocation"]["participants"])
        self.assertEqual(self.s, original)
        self.assertEqual([next(r["percent"] for r in allocation_rows(a, result) if r["artist"] == "Sol")
                          for a in (before, after)], [70, 80])
        self.a["effective_until"] = "2024-02"
        self.assertIsNone(revise(self.s, self.new, lambda _: self.old, date(2024, 3, 1)))

    def test_exceptions(self):
        self.a["allocation"]["participants"][0]["percent"] = 5
        with self.assertRaisesRegex(ValueError, "personalizadas"):
            revise(self.s, self.new, lambda _: self.old)
        self.new["source_accounts"] = [{"source":"FUGA", "account":"A"}]
        with self.assertRaisesRegex(ValueError, "alcance"):
            revise(self.s, self.new, lambda _: self.old)

    def test_master_and_beneficiaries(self):
        self.a.pop("distribution_contract_number")
        self.a.pop("distribution_contract_version")
        self.a.update(commercialization="master", owners=[dict(name="Indyana", percent=100)],
                      contract_number=10010, contract_version=1, owner_split_mode="percent", contract_kind="simple")
        old = dict(agreement=deepcopy(self.a))
        new = dict(template_type="artist", number=10010, version=2, artist_name="Sol", agreement=deepcopy(self.a))
        new["agreement"]["master_pool_percent"] = 50
        new["agreement"]["allocation"]["principal_percent"] = 50
        result = revise(self.s, new, lambda _: old)
        validate_split(result, True, False)
        self.assertEqual(result["agreements"][0]["allocation"]["principal_percent"], 50)
        rule = dict(treatment="artist_contract", contract_number=10011, contract_version=1, contract_artist="Sol")
        self.a["allocation"]["principal_rule"] = rule
        template = dict(template_type="artist_beneficiaries", number=10011, version=2, artist_name="Sol",
                        beneficiaries=[dict(name="Sol", percent=80), dict(name="Indyana", percent=20)])
        result = revise(self.s, template, lambda _: None)
        validate_split(result, True, False)
        a = result["agreements"][0]
        self.assertEqual(a["contract_version"], 1)
        self.assertEqual(a["allocation"]["principal_rule"]["beneficiaries"], template["beneficiaries"])

    def test_preview_rollback_and_confirm(self):
        fixture = PersistenceFixture()
        self.addCleanup(fixture.conn.close)
        sql = fixture.execute
        def execute(query, params=()):
            if "pg_advisory" in query:
                return sql("SELECT 1")
            return sql(query.replace("::text", "").replace("::jsonb", "").replace("%s", "?"), params)
        fixture.execute = execute
        @contextmanager
        def connection():
            with fixture.conn:
                yield fixture
        fixture.conn.executescript("""
            CREATE TABLE master_contract_splits(isrc, payload_json, version, is_closed);
            CREATE TABLE master_contract_change_drafts(isrc, status);
            CREATE TABLE master_contract_association_reviews(isrc, pending_json);
        """)
        with (patch.object(api, "operational_connect", connection),
              patch.object(api, "require_api_key"), patch.object(api, "require_master_contract_user", return_value="tester"),
              patch.object(store, "is_postgres_connection", return_value=True),
              patch.object(store, "db_sql", side_effect=lambda c, q: q),
              patch("app.master_contract_changes.ensure_schema"), patch("app.master_contract_review.ensure_schema"),
              patch("app.contract_propagation.save_split") as save):
            store.save_distribution_contract(fixture, self.old, number=None, expected_version=0, actor="tester")
            for code in ("A", "B"):
                sql("INSERT INTO master_contract_splits VALUES (?, ?, 1, 1)", (code, json.dumps(self.s)))
            sql("INSERT INTO master_contract_change_drafts VALUES ('B','pending')")
            fixture.conn.commit()
            request = api.ContractPropagationRequest(contract=dict(self.new, expected_version=1), mode="history")
            with patch.object(api, "require_master_contract_user", side_effect=["tester", api.HTTPException(403)]) as access:
                with self.assertRaises(api.HTTPException) as denied:
                    api.update_linked_contracts(request)
                self.assertEqual(denied.exception.status_code, 403)
                access.assert_called_with(fixture, "tester", "approve")
            preview = api.update_linked_contracts(request)["preview"]
            self.assertEqual((preview["count"], preview["skipped"]), (1, 1))
            self.assertEqual(store.list_distribution_contracts(fixture)[0]["version"], 1)
            save.assert_not_called()
            request.token = "0" * 64
            with self.assertRaises(api.HTTPException):
                api.update_linked_contracts(request)
            save.assert_not_called()
            request.token = preview["token"]
            self.assertEqual(api.update_linked_contracts(request)["version"], 2)
            self.assertEqual(save.call_count, 1)
            self.assertTrue(save.call_args.kwargs["closed"])


if __name__ == "__main__":
    unittest.main()

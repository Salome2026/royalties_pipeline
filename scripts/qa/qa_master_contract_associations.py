from __future__ import annotations

import unittest
from contextlib import ExitStack
from copy import deepcopy
import json
from pathlib import Path
import tempfile
from unittest.mock import MagicMock, patch
import polars as pl

# Initialize the existing test policy context before the API adds scripts/ to sys.path.
from scripts.lib.catalog_report_filter import apply_report_net_personalization  # noqa: F401
from app.master_contract_associations import candidates, identity_evidence, preserve_choices, validate_choices
from app import vpo_corp_api as api
from app import master_contracts

ISRC = "ARDL12600006"
OTHER = "BK4DA2659368"


def evidence(kind="UPC", code="8721466047355", **kwargs):
    return {"kind": kind, "code": code, "source": "soundon", "account": "soundon",
            "isrcs": [ISRC], "titles": ["Tema"], "artists": ["Artista"], "native_ada_product": False, **kwargs}


def choice(item, included=True):
    return {key: item[key] for key in ("key", "evidence_signature")} | {"included": included}


class ContractAssociationTests(unittest.TestCase):
    def items(self, rows=None, overrides=None, aliases=None, claims=None):
        return candidates(ISRC, rows or [evidence()],
                          aliases if aliases is not None else {"UPC:8721466047355": f"ISRC:{ISRC}"},
                          overrides or [], claims or {})

    def test_exact_unique_upc_automatic_without_mutating_evidence(self):
        row = evidence()
        item = self.items([row])[0]
        self.assertTrue(item["automatic"])
        self.assertTrue(item["included"])
        self.assertEqual(item["status"], "automatic")
        self.assertNotIn("included", row)

    def test_video_unique_and_platform_id_scoped(self):
        rows = [evidence("VIDEO", "abcdefghijk"), evidence("TRACK", "123"),
                evidence("TRACK", "123", account="other", isrcs=[OTHER])]
        items = self.items(rows, aliases={"VIDEO:abcdefghijk": f"ISRC:{ISRC}"})
        included = [item for item in items if item["included"]]
        self.assertEqual(len(included), 2)
        self.assertEqual([item["status"] for item in items if item["account"] == "other"], ["blocked"])

    def test_identified_ugc_is_reference_without_changing_decisions_or_signatures(self):
        row = evidence("VIDEO", "abcdefghijk")
        alias = {"VIDEO:abcdefghijk": f"ISRC:{ISRC}"}
        before = self.items([row], aliases=alias)[0]
        after = self.items([{**row, "content_origins": ["UGC / Content ID"], "only_ugc_rows": True,
                             "has_identified_rows": True, "has_unassigned_rows": False}], aliases=alias)[0]
        self.assertEqual(after["reference_group"], "ugc")
        fields = {"reference_group", "content_origins"}
        self.assertEqual({k: v for k, v in before.items() if k not in fields},
                         {k: v for k, v in after.items() if k not in fields})

    def test_ugc_missing_isrc_mixed_or_unknown_origin_stays_important(self):
        row = evidence("VIDEO", "abcdefghijk", content_origins=["UGC / Content ID"],
                       only_ugc_rows=True, has_identified_rows=True, has_unassigned_rows=False)
        for changes in [{"has_unassigned_rows": True}, {"has_identified_rows": False},
                        {"only_ugc_rows": False}, {"only_ugc_rows": None},
                        {"kind": "UPC"}, {"kind": "TRACK"}]:
            with self.subTest(changes=changes):
                self.assertEqual(self.items([{**row, **changes}])[0]["reference_group"], "associated")

    def test_shared_ugc_keeps_all_isrcs_and_remains_blocked(self):
        row = evidence("VIDEO", "abcdefghijk", isrcs=[ISRC, OTHER],
                       content_origins=["UGC / Content ID"], only_ugc_rows=True,
                       has_identified_rows=True, has_unassigned_rows=False)
        item = self.items([row], aliases={})[0]
        self.assertEqual(item["reference_group"], "ugc")
        self.assertEqual(item["status"], "blocked")
        self.assertEqual(item["isrcs"], sorted([ISRC, OTHER]))
        self.assertFalse(item["included"])

    def test_api_preserves_reference_metadata_when_overlaying_inference(self):
        catalog = pl.DataFrame({"asset_isrc": [ISRC], "upcs": ["8721466047355"], "video_ids": ["abcdefghijk"]})
        exact = evidence("VIDEO", "abcdefghijk", content_origins=["UGC / Content ID"],
                         only_ugc_rows=True, has_identified_rows=True, has_unassigned_rows=False)
        inferred = evidence("VIDEO", "abcdefghijk", inferred_isrcs=[ISRC], inference_status="strong",
                            inference_signature="stable", inference_reason="Complete credits")
        with patch.object(api, "ensure_marts", return_value={api.CATALOG_MASTER_FILE: "catalog"}), \
             patch.object(api.pl, "read_parquet", return_value=catalog), \
             patch.object(api, "mart_release_cache") as cache, \
             patch.object(api, "published_unassigned_income", return_value=([], [inferred])), \
             patch.object(api, "contract_evidence", return_value=[inferred]), \
             patch.object(api, "contract_identity_evidence", return_value=[exact]), \
             patch.object(api, "catalog_alias_lookup", return_value=pl.DataFrame({
                 "alias_catalog_key": ["VIDEO:abcdefghijk"], "catalog_key": [f"ISRC:{ISRC}"]})):
            cache.return_value.status.return_value = {"active_release_id": "published"}
            item = api.master_contract_associations(ISRC, [], {})[0]
        self.assertEqual(item["reference_group"], "ugc")
        self.assertTrue(item["automatic"])
        self.assertFalse(item["requires_review"])

    def test_shared_upc_blocked_even_if_catalog_alias_points_to_target(self):
        rows = [evidence(), evidence(source="fuga", account="indyana_records", isrcs=[OTHER])]
        items = self.items(rows)
        self.assertTrue(all(not item["included"] and not item["selectable"] for item in items))
        self.assertTrue(all(item["isrcs"] == sorted([ISRC, OTHER]) for item in items))

    def test_catalog_without_unique_alias_requires_manual_confirmation(self):
        item = self.items(aliases={})[0]
        self.assertFalse(item["automatic"])
        self.assertEqual(item["status"], "pending")
        self.assertTrue(item["selectable"])
        selected = choice(item)
        validate_choices([selected], [], [item])
        confirmed = self.items(aliases={}, overrides=[selected])[0]
        self.assertEqual(confirmed["status"], "confirmed")

    def test_ada_native_product_never_allocated_to_track(self):
        item = self.items([evidence(source="ada", account="mawzrecords", isrcs=[], native_ada_product=True)])[0]
        self.assertEqual(item["status"], "blocked")
        self.assertIn("identidad e ingreso propios", item["reason"])
        with self.assertRaises(ValueError):
            validate_choices([choice(item)], [], [item])

    def test_separate_catalog_asset_not_merged(self):
        item = self.items(aliases={"UPC:8721466047355": "UPC:8721466047355"})[0]
        self.assertFalse(item["selectable"])

    def test_exclusion_persists_and_new_month_labels_do_not_invalidate_identity(self):
        item = self.items()[0]
        excluded = self.items([evidence(titles=["Other title"])], [choice(item, False)])[0]
        self.assertFalse(excluded["included"])
        self.assertEqual(excluded["status"], "excluded")
        self.assertEqual(item["evidence_signature"], excluded["evidence_signature"])

    def test_changed_evidence_suspends_old_confirmation(self):
        item = self.items(aliases={})[0]
        changed = self.items(aliases={}, overrides=[choice(item)], rows=[evidence(isrcs=[])])[0]
        self.assertFalse(changed["included"])
        self.assertEqual(changed["status"], "pending")
        with self.assertRaisesRegex(ValueError, "evidencia cambió"):
            validate_choices([choice(item)], [], [changed])

    def test_claimed_code_cannot_be_included_by_other_contract(self):
        item = self.items()[0]
        blocked = self.items(claims={item["key"]: OTHER})[0]
        self.assertFalse(blocked["selectable"])
        with self.assertRaisesRegex(ValueError, OTHER):
            validate_choices([choice(blocked)], [], [blocked])

    def test_forged_duplicate_choices_rejected(self):
        item = self.items()[0]
        with self.assertRaisesRegex(ValueError, "repetidos"):
            validate_choices([choice(item), choice(item)], [], [item])
        with self.assertRaisesRegex(ValueError, "no está disponible"):
            validate_choices([{**choice(item), "key": "fake"}], [], [item])

    def test_legacy_client_preserves_choices_and_explicit_empty_clears(self):
        choices = [choice(self.items()[0], False)]
        old = {"split": {"code_association_overrides": choices}}
        self.assertEqual(preserve_choices({"code_association_overrides": None}, old)["code_association_overrides"], choices)
        self.assertEqual(preserve_choices({"code_association_overrides": []}, old)["code_association_overrides"], [])
        self.assertNotIn("code_association_overrides", preserve_choices({"code_association_overrides": None}, None))

    def test_api_schema_roundtrip_keeps_choices(self):
        choices = [choice(self.items()[0], False)]
        request = api.MasterContractSaveRequest(split={"code_association_overrides": choices})
        self.assertEqual(request.split.model_dump()["code_association_overrides"],
                         [{**item, "manual": False, "text_reference": None} for item in choices])

    def test_parameterized_query_inspects_all_statements_without_financial_changes(self):
        client = MagicMock()
        client.query.return_value.result.side_effect = [[{"release_id": "published"}], [evidence()]]
        rows = identity_evidence(ISRC, {"upcs": "8721466047355", "video_ids": "abcdefghijk"}, client=client)
        self.assertEqual(rows[0]["code"], "8721466047355")
        sql = client.query.call_args.args[0]
        self.assertNotIn(ISRC, sql)
        self.assertNotIn("amount_usd", sql)
        self.assertNotIn("statement_month", sql)
        self.assertIn("JOIN seeds", sql)
        self.assertIn("content_origin", sql)
        self.assertIn("only_ugc_rows", sql)
        self.assertIn("has_unassigned_rows", sql)
        self.assertNotIn("LIMIT 3", sql)
        self.assertIn("ORDER BY NULLIF(c.title, '')", sql)
        self.assertIn("ORDER BY NULLIF(c.artist, '')", sql)
        config = client.query.call_args.kwargs["job_config"]
        self.assertEqual(config.maximum_bytes_billed, 5_000_000_000)
        self.assertEqual(config.query_parameters[0].value, "published")
        self.assertEqual(config.query_parameters[1].value, ISRC)
        self.assertIn("WHERE release_id = @release_id", sql)

    def test_get_associations_enforces_existing_permission_and_is_read_only(self):
        conn = MagicMock()
        with patch.object(api, "require_api_key"), patch.object(api, "operational_connect") as connect, \
             patch.object(api, "require_master_contract_user") as auth, patch.object(api, "read_split", return_value=None), \
             patch.object(api, "read_contract_association_claims", return_value={}), \
             patch.object(api, "read_contract_association_choices", return_value={}), \
             patch.object(api, "master_contract_associated_income", return_value={}), \
             patch.object(api, "master_contract_income_baseline", return_value=pl.DataFrame({"asset_isrc": [ISRC], "amount_usd": [100.0]})), \
             patch.object(api, "master_contract_statement_income", return_value=[]), \
             patch.object(api, "master_contract_associations", return_value=self.items()):
            connect.return_value.__enter__.return_value = conn
            result = api.get_master_contract_associations(ISRC, "key", "reader")
            auth.assert_called_once_with(conn, "reader", "access")
            conn.execute.assert_not_called()
            self.assertTrue(result["reports_effective"])

    def test_choice_saved_in_same_postgres_payload_and_history(self):
        conn = MagicMock()
        conn.execute.return_value.rowcount = 1
        choices = [choice(self.items()[0], False)]
        split = {"principal": "Artist", "code_association_overrides": choices}
        with patch.object(master_contracts, "is_postgres_connection", return_value=True), \
             patch.object(master_contracts, "ensure_sqlite_tables"), \
             patch.object(master_contracts, "db_sql", side_effect=lambda _, sql: sql):
            result = master_contracts.save_split(conn, ISRC, split, closed=False,
                                                future_reports_selected=False, expected_version=1, actor="tester")
        self.assertEqual(result["split"]["code_association_overrides"], choices)
        self.assertEqual(result["version"], 2)
        self.assertEqual(len(conn.execute.call_args_list), 2)
        update, history = conn.execute.call_args_list
        self.assertIn("master_contract_split_history", history.args[0])
        self.assertEqual(update.args[1][0], history.args[1][2])

    def test_new_metadata_has_no_sqlite_write_path(self):
        with patch.object(master_contracts, "is_postgres_connection", return_value=False):
            with self.assertRaisesRegex(ValueError, "exclusivamente Cloud SQL"):
                master_contracts.save_split(MagicMock(), ISRC, {"code_association_overrides": [choice(self.items()[0])]},
                                            closed=False, future_reports_selected=False, expected_version=0, actor="tester")

    def test_put_preserves_older_client_choices_without_identity_query(self):
        conn = MagicMock()
        saved = {"split": {"code_association_overrides": [choice(self.items()[0], False)]}, "version": 2, "closed": False, "future_reports_selected": False}
        request = api.MasterContractSaveRequest(split={"principal": "Artista"}, expected_version=2)
        with patch.object(api, "require_api_key"), patch.object(api, "operational_connect") as connect, \
             patch.object(api, "require_master_contract_user", return_value="editor"), \
             patch.object(api, "master_contract_catalog") as catalog, patch.object(api, "read_split", return_value=saved), \
             patch.object(api, "save_split", return_value={}) as save, patch.object(api, "master_contract_associations") as verify:
            connect.return_value.__enter__.return_value = conn
            catalog.return_value.filter.return_value.is_empty.return_value = False
            api.put_master_contract(ISRC, request, "key", "editor")
            self.assertEqual(save.call_args.args[2]["code_association_overrides"], saved["split"]["code_association_overrides"])
            verify.assert_not_called()

    def test_put_rechecks_new_choices_under_global_lock_and_approval(self):
        conn = MagicMock()
        item = self.items()[0]
        request = api.MasterContractSaveRequest(split={"code_association_overrides": [choice(item)]}, expected_version=1, closed=True)
        with patch.object(api, "require_api_key"), patch.object(api, "operational_connect") as connect, \
             patch.object(api, "require_master_contract_user", return_value="editor") as auth, \
             patch.object(api, "master_contract_catalog") as catalog, \
             patch.object(api, "read_split", return_value={"split": {}, "version": 1, "closed": True}), \
             patch.object(api, "is_postgres_connection", return_value=True), patch.object(api, "db_sql", side_effect=lambda _, sql: sql), \
             patch.object(api, "read_contract_association_claims", return_value={}), \
             patch.object(api, "master_contract_associations", return_value=[item]) as verify, \
             patch("app.master_contract_review.ensure_schema"), patch.object(api, "save_association_review", return_value={}), \
             patch.object(api, "save_split", return_value={"version": 2}):
            connect.return_value.__enter__.return_value = conn
            catalog.return_value.filter.return_value.is_empty.return_value = False
            api.put_master_contract(ISRC, request, "key", "editor")
            self.assertEqual(auth.call_args_list[1].args[2], "approve")
            self.assertIn("pg_advisory_xact_lock", conn.execute.call_args.args[0])
            verify.assert_called_once()


class ContractAssociationReleaseTests(unittest.TestCase):
    """Exercise the real alias resolver and closing endpoint across cold/warm contexts."""

    def setUp(self):
        from lib.product_income import FILE
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.catalog_path = self.directory / api.CATALOG_MASTER_FILE
        self.upc = "8721466047355"
        self.catalog = pl.DataFrame({"asset_isrc": [ISRC, None],
            "catalog_key": ["ISRC:" + ISRC, "UPC:" + self.upc], "upcs": [self.upc, self.upc]})
        self.catalog.write_parquet(self.catalog_path)
        self.product = {"schema_version": 1, "scope": "regular", "rule": "product-income-equal-tracks-v1",
            "products": {"UPC:" + self.upc.zfill(14): {"status": "validated", "tracks": [{"isrc": ISRC, "position": 1}]}}}
        self.product_path = self.directory / FILE
        self.product_path.write_text(json.dumps(self.product), encoding="utf-8")
        self.paths = {api.CATALOG_MASTER_FILE: self.catalog_path, FILE: self.product_path}
        self.native = [evidence(source="onerpm", account="gusty_dj"), evidence(source="fuga", account="indyana_records")]
        stack = ExitStack(); self.addCleanup(stack.close)
        stack.enter_context(patch.object(api, "ensure_marts", side_effect=lambda **_: dict(self.paths)))
        cache = stack.enter_context(patch.object(api, "mart_release_cache"))
        cache.return_value.release_id_for.return_value = "file-release"
        cache.return_value.status.return_value = {"active_release_id": "another-active-release"}
        self.published = stack.enter_context(patch.object(api, "published_unassigned_income", return_value=([], [])))
        stack.enter_context(patch.object(api, "contract_evidence", return_value=[]))
        self.native_query = stack.enter_context(patch.object(api, "contract_identity_evidence", side_effect=lambda *_, **__: deepcopy(self.native)))

    def test_cold_warm_and_foreign_context_keep_same_displayed_and_closing_signatures(self):
        from lib.product_income import current_index, use_product_income
        foreign = deepcopy(self.product)
        foreign["products"]["UPC:" + self.upc.zfill(14)]["tracks"][0]["isrc"] = OTHER
        results = []
        for ambient in [None, foreign, None]:
            with use_product_income(ambient), patch.dict("os.environ", {"VPO_CATALOG_MASTER_PATH": str(self.directory / "unrelated" / "catalog_master.parquet")}):
                items = api.master_contract_associations(ISRC, [], {})
                self.assertTrue(all(item["automatic"] and item["included"] for item in items))
                decisions = [choice(item) for item in items]
                refreshed = api.master_contract_associations(ISRC, decisions, {})
                validate_choices(decisions, [], refreshed)
                from app.master_contract_associations import validate_closure
                validate_closure(refreshed, decisions)
                self.assertEqual(current_index(), ambient)
                results.append([item["evidence_signature"] for item in items])
        self.assertEqual(results[0], results[1]); self.assertEqual(results[1], results[2])
        self.assertTrue(all(call.kwargs["release_id"] == "file-release" for call in self.native_query.call_args_list))
        self.assertTrue(all(call.args == ("file-release",) for call in self.published.call_args_list))

    def test_old_release_does_not_inherit_product_from_ambient_or_adjacent_file(self):
        from lib.product_income import FILE, use_product_income
        del self.paths[FILE]
        with use_product_income(self.product):
            items = api.master_contract_associations(ISRC, [], {})
        self.assertTrue(all(not item["automatic"] for item in items))

    def test_missing_published_product_fails_verification_instead_of_showing_complete(self):
        self.product_path.unlink()
        with self.assertRaises(api.HTTPException) as error:
            api.master_contract_associations(ISRC, [], {})
        self.assertEqual(error.exception.status_code, 503)
        self.native_query.assert_not_called()

    def test_shared_product_is_still_blocked(self):
        self.product["products"]["UPC:" + self.upc.zfill(14)]["tracks"].append({"isrc": OTHER, "position": 2})
        self.product_path.write_text(json.dumps(self.product), encoding="utf-8")
        self.native = [dict(row, isrcs=[ISRC, OTHER]) for row in self.native]
        items = api.master_contract_associations(ISRC, [], {})
        self.assertTrue(all(not item["selectable"] and not item["included"] for item in items))

    def test_editor_read_and_close_accept_zero_guest_without_rewriting_saved_choices(self):
        from lib.product_income import use_product_income
        items = api.master_contract_associations(ISRC, [], {})
        decisions = [choice(item) for item in items]
        allocation = {"principal": "Gusty DJ", "principal_percent": 100, "indyana_percent": None,
            "apply_guest_contracts": False, "principal_rule": {"treatment": "direct"},
            "participants": [{"artist": "ECKO", "percent": 0, "internal_contract_indyana_percent": None, "rule": {"treatment": "direct"}}]}
        split = {**allocation, "agreement_confirmed": True, "has_contract": True, "master_type": "distribution",
            "code_association_overrides": decisions,
            "agreements": [{"id": "one", "label": "ONErpm", "commercialization": "distribution", "allocation_model": "pools",
                "master_pool_percent": 0, "company_name": "Indyana", "owners": [], "effective_from": None,
                "effective_from_history": True, "effective_until": None, "source_accounts": [{"source": "onerpm", "account": "gusty_dj"}],
                "allocation": allocation}]}
        previous = {"version": 2, "closed": False, "split": split}; original = deepcopy(previous)
        conn = MagicMock()
        def save(_conn, _isrc, payload, **options):
            master_contracts.validate_split(payload, options["closed"], False)
            return {"isrc": ISRC, "closed": options["closed"], "split": payload, "version": 3}
        with use_product_income(None), patch.object(api, "require_api_key"), \
                patch.object(api, "operational_connect") as connect, \
                patch.object(api, "require_master_contract_user", return_value="tester"), \
                patch.object(api, "master_contract_catalog", return_value=self.catalog), \
                patch.object(api, "read_split", return_value=previous), \
                patch.object(api, "read_contract_association_claims", return_value={}), \
                patch.object(api, "is_postgres_connection", return_value=True), \
                patch.object(api, "db_sql", side_effect=lambda _, sql: sql), \
                patch("app.master_contract_review.ensure_schema"), \
                patch.object(api, "save_association_review", return_value={}), \
                patch.object(api, "save_split", side_effect=save) as save_call:
            connect.return_value.__enter__.return_value = conn
            displayed = api.get_master_contract_associations(ISRC, "key", "tester", include_income=False)
            self.assertEqual(displayed["pending_codes"], [])
            request = api.MasterContractSaveRequest(split=split, closed=True, expected_version=2)
            result = api.put_master_contract(ISRC, request, "key", "tester")
        self.assertTrue(result["closed"])
        self.assertEqual(result["split"]["agreements"][0]["allocation"]["participants"][0]["percent"], 0)
        self.assertEqual(result["split"]["code_association_overrides"], decisions)
        self.assertEqual(save_call.call_args.kwargs["expected_version"], 2)
        self.assertEqual(previous, original)


if __name__ == "__main__":
    unittest.main()

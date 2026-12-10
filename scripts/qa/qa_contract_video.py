"""Exercise the standalone video endpoint's replay and scope protection."""
import hashlib
import json
import unittest
from contextlib import ExitStack, nullcontext
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from app import vpo_corp_api as api
from app.master_contract_associations import association_key


class VideoFileTests(unittest.TestCase):
    def test_retry_keeps_original_file_and_closed_terms(self):
        code = "xuFt1TBaO40"
        root = "VIDEO:" + code
        reference_id = hashlib.sha256(json.dumps(("VIDEO", code)).encode()).hexdigest()
        account = {"source": "onerpm", "account": "la_nueva_sangre"}
        request = api.CreateVideoFileRequest(code=code, source_accounts=[account])
        decisions = [{"key": association_key("VIDEO", code, **account), "included": True}]
        current = {}
        def save(conn, key, split, **kwargs):
            self.assertEqual(kwargs["expected_version"], 0)
            current[key] = {"split": split, "closed": False, "version": 1}
            return current[key]
        with ExitStack() as stack:
            for name, value in {
                "require_api_key": None, "is_wml": False, "is_postgres_connection": True,
                "operational_connect": nullcontext(MagicMock()), "require_master_contract_user": "qa",
                "db_sql": "SELECT 1", "prepare_unidentified_link": (
                    {"choices": decisions, "reference": {"title": "PERREO VIOLENTEKE"}}, None),
            }.items():
                stack.enter_context(patch.object(api, name, return_value=value))
            stack.enter_context(patch.object(api, "read_split", side_effect=lambda c, k: current.get(k)))
            writer = stack.enter_context(patch.object(api, "save_split", side_effect=save))
            result = api.create_unidentified_video_file(reference_id, request, "qa", "qa")
            self.assertEqual(result, {"isrc": root, "version": 1})
            current[root]["closed"] = True
            self.assertEqual(api.create_unidentified_video_file(reference_id, request, "qa", "qa"), result)
            other = api.CreateVideoFileRequest(code=code, source_accounts=[{"source": "fuga","account": "indyana_records"}])
            with self.assertRaises(HTTPException) as error:
                api.create_unidentified_video_file(reference_id, other, "qa", "qa")
            self.assertEqual(error.exception.status_code, 409)
            writer.assert_called_once()

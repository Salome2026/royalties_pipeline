"""Contract selection must reach the BigQuery source before any full-source transfer."""
from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
import unittest
from unittest.mock import patch

from google.cloud import bigquery

from app.royalty_reports.bigquery_backend.reader import contract_source_candidates, restrict_contract_source
from app.royalty_reports.bigquery_backend import runtime

A, B = 'ARDL12600001', 'ARDL12600002'


def snapshot():
    return {'schema_version': 2, 'isrcs': [A], 'agreements': [{'isrc': A, 'source_accounts': [{'source': 'onerpm', 'account': 'gusty_dj'}]}],
        'associations': {'included': {'["VIDEO","known-video","onerpm","gusty_dj"]': [A],
            '["TEXT","ref-code","onerpm","gusty_dj"]': [A], '["UPC","outside","fuga","indy"]': [B]}, 'excluded': {}}}


def selection():
    catalog = [{'catalog_key': 'ISRC:' + A, 'catalog_aliases': ['ISRC:' + B], 'isrcs': A + ' | ' + B}]
    products = {'products': {'UPC:00123456789012': {'status': 'validated', 'tracks': [{'isrc': A}, {'isrc': 'OTHER'}]},
        'UPC:00000000999999': {'status': 'pending', 'tracks': [{'isrc': A}]},
        'UPC:00000000888888': {'status': 'validated', 'tracks': [{'isrc': 'OTHER'}]}}}
    return contract_source_candidates(snapshot(), catalog, products)


def fields():
    return {'fields': [{'name': name, 'column': 'c' + str(index)} for index, name in enumerate(
        ['asset_isrc', 'source', 'account', 'video_id', 'product_upc'])]}


class ContractSourceTests(unittest.TestCase):
    def test_candidate_plan_retains_aliases_shared_products_and_text_without_other_contracts(self):
        original = snapshot(); before = deepcopy(original)
        plan = selection()
        self.assertEqual(plan['isrcs'], [A, B])
        self.assertEqual(plan['products'], ['UPC:00123456789012'])
        self.assertEqual(len(plan['associated_keys']), 2)
        self.assertEqual(plan['source_accounts'], [('onerpm', 'gusty_dj')])
        self.assertEqual(original, before)

    def test_source_query_intersects_existing_search_preserves_columns_and_sorts_only_selected_rows(self):
        original = 'SELECT * FROM source WHERE keyword=@keyword ORDER BY _origin_position'
        args = [bigquery.ScalarQueryParameter('keyword', 'STRING', 'artist')]
        sql, params = restrict_contract_source(original, args, fields(), selection())
        self.assertIn('SELECT * FROM (SELECT * FROM source WHERE keyword=@keyword)', sql)
        self.assertEqual(sql.count('ORDER BY _origin_position'), 1)
        self.assertIn('@contract_isrcs', sql)
        self.assertIn('@contract_associated_keys', sql)
        self.assertIn('@contract_products', sql)
        self.assertIn('@contract_source_0', sql)
        self.assertIn("k.kind = 'TEXT'", sql)
        self.assertEqual(params[0], args[0])
        self.assertEqual(len({p.name for p in params}), len(params))
        self.assertEqual(len(args), 1)

    def test_general_agreements_and_unknown_extension_fields_broaden_instead_of_losing_income(self):
        scope = snapshot(); scope['agreements'].append({'isrc': A})
        plan = contract_source_candidates(scope, [], {'products': {}})
        self.assertIsNone(plan['source_accounts'])
        manifest = fields(); manifest['fields'].append({'name': 'Asset ISRC', 'column': None})
        sql, params = restrict_contract_source('SELECT * FROM source ORDER BY _origin_position', [], manifest, plan)
        self.assertIn('WHERE (TRUE', sql)
        self.assertNotIn('@contract_source_0', sql)

    def test_ordinary_reports_keep_the_previous_query_exactly(self):
        sql = 'SELECT * FROM source ORDER BY _origin_position'; args = []
        self.assertEqual(restrict_contract_source(sql, args, fields(), None), (sql, args))
        self.assertIsNone(contract_source_candidates(None, [], {'products': {}}))

    def test_runtime_passes_frozen_contract_candidates_to_source_reader(self):
        with TemporaryDirectory() as temp:
            backend = object.__new__(runtime.BigQueryReportBackend)
            backend.root = Path(temp); backend.lock = Lock(); backend.cache_locks = {}; backend.publications = object(); backend.export_bucket = None
            backend.context = lambda *args: nullcontext()
            backend.source_contract_selection = lambda manifest, paths: selection()
            def read(*args, **kwargs):
                folder = args[5]; folder.mkdir(parents=True); target = folder / 'raw.parquet'; target.write_bytes(b'raw')
                return target
            def prepare(source, target, *args, **kwargs): target.write_bytes(b'prepared')
            params = dict(keywords=[], mode='any', source=None, account=None, start_month=None, end_month=None, period_basis='statement_period')
            with patch.object(runtime, 'read_source', side_effect=read) as reader, patch.object(runtime.report, 'prepare_keyword_source', side_effect=prepare), patch.object(runtime, 'read_dashgo_groups') as dashgo:
                backend.selection({'scope': 'regular'}, params, complete=False, manifest={'distribution_contract_filter': snapshot()}, paths={}, policy={})
            self.assertEqual(reader.call_args.kwargs['contract_selection'], selection())
            dashgo.assert_not_called()


if __name__ == '__main__': unittest.main()

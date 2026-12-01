"""One visible artist library, stable numbers, and unchanged existing economic records."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from app.distribution_contracts import (number_artist_contract, with_artist_contract_numbers,
    list_contract_templates, validate_distribution_references)
from app.master_contracts import list_artist_contracts
from app.royalty_reports.contract_filter import freeze_filter, require_filter
from scripts.qa import qa_distribution_contracts as distribution_qa
from scripts.qa.qa_contract_source_models import artist_agreement, state


class ArtistLibraryTests(unittest.TestCase):
    setUp = distribution_qa.DistributionContractTests.setUp

    def artists(self):
        schema = Path('database/migrations/015_master_artist_contracts.sql').read_text().split('INSERT INTO schema_migrations')[0]
        self.fixture.conn.executescript(schema + 'COMMIT;')
        self.fixture.execute('ALTER TABLE master_artist_contracts ADD COLUMN beneficiaries_json TEXT')
        records = []
        for name, beneficiaries in [('Aneley', [{'name': 'Indyana', 'percent': 70}, {'name': 'Aneley', 'percent': 30}]),
            ('G Sony', [{'name': 'Indyana', 'percent': 33.33}, {'name': 'G Sony', 'percent': 33.34}, {'name': 'Federico', 'percent': 33.33}])]:
            item = {'artist_key': name.lower(), 'artist_name': name, 'indyana_percent': beneficiaries[0]['percent'],
                'beneficiaries': beneficiaries, 'has_contract': True, 'effective_from': '2024-01',
                'is_project': False, 'is_active': True, 'notes': 'Existing note', 'version': 1,
                'updated_by': 'original', 'updated_at': '2024-01-01'}
            self.fixture.execute('INSERT INTO master_artist_contracts VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                (item['artist_key'], name, item['indyana_percent'], 1, item['effective_from'], 0, 1, item['notes'], 1,
                 item['updated_by'], item['updated_at'], json.dumps(beneficiaries)))
            self.fixture.execute('INSERT INTO master_artist_contract_history VALUES (?,?,?,?,?)',
                (item['artist_key'], 1, json.dumps(item), item['updated_by'], item['updated_at']))
            records.append(item)
        return records

    def test_numbering_is_idempotent_and_never_changes_artist_rows_or_history(self):
        artists = self.artists()
        before = [list(map(tuple, self.fixture.execute('SELECT * FROM ' + table).fetchall())) for table in
            ['master_artist_contracts', 'master_artist_contract_history']]
        numbers = [number_artist_contract(self.fixture, item, actor='tester') for item in artists]
        self.assertEqual(numbers, [10010, 10011])
        self.assertEqual([number_artist_contract(self.fixture, item, actor='tester') for item in artists], numbers)
        numbered = with_artist_contract_numbers(self.fixture, list_artist_contracts(self.fixture))
        for old, current in zip(artists, numbered):
            self.assertEqual({k: v for k, v in current.items() if k != 'number'}, old)
        after = [list(map(tuple, self.fixture.execute('SELECT * FROM ' + table).fetchall())) for table in
            ['master_artist_contracts', 'master_artist_contract_history']]
        self.assertEqual(before, after)
        templates = list_contract_templates(self.fixture)
        self.assertEqual(len(templates), 2)
        self.assertTrue(all('agreement' not in row and 'beneficiaries' not in row for row in templates))
        self.assertEqual(self.fixture.execute('SELECT last_number FROM master_distribution_contract_counter').fetchone()[0], 10011)

    def test_numbered_participation_uses_original_artist_history_and_rejects_changed_terms(self):
        artist = self.artists()[1]
        number = number_artist_contract(self.fixture, artist, actor='tester')
        agreement = artist_agreement()
        agreement['allocation'].update(principal='Otro', principal_percent=0, participants=[{'artist': 'G Sony', 'percent': 30,
            'rule': {'treatment': 'artist_contract', 'contract_number': number, 'contract_artist': 'G Sony',
                     'contract_version': 1, 'beneficiaries': deepcopy(artist['beneficiaries'])}}])
        validate_distribution_references(self.fixture, {'agreements': [agreement]})
        self.fixture.execute("UPDATE master_artist_contracts SET indyana_percent=50, version=2 WHERE artist_key='g sony'")
        validate_distribution_references(self.fixture, {'agreements': [agreement]})
        changed = deepcopy(agreement)
        changed['allocation']['participants'][0]['rule']['beneficiaries'][0]['percent'] += 1
        changed['allocation']['participants'][0]['rule']['beneficiaries'][1]['percent'] -= 1
        with self.assertRaises(ValueError): validate_distribution_references(self.fixture, {'agreements': [changed]})
        changed = deepcopy(agreement); changed['allocation']['participants'][0]['rule']['contract_version'] = 99
        with self.assertRaises(ValueError): validate_distribution_references(self.fixture, {'agreements': [changed]})

    def test_report_number_resolves_existing_artist_version_without_rewriting_saved_songs(self):
        artist = self.artists()[0]
        number = number_artist_contract(self.fixture, artist, actor='tester')
        agreement = artist_agreement()
        agreement['allocation']['principal'] = artist['artist_name']
        agreement['allocation']['principal_rule'] = {'treatment': 'artist_contract', 'contract_artist': artist['artist_name'],
            'contract_version': 1, 'beneficiaries': artist['beneficiaries']}
        saved = state([agreement]); original = deepcopy(saved)
        frozen = freeze_filter([number], list_contract_templates(self.fixture), saved)
        require_filter(frozen, [number], saved['release_id'])
        self.assertEqual(frozen['agreements'][0]['allocation']['principal_rule']['contract_number'], number)
        self.assertEqual(saved, original)
        self.assertEqual(len(frozen['agreements']), 1)
        agreement['allocation']['principal_rule'] = {'treatment': 'direct'}
        with self.assertRaises(ValueError): freeze_filter([number], list_contract_templates(self.fixture), saved)


if __name__ == '__main__': unittest.main()

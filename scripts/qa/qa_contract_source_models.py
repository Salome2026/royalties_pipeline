"""Contracts remains the editor; reusable terms and scopes preserve economic rows."""
from copy import deepcopy
import unittest
from unittest.mock import patch

import polars as pl

from app.artist_contract_models import propose_artist_model
from app.contract_scope import matches_income
from app.distribution_contracts import save_artist_template, validate_distribution_references, list_contract_templates, artist_template_beneficiaries
from app.master_contracts import suggested_split, validate_split
from app.royalty_reports.contractual import analyze_contractual_income
from app.royalty_reports.contract_filter import freeze_filter, filter_income, includes_income, require_filter, use_filter
from scripts.qa import qa_distribution_contracts as distribution_qa
from scripts.qa.qa_excel_contracts import row, evaluate, snapshot as excel_snapshot
from app.master_contract_associations import association_key

ISRC = "ARDL12600001"
ONE = [{"source": "onerpm", "account": "gusty_dj"}]
FUGA = [{"source": "fuga", "account": "indy"}]


def artist_agreement():
    return {"id": "artist", "label": "Artista", "commercialization": "master", "allocation_model": "pools",
        "contract_kind": "project", "master_pool_percent": 70, "owner_split_mode": "equal",
        "owners": [{"name": "Indyana", "percent": None}, {"name": "Gusty DJ", "percent": None}],
        "effective_from": "2026-01-01", "effective_until": None,
        "allocation": {"principal": "Gusty DJ", "principal_percent": 30, "participants": [],
                       "principal_rule": {"treatment": "direct"}, "apply_guest_contracts": False}}


def distribution(pair, pool, number):
    agreement = artist_agreement()
    agreement.update(id=str(number), commercialization="distribution", master_pool_percent=pool,
        company_name="Indyana", owners=[], source_accounts=pair,
        distribution_contract_number=number, distribution_contract_version=1)
    agreement["allocation"]["principal_percent"] = 100 - pool
    return agreement


def state(agreements):
    return {"as_of": "2026-11-30", "release_id": "test-release", "artists": ["Gusty DJ"],
        "catalog": [{"isrc": ISRC, "title": "Ejemplo"}], "contracts": [{"isrc": ISRC, "version": 1,
        "is_closed": True, "split": {"agreement_confirmed": True, "agreements": agreements}}],
        "associations": {"included": {}, "excluded": {}}}


def income(amount, source="onerpm", account="gusty_dj", month="2026-06"):
    return {"isrc": ISRC, "statement_month": month, "source": source, "account": account,
            "amount_usd": amount, "units": 7, "raw_rows": 2}


class SourceModelTests(unittest.TestCase):
    def test_new_fiche_does_not_infer_contractual_start_from_first_isrc_statement(self):
        proposed = suggested_split(['Gusty DJ'], first_statement_date='2025-12-01')
        self.assertIsNone(proposed['effective_from'])
        self.assertIsNone(proposed['agreements'][0]['effective_from'])
        self.assertFalse(proposed['agreements'][0].get('effective_from_history', False))

    def test_explicit_history_covers_earlier_income_and_keeps_accounts_and_end_date(self):
        one, fuga = distribution(ONE, 0, 10014), distribution(FUGA, 20, 10015)
        for agreement in [one, fuga]:
            agreement.update(effective_from=None, effective_from_history=True)
        saved = state([one, fuga]); before = deepcopy(saved)
        validate_split(saved['contracts'][0]['split'], True, False)
        movements = [income(100, month='2022-05'), income(100, month='2026-06'),
                     income(50, 'fuga', 'indy', '2025-10'), income(9, 'onerpm', 'other', '2022-05')]
        result = analyze_contractual_income(saved, movements)
        self.assertEqual({r['artist']: r['amount'] for r in result['recipients']}, {'Indyana': 10, 'Gusty DJ': 240})
        self.assertEqual(result['pending'], 9)
        selected = freeze_filter([10014, 10015], [{'number':10014}, {'number':10015}], saved)
        require_filter(selected, [10014, 10015], saved['release_id'])
        self.assertTrue(includes_income(selected, ISRC, movements[0]))
        frame = pl.DataFrame([{**m, 'asset_isrc':ISRC, 'catalog_key':'ISRC:'+ISRC,
                               'statement_period':m['statement_month']} for m in movements]).lazy()
        with use_filter(selected): self.assertEqual(filter_income(frame).collect()['amount_usd'].sum(), 250)
        excel = excel_snapshot(); excel['contracts'] = saved['contracts']
        _, values, _ = evaluate([row(source='onerpm', account='gusty_dj', statement_period='2022-05'),
                                  row(amount_usd=50, statement_period='2025-10')], excel)
        self.assertEqual(values[0]['Gusty DJ'][1], 140)
        from app import royalty_explorer as explorer
        from scripts.qa.qa_royalty_explorer import context
        ctx = context(); ctx['snapshot'] = saved
        _, rules, full = explorer.compiled_rules(ctx, 'Gusty DJ', restrict_tracks=False)
        self.assertTrue(all(rule['start'].isoformat() == '0001-01-01' for rule in rules))
        self.assertEqual(len(full[ISRC]), 2)
        fuga['effective_until'] = '2025-10'
        self.assertTrue(matches_income(fuga, income(50, 'fuga', 'indy', '2025-10'), '2026-12-03'))
        self.assertFalse(matches_income(fuga, income(50, 'fuga', 'indy', '2025-11'), '2026-12-03'))
        saved['contracts'][0]['split']['agreements'][1]['effective_until'] = None
        self.assertEqual(saved, before)

    def test_history_is_explicit_and_rejects_ambiguous_dates_and_overlaps(self):
        one = distribution(ONE, 0, 10014)
        one['effective_from'] = None
        self.assertFalse(matches_income(one, income(1, month='2022-05'), '2026-12-03'))
        with self.assertRaises(ValueError): validate_split(state([one])['contracts'][0]['split'], True, False)
        one['effective_from_history'] = True
        with self.assertRaisesRegex(ValueError, 'superponen'):
            validate_split(state([one, {**one, 'id':'duplicate'}])['contracts'][0]['split'], False, False)
        one['effective_from'] = '2022-05-01'
        with self.assertRaises(ValueError): validate_split(state([one])['contracts'][0]['split'], False, False)
        from app.vpo_corp_api import MasterAgreement
        self.assertTrue(MasterAgreement(**{**one, 'effective_from':None}).effective_from_history)

    def test_latest_gusty_examples_keep_distribution_separate_and_share_remaining_bags(self):
        historical = distribution(FUGA, 20, 10015)
        historical['allocation'].update(principal_percent=60, participants=[{'artist':'Invitado','percent':20,'rule':{'treatment':'direct'}}])
        result = analyze_contractual_income(state([historical]), [income(100,'fuga','indy')])
        self.assertEqual({r['artist']:r['amount'] for r in result['recipients']}, {'Indyana':20,'Gusty DJ':60,'Invitado':20})
        artist = artist_agreement()
        artist['allocation'].update(principal_percent=10, participants=[{'artist':'Invitado','percent':20,'rule':{'treatment':'direct'}}])
        result = analyze_contractual_income(state([artist]), [income(100)])
        self.assertEqual({r['artist']:r['amount'] for r in result['recipients']}, {'Indyana':35,'Gusty DJ':45,'Invitado':20})

    def test_old_work_two_simultaneous_sources_and_unknown_income_stays_pending(self):
        agreements = [distribution(ONE, 0, 10014), distribution(FUGA, 20, 10015)]
        saved = state(agreements)
        before = deepcopy(saved)
        validate_split(saved["contracts"][0]["split"], True, False)
        result = analyze_contractual_income(saved, [income(100), income(50, "fuga", "indy"), income(9, "onerpm", "other")])
        self.assertEqual({r["artist"]: r["amount"] for r in result["recipients"]}, {"Indyana": 10, "Gusty DJ": 140})
        self.assertEqual((result["total"], result["covered"], result["pending"], result["units"], result["raw_rows"]), (159, 150, 9, 21, 6))
        self.assertEqual(saved, before)
        self.assertIn("alcance", result["extra_codes"][0]["reason"])

    def test_new_artist_default_master_is_consolidated_and_guest_is_reviewed(self):
        agreement = artist_agreement()
        result = analyze_contractual_income(state([agreement]), [income(100)])
        self.assertEqual({r["artist"]: r["amount"] for r in result["recipients"]}, {"Indyana": 35, "Gusty DJ": 65})
        allocation = agreement["allocation"]
        allocation.update(principal_percent=20, participants=[{"artist": "Invitado", "percent": 10, "rule": {"treatment": "direct"}}])
        result = analyze_contractual_income(state([agreement]), [income(100)])
        self.assertEqual({r["artist"]: r["amount"] for r in result["recipients"]}, {"Indyana": 35, "Gusty DJ": 55, "Invitado": 10})
        allocation["participants"][0]["percent"] = None
        validate_split(state([agreement])["contracts"][0]["split"], False, False)
        with self.assertRaises(ValueError): validate_split(state([agreement])["contracts"][0]["split"], True, False)

    def test_equal_source_or_global_overlap_rejected_all_pairs_checked(self):
        one, fuga = distribution(ONE, 0, 10014), distribution(FUGA, 20, 10015)
        later_one = deepcopy(one); later_one.update(id="duplicate", effective_from="2026-05")
        for bad in [later_one, {**fuga, "id": "general", "source_accounts": None}]:
            with self.assertRaisesRegex(ValueError, "superponen"):
                validate_split(state([one, fuga, bad])["contracts"][0]["split"], True, False)
        for invalid in [[], ONE + ONE, [{"source": "onerpm", "account": ""}]]:
            with self.assertRaises(ValueError): validate_split(state([{**one, "source_accounts": invalid}])["contracts"][0]["split"], True, False)

    def test_negative_adjustments_and_cent_conservation(self):
        saved = state([distribution(ONE, 0, 10014), distribution(FUGA, 20, 10015)])
        for amount in [-100, 0, .01, 100.005]:
            result = analyze_contractual_income(saved, [income(amount), income(amount / 2, "fuga", "indy")])
            self.assertEqual(result["pending"], 0)
            self.assertAlmostEqual(sum(r["amount"] for r in result["recipients"]), result["total"], places=2)
        self.assertFalse(matches_income({**saved["contracts"][0]["split"]["agreements"][0], "effective_from": "2026-06-02"}, income(100), saved["as_of"]))

    def test_default_is_read_only_guests_pending_date_evidence_required(self):
        base = suggested_split(["Gusty DJ", "Invitado"], first_statement_date="2026-02-01")
        model = {"number": 10016, "version": 1, "template_type": "artist", "artist_name": "Gusty DJ",
                 "sublabel": "Actual", "is_default": True, "agreement": artist_agreement(), "catalog_from": "2026-01-01"}
        before = deepcopy((base, model))
        for released in [None, "2022-01-01", "bad"]:
            self.assertEqual(propose_artist_model(base, [model], ["Gusty DJ", "Invitado"], release_date=released), (base, None))
        proposed, evidence = propose_artist_model(base, [model], ["Gusty DJ", "Invitado"], release_date="2026-02-01")
        self.assertEqual(evidence["numbers"], [10016])
        self.assertFalse(proposed["agreement_confirmed"])
        self.assertIsNone(proposed["agreements"][0]["allocation"]["principal_percent"])
        self.assertIsNone(proposed["agreements"][0]["allocation"]["participants"][0]["percent"])
        self.assertEqual((base, model), before)
        # A migrated old work is not new merely because its FUGA income is recent.
        self.assertEqual(propose_artist_model(base, [model], ["Gusty DJ"], release_date="2022-01-01"), (base, None))
        base["participants"][0]["rule"] = {"treatment": "artist_contract", "contract_artist": "Invitado",
            "contract_version": 2, "beneficiaries": [{"name": "Indyana", "percent": 50}, {"name": "Invitado", "percent": 50}]}
        proposed, _ = propose_artist_model(base, [model], ["Gusty DJ", "Invitado"], release_date="2026-02-01")
        self.assertEqual(proposed["agreements"][0]["allocation"]["participants"][0]["rule"], base["participants"][0]["rule"])

    def test_excel_allocates_both_scopes_without_changing_detail_or_unknown_income(self):
        agreements = [distribution(ONE, 0, 10014), distribution(FUGA, 20, 10015)]
        saved = excel_snapshot()
        saved["contracts"] = state(agreements)["contracts"]
        data = [row(source="onerpm", account="gusty_dj"), row(amount_usd=50), row(account="other", amount_usd=9)]
        names, values, summary = evaluate(data, saved)
        self.assertEqual(summary["amount_usd"].sum(), 159)
        self.assertEqual(summary.height, 1)
        self.assertEqual(values[0]["Gusty DJ"][1], 140)
        self.assertEqual(values[0]["Indyana"][1], 10)
        self.assertEqual(sum(v[1] for v in values[0].values()), 150)
        self.assertIn("Gusty DJ", names)

    def test_filter_union_respects_scope_dates_both_readers_and_no_filter_unchanged(self):
        one = distribution(ONE, 0, 10014)
        fuga = distribution(FUGA, 20, 10015)
        fuga["effective_from"] = "2026-05"
        saved = state([one, fuga])
        templates = [{"number": 10014}, {"number": 10015}]
        data = [row(source="onerpm", account="gusty_dj"), row(amount_usd=50),
                row(statement_period="2026-04", amount_usd=13), row(account="other", amount_usd=9)]
        frame = pl.DataFrame(data).lazy().with_columns(pl.lit("ISRC:" + ISRC).alias("catalog_key"))
        self.assertEqual(filter_income(frame).collect().height, 4)
        for numbers, amounts in [([10014], [100]), ([10015], [50]), ([10014, 10015], [100, 50])]:
            selected = freeze_filter(numbers, templates, saved)
            require_filter(selected, numbers, saved["release_id"])
            with use_filter(selected): self.assertEqual(filter_income(frame).collect()["amount_usd"].to_list(), amounts)
            self.assertEqual([r["amount_usd"] for r in data if includes_income(selected, ISRC, r)], amounts)
        bad = freeze_filter([10014], templates, saved); bad.pop("agreements")
        with self.assertRaises(ValueError): require_filter(bad, [10014], saved["release_id"])
        # An unfinished agreement can be selected. Allocation remains independently pending.
        one["effective_from"] = None
        selected = freeze_filter([10014], templates, saved)
        self.assertTrue(includes_income(selected, ISRC, data[0]))
        with use_filter(selected): self.assertEqual(filter_income(frame).collect().height, 1)

    def test_dashboard_uses_same_two_scopes_and_keeps_unknown_income_pending(self):
        from app import royalty_explorer as explorer
        from scripts.qa.qa_royalty_explorer import context
        ctx = context()
        ctx["snapshot"] = state([distribution(ONE, 0, 10014), distribution(FUGA, 20, 10015)])
        tracks, rules, full = explorer.compiled_rules(ctx, "Gusty DJ", restrict_tracks=False)
        self.assertEqual(len(tracks), 1)
        self.assertEqual([(row["source"], row["account"], row["percent"]) for row in rules],
                         [("onerpm", "gusty_dj", 100), ("fuga", "indy", 80)])
        rows = [{"isrc": ISRC, "statement_month": "2026-06", "source": "onerpm", "account": "gusty_dj", "amount_usd": 100, "pending_reason": ""},
                {"isrc": ISRC, "statement_month": "2026-06", "source": "fuga", "account": "indy", "amount_usd": 50, "pending_reason": ""}]
        result = explorer.format_distribution(rows, full)
        self.assertEqual(result["amount_usd"], 150)
        # SQL must match source/account before aggregating distributions or amounts.
        sql, params, _ = explorer.base_query(ctx, {}, "Gusty DJ", measure="contractual", restricted=False,
            period_basis="statement_period", source=None, account=None, keyword="", start_month=None, end_month=None, drill={})
        self.assertIn("r.source=n.source AND r.account=n.account", sql)

    def test_artist_filter_freezes_versions_and_applies_to_associated_income_once(self):
        agreement = {**artist_agreement(), "contract_number": 10016, "contract_version": 2, "source_accounts": FUGA}
        saved = state([agreement])
        saved["associations"]["included"][association_key("VIDEO", "video-code1", "fuga", "indy")] = [ISRC]
        selected = freeze_filter([10016], [{"number": 10016, "template_type": "artist", "version": 2}], saved)
        agreement["master_pool_percent"] = 0
        self.assertEqual(selected["agreements"][0]["master_pool_percent"], 70)
        data = [row(catalog_key="ISRC:" + ISRC),
                row(asset_isrc=None, catalog_key="VIDEO:video-code1", video_id="video-code1", amount_usd=50),
                row(asset_isrc=None, catalog_key="VIDEO:video-code1", video_id="video-code1", account="other", amount_usd=19),
                row(asset_isrc="ARDL12600002", catalog_key="ISRC:ARDL12600002", video_id="video-code1", amount_usd=99)]
        with use_filter(selected):
            result = filter_income(pl.DataFrame(data).lazy()).collect()
        self.assertEqual(result["amount_usd"].to_list(), [100, 50])


class ArtistModelPersistenceTests(unittest.TestCase):
    setUp = distribution_qa.DistributionContractTests.setUp
    save = distribution_qa.DistributionContractTests.save

    def numbered_model(self, **patch_values):
        return save_artist_template(self.fixture, {'artist_name':'Gusty DJ','name':'Master y participaciones',
            'agreement':artist_agreement(), **patch_values}, number=None, expected_version=0, actor='tester')

    def participation_agreement(self, model):
        return {'id':'other','commercialization':'master','allocation_model':'pools','contract_kind':'project',
            'master_pool_percent':70,'owners':[{'name':'Indyana','percent':100}],'owner_split_mode':'percent',
            'effective_from':'2026-01-01','effective_until':None,
            'allocation':{'principal':'Otro artista','principal_percent':0,'participants':[{'artist':'Gusty DJ','percent':30,
                'rule':{'treatment':'artist_contract','contract_number':model['number'],'contract_version':model['version'],
                        'contract_artist':'Gusty DJ','beneficiaries':artist_template_beneficiaries(model)}}]}}

    def test_one_model_used_by_master_and_participation_without_duplicating_library(self):
        model = self.numbered_model()
        root = {**deepcopy(model['agreement']),'contract_number':model['number'],'contract_version':model['version'],'effective_from':'2026-01-01'}
        guest = self.participation_agreement(model)
        original = deepcopy(guest)
        for agreement in [root,guest]: validate_distribution_references(self.fixture, {'agreements':[agreement]})
        root_result=analyze_contractual_income(state([root]), [income(100)])
        guest_result=analyze_contractual_income(state([guest]), [income(100)])
        self.assertEqual({r['artist']:r['amount'] for r in root_result['recipients']}, {'Indyana':35,'Gusty DJ':65})
        self.assertEqual({r['artist']:r['amount'] for r in guest_result['recipients']}, {'Indyana':80.5,'Otro artista':0,'Gusty DJ':19.5})
        self.assertEqual(guest,original)
        self.assertEqual(len(list_contract_templates(self.fixture)),1)
        # Filtering by the artist's number also finds the theme using it in a participation.
        saved=state([guest]); selection=freeze_filter([model['number']],[model],saved)
        require_filter(selection,[model['number']],saved['release_id'])
        self.assertTrue(includes_income(selection,ISRC,income(100)))
        with use_filter(selection): self.assertEqual(filter_income(pl.DataFrame([row(catalog_key='ISRC:'+ISRC)]).lazy()).collect().height,1)

    def test_saved_participation_version_survives_library_edit(self):
        model=self.numbered_model()
        guest=self.participation_agreement(model)
        changed=artist_agreement();changed['master_pool_percent']=60;changed['allocation']['principal_percent']=40
        newer=save_artist_template(self.fixture,{'artist_name':'Gusty DJ','name':'Master y participaciones','agreement':changed},
            number=model['number'],expected_version=model['version'],actor='tester')
        self.assertEqual(newer['version'],2)
        validate_distribution_references(self.fixture,{'agreements':[guest]})
        self.assertEqual(guest['allocation']['participants'][0]['rule']['beneficiaries'],[{'name':'Indyana','percent':35},{'name':'Gusty DJ','percent':65}])

    def test_wrong_artist_scope_version_percentages_and_recursive_application_are_rejected(self):
        model=self.numbered_model(source_accounts=FUGA)
        valid=self.participation_agreement(model);valid['source_accounts']=FUGA
        validate_distribution_references(self.fixture,{'agreements':[valid]})
        bad=[]
        entry=deepcopy(valid);entry.pop('source_accounts');bad.append(entry)
        entry=deepcopy(valid);entry['source_accounts']=ONE;bad.append(entry)
        entry=deepcopy(valid);entry['allocation']['participants'][0]['artist']='Otro';bad.append(entry)
        entry=deepcopy(valid);entry['allocation']['participants'][0]['rule']['contract_version']=99;bad.append(entry)
        entry=deepcopy(valid);entry['allocation']['participants'][0]['rule']['beneficiaries'][0]['percent']=36;bad.append(entry)
        entry=deepcopy(valid);entry.update(contract_number=model['number'],contract_version=model['version']);bad.append(entry)
        for agreement in bad:
            with self.subTest(agreement=agreement),self.assertRaises(ValueError):
                validate_distribution_references(self.fixture,{'agreements':[agreement]})

    def test_artist_model_uses_same_numbering_versions_history_and_old_models_unchanged(self):
        old = self.save()
        terms = {"artist_name": "Gusty DJ", "name": "Master y participaciones", "agreement": artist_agreement(), "is_default": True}
        model = save_artist_template(self.fixture, terms, number=None, expected_version=0, actor="tester")
        self.assertEqual(model["number"], old["number"] + 1)
        self.assertEqual(list_contract_templates(self.fixture)[0], old)
        ref = {**artist_agreement(), "contract_number": model["number"], "contract_version": 1}
        validate_distribution_references(self.fixture, {"agreements": [ref]})
        changed = deepcopy(terms); changed["agreement"]["master_pool_percent"] = 60
        changed["agreement"]["allocation"]["principal_percent"] = 40
        newer = save_artist_template(self.fixture, changed, number=model["number"], expected_version=1, actor="tester")
        self.assertEqual(newer["version"], 2)
        validate_distribution_references(self.fixture, {"agreements": [ref]})
        with self.assertRaises(ValueError): save_artist_template(self.fixture, terms, number=model["number"], expected_version=1, actor="tester")
        with self.assertRaisesRegex(ValueError, "habitual"):
            save_artist_template(self.fixture, {**terms, "name": "Duplicado"}, number=None, expected_version=0, actor="tester")
        with self.assertRaises(ValueError):
            save_artist_template(self.fixture, terms, number=old["number"], expected_version=1, actor="tester")

    def test_model_api_retains_existing_permissions_and_rejects_partial_reference(self):
        from app import vpo_corp_api as api
        terms = {"artist_name": "Gusty DJ", "name": "Master y participaciones", "agreement": artist_agreement(), "source_accounts": FUGA}
        with patch.object(api, "require_api_key"), patch.object(api, "operational_connect") as connect, \
                patch.object(api, "require_master_contract_user", return_value="tester") as permission, \
                patch.object(api, "load_distributor_policy_document", return_value={"entries": FUGA}):
            connect.return_value.__enter__.return_value = self.fixture
            model = api.put_master_contract_artist_model(api.MasterArtistTemplateSaveRequest(**terms), x_vpo_username="tester")
            permission.assert_called_with(self.fixture, "tester", "edit")
            result = api.get_master_contract_templates(x_vpo_username="tester")
            permission.assert_called_with(self.fixture, "tester", "access")
        self.assertEqual(result["source_accounts"], FUGA)
        self.assertEqual(result["items"][0]["template_type"], "artist")
        self.assertEqual(model["agreement"]["source_accounts"], FUGA)
        self.assertIsNone(model["agreement"]["effective_from"])
        with self.assertRaisesRegex(ValueError, "completos"):
            validate_distribution_references(self.fixture, {"agreements": [{"contract_number": model["number"], "distribution_contract_version": 1}]})


if __name__ == "__main__": unittest.main()

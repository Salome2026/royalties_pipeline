import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import openpyxl
import polars as pl
from fastapi import HTTPException
from scripts.qa.qa_excel_contracts import canonical_functions, report, row, snapshot, ISRC
from app.royalty_reports.contract_filter import freeze_filter, use_filter
from app.royalty_reports.dj_plaga import BOX, DETAIL, SUMMARY, ANNEX, Settlement, box_rows
from app.royalty_reports.bigquery_backend.delivery import build_files
from app.royalty_reports.bigquery_backend.selection import write_selection
from lib.distributor_policy_store import use_distributor_policy_snapshot


class DjPlagaTest(unittest.TestCase):
    def test_params(self):
        scope = canonical_functions()
        model = scope["RoyaltyReportJobRequest"]
        canonical = scope["canonical_royalty_report_params"]
        args = dict(custom_template="dj_plaga", include_contracts=True, period_basis="statement_period",
                    detail_mode="full", raw_limit=0, distribution_contract_numbers=[10024, 10022, 10023])
        self.assertEqual(canonical(model(**args), {})["distribution_contract_numbers"], [10022, 10023, 10024])
        for change in [dict(distribution_contract_numbers=[]), dict(distribution_contract_numbers=[10019]),
                       dict(period_basis="transaction_month"), dict(include_contracts=False)]:
            with self.assertRaises(HTTPException):
                canonical(model(**{**args, **change}), {})

    def test_historical_and_adjustment(self):
        settlement = Settlement([10022, 10023], None, "2026-10")
        for n, src, acct, value, pct in [(10022, "onerpm", "la_nueva_sangre", 603, 1),
                                         (10023, "fuga", "indyana_records", 1000, .65),
                                         (10023, "fuga", "indyana_records", -100, .65)]:
            settlement.record(ISRC, dict(source=src, account=acct, amount_usd=value, statement_period="2026-07"),
                              dict(distribution_contract_number=n), {}, {"dj plaga": pct, "indyana": 1-pct})
        sheets = settlement.finish({})
        self.assertEqual(sheets[DETAIL]["Saldo Indyana USD"].sum(), -585)
        self.assertNotIn(ANNEX, sheets)

    def test_workbook(self):
        s = snapshot()
        split = s["contracts"][0]["split"]
        a = split["agreements"][0]
        a.update(contract_number=10024, contract_version=2, owners=[dict(name="Indyana", percent=100)],
                 owner_split_mode="percent")
        alloc = a["allocation"]
        alloc.update(principal="Dj Plaga", principal_percent=15, principal_rule={"treatment":"direct"},
                     participants=[dict(artist="Otro", percent=15, rule={"treatment":"direct"})])
        split.update(alloc)
        policy = {"schema_version":1, "policy_version":1, "entries":[dict(source=source, account=acct,
                  sheet_rules={"royalty_detail":dict(catalog_view=True, statement_view=True, revenue_basis="generation")})
                  for source, acct in [("onerpm","la_nueva_sangre"),("fuga","indy")]]}
        with TemporaryDirectory() as folder, patch.dict(os.environ, {"VPO_CATALOG_MASTER_PATH":folder+"/none",
             "VPO_CATALOG_STATUS_PATH":folder+"/status"}), use_distributor_policy_snapshot(policy):
            path = Path(folder)/"raw.parquet"
            def own(**kwargs):
                return row(source="onerpm",account="la_nueva_sangre",**kwargs)
            pl.DataFrame([own(amount_usd=1000.),row(amount_usd=1000.),own(asset_isrc=BOX,amount_usd=9000.),
                          own(statement_period="2026-07",amount_usd=999.),own(asset_isrc=BOX,statement_period="2026-07")]).write_parquet(path)
            box = box_rows(path, None, "2026-06")
            self.assertEqual(box, [("2026-06", 9000)])
            settlement = Settlement([10024],None,"2026-06",box)
            with use_filter(freeze_filter([10024],[{"number":10024}],s)):
                params = dict(keywords=[],mode="any",period_basis="statement_period",start_month=None,
                              end_month="2026-06",source=None,account=None)
                prepared = report.prepare_keyword_source(path, Path(folder)/"prepared.parquet", [], "any")
                spool = write_selection(report, prepared, params, Path(folder))
                tables = report.build_report_tables(**params,raw_limit=0,spooled_selection=spool,
                    detail_mode="full",standardized_path=prepared,contract_snapshot=s,settlement=settlement)
            data = settlement.finish(tables)
            self.assertAlmostEqual(data["resumen por tema"]["Ingresos USD"].sum(),2000)
            self.assertAlmostEqual(data[DETAIL]["Reserva terceros USD"].sum(),300)
            self.assertAlmostEqual(data[DETAIL]["Plaga a Indyana USD"].sum(),850)
            self.assertAlmostEqual(data[DETAIL]["Indyana a Plaga USD"].sum(),150)
            detail = data.pop("detalle")
            output = build_files(report,data,dict(keywords=["DJ Plaga"]),folder,detail=detail)
            wb = openpyxl.load_workbook(output["files"][0]["path"],data_only=True)
            self.assertEqual(wb.sheetnames[:2],[SUMMARY,DETAIL])
            self.assertEqual(wb[SUMMARY]["B3"].value,700)
            self.assertEqual(wb[ANNEX]["D2"].value,9000)
            for sheet, address in [(SUMMARY, "B3"), (DETAIL, "H2"), (DETAIL, "N2"), (ANNEX, "D2")]:
                self.assertEqual(wb[sheet][address].number_format, '#,##0.00;[Red](#,##0.00);0.00')
            wb.close()


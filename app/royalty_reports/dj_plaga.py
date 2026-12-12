"""Conciliación de cobranzas. Los importes proceden del reparto estándar, antes de redondear."""
from collections import defaultdict
from math import fsum, isclose

import pandas as pd
import polars as pl

from app.contract_scope import contract_numbers

BOX = "US7VG2597449"
LNS = ("onerpm", "la_nueva_sangre")
NUMBERS = {10022, 10023, 10024}
SUMMARY = "Cuenta corriente"
DETAIL = "Conciliación por tema"
ANNEX = "Boxindanga"
COLUMNS = ["Statement", "Contrato", "Tema", "Código de ficha", "Distribuidora", "Cuenta", "Cobró",
           "Neto USD", "Indyana USD", "Plaga USD", "Reserva terceros USD", "Plaga a Indyana USD",
           "Indyana a Plaga USD", "Saldo Indyana USD"]


def box_filter():
    return {"schema_version": 1, "isrcs": [BOX], "associations": {"included": {}, "excluded": {}}}


def box_rows(path, start, end):
    # Only native movements. Do not infer ownership from a title, artist or UPC.
    frame = pl.scan_parquet(path).filter(
        (pl.col("asset_isrc") == BOX) & (pl.col("source") == LNS[0]) & (pl.col("account") == LNS[1])
    ).with_columns(pl.col("statement_period").cast(pl.String).str.slice(0, 7).alias("month"))
    if start:
        frame = frame.filter(pl.col("month") >= start)
    if end:
        frame = frame.filter(pl.col("month") <= end)
    return frame.group_by("month").agg(pl.col("amount_usd").sum()).sort("month").collect().rows()


class Settlement:
    def __init__(self, numbers, start, end, box=None):
        self.numbers = set(numbers)
        if not self.numbers or not self.numbers <= NUMBERS:
            raise ValueError("Elegí al menos un contrato de DJ Plaga.")
        self.period = f"{start or 'Inicio'} a {end or 'último statement'}"
        self.box = box
        self.values = defaultdict(list)

    def record(self, root, piece, agreement, split, rates):
        numbers = contract_numbers(agreement, split) & self.numbers
        source, account = piece.get("source"), piece.get("account")
        if len(numbers) != 1 or not source or not account or root == BOX:
            raise ValueError(f"Revisá el contrato y la cuenta de {root} antes de conciliar.")
        if not isclose(fsum(rates.values()), 1, abs_tol=1e-6):
            raise ValueError(f"El reparto de {root} no completa el 100 %.")
        plaga = fsum(v for k, v in rates.items() if k.replace(" ", "") == "djplaga")
        indyana = rates.get("indyana", 0)
        others = fsum(v for k, v in rates.items() if k != "indyana" and k.replace(" ", "") != "djplaga")
        value = float(piece["amount_usd"] or 0)
        key = (piece["statement_period"], next(iter(numbers)), piece.get("title") or root, root, source, account)
        self.values[key].append((value, value * indyana, value * plaga, value * others))

    def finish(self, tables):
        rows = []
        for key, amounts in sorted(self.values.items()):
            net, indy, dj, reserve = map(fsum, zip(*amounts))
            own = key[-2:] == LNS
            due = indy + reserve if own else 0
            pay = 0 if own else dj
            rows.append([*key, "DJ Plaga" if own else "Indyana", net, indy, dj, reserve, due, pay, due - pay])
        detail = pd.DataFrame(rows, columns=COLUMNS)
        if "resumen por tema" in tables:
            expected = fsum(tables["resumen por tema"]["Ingresos USD"])
            if not isclose(expected, fsum(detail["Neto USD"]), abs_tol=1e-6):
                raise ValueError("El neto de la conciliación no coincide con el resumen por tema.")
        net, indy, dj, reserve, due, pay, balance = [fsum(detail[name]) for name in COLUMNS[7:]]
        def collected(col):
            return fsum(detail.loc[detail["Cobró"] == "DJ Plaga", col])
        if not isclose(net, indy + dj + reserve, abs_tol=1e-6) or not isclose(
                collected("Neto USD") - dj, balance, abs_tol=1e-6):
            raise ValueError("La conciliación de DJ Plaga no cierra con los importes del reparto.")
        direction = ("Sin saldo" if round(balance, 2) == 0 else
                     "DJ Plaga debe transferir a Indyana" if balance > 0 else "Indyana debe transferir a DJ Plaga")
        lines = [
            ("DJ Plaga", None, self.period + " · Statement · " + ", ".join(map(str, sorted(self.numbers)))),
            ("Saldo generado en el período", abs(balance), direction + ". No descuenta pagos anteriores."),
            ("Neto del reporte", net, "Excluye Boxindanga"),
            ("Cobrado por DJ Plaga", collected("Neto USD"), "ONErpm / La Nueva Sangre"),
            ("Cobrado por Indyana", net - collected("Neto USD"), "Todas las demás cuentas"),
            ("Regalías de Indyana", indy, "Según las fichas aplicadas"),
            ("Regalías de DJ Plaga", dj, "Según las fichas aplicadas"),
            ("Reserva total de terceros", reserve, "Incluye lo cobrado en ambas partes"),
            ("Indyana en cuenta de Plaga", collected("Indyana USD"), "Regalías propias de Indyana"),
            ("Reserva en cuenta de Plaga", collected("Reserva terceros USD"), "Indyana administra estos fondos"),
            ("Plaga a Indyana", due, "Incluye la reserva en cuenta de Plaga"),
            ("Indyana a Plaga", pay, "Solo la parte de Plaga cobrada por Indyana"),
            ("Saldo a favor de Indyana", balance, "Un importe negativo favorece a DJ Plaga"),
        ]
        if self.box is not None:
            lines.append(("Boxindanga · informativo", fsum(x[1] for x in self.box), "Fuera del saldo y del neto"))
            tables[ANNEX] = pd.DataFrame(
                [(m, BOX, "ONErpm / La Nueva Sangre", val, "Informativo · fuera del saldo") for m, val in self.box],
                columns=["Statement", "ISRC", "Cuenta", "Cobrado USD", "Tratamiento"])
        return {SUMMARY: pd.DataFrame(lines, columns=["Concepto", "Importe USD", "Observaciones"]),
                DETAIL: detail, **tables}


def style(sheet):
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    sheet.freeze_panes = "B2" if sheet.title == SUMMARY else "C2"
    for cell in sheet[1]:
        name = cell.value
        width = {"Concepto": 34, "Observaciones": 68, "Tema": 52, "Cuenta": 29,
                 "Código de ficha": 25, "Tratamiento": 34}.get(name, max(18, len(name) + 5))
        sheet.column_dimensions[get_column_letter(cell.column)].width = width
        cell.fill = PatternFill("solid", fgColor="15354A")
        cell.font = Font(color="FFFFFF", bold=True)
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            if cell.data_type == "f":
                cell.data_type = "s"
            if str(sheet.cell(1, cell.column).value).endswith("USD"):
                cell.number_format = '#,##0.00####;[Red](#,##0.00####);0.00'
            if sheet.title == SUMMARY and cell.row in (3, 14):
                cell.fill = PatternFill("solid", fgColor="D2F1E8")
                cell.font = Font(color="074C46", bold=True)


"""Pruebas de logic.py. Ejecuta: python test_logic.py"""

from datetime import date, datetime

from logic import find_one, key_from_link, parse_date, settle, split_equal

MIEMBROS = ["Chema", "Tori", "Maria", "Manrique", "Berta", "Mangueras",
            "Joan", "Adria", "Rodri", "Gass", "Montegod", "Lauraluis"]
ident = lambda x: x  # noqa: E731

# Búsqueda de nombres
assert find_one(MIEMBROS, "chema", ident, "miembro") == "Chema"
assert find_one(MIEMBROS, "Adrián", ident, "miembro") == "Adria"
assert find_one(MIEMBROS, "Torija", ident, "miembro") == "Tori"
assert find_one(MIEMBROS, "joan", ident, "miembro") == "Joan"
assert find_one(MIEMBROS, "Rodri", ident, "miembro") == "Rodri"
for ambiguo in ["Ma", "Man"]:
    try:
        find_one(MIEMBROS, ambiguo, ident, "miembro")
        raise AssertionError(f"{ambiguo} debería ser ambiguo")
    except ValueError as e:
        assert "ambiguo" in str(e)
try:
    find_one(MIEMBROS, "Pepe", ident, "miembro")
    raise AssertionError("Pepe no existe")
except ValueError as e:
    assert "Disponibles" in str(e)

TRICOUNTS = ["Alpes 2026", "Tst", "Piso Gràcia"]
assert find_one(TRICOUNTS, "alpes", ident, "tricount") == "Alpes 2026"
assert find_one(TRICOUNTS, "piso gracia", ident, "tricount") == "Piso Gràcia"
assert find_one(TRICOUNTS, "gracia", ident, "tricount") == "Piso Gràcia"

# Repartos al céntimo
parts = split_equal(45.70, 3)
assert parts == [15.24, 15.23, 15.23] and round(sum(parts), 2) == 45.70, parts
assert split_equal(10, 4) == [2.5, 2.5, 2.5, 2.5]
assert round(sum(split_equal(100, 7)), 2) == 100

# Fechas
hoy = date(2026, 12, 4)
assert parse_date("ayer", hoy) == datetime(2026, 12, 3, 12)
assert parse_date("2026-11-30", hoy) == datetime(2026, 11, 30, 12)
assert parse_date("01/12/2026", hoy) == datetime(2026, 12, 1, 12)
assert parse_date(None, hoy) is None

# Liquidación
t = settle({"Tori": 30.0, "Chema": -10.0, "Joan": -20.0, "Adria": 0})
assert sorted((x["de"], x["a"], x["importe"]) for x in t) == [
    ("Chema", "Tori", 10.0), ("Joan", "Tori", 20.0)], t
t = settle({"A": 15.24, "B": -15.23, "C": -0.01})
assert round(sum(x["importe"] for x in t), 2) == 15.24, t

# Enlaces
assert key_from_link("https://tricount.com/tsrxJKawDWGcLDKTev") == "tsrxJKawDWGcLDKTev"
assert key_from_link("tsrxJKawDWGcLDKTev") == "tsrxJKawDWGcLDKTev"
assert key_from_link("https://tricount.com/en/tABC/?utm=1") == "tABC"

assert key_from_link("Hola, te he añadido a mi tricount: Alpes 2026. únete: https://tricount.com/tsrxJKawDWGcLDKTev") == "tsrxJKawDWGcLDKTev"
assert key_from_link("https://www.tricount.com/es/tABC123?x=1 gracias") == "tABC123"

print("Todas las pruebas OK")

# Historial
from logic import filter_rows, paginate, summarize, to_csv  # noqa: E402

ROWS = [
    {"fecha": f"2026-12-0{1 + i % 7}", "descripcion": d, "tipo": tp, "categoria": c,
     "importe": imp, "pagado_por": p, "reparto": rep}
    for i, (d, tp, c, imp, p, rep) in enumerate([
        ("Cena", "gasto", "comida", 30.0, "Tori", {"Tori": 15.0, "Chema": 15.0}),
        ("Súper", "gasto", "supermercado", 20.0, "Chema", {"Tori": 10.0, "Chema": 10.0}),
        ("Tori → Chema", "reembolso", None, 5.0, "Tori", {"Chema": 5.0}),
        ("Cerveza folie", "gasto", "comida", 10.0, "Tori", {"Chema": 10.0}),
    ])
]
assert [r["descripcion"] for r in filter_rows(ROWS, buscar="cerveza")] == ["Cerveza folie"]
assert [r["descripcion"] for r in filter_rows(ROWS, buscar="super")] == ["Súper"]
assert len(filter_rows(ROWS, pagado_por="tori")) == 3
assert len(filter_rows(ROWS, tipo="gasto")) == 3
assert [r["fecha"] for r in filter_rows(ROWS, desde=datetime(2026, 12, 2), hasta=datetime(2026, 12, 3))] == ["2026-12-02", "2026-12-03"]
s = summarize(ROWS)
assert s["total_gastado"] == 60.0 and s["num_gastos"] == 3 and s["num_movimientos"] == 4, s
assert s["pagado_por_persona"] == {"Tori": 40.0, "Chema": 20.0}, s
assert s["consumido_por_persona"] == {"Chema": 35.0, "Tori": 25.0}, s
big = [{"i": i} for i in range(82)]
page, p, total = paginate(big, 1, 50)
assert len(page) == 50 and total == 2 and p == 1
page, p, total = paginate(big, 2, 50)
assert len(page) == 32 and page[0]["i"] == 50
page, p, total = paginate(big, 9, 50)
assert p == 2
csv_txt = to_csv(ROWS, ["Tori", "Chema"])
assert csv_txt.splitlines()[0] == "fecha;descripcion;tipo;categoria;importe;pagado_por;Tori;Chema"
assert "Cena;gasto;comida;30,00;Tori;15,00;15,00" in csv_txt, csv_txt
print("Pruebas de historial OK")

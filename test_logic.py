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

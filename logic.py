"""
Lógica pura (sin dependencias externas) para Tricount-Pro: búsqueda de
nombres, repartos al céntimo, fechas y liquidación de deudas.
Se puede probar con `python test_logic.py` sin instalar nada.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timedelta
from typing import Callable, Iterable, TypeVar

T = TypeVar("T")


def norm(s: str | None) -> str:
    """Minúsculas, sin tildes y con espacios normalizados."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return " ".join(s.lower().split())


def find_one(items: Iterable[T], query: str, key: Callable[[T], str], what: str) -> T:
    """Busca un elemento por nombre: exacto, por palabra o prefijo, o contenido.

    Lanza ValueError con un mensaje útil si no hay coincidencia o es ambigua.
    """
    items = list(items)
    q = norm(query)
    if not q:
        raise ValueError(f"Falta el nombre del {what}.")
    names = [norm(key(i)) for i in items]

    exact = [i for i, n in zip(items, names) if n == q]
    if len(exact) == 1:
        return exact[0]

    words = [
        i for i, n in zip(items, names)
        if n.startswith(q) or q in n.split() or any(w.startswith(q) for w in n.split())
    ]
    if len(words) == 1:
        return words[0]

    contains = [i for i, n in zip(items, names) if q in n]
    if len(contains) == 1 and not words:
        return contains[0]

    # Al revés: el nombre guardado está dentro de lo que dice el usuario
    # ("Torija" -> "Tori", "Adrián" -> "Adria").
    inverse = [i for i, n in zip(items, names) if n and q.startswith(n)]
    if len(inverse) == 1 and not words and not contains:
        return inverse[0]

    candidatos = words or contains or inverse
    todos = ", ".join(key(i) for i in items) or "(ninguno)"
    if candidatos:
        raise ValueError(
            f"'{query}' es ambiguo entre: " + ", ".join(key(i) for i in candidatos)
        )
    raise ValueError(f"No encuentro ningún {what} llamado '{query}'. Disponibles: {todos}")


def split_equal(total: float, n: int) -> list[float]:
    """Reparte `total` en `n` partes que suman exactamente el total (al céntimo)."""
    if n <= 0:
        raise ValueError("Hace falta al menos una persona en el reparto.")
    cents = round(total * 100)
    base, extra = divmod(cents, n)
    return [(base + (1 if i < extra else 0)) / 100 for i in range(n)]


def parse_date(value: str | None, today: date | None = None) -> datetime | None:
    """Convierte 'YYYY-MM-DD', 'DD/MM/YYYY', 'hoy', 'ayer' o 'anteayer' en datetime.

    Se usa el mediodía para evitar que un cambio de zona horaria mueva el día.
    """
    if not value:
        return None
    today = today or date.today()
    v = norm(value)
    rel = {"hoy": 0, "ayer": 1, "anteayer": 2, "antes de ayer": 2}
    if v in rel:
        d = today - timedelta(days=rel[v])
        return datetime(d.year, d.month, d.day, 12)
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y"):
        try:
            d = datetime.strptime(v, fmt)
            return datetime(d.year, d.month, d.day, 12)
        except ValueError:
            pass
    raise ValueError(f"Fecha '{value}' no válida. Usa AAAA-MM-DD, DD/MM/AAAA, hoy o ayer.")


def settle(balances: dict[str, float]) -> list[dict]:
    """Transferencias mínimas (aprox.) para dejar todos los saldos a cero.

    balances: positivo = le deben, negativo = debe.
    """
    cred = sorted(((round(b, 2), n) for n, b in balances.items() if b > 0.004), reverse=True)
    debt = sorted(((round(-b, 2), n) for n, b in balances.items() if b < -0.004), reverse=True)
    cred = [[a, n] for a, n in cred]
    debt = [[a, n] for a, n in debt]
    out = []
    i = j = 0
    while i < len(debt) and j < len(cred):
        pay = round(min(debt[i][0], cred[j][0]), 2)
        if pay > 0:
            out.append({"de": debt[i][1], "a": cred[j][1], "importe": pay})
        debt[i][0] = round(debt[i][0] - pay, 2)
        cred[j][0] = round(cred[j][0] - pay, 2)
        if debt[i][0] <= 0.004:
            i += 1
        if cred[j][0] <= 0.004:
            j += 1
    return out


def share_link(token: str) -> str:
    return f"https://tricount.com/{token}"


def key_from_link(value: str) -> str:
    """Extrae la clave de un enlace de Tricount, aunque venga dentro de un
    mensaje ("Hola, únete: https://tricount.com/tXXXX"), o la devuelve tal cual."""
    v = (value or "").strip()
    m = re.search(r"tricount\.com/(?:[a-z]{2}/)?([A-Za-z0-9]+)", v)
    if m:
        return m.group(1)
    return v.split("?")[0].split("#")[0].rstrip("/").rsplit("/", 1)[-1].split()[-1] if v else ""


# --------------------------------------------------------------------------
# Historial
# --------------------------------------------------------------------------

TIPOS = {"NORMAL": "gasto", "INCOME": "ingreso", "BALANCE": "reembolso"}


def filter_rows(
    rows: list[dict],
    desde: datetime | None = None,
    hasta: datetime | None = None,
    pagado_por: str | None = None,
    buscar: str | None = None,
    tipo: str | None = None,
) -> list[dict]:
    """Filtra movimientos (dicts con fecha 'AAAA-MM-DD', descripcion, pagado_por, tipo)."""
    out = []
    d0 = desde.strftime("%Y-%m-%d") if desde else None
    d1 = hasta.strftime("%Y-%m-%d") if hasta else None
    q = norm(buscar) if buscar else None
    p = norm(pagado_por) if pagado_por else None
    t = norm(tipo) if tipo else None
    for r in rows:
        f = r.get("fecha") or ""
        if d0 and f < d0:
            continue
        if d1 and f > d1:
            continue
        if p and norm(r.get("pagado_por")) != p:
            continue
        if q and q not in norm(r.get("descripcion")):
            continue
        if t and norm(r.get("tipo")) != t:
            continue
        out.append(r)
    return out


def summarize(rows: list[dict]) -> dict:
    """Totales de un conjunto de movimientos (solo cuenta los gastos)."""
    gastos = [r for r in rows if r.get("tipo") == "gasto"]
    por_pagador: dict[str, float] = {}
    por_consumo: dict[str, float] = {}
    por_categoria: dict[str, float] = {}
    for r in gastos:
        por_pagador[r["pagado_por"] or "?"] = por_pagador.get(r["pagado_por"] or "?", 0) + r["importe"]
        cat = r.get("categoria") or "sin categoría"
        por_categoria[cat] = por_categoria.get(cat, 0) + r["importe"]
        for n, v in (r.get("reparto") or {}).items():
            por_consumo[n] = por_consumo.get(n, 0) + v
    rnd = lambda d: dict(sorted(((k, round(v, 2)) for k, v in d.items()), key=lambda kv: -kv[1]))  # noqa: E731
    return {
        "num_movimientos": len(rows),
        "num_gastos": len(gastos),
        "total_gastado": round(sum(r["importe"] for r in gastos), 2),
        "pagado_por_persona": rnd(por_pagador),
        "consumido_por_persona": rnd(por_consumo),
        "por_categoria": rnd(por_categoria),
    }


def paginate(rows: list[dict], pagina: int, por_pagina: int) -> tuple[list[dict], int, int]:
    """(filas de la página, página efectiva, total de páginas)."""
    por_pagina = max(1, min(int(por_pagina), 200))
    total = max(1, -(-len(rows) // por_pagina))
    pagina = max(1, min(int(pagina), total))
    i = (pagina - 1) * por_pagina
    return rows[i:i + por_pagina], pagina, total


def to_csv(rows: list[dict], miembros: list[str]) -> str:
    """CSV (separado por ;) con una columna por miembro con su parte."""
    import csv
    import io

    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["fecha", "descripcion", "tipo", "categoria", "importe", "pagado_por", *miembros])
    for r in rows:
        rep = r.get("reparto") or {}
        w.writerow([
            r.get("fecha"), r.get("descripcion"), r.get("tipo"), r.get("categoria") or "",
            f"{r['importe']:.2f}".replace(".", ","), r.get("pagado_por") or "",
            *[f"{rep[m]:.2f}".replace(".", ",") if m in rep else "" for m in miembros],
        ])
    return buf.getvalue()

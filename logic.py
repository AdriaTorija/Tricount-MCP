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

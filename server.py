"""
Tricount-Pro: servidor MCP para gestionar VARIOS tricounts desde Claude
(o cualquier cliente MCP, como ChatGPT).

El servidor usa una cuenta de "dispositivo" propia (credenciales en
TRICOUNT_CREDENTIALS_B64). En esa cuenta se registran tus tricounts
(con su enlace) y los que crees desde aquí. No puede iniciar sesión con tu
cuenta personal de Tricount: la librería no lo permite.

Herramientas: listar, registrar, crear y quitar tricounts; ver detalle,
añadir miembros, añadir gastos y reembolsos, ver saldos con propuesta de
liquidación y últimos gastos. NO hay herramientas para borrar gastos,
miembros ni tricounts.

Variables de entorno:
  MCP_SECRET                Cadena larga y aleatoria. El servidor solo responde
                            en /<MCP_SECRET>/mcp. OBLIGATORIA.
  TRICOUNT_CREDENTIALS_B64  Credenciales del dispositivo en base64. Muy
                            recomendable (si falta, se generan y se muestran
                            en los logs para que las guardes).
  TRICOUNT_KEYS             Opcional. Claves o enlaces de tricounts a registrar
                            al arrancar, separados por comas.
  TRICOUNT_USER_AGENT       Opcional. Fuerza la versión de app usada.
  PORT                      Puerto HTTP (por defecto 8000).
"""

from __future__ import annotations

import base64
import json
import os
import threading
import uuid
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP
from tricount import Category, Credentials, TricountAPI

from logic import find_one, key_from_link, norm, parse_date, settle, share_link, split_equal

# --------------------------------------------------------------------------
# Configuración
# --------------------------------------------------------------------------

MCP_SECRET = os.environ.get("MCP_SECRET", "").strip()
CREDS_B64 = os.environ.get("TRICOUNT_CREDENTIALS_B64", "").strip()
CREDS_PATH = Path(os.environ.get("TRICOUNT_CREDENTIALS_PATH", "credentials.json"))
INITIAL_KEYS = [key_from_link(k) for k in os.environ.get("TRICOUNT_KEYS", "").split(",") if k.strip()]
PORT = int(os.environ.get("PORT", "8000"))

if len(MCP_SECRET) < 24:
    raise SystemExit("MCP_SECRET debe existir y tener al menos 24 caracteres.")

USER_AGENTS = [
    ua for ua in [
        os.environ.get("TRICOUNT_USER_AGENT", "").strip(),
        "com.bunq.tricount.android:RELEASE:14.10.1:500004160:ANDROID:14:C",
        "com.bunq.tricount.android:RELEASE:14.0.3:500004145:ANDROID:14:C",
        "com.bunq.tricount.android:RELEASE:7.0.7:3174:ANDROID:13:C",
    ] if ua
]

CATEGORIAS: dict[str, Category] = {
    "comida": Category.FOOD_AND_DRINK, "restaurante": Category.FOOD_AND_DRINK,
    "bebida": Category.FOOD_AND_DRINK, "cena": Category.FOOD_AND_DRINK,
    "supermercado": Category.GROCERIES, "compra": Category.GROCERIES,
    "transporte": Category.TRANSPORT, "gasolina": Category.TRANSPORT,
    "viaje": Category.TRAVEL, "alojamiento": Category.TRAVEL, "hotel": Category.TRAVEL,
    "ocio": Category.ENTERTAINMENT, "entretenimiento": Category.ENTERTAINMENT,
    "salud": Category.HEALTHCARE, "seguro": Category.INSURANCE,
    "alquiler": Category.RENT_AND_UTILITIES, "suministros": Category.RENT_AND_UTILITIES,
    "facturas": Category.RENT_AND_UTILITIES,
    "compras": Category.SHOPPING, "otros": Category.OTHER, "otro": Category.OTHER,
}
for _c in Category:
    CATEGORIAS[_c.name.lower()] = _c
CATEGORIAS_ES = sorted(k for k in CATEGORIAS if k not in {c.name.lower() for c in Category})


# --------------------------------------------------------------------------
# Cliente
# --------------------------------------------------------------------------

_lock = threading.Lock()
_client: TricountAPI | None = None


def _http_detail(e: Exception) -> str:
    resp = getattr(e, "response", None)
    if resp is None:
        return repr(e)
    return f"HTTP {resp.status_code} en {resp.url}: {resp.text[:800]}"


def _load_credentials() -> Credentials:
    if CREDS_B64:
        try:
            raw = base64.b64decode("".join(CREDS_B64.split())).decode("utf-8")
            data = json.loads(raw, strict=False)
            return Credentials(app_id=data["app_id"], public_key_pem=data["public_key_pem"])
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(f"TRICOUNT_CREDENTIALS_B64 está mal copiado: {e!r}") from e
    if CREDS_PATH.exists():
        return Credentials.load(CREDS_PATH)
    creds = Credentials.generate()
    creds.save(CREDS_PATH)
    b64 = base64.b64encode(CREDS_PATH.read_bytes()).decode("ascii")
    print(
        "\n=== NUEVAS CREDENCIALES: copia esta línea en TRICOUNT_CREDENTIALS_B64 ===\n"
        + b64 + "\n=== FIN CREDENCIALES ===\n",
        flush=True,
    )
    return creds


def _new_client(creds: Credentials) -> TricountAPI:
    errores = []
    for ua in USER_AGENTS:
        client = TricountAPI(creds)
        client.session.headers["User-Agent"] = ua
        _orig = client.session.request

        def _request(*a, _orig=_orig, _s=client.session, **k):
            _s.headers["X-Bunq-Client-Request-Id"] = str(uuid.uuid4())
            k.setdefault("timeout", 30)
            return _orig(*a, **k)

        client.session.request = _request
        try:
            client.authenticate()
            print(f"Autenticado con User-Agent: {ua}", flush=True)
            return client
        except Exception as e:  # noqa: BLE001
            detalle = _http_detail(e)
            print(f"Fallo con User-Agent {ua}: {detalle}", flush=True)
            errores.append(detalle)
    raise RuntimeError("No se pudo autenticar con Tricount. " + " | ".join(errores))


def _api() -> TricountAPI:
    global _client
    with _lock:
        if _client is None:
            _client = _new_client(_load_credentials())
        return _client


def _all() -> list[Any]:
    return _api().list_tricounts()


def _find(nombre: str | None) -> Any:
    """Busca un tricount por nombre o clave. Si solo hay uno, lo devuelve."""
    tricounts = _all()
    if not tricounts:
        raise ValueError("No hay tricounts registrados. Usa registrar_tricount o crear_tricount.")
    if not nombre:
        activos = [t for t in tricounts if t.status != "READ_ONLY"]
        if len(activos) == 1:
            return activos[0]
        raise ValueError(
            "Indica qué tricount: " + ", ".join(t.title for t in tricounts)
        )
    clave = key_from_link(nombre)
    for t in tricounts:
        if t.public_identifier_token == clave:
            return t
    return find_one(tricounts, nombre, lambda t: t.title, "tricount")


def _activos(t: Any) -> list[Any]:
    return [m for m in t.members if str(getattr(m, "status", "ACTIVE")).upper() != "DELETED"]


def _member(t: Any, nombre: str) -> Any:
    return find_one(_activos(t), nombre, lambda m: m.display_name, f"miembro en '{t.title}'")


def _categoria(nombre: str | None) -> Category | None:
    if not nombre:
        return None
    cat = CATEGORIAS.get(norm(nombre))
    if cat is None:
        raise ValueError(f"Categoría '{nombre}' no válida. Usa una de: {', '.join(CATEGORIAS_ES)}")
    return cat


def _resumen(t: Any) -> dict:
    return {
        "nombre": t.title,
        "moneda": t.currency,
        "estado": "archivado" if t.status == "READ_ONLY" else "activo",
        "miembros": [m.display_name for m in _activos(t)],
        "num_gastos": len(t.transactions),
        "enlace": share_link(t.public_identifier_token),
    }


# --------------------------------------------------------------------------
# Servidor MCP
# --------------------------------------------------------------------------

mcp = FastMCP(
    "tricount-pro",
    instructions=(
        "Gestiona varios tricounts del usuario. Si no sabes a qué tricount se "
        "refiere, llama a listar_tricounts y pregunta. Antes de añadir un gasto, "
        "usa ver_tricount para obtener los nombres exactos de los miembros. Los "
        "importes van en unidades de la moneda (12.50), no en céntimos. Confirma "
        "con el usuario tricount, concepto, importe, quién pagó, el reparto y la "
        "fecha antes de llamar a anadir_gasto, registrar_reembolso o crear_tricount."
    ),
    host="0.0.0.0",
    port=PORT,
    streamable_http_path=f"/{MCP_SECRET}/mcp",
    stateless_http=True,
)


@mcp.tool()
def listar_tricounts() -> list[dict]:
    """Lista todos los tricounts registrados: nombre, moneda, miembros y enlace."""
    return [_resumen(t) for t in _all()]


@mcp.tool()
def ver_tricount(tricount: str | None = None) -> dict:
    """Detalle de un tricount (por nombre o enlace): miembros, moneda, enlace y categorías."""
    t = _find(tricount)
    return {**_resumen(t), "categorias": CATEGORIAS_ES}


@mcp.tool()
def registrar_tricount(enlace: str) -> dict:
    """Registra un tricount existente a partir de su enlace para compartir
    (https://tricount.com/tXXXX) o de su clave. Solo hace falta una vez."""
    clave = key_from_link(enlace)
    api = _api()
    api.join_tricount(clave, fetch_full=False)
    for t in api.list_tricounts():
        if t.public_identifier_token == clave:
            return {"ok": True, **_resumen(t)}
    raise ValueError(f"No se pudo registrar el tricount con clave '{clave}'. ¿Es correcto el enlace?")


@mcp.tool()
def crear_tricount(
    nombre: str,
    miembros: list[str],
    moneda: str = "EUR",
    descripcion: str = "",
) -> dict:
    """Crea un tricount nuevo con sus miembros (p. ej. ["Adria", "Chema", "Joan"]).
    Devuelve el enlace: ábrelo en el móvil para añadirlo a tu app de Tricount."""
    if not miembros:
        raise ValueError("Indica al menos un miembro.")
    api = _api()
    tid = api.create_tricount(nombre.strip(), moneda.strip().upper(), descripcion)
    t = api.get_tricount_by_id(tid)
    existentes = {norm(m.display_name) for m in _activos(t)}
    nuevos = [n.strip() for n in miembros if n.strip() and norm(n) not in existentes]
    if nuevos:
        api.add_members(t, nuevos)
        t = api.get_tricount_by_id(tid)
    return {"ok": True, **_resumen(t)}


@mcp.tool()
def anadir_miembros(tricount: str | None, nombres: list[str]) -> dict:
    """Añade miembros nuevos a un tricount."""
    api = _api()
    t = _find(tricount)
    existentes = {norm(m.display_name) for m in _activos(t)}
    nuevos = [n.strip() for n in nombres if n.strip() and norm(n) not in existentes]
    if not nuevos:
        raise ValueError("Esos miembros ya existen en el tricount.")
    api.add_members(t, nuevos)
    t = api.get_tricount_by_id(t.id)
    return {"ok": True, "anadidos": nuevos, **_resumen(t)}


@mcp.tool()
def anadir_gasto(
    tricount: str | None,
    descripcion: str,
    importe: float,
    pagado_por: str,
    repartir_entre: list[str] | None = None,
    importes_por_persona: dict[str, float] | None = None,
    proporciones: dict[str, int] | None = None,
    categoria: str | None = None,
    fecha: str | None = None,
) -> dict:
    """Añade un gasto a un tricount.

    - tricount: nombre (o enlace) del tricount; puede omitirse si solo hay uno.
    - descripcion: concepto, p. ej. "Cena pizzería".
    - importe: total en la moneda del tricount (p. ej. 45.70), positivo.
    - pagado_por: miembro que pagó.
    - Reparto (usa solo uno; si no indicas ninguno, se reparte entre todos):
        repartir_entre: ["Chema", "Joan"] a partes iguales (al céntimo).
        importes_por_persona: {"Chema": 30, "Joan": 15.70}; debe sumar el total.
        proporciones: {"Chema": 2, "Joan": 1} (números enteros).
    - categoria: comida, supermercado, transporte, viaje, ocio, salud, seguro,
      alquiler, compras u otros.
    - fecha: "AAAA-MM-DD", "DD/MM/AAAA", "hoy" o "ayer". Por defecto, hoy.
    """
    if importe <= 0:
        raise ValueError("El importe debe ser positivo.")
    if sum(x is not None for x in (repartir_entre, importes_por_persona, proporciones)) > 1:
        raise ValueError("Indica solo una forma de reparto.")

    api = _api()
    t = _find(tricount)
    payer = _member(t, pagado_por)
    cat = _categoria(categoria)
    when = parse_date(fecha)
    importe = round(float(importe), 2)

    if proporciones:
        ratios = [(_member(t, n), int(v)) for n, v in proporciones.items()]
        if any(v <= 0 for _, v in ratios):
            raise ValueError("Las proporciones deben ser enteros positivos.")
        tx_id = api.create_transaction_ratio_split(
            tricount=t, description=descripcion, amount=importe, payer=payer,
            split_ratios=ratios, category=cat, date=when,
        )
        reparto = {m.display_name: f"proporción {v}" for m, v in ratios}
    else:
        if importes_por_persona:
            allocations = [(_member(t, n), round(float(v), 2)) for n, v in importes_por_persona.items()]
            total = round(sum(v for _, v in allocations), 2)
            if abs(total - importe) > 0.005:
                raise ValueError(f"Los importes por persona suman {total}, no {importe}.")
        else:
            miembros = [_member(t, n) for n in repartir_entre] if repartir_entre else _activos(t)
            if len({m.uuid for m in miembros}) != len(miembros):
                raise ValueError("Hay miembros repetidos en el reparto.")
            allocations = list(zip(miembros, split_equal(importe, len(miembros))))
        tx_id = api.create_transaction_custom_split(
            tricount=t, description=descripcion, amount=importe, payer=payer,
            allocations=allocations, category=cat, date=when,
        )
        reparto = {m.display_name: v for m, v in allocations}

    print(f"Gasto añadido en '{t.title}': {descripcion} {importe} {t.currency} "
          f"pagado por {payer.display_name} (id {tx_id})", flush=True)
    return {
        "ok": True, "id": tx_id, "tricount": t.title, "descripcion": descripcion,
        "importe": importe, "moneda": t.currency, "pagado_por": payer.display_name,
        "reparto": reparto, "categoria": cat.name if cat else None,
        "fecha": when.strftime("%Y-%m-%d") if when else "hoy",
    }


@mcp.tool()
def registrar_reembolso(
    tricount: str | None,
    de: str,
    a: str,
    importe: float,
    fecha: str | None = None,
) -> dict:
    """Registra que el miembro `de` le ha devuelto `importe` al miembro `a`."""
    if importe <= 0:
        raise ValueError("El importe debe ser positivo.")
    api = _api()
    t = _find(tricount)
    pagador, receptor = _member(t, de), _member(t, a)
    if pagador.uuid == receptor.uuid:
        raise ValueError("El que paga y el que recibe no pueden ser la misma persona.")
    tx_id = api.create_reimbursement(
        tricount=t, payer=pagador, receiver=receptor, amount=round(float(importe), 2),
        description=f"{pagador.display_name} → {receptor.display_name}", date=parse_date(fecha),
    )
    print(f"Reembolso en '{t.title}': {pagador.display_name} -> {receptor.display_name} {importe}", flush=True)
    return {"ok": True, "id": tx_id, "tricount": t.title, "de": pagador.display_name,
            "a": receptor.display_name, "importe": round(float(importe), 2), "moneda": t.currency}


@mcp.tool()
def ver_saldos(tricount: str | None = None) -> dict:
    """Saldos de un tricount (positivo = le deben; negativo = debe) y una
    propuesta de pagos para dejarlo todo a cero."""
    t = _find(tricount)
    saldos = {n: round(float(b), 2) for n, b in _api().get_balances(t).items()}
    return {"tricount": t.title, "moneda": t.currency, "saldos": saldos,
            "para_saldar": settle(saldos)}


@mcp.tool()
def ultimos_gastos(tricount: str | None = None, cuantos: int = 10) -> list[dict]:
    """Últimos gastos de un tricount (por defecto 10, máximo 50)."""
    t = _find(tricount)
    txs = sorted(t.transactions, key=lambda x: str(x.date or ""), reverse=True)
    out = []
    for tx in txs[: max(1, min(cuantos, 50))]:
        if str(getattr(tx.status, "value", tx.status)) != "ACTIVE":
            continue
        payer = t.get_member_by_uuid(tx.membership_uuid_owner)
        out.append({
            "fecha": str(tx.date)[:10],
            "descripcion": tx.description,
            "importe": abs(float(tx.amount.value)),
            "tipo": str(getattr(tx.transaction_type, "value", tx.transaction_type)),
            "pagado_por": payer.display_name if payer else None,
        })
    return out


@mcp.tool()
def quitar_tricount(tricount: str) -> dict:
    """Quita un tricount de la lista del servidor. NO lo borra: el tricount y sus
    gastos siguen intactos, y se puede volver a registrar con su enlace."""
    t = _find(tricount)
    _api().leave_tricount(t)
    return {"ok": True, "quitado": t.title, "enlace_para_volver": share_link(t.public_identifier_token)}


if __name__ == "__main__":
    try:
        api = _api()
        for k in INITIAL_KEYS:
            try:
                api.join_tricount(k, fetch_full=False)
            except Exception as e:  # noqa: BLE001
                print(f"AVISO: no se pudo registrar {k}: {_http_detail(e)}", flush=True)
        for t in api.list_tricounts():
            print(f"Tricount registrado: '{t.title}' ({len(t.members)} miembros)", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"AVISO: no se pudo conectar con Tricount al arrancar: {_http_detail(e)}", flush=True)
    mcp.run(transport="streamable-http")

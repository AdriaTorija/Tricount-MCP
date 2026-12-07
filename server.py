"""
Tricount-Pro: servidor MCP para gestionar VARIOS tricounts desde Claude
(o cualquier cliente MCP, como ChatGPT), con usuarios separados.

Dos tipos de usuario, compatibles entre sí:

1. AUTORREGISTRADOS (recomendado). Con SERVER_KEY e INVITE_CODE, cualquiera
   con el código entra en /registro y obtiene su URL personal
   /u/<token>/mcp. No hay base de datos: su cuenta de Tricount se deriva del
   token con SERVER_KEY (ver accounts.py). No hay que tocar Render por cada
   usuario nuevo.

2. FIJOS (configurados con variables, como en versiones anteriores):
   - un usuario: MCP_SECRET, TRICOUNT_CREDENTIALS_B64, TRICOUNT_KEYS
   - varios: TRICOUNT_USERS="adria,chema" y MCP_SECRET_<NOMBRE>,
     TRICOUNT_CREDENTIALS_B64_<NOMBRE>, TRICOUNT_KEYS_<NOMBRE>
   URL: /<secreto>/mcp

Cada usuario tiene su propia cuenta de "dispositivo" en Tricount, así que solo
ve los tricounts que él ha registrado o creado. La librería no permite iniciar
sesión con la cuenta personal de Tricount.

No hay herramientas para borrar gastos, miembros ni tricounts.

Variables:
  SERVER_KEY      ≥ 32 caracteres aleatorios. NO la cambies nunca: de ella
                  dependen las cuentas de los usuarios autorregistrados.
  INVITE_CODE     Código que hay que poner en /registro.
  TRICOUNT_USER_AGENT (opcional), PORT (por defecto 8000).
"""

import asyncio
import base64
import contextlib
import contextvars
import hmac
import html
import json
import os
import re
import threading
import time
import urllib.parse
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from mcp.server.fastmcp import Context, FastMCP
from tricount import Category, Credentials, TricountAPI

from accounts import derive_credentials, new_token, verify_token
from logic import (
    TIPOS, filter_rows, find_one, key_from_link, norm, paginate, parse_date, settle,
    share_link, split_equal, summarize, to_csv,
)

PORT = int(os.environ.get("PORT", "8000"))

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

INSTRUCTIONS = (
    "Gestiona varios tricounts del usuario. Si no sabes a qué tricount se "
    "refiere, llama a listar_tricounts y pregunta. Antes de añadir un gasto, "
    "usa ver_tricount para obtener los nombres exactos de los miembros. Si en "
    "ver_tricount 'tu_eres' está vacío, pregunta al usuario qué miembro es y "
    "llama a soy_yo, para que sus gastos aparezcan como añadidos por él. Los "
    "importes van en unidades de la moneda (12.50), no en céntimos. Confirma "
    "con el usuario tricount, concepto, importe, quién pagó, el reparto y la "
    "fecha antes de llamar a anadir_gasto, registrar_reembolso o crear_tricount."
)


# --------------------------------------------------------------------------
# Usuarios y conexión con Tricount
# --------------------------------------------------------------------------

def _http_detail(e: Exception) -> str:
    resp = getattr(e, "response", None)
    if resp is None:
        return repr(e)
    return f"HTTP {resp.status_code} en {resp.url}: {resp.text[:800]}"


@dataclass
class User:
    name: str
    secret: str
    creds_b64: str
    initial_keys: list[str]
    # Para usuarios autorregistrados: credenciales derivadas (app_id, pem).
    derived: Callable[[], tuple[str, str]] | None = None
    _client: TricountAPI | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def _credentials(self) -> Credentials:
        if self.derived is not None:
            app_id, pem = self.derived()
            return Credentials(app_id=app_id, public_key_pem=pem)
        if self.creds_b64:
            try:
                raw = base64.b64decode("".join(self.creds_b64.split())).decode("utf-8")
                data = json.loads(raw, strict=False)
                return Credentials(app_id=data["app_id"], public_key_pem=data["public_key_pem"])
            except Exception as e:  # noqa: BLE001
                raise RuntimeError(f"[{self.name}] credenciales mal copiadas: {e!r}") from e
        creds = Credentials.generate()
        self.creds_b64 = base64.b64encode(
            json.dumps({"app_id": creds.app_id, "public_key_pem": creds.public_key_pem}).encode()
        ).decode("ascii")
        var = "TRICOUNT_CREDENTIALS_B64" if self.name == "default" else f"TRICOUNT_CREDENTIALS_B64_{self.name.upper()}"
        print(
            f"\n=== NUEVAS CREDENCIALES de '{self.name}': copia esta línea en {var} ===\n"
            + self.creds_b64 + "\n=== FIN CREDENCIALES ===\n",
            flush=True,
        )
        return creds

    def api(self) -> TricountAPI:
        with self._lock:
            if self._client is None:
                self._client = _new_client(self._credentials(), self.name)
            return self._client


def _new_client(creds: Credentials, who: str) -> TricountAPI:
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
            print(f"[{who}] Autenticado con User-Agent: {ua}", flush=True)
            return client
        except Exception as e:  # noqa: BLE001
            detalle = _http_detail(e)
            print(f"[{who}] Fallo con User-Agent {ua}: {detalle}", flush=True)
            errores.append(detalle)
    raise RuntimeError("No se pudo autenticar con Tricount. " + " | ".join(errores))


def load_users(env: dict[str, str] | None = None) -> list[User]:
    env = dict(os.environ if env is None else env)
    keys = lambda v: [key_from_link(k) for k in (v or "").split(",") if k.strip()]  # noqa: E731
    names = [n.strip() for n in env.get("TRICOUNT_USERS", "").split(",") if n.strip()]
    users: list[User] = []
    if names:
        for n in names:
            if not re.fullmatch(r"[A-Za-z0-9_]+", n):
                raise SystemExit(f"Nombre de usuario no válido: '{n}' (solo letras, números y _).")
            up = n.upper()
            users.append(User(
                name=n.lower(),
                secret=env.get(f"MCP_SECRET_{up}", "").strip(),
                creds_b64=env.get(f"TRICOUNT_CREDENTIALS_B64_{up}", "").strip(),
                initial_keys=keys(env.get(f"TRICOUNT_KEYS_{up}")),
            ))
    elif env.get("MCP_SECRET", "").strip():
        users.append(User(
            name="default",
            secret=env.get("MCP_SECRET", "").strip(),
            creds_b64=env.get("TRICOUNT_CREDENTIALS_B64", "").strip(),
            initial_keys=keys(env.get("TRICOUNT_KEYS")),
        ))
    for u in users:
        if len(u.secret) < 24:
            var = "MCP_SECRET" if u.name == "default" else f"MCP_SECRET_{u.name.upper()}"
            raise SystemExit(f"Falta {var} o tiene menos de 24 caracteres.")
    secrets_ = [u.secret for u in users]
    if len(set(secrets_)) != len(secrets_):
        raise SystemExit("Dos usuarios no pueden tener el mismo secreto.")
    creds = [u.creds_b64 for u in users if u.creds_b64]
    if len(set(creds)) != len(creds):
        raise SystemExit("Dos usuarios no pueden compartir credenciales: verían los mismos tricounts.")
    return users


# --------------------------------------------------------------------------
# Herramientas (un único servidor; el usuario se resuelve en cada petición)
# --------------------------------------------------------------------------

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
        "tu_eres": getattr(getattr(t, "linked_member", None), "display_name", None),
    }


CATEGORIA_ES = {
    "FOOD_AND_DRINK": "comida", "GROCERIES": "supermercado", "TRANSPORT": "transporte",
    "TRAVEL": "alojamiento", "ENTERTAINMENT": "ocio", "HEALTHCARE": "salud",
    "INSURANCE": "seguro", "RENT_AND_UTILITIES": "alquiler", "SHOPPING": "compras",
    "OTHER": "otros",
}


def _rows(t: Any) -> list[dict]:
    """Movimientos del tricount (sin los eliminados), del más reciente al más antiguo."""
    names = {m.uuid: m.display_name for m in t.members}
    rows = []
    for tx in t.transactions:
        if str(getattr(tx.status, "value", tx.status)) == "INACTIVE":
            continue
        tipo_raw = str(getattr(tx.transaction_type, "value", tx.transaction_type))
        reparto: dict[str, float] = {}
        for a in getattr(tx, "allocations", None) or []:
            n = names.get(a.membership_uuid, "?")
            reparto[n] = round(reparto.get(n, 0) + abs(float(a.amount.value)), 2)
        cat = getattr(tx, "category_custom", None) or CATEGORIA_ES.get(getattr(tx, "category", None) or "", None)
        rows.append({
            "id": tx.id,
            "fecha": str(tx.date or "")[:10],
            "descripcion": tx.description,
            "tipo": TIPOS.get(tipo_raw, tipo_raw.lower()),
            "categoria": cat,
            "importe": round(abs(float(tx.amount.value)), 2),
            "pagado_por": names.get(tx.membership_uuid_owner),
            "reparto": reparto,
        })
    rows.sort(key=lambda r: (r["fecha"], r["id"] or 0), reverse=True)
    return rows


def build_server(get_user: Callable[[Context], "User"]) -> FastMCP:
    """Servidor MCP único. Cada herramienta averigua el usuario de la petición
    con `get_user(ctx)` y solo usa la cuenta de Tricount de ese usuario."""
    mcp = FastMCP(
        "tricount-pro",
        instructions=INSTRUCTIONS,
        # host distinto de localhost: si no, el SDK solo acepta peticiones
        # con Host "localhost" y rechazaría las de Render.
        host="0.0.0.0",
        streamable_http_path="/mcp",
        stateless_http=True,
    )
    def log(user: "User", msg: str) -> None:
        print(f"[{user.name}] {msg}", flush=True)

    def _find(user: "User", nombre: str | None) -> Any:
        tricounts = user.api().list_tricounts()
        if not tricounts:
            raise ValueError("No hay tricounts registrados. Usa registrar_tricount o crear_tricount.")
        if not nombre:
            activos = [t for t in tricounts if t.status != "READ_ONLY"]
            if len(activos) == 1:
                return activos[0]
            raise ValueError("Indica qué tricount: " + ", ".join(t.title for t in tricounts))
        clave = key_from_link(nombre)
        for t in tricounts:
            if t.public_identifier_token == clave:
                return t
        return find_one(tricounts, nombre, lambda t: t.title, "tricount")

    @mcp.tool()
    def listar_tricounts(ctx: Context) -> list[dict]:
        """Lista todos los tricounts registrados: nombre, moneda, miembros y enlace."""
        user = get_user(ctx)
        return [_resumen(t) for t in user.api().list_tricounts()]

    @mcp.tool()
    def ver_tricount(ctx: Context, tricount: str | None = None) -> dict:
        """Detalle de un tricount (por nombre o enlace): miembros, moneda, enlace y categorías."""
        user = get_user(ctx)
        return {**_resumen(_find(user, tricount)), "categorias": CATEGORIAS_ES}

    @mcp.tool()
    def registrar_tricount(ctx: Context, enlace: str, soy: str | None = None) -> dict:
        """Registra un tricount existente a partir de su enlace para compartir
        (https://tricount.com/tXXXX) o de su clave. Solo hace falta una vez.
        - soy: (opcional) el miembro que es el usuario, para que los gastos
          aparezcan en la app como añadidos por él. Si no lo sabes, pregúntalo."""
        user = get_user(ctx)
        clave = key_from_link(enlace)
        api = user.api()
        api.join_tricount(clave)
        for t in api.list_tricounts():
            if t.public_identifier_token == clave:
                log(user, f"Tricount registrado: '{t.title}'")
                if soy:
                    t = _vincular(user, t, soy)
                return {"ok": True, **_resumen(t)}
        raise ValueError(f"No se pudo registrar el tricount con clave '{clave}'. ¿Es correcto el enlace?")

    def _vincular(user: "User", t: Any, miembro: str) -> Any:
        m = _member(t, miembro)
        api = user.api()
        api.link_to_member(t, m)
        log(user, f"Vinculado como '{m.display_name}' en '{t.title}'")
        return api.get_tricount_by_id(t.id)

    @mcp.tool()
    def soy_yo(ctx: Context, tricount: str | None, miembro: str) -> dict:
        """Indica qué miembro del tricount es el usuario. Así, los gastos que
        añada aparecen en la app de Tricount como añadidos por ese miembro (y
        no por otro). Hazlo una vez por tricount."""
        user = get_user(ctx)
        t = _vincular(user, _find(user, tricount), miembro)
        return {"ok": True, **_resumen(t)}

    @mcp.tool()
    def crear_tricount(ctx: Context, nombre: str, miembros: list[str], moneda: str = "EUR", descripcion: str = "", soy: str | None = None) -> dict:
        """Crea un tricount nuevo con sus miembros (p. ej. ["Adria", "Chema", "Joan"]).
        Devuelve el enlace: ábrelo en el móvil para añadirlo a tu app de Tricount.
        - soy: (opcional) cuál de los miembros es el usuario."""
        user = get_user(ctx)
        if not miembros:
            raise ValueError("Indica al menos un miembro.")
        api = user.api()
        tid = api.create_tricount(nombre.strip(), moneda.strip().upper(), descripcion)
        t = api.get_tricount_by_id(tid)
        existentes = {norm(m.display_name) for m in _activos(t)}
        nuevos = [n.strip() for n in miembros if n.strip() and norm(n) not in existentes]
        if nuevos:
            api.add_members(t, nuevos)
            t = api.get_tricount_by_id(tid)
        log(user, f"Tricount creado: '{t.title}'")
        if soy:
            t = _vincular(user, t, soy)
        return {"ok": True, **_resumen(t)}

    @mcp.tool()
    def anadir_miembros(ctx: Context, tricount: str | None, nombres: list[str]) -> dict:
        """Añade miembros nuevos a un tricount."""
        user = get_user(ctx)
        api = user.api()
        t = _find(user, tricount)
        existentes = {norm(m.display_name) for m in _activos(t)}
        nuevos = [n.strip() for n in nombres if n.strip() and norm(n) not in existentes]
        if not nuevos:
            raise ValueError("Esos miembros ya existen en el tricount.")
        api.add_members(t, nuevos)
        t = api.get_tricount_by_id(t.id)
        return {"ok": True, "anadidos": nuevos, **_resumen(t)}

    @mcp.tool()
    def anadir_gasto(
        ctx: Context,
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
        user = get_user(ctx)
        if importe <= 0:
            raise ValueError("El importe debe ser positivo.")
        if sum(x is not None for x in (repartir_entre, importes_por_persona, proporciones)) > 1:
            raise ValueError("Indica solo una forma de reparto.")

        api = user.api()
        t = _find(user, tricount)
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

        log(user, f"Gasto en '{t.title}': {descripcion} {importe} {t.currency} pagado por {payer.display_name} (id {tx_id})")
        return {
            "ok": True, "id": tx_id, "tricount": t.title, "descripcion": descripcion,
            "importe": importe, "moneda": t.currency, "pagado_por": payer.display_name,
            "reparto": reparto, "categoria": cat.name if cat else None,
            "fecha": when.strftime("%Y-%m-%d") if when else "hoy",
        }

    @mcp.tool()
    def registrar_reembolso(ctx: Context, tricount: str | None, de: str, a: str, importe: float, fecha: str | None = None) -> dict:
        """Registra que el miembro `de` le ha devuelto `importe` al miembro `a`."""
        user = get_user(ctx)
        if importe <= 0:
            raise ValueError("El importe debe ser positivo.")
        api = user.api()
        t = _find(user, tricount)
        pagador, receptor = _member(t, de), _member(t, a)
        if pagador.uuid == receptor.uuid:
            raise ValueError("El que paga y el que recibe no pueden ser la misma persona.")
        importe = round(float(importe), 2)
        tx_id = api.create_reimbursement(
            tricount=t, payer=pagador, receiver=receptor, amount=importe,
            description=f"{pagador.display_name} → {receptor.display_name}", date=parse_date(fecha),
        )
        log(user, f"Reembolso en '{t.title}': {pagador.display_name} -> {receptor.display_name} {importe}")
        return {"ok": True, "id": tx_id, "tricount": t.title, "de": pagador.display_name,
                "a": receptor.display_name, "importe": importe, "moneda": t.currency}

    @mcp.tool()
    def ver_saldos(ctx: Context, tricount: str | None = None) -> dict:
        """Saldos de un tricount (positivo = le deben; negativo = debe) y una
        propuesta de pagos para dejarlo todo a cero."""
        user = get_user(ctx)
        t = _find(user, tricount)
        saldos = {n: round(float(b), 2) for n, b in user.api().get_balances(t).items()}
        return {"tricount": t.title, "moneda": t.currency, "saldos": saldos, "para_saldar": settle(saldos)}

    @mcp.tool()
    def ultimos_gastos(ctx: Context, tricount: str | None = None, cuantos: int = 10) -> dict:
        """Últimos movimientos de un tricount (por defecto 10, máximo 200).
        Para el historial completo, con filtros y totales, usa historial."""
        user = get_user(ctx)
        t = _find(user, tricount)
        rows = _rows(t)
        cuantos = max(1, min(int(cuantos), 200))
        return {"tricount": t.title, "moneda": t.currency, "total_movimientos": len(rows),
                "mostrando": min(cuantos, len(rows)), "movimientos": rows[:cuantos]}

    @mcp.tool()
    def historial(
        ctx: Context,
        tricount: str | None = None,
        desde: str | None = None,
        hasta: str | None = None,
        pagado_por: str | None = None,
        buscar: str | None = None,
        tipo: str | None = None,
        pagina: int = 1,
        por_pagina: int = 100,
        con_reparto: bool = True,
    ) -> dict:
        """Historial COMPLETO de un tricount, del más reciente al más antiguo,
        con totales. Incluye gastos, ingresos y reembolsos (también los ya
        saldados).

        - desde / hasta: fechas "AAAA-MM-DD", "DD/MM/AAAA", "hoy" o "ayer".
        - pagado_por: solo los que pagó ese miembro.
        - buscar: texto en el concepto (sin distinguir tildes ni mayúsculas).
        - tipo: "gasto", "ingreso" o "reembolso".
        - pagina / por_pagina: paginación (máx. 200 por página). Si
          total_paginas > 1, pide las siguientes páginas para verlo todo.
        - con_reparto: incluye cuánto le toca a cada persona en cada movimiento.
        El "resumen" se calcula sobre TODOS los movimientos filtrados, no solo
        sobre la página.
        """
        user = get_user(ctx)
        t = _find(user, tricount)
        todos = _rows(t)
        rows = filter_rows(
            todos, desde=parse_date(desde), hasta=parse_date(hasta),
            pagado_por=_member(t, pagado_por).display_name if pagado_por else None,
            buscar=buscar, tipo=tipo,
        )
        page, pagina, total_paginas = paginate(rows, pagina, por_pagina)
        if not con_reparto:
            page = [{k: v for k, v in r.items() if k != "reparto"} for r in page]
        return {
            "tricount": t.title, "moneda": t.currency,
            "total_en_tricount": len(todos), "total_filtrados": len(rows),
            "pagina": pagina, "total_paginas": total_paginas,
            "resumen": summarize(rows),
            "movimientos": page,
        }

    @mcp.tool()
    def exportar_csv(ctx: Context, tricount: str | None = None) -> dict:
        """Todo el historial de un tricount en CSV (separador ';', decimales con
        coma), con una columna por miembro con su parte. Útil para pasarlo a
        una hoja de cálculo."""
        user = get_user(ctx)
        t = _find(user, tricount)
        rows = _rows(t)
        miembros = [m.display_name for m in _activos(t)]
        return {"tricount": t.title, "moneda": t.currency, "movimientos": len(rows),
                "csv": to_csv(rows, miembros)}

    @mcp.tool()
    def quitar_tricount(ctx: Context, tricount: str) -> dict:
        """Quita un tricount de tu lista. NO lo borra: el tricount y sus gastos
        siguen intactos, y se puede volver a registrar con su enlace."""
        user = get_user(ctx)
        t = _find(user, tricount)
        user.api().leave_tricount(t)
        log(user, f"Tricount quitado de la lista: '{t.title}'")
        return {"ok": True, "quitado": t.title, "enlace_para_volver": share_link(t.public_identifier_token)}

    return mcp




# --------------------------------------------------------------------------
# Usuarios: fijos (variables de entorno) y autorregistrados (/registro)
# --------------------------------------------------------------------------

SERVER_KEY = os.environ.get("SERVER_KEY", "").strip()
INVITE_CODE = os.environ.get("INVITE_CODE", "").strip()

STATIC_USERS: dict[str, User] = {}   # secreto -> usuario fijo
DYNAMIC_USERS: dict[str, User] = {}  # id -> usuario autorregistrado
_dyn_lock = threading.Lock()
_CURRENT_USER: contextvars.ContextVar[User | None] = contextvars.ContextVar("tricount_user", default=None)


def _dynamic_user(user_id: str) -> User:
    with _dyn_lock:
        u = DYNAMIC_USERS.get(user_id)
        if u is None:
            u = User(
                name=f"u-{user_id[:6]}", secret="", creds_b64="", initial_keys=[],
                derived=lambda uid=user_id: derive_credentials(SERVER_KEY, uid),
            )
            DYNAMIC_USERS[user_id] = u
        return u


def resolve_path(path: str) -> User | None:
    """Usuario al que corresponde una ruta /<secreto>/mcp o /u/<token>/mcp."""
    parts = [p for p in path.split("/") if p]
    if len(parts) == 3 and parts[0] == "u" and parts[2] == "mcp":
        uid = verify_token(SERVER_KEY, parts[1])
        return _dynamic_user(uid) if uid else None
    if len(parts) == 2 and parts[1] == "mcp":
        return STATIC_USERS.get(parts[0])
    return None


def current_user(ctx: Context) -> User:
    """Usuario de la petición en curso (lo marca UserRouter)."""
    u = None
    try:
        u = ctx.request_context.request.scope.get("tricount_user")
    except Exception:  # noqa: BLE001
        pass
    u = u or _CURRENT_USER.get()
    if u is None:
        raise RuntimeError("No se pudo identificar al usuario de esta conexión.")
    return u


class UserRouter:
    """Envía /<secreto>/mcp y /u/<token>/mcp al servidor MCP (marcando el
    usuario) y el resto a la web. Cualquier otra ruta a /mcp devuelve 404."""

    def __init__(self, mcp_app, web_app):
        self.mcp_app, self.web_app = mcp_app, web_app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.web_app(scope, receive, send)
        path = scope.get("path", "")
        if path.rstrip("/").endswith("/mcp") or path.rstrip("/") == "/mcp":
            user = resolve_path(path)
            if user is None:
                from starlette.responses import PlainTextResponse
                return await PlainTextResponse("Not Found", status_code=404)(scope, receive, send)
            scope = dict(scope, path="/mcp", raw_path=b"/mcp", tricount_user=user)
            token = _CURRENT_USER.set(user)
            try:
                return await self.mcp_app(scope, receive, send)
            finally:
                _CURRENT_USER.reset(token)
        return await self.web_app(scope, receive, send)


# --------------------------------------------------------------------------
# Página de registro
# --------------------------------------------------------------------------

_fails: dict[str, list[float]] = {}

PAGE = """<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Tricount-Pro · Registro</title>
<style>
body{{font-family:system-ui,-apple-system,sans-serif;max-width:560px;margin:0 auto;padding:24px 18px;
color:#1d2327;background:#f6f7f9;line-height:1.5}}
h1{{font-size:1.5rem;margin:0 0 4px}} .sub{{color:#5b6670;margin:0 0 20px}}
.card{{background:#fff;border-radius:14px;padding:20px;box-shadow:0 1px 3px rgba(0,0,0,.08);margin-bottom:16px}}
label{{display:block;font-weight:600;margin:12px 0 6px}}
input{{width:100%;box-sizing:border-box;font-size:1rem;padding:12px;border:1px solid #cfd6dc;border-radius:10px}}
button{{width:100%;margin-top:16px;font-size:1rem;padding:13px;border:0;border-radius:10px;background:#1a7f5a;color:#fff;font-weight:600}}
.url{{font-family:ui-monospace,monospace;font-size:.85rem;word-break:break-all;background:#eef6f2;padding:12px;border-radius:10px}}
.err{{color:#b42318;font-weight:600}} ol{{padding-left:20px}} li{{margin:6px 0}} small{{color:#5b6670}}
</style></head><body>
<h1>Tricount-Pro</h1><p class="sub">Gestiona tus tricounts desde Claude o ChatGPT.</p>
{content}
</body></html>"""

FORM = """<div class="card"><form method="post" action="/registro">
{error}
<label for="code">Código de invitación</label>
<input id="code" name="code" type="password" autocomplete="off" required>
<label for="name">Tu nombre <small>(opcional, solo para identificarte en los logs)</small></label>
<input id="name" name="name" maxlength="40" autocomplete="off">
<button type="submit">Crear mi conector</button>
</form></div>"""

DONE = """<div class="card"><p><b>¡Listo{name}!</b> Esta es tu URL personal:</p>
<div class="url" id="u">{url}</div>
<button type="button" onclick="navigator.clipboard.writeText(document.getElementById('u').textContent).then(()=>this.textContent='Copiada ✓')">Copiar URL</button>
<p class="err">Guárdala ahora: no se puede recuperar. Es como una contraseña, no la compartas.</p></div>
<div class="card"><b>Claude</b><ol>
<li>Ajustes → Conectores → Añadir conector personalizado.</li>
<li>Nombre: Tricount. URL: la de arriba.</li>
<li>En un chat nuevo, activa el conector y prueba: «¿qué tricounts tengo?»</li></ol>
<b>ChatGPT</b><ol><li>Añade un servidor MCP personalizado con la misma URL, sin autenticación.</li></ol></div>
<div class="card"><b>Primeros pasos</b><ol>
<li>Registra tus tricounts: «registra este tricount: https://tricount.com/t…» (el enlace sale en Compartir, en la app).</li>
<li>O crea uno: «crea un tricount "Viaje" con Ana, Luis y yo».</li>
<li>Añade gastos: «45,70 € de cena, pagó Ana, entre Luis y yo».</li></ol></div>"""


def build_web(mcp: FastMCP):
    from starlette.applications import Starlette
    from starlette.responses import HTMLResponse, PlainTextResponse, RedirectResponse
    from starlette.routing import Route

    async def home(request):
        if request.method == "HEAD":
            return PlainTextResponse("ok")
        return RedirectResponse("/registro")

    async def registro(request):
        if not (SERVER_KEY and INVITE_CODE):
            return HTMLResponse(PAGE.format(content='<div class="card">El registro está desactivado.</div>'))
        if request.method == "GET":
            return HTMLResponse(PAGE.format(content=FORM.format(error="")))

        ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "?")).split(",")[0].strip()
        now = time.time()
        recent = [t for t in _fails.get(ip, []) if now - t < 600]
        _fails[ip] = recent
        if len(recent) >= 5:
            return HTMLResponse(PAGE.format(content=FORM.format(
                error='<p class="err">Demasiados intentos. Espera unos minutos.</p>')), status_code=429)

        form = urllib.parse.parse_qs((await request.body()).decode("utf-8", "replace"))
        code = (form.get("code") or [""])[0].strip()
        name = re.sub(r"[^\w .-]", "", (form.get("name") or [""])[0]).strip()[:40]
        if not hmac.compare_digest(code.encode(), INVITE_CODE.encode()):
            recent.append(now)
            await asyncio.sleep(1)
            return HTMLResponse(PAGE.format(content=FORM.format(
                error='<p class="err">Código de invitación incorrecto.</p>')), status_code=403)

        token = new_token(SERVER_KEY)
        uid = verify_token(SERVER_KEY, token)
        print(f"[registro] Nuevo usuario u-{uid[:6]}" + (f" ({name})" if name else ""), flush=True)
        base = f"https://{request.headers.get('host', request.url.netloc)}"
        url = f"{base}/u/{token}/mcp"
        return HTMLResponse(PAGE.format(content=DONE.format(
            url=html.escape(url), name=f", {html.escape(name)}" if name else "")))

    @contextlib.asynccontextmanager
    async def lifespan(app):
        async with mcp.session_manager.run():
            yield

    return Starlette(
        routes=[
            Route("/", home, methods=["GET", "HEAD"]),
            Route("/registro", registro, methods=["GET", "POST"]),
        ],
        lifespan=lifespan,
    )


def build_app():
    mcp = build_server(current_user)
    mcp_app = mcp.streamable_http_app()  # crea session_manager (lo arranca el lifespan de la web)
    return UserRouter(mcp_app, build_web(mcp))


def warm_up(users: list[User]) -> None:
    """Conecta los usuarios fijos al arrancar y registra sus claves iniciales."""
    for u in users:
        try:
            api = u.api()
            for k in u.initial_keys:
                try:
                    api.join_tricount(k)
                except Exception as e:  # noqa: BLE001
                    print(f"[{u.name}] AVISO: no se pudo registrar {k}: {_http_detail(e)}", flush=True)
            titulos = [t.title for t in api.list_tricounts()]
            print(f"[{u.name}] Conectado. Tricounts: {', '.join(titulos) or '(ninguno)'}", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[{u.name}] AVISO: no se pudo conectar con Tricount: {_http_detail(e)}", flush=True)


if __name__ == "__main__":
    import uvicorn

    users = load_users()
    STATIC_USERS.update({u.secret: u for u in users})
    if not users and not SERVER_KEY:
        raise SystemExit("Configura SERVER_KEY (y INVITE_CODE) o al menos un usuario fijo (MCP_SECRET).")
    if SERVER_KEY and len(SERVER_KEY) < 32:
        raise SystemExit("SERVER_KEY debe tener al menos 32 caracteres.")
    print("Usuarios fijos: " + (", ".join(u.name for u in users) or "(ninguno)"), flush=True)
    print("Autorregistro: " + ("activado en /registro" if SERVER_KEY and INVITE_CODE else "desactivado"), flush=True)
    warm_up(users)
    # access_log=False: así las URLs secretas no aparecen en los logs.
    uvicorn.run(build_app(), host="0.0.0.0", port=PORT, access_log=False)

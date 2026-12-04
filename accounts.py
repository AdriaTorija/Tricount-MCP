"""
Cuentas de usuario sin base de datos.

Cada usuario se identifica con un token que va en su URL:
    /u/<token>/mcp       token = <id>.<firma>
- <id> es aleatorio (se genera en /registro).
- <firma> = HMAC(SERVER_KEY, id): solo el servidor puede emitir tokens válidos.

Sus credenciales de Tricount se DERIVAN de HMAC(SERVER_KEY, id), así que son
siempre las mismas sin guardarlas en ningún sitio:
- app_id: un UUID calculado a partir de esa semilla;
- clave pública RSA: generada de forma determinista con esa semilla (la
  librería nunca usa la clave privada; solo se envía la pública).

IMPORTANTE: si cambias SERVER_KEY, todos los usuarios pasan a tener cuentas
nuevas y vacías (sus tricounts siguen existiendo, pero tendrán que volver a
registrarlos con el enlace).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import random
import secrets
import uuid

_SMALL_PRIMES = [p for p in range(3, 2000) if all(p % d for d in range(2, int(p ** 0.5) + 1))]


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def _sig(server_key: str, user_id: str) -> str:
    mac = hmac.new(server_key.encode(), f"user:{user_id}".encode(), hashlib.sha256).digest()
    return _b64(mac[:16])


def new_token(server_key: str) -> str:
    """Crea un token de usuario nuevo, firmado."""
    user_id = _b64(secrets.token_bytes(16))
    return f"{user_id}.{_sig(server_key, user_id)}"


def verify_token(server_key: str, token: str) -> str | None:
    """Devuelve el id de usuario si el token es válido; si no, None."""
    if not server_key or not token or token.count(".") != 1:
        return None
    user_id, sig = token.split(".")
    if len(user_id) < 20 or not hmac.compare_digest(sig, _sig(server_key, user_id)):
        return None
    return user_id


def _seed(server_key: str, user_id: str) -> bytes:
    return hmac.new(server_key.encode(), f"tricount-account:{user_id}".encode(), hashlib.sha512).digest()


def _is_probable_prime(n: int, rng: random.Random, rounds: int = 40) -> bool:
    if n < 2:
        return False
    for p in _SMALL_PRIMES:
        if n % p == 0:
            return n == p
    d, r = n - 1, 0
    while d % 2 == 0:
        d //= 2
        r += 1
    for _ in range(rounds):
        a = rng.randrange(2, n - 2)
        x = pow(a, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def _prime(bits: int, rng: random.Random, e: int) -> int:
    while True:
        c = rng.getrandbits(bits) | (1 << (bits - 1)) | (1 << (bits - 2)) | 1
        if (c - 1) % e and _is_probable_prime(c, rng):
            return c


def derive_credentials(server_key: str, user_id: str) -> tuple[str, str]:
    """(app_id, clave_publica_pem) deterministas para este usuario."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    seed = _seed(server_key, user_id)
    app_id = str(uuid.UUID(bytes=hashlib.sha256(b"app-id" + seed).digest()[:16], version=4))
    rng = random.Random(int.from_bytes(hashlib.sha512(b"rsa" + seed).digest(), "big"))
    e = 65537
    while True:
        p = _prime(1024, rng, e)
        q = _prime(1024, rng, e)
        n = p * q
        if p != q and n.bit_length() == 2048:
            break
    pem = (
        rsa.RSAPublicNumbers(e, n).public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.PKCS1)
        .decode("utf-8")
    )
    return app_id, pem

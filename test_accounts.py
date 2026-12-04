"""Pruebas de accounts.py. Ejecuta: python test_accounts.py (necesita `cryptography`)."""

import time

from accounts import derive_credentials, new_token, verify_token

K = "clave-del-servidor-de-prueba-1234567890"

t = new_token(K)
uid = verify_token(K, t)
assert uid and t.startswith(uid + ".")
assert verify_token("otra-clave", t) is None
assert verify_token(K, t[:-1] + ("A" if t[-1] != "A" else "B")) is None
assert verify_token(K, "basura") is None
assert verify_token(K, "") is None
assert verify_token("", t) is None
assert new_token(K) != t

t0 = time.time()
a1 = derive_credentials(K, uid)
dt = time.time() - t0
a2 = derive_credentials(K, uid)
assert a1 == a2, "debe ser determinista"
b = derive_credentials(K, verify_token(K, new_token(K)))
assert b[0] != a1[0] and b[1] != a1[1], "usuarios distintos -> cuentas distintas"
c = derive_credentials("otra-clave", uid)
assert c[0] != a1[0], "otra SERVER_KEY -> otra cuenta"
assert a1[1].startswith("-----BEGIN RSA PUBLIC KEY-----")

from cryptography.hazmat.primitives import serialization  # noqa: E402

key = serialization.load_pem_public_key(a1[1].encode())
assert key.key_size == 2048 and key.public_numbers().e == 65537
print(f"Todas las pruebas OK (derivar una cuenta tarda {dt:.2f} s)")

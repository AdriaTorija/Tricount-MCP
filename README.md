# Tricount-MCP

Servidor MCP para gestionar **varios tricounts** desde Claude (o ChatGPT):
registrar los que ya tienes, crear nuevos, añadir miembros, gastos y
reembolsos, y ver saldos con una propuesta para saldar cuentas.

> ⚠️ Usa una API **no oficial** de Tricount (librería `tricount-api`, obtenida
> por ingeniería inversa). Puede dejar de funcionar si bunq la cambia.

## Cómo funciona la "cuenta"

La librería no permite iniciar sesión con tu cuenta personal de Tricount.
El servidor usa su propia cuenta de *dispositivo* (`TRICOUNT_CREDENTIALS_B64`)
y en ella guarda tus tricounts:

- **Tricounts que ya tienes:** se registran una vez con su enlace
  ("registra este tricount: https://tricount.com/tXXXX").
- **Tricounts nuevos:** se crean desde Claude y te devuelve el enlace. Ábrelo
  en el móvil para que aparezca también en tu app.

Si reutilizas las credenciales de la versión anterior, los tricounts que ya
había registrado aparecen automáticamente.

## Herramientas

| Herramienta | Qué hace |
|---|---|
| `listar_tricounts` | Todos los tricounts registrados |
| `ver_tricount` | Miembros, moneda y enlace de uno |
| `registrar_tricount` | Añade un tricount existente a partir de su enlace |
| `crear_tricount` | Crea un tricount nuevo con sus miembros |
| `anadir_miembros` | Añade miembros a un tricount |
| `anadir_gasto` | Gasto a partes iguales (al céntimo), por importes o por proporciones, con categoría y fecha |
| `registrar_reembolso` | "Chema le ha devuelto 15 € a Tori" |
| `ver_saldos` | Saldos y propuesta de pagos para saldar |
| `ultimos_gastos` | Últimos movimientos (hasta 200) |
| `historial` | Historial completo con filtros (fechas, quién pagó, texto, tipo), paginación y totales |
| `exportar_csv` | Todo el historial en CSV, con la parte de cada miembro |
| `soy_yo` | Indica qué miembro eres, para que tus gastos salgan como añadidos por ti |
| `quitar_tricount` | Lo quita de la lista del servidor (no lo borra) |

No hay herramientas para borrar gastos, miembros ni tricounts.

## Usuarios: autorregistro (recomendado)

Cualquiera con el **código de invitación** puede crear su propio conector sin
que tengas que tocar Render:

1. Entra en `https://TU-APP.onrender.com/registro` desde el móvil.
2. Pone el código de invitación y, si quiere, su nombre.
3. Recibe su URL personal `https://TU-APP.onrender.com/u/<token>/mcp` con las
   instrucciones para Claude y ChatGPT.

Cada usuario tiene **su propia cuenta de Tricount**: solo ve los tricounts que
él registra o crea. No hay base de datos: la cuenta se calcula a partir del
token y de `SERVER_KEY`, así que sigue siendo la misma tras reiniciar.

- **La URL no se puede recuperar.** Si alguien la pierde, se registra de nuevo
  y vuelve a registrar sus tricounts con su enlace (los tricounts no se pierden).
- **No cambies nunca `SERVER_KEY`**: todos los usuarios pasarían a tener
  cuentas nuevas y vacías.
- Para dejar de admitir registros, cambia o borra `INVITE_CODE`. Las URLs ya
  emitidas siguen funcionando.
- Tras 5 intentos fallidos de código desde una misma IP, se bloquea 10 minutos.
- Las URLs no se escriben en los logs.

## Usuarios fijos (opcional, como en versiones anteriores)

Siguen funcionando, en `https://TU-APP.onrender.com/<secreto>/mcp`:

- uno: `MCP_SECRET`, `TRICOUNT_CREDENTIALS_B64`, `TRICOUNT_KEYS`;
- varios: `TRICOUNT_USERS=adria,chema` y `MCP_SECRET_<NOMBRE>`,
  `TRICOUNT_CREDENTIALS_B64_<NOMBRE>`, `TRICOUNT_KEYS_<NOMBRE>`.

Sirve para conservar una cuenta antigua con sus tricounts ya registrados.

## Despliegue en Render

1. *New → Web Service* → repo `Tricount-Pro` → Docker → plan Free.
2. Variables de entorno (solo una vez):

   | Variable | Valor |
   |---|---|
   | `SERVER_KEY` | ≥ 32 caracteres aleatorios. No la cambies nunca. |
   | `INVITE_CODE` | el código que darás a quien quiera usarlo |
   | `MCP_SECRET` + `TRICOUNT_CREDENTIALS_B64` | opcional: tu cuenta antigua |

3. En los logs: `Autorregistro: activado en /registro`.
4. Abre `/registro`, crea tu conector y añádelo en Claude.

Quien administra Render puede ver las variables y los logs del servidor.

## Ejemplos

- "¿Qué tricounts tengo?"
- "Añade al de Alpes 45,70 € de cena de ayer, pagó Tori, entre Chema, Joan y Adria"
- "Crea un tricount 'Piso Gràcia' con Adria, Chema y Joan"
- "¿Cómo saldamos las cuentas del viaje?"
- "Chema le ha devuelto 15,24 € a Tori en Alpes"

## Pruebas

`python test_logic.py` prueba la lógica (búsqueda de nombres, repartos al
céntimo, fechas y liquidación) sin instalar nada. `python test_accounts.py`
prueba los tokens y la derivación de cuentas (necesita `cryptography`).

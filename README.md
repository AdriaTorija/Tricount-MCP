# Tricount-Pro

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
| `ultimos_gastos` | Últimos movimientos |
| `quitar_tricount` | Lo quita de la lista del servidor (no lo borra) |

No hay herramientas para borrar gastos, miembros ni tricounts.

## Usuarios separados

Un mismo servidor puede dar servicio a varias personas. Cada usuario tiene:

- **su propia URL secreta**: `https://TU-APP.onrender.com/<su secreto>/mcp`;
- **su propia cuenta de Tricount** (sus credenciales), así que solo ve los
  tricounts que él ha registrado o creado. El aislamiento lo hace la propia
  API de Tricount: aunque hubiera un fallo en el servidor, la cuenta de un
  usuario no puede listar los tricounts de otro.

Una URL con un secreto que no existe devuelve 404.

## Despliegue en Render

1. *New → Web Service* → repo `Tricount-Pro` → Docker → plan Free.
2. Variables de entorno (ejemplo con dos usuarios, `adria` y `chema`):

   | Variable | Valor |
   |---|---|
   | `TRICOUNT_USERS` | `adria,chema` |
   | `MCP_SECRET_ADRIA` | secreto largo y aleatorio de Adria |
   | `TRICOUNT_CREDENTIALS_B64_ADRIA` | credenciales de Adria (las de la versión anterior) |
   | `MCP_SECRET_CHEMA` | otro secreto, distinto |
   | `TRICOUNT_CREDENTIALS_B64_CHEMA` | vacío la primera vez (ver abajo) |
   | `TRICOUNT_KEYS_<NOMBRE>` | opcional: enlaces a registrar al arrancar, separados por comas |

3. Si un usuario no tiene credenciales, al arrancar aparecen en los logs entre
   `=== NUEVAS CREDENCIALES de 'chema' ===` y `=== FIN CREDENCIALES ===`.
   Cópialas en su variable `TRICOUNT_CREDENTIALS_B64_<NOMBRE>` y guarda.
4. En los logs debe salir `[adria] Conectado. Tricounts: …` para cada usuario.
5. Cada persona añade en Claude su conector con **su** URL.

**Para añadir a alguien más:** añade su nombre a `TRICOUNT_USERS`, crea su
`MCP_SECRET_<NOMBRE>`, guarda, copia sus credenciales de los logs y pásale su URL.

**Modo de un solo usuario:** si no defines `TRICOUNT_USERS`, se usan
`MCP_SECRET`, `TRICOUNT_CREDENTIALS_B64` y `TRICOUNT_KEYS`, como antes.

Las credenciales de cada usuario son como su contraseña: no se pueden repetir
entre usuarios (el servidor no arranca si coinciden) y no deben compartirse.
Quien administra Render puede ver todas las variables y los logs.

## Ejemplos

- "¿Qué tricounts tengo?"
- "Añade al de Alpes 45,70 € de cena de ayer, pagó Tori, entre Chema, Joan y Adria"
- "Crea un tricount 'Piso Gràcia' con Adria, Chema y Joan"
- "¿Cómo saldamos las cuentas del viaje?"
- "Chema le ha devuelto 15,24 € a Tori en Alpes"

## Pruebas

`python test_logic.py` prueba la lógica (búsqueda de nombres, repartos al
céntimo, fechas y liquidación) sin instalar nada.

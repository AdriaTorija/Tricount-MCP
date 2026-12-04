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

## Despliegue en Render

1. *New → Web Service* → repo `Tricount-Pro` → Docker → plan Free.
2. Variables de entorno:
   - `MCP_SECRET`: cadena larga y aleatoria.
   - `TRICOUNT_CREDENTIALS_B64`: las mismas credenciales que la versión anterior.
   - `TRICOUNT_KEYS` (opcional): claves o enlaces a registrar al arrancar,
     separados por comas.
3. En los logs deberían salir las líneas `Tricount registrado: '…'`.
4. Conector en Claude: `https://TU-APP.onrender.com/TU_MCP_SECRET/mcp`.

## Ejemplos

- "¿Qué tricounts tengo?"
- "Añade al de Alpes 45,70 € de cena de ayer, pagó Tori, entre Chema, Joan y Adria"
- "Crea un tricount 'Piso Gràcia' con Adria, Chema y Joan"
- "¿Cómo saldamos las cuentas del viaje?"
- "Chema le ha devuelto 15,24 € a Tori en Alpes"

## Pruebas

`python test_logic.py` prueba la lógica (búsqueda de nombres, repartos al
céntimo, fechas y liquidación) sin instalar nada.

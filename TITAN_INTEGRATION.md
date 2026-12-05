# Integración Datos Históricos ↔ Titán

Datos Históricos es el módulo de Titán que guarda en local los datos de OKX. Se comunica solo dentro del
mismo PC (loopback) con el protocolo `titan-bridge-v1`. Sin nube, sin claves y sin órdenes. Es de
**solo lectura** para Titán: las demás apps no escriben aquí.

## 1. Cómo encuentra Titán a Datos Históricos

Dirección por defecto: `http://127.0.0.1:4330` (si está ocupado, prueba 4331, 4332…).
NautiLab usa 4310 y Régimen 4320.

Mientras la app está abierta, la dirección real queda en `datos/runtime.json`; se borra al cerrar:

```json
{ "appId": "datos-historicos", "protocol": "titan-bridge-v1", "version": "1.1.0",
  "url": "http://127.0.0.1:4330", "port": 4330, "pid": 1234,
  "health": "http://127.0.0.1:4330/api/health",
  "data": "http://127.0.0.1:4330/api/titan/" }
```

Si la app se cerró a la fuerza, `runtime.json` puede quedar desactualizado: confirmar siempre con
`/api/health` antes de usar la dirección.

## 2. Rutas (GET)

Tiempos en **milisegundos UTC**; los intervalos son `[desde, hasta)`. `inst` es el instrumento de OKX:
`BTC-USDT` (spot) o `BTC-USDT-SWAP` (perpetuo).

| Ruta | Parámetros | Respuesta |
|---|---|---|
| `/api/health` | — | `{ ok, appId, version, protocol }` |
| `/api/titan/instrumentos` | — | `{ activos, con_datos }` |
| `/api/titan/cobertura` | — | `{ series, huecos }` por instrumento: desde/hasta y si el histórico está completo |
| `/api/titan/velas` | `inst`, `tf` (1m 5m 15m 1H 4H 1D 1W), `clase` (precio, mark, indice), `desde`, `hasta`, `limite` (≤100 000, def. 10 000) | `{ filas:[{ts,o,h,l,c,vol,vol_base,vol_quote}], siguiente }` |
| `/api/titan/funding` | `inst`, `desde`, `hasta` | `{ filas:[{ts,tasa}] }` |
| `/api/titan/metricas` | `inst`, `tipo` (oi, long_short, taker), `periodo` (5m, 1D), `desde`, `hasta` | `{ filas:[{ts,v1,v2,v3}] }` |
| `/api/titan/huecos` | `inst`, `tipo` opcional (p. ej. `velas_precio_1H`, `trades`) | `{ huecos:[{tipo,desde,hasta,estado}] }` |

**Paginación de velas:** si `siguiente` no es `null`, repetir la petición con `desde=siguiente`.

Columnas de velas: `vol` = moneda base en spot y contratos en perpetuo; `vol_base` = moneda base;
`vol_quote` = USDT. `mark` e `indice` no traen volumen. Solo hay velas **cerradas**; 1D y 1W en UTC.
`metricas`: `oi` v1=contratos, v2=moneda, v3=USD; `long_short` v1=ratio; `taker` v1=venta, v2=compra.

Trades, libro y liquidaciones (Parquet) no se sirven por HTTP por su tamaño: leerlos con el módulo
Python `app.lectura` usando `python\python.exe` de esta carpeta (ver README).

## 3. Cómo debe usarlos Titán

- **Consultar siempre `/api/titan/huecos`** antes de tratar un periodo como continuo. Estados:
  `abierto` (sin captura), `pendiente` (puesta al día a medias) y `sin_datos_okx`.
- Un histórico con `completo: false` en `cobertura` todavía no llega a su inicio.
- El servidor solo atiende peticiones con `Host` local (`127.0.0.1` o `localhost` y el puerto real).

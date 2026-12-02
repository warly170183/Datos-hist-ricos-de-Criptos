# Titán · Recopilador de datos históricos de criptos

Descarga, graba y conserva en local datos de OKX (spot y perpetuo USDT). No usa claves ni envía órdenes.

## Instalar y usar (Windows)
1. Instala Python 3.11 o superior.
2. Doble clic en `instalar.bat` (una vez).
3. Doble clic en `iniciar.bat`. Se abre http://127.0.0.1:8765
4. Para cerrar: Ctrl+C en la ventana negra.

Primera vez, para comprobar la conexión: `.venv\Scripts\python -m app.diagnostico`

## Qué guarda
| Automático | Solo con la app abierta | Bajo demanda (panel) |
|---|---|---|
| Velas 1m-1W, mark, índice | Trades | Trades antiguos (desde 2021-09) |
| Funding | Libro 50 niveles, 1 foto/s | Libro antiguo (desde 2023-03) |
| Interés abierto, long/short, taker | Liquidaciones | |

La primera descarga del histórico completo dura horas (varias sesiones) y se reanuda sola. Calcula del orden de 10 GB solo en velas.

El libro antiguo ocupa mucho: BTC perpetuo, 250-460 MB comprimidos **por día**. El panel muestra el tamaño antes de bajar.

## Cambiar de PC
Cierra la app y **copia la carpeta entera** (incluida `datos/`). En el PC nuevo ejecuta `instalar.bat`.
`datos/` no se sube a GitHub: clonar el repo no trae tus datos.

## Usar los datos desde Titán
```python
from app import lectura
lectura.velas("BTC-USDT-SWAP", "1H")          # lista de dicts
lectura.funding("BTC-USDT-SWAP")
lectura.metricas("BTC-USDT-SWAP", "oi", "5m")
lectura.trades(inst, desde_ms, hasta_ms)      # tabla pyarrow
lectura.libro(inst, desde_ms, hasta_ms)       # grabado en vivo
lectura.libro_oficial(inst, desde_ms, hasta_ms)
lectura.liquidaciones(inst)
lectura.huecos(inst)                          # consultar SIEMPRE
```

## Cosas que conviene saber
- Tiempos en milisegundos UTC. Solo se guardan velas cerradas.
- Un histórico marcado como "descargando" aún no llega al principio.
- Huecos: `abierto`, `pendiente` (descarga a medias) o `sin_datos_okx`.
- Los trades en vivo vienen agrupados por OKX; los archivos oficiales los sustituyen al leer con `lectura.trades`.
- En perpetuos, las cantidades de trades, libro y liquidaciones van en **contratos**.
- Añadir o quitar un activo reinicia la conexión en vivo (deja un hueco de segundos).
- Lee Parquet siempre a través de `lectura`, que evita duplicados.

## Pruebas
`pip install pytest` y `python -m pytest -q`

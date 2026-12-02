# Titán — Recopilador de datos históricos (diseño)

Fecha: 2026-12-02 · Estado: **aprobado por Warly (2026-12-02)**

## 1. Intención
Módulo de Titán que descarga, graba y conserva en local los datos de las criptos seleccionadas. Los usarán el análisis técnico y las opciones de trading de Titán (y, más adelante, su aprendizaje automático).

## 2. Decisiones de Warly
- Recopilar todos los datos que sea posible.
- Funciona en su PC, unas 3-4 h al día.
- Si Titán se mueve a otro PC, los datos van dentro de Titán.
- Activos iniciales: BTC, ETH, TRX, SUI. Poder añadir otros; al seleccionarlos se descargan solos.
- Descargar todo el histórico de velas disponible.
- Opción A: Python + SQLite + Parquet.
- Código en https://github.com/warly170183/Datos-hist-ricos-de-Criptos; después seguirá en local con la extensión de Claude.
- Los datos en tiempo real de otras apps de Titán conviven con este histórico.

## 3. Enfoques considerados
| Opción | A favor | En contra |
|---|---|---|
| **A. Python, SQLite + Parquet (elegida)** | Compacto, bueno para análisis y ML | Más complejo |
| B. Python, solo SQLite | Simple | Crece y se ralentiza con libro de órdenes |
| C. Node, mixto | Un lenguaje si el resto es JS | ML probablemente exigiría Python |

## 4. Objetivos y límites
Objetivos: histórico completo y sin huecos ocultos; puesta al día automática al abrir; portable.

No entra: análisis, señales, órdenes, claves de API, otros exchanges, recibir datos de otras apps.

Sería un fallo: perder o duplicar datos; presentar un periodo incompleto como continuo; tener que reconfigurar al cambiar de PC.

## 5. Datos (fuente: OKX, solo endpoints públicos)
Por activo: perpetuo USDT y spot (si uno no existe, se guarda el otro y se avisa).

| Dato | Cómo se obtiene | Histórico |
|---|---|---|
| Velas 1m, 5m, 15m, 1H, 4H, 1D, 1W (UTC, solo cerradas) | REST | Años atrás |
| Funding (perpetuo) | REST + archivos oficiales | Archivos desde 2022-03 |
| Velas de precio mark e índice | REST | Verificar al construir |
| Interés abierto, ratios long/short, volumen taker | REST | Limitado; verificar |
| Operaciones (trades) | Archivos oficiales + WebSocket | Archivos desde 2021-09 |
| Libro de órdenes L2 | Archivos oficiales + WebSocket | Archivos desde 2023-03 |
| Liquidaciones | WebSocket + REST reciente | Solo reciente |

Las fechas de los archivos son las de la página https://www.okx.com/en-us/historical-data; pueden variar por instrumento. El endpoint es `/api/v5/public/market-data-history`.

**Decidido:** la descarga de trades y libro histórico no es automática, sino bajo demanda por activo y rango de fechas, mostrando antes el tamaño. Tamaños medidos (comprimido, un día): libro BTC perpetuo 250-460 MB; trades BTC perpetuo 13-23 MB.

## 6. Arquitectura (propuesta)
- Un proceso Python: descargador REST, grabador WebSocket, importador de archivos y panel web en `127.0.0.1`.
- Llamadas directas a la API pública de OKX (se descartó `ccxt` al construir: no era necesaria).
- SQLite (modo WAL): activos, velas, funding, métricas, progreso de descarga, huecos.
- Parquet (zstd): trades, libro y liquidaciones, particionado por instrumento y día.
- Libro en vivo: 50 niveles por lado, una foto por segundo. Trades: todos.

Estructura:
```
titan-datos/
  app/            código
  datos/          SQLite y Parquet (excluido de git)
  tests/
  instalar.bat  iniciar.bat
  README.md  CLAUDE.md
```

## 7. Comportamiento
- **Al abrir:** se calcula lo que falta y se rellena; luego empieza la grabación en vivo.
- **Primera descarga:** reanudable si se cierra a medias; de lo más reciente a lo antiguo; respeta los límites de OKX.
- **Huecos:** cada periodo sin captura queda registrado con activo, tipo y rango. Se cierra solo si se rellena de verdad.
- **Sin duplicados:** claves únicas; escritura de Parquet en temporal y renombrado.
- **Añadir activo:** buscador sobre los instrumentos de OKX; la descarga arranca sola.
- **Quitar activo:** deja de actualizarse; los datos solo se borran si se pide y se confirma.
- **Errores y disco:** reintentos con espera; aviso y parada de escritura si queda poco espacio.
- **Una sola instancia** a la vez.

## 8. Panel
Lista de activos, buscador, progreso, cobertura y huecos por tipo de dato, espacio ocupado, estado de la conexión, botón de pausa.

## 9. Acceso desde Titán
Módulo Python de solo lectura (`velas`, `funding`, `trades`, `libro`, `huecos`) y formato de tablas documentado, para que otras apps puedan leer directamente.

## 10. Portabilidad
Rutas relativas. Para migrar: cerrar la app, copiar la carpeta entera y ejecutar `instalar.bat` (recrea el entorno). **Clonar desde GitHub no trae los datos.**

## 11. Supuestos míos
Windows; Python 3.11 o superior ya instalado en el PC; panel en español; horas guardadas en UTC.

## 12. Pruebas de aceptación
1. Cerrar a mitad de descarga y reabrir: continúa sin duplicados.
2. Una desconexión deja un hueco visible.
3. Copiar la carpeta a otra ruta: funciona con los mismos datos.
4. Añadir un quinto activo desde el panel descarga sus datos.
5. Una muestra de velas coincide con OKX.

## 13. Queda para quien construya
Librerías del panel, esquema exacto, tamaño de lotes y organización interna del código.

La prueba contra OKX real debe hacerse en un equipo con acceso a OKX.

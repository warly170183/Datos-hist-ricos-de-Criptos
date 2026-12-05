# Recopilador de datos de Titán
- Comunicación y textos en español.
- Diseño aprobado: `docs/plans/2026-12-02-recopilador-datos-design.md`. Cambios de alcance se aprueban antes.
- Windows. Python 3.12 portable en `python\` (lo crea `instalar.ps1`; fuera de git). Desarrollo: `.venv` con Python 3.12 + pytest.
- Pruebas: `.venv\Scripts\python -m pytest -q`. Conexión real: `python\python.exe -m app.diagnostico`.
- Titán: puerto 4330 (NautiLab 4310, Régimen 4320), `titan-bridge-v1`, `datos/runtime.json`, rutas en `TITAN_INTEGRATION.md`. Subir `config.VERSION` al publicar.
- Invariantes: nunca duplicar; nunca presentar un periodo incompleto como continuo; rutas relativas; `datos/` y `python/` fuera de git; solo endpoints públicos; panel solo en 127.0.0.1.
- Arreglos de datos ya guardados: migración única en `DB._migrar` (tabla `meta`).
- Verificado 2026-12-05 en Windows contra OKX real: REST, WebSocket (puerto 443), velas idénticas a OKX, copia de la carpeta a otra ruta sin Python del sistema.

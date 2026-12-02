# Recopilador de datos de Titán
- Comunicación y textos en español.
- Diseño aprobado: `docs/plans/2026-12-02-recopilador-datos-design.md`. Cambios de alcance se aprueban antes.
- Python 3.11+, Windows. Pruebas: `python -m pytest -q`. Conexión real: `python -m app.diagnostico`.
- Invariantes: nunca duplicar; nunca presentar un periodo incompleto como continuo; rutas relativas; `datos/` fuera de git; solo endpoints públicos; panel solo en 127.0.0.1.
- Pendiente de verificar: grabación WebSocket contra OKX real y ejecución en Windows.

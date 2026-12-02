# Plan de implementación
1. Base: configuración, SQLite, cliente REST de OKX con límites y reintentos.
2. Histórico: velas (normales, mark, índice), funding, métricas, liquidaciones; reanudable; huecos.
3. Grabación en vivo: trades, libro 50 niveles/s, liquidaciones; huecos por desconexión.
4. Archivos oficiales: tamaño previo, descarga bajo demanda, importación, cierre de huecos.
5. Motor, panel web local, instancia única, vigilancia de disco.
6. API de lectura, diagnóstico, instaladores, documentación.
7. Pruebas automáticas, prueba real contra OKX y subida al repo.

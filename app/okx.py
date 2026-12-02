"""Cliente REST público de OKX (sin claves) con ritmo limitado y reintentos."""
import threading
import time

import requests

from . import config

# Segundos mínimos entre llamadas, por ruta (algo por debajo del límite de OKX).
RITMO = {"/api/v5/market/": 0.12, "/api/v5/public/funding-rate-history": 0.25,
         "/api/v5/rubik/": 0.5, "/api/v5/public/market-data-history": 0.6,
         "/api/v5/public/": 0.15}


class ErrorOKX(Exception):
    def __init__(self, codigo, mensaje):
        super().__init__(f"OKX {codigo}: {mensaje}")
        self.codigo = codigo


class Cliente:
    def __init__(self):
        self.sesion = requests.Session()
        self._ultimo = {}
        self._cerrojo = threading.Lock()

    def _esperar(self, ruta):
        clave = next((k for k in RITMO if ruta.startswith(k)), "/api/v5/public/")
        with self._cerrojo:
            turno = max(time.monotonic(), self._ultimo.get(clave, 0) + RITMO[clave])
            self._ultimo[clave] = turno
        time.sleep(max(0, turno - time.monotonic()))

    def get(self, ruta, intentos=5, **params):
        error = None
        for i in range(intentos):
            self._esperar(ruta)
            try:
                r = self.sesion.get(config.REST + ruta, params=params, timeout=30)
                if r.status_code == 429 or r.status_code >= 500:
                    raise requests.RequestException(f"HTTP {r.status_code}")
                j = r.json()
                if j.get("code") == "0":
                    return j["data"]
                error = ErrorOKX(j.get("code"), j.get("msg"))
                if j.get("code") not in ("50011", "50013", "50026"):  # no es transitorio
                    raise error
            except (requests.RequestException, ValueError) as e:
                error = e
            if i < intentos - 1:
                time.sleep(2 ** i)
        raise error

    def instrumentos(self, tipo):
        """{base: instId} de los pares USDT operativos."""
        sufijo = "-USDT" if tipo == "SPOT" else "-USDT-SWAP"
        return {d["instId"][:-len(sufijo)]: d["instId"]
                for d in self.get("/api/v5/public/instruments", instType=tipo)
                if d["instId"].endswith(sufijo) and d.get("state") == "live"}

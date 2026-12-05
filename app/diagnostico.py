"""Comprueba que cada fuente de OKX responde: python -m app.diagnostico"""
import json
import time

import websocket

from . import archivos, config, historico
from .okx import Cliente


def main():
    api = Cliente()
    ahora = int(time.time() * 1000)
    inst = "BTC-USDT-SWAP"
    pruebas = {"instrumentos": lambda: api.instrumentos("SWAP")}
    for clase, ruta in historico.RUTA_VELAS.items():
        i = "BTC-USDT" if clase == "indice" else inst
        pruebas[f"velas {clase}"] = lambda r=ruta, i=i: api.get(r, instId=i, bar="1H", limit=2)
    pruebas["funding"] = lambda: api.get(historico.P + "funding-rate-history", instId=inst, limit=2)
    for nombre, ruta in historico.METRICAS.items():
        pruebas[nombre] = lambda r=ruta: api.get(r, instId=inst, period="5m", limit=2)
    pruebas["archivos oficiales"] = lambda: archivos.listar(
        api, inst, "trades", ahora - 5 * archivos.DIA, ahora - 3 * archivos.DIA)

    def vivo():
        ws = websocket.create_connection(config.WS, timeout=15)
        try:
            ws.send(json.dumps({"op": "subscribe",
                                "args": [{"channel": "trades", "instId": inst}]}))
            r = json.loads(ws.recv())
            while r.get("event") == "notice":      # avisos de OKX, no son la respuesta
                r = json.loads(ws.recv())
            assert r.get("event") == "subscribe", r
            return r
        finally:
            ws.close()

    pruebas["en vivo (WebSocket)"] = vivo
    fallos = 0
    for nombre, prueba in pruebas.items():
        try:
            assert prueba(), "respuesta vacía"
            print(f"OK     {nombre}")
        except Exception as e:
            fallos += 1
            print(f"FALLO  {nombre}: {e}")
    raise SystemExit(1 if fallos else 0)


if __name__ == "__main__":
    main()

"""Grabación en vivo por WebSocket: trades, libro (50 niveles, 1 foto/s) y liquidaciones.
`ultimo` marca hasta dónde está en disco; al reconectar, lo que falte queda como hueco."""
import json
import logging
import threading
import time

import websocket

from . import config, parquet_io

log = logging.getLogger("vivo")


def ahora():
    return int(time.time() * 1000)


class Libro:
    def __init__(self):
        self.bids, self.asks, self.seq = {}, {}, None

    def aplicar(self, accion, d):
        """Devuelve False si se perdió algún mensaje."""
        if accion == "snapshot":
            self.bids, self.asks = {}, {}
        elif self.seq is None or d.get("prevSeqId") != self.seq:
            self.seq = None
            return False
        for lado, destino in (("bids", self.bids), ("asks", self.asks)):
            for nivel in d.get(lado, []):
                px, sz = float(nivel[0]), float(nivel[1])
                if sz == 0:
                    destino.pop(px, None)
                else:
                    destino[px] = sz
        self.seq = d.get("seqId")
        return True

    def foto(self, ts, n=config.NIVELES_LIBRO):
        b = sorted(self.bids.items(), reverse=True)[:n]
        a = sorted(self.asks.items())[:n]
        return {"ts": ts, "bid_px": [p for p, _ in b], "bid_sz": [s for _, s in b],
                "ask_px": [p for p, _ in a], "ask_sz": [s for _, s in a]}


class Grabador:
    def __init__(self, db, instrumentos, puede_escribir=lambda: True):
        self.db = db
        self.insts = list(instrumentos)
        self.puede_escribir = puede_escribir
        self.parar = threading.Event()
        self.conectado = False
        self._reiniciar_estado()
        self.hilo = threading.Thread(target=self._bucle, daemon=True)

    def _reiniciar_estado(self):
        self.libros = {}
        self.activos = set()      # (inst, tipo) con suscripción confirmada
        self.buffer = {}          # (inst, tipo) -> filas
        self.ultimo_msg = ahora()

    def suscripciones(self):
        args = [{"channel": c, "instId": i} for i in self.insts for c in ("trades", "books")]
        if any(i.endswith("-SWAP") for i in self.insts):
            args.append({"channel": "liquidation-orders", "instType": "SWAP"})
        return args

    def _confirmar(self, inst, tipo, ts):
        """Empieza a contar la cobertura; si ya había datos, registra el hueco."""
        if (inst, tipo) in self.activos:
            return
        f = self.db.q("SELECT ultimo FROM vivo WHERE inst=? AND tipo=?", inst, tipo)
        if f:
            if ts > f[0]["ultimo"]:
                self.db.hueco(inst, tipo, f[0]["ultimo"], ts)
            self.db.x("UPDATE vivo SET ultimo=? WHERE inst=? AND tipo=?", ts, inst, tipo)
        else:
            self.db.x("INSERT INTO vivo VALUES(?,?,?,?)", inst, tipo, ts, ts)
        self.activos.add((inst, tipo))

    def procesar(self, msg):
        self.ultimo_msg = ahora()
        if msg == "pong":
            return None
        m = json.loads(msg)
        arg = m.get("arg", {})
        canal, inst = arg.get("channel"), arg.get("instId")
        if m.get("event") == "error":
            log.warning("OKX rechazó una suscripción: %s", m.get("msg"))
            return None
        if m.get("event") == "subscribe":
            if canal == "trades":
                self._confirmar(inst, "trades", ahora())
            elif canal == "liquidation-orders":
                for i in self.insts:
                    if i.endswith("-SWAP"):
                        self._confirmar(i, "liquidaciones", ahora())
            return None
        for d in m.get("data", []):
            if canal == "trades" and inst in self.insts:
                self._confirmar(inst, "trades", ahora())
                self.buffer.setdefault((inst, "trades"), []).append(
                    {"ts": int(d["ts"]), "trade_id": int(d["tradeId"]), "lado": d["side"],
                     "precio": float(d["px"]), "cantidad": float(d["sz"])})
            elif canal == "books" and inst in self.insts:
                libro = self.libros.setdefault(inst, Libro())
                if not libro.aplicar(m.get("action"), d):
                    return "reconectar"
                self._confirmar(inst, "libro", ahora())
            elif canal == "liquidation-orders" and d.get("instId") in self.insts:
                self.buffer.setdefault((d["instId"], "liquidaciones"), []).extend(
                    parquet_io.fila_liquidacion(x) for x in d["details"])
        return None

    def fotografiar(self):
        ts = ahora()
        for inst, libro in self.libros.items():
            if libro.seq is not None:
                self.buffer.setdefault((inst, "libro"), []).append(libro.foto(ts))

    def volcar(self):
        """Escribe a disco y solo entonces adelanta la marca de cobertura."""
        if not self.puede_escribir():
            self.buffer = {}
            self.activos = set()
            return
        corte = self.ultimo_msg
        pendientes, self.buffer = self.buffer, {}
        try:
            for (inst, tipo), filas in pendientes.items():
                parquet_io.escribir(tipo, inst, filas)
        except Exception:
            self.activos = set()      # no avanzar la marca: quedará como hueco
            raise
        for inst, tipo in self.activos:
            self.db.x("UPDATE vivo SET ultimo=MAX(ultimo, ?) WHERE inst=? AND tipo=?",
                      corte, inst, tipo)

    def _sesion(self):
        ws = websocket.create_connection(config.WS, timeout=1)
        try:
            self._reiniciar_estado()
            args = self.suscripciones()
            for i in range(0, len(args), 20):
                ws.send(json.dumps({"op": "subscribe", "args": args[i:i + 20]}))
            self.conectado = True
            ping = foto = volcado = time.monotonic()
            while not self.parar.is_set():
                try:
                    msg = ws.recv()
                    if not msg or self.procesar(msg) == "reconectar":
                        return
                except websocket.WebSocketTimeoutException:
                    pass
                t = time.monotonic()
                if ahora() - self.ultimo_msg > 30_000:
                    return
                if t - ping > 15:
                    ws.send("ping")
                    ping = t
                if t - foto >= 1:
                    self.fotografiar()
                    foto = t
                if t - volcado >= 30:
                    self.volcar()
                    volcado = t
        finally:
            self.conectado = False
            ws.close()
            self.volcar()

    def _bucle(self):
        espera = 1
        while not self.parar.is_set():
            inicio = time.monotonic()
            try:
                if self.insts:
                    self._sesion()
            except Exception as e:  # la grabación debe sobrevivir a cualquier fallo de red
                log.warning("Conexión en vivo: %s", e)
            espera = 1 if time.monotonic() - inicio > 60 else min(espera * 2, 30)
            self.parar.wait(espera)

    def iniciar(self):
        self.hilo.start()

    def detener(self):
        self.parar.set()
        if self.hilo.is_alive():
            self.hilo.join(timeout=60)

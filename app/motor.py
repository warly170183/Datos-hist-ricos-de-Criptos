"""Orquesta activos, descarga histórica, grabación en vivo y descargas bajo demanda."""
import logging
import queue
import shutil
import threading
import time

from . import archivos, config, historico, parquet_io
from .db import DB
from .okx import Cliente
from .vivo import Grabador

log = logging.getLogger("motor")


class Motor:
    def __init__(self, db=None, api=None, en_vivo=True):
        self.db = db or DB()
        self.api = api or Cliente()
        self.en_vivo = en_vivo
        self.pausado = False
        self.grabador = None
        self.actividad = "Iniciando"
        self.errores = []
        self.recargar = threading.Event()
        self.salir = threading.Event()
        self.cola = queue.Queue()
        self.descarga = ""
        self._cache_inst = None
        self._cache_velas = (0, {})
        self._cerrojo = threading.RLock()

    def disco_ok(self):
        return shutil.disk_usage(config.DATOS).free > config.LIBRE_MINIMO_BYTES

    def error(self, texto):
        log.warning(texto)
        self.errores = (self.errores + [time.strftime("%H:%M ") + texto])[-8:]

    # ---- activos ----
    def disponibles(self):
        if not self._cache_inst or time.time() - self._cache_inst[0] > 3600:
            self._cache_inst = (time.time(), self.api.instrumentos("SPOT"),
                                self.api.instrumentos("SWAP"))
        return self._cache_inst[1], self._cache_inst[2]

    def anadir(self, base):
        base = base.strip().upper()
        spot, swap = self.disponibles()
        if base not in spot and base not in swap:
            raise ValueError(f"{base} no está en OKX con par USDT")
        self.db.x("INSERT OR REPLACE INTO activos VALUES(?,1,?,?)", base,
                  int(base in spot), int(base in swap))
        if base not in spot or base not in swap:
            self.error(f"{base}: solo existe {'spot' if base in spot else 'perpetuo'}")
        self.refrescar()

    def quitar(self, base, borrar=False):
        with self._cerrojo:
            self._detener_vivo()
            self.db.x("UPDATE activos SET activo=0 WHERE base=?", base)
        self.refrescar()
        if borrar:
            self.cola.put(("borrar", base))

    def activos(self):
        salida = []
        for a in self.db.q("SELECT * FROM activos WHERE activo=1 ORDER BY base"):
            nombres = config.instrumentos(a["base"])
            salida += [nombres[k] for k in ("spot", "swap") if a[k]]
        return salida

    def _borrar(self, base):
        time.sleep(2)  # deja terminar la página en curso
        if self.db.q("SELECT 1 FROM activos WHERE base=? AND activo=1", base):
            return     # se volvió a añadir antes de borrar
        for inst in config.instrumentos(base).values():
            for tabla in ("velas", "funding", "metricas", "progreso", "huecos", "vivo", "archivos"):
                self.db.x(f"DELETE FROM {tabla} WHERE inst=?", inst)
            for carpeta in list((config.DATOS / "parquet").glob(f"*/{inst}")) + \
                    list((config.DATOS / "archivos").glob(f"*/{inst}")):
                shutil.rmtree(carpeta)
        self.db.x("DELETE FROM activos WHERE base=? AND activo=0", base)

    # ---- vivo ----
    def _detener_vivo(self):
        if self.grabador:
            self.grabador.detener()
            self.grabador = None

    def refrescar(self):
        with self._cerrojo:
            self._detener_vivo()
            if self.en_vivo and not self.pausado and not self.salir.is_set():
                self.grabador = Grabador(self.db, self.activos(), self.disco_ok)
                self.grabador.iniciar()
        self.recargar.set()

    def pausar(self, valor):
        self.pausado = bool(valor)
        self.refrescar()

    # ---- histórico ----
    def tareas(self):
        """Niveles de prioridad; dentro de cada uno se alternan las series."""
        db, api = self.db, self.api
        rapido, medio, lento = [], [], []
        for inst in self.activos():
            clases = ["precio"]
            if inst.endswith("-SWAP"):
                clases += ["mark", "indice"]
                for m in historico.METRICAS:
                    for p in config.PERIODOS_METRICAS:
                        rapido.append((inst, historico.serie_metrica(db, api, inst, m, p)))
                rapido.append((inst, historico.serie_funding(db, api, inst)))
                rapido.append((inst, historico.liquidaciones_recientes(api, inst)))
                medio.append((inst, archivos.funding_antiguo(db, api, inst)))
            for clase in clases:
                for tf in config.TEMPORALIDADES:
                    nivel = lento if tf in ("1m", "5m") else medio
                    nivel.append((inst, historico.serie_velas(db, api, inst, clase, tf)))
        return [rapido, medio, lento]

    def descargar_historico(self):
        """Una pasada completa. Se interrumpe si cambian los activos o se pausa."""
        for nivel in self.tareas():
            while nivel:
                for tarea in list(nivel):
                    if self.salir.is_set() or self.recargar.is_set() or self.pausado:
                        return False
                    if not self.disco_ok():
                        self.actividad = "Detenido: queda poco espacio en disco"
                        return False
                    inst, gen = tarea
                    self.actividad = f"Descargando histórico: {inst} ({len(nivel)} series)"
                    try:
                        next(gen)
                    except StopIteration:
                        nivel.remove(tarea)
                    except Exception as e:
                        self.error(f"{inst}: {e}")
                        nivel.remove(tarea)
        return True

    def compactar(self):
        hoy = parquet_io.dia(time.time() * 1000)
        for d in (config.DATOS / "parquet").glob("*/*/????-??-??"):
            if d.name < hoy:
                parquet_io.compactar(d.parent.parent.name, d.parent.name, d.name)

    def _bucle_historico(self):
        try:
            self.compactar()
        except Exception as e:
            self.error(f"Compactación: {e}")
        while not self.salir.is_set():
            self.recargar.clear()
            if self.pausado:
                self.actividad = "En pausa"
            elif self.descargar_historico():
                self.actividad = "Histórico al día"
            # Nueva pasada cada 5 minutos o en cuanto cambie algo.
            self.recargar.wait(300 if self.disco_ok() else 60)

    # ---- bajo demanda ----
    def estimar(self, inst, tipo, desde, hasta):
        if inst not in self.activos() or tipo not in ("trades", "libro"):
            raise ValueError("Instrumento o tipo no válido")
        a, b = archivos.fecha_ms(desde), archivos.fecha_ms(hasta) + archivos.DIA
        if b <= a:
            raise ValueError("Rango de fechas no válido")
        lista = archivos.listar(self.api, inst, tipo, a, b)
        return {"archivos": len(lista), "mb": round(sum(x["mb"] for x in lista), 1),
                "libre_mb": shutil.disk_usage(config.DATOS).free // 2 ** 20}, lista

    def encolar(self, inst, tipo, desde, hasta):
        resumen, lista = self.estimar(inst, tipo, desde, hasta)
        # Los trades ocupan varias veces más mientras se convierten.
        necesario = resumen["mb"] * (4 if tipo == "trades" else 1)
        if necesario + config.LIBRE_MINIMO_BYTES / 2 ** 20 > resumen["libre_mb"]:
            raise ValueError("No hay espacio suficiente en disco")
        self.cola.put(("archivos", inst, tipo, lista))
        return resumen

    def _bucle_cola(self):
        while not self.salir.is_set():
            try:
                trabajo = self.cola.get(timeout=1)
            except queue.Empty:
                continue
            try:
                if trabajo[0] == "borrar":
                    self._borrar(trabajo[1])
                    continue
                _, inst, tipo, lista = trabajo
                for i, a in enumerate(lista, 1):
                    if self.salir.is_set() or inst not in self.activos() or not self.disco_ok():
                        break
                    self.descarga = f"{tipo} {inst}: archivo {i} de {len(lista)} ({a['mb']} MB)"
                    archivos.obtener(self.db, inst, tipo, a)
            except Exception as e:
                self.error(f"Descarga: {e}")
            finally:
                self.descarga = ""

    # ---- ciclo de vida ----
    def iniciar(self):
        config.DATOS.mkdir(parents=True, exist_ok=True)
        if not self.db.q("SELECT 1 FROM activos"):
            self.db.xm("INSERT INTO activos VALUES(?,1,1,1)",
                       [(b,) for b in config.ACTIVOS_INICIALES])
        self.refrescar()
        for f in (self._bucle_historico, self._bucle_cola):
            threading.Thread(target=f, daemon=True).start()

    def detener(self):
        self.salir.set()
        self.recargar.set()
        with self._cerrojo:
            self._detener_vivo()

    def conteo_velas(self):
        """Velas guardadas por instrumento (cada 60 s como mucho: recorre la tabla)."""
        if time.time() - self._cache_velas[0] > 60:
            n = {r["inst"]: r["n"] for r in
                 self.db.q("SELECT inst, COUNT(*) n FROM velas GROUP BY inst")}
            self._cache_velas = (time.time(), n)
        return self._cache_velas[1]

    def estado(self):
        series = {}
        for p in self.db.q("SELECT * FROM progreso WHERE serie NOT LIKE '%_revisado'"):
            series.setdefault(p["inst"], []).append(
                {"serie": p["serie"], "desde": p["viejo"], "hasta": p["nuevo"],
                 "completo": bool(p["completo"])})
        # El funding antiguo llega por archivos oficiales, no por la serie REST.
        for f in self.db.q("SELECT inst, MIN(ts) m FROM funding GROUP BY inst"):
            for s in series.get(f["inst"], []):
                if s["serie"] == "funding" and f["m"] < (s["desde"] or f["m"] + 1):
                    s["desde"] = f["m"]
        for v in self.db.q("SELECT * FROM vivo"):
            series.setdefault(v["inst"], []).append(
                {"serie": v["tipo"], "desde": v["primero"], "hasta": v["ultimo"], "completo": None})
        huecos = {}
        for h in self.db.q("SELECT inst, tipo, estado, COUNT(*) n, SUM(hasta-desde) ms FROM huecos "
                           "WHERE estado!='rellenado' GROUP BY inst, tipo, estado"):
            huecos.setdefault(h["inst"], []).append(dict(h))
        tam = 0
        for p in config.DATOS.rglob("*"):
            try:
                tam += p.stat().st_size if p.is_file() else 0
            except OSError:      # renombrado mientras se contaba
                pass
        return {"activos": [r["base"] for r in
                            self.db.q("SELECT base FROM activos WHERE activo=1 ORDER BY base")],
                "instrumentos": self.activos(), "series": series, "huecos": huecos,
                "actividad": self.actividad, "descarga": self.descarga, "pausado": self.pausado,
                "conectado": bool(self.grabador and self.grabador.conectado),
                "ocupado_mb": tam // 2 ** 20,
                "libre_mb": shutil.disk_usage(config.DATOS).free // 2 ** 20,
                "errores": self.errores, "velas": self.conteo_velas(),
                "version": config.VERSION, "ahora": int(time.time() * 1000)}

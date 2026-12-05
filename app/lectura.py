"""Acceso de SOLO LECTURA para el resto de Titán. Tiempos en ms UTC."""
import json
import sqlite3
import tarfile
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from . import config, parquet_io

TODO = 2 ** 62


def _q(sql, args):
    ruta = (config.DATOS / "titan.db").resolve()
    con = sqlite3.connect(Path(ruta).as_uri() + "?mode=ro", uri=True, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, args)]
    finally:
        con.close()


def velas(inst, tf, desde=0, hasta=TODO, clase="precio", limite=-1):
    """clase: precio, mark o indice (mark e indice solo en perpetuos).
    limite: máximo de filas (las más antiguas primero); -1 = todas.
    vol: spot = moneda base, perpetuo = contratos; vol_base = moneda base; vol_quote = USDT."""
    return _q("SELECT ts,o,h,l,c,vol,vol_base,vol_quote FROM velas WHERE inst=? AND clase=? "
              "AND tf=? AND ts>=? AND ts<? ORDER BY ts LIMIT ?", (inst, clase, tf, desde, hasta, limite))


def funding(inst, desde=0, hasta=TODO):
    return _q("SELECT ts,tasa FROM funding WHERE inst=? AND ts>=? AND ts<? ORDER BY ts",
              (inst, desde, hasta))


def metricas(inst, tipo, periodo="5m", desde=0, hasta=TODO):
    """tipo oi: v1=contratos, v2=moneda, v3=USD. long_short: v1=ratio.
    taker: v1=venta, v2=compra."""
    return _q("SELECT ts,v1,v2,v3 FROM metricas WHERE inst=? AND tipo=? AND periodo=? "
              "AND ts>=? AND ts<? ORDER BY ts", (inst, tipo, periodo, desde, hasta))


def instrumentos():
    """Instrumentos con datos guardados (activos o no)."""
    return [r["inst"] for r in _q("SELECT DISTINCT inst FROM progreso UNION "
                                  "SELECT DISTINCT inst FROM vivo ORDER BY inst", ())]


def huecos(inst, tipo=None):
    """Consultar SIEMPRE antes de tratar un periodo como continuo."""
    sql, args = "SELECT tipo,desde,hasta,estado FROM huecos WHERE inst=? AND estado!='rellenado'", [inst]
    if tipo:
        sql += " AND tipo=?"
        args.append(tipo)
    salida = _q(sql, args)
    # Puestas al día a medias: lo que falta entre lo antiguo y lo recién bajado.
    for p in _q("SELECT serie,nuevo,cursor FROM progreso WHERE inst=? AND cursor>nuevo", (inst,)):
        if tipo in (None, p["serie"]):
            salida.append({"tipo": p["serie"], "desde": p["nuevo"], "hasta": p["cursor"],
                           "estado": "pendiente"})
    return sorted(salida, key=lambda h: h["desde"])


def _leer(tipo, inst, desde, hasta):
    base = parquet_io.carpeta(tipo, inst)
    primero = parquet_io.dia(max(desde, 0)) if desde else "0000"
    ultimo = parquet_io.dia(hasta) if hasta < 253_000_000_000_000 else "9999"
    rutas = [p for d in base.glob("????-??-??") if primero <= d.name <= ultimo
             for p in d.glob("*.parquet")]
    return [pq.read_table(p) for p in rutas]


def _recortar(tablas, tipo, desde, hasta):
    if not tablas:
        return parquet_io.ESQUEMAS[tipo].empty_table()
    t = pa.concat_tables(tablas)
    t = t.filter(pc.and_(pc.greater_equal(t["ts"], desde), pc.less(t["ts"], hasta)))
    clave = {"trades": "trade_id", "libro": "ts"}.get(tipo)
    if clave and t.num_rows:
        # Protege frente a archivos solapados (p. ej. cierre durante una compactación).
        t = t.sort_by(clave)
        k = t[clave].combine_chunks()
        distinta = pc.not_equal(k.slice(1), k.slice(0, len(k) - 1))
        t = t.filter(pa.concat_arrays([pa.array([True]), distinta]))
    return t.sort_by("ts")


def trades(inst, desde, hasta):
    """Tabla pyarrow. Donde hay archivo oficial, sustituye a lo grabado en vivo
    (el canal en vivo agrupa operaciones y mezclar ambos duplicaría volumen)."""
    oficiales = _q("SELECT desde,hasta,ruta FROM archivos WHERE inst=? AND tipo='trades' "
                   "AND desde<? AND hasta>?", (inst, hasta, desde))
    vivos = _leer("trades", inst, desde, hasta)
    for o in oficiales:
        vivos = [t.filter(pc.or_(pc.less(t["ts"], o["desde"]),
                                 pc.greater_equal(t["ts"], o["hasta"]))) for t in vivos]
    tablas = vivos + [pq.read_table(config.DATOS / o["ruta"]) for o in oficiales]
    return _recortar(tablas, "trades", desde, hasta)


def libro(inst, desde, hasta):
    """Fotos grabadas en vivo (50 niveles, 1 por segundo)."""
    return _recortar(_leer("libro", inst, desde, hasta), "libro", desde, hasta)


def liquidaciones(inst, desde=0, hasta=TODO):
    t = _recortar(_leer("liquidaciones", inst, desde, hasta), "liquidaciones", desde, hasta)
    unicas = {tuple(f.values()): f for f in t.to_pylist()}
    return pa.Table.from_pylist(list(unicas.values()), schema=parquet_io.ESQUEMAS["liquidaciones"])


def libro_oficial(inst, desde=0, hasta=TODO):
    """Mensajes originales de OKX (snapshot/update, 400 niveles) de los archivos descargados."""
    for a in _q("SELECT ruta FROM archivos WHERE inst=? AND tipo='libro' AND desde<? AND hasta>? "
                "ORDER BY desde", (inst, hasta, desde)):
        with tarfile.open(config.DATOS / a["ruta"], "r:gz") as tar:
            for miembro in tar:
                for linea in tar.extractfile(miembro):
                    m = json.loads(linea)
                    # Se entrega desde el inicio del archivo para poder reconstruir el libro.
                    if int(m["ts"]) < hasta:
                        yield m

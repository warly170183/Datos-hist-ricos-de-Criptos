"""Parquet particionado por tipo/instrumento/día UTC, con escritura atómica."""
import os
import time
import uuid
from datetime import datetime, timezone

import pyarrow as pa
import pyarrow.parquet as pq

from . import config

ESQUEMAS = {
    "trades": pa.schema([("ts", pa.int64()), ("trade_id", pa.int64()), ("lado", pa.string()),
                         ("precio", pa.float64()), ("cantidad", pa.float64())]),
    "libro": pa.schema([("ts", pa.int64()),
                        ("bid_px", pa.list_(pa.float64())), ("bid_sz", pa.list_(pa.float64())),
                        ("ask_px", pa.list_(pa.float64())), ("ask_sz", pa.list_(pa.float64()))]),
    "liquidaciones": pa.schema([("ts", pa.int64()), ("lado", pa.string()),
                                ("posicion", pa.string()), ("precio", pa.float64()),
                                ("cantidad", pa.float64())]),
}


def dia(ts):
    return datetime.fromtimestamp(ts / 1000, timezone.utc).strftime("%Y-%m-%d")


def carpeta(tipo, inst):
    return config.DATOS / "parquet" / tipo / inst


def fila_liquidacion(d):
    return {"ts": int(d["ts"]), "lado": d["side"], "posicion": d["posSide"],
            "precio": float(d["bkPx"]), "cantidad": float(d["sz"])}


def guardar_tabla(tabla, ruta):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_suffix(".tmp")
    pq.write_table(tabla, tmp, compression="zstd")
    os.replace(tmp, ruta)


def escribir(tipo, inst, filas, sin_repetir=False):
    por_dia = {}
    for f in filas:
        por_dia.setdefault(dia(f["ts"]), []).append(f)
    for d, grupo in por_dia.items():
        destino = carpeta(tipo, inst) / d
        if sin_repetir:
            vistas = set()
            for p in destino.glob("*.parquet"):
                vistas.update(tuple(r.values()) for r in pq.read_table(p).to_pylist())
            nuevas = []
            for f in grupo:
                clave = tuple(f.values())
                if clave not in vistas:
                    vistas.add(clave)
                    nuevas.append(f)
            grupo = nuevas
        if grupo:
            nombre = f"{int(time.time() * 1000)}-{uuid.uuid4().hex[:6]}.parquet"
            guardar_tabla(pa.Table.from_pylist(grupo, schema=ESQUEMAS[tipo]), destino / nombre)


def compactar(tipo, inst, d):
    """Une los trozos pequeños de un día ya cerrado en un solo archivo."""
    destino = carpeta(tipo, inst) / d
    trozos = sorted(destino.glob("*.parquet"))
    if len(trozos) < 2:
        return
    tabla = pa.concat_tables([pq.read_table(p) for p in trozos]).sort_by("ts")
    final = destino / f"dia-{uuid.uuid4().hex[:6]}.parquet"
    guardar_tabla(tabla, final)
    for p in trozos:
        p.unlink()

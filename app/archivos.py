"""Archivos históricos oficiales de OKX: tamaño previo, descarga e importación."""
import io
import os
import time
import zipfile
from datetime import datetime, timezone
from urllib.parse import urlparse

import pyarrow as pa
import pyarrow.csv as pacsv
import requests

from . import config, parquet_io

RUTA = "/api/v5/public/market-data-history"
MODULO = {"trades": 1, "funding": 3, "libro": 4}
DIA = 86_400_000


def fecha_ms(texto):
    return int(datetime.strptime(texto, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)


def listar(api, inst, tipo, desde, hasta):
    """Archivos que cubren [desde, hasta) en ms. Funding es mensual; el resto, diario."""
    swap = inst.endswith("-SWAP")
    mensual = tipo == "funding"
    paso = (270 if mensual else 7) * DIA
    margen = (31 if mensual else 1) * DIA
    vistos = {}
    ini = desde - margen
    while ini < hasta + margen:
        fin = min(ini + paso, hasta + margen)
        p = {"module": MODULO[tipo], "instType": "SWAP" if swap else "SPOT",
             "dateAggrType": "monthly" if mensual else "daily", "begin": ini, "end": fin}
        p["instFamilyList" if swap else "instIdList"] = inst.replace("-SWAP", "")
        for bloque in api.get(RUTA, **p):
            for det in bloque.get("details", []):
                for g in det.get("groupDetails", []):
                    if not g["filename"].startswith(inst + "-"):
                        continue
                    a = int(g["dateTs"])
                    b = a + (31 if mensual else 1) * DIA
                    if a < hasta and b > desde:
                        vistos[g["filename"]] = {"nombre": os.path.basename(g["filename"]),
                                                 "url": g["url"], "mb": float(g["sizeMB"] or 0),
                                                 "desde": a, "hasta": b}
        ini = fin
    return sorted(vistos.values(), key=lambda x: x["desde"])


def descargar(url, destino):
    u = urlparse(url)
    if u.scheme != "https" or u.hostname != "static.okx.com":
        raise ValueError(f"Origen no permitido: {u.hostname}")
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_name(destino.name + ".tmp")
    with requests.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for trozo in r.iter_content(1 << 20):
                f.write(trozo)
    os.replace(tmp, destino)


def _csv_del_zip(ruta):
    with zipfile.ZipFile(ruta) as z:
        for n in z.namelist():
            if n.endswith(".csv"):
                yield z.read(n)


def importar_trades(zip_ruta, destino):
    tablas = []
    for datos in _csv_del_zip(zip_ruta):
        t = pacsv.read_csv(io.BytesIO(datos), convert_options=pacsv.ConvertOptions(column_types={
            "trade_id": pa.int64(), "price": pa.float64(), "size": pa.float64(),
            "created_time": pa.int64(), "side": pa.string()}))
        tablas.append(pa.table([t["created_time"], t["trade_id"], t["side"], t["price"], t["size"]],
                               schema=parquet_io.ESQUEMAS["trades"]))
    parquet_io.guardar_tabla(pa.concat_tables(tablas).sort_by("ts"), destino)


def importar_funding(db, inst, zip_ruta):
    for datos in _csv_del_zip(zip_ruta):
        t = pacsv.read_csv(io.BytesIO(datos)).to_pylist()
        db.xm("INSERT OR IGNORE INTO funding VALUES(?,?,?)",
              [(inst, int(f["funding_time"]), float(f["funding_rate"])) for f in t
               if f["instrument_name"] == inst])


def cerrar_huecos(db, inst, tipo):
    """Un hueco se cierra solo si los archivos importados cubren todo su intervalo."""
    rangos = db.q("SELECT desde, hasta FROM archivos WHERE inst=? AND tipo=? ORDER BY desde",
                  inst, tipo)
    for h in db.q("SELECT desde, hasta FROM huecos WHERE inst=? AND tipo=? AND estado='abierto'",
                  inst, tipo):
        cubierto = h["desde"]
        for r in rangos:
            if r["desde"] <= cubierto:
                cubierto = max(cubierto, r["hasta"])
        if cubierto >= h["hasta"]:
            db.x("UPDATE huecos SET estado='rellenado' WHERE inst=? AND tipo=? AND desde=?",
                 inst, tipo, h["desde"])


def obtener(db, inst, tipo, a):
    """Descarga e incorpora un archivo de la lista; si ya está, no hace nada."""
    if db.q("SELECT 1 FROM archivos WHERE inst=? AND tipo=? AND nombre=?", inst, tipo, a["nombre"]):
        return False
    crudo = config.DATOS / "archivos" / tipo / inst / a["nombre"]
    descargar(a["url"], crudo)
    final = crudo
    if tipo == "trades":
        final = parquet_io.carpeta("trades", inst) / "oficial" / (a["nombre"][:-4] + ".parquet")
        importar_trades(crudo, final)
        crudo.unlink()
    elif tipo == "funding":
        importar_funding(db, inst, crudo)
    db.x("INSERT OR REPLACE INTO archivos VALUES(?,?,?,?,?,?)", inst, tipo, a["nombre"],
         a["desde"], a["hasta"], final.relative_to(config.DATOS).as_posix())
    cerrar_huecos(db, inst, tipo)
    return True


def funding_antiguo(db, api, inst):
    """Funding anterior a lo que da REST (archivos mensuales desde 2022-03)."""
    for a in listar(api, inst, "funding", fecha_ms("2022-03-01"), int(time.time() * 1000)):
        obtener(db, inst, "funding", a)
        yield

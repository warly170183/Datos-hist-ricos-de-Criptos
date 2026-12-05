"""Descarga por REST. Cada serie es un generador que avanza una página por paso,
guarda su posición en la base y puede interrumpirse en cualquier momento."""
import time

from . import config, parquet_io

M = "/api/v5/market/"
P = "/api/v5/public/"
R = "/api/v5/rubik/stat/"

RUTA_VELAS = {"precio": M + "history-candles", "mark": M + "history-mark-price-candles",
              "indice": M + "history-index-candles"}
METRICAS = {"oi": R + "contracts/open-interest-history",
            "long_short": R + "contracts/long-short-account-ratio-contract",
            "taker": R + "taker-volume-contract"}


def _estado(db, inst, serie):
    f = db.q("SELECT * FROM progreso WHERE inst=? AND serie=?", inst, serie)
    if f:
        return dict(f[0])
    return {"nuevo": None, "viejo": None, "completo": 0, "tope": None, "cursor": None}


def _guardar(db, inst, serie, e):
    db.x("INSERT OR REPLACE INTO progreso VALUES(?,?,?,?,?,?,?)", inst, serie,
         e["nuevo"], e["viejo"], e["completo"], e["tope"], e["cursor"])


def paginar(db, inst, serie, pedir, guardar):
    """pedir(cursor) devuelve filas anteriores a cursor, de nueva a vieja, como (ts, fila).
    Primero pone al día lo reciente y después sigue hacia atrás."""
    e = _estado(db, inst, serie)

    # 1. Puesta al día. `nuevo` solo avanza al enlazar con lo ya guardado.
    if e["nuevo"] is not None:
        while True:
            filas = pedir(e["cursor"])
            if filas:
                guardar([f for ts, f in filas if ts > e["nuevo"] and f is not None])
                cerradas = [ts for ts, f in filas if f is not None]
                if cerradas:
                    e["tope"] = max(e["tope"] or 0, max(cerradas))
                e["cursor"] = filas[-1][0]
            fin = not filas or e["cursor"] <= e["nuevo"]
            if fin:
                # Si la fuente ya no llega hasta lo guardado, queda un hueco.
                if not filas and e["cursor"] and e["cursor"] > e["nuevo"]:
                    db.hueco(inst, serie, e["nuevo"], e["cursor"])
                e["nuevo"] = max(e["nuevo"], e["tope"] or 0)
                e["tope"] = e["cursor"] = None
            _guardar(db, inst, serie, e)
            yield
            if fin:
                break

    # 2. Hacia atrás hasta que la fuente no devuelva más.
    while not e["completo"]:
        filas = pedir(e["viejo"])
        if not filas or (e["viejo"] is not None and filas[-1][0] >= e["viejo"]):
            e["completo"] = 1 if e["viejo"] is not None else 0
            _guardar(db, inst, serie, e)
            return
        validas = [(ts, f) for ts, f in filas if f is not None]
        guardar([f for _, f in validas])
        if e["nuevo"] is None and validas:
            e["nuevo"] = validas[0][0]
        e["viejo"] = filas[-1][0]
        _guardar(db, inst, serie, e)
        yield


def _volumenes(inst, d):
    """(vol, vol_base, vol_quote). OKX: en perpetuo d[5]=contratos, d[6]=moneda base,
    d[7]=USDT; en spot d[5]=moneda base y d[6]=d[7]=USDT."""
    if inst.endswith("-SWAP"):
        return [float(d[5]), float(d[6]), float(d[7])]
    return [float(d[5]), float(d[5]), float(d[7])]


def serie_velas(db, api, inst, clase, tf):
    ruta = RUTA_VELAS[clase]
    # El índice se identifica sin el sufijo -SWAP.
    inst_api = inst.replace("-SWAP", "") if clase == "indice" else inst
    serie = f"velas_{clase}_{tf}"

    def pedir(cursor):
        p = {"instId": inst_api, "bar": config.bar_okx(tf), "limit": 300}
        if cursor:
            p["after"] = cursor
        salida = []
        for d in api.get(ruta, **p):
            ts = int(d[0])
            if d[-1] != "1":          # vela sin cerrar: no se guarda
                salida.append((ts, None))
                continue
            vol = _volumenes(inst, d) if clase == "precio" else [None] * 3
            salida.append((ts, (inst, clase, tf, ts, *map(float, d[1:5]), *vol)))
        return salida

    yield from paginar(db, inst, serie, pedir, lambda filas: db.xm(
        "INSERT OR REPLACE INTO velas VALUES(?,?,?,?,?,?,?,?,?,?,?)", filas))
    revisar_huecos(db, api, inst, clase, tf, pedir)


def revisar_huecos(db, api, inst, clase, tf, pedir):
    """Busca saltos entre velas, intenta rellenarlos una vez y marca los que OKX no tiene."""
    tipo, paso = f"velas_{clase}_{tf}", config.PASO_MS[tf]
    # Solo se revisa lo añadido desde la última revisión.
    marca = _estado(db, inst, tipo + "_revisado")
    desde_rev = marca["nuevo"] or 0
    saltos = db.q("SELECT ts, sig FROM (SELECT ts, LEAD(ts) OVER (ORDER BY ts) AS sig FROM velas "
                  "WHERE inst=? AND clase=? AND tf=? AND ts>=?) WHERE sig - ts > ?",
                  inst, clase, tf, desde_rev, paso)
    conocidos = {r["desde"] for r in db.q(
        "SELECT desde FROM huecos WHERE inst=? AND tipo=? AND estado='sin_datos_okx'", inst, tipo)}
    for s in saltos:
        desde, hasta = s["ts"] + paso, s["sig"]
        if desde in conocidos:
            continue
        cursor = hasta
        while cursor > desde:
            filas = pedir(cursor)
            nuevas = [f for ts, f in filas if f is not None and ts >= desde]
            db.xm("INSERT OR REPLACE INTO velas VALUES(?,?,?,?,?,?,?,?,?,?,?)", nuevas)
            if not filas or filas[-1][0] >= cursor:
                break
            cursor = filas[-1][0]
        n = db.q("SELECT COUNT(*) n FROM velas WHERE inst=? AND clase=? AND tf=? AND ts>=? AND ts<?",
                 inst, clase, tf, desde, hasta)[0]["n"]
        if n >= (hasta - desde) // paso:
            db.x("UPDATE huecos SET estado='rellenado' WHERE inst=? AND tipo=? AND desde=?",
                 inst, tipo, desde)
        else:
            db.hueco(inst, tipo, desde, hasta, "sin_datos_okx")
    marca["nuevo"] = db.q("SELECT MAX(ts) m FROM velas WHERE inst=? AND clase=? AND tf=?",
                          inst, clase, tf)[0]["m"]
    _guardar(db, inst, tipo + "_revisado", marca)


def serie_funding(db, api, inst):
    def pedir(cursor):
        p = {"instId": inst, "limit": 100}
        if cursor:
            p["after"] = cursor
        return [(int(d["fundingTime"]), (inst, int(d["fundingTime"]),
                 float(d.get("realizedRate") or d["fundingRate"])))
                for d in api.get(P + "funding-rate-history", **p)]

    yield from paginar(db, inst, "funding", pedir, lambda filas: db.xm(
        "INSERT OR REPLACE INTO funding VALUES(?,?,?)", filas))


def serie_metrica(db, api, inst, tipo, periodo):
    def pedir(cursor):
        p = {"instId": inst, "period": periodo, "limit": 100}
        if cursor:
            p["end"] = cursor
        salida = []
        for d in api.get(METRICAS[tipo], **p):
            ts = int(d[0])
            if cursor and ts >= cursor:
                continue
            # El periodo en curso aún cambia: no se guarda.
            if ts + config.PASO_MS[periodo] > time.time() * 1000:
                salida.append((ts, None))
                continue
            v = [float(x) if x else None for x in d[1:4]] + [None] * 3
            salida.append((ts, (inst, tipo, periodo, ts, *v[:3])))
        return salida

    yield from paginar(db, inst, f"{tipo}_{periodo}", pedir, lambda filas: db.xm(
        "INSERT OR REPLACE INTO metricas VALUES(?,?,?,?,?,?,?)", filas))


def liquidaciones_recientes(api, inst):
    familia = inst.replace("-SWAP", "")
    datos = api.get(P + "liquidation-orders", instType="SWAP", uly=familia,
                    state="filled", limit=100)
    filas = [parquet_io.fila_liquidacion(x) for d in datos if d["instId"] == inst
             for x in d["details"]]
    parquet_io.escribir("liquidaciones", inst, filas, sin_repetir=True)
    yield

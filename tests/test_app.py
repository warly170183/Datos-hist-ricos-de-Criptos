import io
import json
import shutil
import threading
import zipfile

import pytest
import requests

from app import archivos, config, historico, lectura, panel, parquet_io
from app.db import DB
from app.motor import Motor
from app.vivo import Grabador, Libro

M = 60_000
INST = "BTC-USDT"


@pytest.fixture(autouse=True)
def datos(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATOS", tmp_path / "datos")
    return tmp_path


class Velas:
    """OKX simulado: velas de 1m, de nueva a vieja, la última sin cerrar."""
    def __init__(self, n, faltan=()):
        self.ts = [i * M for i in range(1, n + 1) if i not in faltan]

    def get(self, ruta, **p):
        ts = [t for t in reversed(self.ts) if t < int(p.get("after", 10 ** 15))][:p["limit"]]
        return [[str(t), "1", "2", "0.5", "1.5", "9", "9", "9",
                 "0" if t == self.ts[-1] else "1"] for t in ts]


def correr(gen, pasos=10 ** 9):
    for i, _ in enumerate(gen, 1):
        if i >= pasos:
            gen.close()
            break


def todas(db):
    return [r["ts"] // M for r in db.q("SELECT ts FROM velas ORDER BY ts")]


def test_reanuda_sin_huecos_ni_duplicados():
    db, api = DB(), Velas(1000)
    correr(historico.serie_velas(db, api, INST, "precio", "1m"), pasos=2)   # cierre a medias
    assert 0 < len(todas(db)) < 999
    correr(historico.serie_velas(DB(), api, INST, "precio", "1m"))
    assert todas(db) == list(range(1, 1000))           # la 1000 sigue abierta
    api.ts += [i * M for i in range(1001, 1801)]
    correr(historico.serie_velas(db, api, INST, "precio", "1m"), pasos=1)   # puesta al día cortada
    correr(historico.serie_velas(db, api, INST, "precio", "1m"))
    assert todas(db) == list(range(1, 1800))
    assert not db.q("SELECT * FROM huecos")


def test_puesta_al_dia_a_medias_se_declara():
    db, api = DB(), Velas(1000)
    correr(historico.serie_velas(db, api, INST, "precio", "1m"))
    api.ts += [i * M for i in range(1001, 1801)]
    correr(historico.serie_velas(db, api, INST, "precio", "1m"), pasos=1)
    assert [h["estado"] for h in lectura.huecos(INST)] == ["pendiente"]


def test_hueco_de_origen_queda_marcado():
    db = DB()
    correr(historico.serie_velas(db, Velas(50, faltan={10, 11}), INST, "precio", "1m"))
    h = db.q("SELECT * FROM huecos")
    assert [(r["desde"], r["hasta"], r["estado"]) for r in h] == [(10 * M, 12 * M, "sin_datos_okx")]


def msg(canal, inst=INST, **extra):
    return json.dumps({"arg": {"channel": canal, "instId": inst}, **extra})


def test_desconexion_deja_hueco_y_graba_datos():
    db = DB()
    g = Grabador(db, [INST])
    g.procesar(msg("trades", event="subscribe"))
    g.procesar(msg("trades", data=[{"ts": "5000", "tradeId": "1", "side": "buy",
                                    "px": "10", "sz": "2"}]))
    g.procesar(msg("books", action="snapshot",
                   data=[{"bids": [["9", "1"]], "asks": [["11", "1"]], "seqId": 1}]))
    g.fotografiar()
    g.volcar()
    assert lectura.trades(INST, 0, 10 ** 15).num_rows == 1
    assert lectura.libro(INST, 0, 10 ** 15).num_rows == 1
    db.x("UPDATE vivo SET ultimo=1000")
    g._reiniciar_estado()
    g.procesar(msg("trades", event="subscribe"))
    h = lectura.huecos(INST, "trades")
    assert len(h) == 1 and h[0]["desde"] == 1000


def test_libro_detecta_mensaje_perdido():
    libro = Libro()
    assert libro.aplicar("snapshot", {"bids": [["9", "1"]], "asks": [], "seqId": 5})
    assert libro.aplicar("update", {"bids": [["9", "0"], ["8", "3"]], "prevSeqId": 5, "seqId": 7})
    assert libro.foto(1)["bid_px"] == [8.0]
    assert not libro.aplicar("update", {"prevSeqId": 99, "seqId": 100})


def test_importa_trades_oficiales_sin_duplicar_y_cierra_hueco(monkeypatch):
    db = DB()
    dia = archivos.DIA
    parquet_io.escribir("trades", INST, [{"ts": dia + 5, "trade_id": 2, "lado": "buy",
                                          "precio": 1.0, "cantidad": 3.0}])
    db.hueco(INST, "trades", dia + 10, dia + 20)
    db.hueco(INST, "trades", 3 * dia, 3 * dia + 5)

    def falso(url, destino):
        destino.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(destino, "w") as z:
            z.writestr("a.csv", "instrument_name,trade_id,side,price,size,created_time,source\r\n"
                       f"{INST},1,buy,1,1,{dia + 5},0\r\n{INST},2,sell,1,2,{dia + 5},0\r\n")

    monkeypatch.setattr(archivos, "descargar", falso)
    a = {"nombre": "x.zip", "url": "u", "mb": 1, "desde": dia, "hasta": 2 * dia}
    assert archivos.obtener(db, INST, "trades", a)
    assert not archivos.obtener(db, INST, "trades", a)
    assert lectura.trades(INST, 0, 10 * dia)["cantidad"].to_pylist() == [1.0, 2.0]
    assert [h["desde"] for h in lectura.huecos(INST)] == [3 * dia]


def test_rechaza_origen_de_descarga_ajeno(tmp_path):
    with pytest.raises(ValueError):
        archivos.descargar("https://ejemplo.com/a.zip", tmp_path / "a.zip")


def test_liquidaciones_no_se_repiten():
    f = [{"ts": 5, "lado": "buy", "posicion": "short", "precio": 1.0, "cantidad": 1.0}]
    for _ in range(2):
        parquet_io.escribir("liquidaciones", INST, f, sin_repetir=True)
    assert lectura.liquidaciones(INST).num_rows == 1


def test_copiar_la_carpeta_conserva_los_datos(datos, monkeypatch):
    correr(historico.serie_velas(DB(), Velas(20), INST, "precio", "1m"))
    shutil.copytree(datos / "datos", datos / "otro_pc" / "datos")
    shutil.rmtree(datos / "datos")
    monkeypatch.setattr(config, "DATOS", datos / "otro_pc" / "datos")
    assert len(lectura.velas(INST, "1m")) == 19


def test_panel_anade_activo_y_rechaza_peticiones_ajenas():
    class Api:
        def instrumentos(self, tipo):
            return {"SOL": "x"}
    motor = Motor(api=Api(), en_vivo=False)
    s = panel.crear(motor, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{s.server_address[1]}"
    try:
        assert requests.post(url + "/api/anadir", data='{"base":"SOL"}').status_code == 403
        assert requests.post(url + "/api/anadir", json={"base": "sol"}).ok
        assert requests.post(url + "/api/anadir", json={"base": "NOEXISTE"}).status_code == 400
        assert requests.get(url + "/api/estado").json()["instrumentos"] == ["SOL-USDT", "SOL-USDT-SWAP"]
        assert len(motor.tareas()[2]) == 8    # 1m y 5m: spot(2) + perpetuo(3 clases x 2)
        assert "Titán" in requests.get(url + "/").text
    finally:
        s.shutdown()

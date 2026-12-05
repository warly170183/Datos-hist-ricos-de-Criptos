"""Panel web local y puente con Titán (titan-bridge-v1). Solo escucha en 127.0.0.1."""
import json
import math
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import config, lectura

HTML = Path(__file__).with_name("panel.html")
LIMITE_VELAS = 10_000        # filas por petición; Titán pagina con `siguiente`
MAX_VELAS = 100_000


class Servidor(ThreadingHTTPServer):
    # En Windows SO_REUSEADDR deja que dos procesos compartan el puerto: se desactiva
    # para que un puerto ocupado falle y se pruebe el siguiente.
    allow_reuse_address = False
    daemon_threads = True


def salud():
    return {"ok": True, "appId": config.APP_ID, "version": config.VERSION,
            "protocol": config.PROTOCOLO}


def _num(q, nombre, defecto):
    v = q.get(nombre)
    return int(v) if v not in (None, "") else defecto


def titan(ruta, q, motor):
    """Rutas de lectura para Titán. Tiempos en ms UTC; intervalos [desde, hasta)."""
    desde, hasta = _num(q, "desde", 0), _num(q, "hasta", lectura.TODO)
    if ruta == "instrumentos":
        return {"activos": motor.activos(), "con_datos": lectura.instrumentos()}
    if ruta == "cobertura":
        e = motor.estado()
        return {"series": e["series"], "huecos": e["huecos"]}
    inst = q.get("inst")
    if not inst:
        raise ValueError("Falta el parámetro inst (p. ej. BTC-USDT-SWAP)")
    if ruta == "velas":
        tf = q.get("tf")
        if tf not in config.PASO_MS:
            raise ValueError(f"tf debe ser uno de {list(config.PASO_MS)}")
        limite = min(max(_num(q, "limite", LIMITE_VELAS), 1), MAX_VELAS)
        filas = lectura.velas(inst, tf, desde, hasta, q.get("clase", "precio"), limite + 1)
        siguiente = filas[limite]["ts"] if len(filas) > limite else None
        return {"inst": inst, "tf": tf, "filas": filas[:limite], "siguiente": siguiente}
    if ruta == "funding":
        return {"inst": inst, "filas": lectura.funding(inst, desde, hasta)}
    if ruta == "metricas":
        tipo, periodo = q.get("tipo", "oi"), q.get("periodo", "5m")
        return {"inst": inst, "tipo": tipo, "periodo": periodo,
                "filas": lectura.metricas(inst, tipo, periodo, desde, hasta)}
    if ruta == "huecos":
        return {"inst": inst, "huecos": lectura.huecos(inst, q.get("tipo"))}
    return None


def _limpio(x):
    """JSON estricto: NaN/inf no existen en JSON."""
    if isinstance(x, float) and not math.isfinite(x):
        return None
    if isinstance(x, dict):
        return {k: _limpio(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_limpio(v) for v in x]
    return x


def crear(motor, puerto, intentos=10):
    """Si el puerto está ocupado prueba los siguientes (puerto 0 = cualquiera, para pruebas)."""
    hosts = None

    class Manejador(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _enviar(self, cuerpo, codigo=200, tipo="application/json"):
            if not isinstance(cuerpo, bytes):
                cuerpo = json.dumps(_limpio(cuerpo), allow_nan=False).encode()
            self.send_response(codigo)
            self.send_header("Content-Type", tipo + "; charset=utf-8")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(cuerpo)

        def do_GET(self):
            if self.headers.get("Host") not in hosts:
                return self._enviar({"error": "host no permitido"}, 403)
            url = urlparse(self.path)
            q = {k: v[-1] for k, v in parse_qs(url.query).items()}
            try:
                if url.path == "/":
                    return self._enviar(HTML.read_bytes(), tipo="text/html")
                if url.path == "/api/health":
                    return self._enviar(salud())
                if url.path == "/api/estado":
                    return self._enviar(motor.estado())
                if url.path == "/api/disponibles":
                    spot, swap = motor.disponibles()
                    return self._enviar(sorted(set(spot) | set(swap)))
                if url.path.startswith("/api/titan/"):
                    r = titan(url.path[len("/api/titan/"):], q, motor)
                    if r is not None:
                        return self._enviar(r)
                self._enviar({"error": "no existe"}, 404)
            except ValueError as e:
                self._enviar({"error": str(e)}, 400)
            except Exception as e:
                self._enviar({"error": str(e)}, 500)

        def do_POST(self):
            # Exigir JSON y Host local impide que otra web envíe órdenes al panel.
            if (self.headers.get("Host") not in hosts
                    or self.headers.get("Content-Type") != "application/json"):
                return self._enviar({"error": "petición no permitida"}, 403)
            try:
                d = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                r = {}
                if self.path == "/api/anadir":
                    motor.anadir(d["base"])
                elif self.path == "/api/quitar":
                    motor.quitar(d["base"], d.get("borrar") is True)
                elif self.path == "/api/pausa":
                    motor.pausar(d["pausado"])
                elif self.path == "/api/estimar":
                    r = motor.estimar(d["inst"], d["tipo"], d["desde"], d["hasta"])[0]
                elif self.path == "/api/descargar":
                    r = motor.encolar(d["inst"], d["tipo"], d["desde"], d["hasta"])
                else:
                    return self._enviar({"error": "no existe"}, 404)
                self._enviar(r)
            except Exception as e:
                self._enviar({"error": str(e)}, 400)

    error = None
    for p in ([0] if puerto == 0 else range(puerto, puerto + intentos)):
        try:
            servidor = Servidor(("127.0.0.1", p), Manejador)
            break
        except OSError as e:
            error = e
    else:
        raise OSError(f"No hay puerto libre entre {puerto} y {puerto + intentos - 1}: {error}")
    p = servidor.server_address[1]
    hosts = {f"127.0.0.1:{p}", f"localhost:{p}"}
    return servidor

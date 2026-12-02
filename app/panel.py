"""Panel web local. Solo escucha en 127.0.0.1."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HTML = Path(__file__).with_name("panel.html")


def crear(motor, puerto):
    hosts = None

    class Manejador(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _enviar(self, cuerpo, codigo=200, tipo="application/json"):
            if not isinstance(cuerpo, bytes):
                cuerpo = json.dumps(cuerpo).encode()
            self.send_response(codigo)
            self.send_header("Content-Type", tipo + "; charset=utf-8")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def do_GET(self):
            if self.headers.get("Host") not in hosts:
                return self._enviar({"error": "host no permitido"}, 403)
            try:
                if self.path == "/":
                    return self._enviar(HTML.read_bytes(), tipo="text/html")
                if self.path == "/api/estado":
                    return self._enviar(motor.estado())
                if self.path == "/api/disponibles":
                    spot, swap = motor.disponibles()
                    return self._enviar(sorted(set(spot) | set(swap)))
                self._enviar({"error": "no existe"}, 404)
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

    servidor = ThreadingHTTPServer(("127.0.0.1", puerto), Manejador)
    p = servidor.server_address[1]
    hosts = {f"127.0.0.1:{p}", f"localhost:{p}"}
    return servidor

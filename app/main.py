"""Arranque: instancia única, motor, panel y runtime.json para Titán."""
import json
import logging
import os
import sys
import threading
import webbrowser

from . import config, panel
from .motor import Motor

RUNTIME = config.DATOS / "runtime.json"


def bloquear():
    """Impide dos copias a la vez sobre los mismos datos."""
    config.DATOS.mkdir(parents=True, exist_ok=True)
    f = open(config.DATOS / "app.lock", "a")
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def escribir_runtime(url, puerto):
    """Titán descubre aquí la dirección real; se borra al cerrar."""
    datos = {"appId": config.APP_ID, "protocol": config.PROTOCOLO, "version": config.VERSION,
             "url": url, "port": puerto, "pid": os.getpid(),
             "health": f"{url}/api/health", "data": f"{url}/api/titan/"}
    tmp = RUNTIME.with_suffix(".tmp")
    tmp.write_text(json.dumps(datos, indent=2), encoding="utf-8")
    os.replace(tmp, RUNTIME)


def url_abierta():
    try:
        return json.loads(RUNTIME.read_text(encoding="utf-8"))["url"]
    except (OSError, ValueError, KeyError):
        return f"http://127.0.0.1:{config.PUERTO}"


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    sin_navegador = "--sin-navegador" in sys.argv
    cerrojo = bloquear()
    if cerrojo is None:
        url = url_abierta()
        if not sin_navegador:
            webbrowser.open(url)
        sys.exit(f"La app ya está abierta: {url}")
    motor = Motor()
    servidor = panel.crear(motor, config.PUERTO)
    puerto = servidor.server_address[1]
    url = f"http://127.0.0.1:{puerto}"
    escribir_runtime(url, puerto)
    motor.iniciar()
    print(f"\nTitán · Datos históricos {config.VERSION}\nPanel: {url}\n"
          f"Datos: {config.DATOS}\nPara cerrar: Ctrl+C en esta ventana.\n")
    if not sin_navegador:
        threading.Timer(1, webbrowser.open, [url]).start()
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        print("Guardando y cerrando…")
        motor.detener()
        servidor.server_close()
        RUNTIME.unlink(missing_ok=True)


if __name__ == "__main__":
    main()

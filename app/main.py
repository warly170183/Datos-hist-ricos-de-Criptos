"""Arranque: instancia única, motor y panel."""
import logging
import os
import sys
import threading
import webbrowser

from . import config, panel
from .motor import Motor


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


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    url = f"http://127.0.0.1:{config.PUERTO}"
    cerrojo = bloquear()
    if cerrojo is None:
        sys.exit(f"La app ya está abierta: {url}")
    motor = Motor()
    servidor = panel.crear(motor, config.PUERTO)
    motor.iniciar()
    print(f"\nPanel: {url}\nPara cerrar: Ctrl+C en esta ventana.\n")
    if "--sin-navegador" not in sys.argv:
        threading.Timer(1, webbrowser.open, [url]).start()
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        print("Guardando y cerrando…")
        motor.detener()
        servidor.server_close()


if __name__ == "__main__":
    main()

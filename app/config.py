"""Configuración. Todas las rutas son relativas a la carpeta de la app (portable)."""
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
DATOS = Path(os.environ.get("TITAN_DATOS", RAIZ / "datos"))

REST = "https://www.okx.com"
WS = "wss://ws.okx.com/ws/v5/public"   # OKX retira el puerto 8443 (aviso 64010)
# Titán: NautiLab 4310, Régimen 4320, Datos Históricos 4330 (si está ocupado, 4331, 4332…).
PUERTO = int(os.environ.get("TITAN_PUERTO", "4330"))
VERSION = "1.1.0"
APP_ID = "datos-historicos"
PROTOCOLO = "titan-bridge-v1"

ACTIVOS_INICIALES = ["BTC", "ETH", "TRX", "SUI"]
# De mayor a menor: lo útil para analizar llega primero.
TEMPORALIDADES = ["1W", "1D", "4H", "1H", "15m", "5m", "1m"]
PASO_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1H": 3_600_000,
           "4H": 14_400_000, "1D": 86_400_000, "1W": 604_800_000}
PERIODOS_METRICAS = ["5m", "1D"]
NIVELES_LIBRO = 50
LIBRE_MINIMO_BYTES = 2 * 1024 ** 3


def bar_okx(tf):
    """OKX usa hora de Hong Kong en 1D/1W salvo con el sufijo utc."""
    return tf + "utc" if tf in ("1D", "1W") else tf


def instrumentos(base):
    return {"spot": f"{base}-USDT", "swap": f"{base}-USDT-SWAP"}

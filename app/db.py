"""SQLite en modo WAL. Una conexión por hilo."""
import sqlite3
import threading

from . import config

ESQUEMA = """
CREATE TABLE IF NOT EXISTS activos(base TEXT PRIMARY KEY, activo INTEGER NOT NULL DEFAULT 1,
  spot INTEGER NOT NULL DEFAULT 0, swap INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS velas(inst TEXT, clase TEXT, tf TEXT, ts INTEGER,
  o REAL, h REAL, l REAL, c REAL, vol REAL, vol_base REAL, vol_quote REAL,
  PRIMARY KEY(inst, clase, tf, ts)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS funding(inst TEXT, ts INTEGER, tasa REAL,
  PRIMARY KEY(inst, ts)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS metricas(inst TEXT, tipo TEXT, periodo TEXT, ts INTEGER,
  v1 REAL, v2 REAL, v3 REAL, PRIMARY KEY(inst, tipo, periodo, ts)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS progreso(inst TEXT, serie TEXT, nuevo INTEGER, viejo INTEGER,
  completo INTEGER NOT NULL DEFAULT 0, tope INTEGER, cursor INTEGER,
  PRIMARY KEY(inst, serie));
CREATE TABLE IF NOT EXISTS huecos(inst TEXT, tipo TEXT, desde INTEGER, hasta INTEGER,
  estado TEXT NOT NULL DEFAULT 'abierto', PRIMARY KEY(inst, tipo, desde));
CREATE TABLE IF NOT EXISTS vivo(inst TEXT, tipo TEXT, primero INTEGER, ultimo INTEGER,
  PRIMARY KEY(inst, tipo));
CREATE TABLE IF NOT EXISTS meta(clave TEXT PRIMARY KEY, valor TEXT);
CREATE TABLE IF NOT EXISTS archivos(inst TEXT, tipo TEXT, nombre TEXT, desde INTEGER,
  hasta INTEGER, ruta TEXT, PRIMARY KEY(inst, tipo, nombre));
"""


class DB:
    def __init__(self, ruta=None):
        self.ruta = ruta or config.DATOS / "titan.db"
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self.con.executescript(ESQUEMA)
        self._migrar()

    def _migrar(self):
        """Arreglos de datos de versiones anteriores; cada uno se aplica una sola vez."""
        if not self.q("SELECT 1 FROM meta WHERE clave='vol_base_spot'"):
            # v1 guardaba en vol_base de spot el volumen en USDT (columna volCcy de OKX).
            with self.con:
                self.con.execute("UPDATE velas SET vol_base=vol WHERE clase='precio' "
                                 "AND inst NOT LIKE '%-SWAP'")
                self.con.execute("INSERT INTO meta VALUES('vol_base_spot', '1')")

    @property
    def con(self):
        if not hasattr(self._local, "con"):
            con = sqlite3.connect(self.ruta, timeout=30)
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA synchronous=NORMAL")
            self._local.con = con
        return self._local.con

    def cerrar(self):
        """Cierra la conexión del hilo actual (en Windows un archivo abierto no se puede mover)."""
        con = getattr(self._local, "con", None)
        if con is not None:
            con.close()
            del self._local.con

    def q(self, sql, *args):
        return self.con.execute(sql, args).fetchall()

    def x(self, sql, *args):
        with self.con:
            return self.con.execute(sql, args).rowcount

    def xm(self, sql, filas):
        with self.con:
            self.con.executemany(sql, filas)

    def hueco(self, inst, tipo, desde, hasta, estado="abierto"):
        self.x("INSERT INTO huecos VALUES(?,?,?,?,?) ON CONFLICT(inst,tipo,desde) "
               "DO UPDATE SET hasta=MAX(hasta, excluded.hasta)", inst, tipo, desde, hasta, estado)

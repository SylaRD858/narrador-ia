"""SQLite con migraciones numeradas. Una sola conexión protegida por candado: es una app local."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

from . import config

MIGRACIONES = config.RAIZ / "db" / "migraciones"


class Base:
    def __init__(self, ruta: Path | str):
        self.ruta = str(ruta)
        self._candado = threading.RLock()
        self._abrir()

    def _abrir(self) -> None:
        if self.ruta != ":memory:":
            Path(self.ruta).parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(self.ruta, check_same_thread=False, isolation_level=None)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA foreign_keys=ON")
        self.con.execute("PRAGMA journal_mode=WAL")
        self._migrar()

    def _migrar(self) -> None:
        version = self.con.execute("PRAGMA user_version").fetchone()[0]
        for archivo in sorted(MIGRACIONES.glob("*.sql")):
            n = int(archivo.name.split("_")[0])
            if n > version:
                sql = archivo.read_text(encoding="utf-8")
                self.con.executescript(f"BEGIN;\n{sql}\nPRAGMA user_version={n};\nCOMMIT;")

    @contextmanager
    def transaccion(self):
        with self._candado:
            if self.con.in_transaction:  # anidada: manda la de afuera
                yield
                return
            self.con.execute("BEGIN IMMEDIATE")
            try:
                yield
            except BaseException:
                self.con.execute("ROLLBACK")
                raise
            self.con.execute("COMMIT")

    def todos(self, sql: str, *args) -> list[dict]:
        with self._candado:
            return [dict(f) for f in self.con.execute(sql, args).fetchall()]

    def uno(self, sql: str, *args) -> dict | None:
        with self._candado:
            f = self.con.execute(sql, args).fetchone()
            return dict(f) if f else None

    def ejecutar(self, sql: str, *args) -> int:
        with self._candado:
            return self.con.execute(sql, args).lastrowid

    def insertar(self, tabla: str, **campos) -> int:
        cols = ", ".join(campos)
        marcas = ", ".join("?" * len(campos))
        return self.ejecutar(f"INSERT INTO {tabla} ({cols}) VALUES ({marcas})", *campos.values())

    def actualizar(self, tabla: str, id_: int, **campos) -> None:
        if campos:
            pares = ", ".join(f"{c}=?" for c in campos)
            self.ejecutar(f"UPDATE {tabla} SET {pares} WHERE id=?", *campos.values(), id_)

    # ── ajustes en vivo ──
    def ajuste(self, clave: str):
        f = self.uno("SELECT valor FROM ajustes WHERE clave=?", clave)
        return json.loads(f["valor"]) if f else config.AJUSTES[clave]

    def ajustes(self) -> dict:
        guardados = {f["clave"]: json.loads(f["valor"]) for f in self.todos("SELECT * FROM ajustes")}
        return {**config.AJUSTES, **{k: v for k, v in guardados.items() if k in config.AJUSTES}}

    def fijar_ajuste(self, clave: str, valor) -> None:
        if clave not in config.AJUSTES:
            raise KeyError(clave)
        tipo = type(config.AJUSTES[clave])
        valor = bool(valor) if tipo is bool else (float(valor) if tipo in (int, float) else str(valor))
        self.ejecutar("INSERT INTO ajustes VALUES (?,?) ON CONFLICT(clave) DO UPDATE SET valor=excluded.valor",
                      clave, json.dumps(valor))

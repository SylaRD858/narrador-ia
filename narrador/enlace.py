"""Enlace entre la PC de transmisión y la página en internet.

Cada dato tiene un solo dueño, así nunca hay dos versiones peleando:
  - INTERNET manda en ligas, equipos, jugadores, historial, reglamentos, personal, comerciales y calendario.
    Si se cambian desde el panel de la PC, la PC reenvía el cambio a internet y luego lo baja.
  - La PC manda en el juego que transmite: jugadas, marcador, alineación usada y apuntes públicos.
    Sin internet sigue trabajando y lo sube al volver (tabla juegos_pendientes).
"""
from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import logging
import re
import time

import httpx

from . import config
from .db import Base

log = logging.getLogger("enlace")
CATALOGO = ("ligas", "temporadas", "equipos", "jugadores", "jugador_equipo_historial", "estadisticas_previas", "personal",
            "comerciales", "reglamentos", "reglas_trozos", "juegos")
DEL_JUEGO = ("alineaciones", "juego_personal", "eventos", "apuntes")
CON_JUEGO = (*DEL_JUEGO, "estados_historial", "directrices", "comerciales_emitidos", "remates_usados", "alertas_camara",
             "narracion_log", "correcciones_log", "juegos_pendientes")
VIVO = ("estado", "estado_json", "puntos_v", "puntos_l", "resumen")
# Rutas del panel que cambian datos de internet: la PC las reenvía tal cual.
REENVIAR = re.compile(r"/api/(datos/\w+(/\d+)?|jugadores/\d+/(traspaso|estadisticas)|equipos/\d+/importar|reglamentos(/\d+)?"
                      r"|ligas/\d+/calendario|juegos(/\d+(/resultado)?)?)")


def _columnas(db: Base, tabla: str) -> list[str]:
    return [c["name"] for c in db.todos(f"PRAGMA table_info({tabla})")]


# ───────────── exportar ─────────────
def exportar(db: Base, completo: bool = False) -> dict:
    with db.transaccion():
        d = {t: db.todos(f"SELECT * FROM {t} ORDER BY id") for t in CATALOGO}
        if completo:
            d["alineaciones"] = db.todos("SELECT * FROM alineaciones")
            d["juego_personal"] = db.todos("SELECT * FROM juego_personal")
            d["eventos"] = db.todos("SELECT * FROM eventos ORDER BY id")
            d["apuntes"] = db.todos("SELECT * FROM apuntes WHERE publico=1 ORDER BY id")
        else:       # las alineaciones preparadas en internet bajan antes del juego
            for t in ("alineaciones", "juego_personal"):
                d[t] = db.todos(f"SELECT x.* FROM {t} x JOIN juegos j ON j.id=x.juego_id WHERE j.estado='programado'")
    return d


def paquete(db: Base, juego_id: int) -> dict | None:
    j = db.uno("SELECT * FROM juegos WHERE id=?", juego_id)
    return j and {"juego": j, "alineaciones": db.todos("SELECT * FROM alineaciones WHERE juego_id=?", juego_id),
                  "juego_personal": db.todos("SELECT * FROM juego_personal WHERE juego_id=?", juego_id),
                  "eventos": db.todos("SELECT * FROM eventos WHERE juego_id=? AND anulado=0 ORDER BY id", juego_id),
                  "apuntes": db.todos("SELECT * FROM apuntes WHERE juego_id=? AND publico=1 ORDER BY id", juego_id)}


# ───────────── aplicar en la PC ─────────────
def aplicar_catalogo(db: Base, d: dict) -> None:
    """Deja la copia de la PC igual a internet, sin tocar los juegos con cambios por subir."""
    with db.transaccion():
        db.ejecutar("PRAGMA defer_foreign_keys=ON")
        pendientes = {f["juego_id"] for f in db.todos("SELECT juego_id FROM juegos_pendientes")}
        nuevos = {t: {f["id"]: f for f in d[t]} for t in CATALOGO}
        viejos = {t: {f["id"]: f for f in db.todos(f"SELECT * FROM {t}")} for t in CATALOGO}
        for j, v in viejos["juegos"].items():       # número de juego reutilizado para otro partido: empezar limpio
            n = nuevos["juegos"].get(j)
            if n and j not in pendientes and (n["visitante_id"], n["local_id"]) != (v["visitante_id"], v["local_id"]):
                for t in CON_JUEGO:
                    db.ejecutar(f"DELETE FROM {t} WHERE juego_id=?", j)
        for t in reversed(CATALOGO):
            for i, fila in viejos[t].items():
                if t == "juegos" and i in pendientes:
                    continue
                if i not in nuevos[t] or (t == "reglas_trozos" and nuevos[t][i] != fila):
                    db.ejecutar(f"DELETE FROM {t} WHERE id=?", i)
                    viejos[t] = {k: v for k, v in viejos[t].items() if k != i}
        for t in CATALOGO:
            cols = _columnas(db, t)
            for i, fila in nuevos[t].items():
                if t == "juegos" and i in pendientes:
                    continue
                datos = {c: fila[c] for c in cols if c in fila}
                if i not in viejos[t]:
                    db.insertar(t, **datos)
                    continue
                cambios = {c: v for c, v in datos.items() if viejos[t][i][c] != v}
                if t == "jugador_equipo_historial":     # la base prohíbe reescribir el historial, y está bien
                    cambios = {c: v for c, v in cambios.items() if c not in ("jugador_id", "equipo_id", "liga_id")}
                db.actualizar(t, i, **cambios)
        for t in ("alineaciones", "juego_personal"):
            por: dict[int, list] = {}
            for f in d.get(t, []):
                por.setdefault(f["juego_id"], []).append(f)
            for j, n in nuevos["juegos"].items():
                if n["estado"] == "programado" and j not in pendientes:
                    db.ejecutar(f"DELETE FROM {t} WHERE juego_id=?", j)
                    for f in por.get(j, []):
                        db.insertar(t, **f)


def vaciar(db: Base) -> None:
    """Quita ligas y juegos (no los ajustes ni los perfiles de audio y OBS). Se usa al conectar una PC, tras hacer copia."""
    with db.transaccion():
        db.ejecutar("PRAGMA defer_foreign_keys=ON")
        disparadores = db.todos("SELECT name, sql FROM sqlite_master WHERE type='trigger' AND name LIKE 'historial_no_%'")
        for t in disparadores:
            db.ejecutar(f"DROP TRIGGER {t['name']}")
        for t in (*CON_JUEGO, "usuario_ligas", *reversed(CATALOGO)):
            db.ejecutar(f"DELETE FROM {t}")
        for t in disparadores:
            db.ejecutar(t["sql"])


def cargar_todo(db: Base, d: dict) -> None:
    """Carga una exportación completa en una base sin ligas."""
    with db.transaccion():
        if db.uno("SELECT 1 FROM ligas"):
            raise ValueError("Ya hay ligas registradas ahí; no se puede cargar encima")
        db.ejecutar("PRAGMA defer_foreign_keys=ON")
        for t in (*CATALOGO, *DEL_JUEGO):
            cols = set(_columnas(db, t))
            for f in d.get(t, []):
                db.insertar(t, **{c: v for c, v in f.items() if c in cols})


# ───────────── aplicar en internet ─────────────
def aplicar_juego(db: Base, p: dict) -> int:
    """Guarda lo que transmitió la PC. Devuelve el número del juego, que puede ser otro si aquí ya no existía."""
    j = p["juego"]
    with db.transaccion():
        cols = set(_columnas(db, "juegos"))
        actual = db.uno("SELECT * FROM juegos WHERE id=?", int(j["id"]))
        if actual and (actual["visitante_id"], actual["local_id"]) == (j["visitante_id"], j["local_id"]):
            gid = actual["id"]
            db.actualizar("juegos", gid, **{c: j[c] for c in VIVO})
        else:           # lo borraron o rehicieron el calendario mientras la PC estaba sin internet: no se pierde
            gid = db.insertar("juegos", **{c: v for c, v in j.items() if c in cols and c != "id"})
        for t in DEL_JUEGO:
            db.ejecutar(f"DELETE FROM {t} WHERE juego_id=?", gid)
            cols_t = set(_columnas(db, t)) - {"id", "juego_id"}
            for f in p.get(t, []):
                db.insertar(t, juego_id=gid, **{c: v for c, v in f.items() if c in cols_t})
    return gid


def renumerar(db: Base, viejo: int, nuevo: int) -> None:
    with db.transaccion():
        db.ejecutar("PRAGMA defer_foreign_keys=ON")
        if db.uno("SELECT 1 FROM juegos WHERE id=?", nuevo):
            for t in CON_JUEGO:
                db.ejecutar(f"DELETE FROM {t} WHERE juego_id=?", nuevo)
            db.ejecutar("DELETE FROM juegos WHERE id=?", nuevo)
        db.ejecutar("UPDATE juegos SET id=? WHERE id=?", nuevo, viejo)
        for t in CON_JUEGO:
            db.ejecutar(f"UPDATE {t} SET juego_id=? WHERE juego_id=?", nuevo, viejo)


def marcar(db: Base, juego_id: int) -> None:
    if config.ESPEJO_URL and config.ROL == "local":
        db.ejecutar("INSERT INTO juegos_pendientes (juego_id) VALUES (?) ON CONFLICT(juego_id) DO UPDATE SET version=version+1", juego_id)


# ───────────── cliente en la PC ─────────────
def cliente() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=config.ESPEJO_URL, timeout=httpx.Timeout(30, connect=6),
                             headers={"Authorization": f"Bearer {config.ESPEJO_CLAVE}"})


def comprimir(d) -> dict:
    return {"content": gzip.compress(json.dumps(d).encode()), "headers": {"Content-Type": "application/gzip"}}


async def subir_imagenes(c: httpx.AsyncClient, nombres: set[str]) -> None:
    if not nombres:
        return
    r = await c.get("/api/enlace/imagenes")
    r.raise_for_status()
    for n in sorted(nombres - set(r.json())):
        f = config.DATOS / "imagenes" / n
        if f.exists():
            (await c.post("/api/enlace/imagen", files={"archivo": f.read_bytes()})).raise_for_status()


def imagenes_en_uso(db: Base) -> set[str]:
    return {f["u"].rsplit("/", 1)[-1] for f in db.todos(
        "SELECT logo_url AS u FROM ligas UNION SELECT logo_url FROM equipos UNION SELECT foto_url FROM jugadores") if f["u"]}


async def bajar_imagenes(c: httpx.AsyncClient, db: Base) -> None:
    carpeta = config.DATOS / "imagenes"
    carpeta.mkdir(parents=True, exist_ok=True)
    for n in imagenes_en_uso(db):
        if re.fullmatch(r"[0-9a-f]{24}\.(png|jpg|webp)", n) and not (carpeta / n).exists():
            r = await c.get("/imagenes/" + n)
            if r.status_code == 200:
                (carpeta / n).write_bytes(r.content)


class Enlace:
    def __init__(self, app):
        self.app = app
        self.error = ""
        self.ultima = 0.0           # hora de la última sincronización buena
        self._huella = ""
        self._visto = -1
        self._latido = 0.0
        self._bajado = 0.0
        self._candado = asyncio.Lock()

    def ver(self) -> dict:
        return {"url": config.ESPEJO_URL, "error": self.error, "ultima": self.ultima,
                "pendientes": self.app.db.uno("SELECT COUNT(*) AS n FROM juegos_pendientes")["n"]}

    async def bucle(self) -> None:
        async with cliente() as c:
            while True:
                try:
                    await self.sincronizar(c)
                    self.error, self.ultima = "", time.time()
                    espera = 2
                except asyncio.CancelledError:
                    raise
                except Exception as e:          # sin internet la transmisión sigue igual
                    codigo = getattr(getattr(e, "response", None), "status_code", None)
                    nuevo = "La clave de enlace no es correcta" if codigo in (401, 403, 404) else \
                        f"La página respondió con error {codigo}" if codigo else "Sin conexión con la página"
                    if nuevo != self.error:
                        log.warning("%s (%s)", nuevo, e)
                    self.error, espera = nuevo, 12
                await asyncio.sleep(espera)

    async def sincronizar(self, c: httpx.AsyncClient, bajar: bool = False) -> None:
        async with self._candado:
            app = self.app
            if app.sesion.version != self._visto or time.monotonic() - self._latido > 60:
                v = app.sesion.version
                (await c.post("/api/enlace/vivo", json={"juego": app.sesion.publico()})).raise_for_status()
                self._visto, self._latido = v, time.monotonic()
            for p in app.db.todos("SELECT * FROM juegos_pendientes"):
                r = await c.post("/api/enlace/juego", **comprimir(paquete(app.db, p["juego_id"])))
                r.raise_for_status()
                gid = r.json()["id"]
                app.db.ejecutar("DELETE FROM juegos_pendientes WHERE juego_id=? AND version=?", p["juego_id"], p["version"])
                if gid != p["juego_id"]:
                    renumerar(app.db, p["juego_id"], gid)
                    if app.sesion.juego and app.sesion.juego["id"] == p["juego_id"]:
                        app.sesion.juego["id"] = gid
            if bajar or time.monotonic() - self._bajado > 30 or not self._bajado:
                r = await c.get("/api/enlace/catalogo", headers={"If-None-Match": self._huella})
                if r.status_code != 304:
                    r.raise_for_status()
                    await asyncio.to_thread(aplicar_catalogo, app.db, r.json())
                    self._huella = r.headers.get("etag", "")
                    await bajar_imagenes(c, app.db)
                    self._refrescar()
                self._bajado = time.monotonic()

    def _refrescar(self) -> None:
        s = self.app.sesion
        if s.juego:
            if self.app.db.uno("SELECT 1 FROM juegos WHERE id=?", s.juego["id"]):
                s.cargar(s.juego["id"])
            else:
                s.juego = None
        self.app.publicar()

    async def reenviar(self, metodo: str, ruta: str, consulta: str, tipo: str | None, cuerpo: bytes) -> tuple[int, bytes]:
        """Un cambio hecho en el panel de la PC: se aplica en internet y baja enseguida."""
        try:
            async with cliente() as c:
                await subir_imagenes(c, set(re.findall(r"/imagenes/([0-9a-f]{24}\.\w+)", cuerpo[:200_000].decode("utf-8", "ignore")))
                                     if tipo and "json" in tipo else set())
                if ruta.startswith("/api/juegos/"):
                    await self.sincronizar(c)       # que internet sepa primero si ese juego ya empezó
                r = await c.request(metodo, ruta + (f"?{consulta}" if consulta else ""), content=cuerpo,
                                    headers={"Content-Type": tipo} if tipo else {})
                if r.status_code < 400:
                    await self.sincronizar(c, bajar=True)
                return r.status_code, r.content
        except httpx.HTTPError:
            return 503, json.dumps({"detail": "Sin conexión con la página en internet. Este cambio se guarda allá: inténtelo cuando "
                                              "vuelva. El juego, el marcador y la alineación sí funcionan sin internet."}).encode()


# ───────────── servidor ─────────────
class Catalogo:
    """Evita rearmar la exportación si nada cambió."""

    def __init__(self):
        self._cambios = None
        self.cuerpo, self.huella = b"", ""

    def leer(self, db: Base) -> tuple[bytes, str]:
        n = db.con.total_changes
        if n != self._cambios:
            self.cuerpo = json.dumps(exportar(db), ensure_ascii=False).encode()
            self.huella = '"' + hashlib.sha256(self.cuerpo).hexdigest()[:32] + '"'
            self._cambios = n
        return self.cuerpo, self.huella


# ───────────── conectar (una sola vez, desde la consola) ─────────────
def conectar() -> None:
    from .asistente import _si, guardar_env
    print("\n=== Conectar esta PC con su página en internet ===\nCierre primero el Narrador IA si está abierto.\n")
    url = input(f"Dirección de la página [{config.ESPEJO_URL or 'https://...'}]: ").strip().rstrip("/") or config.ESPEJO_URL
    clave = input("Clave de enlace (la dio el instalador del servidor): ").strip() or config.ESPEJO_CLAVE
    if not re.match(r"https://|http://(127\.0\.0\.1|localhost)", url):
        print("La dirección debe empezar con https://")
        return
    config.ESPEJO_URL, config.ESPEJO_CLAVE = url, clave
    db = Base(config.DATOS / "narrador.db")
    try:
        asyncio.run(_conectar(db, _si))
    except httpx.HTTPStatusError as e:
        print("La clave de enlace no es correcta." if e.response.status_code in (401, 403, 404) else f"La página respondió: {e.response.status_code}")
        return
    except httpx.HTTPError:
        print("No pude llegar a esa dirección. Revise que esté bien escrita y que tenga internet.")
        return
    except RuntimeError as e:
        print(e)
        return
    guardar_env({"ESPEJO_URL": url, "ESPEJO_CLAVE": clave})
    print("\nConectado. Abra el Narrador IA: desde ahora se sincroniza solo.")


async def _conectar(db: Base, preguntar) -> None:
    async with cliente() as c:
        r = await c.get("/api/enlace/estado")
        r.raise_for_status()
        alla, aqui = r.json()["ligas"], db.uno("SELECT COUNT(*) AS n FROM ligas")["n"]
        if not alla and aqui:
            nombres = ", ".join(f["nombre"] for f in db.todos("SELECT nombre FROM ligas"))
            if not preguntar(f"La página está vacía. ¿Subir lo de esta PC ({nombres})?"):
                raise RuntimeError("No se hizo ningún cambio.")
            await subir_imagenes(c, imagenes_en_uso(db))
            (await c.post("/api/enlace/sembrar", **comprimir(exportar(db, completo=True)))).raise_for_status()
            print("Subido.")
            return
        if aqui:
            copia = config.DATOS / f"copia-antes-de-conectar-{time.strftime('%Y%m%d-%H%M%S')}.db"
            print(f"La página ya tiene {alla} liga(s). Esta PC tomará lo de la página y dejará de usar sus {aqui} liga(s) locales.")
            if not preguntar("Se guarda una copia antes. ¿Continuar?", False):
                raise RuntimeError("No se hizo ningún cambio.")
            db.ejecutar("VACUUM INTO ?", str(copia))
            print("Copia:", copia.name)
        r = await c.get("/api/enlace/catalogo?completo=1")
        r.raise_for_status()
        vaciar(db)
        cargar_todo(db, r.json())
        await bajar_imagenes(c, db)
        print("Datos de la página cargados en esta PC.")

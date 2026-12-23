"""API HTTP + WebSockets y archivos web."""
from __future__ import annotations

import asyncio
import contextlib
import gzip
import hashlib
import hmac
import json
import logging
import re
import secrets
import socket
import sqlite3
import time
from datetime import date, timedelta
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import Body, Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, calendario, config, cuentas, enlace
from .cerebro import fichas, reglas
from .cerebro.comandos import AYUDA
from .db import Base
from .deportes import DEPORTES, crear
from .orquestador import Orquestador
from .sesion import Sesion, hoy

log = logging.getLogger("servidor")
WEB = config.RAIZ / "web"
LOCAL = config.ROL == "local"
COOKIE = "narrador_control"


# ───────────── acceso ─────────────
def _secreto() -> bytes:
    f = config.DATOS / "secreto.key"
    if not f.exists():
        config.DATOS.mkdir(parents=True, exist_ok=True)
        f.write_text(secrets.token_hex(32))
        f.chmod(0o600)
    return (f.read_text() + config.PIN).encode()       # cambiar el PIN cierra todas las sesiones


def firmar(vence: int) -> str:
    return f"{vence}.{hmac.new(_secreto(), str(vence).encode(), hashlib.sha256).hexdigest()}"


def valido(token: str | None) -> bool:
    vence, _, _ = (token or "").partition(".")
    return vence.isdigit() and int(vence) > time.time() and hmac.compare_digest(token or "", firmar(int(vence)))


def _firma(texto: str) -> str:
    return hmac.new(_secreto(), texto.encode(), hashlib.sha256).hexdigest()


def usuario_de(request: Request) -> dict | None:
    """Quién hace la petición: en la PC, quien tenga el PIN; en internet, una cuenta o la PC enlazada."""
    if LOCAL:
        return cuentas.DUENO if valido(request.cookies.get(COOKIE)) else None
    if con_clave(request):
        return cuentas.DUENO
    p = (request.cookies.get(COOKIE) or "").split(".")
    if len(p) != 4 or not all(x.isdigit() for x in p[:3]) or int(p[1]) < time.time() or not hmac.compare_digest(p[3], _firma(".".join(p[:3]))):
        return None
    db = request.app.state.app.db
    u = db.uno("SELECT id, usuario, nombre, rol, sello FROM usuarios WHERE id=? AND activo=1", int(p[0]))
    if not u or u["sello"] != int(p[2]):
        return None
    return {**u, "ligas": {f["liga_id"] for f in db.todos("SELECT liga_id FROM usuario_ligas WHERE usuario_id=?", u["id"])}}


def con_clave(request: Request) -> bool:
    dado = request.headers.get("authorization", "").removeprefix("Bearer ")
    if LOCAL or not dado:
        return False
    if config.ESPEJO_CLAVE and hmac.compare_digest(dado.encode(), config.ESPEJO_CLAVE.encode()):
        return True
    return cuentas.llave_valida(request.app.state.app.db, dado)


def con_sesion(request: Request) -> dict:
    u = usuario_de(request)
    if not u:
        raise HTTPException(401, "Entre con el PIN de control" if LOCAL else "Entre con su usuario")
    return u


def dueno(request: Request) -> dict:
    u = con_sesion(request)
    if u["rol"] != "dueno":
        raise HTTPException(403, "Solo el dueño de la página puede hacer eso")
    return u


async def gestor(request: Request) -> dict:
    """Puerta de los datos de liga. Una cuenta de liga solo pasa si TODO lo que toca es de sus ligas; ante la duda, no."""
    u = con_sesion(request)
    if u["rol"] == "dueno":
        return u
    if request.method == "GET" and request.url.path == "/api/datos/ligas":
        return u                            # la lista se filtra en la ruta
    tipo, cuerpo = request.headers.get("content-type", ""), {}
    if "json" in tipo:
        cuerpo = await request.json()
    elif "multipart" in tipo:
        cuerpo = {"liga_id": (await request.form()).get("liga_id")}
    ligas = cuentas.ligas_tocadas(request.app.state.app.db, request.method, request.path_params, dict(request.query_params),
                                  cuerpo if isinstance(cuerpo, dict) else {}, u["ligas"])
    if not ligas or not ligas <= u["ligas"]:
        raise HTTPException(403, "Su cuenta no tiene permiso para eso")
    return u


def control(request: Request) -> None:
    """Transmisión en vivo: solo existe en la PC."""
    if not LOCAL:
        raise HTTPException(404)
    if not valido(request.cookies.get(COOKIE)):
        raise HTTPException(401, "Entre con el PIN de control")


_fallos: dict[str, list[float]] = {}


@asynccontextmanager
async def vida(api: FastAPI):
    api.state.app = Orquestador(Base(config.DATOS / "narrador.db"))
    await api.state.app.iniciar()
    yield
    await api.state.app.parar()


api = FastAPI(title="Narrador IA", version=__version__, lifespan=vida, docs_url=None, redoc_url=None, openapi_url=None)


def ap(request: Request) -> Orquestador:
    return request.app.state.app


@api.exception_handler(ValueError)
async def _valor(_, e):
    return JSONResponse({"detail": str(e)}, 400)


@api.exception_handler(sqlite3.IntegrityError)
async def _integridad(_, e):
    m = str(e)
    if "UNIQUE" in m:
        m = "Ya existe un registro igual"
    elif "FOREIGN KEY" in m:
        m = "No se puede: hay registros que dependen de este (o falta el dato relacionado)"
    elif "CHECK" in m or "NOT NULL" in m:
        m = "Faltan datos o hay un valor inválido"
    return JSONResponse({"detail": m}, 409)


@api.exception_handler(RuntimeError)
async def _ejecucion(_, e):
    return JSONResponse({"detail": str(e)}, 503)


@api.middleware("http")
async def _cabeceras(request, seguir):
    ruta, cambia = request.url.path, request.method not in ("GET", "HEAD", "OPTIONS")
    origen = request.headers.get("origin")
    if cambia and origen and urlparse(origen).netloc != request.headers.get("host"):
        return JSONResponse({"detail": "Petición de otro sitio"}, 403)
    lazo = request.app.state.app.enlace
    if cambia and lazo and enlace.REENVIAR.fullmatch(ruta):
        if not usuario_de(request):
            return JSONResponse({"detail": "Entre con el PIN de control"}, 401)
        codigo, cuerpo = await lazo.reenviar(request.method, ruta, request.url.query, request.headers.get("content-type"), await request.body())
        if codigo in (401, 404) and b"clave" not in cuerpo:
            codigo = 502 if codigo == 401 else 404
        return Response(cuerpo, codigo, media_type="application/json")
    r = await seguir(request)
    r.headers["X-Content-Type-Options"] = "nosniff"
    if not request.url.path.startswith("/overlay"):
        r.headers["X-Frame-Options"] = "SAMEORIGIN"
    if not request.url.path.startswith("/api"):
        r.headers["Cache-Control"] = "no-cache"
    return r


@api.get("/api/acceso")
def acceso(request: Request):
    u = usuario_de(request)
    app = request.app.state.app
    return {"modo": "local" if LOCAL else "web", "enlazada": bool(app.enlace), "decidir": app.por_enlazar and app.por_enlazar["decidir"] if u else None, "usuario": u and {"nombre": u["nombre"], "usuario": u["usuario"], "dueno": u["rol"] == "dueno"}}


@api.post("/api/salir")
def salir(response: Response):
    response.delete_cookie(COOKIE)
    return {"ok": True}


def _entrar_con_cuenta(app: Orquestador, usuario: str, clave: str) -> None:
    """En la PC: la misma cuenta de la página. La primera vez conecta la PC; después también funciona sin internet."""
    import httpx
    recuerdo = config.DATOS / "acceso.json"
    guardado = json.loads(recuerdo.read_text(encoding="utf-8")) if recuerdo.exists() else {}
    if app.enlace and "autorizada" not in app.enlace.error and guardado.get("usuario") == usuario and cuentas.coincide(clave[:200], guardado["hash"]):
        return
    url = config.ESPEJO_URL or config.SERVIDOR
    try:
        r = httpx.post(url + "/api/entrar", json={"usuario": usuario, "clave": clave, "pc": socket.gethostname()}, timeout=20)
        d = r.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(503, "No hay conexión con el servidor. La primera vez hace falta internet; mientras tanto puede entrar con el PIN") from None
    if r.status_code != 200:
        raise HTTPException(r.status_code if r.status_code in (401, 403, 429) else 502, d.get("detail") or "El servidor no respondió bien")
    config.DATOS.mkdir(parents=True, exist_ok=True)
    recuerdo.write_text(json.dumps({"usuario": usuario, "hash": cuentas.cifrar(clave[:200])}), encoding="utf-8")
    with contextlib.suppress(OSError):
        recuerdo.chmod(0o600)
    if app.enlace:                          # ya estaba conectada: solo cambió la contraseña o se renovó la llave
        _recordar_enlace(url, d["llave"])
    else:
        app.por_enlazar = {"url": url, "llave": d["llave"], "decidir": {
            "aqui": [f["nombre"] for f in app.db.todos("SELECT nombre FROM ligas ORDER BY id")], "alla": d["ligas"]}}


def _recordar_enlace(url: str, llave: str) -> None:
    from .asistente import guardar_env
    config.ESPEJO_URL, config.ESPEJO_CLAVE = url, llave
    guardar_env({"ESPEJO_URL": url, "ESPEJO_CLAVE": llave})


@api.post("/api/enlazar", dependencies=[Depends(control)])
async def enlazar(accion: str = Body(embed=True), app: Orquestador = Depends(ap)):
    """Primera conexión de la PC: subir sus ligas o usar las del servidor."""
    p = app.por_enlazar
    if not p or accion not in ("subir", "bajar"):
        raise ValueError("No hay conexión pendiente")
    import httpx
    try:
        copia = await enlace.primera_vez(app.db, p["url"], p["llave"], accion)
    except httpx.HTTPError:
        raise HTTPException(503, "Se cortó la conexión con el servidor. Inténtelo de nuevo") from None
    app.por_enlazar = None
    _recordar_enlace(p["url"], p["llave"])
    app.iniciar_enlace()
    if app.sesion.juego and not app.db.uno("SELECT 1 FROM juegos WHERE id=?", app.sesion.juego["id"]):
        app.sesion.juego = None
    app.publicar()
    return {"copia": copia}


def _galleta(request: Request, response: Response, valor: str) -> None:
    response.set_cookie(COOKIE, valor, max_age=30 * 86400, httponly=True, samesite="strict", secure=request.url.scheme == "https")


@api.post("/api/entrar")
def entrar(request: Request, response: Response, pin: str = Body(""), usuario: str = Body(""), clave: str = Body(""), pc: str = Body("")):
    ip = request.client.host if request.client else "?"
    recientes = [t for t in _fallos.get(ip, []) if time.time() - t < 60]
    if len(recientes) >= 5:
        raise HTTPException(429, "Demasiados intentos. Espere un minuto")
    if not LOCAL:
        u = cuentas.entrar(request.app.state.app.db, usuario, clave)
        if not u:
            _fallos[ip] = [*recientes, time.time()]
            raise HTTPException(401, "Usuario o contraseña incorrectos")
        _fallos.pop(ip, None)
        if pc:                              # el programa de la PC pide su llave
            if u["rol"] != "dueno":
                raise HTTPException(403, "Solo la cuenta del dueño puede conectar una PC de transmisión")
            db = request.app.state.app.db
            return {"llave": cuentas.crear_dispositivo(db, u["id"], pc), "ligas": db.uno("SELECT COUNT(*) AS n FROM ligas")["n"]}
        base = f"{u['id']}.{int(time.time()) + 30 * 86400}.{u['sello']}"
        _galleta(request, response, f"{base}.{_firma(base)}")
        return {"ok": True}
    if usuario:
        try:
            _entrar_con_cuenta(request.app.state.app, usuario.strip().lower(), clave)
        except HTTPException as e:
            if e.status_code == 401:
                _fallos[ip] = [*recientes, time.time()]
            raise
        _fallos.pop(ip, None)
        _galleta(request, response, firmar(int(time.time()) + 30 * 86400))
        return {"ok": True}
    if not config.PIN or not hmac.compare_digest(pin.encode(), config.PIN.encode()):
        _fallos[ip] = [*recientes, time.time()]
        raise HTTPException(401, "PIN incorrecto")
    _fallos.pop(ip, None)
    _galleta(request, response, firmar(int(time.time()) + 30 * 86400))
    return {"ok": True}


# ───────────── cuentas (solo en internet) ─────────────
@api.get("/api/usuarios", dependencies=[Depends(dueno)])
def usuarios(app: Orquestador = Depends(ap)):
    ligas: dict[int, list] = {}
    for f in app.db.todos("SELECT * FROM usuario_ligas"):
        ligas.setdefault(f["usuario_id"], []).append(f["liga_id"])
    return [{**u, "ligas": ligas.get(u["id"], [])} for u in app.db.todos("SELECT id, usuario, nombre, rol, activo FROM usuarios ORDER BY rol, nombre")]


@api.post("/api/usuarios", dependencies=[Depends(dueno)])
def usuario_crear(d: dict = Body(), app: Orquestador = Depends(ap)):
    return {"id": cuentas.guardar(app.db, d)}


@api.put("/api/usuarios/{uid}", dependencies=[Depends(dueno)])
def usuario_editar(uid: int, d: dict = Body(), app: Orquestador = Depends(ap)):
    cuentas.guardar(app.db, d, uid)
    return {"ok": True}


@api.get("/api/dispositivos", dependencies=[Depends(dueno)])
def dispositivos(app: Orquestador = Depends(ap)):
    return app.db.todos("SELECT id, nombre, creado FROM dispositivos ORDER BY id")


@api.delete("/api/dispositivos/{did}", dependencies=[Depends(dueno)])
def dispositivo_quitar(did: int, app: Orquestador = Depends(ap)):
    app.db.ejecutar("DELETE FROM dispositivos WHERE id=?", did)
    return {"ok": True}


@api.post("/api/mi-clave")
def mi_clave(actual: str = Body(), nueva: str = Body(), u: dict = Depends(con_sesion), app: Orquestador = Depends(ap)):
    if not u["id"] or not cuentas.entrar(app.db, u["usuario"], actual):
        raise ValueError("La contraseña actual no es correcta")
    cuentas.guardar(app.db, {"clave": nueva}, u["id"])
    return {"ok": True}


# ───────────── público ─────────────
JUEGO_SQL = """SELECT j.id, j.liga_id, j.deporte, j.fecha, j.hora, j.jornada, j.estadio, j.estado, j.puntos_v, j.puntos_l, j.resumen, li.nombre AS liga,
  j.visitante_id, v.nombre AS visitante, v.abreviatura AS visitante_abr, v.color AS visitante_color, v.logo_url AS visitante_logo,
  j.local_id, l.nombre AS local, l.abreviatura AS local_abr, l.color AS local_color, l.logo_url AS local_logo
  FROM juegos j JOIN equipos v ON v.id=j.visitante_id JOIN equipos l ON l.id=j.local_id JOIN ligas li ON li.id=j.liga_id"""


DEPORTE_NOMBRE = "json_extract(reglas_json, '$.deporte_nombre') AS deporte_nombre"
PROXIMOS = " WHERE j.estado='programado' AND j.fecha>=? ORDER BY j.fecha, COALESCE(j.hora,''), j.id"


def ayer() -> str:
    """Margen de un día: el servidor público puede estar en otra zona horaria."""
    return (date.today() - timedelta(1)).isoformat()


@api.get("/api/publico/inicio")
def inicio(app: Orquestador = Depends(ap)):
    return {
        "ligas": app.db.todos("SELECT id, nombre, deporte, " + DEPORTE_NOMBRE + ", logo_url, pais, descripcion, (SELECT COUNT(*) FROM equipos e WHERE e.liga_id=l.id) AS equipos FROM ligas l ORDER BY nombre"),
        "vivos": app.db.todos(JUEGO_SQL + " WHERE j.estado='en_vivo' ORDER BY j.fecha DESC"),
        "proximos": app.db.todos(JUEGO_SQL + PROXIMOS + " LIMIT 10", ayer()),
        "juegos": app.db.todos(JUEGO_SQL + " WHERE j.estado IN ('final','suspendido') ORDER BY j.fecha DESC, j.id DESC LIMIT 20"),
    }


@api.get("/api/publico/liga/{lid}")
def liga(lid: int, app: Orquestador = Depends(ap)):
    l = app.db.uno("SELECT id, nombre, deporte, " + DEPORTE_NOMBRE + ", logo_url, pais, descripcion FROM ligas WHERE id=?", lid)
    if not l:
        raise HTTPException(404, "Esa liga no existe")
    tabla = app.db.todos("""SELECT e.id, e.nombre, e.abreviatura, e.color, e.logo_url,
          COALESCE(SUM(CASE WHEN (j.visitante_id=e.id AND j.puntos_v>j.puntos_l) OR (j.local_id=e.id AND j.puntos_l>j.puntos_v) THEN 1 END),0) AS g,
          COALESCE(SUM(CASE WHEN (j.visitante_id=e.id AND j.puntos_v<j.puntos_l) OR (j.local_id=e.id AND j.puntos_l<j.puntos_v) THEN 1 END),0) AS p,
          COALESCE(SUM(CASE WHEN j.visitante_id=e.id THEN j.puntos_v-j.puntos_l WHEN j.local_id=e.id THEN j.puntos_l-j.puntos_v END),0) AS dif
        FROM equipos e LEFT JOIN juegos j ON j.estado='final' AND e.id IN (j.visitante_id, j.local_id)
          AND (j.temporada_id IS NULL OR j.temporada_id IN (SELECT id FROM temporadas WHERE activa=1))
        WHERE e.liga_id=? GROUP BY e.id ORDER BY g DESC, p, dif DESC, e.nombre""", lid)
    return {**l, "tabla": tabla, "temporadas": app.db.todos("SELECT id, nombre, activa FROM temporadas WHERE liga_id=? ORDER BY id DESC", lid),
            "proximos": app.db.todos(JUEGO_SQL + PROXIMOS.replace("ORDER", "AND j.liga_id=? ORDER") + " LIMIT 200", ayer(), lid),
            "juegos": app.db.todos(JUEGO_SQL + " WHERE j.liga_id=? AND j.estado<>'programado' ORDER BY j.fecha DESC, j.id DESC LIMIT 30", lid),
            "personal": app.db.todos("SELECT id, nombre, rol FROM personal WHERE liga_id=? AND activo=1 ORDER BY rol, nombre", lid),
            "reglamentos": app.db.todos("SELECT id, nombre FROM reglamentos WHERE liga_id=? ORDER BY nombre", lid)}


@api.get("/api/publico/liga/{lid}/reglas")
def reglas_publicas(lid: int, q: str = "", app: Orquestador = Depends(ap)):
    return reglas.buscar(app.db, lid, q[:200], 8)


ROSTER_SQL = """SELECT j.id, j.nombre, j.apodo, j.foto_url, j.posicion, h.numero, h.fecha_alta FROM jugador_equipo_historial h
  JOIN jugadores j ON j.id=h.jugador_id WHERE h.equipo_id=? AND h.fecha_baja IS NULL ORDER BY CAST(h.numero AS INTEGER), j.nombre"""


@api.get("/api/publico/equipo/{eid}")
def equipo(eid: int, app: Orquestador = Depends(ap)):
    e = app.db.uno("SELECT e.*, l.nombre AS liga FROM equipos e JOIN ligas l ON l.id=e.liga_id WHERE e.id=?", eid)
    if not e:
        raise HTTPException(404, "Ese equipo no existe")
    return {**e, "roster": app.db.todos(ROSTER_SQL, eid),
            "salidas": app.db.todos("""SELECT j.id, j.nombre, h.fecha_alta, h.fecha_baja FROM jugador_equipo_historial h JOIN jugadores j ON j.id=h.jugador_id
                WHERE h.equipo_id=? AND h.fecha_baja IS NOT NULL ORDER BY h.fecha_baja DESC LIMIT 30""", eid),
            "proximos": app.db.todos(JUEGO_SQL + PROXIMOS.replace("ORDER", "AND ? IN (j.visitante_id, j.local_id) ORDER") + " LIMIT 15", ayer(), eid),
            "juegos": app.db.todos(JUEGO_SQL + " WHERE ? IN (j.visitante_id, j.local_id) AND j.estado<>'programado' ORDER BY j.fecha DESC LIMIT 15", eid)}


@api.get("/api/publico/jugador/{jid}")
def jugador(jid: int, app: Orquestador = Depends(ap)):
    j = app.db.uno("SELECT id, nombre, apodo, posicion, batea, lanza, foto_url FROM jugadores WHERE id=?", jid)
    if not j:
        raise HTTPException(404, "Ese jugador no existe")
    # Números separados por el equipo con el que se lograron: un traspaso no los mueve.
    grupos: dict[tuple, dict] = {}
    filas = app.db.todos("""SELECT ev.tipo, ev.datos_json, ev.equipo_id, ju.temporada_id FROM eventos ev JOIN juegos ju ON ju.id=ev.juego_id
        WHERE ev.jugador_id=? AND ev.anulado=0""", jid)
    por: dict[tuple, list] = {}
    for f in filas:
        por.setdefault((f["temporada_id"], f["equipo_id"]), []).append(f)
    for k, evs in por.items():
        grupos[k] = fichas._suma_eventos(evs)
    for f in app.db.todos("SELECT * FROM estadisticas_previas WHERE jugador_id=?", jid):
        g = grupos.setdefault((f["temporada_id"], f["equipo_id"]), {})
        for c, v in json.loads(f["datos_json"]).items():
            g[c] = g.get(c, 0) + v
    nombre = lambda tabla, i: (app.db.uno(f"SELECT nombre FROM {tabla} WHERE id=?", i) or {}).get("nombre", "—") if i else "—"
    stats = [{"temporada": nombre("temporadas", t), "equipo": nombre("equipos", e), **g, "avg": fichas.promedio(g)}
             for (t, e), g in sorted(grupos.items(), key=lambda x: (x[0][0] or 0), reverse=True) if g]
    return {**j, "historial": [{k: h[k] for k in ("equipo", "equipo_id", "color", "liga", "temporada", "numero", "fecha_alta", "fecha_baja", "tipo")}
                               for h in fichas.historial(app.db, jid)], "estadisticas": stats}


@api.get("/api/publico/juego/{gid}")
def juego(gid: int, app: Orquestador = Depends(ap)):
    g = app.db.uno(JUEGO_SQL + " WHERE j.id=?", gid)
    if not g:
        raise HTTPException(404, "Ese juego no existe")
    estado = json.loads(app.db.uno("SELECT estado_json FROM juegos WHERE id=?", gid)["estado_json"])
    nombres = DEPORTES[g["deporte"]].eventos if g["deporte"] in DEPORTES else {}
    evs = app.db.todos("""SELECT e.tipo, e.periodo, e.mitad, e.lado, e.jugador_id, e.datos_json, j.nombre AS jugador FROM eventos e
        LEFT JOIN jugadores j ON j.id=e.jugador_id WHERE e.juego_id=? AND e.anulado=0 ORDER BY e.id""", gid)
    box = []
    for a in app.db.todos("""SELECT a.lado, a.orden, a.posicion, a.numero, j.id, j.nombre FROM alineaciones a JOIN jugadores j ON j.id=a.jugador_id
            WHERE a.juego_id=? ORDER BY a.lado DESC, a.orden IS NULL, a.orden""", gid):
        box.append({**a, **fichas._suma_eventos([e for e in evs if e["jugador_id"] == a["id"]])})
    return {**g, "marcador": estado, "box": box,
            "jugadas": [{k: e[k] for k in ("tipo", "periodo", "mitad", "lado", "jugador")} | {"nombre": nombres.get(e["tipo"], e["tipo"]),
                         "puntos": json.loads(e["datos_json"]).get("puntos", 0)} for e in evs if e["tipo"] not in ("bola", "strike", "foul")],
            "personal": app.db.todos("SELECT p.nombre, p.rol, jp.funcion FROM juego_personal jp JOIN personal p ON p.id=jp.personal_id WHERE jp.juego_id=?", gid),
            "apuntes": app.db.todos("SELECT titulo, texto FROM apuntes WHERE juego_id=? AND publico=1 ORDER BY id DESC", gid)}


# ───────────── datos (con PIN) ─────────────
IMAGEN = r"[0-9a-f]{24}\.(?:png|jpg|webp)"
CRUD = {
    "ligas": ("nombre", "deporte", "pais", "descripcion", "reglas_json", "logo_url"),
    "temporadas": ("liga_id", "nombre", "inicio", "fin", "activa"),
    "equipos": ("liga_id", "nombre", "abreviatura", "ciudad", "color", "logo_url"),
    "jugadores": ("nombre", "apodo", "posicion", "batea", "lanza", "notas", "foto_url"),
    "personal": ("liga_id", "nombre", "rol", "notas", "activo"),
    "comerciales": ("liga_id", "patrocinador", "texto", "activo"),
}


def _limpiar(tabla: str, d: dict) -> dict:
    if tabla not in CRUD:
        raise HTTPException(404)
    d = {k: (v.strip() if isinstance(v, str) else v) for k, v in d.items() if k in CRUD[tabla]}
    d = {k: (None if v == "" else v) for k, v in d.items()}
    if "deporte" in d and d["deporte"] not in DEPORTES:
        raise ValueError("Deporte no válido")
    if d.get("color") and not re.fullmatch(r"#[0-9a-fA-F]{6}", d["color"]):
        raise ValueError("El color debe ser como #1f4e9e")
    for c in ("logo_url", "foto_url"):
        if d.get(c) and not re.fullmatch(r"/imagenes/" + IMAGEN, d[c]):
            raise ValueError("Suba la imagen desde el panel")
    if d.get("reglas_json"):
        r = json.loads(d["reglas_json"]) if isinstance(d["reglas_json"], str) else d["reglas_json"]
        if not isinstance(r, dict):
            raise ValueError("Las reglas de marcador deben ser un objeto JSON")
        for n in r.get("nocaut", []):
            int(n["desde"]), int(n["diferencia"])
        d["reglas_json"] = json.dumps(r)
    if tabla == "equipos" and d.get("nombre") and not d.get("abreviatura"):
        d["abreviatura"] = re.sub(r"\W", "", d["nombre"])[:3].upper()
    return d


@api.get("/api/datos/{tabla}")
def datos_lista(tabla: str, liga_id: int | None = None, u: dict = Depends(gestor), app: Orquestador = Depends(ap)):
    if tabla not in CRUD:
        raise HTTPException(404)
    if tabla == "jugadores":
        return app.db.todos("""SELECT j.*, h.equipo_id, h.numero, e.nombre AS equipo FROM jugadores j
            LEFT JOIN jugador_equipo_historial h ON h.jugador_id=j.id AND h.fecha_baja IS NULL AND (? IS NULL OR h.liga_id=?)
            LEFT JOIN equipos e ON e.id=h.equipo_id WHERE ? IS NULL OR j.id IN (SELECT jugador_id FROM jugador_equipo_historial WHERE liga_id=?)
            ORDER BY e.nombre, CAST(h.numero AS INTEGER), j.nombre""", liga_id, liga_id, liga_id, liga_id)
    if tabla == "ligas" and u["rol"] != "dueno":
        return [l for l in app.db.todos("SELECT * FROM ligas ORDER BY id DESC") if l["id"] in u["ligas"]]
    filtro = " WHERE liga_id=? OR liga_id IS NULL" if liga_id and "liga_id" in CRUD[tabla] else ""
    return app.db.todos(f"SELECT * FROM {tabla}{filtro} ORDER BY id DESC", *([liga_id] if filtro else []))


@api.post("/api/datos/{tabla}", dependencies=[Depends(gestor)])
def datos_crear(tabla: str, d: dict = Body(), app: Orquestador = Depends(ap)):
    campos = _limpiar(tabla, d)
    with app.db.transaccion():
        nid = app.db.insertar(tabla, **{k: v for k, v in campos.items() if v is not None})
        if tabla == "jugadores" and d.get("equipo_id"):
            _alta(app.db, nid, int(d["equipo_id"]), d.get("numero"), d.get("fecha") or hoy())
    return {"id": nid}


@api.put("/api/datos/{tabla}/{fid}", dependencies=[Depends(gestor)])
def datos_editar(tabla: str, fid: int, d: dict = Body(), app: Orquestador = Depends(ap)):
    app.db.actualizar(tabla, fid, **_limpiar(tabla, d))
    if app.sesion.juego and tabla in ("ligas", "equipos", "jugadores"):
        app.sesion.cargar(app.sesion.juego["id"])
        app.publicar()
    return {"ok": True}


@api.delete("/api/datos/{tabla}/{fid}", dependencies=[Depends(gestor)])
def datos_borrar(tabla: str, fid: int, app: Orquestador = Depends(ap)):
    """Solo se borra lo que nadie usa: con historial o juegos, la base lo impide."""
    if tabla not in CRUD:
        raise HTTPException(404)
    app.db.ejecutar(f"DELETE FROM {tabla} WHERE id=?", fid)
    return {"ok": True}


def _alta(db: Base, jugador_id: int, equipo_id: int, numero, fecha: str, tipo="alta", notas=None) -> int:
    e = db.uno("SELECT liga_id FROM equipos WHERE id=?", equipo_id)
    if not e:
        raise ValueError("Ese equipo no existe")
    t = db.uno("SELECT id FROM temporadas WHERE liga_id=? AND activa=1 ORDER BY id DESC LIMIT 1", e["liga_id"])
    return db.insertar("jugador_equipo_historial", jugador_id=jugador_id, liga_id=e["liga_id"], equipo_id=equipo_id,
                       temporada_id=t["id"] if t else None, numero=str(numero) if numero not in (None, "") else None, fecha_alta=fecha, tipo=tipo, notas=notas)


@api.post("/api/jugadores/{jid}/traspaso", dependencies=[Depends(gestor)])
def traspaso(jid: int, d: dict = Body(), app: Orquestador = Depends(ap)):
    """Cierra la membresía vigente y abre la nueva. Las estadísticas quedan con el equipo donde se lograron."""
    fecha = d.get("fecha") or hoy()
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", fecha):
        raise ValueError("La fecha debe ser AAAA-MM-DD")
    destino = int(d["equipo_id"]) if d.get("equipo_id") else None
    e = app.db.uno("SELECT liga_id FROM equipos WHERE id=?", destino) if destino else None
    lid = e["liga_id"] if e else int(d.get("liga_id") or 0)
    vigente = app.db.uno("SELECT * FROM jugador_equipo_historial WHERE jugador_id=? AND liga_id=? AND fecha_baja IS NULL", jid, lid)
    if vigente and vigente["equipo_id"] == destino:
        raise ValueError("Ya pertenece a ese equipo")
    if not vigente and not destino:
        raise ValueError("Ese jugador no tiene equipo en la liga")
    if vigente and fecha < vigente["fecha_alta"]:
        raise ValueError(f"La fecha no puede ser anterior a su llegada al equipo actual ({vigente['fecha_alta']})")
    with app.db.transaccion():
        if vigente:
            app.db.actualizar("jugador_equipo_historial", vigente["id"], fecha_baja=fecha)
        if destino:
            _alta(app.db, jid, destino, d.get("numero"), fecha, d.get("tipo") or ("traspaso" if vigente else "alta"), d.get("notas"))
    return {"ok": True}


@api.post("/api/equipos/{eid}/importar", dependencies=[Depends(gestor)])
def importar(eid: int, d: dict = Body(), app: Orquestador = Depends(ap)):
    """Una línea por jugador. Acepta «7, Juan Pérez, SS», «7 Juan Pérez», «Juan Pérez» y celdas pegadas de Excel."""
    hechos, errores = 0, []
    e = app.db.uno("SELECT liga_id FROM equipos WHERE id=?", eid)
    if not e:
        raise ValueError("Ese equipo no existe")
    for i, linea in enumerate(str(d.get("texto") or "").splitlines(), 1):
        if not linea.strip():
            continue
        p = [x.strip() for x in re.split(r"[,;\t]", linea)]
        if i == 1 and any(x.lower() in ("nombre", "jugador", "nombre completo") for x in p):
            continue                        # encabezado
        if len(p) == 1:
            m = re.match(r"#?(\d{1,3})[\s.)\-]+(.+)$", p[0])
            p = [m[1], m[2]] if m else ["", p[0]]
        elif not re.fullmatch(r"#?\d{0,3}", p[0]):     # nombre primero
            p = [p[1], p[0], *p[2:]] if re.fullmatch(r"#?\d{0,3}", p[1]) else ["", *p]
        p[0] = p[0].lstrip("#")
        if not re.search(r"[^\W\d_]{2}", p[1]):
            errores.append(f"Línea {i}: falta el nombre")
            continue
        existe = app.db.uno("""SELECT 1 FROM jugadores j JOIN jugador_equipo_historial h ON h.jugador_id=j.id
            WHERE j.nombre=? COLLATE NOCASE AND h.liga_id=? AND h.fecha_baja IS NULL""", p[1], e["liga_id"])
        if existe:
            errores.append(f"Línea {i}: {p[1]} ya está activo en la liga; use traspaso")
            continue
        with app.db.transaccion():
            j = app.db.insertar("jugadores", nombre=p[1], posicion=p[2] if len(p) > 2 else None)
            _alta(app.db, j, eid, p[0], hoy())
        hechos += 1
    return {"importados": hechos, "errores": errores}


@api.put("/api/jugadores/{jid}/estadisticas", dependencies=[Depends(gestor)])
def estadisticas(jid: int, d: dict = Body(), app: Orquestador = Depends(ap)):
    permitidas = ("vb", "h", "hr", "ci", "k", "bb", "robo", "pts")
    datos = {k: int(d["datos"][k]) for k in permitidas if str(d.get("datos", {}).get(k, "")).strip().isdigit()}
    if datos.get("h", 0) > datos.get("vb", 0):
        raise ValueError("No puede tener más hits que turnos")
    t, e = int(d["temporada_id"]), int(d["equipo_id"])
    with app.db.transaccion():
        app.db.ejecutar("DELETE FROM estadisticas_previas WHERE jugador_id=? AND temporada_id=? AND equipo_id=?", jid, t, e)
        app.db.insertar("estadisticas_previas", jugador_id=jid, temporada_id=t, equipo_id=e, datos_json=json.dumps(datos), fuente=d.get("fuente"))
    return {"ok": True}


# ───────────── juegos ─────────────
@api.get("/api/juegos", dependencies=[Depends(gestor)])
def juegos(liga_id: int | None = None, app: Orquestador = Depends(ap)):
    return app.db.todos(JUEGO_SQL + " WHERE ? IS NULL OR j.liga_id=? ORDER BY j.fecha DESC, COALESCE(j.hora,'') DESC, j.id DESC LIMIT 2000", liga_id, liga_id)


@api.post("/api/juegos", dependencies=[Depends(gestor)])
def juego_crear(d: dict = Body(), app: Orquestador = Depends(ap)):
    l = app.db.uno("SELECT * FROM ligas WHERE id=?", int(d["liga_id"]))
    v, lo = int(d["visitante_id"]), int(d["local_id"])
    if not l or app.db.uno("SELECT COUNT(*) AS n FROM equipos WHERE id IN (?,?) AND liga_id=?", v, lo, l["id"])["n"] != 2:
        raise ValueError("Elija dos equipos distintos de la misma liga")
    t = app.db.uno("SELECT id FROM temporadas WHERE liga_id=? AND activa=1 ORDER BY id DESC LIMIT 1", l["id"])
    gid = app.db.insertar("juegos", liga_id=l["id"], temporada_id=t["id"] if t else None, deporte=l["deporte"], visitante_id=v, local_id=lo,
                          fecha=calendario.fecha(d.get("fecha") or hoy()).isoformat(), hora=calendario.hora(d["hora"]) if d.get("hora") else None,
                          estadio=d.get("estadio") or None)
    return {"id": gid, "avisos": _choques(app.db, gid)}


def _choques(db: Base, gid: int) -> list[str]:
    g = db.uno(JUEGO_SQL + " WHERE j.id=?", gid)
    return calendario.choques(g, db.todos(JUEGO_SQL + " WHERE j.fecha=?", g["fecha"]))


@api.put("/api/juegos/{gid}", dependencies=[Depends(gestor)])
def juego_mover(gid: int, d: dict = Body(), app: Orquestador = Depends(ap)):
    """Cambia fecha, hora o cancha, o lo suspende. Lo ya jugado no se mueve."""
    g = app.db.uno("SELECT estado FROM juegos WHERE id=?", gid)
    if not g:
        raise HTTPException(404, "Ese juego no existe")
    if g["estado"] not in ("programado", "suspendido"):
        raise ValueError("Ese juego ya empezó o terminó; no se puede mover")
    c = {}
    if "fecha" in d:
        c["fecha"] = calendario.fecha(d["fecha"]).isoformat()
    if "hora" in d:
        c["hora"] = calendario.hora(d["hora"]) if d["hora"] else None
    if "estadio" in d:
        c["estadio"] = (d["estadio"] or "").strip() or None
    if "estado" in d:
        if d["estado"] not in ("programado", "suspendido"):
            raise ValueError("Estado no válido")
        c["estado"] = d["estado"]
    app.db.actualizar("juegos", gid, **c)
    if app.sesion.juego and app.sesion.juego["id"] == gid:
        app.cargar_juego(gid)
    return {"ok": True, "avisos": _choques(app.db, gid)}


@api.put("/api/juegos/{gid}/resultado", dependencies=[Depends(gestor)])
def juego_resultado(gid: int, d: dict = Body(), app: Orquestador = Depends(ap)):
    """Resultado puesto a mano, para juegos que no se transmitieron."""
    g = app.db.uno("SELECT deporte, estado FROM juegos WHERE id=?", gid)
    if not g:
        raise HTTPException(404, "Ese juego no existe")
    if app.db.uno("SELECT 1 FROM eventos WHERE juego_id=? AND anulado=0", gid) or g["estado"] == "en_vivo":
        raise ValueError("Ese juego tiene jugadas anotadas; su marcador se corrige desde la transmisión")
    if d.get("quitar"):
        app.db.actualizar("juegos", gid, estado="programado", estado_json="{}", puntos_v=0, puntos_l=0, resumen=None)
        return {"ok": True}
    v, l = int(d["v"]), int(d["l"])
    if not (0 <= v <= 300 and 0 <= l <= 300):
        raise ValueError("Marcador fuera de rango")
    estado = crear(g["deporte"]).inicial() | {"puntos": {"v": v, "l": l}}
    estado.pop("linea", None)
    app.db.actualizar("juegos", gid, estado="final", estado_json=json.dumps(estado), puntos_v=v, puntos_l=l, resumen=(d.get("resumen") or "").strip() or None)
    return {"ok": True}


SIN_JUGAR = "estado='programado' AND NOT EXISTS (SELECT 1 FROM eventos e WHERE e.juego_id=juegos.id)"


@api.delete("/api/juegos/{gid}", dependencies=[Depends(gestor)])
def juego_borrar(gid: int, app: Orquestador = Depends(ap)):
    if app.sesion.juego and app.sesion.juego["id"] == gid:
        raise ValueError("Ese juego está en pantalla; ponga otro primero")
    if not app.db.uno(f"SELECT 1 FROM juegos WHERE id=? AND {SIN_JUGAR}", gid):
        raise ValueError("Solo se borran juegos programados que no han empezado")
    app.db.ejecutar("DELETE FROM juegos WHERE id=?", gid)
    return {"ok": True}


# ───────────── calendario ─────────────
def _ocupados(db: Base, sin: str = "0") -> list[dict]:
    """Juegos con fecha en firme de TODAS las ligas: comparten canchas."""
    return db.todos(f"SELECT id, fecha, hora, estadio, visitante_id, local_id FROM juegos WHERE estado<>'suspendido' AND NOT ({sin})")


@api.post("/api/ligas/{lid}/calendario/proponer", dependencies=[Depends(gestor)])
def calendario_proponer(lid: int, d: dict = Body(), app: Orquestador = Depends(ap)):
    """Arma una propuesta. No guarda nada."""
    propios = {e["id"] for e in app.db.todos("SELECT id FROM equipos WHERE liga_id=?", lid)}
    equipos = [int(e) for e in d.get("equipos") or sorted(propios)]
    if not set(equipos) <= propios:
        raise ValueError("Hay equipos de otra liga")
    sin = f"liga_id={int(lid)} AND {SIN_JUGAR}" if d.get("reemplazar") else "0"
    return calendario.generar(equipos, d.get("config") or {}, _ocupados(app.db, sin), d.get("semilla"))


@api.post("/api/ligas/{lid}/calendario", dependencies=[Depends(gestor)])
def calendario_guardar(lid: int, d: dict = Body(), app: Orquestador = Depends(ap)):
    l = app.db.uno("SELECT * FROM ligas WHERE id=?", lid)
    if not l:
        raise HTTPException(404, "Esa liga no existe")
    propios = {e["id"] for e in app.db.todos("SELECT id FROM equipos WHERE liga_id=?", lid)}
    t = app.db.uno("SELECT id FROM temporadas WHERE liga_id=? AND activa=1 ORDER BY id DESC LIMIT 1", lid)
    en_pantalla = app.sesion.juego["id"] if app.sesion.juego else 0
    with app.db.transaccion():
        if d.get("reemplazar"):
            app.db.ejecutar(f"DELETE FROM juegos WHERE liga_id=? AND id<>? AND {SIN_JUGAR}", lid, en_pantalla)
        for j in d.get("juegos") or []:
            v, lo = int(j["visitante_id"]), int(j["local_id"])
            if v == lo or not {v, lo} <= propios:
                raise ValueError("Hay un juego con equipos que no son de esta liga")
            app.db.insertar("juegos", liga_id=lid, temporada_id=t["id"] if t else None, deporte=l["deporte"], visitante_id=v, local_id=lo,
                            fecha=calendario.fecha(j["fecha"]).isoformat(), hora=calendario.hora(j["hora"]), estadio=j.get("estadio") or None,
                            jornada=int(j["jornada"]) if j.get("jornada") else None)
        app.db.actualizar("ligas", lid, calendario_json=json.dumps(calendario.validar(d["config"])))
    return {"guardados": len(d.get("juegos") or [])}


@api.get("/api/juegos/{gid}/fechas-libres", dependencies=[Depends(gestor)])
def fechas_libres(gid: int, app: Orquestador = Depends(ap)):
    g = app.db.uno("SELECT j.*, l.calendario_json FROM juegos j JOIN ligas l ON l.id=j.liga_id WHERE j.id=?", gid)
    if not g:
        raise HTTPException(404, "Ese juego no existe")
    c = json.loads(g["calendario_json"])
    return calendario.proximas(g, c, _ocupados(app.db, f"id={int(gid)}"), date.today() + timedelta(1)) if c else []


# ───────────── imágenes ─────────────
@api.post("/api/imagenes", dependencies=[Depends(con_sesion)])
async def imagen_subir(archivo: UploadFile = File()):
    return {"url": "/imagenes/" + guardar_imagen(await archivo.read(1_500_001))}


def guardar_imagen(datos: bytes) -> str:
    """El nombre sale del contenido: la misma imagen no se guarda dos veces y nadie elige la ruta."""
    ext = "png" if datos.startswith(b"\x89PNG") else "jpg" if datos.startswith(b"\xff\xd8\xff") else \
        "webp" if datos[:4] == b"RIFF" and datos[8:12] == b"WEBP" else None
    if not ext or len(datos) > 1_500_000:
        raise ValueError("Use una imagen PNG, JPG o WEBP de hasta 1.5 MB")
    carpeta = config.DATOS / "imagenes"
    carpeta.mkdir(parents=True, exist_ok=True)
    nombre = f"{hashlib.sha256(datos).hexdigest()[:24]}.{ext}"
    if not (carpeta / nombre).exists():
        (carpeta / nombre).write_bytes(datos)
    return nombre


@api.get("/imagenes/{nombre}")
def imagen(nombre: str):
    f = config.DATOS / "imagenes" / nombre
    if not re.fullmatch(IMAGEN, nombre) or not f.exists():
        raise HTTPException(404)
    return FileResponse(f)


@api.get("/api/juegos/{gid}/preparar", dependencies=[Depends(gestor)])
def juego_preparar(gid: int, app: Orquestador = Depends(ap)):
    g = app.db.uno(JUEGO_SQL + " WHERE j.id=?", gid)
    if not g:
        raise HTTPException(404)
    return {**g, "roster": {"v": app.db.todos(ROSTER_SQL, g["visitante_id"]), "l": app.db.todos(ROSTER_SQL, g["local_id"])},
            "alineacion": app.db.todos("SELECT * FROM alineaciones WHERE juego_id=?", gid),
            "personal": app.db.todos("SELECT personal_id, funcion FROM juego_personal WHERE juego_id=?", gid),
            "disponibles": app.db.todos("SELECT id, nombre, rol FROM personal WHERE activo=1 AND (liga_id=? OR liga_id IS NULL) ORDER BY nombre", g["liga_id"])}


@api.put("/api/juegos/{gid}/preparar", dependencies=[Depends(gestor)])
def juego_guardar(gid: int, d: dict = Body(), app: Orquestador = Depends(ap)):
    g = app.db.uno("SELECT * FROM juegos WHERE id=?", gid)
    if not g:
        raise HTTPException(404)
    if not LOCAL and g["estado"] != "programado":
        raise ValueError("Ese juego ya empezó o terminó; la alineación se cambia desde la PC de transmisión")
    de_la_liga = {f["jugador_id"] for f in app.db.todos("SELECT jugador_id FROM jugador_equipo_historial WHERE liga_id=?", g["liga_id"])}
    if not {int(a["jugador_id"]) for a in d.get("alineacion", [])} <= de_la_liga:
        raise ValueError("Hay un jugador que no es de esta liga")
    vistos = set()
    for a in d.get("alineacion", []):
        if a.get("orden"):
            if (a["lado"], a["orden"]) in vistos:
                raise ValueError(f"El turno {a['orden']} está repetido")
            vistos.add((a["lado"], a["orden"]))
    with app.db.transaccion():
        app.db.ejecutar("DELETE FROM alineaciones WHERE juego_id=?", gid)
        for a in d.get("alineacion", []):
            app.db.insertar("alineaciones", juego_id=gid, lado=a["lado"], jugador_id=int(a["jugador_id"]), orden=a.get("orden") or None,
                            posicion=a.get("posicion"), numero=a.get("numero"))
        app.db.ejecutar("DELETE FROM juego_personal WHERE juego_id=?", gid)
        for p in d.get("personal", []):
            app.db.insertar("juego_personal", juego_id=gid, personal_id=int(p["personal_id"]), funcion=p["funcion"])
    if not LOCAL:                       # en internet no hay "juego en pantalla": se trabaja sobre una sesión aparte
        sesion = Sesion(app.db)
        sesion.cargar(gid)
    else:
        sesion = app.sesion
        if sesion.juego and sesion.juego["id"] == gid:
            sesion.recargar_alineacion()
        else:
            app.cargar_juego(gid)
        enlace.marcar(app.db, gid)
    for lado, jid in (d.get("lanzadores") or {}).items():
        if jid and sesion.deporte.usa_orden and lado in ("v", "l"):
            sesion.fijar({"lanzador": int(jid)}, "panel", "lanzador abridor")
    app.publicar()
    return {"ok": True}


@api.post("/api/juegos/{gid}/cargar", dependencies=[Depends(control)])
async def juego_cargar(gid: int, app: Orquestador = Depends(ap)):
    app.cargar_juego(gid)
    return {"ok": True}


@api.post("/api/juegos/{gid}/reabrir", dependencies=[Depends(control)])
async def juego_reabrir(gid: int, app: Orquestador = Depends(ap)):
    app.cargar_juego(gid)
    app.sesion.cambiar_estado("en_vivo")
    app.publicar()
    return {"ok": True}


# ───────────── reglamentos ─────────────
@api.get("/api/reglamentos", dependencies=[Depends(gestor)])
def reglamentos(liga_id: int, app: Orquestador = Depends(ap)):
    return app.db.todos("SELECT * FROM reglamentos WHERE liga_id=? ORDER BY id DESC", liga_id)


@api.post("/api/reglamentos", dependencies=[Depends(gestor)])
async def reglamento_subir(liga_id: int = Form(), nombre: str = Form(""), archivo: UploadFile = File(), app: Orquestador = Depends(ap)):
    datos = await archivo.read(25 * 2**20 + 1)
    if len(datos) > 25 * 2**20:
        raise ValueError("El archivo pasa de 25 MB")
    nom = Path(archivo.filename or "reglamento.txt").name
    try:
        return await asyncio.to_thread(reglas.cargar, app.db, liga_id, nombre.strip() or Path(nom).stem, nom, datos)
    except (ValueError, sqlite3.Error):
        raise
    except Exception as e:
        raise ValueError(f"No se pudo leer el documento: {type(e).__name__}") from e


@api.delete("/api/reglamentos/{rid}", dependencies=[Depends(gestor)])
def reglamento_borrar(rid: int, app: Orquestador = Depends(ap)):
    app.db.ejecutar("DELETE FROM reglamentos WHERE id=?", rid)
    return {"ok": True}


# ───────────── control en vivo ─────────────
@api.get("/api/control", dependencies=[Depends(control)])
def control_todo(app: Orquestador = Depends(ap)):
    return {"juego": app.sesion.publico(), "direccion": app.ver_direccion(), "cola": app.turnos.ver(), "obs": app.ver_obs(),
            "ajustes": app.db.ajustes(), "ayuda": AYUDA, "rechazos": app.narrador.rechazos,
            "entorno": {"ia": bool(config.LLM_URL), "modelo": config.LLM_MODELO, "voz": f"{config.TTS_PROVEEDOR} · {config.TTS_VOZ}",
                        "transcripcion": app.oido.instalado, "enlace": app.enlace and app.enlace.ver()}}


@api.post("/api/comando", dependencies=[Depends(control)])
async def comando(texto: str = Body(embed=True), app: Orquestador = Depends(ap)):
    return {"respuesta": await app.comandos.ejecutar(texto[:1000])}


@api.post("/api/evento", dependencies=[Depends(control)])
async def evento(d: dict = Body(), app: Orquestador = Depends(ap)):
    r, ev = app.anotar(d["tipo"], jugador_id=d.get("jugador_id"), lado=d.get("lado"), datos=d.get("datos"))
    return {"id": ev["id"], "tipo": r.tipo}


@api.post("/api/marcador", dependencies=[Depends(control)])
async def marcador(d: dict = Body(), app: Orquestador = Depends(ap)):
    hecho = app.sesion.fijar(d, "panel")
    app.publicar()
    return {"cambios": hecho}


@api.post("/api/humano", dependencies=[Depends(control)])
async def humano(texto: str = Body(embed=True), app: Orquestador = Depends(ap)):
    """Simula una frase del co-narrador (para ensayar sin micrófono)."""
    app.sesion.exigir()
    await app.oir_humano(texto)
    return {"ok": True}


@api.delete("/api/cola/{iid}", dependencies=[Depends(control)])
async def cola_quitar(iid: int, app: Orquestador = Depends(ap)):
    return {"ok": app.turnos.quitar(iid)}


@api.delete("/api/directrices/{did}", dependencies=[Depends(control)])
async def directriz_quitar(did: int, app: Orquestador = Depends(ap)):
    app.db.actualizar("directrices", did, estado="cancelada")
    app.publicar()
    return {"ok": True}


@api.put("/api/apuntes/{aid}", dependencies=[Depends(control)])
async def apunte_estado(aid: int, estado: str = Body(embed=True), app: Orquestador = Depends(ap)):
    if estado not in ("listo", "al_aire", "archivado"):
        raise ValueError("Estado no válido")
    with app.db.transaccion():
        if estado == "al_aire":
            app.db.ejecutar("UPDATE apuntes SET estado='listo' WHERE estado='al_aire'")
            app.db.ejecutar("UPDATE apuntes SET publico=1, juego_id=COALESCE(juego_id, ?) WHERE id=?", app.sesion.exigir()["id"], aid)
        app.db.actualizar("apuntes", aid, estado=estado)
    app.sesion.tocar()
    app.publicar()
    return {"ok": True}


@api.put("/api/ajustes", dependencies=[Depends(control)])
def ajustes(d: dict = Body(), app: Orquestador = Depends(ap)):
    for k, v in d.items():
        if k not in config.AJUSTES:
            raise ValueError(f"Ajuste desconocido: {k}")
        app.db.fijar_ajuste(k, v)
    return app.db.ajustes()


# ───────────── audio ─────────────
@api.get("/api/audio", dependencies=[Depends(control)])
async def audio_ver(app: Orquestador = Depends(ap)):
    from .audio import dispositivos, motor
    ds = await asyncio.to_thread(dispositivos.listar)
    return {"dispositivos": ds, "perfiles": app.db.todos("SELECT * FROM perfiles_audio ORDER BY nombre"), "estado": app.motor.ver(),
            "sugerido": await asyncio.to_thread(dispositivos.sugerir), "ajustes": motor.AJUSTES}


@api.put("/api/audio", dependencies=[Depends(control)])
async def audio_guardar(d: dict = Body(), app: Orquestador = Depends(ap)):
    campos = {k: d.get(k) or None for k in ("aire_salida", "intercom_salida", "director_entrada", "humano_entrada", "retorno_invitado_salida")}
    nombre = (d.get("nombre") or "Principal").strip()
    from .audio.motor import AJUSTES
    aj = {k: (bool(v) if k == "eco" else float(v)) for k, v in (d.get("ajustes") or {}).items() if k in AJUSTES}
    with app.db.transaccion():
        app.db.ejecutar("UPDATE perfiles_audio SET activo=0")
        f = app.db.uno("SELECT id FROM perfiles_audio WHERE nombre=?", nombre)
        if f:
            app.db.actualizar("perfiles_audio", f["id"], **campos, ajustes_json=json.dumps(aj), activo=1)
        else:
            app.db.insertar("perfiles_audio", nombre=nombre, **campos, ajustes_json=json.dumps(aj), activo=1)
    errores = await asyncio.to_thread(app.motor.arrancar, app.perfil_audio())
    return {"activo": app.motor.activo, "errores": errores}


@api.post("/api/audio/probar", dependencies=[Depends(control)])
async def audio_probar(bus: str = Body(), voz: bool = Body(False), app: Orquestador = Depends(ap)):
    if bus not in ("aire", "intercom"):
        raise ValueError("Bus desconocido")
    from .audio.motor import tono
    if not app.motor.activo:
        raise ValueError("Primero guarde y active el perfil de audio")
    if voz:
        frase = "Prueba de aire. Si me escucha en OBS, este bus está listo." if bus == "aire" else "Prueba de intercom. Esto solo debe oírse en sus audífonos."
        app.motor.reproducir(bus, await app.voz.sintetizar(frase))
    else:
        app.motor.reproducir(bus, tono(1.0, 440 if bus == "aire" else 880))
    return {"ok": True}


@api.get("/api/voz", dependencies=[Depends(control)])
async def voz_ver():
    from .audio.tts import voces_disponibles
    try:
        voces = await voces_disponibles()
    except Exception as e:
        raise HTTPException(503, "No pude traer la lista de voces. Revise el internet") from e
    return {"voces": voces, "actual": config.TTS_VOZ, "anuncios": config.VOZ_ANUNCIOS, "ritmo": config.VOZ_RITMO, "tono": config.VOZ_TONO}


def _voz_ok(voz: str) -> str:
    if not re.fullmatch(r"[a-zA-Z]{2,3}(-[A-Za-z0-9]+){1,3}Neural", voz):
        raise ValueError("Voz no válida")
    return voz


@api.put("/api/voz", dependencies=[Depends(control)])
def voz_guardar(voz: str = Body(), ritmo: int = Body(), tono: int = Body(), anuncios: str = Body("igual")):
    from .asistente import guardar_env
    if not (-20 <= ritmo <= 30 and -20 <= tono <= 20):
        raise ValueError("Ritmo o tono fuera de rango")
    _voz_ok(voz)
    if anuncios != "igual":
        _voz_ok(anuncios)
    config.TTS_PROVEEDOR, config.TTS_VOZ, config.VOZ_ANUNCIOS = "edge", voz, anuncios
    guardar_env({"TTS_PROVEEDOR": "edge", "TTS_VOZ": voz, "VOZ_ANUNCIOS": anuncios, "VOZ_RITMO": str(ritmo), "VOZ_TONO": str(tono)})
    config.VOZ_RITMO, config.VOZ_TONO = ritmo, tono
    return {"ok": True}


@api.get("/api/voz/muestra", dependencies=[Depends(control)])
async def voz_muestra(voz: str, anuncio: bool = False, app: Orquestador = Depends(ap)):
    """Se oye en el panel, no sale al aire."""
    import io
    import soundfile
    from .audio.tts import MUESTRA, MUESTRA_ANUNCIO
    try:
        x = await app.voz.sintetizar(*((MUESTRA_ANUNCIO, "normal") if anuncio else (MUESTRA, "euforia")), _voz_ok(voz))
    except RuntimeError as e:
        raise HTTPException(503, "Esa voz no respondió. Pruebe otra o revise el internet") from e
    b = io.BytesIO()
    soundfile.write(b, x, 48000, format="WAV", subtype="PCM_16")
    return Response(b.getvalue(), media_type="audio/wav", headers={"Cache-Control": "no-store"})


# ───────────── ojo virtual y OBS ─────────────
@api.get("/api/ojo", dependencies=[Depends(control)])
async def ojo_ver(app: Orquestador = Depends(ap)):
    from .vision import captura
    obs_mon = []
    if app.obs.conectado:
        try:
            obs_mon = await app.obs.monitores()
        except RuntimeError:
            pass
    p = app.db.uno("SELECT * FROM perfiles_multiview WHERE activo=1")
    return {"perfil": p, "zonas": app.db.todos("SELECT nombre, campo, x, y, w, h FROM zonas_multiview WHERE perfil_id=?", p["id"]) if p else [],
            "modos": captura.MODOS, "monitores": await asyncio.to_thread(captura.monitores), "monitores_obs": obs_mon, "obs": app.ver_obs(), "estado": app.vigia.ver()}


@api.put("/api/ojo", dependencies=[Depends(control)])
async def ojo_guardar(d: dict = Body(), app: Orquestador = Depends(ap)):
    from .vision.captura import MODOS
    if d["modo"] not in MODOS:
        raise ValueError("Modo desconocido")
    with app.db.transaccion():
        app.db.ejecutar("UPDATE perfiles_multiview SET activo=0")
        nombre = (d.get("nombre") or "Principal").strip()
        f = app.db.uno("SELECT id FROM perfiles_multiview WHERE nombre=?", nombre)
        if f:
            pid = f["id"]
            app.db.actualizar("perfiles_multiview", pid, modo=d["modo"], origen=str(d.get("origen") or ""), activo=1)
            app.db.ejecutar("DELETE FROM zonas_multiview WHERE perfil_id=?", pid)
        else:
            pid = app.db.insertar("perfiles_multiview", nombre=nombre, modo=d["modo"], origen=str(d.get("origen") or ""), activo=1)
        for z in d.get("zonas", []):
            app.db.insertar("zonas_multiview", perfil_id=pid, nombre=z["nombre"], campo=z.get("campo") or None,
                            **{k: round(min(1, max(0, float(z[k]))), 5) for k in "xywh"})
    app.cargar_perfil_vision()
    return {"ok": True}


@api.get("/api/ojo/cuadro.jpg", dependencies=[Depends(control)])
async def ojo_cuadro(app: Orquestador = Depends(ap)):
    from .vision.captura import a_jpg
    if app.vigia.cuadro is None:
        raise HTTPException(404, app.vigia.error or "Sin imagen todavía")
    return Response(await asyncio.to_thread(a_jpg, app.vigia.cuadro, 70), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@api.post("/api/obs/proyector", dependencies=[Depends(control)])
async def obs_proyector(escena: str = Body(), monitor: int | None = Body(None), app: Orquestador = Depends(ap)):
    await app.obs.abrir_proyector(escena, monitor)
    return {"ok": True}


@api.post("/api/obs/graficos", dependencies=[Depends(control)])
async def obs_graficos(escena: str = Body(embed=True), app: Orquestador = Depends(ap)):
    return {"hechos": await app.obs.crear_graficos(escena, f"http://127.0.0.1:{config.PUERTO}")}


@api.post("/api/obs/voz", dependencies=[Depends(control)])
async def obs_voz(app: Orquestador = Depends(ap)):
    return await app.obs.poner_voz(f"http://127.0.0.1:{config.PUERTO}")


@api.put("/api/obs/clave", dependencies=[Depends(control)])
def obs_clave(clave: str = Body(embed=True)):
    """Contraseña del servidor WebSocket de OBS; el cliente la usa en su próximo intento."""
    from .asistente import guardar_env
    if "\n" in clave or len(clave) > 200:
        raise ValueError("Contraseña no válida")
    config.OBS_CLAVE = clave.strip()
    guardar_env({"OBS_CLAVE": config.OBS_CLAVE})
    return {"ok": True}


@api.put("/api/obs/escenas", dependencies=[Depends(control)])
async def obs_escenas(d: dict = Body(), app: Orquestador = Depends(ap)):
    for nombre, papel in d.items():
        if papel not in ("juego", "comercial", "grafico", "pausa"):
            raise ValueError("Papel de escena no válido")
        app.db.ejecutar("INSERT INTO escenas_obs VALUES (?,?) ON CONFLICT(nombre) DO UPDATE SET papel=excluded.papel", nombre, papel)
    app._cambio_escena(app.obs.escena)
    return app.ver_obs()


# ───────────── enlace con la PC (solo en internet, con la clave de enlace) ─────────────
def _enlace(request: Request) -> None:
    if not con_clave(request):
        raise HTTPException(404)


async def _cuerpo(request: Request) -> dict:
    return json.loads(gzip.decompress(await request.body()))


@api.get("/api/enlace/estado", dependencies=[Depends(_enlace)])
def enlace_estado(app: Orquestador = Depends(ap)):
    return {"ligas": app.db.uno("SELECT COUNT(*) AS n FROM ligas")["n"], "version": __version__}


@api.post("/api/enlace/vivo", dependencies=[Depends(_enlace)])
async def enlace_vivo(request: Request, juego: dict | None = Body(embed=True), app: Orquestador = Depends(ap)):
    if juego != getattr(request.app.state, "vivo", None):
        request.app.state.vivo = juego
        app.hub.enviar("juego", juego, publico=True)
    return {"ok": True}


_catalogo = enlace.Catalogo()


@api.get("/api/enlace/catalogo", dependencies=[Depends(_enlace)])
def enlace_catalogo(request: Request, completo: bool = False, app: Orquestador = Depends(ap)):
    if completo:
        return JSONResponse(enlace.exportar(app.db, True))
    cuerpo, huella = _catalogo.leer(app.db)
    if request.headers.get("if-none-match") == huella:
        return Response(status_code=304)
    return Response(cuerpo, media_type="application/json", headers={"ETag": huella})


@api.post("/api/enlace/juego", dependencies=[Depends(_enlace)])
async def enlace_juego(request: Request, app: Orquestador = Depends(ap)):
    return {"id": await asyncio.to_thread(enlace.aplicar_juego, app.db, await _cuerpo(request))}


@api.post("/api/enlace/sembrar", dependencies=[Depends(_enlace)])
async def enlace_sembrar(request: Request, app: Orquestador = Depends(ap)):
    await asyncio.to_thread(enlace.cargar_todo, app.db, await _cuerpo(request))
    return {"ok": True}


@api.get("/api/enlace/imagenes", dependencies=[Depends(_enlace)])
def enlace_imagenes():
    return [f.name for f in (config.DATOS / "imagenes").glob("*")]


@api.post("/api/enlace/imagen", dependencies=[Depends(_enlace)])
async def enlace_imagen(archivo: UploadFile = File()):
    return {"nombre": guardar_imagen(await archivo.read(1_500_001))}


# ───────────── WebSockets ─────────────
def _mismo_origen(ws: WebSocket) -> bool:
    o = ws.headers.get("origin")
    return not o or urlparse(o).netloc == ws.headers.get("host")


@api.websocket("/ws/publico")
async def ws_publico(ws: WebSocket):
    app: Orquestador = ws.app.state.app
    await ws.accept()
    app.hub.publico.add(ws)
    try:
        dato = getattr(ws.app.state, "vivo", None) or app.sesion.publico()
        await ws.send_text(json.dumps({"t": "juego", "d": dato}, ensure_ascii=False))
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        app.hub.publico.discard(ws)


@api.websocket("/ws/voz")
async def ws_voz(ws: WebSocket):
    """Voz de AIRE hacia la fuente de navegador de OBS. Solo desde esta misma PC."""
    app: Orquestador = ws.app.state.app
    if not LOCAL or not _mismo_origen(ws) or not ws.client or ws.client.host not in ("127.0.0.1", "::1", "testclient"):
        await ws.close(4403)
        return
    await ws.accept()
    lazo, cola, flujo = asyncio.get_running_loop(), asyncio.Queue(25), None

    def poner(datos: bytes) -> None:
        if cola.full():                 # si OBS se atrasa se bota lo viejo: la voz no puede llegar tarde
            cola.get_nowait()
        cola.put_nowait(datos)

    def enviar(datos: bytes) -> None:
        with contextlib.suppress(RuntimeError):
            lazo.call_soon_threadsafe(poner, datos)

    async def hablar() -> None:
        nonlocal flujo
        while True:
            actual = app.motor.directo      # cambia si se vuelve a guardar el perfil de audio
            if actual is not flujo:
                if flujo:
                    flujo.oyentes.discard(enviar)
                flujo = actual
                if flujo:
                    flujo.oyentes.add(enviar)
            with contextlib.suppress(asyncio.TimeoutError):
                await ws.send_bytes(await asyncio.wait_for(cola.get(), 1))

    tarea = asyncio.create_task(hablar())
    try:
        while True:
            await ws.receive_text()
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        tarea.cancel()
        await asyncio.gather(tarea, return_exceptions=True)
        if flujo:
            flujo.oyentes.discard(enviar)


@api.websocket("/ws/control")
async def ws_control(ws: WebSocket):
    app: Orquestador = ws.app.state.app
    if not LOCAL or not valido(ws.cookies.get(COOKIE)) or not _mismo_origen(ws):
        await ws.close(4401)
        return
    await ws.accept()
    app.hub.control.add(ws)
    mio = False         # ¿esta pantalla tiene el PTT abierto?
    try:
        while True:
            m = json.loads(await ws.receive_text())
            if m.get("t") == "ptt":
                if m.get("abre"):
                    app.motor.ptt_abrir(m.get("destino", "director"))
                    mio = True
                elif mio:
                    app.motor.ptt_cerrar()
                    mio = False
    except (WebSocketDisconnect, ValueError):
        pass
    finally:
        if mio:                 # se cayó la pantalla con el micrófono abierto: cerrarlo
            app.motor.ptt_cerrar()
        app.hub.control.discard(ws)


# ───────────── páginas ─────────────
@api.get("/")
def pagina():
    return FileResponse(WEB / "publico" / "index.html")


@api.get("/control")
def pagina_control():
    return FileResponse(WEB / "control" / "index.html")


@api.get("/overlay/{cual}")
def pagina_overlay(cual: str):
    if cual not in ("marcador", "apuntes", "voz"):
        raise HTTPException(404)
    return FileResponse(WEB / "overlay" / f"{cual}.html")


@api.get("/salud")
def salud():
    return {"ok": True, "rol": config.ROL, "version": __version__}


api.mount("/web", StaticFiles(directory=WEB), name="web")

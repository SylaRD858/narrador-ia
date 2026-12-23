"""Usuarios del panel en internet y qué ligas puede tocar cada uno."""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets

from .db import Base

DUENO = {"id": 0, "usuario": "", "nombre": "Dueño", "rol": "dueno", "ligas": set()}


def cifrar(clave: str) -> str:
    sal = secrets.token_bytes(16)
    h = hashlib.scrypt(clave.encode(), salt=sal, n=2**14, r=8, p=1)
    return base64.b64encode(sal).decode() + "$" + base64.b64encode(h).decode()


def coincide(clave: str, guardada: str) -> bool:
    sal, h = (base64.b64decode(x) for x in guardada.split("$"))
    return hmac.compare_digest(hashlib.scrypt(clave.encode(), salt=sal, n=2**14, r=8, p=1), h)


_FALSA = cifrar(secrets.token_hex(8))


def entrar(db: Base, usuario: str, clave: str) -> dict | None:
    u = db.uno("SELECT * FROM usuarios WHERE usuario=? AND activo=1", usuario.strip())
    # Se calcula siempre, exista o no el usuario, para no delatar cuáles existen por el tiempo de respuesta.
    return u if coincide(clave[:200], u["clave_hash"] if u else _FALSA) and u else None


def crear_dispositivo(db: Base, usuario_id: int, nombre: str) -> str:
    """Da una llave propia a la PC. Si esa PC ya tenía una, la reemplaza."""
    llave = secrets.token_urlsafe(32)
    nombre = re.sub(r"[^\w .-]", "", nombre)[:60] or "PC"
    with db.transaccion():
        db.ejecutar("DELETE FROM dispositivos WHERE usuario_id=? AND nombre=?", usuario_id, nombre)
        db.insertar("dispositivos", usuario_id=usuario_id, nombre=nombre, llave_hash=hashlib.sha256(llave.encode()).hexdigest())
    return llave


def llave_valida(db: Base, llave: str) -> bool:
    return bool(db.uno("""SELECT 1 FROM dispositivos d JOIN usuarios u ON u.id=d.usuario_id
        WHERE d.llave_hash=? AND u.activo=1 AND u.rol='dueno'""", hashlib.sha256(llave.encode()).hexdigest()))


def validar_clave(clave: str) -> str:
    if len(clave) < 8:
        raise ValueError("La contraseña debe tener al menos 8 caracteres")
    return clave[:200]


def guardar(db: Base, d: dict, uid: int | None = None) -> int:
    campos = {}
    if "usuario" in d or uid is None:
        campos["usuario"] = str(d.get("usuario") or "").strip().lower()
        if not re.fullmatch(r"[a-z0-9._@-]{3,60}", campos["usuario"]):
            raise ValueError("El usuario lleva de 3 a 60 letras o números, sin espacios ni tildes. Puede ser un correo")
    if "nombre" in d or uid is None:
        campos["nombre"] = str(d.get("nombre") or "").strip() or campos.get("usuario", "")
    if "rol" in d or uid is None:
        if d.get("rol") not in ("dueno", "liga"):
            raise ValueError("Elija el tipo de cuenta")
        campos["rol"] = d["rol"]
    if "activo" in d:
        campos["activo"] = int(bool(d["activo"]))
    if d.get("clave") or uid is None:
        campos["clave_hash"] = cifrar(validar_clave(str(d.get("clave") or "")))
    with db.transaccion():
        if uid is None:
            uid = db.insertar("usuarios", **campos)
        else:
            db.actualizar("usuarios", uid, **campos)
            if "clave_hash" in campos or "activo" in campos:
                db.ejecutar("UPDATE usuarios SET sello=sello+1 WHERE id=?", uid)
        if "ligas" in d:
            db.ejecutar("DELETE FROM usuario_ligas WHERE usuario_id=?", uid)
            for lid in {int(x) for x in d["ligas"] or []}:
                db.insertar("usuario_ligas", usuario_id=uid, liga_id=lid)
        if not db.uno("SELECT 1 FROM usuarios WHERE rol='dueno' AND activo=1"):
            raise ValueError("Debe quedar al menos un dueño activo")
    return uid


def ligas_tocadas(db: Base, metodo: str, params: dict, consulta: dict, cuerpo: dict, propias: set[int]) -> set[int]:
    """Todas las ligas que toca una petición. Vacío = no se pudo determinar, y quien llama debe negar."""
    ligas: set[int] = set()

    def de(tabla: str, fid) -> None:
        f = db.uno(f"SELECT liga_id FROM {tabla} WHERE id=?", int(fid))
        ligas.add(f["liga_id"] if f and f["liga_id"] else -1)       # -1 nunca está permitida

    def de_jugador(jid) -> None:
        suyas = {f["liga_id"] for f in db.todos("SELECT DISTINCT liga_id FROM jugador_equipo_historial WHERE jugador_id=?", int(jid))}
        ligas.update((suyas & propias) or {-1})     # un jugador puede estar en varias ligas: basta con una propia

    if "lid" in params:
        ligas.add(int(params["lid"]))
    if consulta.get("liga_id"):
        ligas.add(int(consulta["liga_id"]))
    if cuerpo.get("liga_id"):
        ligas.add(int(cuerpo["liga_id"]))
    if cuerpo.get("equipo_id"):
        de("equipos", cuerpo["equipo_id"])
    if cuerpo.get("temporada_id"):
        de("temporadas", cuerpo["temporada_id"])
    if "fid" in params:
        t = params["tabla"]
        if t == "ligas":
            ligas.add(-1 if metodo == "DELETE" else int(params["fid"]))
        elif t == "jugadores":
            de_jugador(params["fid"])
        elif t in ("temporadas", "equipos", "personal", "comerciales"):
            de(t, params["fid"])
        else:
            ligas.add(-1)
    if "jid" in params:
        de_jugador(params["jid"])
    for p, tabla in (("eid", "equipos"), ("gid", "juegos"), ("rid", "reglamentos")):
        if p in params:
            de(tabla, params[p])
    return ligas

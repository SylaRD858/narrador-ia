"""Ficha del jugador: SOLO números que salen de la base de datos (eventos registrados + estadísticas importadas)."""
from __future__ import annotations

import json

from ..db import Base

HITS = ("h1", "h2", "h3", "hr")
TURNOS_VB = (*HITS, "k", "out", "dp", "error")   # turnos oficiales; bb, golpeado y sacrificio no cuentan
CONTEOS = {"p2": 2, "p3": 3, "tl": 1, "clave": 2, "clavada": 2}


def _suma_eventos(filas: list[dict]) -> dict:
    s: dict[str, int] = {}
    for f in filas:
        d = json.loads(f["datos_json"])
        t = f["tipo"]
        if t in TURNOS_VB:
            s["vb"] = s.get("vb", 0) + 1
        if t in HITS:
            s["h"] = s.get("h", 0) + 1
        if t in ("hr", "k", "bb", "robo"):
            s[t] = s.get(t, 0) + 1
        if d.get("impulsadas"):
            s["ci"] = s.get("ci", 0) + d["impulsadas"]
        if t in CONTEOS:
            s["pts"] = s.get("pts", 0) + d.get("puntos", CONTEOS[t])
    return s


def estadisticas(db: Base, jugador_id: int, *, temporada_id: int | None = None, juego_id: int | None = None) -> dict:
    sql, args = "SELECT e.* FROM eventos e JOIN juegos j ON j.id=e.juego_id WHERE e.jugador_id=? AND e.anulado=0", [jugador_id]
    if juego_id:
        sql, args = sql + " AND e.juego_id=?", [*args, juego_id]
    elif temporada_id:
        sql, args = sql + " AND j.temporada_id=?", [*args, temporada_id]
    total = _suma_eventos(db.todos(sql, *args))
    if not juego_id:
        prev, pa = "SELECT datos_json FROM estadisticas_previas WHERE jugador_id=?", [jugador_id]
        if temporada_id:
            prev, pa = prev + " AND temporada_id=?", [*pa, temporada_id]
        for f in db.todos(prev, *pa):
            for k, v in json.loads(f["datos_json"]).items():
                total[k] = total.get(k, 0) + v
    return total


def promedio(s: dict) -> str | None:
    if not s.get("vb"):
        return None
    p = round(1000 * s.get("h", 0) / s["vb"])
    return "1.000" if p >= 1000 else f".{p:03d}"


def racha_hits(db: Base, jugador_id: int, juego_id: int) -> int:
    """Juegos seguidos con hit ANTES del actual, contando solo los registrados aquí."""
    filas = db.todos("""SELECT e.juego_id, MAX(e.tipo IN ('h1','h2','h3','hr')) AS hit
        FROM eventos e JOIN juegos j ON j.id=e.juego_id
        WHERE e.jugador_id=? AND e.anulado=0 AND e.juego_id<>? AND e.tipo IN ('h1','h2','h3','hr','k','out','dp','error')
        GROUP BY e.juego_id ORDER BY j.fecha DESC, j.id DESC""", jugador_id, juego_id)
    n = 0
    for f in filas:
        if not f["hit"]:
            break
        n += 1
    return n


def historial(db: Base, jugador_id: int) -> list[dict]:
    return db.todos("""SELECT h.*, e.nombre AS equipo, e.color, l.nombre AS liga, t.nombre AS temporada
        FROM jugador_equipo_historial h JOIN equipos e ON e.id=h.equipo_id JOIN ligas l ON l.id=h.liga_id
        LEFT JOIN temporadas t ON t.id=h.temporada_id
        WHERE h.jugador_id=? ORDER BY h.fecha_alta DESC, h.id DESC""", jugador_id)


def hechos_jugador(db: Base, jugador_id: int, juego: dict, equipo: str, numero: str | None) -> list[str]:
    """Oraciones con datos confirmados, listas para el narrador."""
    j = db.uno("SELECT * FROM jugadores WHERE id=?", jugador_id)
    if not j:
        return []
    h = [f"{j['nombre']}" + (f", número {numero}" if numero else "") + (f", {j['posicion']}" if j["posicion"] else "")
         + f", de {equipo}."]
    if j["apodo"]:
        h.append(f"Le dicen {j['apodo']}.")
    hoy = estadisticas(db, jugador_id, juego_id=juego["id"])
    temp = estadisticas(db, jugador_id, temporada_id=juego["temporada_id"]) if juego["temporada_id"] else {}
    if juego["deporte"] in ("beisbol", "softbol"):
        if hoy.get("vb"):
            nh, nv = hoy.get("h", 0), hoy["vb"]
            h.append(f"Hoy lleva {nh or 'cero'} hit{'' if nh == 1 else 's'} en {nv} turno{'' if nv == 1 else 's'}.")
        if temp.get("vb"):
            h.append(f"En la temporada batea para promedio de {promedio(temp)}, con {temp.get('h', 0)} hits en {temp['vb']} turnos.")
            for clave, nombre in (("hr", "jonrones"), ("ci", "carreras impulsadas"), ("robo", "bases robadas")):
                if temp.get(clave, 0) > 1:
                    h.append(f"Suma {temp[clave]} {nombre} en la temporada.")
        r = racha_hits(db, jugador_id, juego["id"])
        if r >= 2:
            h.append(f"Trae racha de {r} juegos seguidos dando hit.")
    elif hoy.get("pts"):
        h.append(f"Hoy lleva {hoy['pts']} puntos.")
    pasados = [x for x in historial(db, jugador_id) if x["fecha_baja"] and x["liga_id"] == juego["liga_id"]]
    if pasados:
        h.append(f"Antes vistió el uniforme de {pasados[0]['equipo']}.")
    if j["notas"]:
        h.append(j["notas"].strip())
    return h

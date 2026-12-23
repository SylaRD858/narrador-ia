"""Calendario de liga: todos contra todos, repartido en los días, horas y canchas disponibles."""
from __future__ import annotations

import collections
import random
import re
from datetime import date, timedelta

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def fecha(texto) -> date:
    try:
        return date.fromisoformat(str(texto))
    except ValueError:
        raise ValueError(f"Fecha no válida: {texto}") from None


def hora(texto) -> str:
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(texto)):
        raise ValueError(f"Hora no válida: {texto}")
    return str(texto)


def validar(c: dict) -> dict:
    """Normaliza la configuración que manda el panel."""
    dias = {int(d): sorted({hora(h) for h in hs if h}) for d, hs in (c.get("dias") or {}).items() if hs}
    dias = {d: hs for d, hs in dias.items() if hs}
    if not dias or not all(0 <= d <= 6 for d in dias):
        raise ValueError("Marque al menos un día de juego con su hora")
    canchas = list(dict.fromkeys(x.strip() for x in c.get("canchas") or [] if x.strip())) or [""]
    vueltas = int(c.get("vueltas") or 1)
    if not 1 <= vueltas <= 10:
        raise ValueError("Las vueltas van de 1 a 10")
    return {"inicio": fecha(c.get("inicio")).isoformat(), "fin": fecha(c["fin"]).isoformat() if c.get("fin") else None,
            "dias": dias, "canchas": canchas, "vueltas": vueltas, "saltar": sorted({fecha(f).isoformat() for f in c.get("saltar") or []}),
            "max_semana": int(c["max_semana"]) if c.get("max_semana") else None}


def rondas(equipos: list[int], vueltas: int) -> list[list[tuple[int, int]]]:
    """Método del círculo. Cada pareja es (visitante, local); la localía se alterna y se invierte en cada vuelta."""
    eq: list[int | None] = list(equipos)
    if len(eq) % 2:
        eq.insert(0, None)          # con equipos impares, uno descansa por jornada (fijo delante: así cuadra la localía)
    n, base = len(eq), []
    for r in range(n - 1):
        parejas = []
        for i in range(n // 2):
            a, b = eq[i], eq[n - 1 - i]
            if a is not None and b is not None:
                parejas.append((a, b) if (r if i == 0 else i) % 2 else (b, a))
        base.append(parejas)
        eq = [eq[0], eq[-1], *eq[1:-1]]
    return [[(b, a) if v % 2 else (a, b) for a, b in p] for v in range(vueltas) for p in base]


def turnos(c: dict, desde: date, dias_max: int = 800):
    """Todos los turnos posibles en orden: (fecha, hora, cancha)."""
    saltar = set(c["saltar"])
    for i in range(dias_max):
        d = desde + timedelta(i)
        horas = c["dias"].get(d.weekday()) or c["dias"].get(str(d.weekday())) or []
        if d.isoformat() not in saltar:
            for h in horas:
                for cancha in c["canchas"]:
                    yield d, h, cancha


class Agenda:
    """Lo ya ocupado: equipos por día y por semana, y canchas por hora."""

    def __init__(self, juegos: list[dict]):
        self.dia: set[tuple] = set()
        self.cancha: set[tuple] = set()
        self.semana: collections.Counter = collections.Counter()
        for j in juegos:
            self.ocupar(fecha(j["fecha"][:10]), j.get("hora"), j.get("estadio") or "", j["visitante_id"], j["local_id"])

    def ocupar(self, d, h, cancha, *equipos):
        self.cancha.add((d, h, cancha.lower()))
        for e in equipos:
            self.dia.add((d, e))
            self.semana[(d.isocalendar()[:2], e)] += 1

    def libre(self, d, h, cancha, equipos, max_semana=None) -> bool:
        return (d, h, cancha.lower()) not in self.cancha and not any(
            (d, e) in self.dia or (max_semana and self.semana[(d.isocalendar()[:2], e)] >= max_semana) for e in equipos)


def generar(equipos: list[int], config: dict, ocupados: list[dict] = (), semilla: int | None = None) -> dict:
    c = validar(config)
    equipos = list(dict.fromkeys(equipos))
    if len(equipos) < 2:
        raise ValueError("Hacen falta al menos dos equipos")
    if semilla is not None:
        random.Random(semilla).shuffle(equipos)
    pendientes = [(n, v, l) for n, r in enumerate(rondas(equipos, c["vueltas"]), 1) for v, l in r]
    agenda, usos, juegos = Agenda(list(ocupados)), collections.Counter(), []
    for d, h, cancha in turnos(c, fecha(c["inicio"])):
        if not pendientes:
            break
        # Primero la jornada más atrasada; dentro de ella, a quien menos le ha tocado esa hora.
        adelantados: set[int] = set()
        opciones = []
        for p in pendientes:
            n, v, l = p
            if opciones and n > opciones[0][0][0]:
                break
            if not adelantados & {v, l} and agenda.libre(d, h, cancha, (v, l), c["max_semana"]):
                opciones.append((p, usos[(v, h)] + usos[(l, h)]))
            adelantados |= {v, l}       # nadie juega la jornada 3 debiendo la 2
        if not opciones:
            continue
        (n, v, l), _ = min(opciones, key=lambda o: o[1])
        pendientes.remove((n, v, l))
        agenda.ocupar(d, h, cancha, v, l)
        usos[(v, h)] += 1
        usos[(l, h)] += 1
        juegos.append({"jornada": n, "fecha": d.isoformat(), "hora": h, "estadio": cancha, "visitante_id": v, "local_id": l})
    avisos = []
    if pendientes:
        avisos.append(f"Quedaron {len(pendientes)} juegos sin fecha: agregue días, horas o canchas")
    if c["fin"] and juegos and juegos[-1]["fecha"] > c["fin"]:
        tarde = sum(j["fecha"] > c["fin"] for j in juegos)
        avisos.append(f"{tarde} juegos caen después de la fecha límite: agregue días, horas o canchas, o baje las vueltas")
    if len(equipos) % 2:
        avisos.append("Con equipos impares, uno descansa en cada jornada")
    return {"juegos": juegos, "avisos": avisos, "config": c,
            "balance": {e: {"visita": sum(j["visitante_id"] == e for j in juegos), "local": sum(j["local_id"] == e for j in juegos)} for e in equipos}}


def proximas(juego: dict, config: dict, ocupados: list[dict], desde: date, cuantas: int = 6) -> list[dict]:
    """Fechas libres para reponer un juego suspendido."""
    c, agenda, salida = validar({**config, "inicio": desde.isoformat()}), Agenda(ocupados), []
    for d, h, cancha in turnos(c, desde, 180):
        if agenda.libre(d, h, cancha, (juego["visitante_id"], juego["local_id"]), c["max_semana"]):
            salida.append({"fecha": d.isoformat(), "hora": h, "estadio": cancha})
            if len(salida) == cuantas:
                break
    return salida


def choques(juego: dict, otros: list[dict]) -> list[str]:
    """Avisos, no prohibiciones: a veces la doble cartelera es a propósito."""
    avisos = []
    for o in otros:
        if o["id"] == juego.get("id") or o["fecha"][:10] != juego["fecha"][:10] or o["estado"] == "suspendido":
            continue
        for lado in ("visitante", "local"):
            if o[lado + "_id"] in (juego["visitante_id"], juego["local_id"]):
                avisos.append(f"{o[lado]} ya tiene otro juego ese día")
        if juego.get("hora") and o["hora"] == juego["hora"] and (o["estadio"] or "").lower() == (juego.get("estadio") or "").lower() != "":
            avisos.append(f"{o['estadio']} ya está ocupado a esa hora")
    return list(dict.fromkeys(avisos))

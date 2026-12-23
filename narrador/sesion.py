"""Sesión del juego en vivo: única fuente de verdad del marcador, el turno y la memoria del partido."""
from __future__ import annotations

import copy
import difflib
import json
import re
import time
from datetime import date

from . import deportes, enlace
from .cerebro.verificador import plano
from .db import Base

SIN_IMPULSADA = ("error", "dp", "wp", "carrera", "robo")
DE_BATEO = ("bola", "strike", "foul", "k", "bb", "golpeado", "h1", "h2", "h3", "hr", "out", "dp", "sf", "error")


class ErrorJuego(ValueError):
    """Orden imposible en la situación actual; el mensaje se le muestra al director."""


class Sesion:
    def __init__(self, db: Base):
        self.db = db
        self.juego: dict | None = None
        self.estado: dict = {}
        self.deporte: deportes.Deporte = deportes.Deporte()
        self.jugadores: dict[int, dict] = {}
        self.manual_hasta = 0.0         # mientras no pase, el OCR no toca el marcador
        self.version = 0

    # ── carga ──
    def cargar(self, juego_id: int) -> dict:
        j = self.db.uno("""SELECT j.*, v.nombre AS visitante, v.abreviatura AS visitante_abr, v.color AS visitante_color, v.logo_url AS visitante_logo, l.logo_url AS local_logo,
              l.nombre AS local, l.abreviatura AS local_abr, l.color AS local_color, li.nombre AS liga, li.reglas_json
              FROM juegos j JOIN equipos v ON v.id=j.visitante_id JOIN equipos l ON l.id=j.local_id
              JOIN ligas li ON li.id=j.liga_id WHERE j.id=?""", juego_id)
        if not j:
            raise ErrorJuego("Ese juego no existe")
        self.juego = j
        self.deporte = deportes.crear(j["deporte"], json.loads(j["reglas_json"]))
        guardado = json.loads(j["estado_json"])
        self.estado = guardado or self.deporte.inicial()
        self.recargar_alineacion()
        self.version += 1
        return j

    def recargar_alineacion(self) -> None:
        self.jugadores = {f["jugador_id"]: f for f in self.db.todos(
            """SELECT a.*, j.nombre, j.apodo FROM alineaciones a JOIN jugadores j ON j.id=a.jugador_id
               WHERE a.juego_id=? ORDER BY a.lado, a.orden IS NULL, a.orden""", self.juego["id"])} if self.juego else {}

    def tocar(self) -> None:
        """Hubo un cambio: refresca pantallas y, si hay página en internet, lo deja en cola para subir."""
        self.version += 1
        if self.juego:
            enlace.marcar(self.db, self.juego["id"])

    def exigir(self) -> dict:
        if not self.juego:
            raise ErrorJuego("No hay un juego cargado")
        return self.juego

    # ── consultas ──
    def equipo(self, lado: str) -> str:
        return self.juego["visitante" if lado == "v" else "local"]

    def equipo_id(self, lado: str) -> int:
        return self.juego["visitante_id" if lado == "v" else "local_id"]

    def orden(self, lado: str) -> list[dict]:
        return sorted((j for j in self.jugadores.values() if j["lado"] == lado and j["orden"]), key=lambda j: j["orden"])

    def bateador(self) -> dict | None:
        if not self.deporte.usa_orden or not self.juego:
            return None
        lado = self.deporte.lado_ofensivo(self.estado)
        orden = self.orden(lado)
        return orden[self.estado["orden"][lado] % len(orden)] if orden else None

    def lanzador(self) -> dict | None:
        if not self.deporte.usa_orden or not self.juego:
            return None
        df = "l" if self.deporte.lado_ofensivo(self.estado) == "v" else "v"
        return self.jugadores.get(self.estado["lanzador"][df])

    def nombre(self, jugador_id: int | None, defecto: str = "") -> str:
        j = self.jugadores.get(jugador_id or 0)
        return j["nombre"] if j else defecto

    def marcador_texto(self) -> str:
        v, l = self.estado["puntos"]["v"], self.estado["puntos"]["l"]
        return f"{self.equipo('v')} {v}, {self.equipo('l')} {l}"

    def situacion(self) -> str:
        return self.deporte.situacion(self.estado)

    def buscar_jugador(self, texto: str, lado: str | None = None) -> dict | None:
        """Por número, nombre, apellido o apodo; tolera errores de transcripción."""
        candidatos = [j for j in self.jugadores.values() if not lado or j["lado"] == lado]
        t = plano(texto).strip(" .,#")
        t = re.sub(r"^(el |la |al |numero |a )+", "", t)
        if not t:
            return None
        if t.isdigit():
            iguales = [j for j in candidatos if (j["numero"] or "") == t]
            if len(iguales) > 1:        # mismo número en ambos equipos: primero el que está a la ofensiva
                ofensivo = self.deporte.lado_ofensivo(self.estado)
                iguales.sort(key=lambda j: j["lado"] != ofensivo)
            return iguales[0] if iguales else None
        mejor, puntos = None, 0.0
        for j in candidatos:
            formas = [plano(j["nombre"]), *(p for p in plano(j["nombre"]).split() if len(p) > 2)]
            if j["apodo"]:
                formas.append(plano(j["apodo"]))
            p = max(difflib.SequenceMatcher(None, t, f).ratio() for f in formas)
            if p > puntos:
                mejor, puntos = j, p
        return mejor if puntos >= 0.78 else None

    # ── cambios ──
    def _guardar(self, antes: dict, motivo: str, fuente: str, evento_id: int | None = None) -> None:
        self.db.insertar("estados_historial", juego_id=self.juego["id"], evento_id=evento_id,
                         estado_json=json.dumps(antes), motivo=motivo, fuente=fuente)
        self._persistir()

    def _persistir(self) -> None:
        p = self.estado["puntos"]
        self.db.actualizar("juegos", self.juego["id"], estado_json=json.dumps(self.estado), puntos_v=p["v"], puntos_l=p["l"])
        self.tocar()

    def evento(self, tipo: str, *, jugador_id: int | None = None, lado: str | None = None,
               datos: dict | None = None, fuente: str = "panel") -> tuple[deportes.Resultado, dict]:
        juego = self.exigir()
        if juego["estado"] == "final":
            raise ErrorJuego("El juego ya está cerrado. Reábralo para anotar más jugadas")
        clave = self.deporte.normalizar(tipo)
        if not clave:
            raise ErrorJuego(f"No conozco la jugada «{tipo}» en {self.deporte.nombre}")
        datos = dict(datos or {})
        antes = copy.deepcopy(self.estado)
        periodo, mitad = antes["periodo"], antes.get("mitad")
        jug = self.jugadores.get(jugador_id or 0)
        if jugador_id and not jug:
            raise ErrorJuego("Ese jugador no está en la alineación de este juego")
        lanzador = self.lanzador()

        if self.deporte.usa_orden:
            at = self.deporte.lado_ofensivo(antes)
            if clave in DE_BATEO:
                if jug and jug["lado"] != at:
                    raise ErrorJuego(f"{jug['nombre']} no está a la ofensiva en este momento")
                if jug and jug["orden"]:        # el director manda: alinear el turno con quien él dice
                    lista = self.orden(at)
                    actual = self.estado["orden"][at]
                    pos = next(i for i, x in enumerate(lista) if x["jugador_id"] == jug["jugador_id"])
                    self.estado["orden"][at] = actual + (pos - actual) % len(lista)
                jug = jug or self.bateador()
            elif clave in ("robo", "cogido") and jug and not datos.get("desde"):
                if jug["jugador_id"] not in antes["bases"]:
                    self.estado = antes
                    raise ErrorJuego(f"{jug['nombre']} no aparece en base")
                datos["desde"] = antes["bases"].index(jug["jugador_id"]) + 1
            elif clave == "cambio_lanzador" and not jug:
                raise ErrorJuego("Diga quién entra a lanzar")
        else:
            lado = lado or (jug["lado"] if jug else None)
        try:
            r = self.deporte.aplicar(self.estado, clave, jugador=jug["jugador_id"] if jug else None, lado=lado, datos=datos)
        except ValueError as e:
            self.estado = antes
            raise ErrorJuego(str(e)) from e

        quien = jug["jugador_id"] if jug else None
        if clave in ("robo", "cogido"):
            quien = r.corredor if r.corredor and r.corredor > 0 else None
        if clave in ("wp", "carrera", "tiempo"):
            quien = None
        if r.puntos:
            datos["puntos"] = r.puntos
            if clave in DE_BATEO and r.tipo not in SIN_IMPULSADA:
                datos["impulsadas"] = r.puntos
        lado_ev = self.jugadores[quien]["lado"] if quien else r.lado
        with self.db.transaccion():
            eid = self.db.insertar(
                "eventos", juego_id=juego["id"], tipo=r.tipo, periodo=periodo, mitad=mitad, lado=lado_ev,
                equipo_id=self.equipo_id(lado_ev), jugador_id=quien,
                rival_id=lanzador["jugador_id"] if lanzador and clave in DE_BATEO else None,
                datos_json=json.dumps(datos), fuente=fuente)
            self.estado = r.estado
            self._guardar(antes, r.tipo, fuente, eid)
            if juego["estado"] == "programado":
                self.cambiar_estado("en_vivo")
        if fuente != "ocr":
            self.manual_hasta = time.monotonic() + 60
        return r, {"id": eid, "tipo": r.tipo, "jugador_id": quien, "lado": lado_ev, "puntos": r.puntos,
                   "lanzador_id": lanzador["jugador_id"] if lanzador else None}

    CAMPOS = {"outs": (0, 2), "bolas": (0, 3), "strikes": (0, 2), "periodo": (1, 40)}

    def fijar(self, cambios: dict, fuente: str = "panel", motivo: str = "ajuste manual") -> list[str]:
        """Override manual del marcador o la situación. Devuelve qué cambió, en palabras."""
        self.exigir()
        nuevo, hecho = copy.deepcopy(self.estado), []
        for campo, valor in cambios.items():
            if campo in ("puntos.v", "puntos.l"):
                lado, n = campo[-1], int(valor)
                if not 0 <= n <= 300:
                    raise ErrorJuego("Marcador fuera de rango")
                dif = n - nuevo["puntos"][lado]
                nuevo["puntos"][lado] = n
                if dif and nuevo.get("linea") and nuevo["linea"][lado]:
                    nuevo["linea"][lado][-1] = max(0, nuevo["linea"][lado][-1] + dif)
                hecho.append(f"{self.equipo(lado)} {n}")
            elif campo in self.CAMPOS and campo in nuevo:
                a, b = self.CAMPOS[campo]
                n = int(valor)
                if not a <= n <= b:
                    raise ErrorJuego(f"{campo} debe estar entre {a} y {b}")
                nuevo[campo] = n
                if campo == "periodo" and nuevo.get("linea"):
                    for s in "vl":
                        tope = n if s == "v" or nuevo.get("mitad") != "alta" else n - 1
                        nuevo["linea"][s] += [0] * (tope - len(nuevo["linea"][s]))
                hecho.append({"outs": ["sin outs", "un out", "dos outs"][n] if campo == "outs" else "",
                              "periodo": f"{self.deporte.periodo_nombre} {n}"}.get(campo) or f"{n} {campo if n != 1 else campo[:-1]}")
            elif campo == "mitad" and valor in ("alta", "baja") and "mitad" in nuevo:
                nuevo["mitad"] = valor
                hecho.append(f"{valor} de la entrada")
            elif campo == "bases" and "bases" in nuevo:
                if len(valor) != 3:
                    raise ErrorJuego("Las bases son tres")
                nuevo["bases"] = [(int(b) if b not in (True, None, False, 0) else (-1 if b is True else None)) for b in valor]
                hecho.append("bases")
            elif campo == "bateador" and "orden" in nuevo:
                j = self.jugadores.get(int(valor))
                lado = self.deporte.lado_ofensivo(nuevo)
                lista = self.orden(lado)
                if not j or j["lado"] != lado or not j["orden"]:
                    raise ErrorJuego("Ese jugador no está en el orden al bate del equipo a la ofensiva")
                actual = nuevo["orden"][lado]
                nuevo["orden"][lado] = actual + (lista.index(j) - actual) % len(lista)
                hecho.append(f"al bate {j['nombre']}")
            elif campo == "lanzador" and "lanzador" in nuevo:
                j = self.jugadores.get(int(valor))
                if not j:
                    raise ErrorJuego("Ese lanzador no está en la alineación")
                nuevo["lanzador"][j["lado"]] = j["jugador_id"]
                hecho.append(f"lanza {j['nombre']}")
            else:
                raise ErrorJuego(f"No puedo cambiar «{campo}»")
        antes, self.estado = self.estado, nuevo
        with self.db.transaccion():
            self._guardar(antes, motivo, fuente)
        if fuente != "ocr":
            self.manual_hasta = time.monotonic() + 120
        return hecho

    def deshacer(self) -> str:
        juego = self.exigir()
        f = self.db.uno("SELECT * FROM estados_historial WHERE juego_id=? ORDER BY id DESC LIMIT 1", juego["id"])
        if not f:
            raise ErrorJuego("No hay nada que deshacer")
        with self.db.transaccion():
            self.estado = json.loads(f["estado_json"])
            if f["evento_id"]:
                self.db.ejecutar("UPDATE eventos SET anulado=1 WHERE id=?", f["evento_id"])
            self.db.ejecutar("DELETE FROM estados_historial WHERE id=?", f["id"])
            self._persistir()
        self.manual_hasta = time.monotonic() + 60
        return f["motivo"]

    def ultimo_evento(self) -> dict | None:
        return self.db.uno("SELECT * FROM eventos WHERE juego_id=? AND anulado=0 ORDER BY id DESC LIMIT 1", self.exigir()["id"])

    def reasignar_ultimo(self, jugador_id: int) -> str:
        """«No fue Pérez, fue Gómez»: rehace la última jugada a nombre del jugador correcto."""
        e = self.ultimo_evento()
        if not e:
            raise ErrorJuego("No hay jugada para corregir")
        ultimo = self.db.uno("SELECT evento_id FROM estados_historial WHERE juego_id=? ORDER BY id DESC LIMIT 1", self.juego["id"])
        if self.deporte.usa_orden and ultimo and ultimo["evento_id"] == e["id"]:
            self.deshacer()
            self.evento(self._tipo_original(e), jugador_id=jugador_id, datos=self._datos_limpios(e), fuente="correccion")
        else:
            lado = self.jugadores[jugador_id]["lado"]
            if lado != e["lado"]:
                raise ErrorJuego("Ese jugador es del otro equipo: use /deshacer y anote la jugada de nuevo")
            self.db.actualizar("eventos", e["id"], jugador_id=jugador_id)
            self.tocar()
        return self.nombre(jugador_id)

    def cambiar_tipo_ultimo(self, tipo: str) -> str:
        """«No fue hit, fue error»."""
        e = self.ultimo_evento()
        clave = self.deporte.normalizar(tipo)
        if not e or not clave:
            raise ErrorJuego("No hay jugada para corregir")
        ultimo = self.db.uno("SELECT evento_id FROM estados_historial WHERE juego_id=? ORDER BY id DESC LIMIT 1", self.juego["id"])
        if not ultimo or ultimo["evento_id"] != e["id"]:
            raise ErrorJuego("Ya hubo cambios después de esa jugada: use /deshacer")
        quien = e["jugador_id"] if clave in DE_BATEO or not self.deporte.usa_orden else None
        self.deshacer()
        try:
            self.evento(clave, jugador_id=quien, lado=e["lado"], fuente="correccion")
        except ErrorJuego:              # la jugada corregida no era posible: dejar todo como estaba
            self.evento(self._tipo_original(e), jugador_id=quien, lado=e["lado"], datos=self._datos_limpios(e), fuente=e["fuente"])
            raise
        return self.deporte.eventos[clave]

    @staticmethod
    def _tipo_original(e: dict) -> str:
        return e["tipo"]

    @staticmethod
    def _datos_limpios(e: dict) -> dict:
        return {k: v for k, v in json.loads(e["datos_json"]).items() if k in ("desde", "n")}

    def cambiar_estado(self, estado: str) -> None:
        self.db.actualizar("juegos", self.exigir()["id"], estado=estado)
        self.juego["estado"] = estado
        self.tocar()

    # ── vistas ──
    def publico(self) -> dict | None:
        """Lo único que ven la página pública y los gráficos de OBS."""
        if not self.juego:
            return None
        j, b, l = self.juego, self.bateador(), self.lanzador()
        corto = lambda x: x and {"id": x["jugador_id"], "nombre": x["nombre"], "numero": x["numero"], "posicion": x["posicion"]}
        al_aire = self.db.uno("SELECT id, tipo, titulo, texto FROM apuntes WHERE juego_id=? AND estado='al_aire' ORDER BY id DESC LIMIT 1", j["id"])
        return {
            "id": j["id"], "deporte": j["deporte"], "liga": j["liga"], "estado_juego": j["estado"], "estadio": j["estadio"],
            "v": {"nombre": j["visitante"], "abr": j["visitante_abr"], "color": j["visitante_color"], "logo": j["visitante_logo"]},
            "l": {"nombre": j["local"], "abr": j["local_abr"], "color": j["local_color"], "logo": j["local_logo"]},
            "estado": self.estado, "situacion": self.situacion(), "bateador": corto(b), "lanzador": corto(l), "apunte": al_aire,
        }


def hoy() -> str:
    return date.today().isoformat()

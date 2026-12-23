"""Vigilancia del multiview: movimiento local barato siempre, IA de visión solo cuando algo pasa.

La IA de visión PROPONE; el director confirma con un toque. Una foto no basta para cantar un strike o un quieto con
certeza, así que aplicar jugadas sin confirmar viene apagado (ajuste `vision_auto`).
"""
from __future__ import annotations

import asyncio
import collections
import json
import logging
import re
import time

import cv2
import numpy as np

from . import captura

log = logging.getLogger("vigia")


class Movimiento:
    """Diferencia entre cuadros contra el nivel normal de esa cámara. >1 = movimiento fuera de lo común."""

    def __init__(self):
        self.previo = None
        self.media = 0.0
        self.n = 0

    def medir(self, img: np.ndarray, sensibilidad: float) -> float:
        g = cv2.GaussianBlur(cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (160, 90), interpolation=cv2.INTER_AREA), (5, 5), 0)
        previo, self.previo = self.previo, g
        if previo is None:
            return 0.0
        dif = cv2.absdiff(g, previo)
        activo = float(np.count_nonzero(dif > 18)) / dif.size
        self.n += 1
        puntaje = activo / (self.media * sensibilidad + 0.004 * sensibilidad)
        if activo > 0.6:            # corte de cámara o cambio de escena, no una jugada
            puntaje = 0.0
        self.media += (activo - self.media) * (0.2 if self.n < 10 else 0.02)
        return puntaje if self.n > 5 else 0.0


class Lector:
    """OCR local (RapidOCR). Un número vale cuando se lee igual tres veces seguidas."""

    def __init__(self):
        self._ocr = None
        self.error = ""
        self._lecturas: dict[str, collections.deque] = {}

    def _motor(self):
        if self._ocr is None:
            try:
                from rapidocr import RapidOCR
            except ImportError as e:
                raise RuntimeError("El lector de marcador no está instalado") from e
            self._ocr = RapidOCR()
        return self._ocr

    def leer(self, img: np.ndarray) -> str:
        alto = img.shape[0]
        if alto < 64:
            img = cv2.resize(img, None, fx=64 / alto, fy=64 / alto, interpolation=cv2.INTER_CUBIC)
        img = cv2.copyMakeBorder(img, 16, 16, 16, 16, cv2.BORDER_REPLICATE)
        r = self._motor()(img)
        textos = getattr(r, "txts", None) or ()
        return " ".join(textos)

    def numero_estable(self, campo: str, img: np.ndarray) -> int | None:
        m = re.fullmatch(r"\D{0,3}(\d{1,3})\D{0,3}", self.leer(img).replace("O", "0").replace("o", "0").strip())
        cola = self._lecturas.setdefault(campo, collections.deque(maxlen=3))
        cola.append(int(m[1]) if m else None)
        return cola[0] if len(cola) == 3 and cola[0] is not None and len(set(cola)) == 1 else None


SISTEMA = """Usted analiza 3 fotos seguidas (en orden, de izquierda a derecha) de la cámara general de un juego de {deporte}.
Diga qué jugada se ve con claridad. Si no está claro, use evento null y confianza baja. No adivine nombres ni números.
Eventos válidos: {eventos}.
JSON: {{"evento": "clave o null", "confianza": 0.0-1.0, "descripcion": "una oración corta en español"}}"""


class Vigia:
    def __init__(self, app):
        self.app = app
        self.fuente: captura.Fuente | None = None
        self.perfil: dict | None = None
        self.zonas: list[dict] = []
        self.cuadro: np.ndarray | None = None
        self.error = ""
        self.fps = 0.0
        self.movimiento: dict[str, float] = {}
        self._mov: dict[str, Movimiento] = {}
        self._cuadros: collections.deque[np.ndarray] = collections.deque(maxlen=10)
        self._rafaga_hasta = 0.0
        self._ultimo_analisis = 0.0
        self._ultimo_ocr = 0.0
        self._pico_visto = 0.0
        self.lector = Lector()
        self._tareas: set[asyncio.Task] = set()

    # ── perfil ──
    def usar_perfil(self, perfil: dict | None, zonas: list[dict]) -> None:
        if self.fuente:
            self.fuente.cerrar()
        self.fuente, self.cuadro, self.perfil, self.zonas, self._mov = None, None, perfil, zonas, {}
        self._cuadros.clear()
        self.error = "" if perfil else "Sin perfil de multiview"

    def zona(self, nombre: str) -> dict | None:
        n = nombre.lower().strip().replace(" ", "_")
        return next((z for z in self.zonas if z["nombre"] == n or z["nombre"] == "cam_" + n), None)

    # ── bucle ──
    async def bucle(self) -> None:
        while True:
            t0 = time.monotonic()
            try:
                if self.perfil:
                    if self.fuente is None:
                        self.fuente = await asyncio.to_thread(captura.abrir, self.perfil["modo"], self.perfil["origen"] or "", self.app.obs)
                    img = await self.fuente.leer()
                    if img is not None:
                        self.error = ""
                        await self._procesar(img)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                if str(e) != self.error:
                    log.warning("Ojo virtual: %s", e)
                self.error = str(e)
                if self.fuente and self.perfil and self.perfil["modo"] != "obs_ws":
                    self.fuente.cerrar()
                    self.fuente = None
                await asyncio.sleep(2)
            aj = self.app.db.ajustes()
            fps = aj["fps_rafaga"] if time.monotonic() < self._rafaga_hasta else aj["fps_base"]
            usado = time.monotonic() - t0
            await asyncio.sleep(max(0.02, 1 / max(0.2, float(fps)) - usado))
            self.fps = 1 / max(0.001, time.monotonic() - t0)

    async def _procesar(self, img: np.ndarray) -> None:
        self.cuadro = img
        aj = self.app.db.ajustes()
        general = self.zona("cam_general")
        for z in self.zonas:
            if z["nombre"] in ("cam_general", "cam_aire"):
                m = self._mov.setdefault(z["nombre"], Movimiento())
                self.movimiento[z["nombre"]] = m.medir(captura.recortar(img, z), float(aj["sensibilidad"]))
        ahora = time.monotonic()
        if general:
            self._cuadros.append(captura.recortar(img, general).copy())
            hay_mov = self.movimiento.get("cam_general", 0) > 1
            pico = self.app.motor.humano.pico_ambiente if self.app.motor else 0
            hay_bulla = pico > self._pico_visto and ahora - pico < 1
            if hay_mov or hay_bulla:
                self._pico_visto = max(pico, self._pico_visto)
                self._rafaga_hasta = ahora + 2.5
                # Se analiza ~1.2 s después del arranque: hace falta ver el desenlace. Mínimo 6 s entre análisis.
                if ahora - self._ultimo_analisis > 6 and self.app.sesion.juego:
                    self._ultimo_analisis = ahora
                    self._fondo(self._tras_actividad("movimiento" if hay_mov else "reacción del público", self.movimiento.get("cam_general", 0)))
        if aj["ocr_activo"] and ahora - self._ultimo_ocr > 1.5:
            self._ultimo_ocr = ahora
            self._fondo(self._leer_marcador(img.copy()))

    def _fondo(self, coro) -> None:
        t = asyncio.create_task(coro)
        self._tareas.add(t)
        t.add_done_callback(self._tareas.discard)
        t.add_done_callback(lambda t: t.cancelled() or not t.exception() or log.error("Tarea de visión", exc_info=t.exception()))

    # ── análisis ──
    async def _tras_actividad(self, motivo: str, puntaje: float) -> None:
        await asyncio.sleep(1.2)
        fuera_de_vista = self.app.turnos.papel_aire != "juego"      # el público está viendo anuncio, gráfico o pausa
        p = await self._analizar()
        aj = self.app.db.ajustes()
        if p and p["evento"]:
            await self.app.proponer(p, motivo, puntaje, fuera_de_vista, float(aj["vision_confianza"]), bool(aj["vision_auto"]))
        elif fuera_de_vista:
            self.app.alertar(motivo, puntaje, None if not p else p["descripcion"])

    async def _analizar(self) -> dict | None:
        if len(self._cuadros) < 3 or not self.app.llm.disponible("vision"):
            return None
        n = len(self._cuadros)
        fotos = [captura.a_jpg(cv2.resize(self._cuadros[i], (640, 360))) for i in (0, n // 2, n - 1)]
        dep = self.app.sesion.deporte
        d = await self.app.llm.pedir_json(
            SISTEMA.format(deporte=dep.nombre.lower(), eventos=", ".join(f"{k} ({v})" for k, v in dep.eventos.items())),
            f"Situación antes de la jugada: {self.app.sesion.situacion()}", imagenes=fotos, max_tokens=150, espera=8)
        if not d:
            return None
        try:
            conf = float(d.get("confianza") or 0)
        except (TypeError, ValueError):
            conf = 0.0
        ev = d.get("evento")
        return {"evento": ev if ev in dep.eventos else None, "confianza": max(0.0, min(1.0, conf)),
                "descripcion": str(d.get("descripcion") or "")[:200]}

    async def mirar(self, nombre: str) -> str:
        """/zona: descripción a pedido, solo para el director."""
        z = self.zona(nombre)
        if not z:
            raise ValueError(f"No existe la zona «{nombre}». Zonas: {', '.join(sorted({z['nombre'] for z in self.zonas})) or 'ninguna'}")
        if self.cuadro is None:
            raise ValueError(self.error or "Todavía no hay imagen del multiview")
        if not self.app.llm.disponible("vision"):
            raise ValueError("La IA de visión no está configurada o llegó a su tope de hoy")
        r = await self.app.llm.pedir("Describa en una o dos oraciones, para el director de la transmisión, qué se ve. No adivine identidades.",
                                     f"Zona: {z['nombre']}", imagenes=[captura.a_jpg(captura.recortar(self.cuadro, z))], temperatura=0.2, espera=10)
        if not r:
            raise ValueError("La IA de visión no respondió")
        return r

    async def _leer_marcador(self, img: np.ndarray) -> None:
        if not self.app.sesion.juego or time.monotonic() < self.app.sesion.manual_hasta:
            return                      # lo que el director puso a mano manda
        cambios = {}
        for z in self.zonas:
            if z["nombre"] != "zona_marcador_ocr" or not z["campo"]:
                continue
            try:
                n = await asyncio.to_thread(self.lector.numero_estable, z["campo"], captura.recortar(img, z))
                self.lector.error = ""
            except Exception as e:
                self.lector.error = str(e)
                return
            if n is not None and n != self._valor(z["campo"]):
                cambios[z["campo"]] = n
        # Un salto grande casi siempre es una mala lectura.
        tope = 4 if self.app.sesion.deporte.usa_orden else 6
        cambios = {k: v for k, v in cambios.items() if not k.startswith("puntos") or 0 < v - self._valor(k) <= tope}
        if cambios:
            try:
                hecho = self.app.sesion.fijar(cambios, "ocr", "lectura del marcador")
                self.app.avisar("info", "Marcador leído: " + ", ".join(hecho))
                self.app.publicar()
            except ValueError as e:
                log.info("Lectura descartada: %s", e)

    def _valor(self, campo: str):
        e = self.app.sesion.estado
        return e["puntos"][campo[-1]] if campo.startswith("puntos.") else e.get(campo)

    def ver(self) -> dict:
        return {"error": self.error, "fps": round(self.fps, 1), "imagen": self.cuadro is not None,
                "movimiento": {k: round(v, 2) for k, v in self.movimiento.items()}, "ocr_error": self.lector.error,
                "modo": self.perfil and self.perfil["modo"]}


def guardar_propuesta(db, juego_id, motivo, puntaje, escena, papel, propuesta) -> int:
    return db.insertar("alertas_camara", juego_id=juego_id, zona="cam_general", motivo=motivo, puntaje=round(puntaje, 2),
                       escena_aire=escena, papel_aire=papel, propuesta_json=json.dumps(propuesta, ensure_ascii=False) if propuesta else None)

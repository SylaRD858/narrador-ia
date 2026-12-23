"""Quién habla y cuándo. Dos colas que nunca se cruzan: AIRE (va a OBS) e INTERCOM (audífonos del director)."""
from __future__ import annotations

import asyncio
import itertools
import logging
import time
from dataclasses import dataclass, field

from ..db import Base
from .. import config
from .verificador import para_voz

log = logging.getLogger("turnos")
AIRE, INTERCOM = "aire", "intercom"
_ids = itertools.count(1)

# Prioridad (menor sale primero) y vida útil en segundos (None = no vence).
TIPOS = {
    "directo": (0, None), "correccion": (0, 10), "jugada": (1, 7), "comentario": (2, 9), "regla": (3, None),
    "comercial": (3, None), "saludo": (3, None), "directriz": (3, None), "respuesta": (2, 8), "transicion": (4, 25),
    "turno": (4, 12), "conteo": (5, 3), "relleno": (6, 4),
}


@dataclass
class Item:
    texto: str
    tipo: str
    canal: str = AIRE
    origen: str = "plantilla"       # plantilla | ia | literal
    emocion: str = "normal"         # normal | euforia | calma
    al_empezar: object = None       # callback sin argumentos
    id: int = field(default_factory=lambda: next(_ids))
    creado: float = field(default_factory=time.monotonic)
    audio: asyncio.Task | None = None

    @property
    def prioridad(self) -> int:
        return TIPOS[self.tipo][0] if self.canal == AIRE else 0

    @property
    def vencido(self) -> bool:
        vida = TIPOS[self.tipo][1] if self.canal == AIRE else 45
        return vida is not None and time.monotonic() - self.creado > vida

    def ver(self) -> dict:
        return {"id": self.id, "texto": self.texto, "tipo": self.tipo, "origen": self.origen}


class Turnos:
    def __init__(self, db: Base, sesion, motor=None, voz=None, emitir=None):
        self.db, self.sesion, self.motor, self.voz = db, sesion, motor, voz
        self.emitir = emitir or (lambda *_: None)
        self.modo = "ia"                # ia | compartido | humano
        self.pausado = False
        self.papel_aire = "juego"       # lo actualiza el cliente de OBS
        self.cola: list[Item] = []
        self.cola_intercom: list[Item] = []
        self.actual: Item | None = None
        self.fin_ultimo = time.monotonic()
        self.epoca = 0                  # sube con cada corrección: lo que se estaba redactando antes ya no vale
        self._cortar = False
        self._tareas: list[asyncio.Task] = []

    # ── entrada ──
    def agregar(self, item: Item) -> Item | None:
        if not item.texto.strip():
            return None
        if item.canal == AIRE and item.tipo == "jugada":    # una jugada nueva deja viejo lo menor
            self.cola = [i for i in self.cola if i.tipo not in ("conteo", "relleno", "turno", "comentario")]
            if self.actual and self.actual.tipo in ("conteo", "relleno", "turno", "comentario"):
                self.callar()       # ¡jonrón! nadie termina el cuento primero
        if self.voz and self.motor and self.motor.suena(item.canal):   # sintetizar ya, para salir sin espera
            otra = [config.VOZ_ANUNCIOS] if item.tipo == "comercial" and config.VOZ_ANUNCIOS != "igual" else []
            item.audio = asyncio.create_task(self.voz.sintetizar(para_voz(item.texto), item.emocion, *otra))
        (self.cola if item.canal == AIRE else self.cola_intercom).append(item)
        self._avisar()
        return item

    def aire(self, texto: str, tipo: str, **kw) -> Item | None:
        return self.agregar(Item(texto, tipo, **kw))

    def intercom(self, texto: str, tipo: str = "directo") -> Item | None:
        return self.agregar(Item(texto, tipo, canal=INTERCOM))

    def quitar(self, item_id: int) -> bool:
        n = len(self.cola)
        self.cola = [i for i in self.cola if i.id != item_id]
        self._avisar()
        return len(self.cola) < n

    def purgar(self, *tipos: str) -> None:
        self.cola = [i for i in self.cola if i.tipo not in tipos]
        self.epoca += 1
        self._avisar()

    def callar(self) -> None:
        """Corta lo que esté diciendo ya."""
        self._cortar = True
        if self.motor:
            self.motor.detener(AIRE)

    # ── estado del humano ──
    def humano_hablando(self) -> bool:
        return bool(self.motor and self.motor.activo and self.motor.humano.hablando)

    def humano_callado_por(self) -> float:
        if not (self.motor and self.motor.activo):
            return 99.0
        return 0.0 if self.motor.humano.hablando else time.monotonic() - self.motor.humano.ultimo

    def silencio(self) -> float:
        """Segundos sin que nadie hable al aire."""
        if self.actual or self.humano_hablando():
            return 0.0
        return min(time.monotonic() - self.fin_ultimo, self.humano_callado_por())

    def puede(self, item: Item) -> bool:
        if self.pausado and item.tipo not in ("directo",):
            return False
        if self.papel_aire in ("comercial", "pausa") and item.tipo not in ("directo", "comercial"):
            return False
        if self.modo == "humano" and item.tipo not in ("directo", "comercial", "correccion", "saludo", "directriz", "regla"):
            return False
        espera = float(self.db.ajuste("pausa_humano")) * (1.6 if self.modo == "compartido" else 1)
        if self.humano_callado_por() < espera:
            # Solo una orden directa que ya esperó 3 s entra por encima (el audio humano sigue en su propia fuente).
            return item.tipo == "directo" and time.monotonic() - item.creado > 3
        return True

    def _siguiente(self) -> Item | None:
        vivos = [i for i in self.cola if not i.vencido]
        if len(vivos) != len(self.cola):
            self.cola = vivos
            self._avisar()
        for item in sorted(self.cola, key=lambda i: (i.prioridad, i.id)):
            if self.puede(item):
                self.cola.remove(item)
                return item
        return None

    # ── bucles ──
    def iniciar(self) -> None:
        self._tareas = [asyncio.create_task(self._bucle_aire()), asyncio.create_task(self._bucle_intercom())]

    async def parar(self) -> None:
        for t in self._tareas:
            t.cancel()
        await asyncio.gather(*self._tareas, return_exceptions=True)

    async def _bucle_aire(self) -> None:
        while True:
            try:
                item = self._siguiente()
                if item:
                    await self._decir(item)
            except Exception:
                log.exception("Error en la cola de aire")
            await asyncio.sleep(0.05)

    async def _bucle_intercom(self) -> None:
        while True:
            try:
                if self.cola_intercom:
                    item = self.cola_intercom.pop(0)
                    if not item.vencido:
                        self._registrar(item)
                        self.emitir("intercom", item.ver())
                        await self._sonar(item)
            except Exception:
                log.exception("Error en la cola de intercom")
            await asyncio.sleep(0.05)

    async def _decir(self, item: Item) -> None:
        self.actual, self._cortar = item, False
        self._registrar(item)
        if callable(item.al_empezar):
            item.al_empezar()
        self._avisar()
        try:
            await self._sonar(item)
        finally:
            self.actual, self.fin_ultimo = None, time.monotonic()
            self._avisar()

    async def _sonar(self, item: Item) -> None:
        audio = None
        if item.audio:
            try:
                audio = await asyncio.wait_for(asyncio.shield(item.audio), 12)
            except Exception as e:
                log.warning("Sin voz para «%s»: %s", item.texto[:40], e)
                self.emitir("aviso", {"nivel": "error", "texto": f"No se pudo generar la voz: {e}"})
        if audio is None or not (self.motor and self.motor.suena(item.canal)):
            # Sin audio: se respeta la duración aproximada para que texto y turnos sigan a ritmo real.
            fin = time.monotonic() + min(20, len(item.texto) / 15)
            while time.monotonic() < fin and not (self._cortar and item.canal == AIRE):
                await asyncio.sleep(0.05)
            return
        self.motor.reproducir(item.canal, audio)
        inicio_humano = None
        while self.motor.restante(item.canal) > 0:
            await asyncio.sleep(0.03)
            if item.canal != AIRE:
                continue
            if self._cortar:
                break
            # El ducking baja la voz al instante; si el humano sigue, la IA le cede el turno.
            if self.motor.humano.hablando:
                inicio_humano = inicio_humano or time.monotonic()
                limite = 3.5 if item.tipo in ("jugada", "comercial", "directo") else 1.3
                if time.monotonic() - inicio_humano > limite and item.tipo not in ("comercial", "directo"):
                    self.motor.detener(AIRE)
                    break
            else:
                inicio_humano = None

    def _registrar(self, item: Item) -> None:
        self.db.insertar("narracion_log", juego_id=self.sesion.juego["id"] if self.sesion.juego else None,
                         canal=item.canal, tipo=item.tipo, texto=item.texto, origen=item.origen)

    def _avisar(self) -> None:
        self.emitir("cola", self.ver())

    def ver(self) -> dict:
        return {"actual": self.actual.ver() if self.actual else None, "modo": self.modo, "pausado": self.pausado,
                "cola": [i.ver() for i in sorted(self.cola, key=lambda i: (i.prioridad, i.id))]}

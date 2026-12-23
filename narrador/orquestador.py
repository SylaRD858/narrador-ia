"""Une todas las piezas: sesión, narrador, turnos, audio, visión, OBS y los WebSockets."""
from __future__ import annotations

import asyncio
import json
import logging
import random

from . import config
from .cerebro.comandos import Comandos
from .cerebro.llm import LLM
from .cerebro.narrador import Narrador
from .cerebro.turnos import Turnos
from .db import Base
from .enlace import Enlace
from .sesion import ErrorJuego, Sesion

log = logging.getLogger("narrador")
CLAVES = {"hr", "h3", "dp", "clave", "clavada"}      # jugadas que dejan apunte automático


class Hub:
    def __init__(self):
        self.control: set = set()
        self.publico: set = set()
        self.lazo: asyncio.AbstractEventLoop | None = None

    async def _a(self, grupo: set, mensaje: dict) -> None:
        texto = json.dumps(mensaje, ensure_ascii=False)
        for ws in list(grupo):
            try:
                await asyncio.wait_for(ws.send_text(texto), 2)
            except Exception:
                grupo.discard(ws)

    def enviar(self, tipo: str, datos, publico: bool = False) -> None:
        """El canal público SOLO recibe lo que se marca publico=True."""
        if not self.lazo:
            return
        for grupo in (self.control, self.publico) if publico else (self.control,):
            if grupo:       # también se llama desde hilos (rutas síncronas y audio)
                self.lazo.call_soon_threadsafe(lambda g=grupo, m={"t": tipo, "d": datos}: self.lazo.create_task(self._a(g, m)))


class Orquestador:
    def __init__(self, db: Base):
        self.db = db
        self.hub = Hub()
        self.sesion = Sesion(db)
        self.llm = LLM()
        self.motor = self.obs = self.vigia = self.oido = self.voz = None
        self.propuestas: list[dict] = []
        self.enlace: Enlace | None = None
        self.por_enlazar: dict | None = None    # entró con su cuenta y falta decidir qué hacer con las ligas de esta PC
        self._tareas: list[asyncio.Task] = []
        self._sueltas: set[asyncio.Task] = set()
        if config.ROL == "local":
            self._crear_locales()
        self.turnos = Turnos(db, self.sesion, self.motor, self.voz, self.hub.enviar)
        self.narrador = Narrador(db, self.sesion, self.llm, self.turnos, self.hub.enviar)
        self.comandos = Comandos(self)

    def _crear_locales(self) -> None:
        from .audio.motor import MotorAudio
        from .audio.stt import Oido
        from .audio.tts import Voz
        from .vision.obs_ws import OBS
        from .vision.vigia import Vigia
        self.motor, self.oido, self.voz = MotorAudio(self.hub.enviar), Oido(), Voz(config.DATOS)
        self.obs = OBS(self._cambio_escena, lambda: self.hub.enviar("obs", self.ver_obs()))
        self.vigia = Vigia(self)

    # ── vida ──
    async def iniciar(self) -> None:
        self.lazo = self.hub.lazo = asyncio.get_running_loop()
        vivo = self.db.uno("SELECT id FROM juegos WHERE estado='en_vivo' ORDER BY fecha DESC, id DESC LIMIT 1")
        if vivo:                            # si la PC se reinició a mitad de juego, retomar donde iba
            self.sesion.cargar(vivo["id"])
        if config.ROL != "local":
            return
        self.turnos.iniciar()
        self.motor.al_terminar_ptt = lambda a: self._desde_hilo(self._orden_hablada(a))
        self.motor.al_terminar_frase = lambda a: self._desde_hilo(self._frase_humana(a))
        self.cargar_perfil_vision()
        perfil = self.perfil_audio()
        if perfil:
            await asyncio.to_thread(self.motor.arrancar, perfil)
        self._tareas = [asyncio.create_task(c) for c in (self.obs.bucle(), self.vigia.bucle(), self._ritmo(), self._medidores())]
        if self.oido.instalado and perfil and (perfil.get("director_entrada") or perfil.get("humano_entrada")):
            self._tareas.append(asyncio.create_task(self.oido.precalentar()))
        if config.ESPEJO_URL:
            self.iniciar_enlace()

    def iniciar_enlace(self) -> None:
        self.enlace = Enlace(self)
        self._tareas.append(asyncio.create_task(self.enlace.bucle()))

    async def parar(self) -> None:
        await self.turnos.parar()
        for t in self._tareas:
            t.cancel()
        await asyncio.gather(*self._tareas, return_exceptions=True)
        if self.motor:
            self.motor.parar()
        await self.llm.cliente.aclose()

    def _desde_hilo(self, coro) -> None:
        asyncio.run_coroutine_threadsafe(self._protegida(coro), self.lazo)

    async def _protegida(self, coro) -> None:
        try:
            await coro
        except Exception as e:
            log.exception("Tarea de audio")
            self.avisar("error", str(e))

    # ── estado hacia las pantallas ──
    def publicar(self) -> None:
        self.hub.enviar("juego", self.sesion.publico(), publico=True)
        self.hub.enviar("direccion", self.ver_direccion())

    def avisar(self, nivel: str, texto: str) -> None:
        self.hub.enviar("aviso", {"nivel": nivel, "texto": texto})

    def ver_direccion(self) -> dict:
        s = self.sesion
        jid = s.juego["id"] if s.juego else None
        return {
            "propuestas": self.propuestas,
            "directrices": self.db.todos("SELECT id, texto, disparador, literal FROM directrices WHERE juego_id=? AND estado='pendiente' ORDER BY id", jid) if jid else [],
            "apuntes": self.db.todos("SELECT id, tipo, titulo, texto, estado FROM apuntes WHERE (juego_id=? OR juego_id IS NULL) AND estado<>'archivado' ORDER BY id DESC LIMIT 40", jid),
            "eventos": self._eventos(jid) if jid else [],
            "alineacion": {l: [j for j in s.jugadores.values() if j["lado"] == l] for l in "vl"} if s.juego else {"v": [], "l": []},
            "jugadas": s.deporte.eventos if s.juego else {},
            "deporte": s.juego and s.juego["deporte"],
        }

    def _eventos(self, jid) -> list[dict]:
        filas = self.db.todos("""SELECT e.id, e.tipo, e.periodo, e.mitad, e.lado, e.fuente, e.creado, j.nombre AS jugador
            FROM eventos e LEFT JOIN jugadores j ON j.id=e.jugador_id WHERE e.juego_id=? AND e.anulado=0 ORDER BY e.id DESC LIMIT 25""", jid)
        return [{**f, "nombre": self.sesion.deporte.eventos.get(f["tipo"], f["tipo"])} for f in filas]

    def ver_obs(self) -> dict:
        o = self.obs
        papeles = {f["nombre"]: f["papel"] for f in self.db.todos("SELECT * FROM escenas_obs")}
        from .vision.obs_ws import adivinar_papel
        return {"conectado": o.conectado, "error": o.error, "escena": o.escena, "papel": self.turnos.papel_aire,
                "escenas": [{"nombre": e, "papel": papeles.get(e) or adivinar_papel(e), "fijado": e in papeles} for e in o.escenas]}

    async def _medidores(self) -> None:
        while True:
            if self.hub.control:
                self.hub.enviar("medidores", {"audio": self.motor.ver(), "ojo": self.vigia.ver(),
                                              "ia": {"configurada": self.llm.configurado, "usos": self.llm.usos, "error": self.llm.ultimo_error}})
            await asyncio.sleep(0.15 if self.motor.activo else 0.6)

    async def _ritmo(self) -> None:
        """El narrador principal no deja morir el aire."""
        while True:
            await asyncio.sleep(1)
            try:
                s, t = self.sesion, self.turnos
                if (s.juego and s.juego["estado"] == "en_vivo" and t.modo == "ia" and not t.pausado and t.papel_aire == "juego"
                        and not t.cola and t.silencio() > float(self.db.ajuste("silencio_max")) * random.uniform(0.9, 1.4)):
                    await self.narrador.relleno()
                    await asyncio.sleep(4)
            except Exception:
                log.exception("Ritmo")

    # ── juego ──
    def cargar_juego(self, juego_id: int) -> None:
        self.sesion.cargar(juego_id)
        self.propuestas, self.narrador.perdidas, self.narrador.charla = [], [], []
        self.turnos.cola = []
        self.publicar()

    def anotar(self, tipo: str, *, jugador_id=None, lado=None, datos=None, fuente="panel"):
        r, ev = self.sesion.evento(tipo, jugador_id=jugador_id, lado=lado, datos=datos, fuente=fuente)
        if r.tipo in CLAVES or r.puntos and self.sesion.deporte.usa_orden:
            quien = self.sesion.nombre(ev["jugador_id"])
            texto = self.sesion.deporte.eventos[r.tipo] + (f" de {quien}" if quien else "")
            if r.puntos > 1 and self.sesion.deporte.usa_orden:
                texto += f" con {r.puntos} carreras"
            self.db.insertar("apuntes", juego_id=self.sesion.juego["id"], tipo="jugada", titulo=self.sesion.marcador_texto(), texto=texto, fuente="automatico")
        for a in r.avisos:
            self.turnos.intercom(a)
            self.avisar("info", a)
        self.narrador.en_evento(r, ev)
        self.publicar()
        return r, ev

    # ── OBS ──
    def papel_de(self, escena: str) -> str:
        from .vision.obs_ws import adivinar_papel
        f = self.db.uno("SELECT papel FROM escenas_obs WHERE nombre=?", escena)
        return f["papel"] if f else adivinar_papel(escena)

    def _cambio_escena(self, escena: str) -> None:
        antes, ahora = self.turnos.papel_aire, self.papel_de(escena)
        if antes != ahora:
            self.narrador.en_cambio_escena(antes, ahora)
        self.hub.enviar("obs", self.ver_obs())
        self.publicar()

    # ── visión ──
    def cargar_perfil_vision(self) -> None:
        p = self.db.uno("SELECT * FROM perfiles_multiview WHERE activo=1 LIMIT 1")
        zonas = self.db.todos("SELECT * FROM zonas_multiview WHERE perfil_id=? ORDER BY id", p["id"]) if p else []
        self.vigia.usar_perfil(p, zonas)

    def alertar(self, motivo: str, puntaje: float, detalle: str | None) -> None:
        from .vision.vigia import guardar_propuesta
        guardar_propuesta(self.db, self.sesion.juego["id"], motivo, puntaje, self.obs.escena, self.turnos.papel_aire, None)
        texto = f"Ojo: {motivo} en la cámara general mientras estamos en {self.turnos.papel_aire}. {detalle or ''}".strip()
        self.turnos.intercom(texto)
        self.avisar("alerta", texto)

    async def proponer(self, p: dict, motivo: str, puntaje: float, fuera: bool, minimo: float, auto: bool) -> None:
        from .vision.vigia import guardar_propuesta
        if p["confianza"] < 0.4:
            return
        pid = guardar_propuesta(self.db, self.sesion.juego["id"], motivo, puntaje, self.obs.escena, self.turnos.papel_aire, p)
        nombre = self.sesion.deporte.eventos[p["evento"]]
        propuesta = {"id": pid, **p, "nombre": nombre, "fuera": fuera, "version": self.sesion.version}
        if auto and p["confianza"] >= minimo:
            self.propuestas.insert(0, propuesta)
            self.turnos.intercom(self.resolver_propuesta(True, pid))
            return
        self.propuestas = [propuesta, *self.propuestas][:5]
        aviso = f"{'Ojo, el público no lo vio: ' if fuera else ''}parece {nombre.lower()}. ¿Confirma?"
        self.turnos.intercom(aviso)
        self.publicar()

    def resolver_propuesta(self, acepta: bool, pid: int | None = None) -> str:
        p = next((x for x in self.propuestas if pid is None or x["id"] == pid), None)
        if not p:
            raise ErrorJuego("No hay jugada propuesta por confirmar")
        if acepta:
            if p["version"] != self.sesion.version:     # ya se anotó algo después: evitar contar la jugada dos veces
                self.propuestas.remove(p)
                self.publicar()
                raise ErrorJuego("El juego cambió después de esa propuesta; anote la jugada a mano si falta")
            self.anotar(p["evento"], fuente="vision")
        self.propuestas.remove(p)
        self.db.actualizar("alertas_camara", p["id"], resolucion="confirmada" if acepta else "descartada")
        self.publicar()
        return f"{p['nombre']} confirmado" if acepta else "Descartado"

    # ── audio ──
    def perfil_audio(self) -> dict:
        """Aunque nadie haya configurado nada, la voz de aire ya sale directo hacia OBS."""
        from .audio.motor import DIRECTO
        p = self.db.uno("SELECT * FROM perfiles_audio WHERE activo=1 LIMIT 1") or {"nombre": "Principal", "ajustes_json": "{}"}
        return {**p, "aire_salida": p.get("aire_salida") or DIRECTO, "ajustes": json.loads(p["ajustes_json"])}

    def _vocabulario(self) -> list[str]:
        nombres = [j["nombre"] for j in self.sesion.jugadores.values()]
        return nombres + (list(self.sesion.deporte.eventos.values()) if self.sesion.juego else [])

    async def _orden_hablada(self, audio) -> None:
        texto = await self.oido.transcribir(audio, self._vocabulario())
        if not texto:
            return
        self.hub.enviar("oido", {"quien": "director", "texto": texto})
        try:
            r = await self.comandos.ejecutar(texto, "voz")
        except ValueError as e:
            r = str(e)
        self.turnos.intercom(r)
        self.hub.enviar("respuesta", {"texto": r, "orden": texto})

    async def _frase_humana(self, audio) -> None:
        if not self.oido.instalado:
            return
        texto = await self.oido.transcribir(audio, self._vocabulario())
        if len(texto) < 4 or not self.sesion.juego:
            return
        self.hub.enviar("oido", {"quien": "humano", "texto": texto})
        await self.oir_humano(texto)

    async def oir_humano(self, texto: str) -> None:
        """Lo que dijo el co-narrador: ¿corrige, conversa o solo comenta?"""
        from .cerebro.verificador import plano
        t = plano(texto)
        marca = any(m in t for m in ("correccion", "corrijo", "no fue", "no es ", "perdon", "te equivocas", "rectifico", "van "))
        if marca:
            try:
                hecho = self.comandos.corregir(texto, "humano")
            except ValueError as e:
                hecho = []
                self.turnos.intercom(f"El compañero intentó corregir: {e}")
            if hecho:
                self.turnos.aire("Correcto, compañero, gracias por la corrección: " + ", ".join(hecho) + ".", "correccion")
                self.turnos.intercom("Corrección del compañero aplicada: " + ", ".join(hecho))
                return
        nombre = plano(self.db.ajuste("nombre_ia"))
        le_hablan = "?" in texto or nombre in t or any(p in t for p in ("que tu crees", "verdad", "dime", "que opinas"))
        if self.db.ajuste("responder_humano") and (le_hablan or self.turnos.modo == "compartido" and random.random() < 0.5):
            await self.narrador.responder(texto)
        else:
            self.narrador.charla = [*self.narrador.charla, f"Compañero: {texto}"][-8:]

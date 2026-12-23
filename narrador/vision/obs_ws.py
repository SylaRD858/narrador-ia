"""Cliente mínimo de obs-websocket v5 (viene incluido en OBS 28 o superior)."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import uuid

import websockets

from .. import config

log = logging.getLogger("obs")
PISTAS = {"comercial": ("comercial", "anuncio", "publicidad", "patrocin", "spot", "ads"),
          "pausa": ("pausa", "volvemos", "regresamos", "espera", "inicio pronto", "intermedio"),
          "grafico": ("grafic", "tabla", "estadistic", "posiciones", "alineacion", "info", "resultados")}


def autenticacion(clave: str, sal: str, reto: str) -> str:
    secreto = base64.b64encode(hashlib.sha256((clave + sal).encode()).digest()).decode()
    return base64.b64encode(hashlib.sha256((secreto + reto).encode()).digest()).decode()


def adivinar_papel(escena: str) -> str:
    from ..cerebro.verificador import plano
    e = plano(escena)
    return next((papel for papel, pistas in PISTAS.items() if any(p in e for p in pistas)), "juego")


class ErrorOBS(RuntimeError):
    pass


class OBS:
    def __init__(self, al_cambiar_escena=None, al_cambiar_estado=None):
        self.conectado = False
        self.error = ""
        self.escena = ""
        self.escenas: list[str] = []
        self._ws = None
        self._pendientes: dict[str, asyncio.Future] = {}
        self._al_escena = al_cambiar_escena or (lambda *_: None)
        self._al_estado = al_cambiar_estado or (lambda: None)

    async def bucle(self) -> None:
        """Se conecta y se reconecta solo; OBS puede abrirse antes o después."""
        while True:
            try:
                await self._sesion()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                nuevo = "Clave de OBS incorrecta" if "4009" in str(e) else "OBS no está abierto o tiene apagado el servidor WebSocket"
                if nuevo != self.error:
                    log.info("%s (%s)", nuevo, e)
                self.error = nuevo
            self._soltar()
            await asyncio.sleep(3)

    def _soltar(self) -> None:
        antes, self.conectado, self._ws = self.conectado, False, None
        for f in self._pendientes.values():
            if not f.done():
                f.set_exception(ErrorOBS("Se perdió la conexión con OBS"))
        self._pendientes.clear()
        if antes:
            self._al_estado()

    async def _sesion(self) -> None:
        async with websockets.connect(config.OBS_URL, max_size=32 * 2**20, open_timeout=4, proxy=None) as ws:
            hola = json.loads(await ws.recv())["d"]
            datos = {"rpcVersion": 1, "eventSubscriptions": 4}      # 4 = Scenes
            if "authentication" in hola:
                a = hola["authentication"]
                datos["authentication"] = autenticacion(config.OBS_CLAVE, a["salt"], a["challenge"])
            await ws.send(json.dumps({"op": 1, "d": datos}))
            if json.loads(await ws.recv())["op"] != 2:
                raise ErrorOBS("OBS no aceptó la conexión")
            self._ws = ws
            lector = asyncio.create_task(self._leer(ws))
            try:
                r = await self.pedir("GetSceneList")
                self.escenas = [s["sceneName"] for s in reversed(r["scenes"])]
                self.conectado, self.error = True, ""
                self._nueva_escena(r["currentProgramSceneName"])
                self._al_estado()
                await lector
            finally:
                lector.cancel()

    async def _leer(self, ws) -> None:
        async for crudo in ws:
            m = json.loads(crudo)
            if m["op"] == 7:
                f = self._pendientes.pop(m["d"]["requestId"], None)
                if f and not f.done():
                    st = m["d"]["requestStatus"]
                    if st["result"]:
                        f.set_result(m["d"].get("responseData") or {})
                    else:
                        f.set_exception(ErrorOBS(st.get("comment") or f"OBS rechazó la petición ({st['code']})"))
            elif m["op"] == 5:
                d = m["d"]
                if d["eventType"] == "CurrentProgramSceneChanged":
                    self._nueva_escena(d["eventData"]["sceneName"])
                elif d["eventType"] == "SceneListChanged":
                    self.escenas = [s["sceneName"] for s in reversed(d["eventData"]["scenes"])]
                    self._al_estado()

    def _nueva_escena(self, nombre: str) -> None:
        if nombre and nombre != self.escena:
            self.escena = nombre
            self._al_escena(nombre)

    async def pedir(self, tipo: str, **datos) -> dict:
        if not self._ws:
            raise ErrorOBS("OBS no está conectado")
        rid = uuid.uuid4().hex
        f = self._pendientes[rid] = asyncio.get_running_loop().create_future()
        await self._ws.send(json.dumps({"op": 6, "d": {"requestType": tipo, "requestId": rid, "requestData": datos}}))
        try:
            return await asyncio.wait_for(f, 5)
        finally:
            self._pendientes.pop(rid, None)

    # ── utilidades ──
    async def foto(self, fuente: str, ancho: int = 1280) -> bytes:
        r = await self.pedir("GetSourceScreenshot", sourceName=fuente, imageFormat="jpg", imageWidth=ancho, imageCompressionQuality=75)
        return base64.b64decode(r["imageData"].split(",", 1)[1])

    async def monitores(self) -> list[dict]:
        return (await self.pedir("GetMonitorList"))["monitors"]

    async def abrir_proyector(self, escena: str, monitor: int | None) -> None:
        """Lo mismo que clic derecho -> Proyector de escena -> monitor. Sin monitor: en ventana."""
        await self.pedir("OpenSourceProjector", sourceName=escena, monitorIndex=-1 if monitor is None else monitor)

    async def crear_graficos(self, escena: str, base: str) -> list[str]:
        """Agrega el marcador y los apuntes como fuentes de navegador."""
        hechos = []
        for nombre, ruta in (("Narrador · Marcador", "/overlay/marcador"), ("Narrador · Apuntes", "/overlay/apuntes")):
            try:
                await self.pedir("CreateInput", sceneName=escena, inputName=nombre, inputKind="browser_source",
                                 inputSettings={"url": base + ruta, "width": 1920, "height": 1080, "shutdown": False})
                hechos.append(nombre)
            except ErrorOBS as e:
                hechos.append(f"{nombre}: {e}")
        return hechos

    async def poner_voz(self, base: str) -> dict:
        """Agrega la voz de la IA a las escenas, como fuente de navegador cuyo audio controla OBS."""
        nombre = "Narrador · Voz"
        ajustes = {"url": base + "/overlay/voz", "width": 32, "height": 32, "shutdown": False, "reroute_audio": True, "restart_when_active": False}
        existe = any(i["inputName"] == nombre for i in (await self.pedir("GetInputList"))["inputs"])
        if existe:
            await self.pedir("SetInputSettings", inputName=nombre, inputSettings=ajustes)
        puestas = []
        for escena in self.escenas:
            items = (await self.pedir("GetSceneItemList", sceneName=escena))["sceneItems"]
            # Si la escena contiene a otra escena, la voz ya le llega por esa: ponerla dos veces la duplicaría.
            if any(i["sourceName"] == nombre or i["sourceName"] in self.escenas for i in items):
                continue
            if existe:
                await self.pedir("CreateSceneItem", sceneName=escena, sourceName=nombre)
            else:
                await self.pedir("CreateInput", sceneName=escena, inputName=nombre, inputKind="browser_source", inputSettings=ajustes)
                existe = True
            puestas.append(escena)
        return {"escenas": puestas}

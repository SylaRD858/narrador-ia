"""API, seguridad, OBS simulado y ojo virtual."""
import asyncio
import base64
import json

import cv2
import numpy as np
import pytest
import websockets
from fastapi.testclient import TestClient

from narrador import config
from narrador.vision import captura
from narrador.vision.obs_ws import adivinar_papel, autenticacion
from narrador.vision.vigia import Movimiento


def fondo(x=None):
    """Multiview falso: cámara general a la izquierda, aire a la derecha."""
    img = np.full((720, 1280, 3), (60, 110, 60), np.uint8)
    img[:, 640:] = (90, 60, 60)
    if x is not None:
        cv2.rectangle(img, (x, 200), (x + 150, 420), (240, 240, 240), -1)
    return img


class OBSFalso:
    def __init__(self):
        self.escena, self.x, self.clientes, self.pedidos = "Juego", None, set(), []
        self.items = {"Juego": ["Cam"], "Comerciales": [], "Multiview": ["Juego", "Cam"]}

    async def atender(self, ws):
        await ws.send(json.dumps({"op": 0, "d": {"rpcVersion": 1, "authentication": {"salt": "sal", "challenge": "reto"}}}))
        d = json.loads(await ws.recv())["d"]
        if d["authentication"] != autenticacion("clave", "sal", "reto"):
            return await ws.close(4009)
        await ws.send(json.dumps({"op": 2, "d": {"negotiatedRpcVersion": 1}}))
        self.clientes.add(ws)
        async for crudo in ws:
            p = json.loads(crudo)["d"]
            t = p["requestType"]
            self.pedidos.append((t, p.get("requestData")))
            r = {}
            if t == "GetSceneList":
                r = {"currentProgramSceneName": self.escena, "scenes": [{"sceneName": s} for s in ("Multiview", "Comerciales", "Juego")]}
            if t == "GetSourceScreenshot":
                r = {"imageData": "data:image/jpg;base64," + base64.b64encode(captura.a_jpg(fondo(self.x))).decode()}
            if t == "GetInputList":
                r = {"inputs": [{"inputName": n} for n in {x for v in self.items.values() for x in v}]}
            if t == "GetSceneItemList":
                r = {"sceneItems": [{"sourceName": n} for n in self.items[p["requestData"]["sceneName"]]]}
            if t in ("CreateInput", "CreateSceneItem"):
                self.items[p["requestData"]["sceneName"]].append(p["requestData"].get("inputName") or p["requestData"]["sourceName"])
            if t == "GetMonitorList":
                r = {"monitors": [{"monitorIndex": 1, "monitorName": "VDD"}]}
            await ws.send(json.dumps({"op": 7, "d": {"requestId": p["requestId"], "requestType": t, "requestStatus": {"result": True, "code": 100}, "responseData": r}}))

    async def cambiar(self, escena):
        self.escena = escena
        for c in self.clientes:
            await c.send(json.dumps({"op": 5, "d": {"eventType": "CurrentProgramSceneChanged", "eventData": {"sceneName": escena}}}))


async def hasta(cond, seg=6):
    for _ in range(int(seg / 0.05)):
        if cond():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("no ocurrió a tiempo")


def test_ojo_completo_con_obs(app):
    """OBS en comerciales + movimiento en cámara general -> alerta privada; al volver, la IA cuenta lo que pasó."""
    async def m():
        obs = OBSFalso()
        class Vision:
            configurado, ultimo_error, usos = True, "", {}
            def disponible(self, *_): return True
            async def pedir(self, *a, **k): return None
            async def pedir_json(self, *a, **k):
                assert len(k["imagenes"]) == 3
                return {"evento": "hr", "confianza": 0.9, "descripcion": "La pelota sale del parque"}
        app.llm = app.narrador.llm = Vision()
        pid = app.db.insertar("perfiles_multiview", nombre="P", modo="obs_ws", origen="Multiview", activo=1)
        app.db.insertar("zonas_multiview", perfil_id=pid, nombre="cam_general", x=0, y=0, w=.5, h=1)
        app.db.fijar_ajuste("fps_base", 15); app.db.fijar_ajuste("fps_rafaga", 15)
        app.cargar_perfil_vision()
        async with websockets.serve(obs.atender, "127.0.0.1", 44559):
            tareas = [asyncio.create_task(app.obs.bucle()), asyncio.create_task(app.vigia.bucle())]
            await hasta(lambda: app.obs.conectado and app.vigia.cuadro is not None)
            assert app.obs.escenas == ["Juego", "Comerciales", "Multiview"] and app.turnos.papel_aire == "juego"
            await obs.cambiar("Comerciales")
            await hasta(lambda: app.turnos.papel_aire == "comercial")
            await asyncio.sleep(1)
            for i in range(14):
                obs.x = 40 + i * 30
                await asyncio.sleep(0.07)
            await hasta(lambda: app.propuestas)
            assert app.propuestas[0]["fuera"] and app.sesion.estado["puntos"]["v"] == 0      # no anotó sin permiso
            assert any("no lo vio" in i.texto for i in app.turnos.cola_intercom)
            assert not app.turnos.cola                                                       # nada al aire
            app.resolver_propuesta(True)
            assert app.sesion.estado["puntos"]["v"] == 1 and not app.turnos.cola
            await obs.cambiar("Juego")
            await hasta(lambda: app.turnos.cola)
            assert "durante la pausa" in app.turnos.cola[0].texto and "Yoel Cabrera" in app.turnos.cola[0].texto
            await app.obs.abrir_proyector("Multiview", 1)
            assert obs.pedidos[-1] == ("OpenSourceProjector", {"sourceName": "Multiview", "monitorIndex": 1})
            assert (await app.obs.poner_voz("http://x"))["escenas"] == ["Juego", "Comerciales"]      # Multiview ya la recibe de Juego
            assert (await app.obs.poner_voz("http://x"))["escenas"] == []                            # repetir no la duplica
            assert sum(t == "CreateInput" for t, _ in obs.pedidos) == 1
            for t in tareas:
                t.cancel()
            await asyncio.gather(*tareas, return_exceptions=True)
    asyncio.run(m())


def test_propuesta_vieja_no_duplica(app):
    async def m():
        await app.proponer({"evento": "hr", "confianza": .9, "descripcion": ""}, "movimiento", 2, False, .85, False)
        app.anotar("hr")
        with pytest.raises(ValueError):
            app.resolver_propuesta(True)
        assert app.sesion.estado["puntos"]["v"] == 1
    asyncio.run(m())


def test_movimiento_ignora_corte_de_camara():
    m = Movimiento()
    for _ in range(20):
        m.medir(fondo(), 3)
    assert m.medir(np.full((720, 1280, 3), 255, np.uint8), 3) == 0
    m = Movimiento()
    for _ in range(20):
        m.medir(fondo(100), 3)
    assert m.medir(fondo(260), 3) > 1


def test_papel_de_escena():
    assert [adivinar_papel(e) for e in ("COMERCIALES 1", "Volvemos pronto", "Tabla de posiciones", "Cámara 1")] == ["comercial", "pausa", "grafico", "juego"]


def test_ocr_respeta_lo_manual_y_saltos(app):
    async def m():
        v = app.vigia
        v.zonas = [{"nombre": "zona_marcador_ocr", "campo": "puntos.v", "x": 0, "y": 0, "w": 1, "h": 1}]
        lee = {"n": 2}
        v.lector.numero_estable = lambda campo, img: lee["n"]
        await v._leer_marcador(fondo())
        assert app.sesion.estado["puntos"]["v"] == 0        # recién ajustado a mano
        app.sesion.manual_hasta = 0
        await v._leer_marcador(fondo())
        assert app.sesion.estado["puntos"]["v"] == 2
        lee["n"] = 88
        await v._leer_marcador(fondo())
        assert app.sesion.estado["puntos"]["v"] == 2
    asyncio.run(m())


# ── API ──
@pytest.fixture
def web():
    from narrador import servidor
    for f in config.DATOS.glob("narrador.db*"):
        f.unlink()
    servidor._fallos.clear()
    with TestClient(servidor.api) as c:
        yield c


def test_pin_y_accesos(web):
    for ruta in ("control", "audio", "ojo", "datos/ligas", "ojo/cuadro.jpg"):
        assert web.get("/api/" + ruta).status_code == 401
    assert web.post("/api/comando", json={"texto": "/marcador 9-9"}).status_code == 401
    for _ in range(5):
        assert web.post("/api/entrar", json={"pin": "0"}).status_code == 401
    assert web.post("/api/entrar", json={"pin": "123456"}).status_code == 429


def test_flujo_completo_por_api(web):
    assert web.post("/api/entrar", json={"pin": "123456"}).status_code == 200
    p = lambda r, d=None, m="post": getattr(web, m)("/api/" + r, **({"json": d} if d is not None else {}))
    liga = p("datos/ligas", {"nombre": "Liga X", "deporte": "beisbol"}).json()["id"]
    p("datos/temporadas", {"liga_id": liga, "nombre": "2026"})
    a, b = (p("datos/equipos", {"liga_id": liga, "nombre": n}).json()["id"] for n in ("Toros", "Leones"))
    assert p(f"equipos/{a}/importar", {"texto": "7, Ana Ruiz, SS\n9; Leo Paz; CF\n12 Mia Sosa\n;;"}).json() == {"importados": 3, "errores": ["Línea 4: falta el nombre"]}
    p(f"equipos/{b}/importar", {"texto": "1, Eva Gil, P"})
    g = p("juegos", {"liga_id": liga, "visitante_id": a, "local_id": b}).json()["id"]
    r = web.get(f"/api/juegos/{g}/preparar").json()["roster"]
    al = [{"jugador_id": j["id"], "lado": l, "orden": i + 1, "numero": j["numero"]} for l in "vl" for i, j in enumerate(r[l])]
    assert p(f"juegos/{g}/preparar", {"alineacion": al, "lanzadores": {"l": r["l"][0]["id"]}}, "put").status_code == 200
    assert p("evento", {"tipo": "hr"}).json()["tipo"] == "hr"
    assert p("comando", {"texto": "/evento dp"}).status_code == 400
    ana = r["v"][0]["id"]
    assert p(f"jugadores/{ana}/traspaso", {"equipo_id": b, "numero": "3"}).status_code == 200
    j = web.get(f"/api/publico/jugador/{ana}").json()
    assert [h["equipo"] for h in j["historial"]] == ["Leones", "Toros"] and j["historial"][1]["fecha_baja"]
    assert j["estadisticas"][0]["equipo"] == "Toros" and j["estadisticas"][0]["hr"] == 1    # el jonrón queda con Toros
    assert web.delete(f"/api/datos/jugadores/{ana}").status_code == 409
    s = web.post("/api/reglamentos", data={"liga_id": liga}, files={"archivo": ("r.md", b"Articulo 1. Lluvia\nSe suspende por lluvia.")}).json()
    assert s["articulos"] == 1 and web.get(f"/api/publico/liga/{liga}/reglas?q=lluvia").json()[0]["articulo"] == "Articulo 1"
    assert p("comando", {"texto": "/final"}).status_code == 200
    assert web.get(f"/api/publico/liga/{liga}").json()["tabla"][0] | {"id": 0} == {"id": 0, "nombre": "Toros", "abreviatura": "TOR", "color": "#1f4e9e", "logo_url": None, "g": 1, "p": 0, "dif": 1}


def test_canal_publico_no_filtra_intercom(web):
    web.post("/api/entrar", json={"pin": "123456"})
    from narrador.demo import cargar
    app = web.app.state.app
    web.post(f"/api/juegos/{cargar(app.db)}/cargar")
    with web.websocket_connect("/ws/publico") as ws:
        assert ws.receive_json()["t"] == "juego"
        web.post("/api/comando", json={"texto": "/nota SECRETO del productor"})
        web.post("/api/comando", json={"texto": "/luego corte SECRETO dos"})
        app.turnos.intercom("SECRETO tres")
        web.post("/api/marcador", json={"puntos.v": 1})
        while True:
            m = ws.receive_json()
            assert m["t"] == "juego" and "SECRETO" not in json.dumps(m)
            if m["d"]["estado"]["puntos"]["v"] == 1:
                break
    web.cookies.clear()
    with pytest.raises(Exception):
        with web.websocket_connect("/ws/control") as ws:
            ws.receive_json()


def test_ptt_se_cierra_si_se_cae_la_pantalla(web):
    web.post("/api/entrar", json={"pin": "123456"})
    import time
    motor = web.app.state.app.motor
    with web.websocket_connect("/ws/control", headers={"cookie": f"narrador_control={web.cookies['narrador_control']}"}) as ws:
        ws.send_json({"t": "ptt", "abre": True, "destino": "aire"})
        time.sleep(0.2)
        assert motor.ptt == "aire"
    time.sleep(0.2)
    assert motor.ptt is None


def test_voz_directa_a_obs_sin_intercom(web):
    """La fuente de OBS recibe el AIRE y jamás el intercom; sin configurar ningún dispositivo."""
    from narrador.audio.motor import AIRE, INTERCOM, tono
    motor = web.app.state.app.motor
    assert motor.activo and motor.directo and not motor.suena(INTERCOM)
    with web.websocket_connect("/ws/voz") as ws:
        oir = lambda n: np.abs(np.concatenate([np.frombuffer(ws.receive_bytes(), "<i2") for _ in range(n)])).max()
        assert oir(10) == 0 and motor.ver()["directo"] == 1
        motor.reproducir(INTERCOM, tono(1))
        assert oir(30) == 0
        motor.reproducir(AIRE, tono(1))
        assert oir(40) > 3000
    with pytest.raises(Exception):
        with web.websocket_connect("/ws/voz", headers={"origin": "https://malo.com"}) as ws:
            ws.receive_bytes()

"""Panel en internet: cuentas, permisos por liga y sincronización real entre dos procesos."""
import asyncio
import contextlib
import json
import os
import socket
import subprocess
import sys
import time

import httpx
import pytest

from narrador import config, cuentas, enlace
from narrador.db import Base
from narrador.demo import cargar
from narrador.orquestador import Orquestador

CLAVE = "clave-de-enlace"


@pytest.fixture
def pagina(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        puerto = s.getsockname()[1]
    datos = tmp_path / "web"
    cuentas.guardar(Base(datos / "narrador.db"), {"usuario": "eucar", "nombre": "Eucar", "clave": "clave-del-dueno", "rol": "dueno"})
    env = {**os.environ, "NARRADOR_ROL": "web", "PUERTO": str(puerto), "HOST": "127.0.0.1", "DATOS_DIR": str(datos), "ESPEJO_CLAVE": CLAVE}
    p = subprocess.Popen([sys.executable, "-m", "narrador"], env=env, cwd=config.RAIZ)
    url = f"http://127.0.0.1:{puerto}"
    try:
        for _ in range(80):
            with contextlib.suppress(httpx.HTTPError):
                if httpx.get(url + "/salud").json()["rol"] == "web":
                    break
            time.sleep(0.15)
        yield url
    finally:
        p.terminate()
        p.wait(10)


def entrar(url, usuario, clave):
    c = httpx.Client(base_url=url + "/api/", timeout=20)
    r = c.post("entrar", json={"usuario": usuario, "clave": clave})
    c.codigo = r.status_code
    return c


def test_cuentas_y_permisos(pagina):
    assert httpx.get(pagina + "/api/datos/ligas").status_code == 401
    assert entrar(pagina, "eucar", "mala").codigo == 401 and entrar(pagina, "nadie", "mala").codigo == 401
    d = entrar(pagina, "Eucar", "clave-del-dueno")
    assert d.codigo == 200 and d.get("control").status_code == 404 and d.post("comando", json={"texto": "/pausa"}).status_code == 404
    ids = {}
    for n in ("Uno", "Dos"):
        l = d.post("datos/ligas", json={"nombre": n, "deporte": "beisbol"}).json()["id"]
        d.post("datos/temporadas", json={"liga_id": l, "nombre": "T"})
        eq = [d.post("datos/equipos", json={"liga_id": l, "nombre": f"{n}{x}"}).json()["id"] for x in "AB"]
        for e in eq:
            d.post(f"equipos/{e}/importar", json={"texto": f"1, Jugador{e}, P\n2, Otro{e}"})
        g = d.post("juegos", json={"liga_id": l, "visitante_id": eq[0], "local_id": eq[1], "fecha": "2099-01-01"}).json()["id"]
        per = d.post("datos/personal", json={"liga_id": l, "nombre": "Ump", "rol": "umpire"}).json()["id"]
        jug = d.get(f"datos/jugadores?liga_id={l}").json()[0]["id"]
        reg = d.post("reglamentos", data={"liga_id": l}, files={"archivo": ("r.md", b"Articulo 1. Lluvia\nLlueve.")}).json()["id"]
        ids[n] = dict(l=l, e=eq[0], e2=eq[1], g=g, p=per, j=jug, r=reg)
    a, b = ids["Uno"], ids["Dos"]
    assert d.post("usuarios", json={"usuario": "ana", "nombre": "Ana", "clave": "corta", "rol": "liga"}).status_code == 400
    uid = d.post("usuarios", json={"usuario": "ana", "nombre": "Ana", "clave": "clave-de-ana", "rol": "liga", "ligas": [a["l"]]}).json()["id"]
    u = entrar(pagina, "ana", "clave-de-ana")
    assert [x["nombre"] for x in u.get("datos/ligas").json()] == ["Uno"]

    def intentos(x):
        yield u.get(f"datos/equipos?liga_id={x['l']}")
        yield u.get(f"juegos?liga_id={x['l']}")
        yield u.get(f"reglamentos?liga_id={x['l']}")
        yield u.get(f"juegos/{x['g']}/preparar")
        yield u.get(f"juegos/{x['g']}/fechas-libres")
        yield u.put(f"datos/ligas/{x['l']}", json={"descripcion": "x"})
        yield u.put(f"datos/equipos/{x['e']}", json={"ciudad": "x"})
        yield u.put(f"datos/jugadores/{x['j']}", json={"apodo": "x"})
        yield u.put(f"datos/personal/{x['p']}", json={"notas": "x"})
        yield u.post("datos/jugadores", json={"nombre": "Nuevo", "equipo_id": x["e"]})
        yield u.post(f"equipos/{x['e']}/importar", json={"texto": "9, Pepe Luna"})
        yield u.post(f"jugadores/{x['j']}/traspaso", json={"liga_id": x["l"], "equipo_id": "", "fecha": "2099-01-01"})
        yield u.put(f"juegos/{x['g']}", json={"hora": "15:00"})
        yield u.put(f"juegos/{x['g']}/preparar", json={"alineacion": []})
        yield u.put(f"juegos/{x['g']}/resultado", json={"v": 3, "l": 1})
        yield u.post("reglamentos", data={"liga_id": x["l"]}, files={"archivo": ("r.md", b"Articulo 2. X\ny")})
        yield u.delete(f"reglamentos/{x['r']}")
        yield u.post(f"ligas/{x['l']}/calendario/proponer", json={"config": {"inicio": "2099-02-01", "dias": {"5": ["15:00"]}}})
    assert [r.status_code for r in intentos(a)] == [200] * 18
    assert [r.status_code for r in intentos(b)] == [403] * 18
    # mezclas y rutas de dueño
    assert u.put(f"datos/equipos/{a['e']}", json={"liga_id": b["l"]}).status_code == 403
    assert u.post(f"jugadores/{a['j']}/traspaso", json={"equipo_id": b["e"]}).status_code == 403
    assert u.put(f"juegos/{a['g']}/preparar", json={"alineacion": [{"jugador_id": b["j"], "lado": "v"}]}).status_code == 400
    assert u.post("juegos", json={"liga_id": a["l"], "visitante_id": a["e"], "local_id": b["e"]}).status_code == 400
    for r in (u.post("datos/ligas", json={"nombre": "Z", "deporte": "beisbol"}), u.delete(f"datos/ligas/{a['l']}"), u.get("usuarios"), u.get("datos/jugadores"),
              u.get("juegos"), u.post("usuarios", json={}), u.put(f"usuarios/{uid}", json={"rol": "dueno"})):
        assert r.status_code == 403
    assert u.get("enlace/catalogo").status_code == 404 and u.post("enlace/vivo", json={"juego": None}).status_code == 404
    # otro sitio no puede usar la sesión
    assert u.put(f"datos/equipos/{a['e']}", json={"ciudad": "x"}, headers={"Origin": "https://malo.com"}).status_code == 403
    # cambiar la contraseña o quitar el acceso cierra la sesión
    assert u.post("mi-clave", json={"actual": "no", "nueva": "otra-clave-1"}).status_code == 400
    assert u.post("mi-clave", json={"actual": "clave-de-ana", "nueva": "otra-clave-1"}).status_code == 200
    assert u.get("datos/ligas").status_code == 401
    u = entrar(pagina, "ana", "otra-clave-1")
    d.put(f"usuarios/{uid}", json={"activo": False})
    assert u.get("datos/ligas").status_code == 401
    assert d.put("usuarios/1", json={"activo": False}).status_code == 400       # siempre queda un dueño
    for _ in range(5):
        entrar(pagina, "ana", "x")
    assert entrar(pagina, "ana", "x").codigo == 429


def filas(db, t):
    return db.todos(f"SELECT * FROM {t} ORDER BY 1, 2, 3")


def test_pc_e_internet_se_sincronizan(pagina, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ESPEJO_URL", pagina)
    monkeypatch.setattr(config, "ESPEJO_CLAVE", CLAVE)
    monkeypatch.setattr(config, "DATOS", tmp_path / "pc")
    db = Base(tmp_path / "pc" / "narrador.db")
    juego = cargar(db)
    db.insertar("apuntes", texto="PRIVADA", juego_id=juego)
    d = entrar(pagina, "eucar", "clave-del-dueno")

    async def m():
        await enlace.primera_vez(db, pagina, CLAVE, "subir")        # siembra la página vacía
        app = Orquestador(db)
        app.enlace = enlace.Enlace(app)
        app.cargar_juego(juego)
        liga = app.sesion.juego["liga_id"]
        async with enlace.cliente() as c:
            async def sinc():
                await app.enlace.sincronizar(c, bajar=True)
            await sinc()
            assert db.todos("SELECT * FROM juegos_pendientes") == []
            # 1. la PC transmite -> internet
            app.anotar("hr")
            await sinc()
            j = d.get(f"publico/juego/{juego}").json()
            assert j["puntos_v"] == 1 and j["jugadas"][0]["nombre"] == "Jonrón"
            # 2. internet cambia nombres, roster y calendario -> la PC
            eq = d.get(f"datos/equipos?liga_id={liga}").json()
            d.put(f"datos/equipos/{eq[0]['id']}", json={"nombre": "Marlines Nuevos"})
            jug = d.get(f"datos/jugadores?liga_id={liga}").json()[0]
            otro = next(e["id"] for e in eq if e["id"] != jug["equipo_id"])
            assert d.post(f"jugadores/{jug['id']}/traspaso", json={"equipo_id": otro, "numero": "77"}).status_code == 200
            nuevo = d.post("juegos", json={"liga_id": liga, "visitante_id": eq[0]["id"], "local_id": eq[1]["id"], "fecha": "2099-05-01", "hora": "15:00"}).json()["id"]
            d.put(f"juegos/{nuevo}/preparar", json={"alineacion": [{"jugador_id": jug["id"], "lado": "v", "orden": 1}]})
            await sinc()
            assert "Marlines Nuevos" in app.sesion.marcador_texto() and app.sesion.estado["puntos"]["v"] == 1
            assert db.uno("SELECT COUNT(*) AS n FROM jugador_equipo_historial WHERE jugador_id=?", jug["id"])["n"] >= 2
            assert db.uno("SELECT orden FROM alineaciones WHERE juego_id=?", nuevo)["orden"] == 1
            # 3. la PC sin internet sigue anotando, y mientras tanto en internet borran y rehacen ese calendario
            app.cargar_juego(nuevo)
            app.anotar("hr")
            assert d.delete(f"juegos/{nuevo}").status_code == 200
            igual = d.post("juegos", json={"liga_id": liga, "visitante_id": eq[1]["id"], "local_id": eq[0]["id"], "fecha": "2099-06-01"}).json()["id"]
            assert igual == nuevo                                   # SQLite reutiliza el número: el caso peligroso
            await sinc()
            await sinc()
            gid = app.sesion.juego["id"]
            assert gid != nuevo and d.get(f"publico/juego/{gid}").json()["puntos_v"] == 1
            assert d.get(f"publico/juego/{nuevo}").json()["estado"] == "programado"
            assert db.uno("SELECT fecha FROM juegos WHERE id=?", nuevo)["fecha"] == "2099-06-01"
            app.anotar("k")
            await sinc()
            assert len(d.get(f"publico/juego/{gid}").json()["jugadas"]) == 2
            # 4. un cambio hecho en el panel de la PC pasa por internet y vuelve
            cod, _ = await app.enlace.reenviar("PUT", f"/api/datos/ligas/{liga}", "", "application/json", json.dumps({"descripcion": "Desde la PC"}).encode())
            assert cod == 200 and db.uno("SELECT descripcion FROM ligas WHERE id=?", liga)["descripcion"] == "Desde la PC"
            # 5. reglamento reemplazado con números reutilizados
            r = db.uno("SELECT id FROM reglamentos")["id"]
            d.delete(f"reglamentos/{r}")
            d.post("reglamentos", data={"liga_id": liga}, files={"archivo": ("n.md", "Artículo 1. Mascotas\nNo se admiten iguanas.".encode())})
            await sinc()
            from narrador.cerebro import reglas
            assert reglas.buscar(db, liga, "iguanas") and not reglas.buscar(db, liga, "nocaut")
        # 6. todo igual en ambos lados, y nada privado afuera
        web = Base(tmp_path / "web" / "narrador.db")
        for t in enlace.CATALOGO:
            assert filas(db, t) == filas(web, t), t
        assert "PRIVADA" not in json.dumps(web.todos("SELECT * FROM apuntes"))
        # 7. otra PC se conecta y toma lo de internet, con copia de lo suyo
        db2 = Base(tmp_path / "pc" / "otra.db")
        cargar(db2)
        assert await enlace.primera_vez(db2, pagina, CLAVE, "bajar")
        for t in (*enlace.CATALOGO, "eventos"):
            assert len(filas(db2, t)) == len(filas(web, t)), t
        assert list((tmp_path / "pc").glob("copia-antes*"))
        with pytest.raises(Exception):
            db2.ejecutar("DELETE FROM jugador_equipo_historial")    # los candados del historial siguen puestos
    asyncio.run(m())


def test_entrar_en_la_pc_con_la_cuenta(pagina, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from narrador import asistente, servidor
    monkeypatch.setattr(config, "SERVIDOR", pagina)
    monkeypatch.setattr(config, "ESPEJO_URL", "")
    monkeypatch.setattr(config, "ESPEJO_CLAVE", "")
    monkeypatch.setattr(config, "DATOS", tmp_path / "pc")
    monkeypatch.setattr(asistente, "ENV", tmp_path / ".env")
    servidor._fallos.clear()
    cargar(Base(tmp_path / "pc" / "narrador.db"))
    d = entrar(pagina, "eucar", "clave-del-dueno")
    d.post("usuarios", json={"usuario": "ana", "nombre": "Ana", "clave": "clave-de-ana", "rol": "liga"})
    cuenta = {"usuario": "Eucar", "clave": "clave-del-dueno"}
    with TestClient(servidor.api) as c:
        assert c.post("/api/entrar", json={"usuario": "eucar", "clave": "mala"}).status_code == 401
        assert c.post("/api/entrar", json={"usuario": "ana", "clave": "clave-de-ana"}).status_code == 403
        assert c.get("/api/control").status_code == 401 and c.post("/api/enlazar", json={"accion": "bajar"}).status_code == 401
        assert c.post("/api/entrar", json=cuenta).status_code == 200
        assert c.get("/api/acceso").json()["decidir"] == {"aqui": ["Liga de Ensayo"], "alla": 0}
        assert c.app.state.app.enlace is None                       # nada se mueve hasta que la persona decide
        assert c.post("/api/enlazar", json={"accion": "subir"}).status_code == 200
        assert [l["nombre"] for l in d.get("datos/ligas").json()] == ["Liga de Ensayo"]
        assert c.get("/api/acceso").json()["enlazada"] and "ESPEJO_CLAVE=" in (tmp_path / ".env").read_text()
        assert c.put("/api/datos/ligas/1", json={"descripcion": "Cambiada"}).status_code == 200
        assert d.get("datos/ligas").json()[0]["descripcion"] == "Cambiada"
        c.cookies.clear()                                           # después, la misma cuenta sirve sin internet
        monkeypatch.setattr(config, "ESPEJO_URL", "http://127.0.0.1:9")
        assert c.post("/api/entrar", json=cuenta).status_code == 200
        c.cookies.clear()
        assert c.post("/api/entrar", json={"usuario": "eucar", "clave": "otra"}).status_code == 503
        monkeypatch.setattr(config, "ESPEJO_URL", pagina)
        llave = config.ESPEJO_CLAVE
        ver = lambda: httpx.get(pagina + "/api/enlace/estado", headers={"Authorization": f"Bearer {llave}"}).status_code
        assert ver() == 200
        d.delete(f"dispositivos/{d.get('dispositivos').json()[0]['id']}")
        assert ver() == 404                                         # PC quitada: su llave ya no sirve


def test_sin_internet_avisa_y_no_rompe(app, monkeypatch):
    monkeypatch.setattr(config, "ESPEJO_URL", "http://127.0.0.1:9")
    e = enlace.Enlace(app)
    cod, cuerpo = asyncio.run(e.reenviar("POST", "/api/datos/ligas", "", "application/json", b"{}"))
    assert cod == 503 and "sin internet" in cuerpo.decode()
    app.sesion.evento("hr")
    assert e.ver()["pendientes"] == 1

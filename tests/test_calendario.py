"""Calendario, logos y alta de liga."""
import collections
import itertools
from datetime import date

import pytest

from narrador import calendario as C
from test_sistema import web  # noqa: F401

CONF = {"inicio": "2027-01-09", "dias": {"5": ["15:00", "17:00"], "6": ["10:00"]}, "canchas": ["Play A"], "vueltas": 2}


@pytest.mark.parametrize("n,vueltas", [(2, 1), (4, 2), (5, 2), (6, 3), (7, 1), (10, 2)])
def test_todos_contra_todos(n, vueltas):
    r = C.generar(list(range(1, n + 1)), {**CONF, "vueltas": vueltas})
    js = r["juegos"]
    parejas = collections.Counter(frozenset((j["visitante_id"], j["local_id"])) for j in js)
    assert set(parejas) == {frozenset(p) for p in itertools.combinations(range(1, n + 1), 2)} and set(parejas.values()) == {vueltas}
    assert len({(j["fecha"], j["hora"], j["estadio"]) for j in js}) == len(js)              # nunca dos juegos en la misma cancha
    por_dia = collections.Counter((j["fecha"], e) for j in js for e in (j["visitante_id"], j["local_id"]))
    assert max(por_dia.values()) == 1                                                        # nadie juega dos veces el mismo día
    assert all(abs(b["visita"] - b["local"]) <= vueltas for b in r["balance"].values())
    assert all(date.fromisoformat(j["fecha"]).weekday() in (5, 6) for j in js)
    for e in range(1, n + 1):
        jornadas = [j["jornada"] for j in js if e in (j["visitante_id"], j["local_id"])]
        assert jornadas == sorted(jornadas)


def test_respeta_feriados_limite_y_ocupados():
    ocupado = {"fecha": "2027-01-09", "hora": "15:00", "estadio": "play a", "visitante_id": 98, "local_id": 99}
    r = C.generar([1, 2, 3, 4], {**CONF, "saltar": ["2027-01-10"], "max_semana": 1, "fin": "2027-01-20"}, [ocupado])
    assert not any(j["fecha"] == "2027-01-10" or (j["fecha"], j["hora"]) == ("2027-01-09", "15:00") for j in r["juegos"])
    semanas = collections.Counter((date.fromisoformat(j["fecha"]).isocalendar()[1], e) for j in r["juegos"] for e in (j["visitante_id"], j["local_id"]))
    assert max(semanas.values()) == 1 and any("fecha límite" in a for a in r["avisos"])
    with pytest.raises(ValueError):
        C.generar([1, 2], {**CONF, "dias": {}})


def test_alta_de_liga_y_calendario(web):  # noqa: F811
    web.post("/api/entrar", json={"pin": "123456"})
    p = lambda r, d=None, m="post": getattr(web, m)("/api/" + r, **({"json": d} if d is not None else {}))
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 50
    logo = web.post("/api/imagenes", files={"archivo": ("a.exe", png)}).json()["url"]
    assert web.get(logo).content == png
    assert web.post("/api/imagenes", files={"archivo": ("a.png", b"<svg onload=alert(1)>")}).status_code == 400
    lid = p("datos/ligas", {"nombre": "Voli", "deporte": "generico", "logo_url": logo, "reglas_json": {"deporte_nombre": "Voleibol", "periodo_nombre": "set"}}).json()["id"]
    assert p("datos/equipos", {"liga_id": lid, "nombre": "Malo", "logo_url": "https://x/y.png"}).status_code == 400
    p("datos/temporadas", {"liga_id": lid, "nombre": "2027"})
    eq = [p("datos/equipos", {"liga_id": lid, "nombre": n}).json()["id"] for n in ("A1", "B1", "C1", "D1")]
    assert p(f"equipos/{eq[0]}/importar", {"texto": "Número\tNombre\n7\tAna Ruiz\tLíbero\nLeo Paz, 9\n#12 Mía Sosa\nEva Gil"}).json() == {"importados": 4, "errores": []}
    assert [(j["numero"], j["nombre"]) for j in web.get(f"/api/publico/equipo/{eq[0]}").json()["roster"]] == [(None, "Eva Gil"), ("7", "Ana Ruiz"), ("9", "Leo Paz"), ("12", "Mía Sosa")]
    conf = {**CONF, "inicio": "2099-01-03"}
    r = p(f"ligas/{lid}/calendario/proponer", {"config": conf}).json()
    assert len(r["juegos"]) == 12 and web.get(f"/api/juegos?liga_id={lid}").json() == []       # proponer no guarda
    assert p(f"ligas/{lid}/calendario", r).json() == {"guardados": 12}
    js = web.get(f"/api/juegos?liga_id={lid}").json()[::-1]
    pub = web.get(f"/api/publico/liga/{lid}").json()
    assert pub["deporte_nombre"] == "Voleibol" and [j["id"] for j in pub["proximos"]] == [j["id"] for j in js]
    # lluvia: suspender, buscar fecha y reponer
    g = js[0]
    assert p(f"juegos/{g['id']}", {"estado": "suspendido"}, "put").status_code == 200
    libres = web.get(f"/api/juegos/{g['id']}/fechas-libres").json()
    assert len(libres) == 6 and p(f"juegos/{g['id']}", {**libres[0], "estado": "programado"}, "put").json()["avisos"] == []
    otro = next(j for j in js[1:] if j["fecha"] != g["fecha"])
    assert p(f"juegos/{otro['id']}", {"fecha": js[1]["fecha"]}, "put").json()["avisos"]
    # rehacer no toca lo jugado
    p(f"juegos/{g['id']}/cargar"); p("comando", {"texto": "/evento punto local"}); p("comando", {"texto": "/final"})
    assert "Set 1" in web.get("/api/control").json()["juego"]["situacion"]
    assert p(f"juegos/{g['id']}", {"fecha": "2099-02-01"}, "put").status_code == 400
    r2 = p(f"ligas/{lid}/calendario/proponer", {"config": conf, "reemplazar": True, "semilla": 5}).json()
    p(f"ligas/{lid}/calendario", {**r2, "reemplazar": True})
    assert len(web.get(f"/api/juegos?liga_id={lid}").json()) == 13

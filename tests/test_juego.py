"""Marcador, historial, reglas y anti-alucinación."""
import asyncio
import json
import sqlite3

import pytest

from narrador.cerebro import fichas, reglas
from narrador.cerebro.comandos import desde_voz
from narrador.cerebro.verificador import numeros, ofensivo, para_voz, verificar
from narrador.deportes import Baloncesto, Beisbol
from narrador.sesion import ErrorJuego


def jugar(dep, e, *tipos):
    for t in tipos:
        e = dep.aplicar(e, t).estado
    return e


def test_bases_llenas_y_boleto_fuerza_carrera():
    d = Beisbol()
    e = jugar(d, d.inicial(), "bb", "bb", "bb")
    assert e["bases"] == [-1, -1, -1] and e["puntos"]["v"] == 0
    assert jugar(d, e, "bb")["puntos"]["v"] == 1
    assert jugar(d, e, "hr")["puntos"]["v"] == 4


def test_tres_strikes_y_cambio_de_entrada():
    d = Beisbol()
    r = d.aplicar(jugar(d, d.inicial(), "strike", "foul", "foul"), "strike")
    assert r.tipo == "k" and r.estado["outs"] == 1 and r.estado["strikes"] == 0
    r = d.aplicar(jugar(d, r.estado, "out"), "out")
    assert r.cambio_periodo and r.estado["mitad"] == "baja" and r.estado["periodo"] == 1
    e = jugar(d, r.estado, "out", "out", "out")
    assert (e["mitad"], e["periodo"]) == ("alta", 2) and e["linea"] == {"v": [0, 0], "l": [0]}


def test_jugadas_imposibles():
    d = Beisbol()
    for t in ("dp", "robo", "sf"):
        with pytest.raises(ValueError):
            d.aplicar(d.inicial(), t)


def test_nocaut_solo_si_la_liga_lo_tiene():
    base = {**Beisbol().inicial(), "periodo": 5, "mitad": "baja", "puntos": {"v": 0, "l": 9}, "linea": {"v": [0] * 5, "l": [9, 0, 0, 0, 0]}}
    assert any("nocaut" in a for a in Beisbol({"nocaut": [{"desde": 5, "diferencia": 10}]}).aplicar(base, "hr").avisos)
    assert not any("nocaut" in a for a in Beisbol().aplicar(base, "hr").avisos)


def test_baloncesto():
    d = Baloncesto()
    r = d.aplicar(d.inicial(), "p3", lado="l")
    assert r.estado["puntos"] == {"v": 0, "l": 3}
    with pytest.raises(ValueError):
        d.aplicar(d.inicial(), "p2")


def test_evento_corrige_turno_y_deshacer(app):
    s = app.sesion
    r, ev = s.evento("hr", jugador_id=s.buscar_jugador("Quezada")["jugador_id"])
    assert s.nombre(ev["jugador_id"]) == "Rafael Quezada" and s.bateador()["nombre"] == "Junior Batista"
    s.deshacer()
    assert s.estado["puntos"]["v"] == 0 and s.bateador()["nombre"] == "Yoel Cabrera"
    assert fichas.estadisticas(app.db, ev["jugador_id"], juego_id=s.juego["id"]) == {}


def test_error_se_carga_al_equipo_a_la_defensiva(app):
    s = app.sesion
    s.evento("h3")
    s.evento("error")
    assert s.estado["errores"] == {"v": 0, "l": 1} and s.estado["puntos"]["v"] == 1
    ev = s.ultimo_evento()
    assert "impulsadas" not in json.loads(ev["datos_json"])


def test_correcciones(app):
    async def m():
        c = app.comandos
        await c.ejecutar("sencillo de Cabrera")
        await c.ejecutar("/corregir no fue hit, fue error")
        assert app.sesion.ultimo_evento()["tipo"] == "error" and app.sesion.estado["hits"]["v"] == 0
        await c.ejecutar("/corregir van dos outs")
        assert app.sesion.estado["outs"] == 2
        await c.ejecutar("/corregir el conteo es tres y dos")
        assert (app.sesion.estado["bolas"], app.sesion.estado["strikes"]) == (3, 2)
        await c.ejecutar("/corregir el juego está 4 a 1 a favor de los Marlines del Sur")
        assert app.sesion.estado["puntos"] == {"v": 1, "l": 4}
        await c.ejecutar("/corregir el bateador es Mateo")
        assert app.sesion.bateador()["nombre"] == "Luis Mateo"
        await c.ejecutar("/evento hr")
        await c.ejecutar("/corregir no fue Mateo, fue Quezada")
        assert app.sesion.nombre(app.sesion.ultimo_evento()["jugador_id"]) == "Rafael Quezada"
        assert app.sesion.estado["puntos"]["v"] == 3     # la carrera no se contó dos veces
        assert app.db.uno("SELECT COUNT(*) AS n FROM correcciones_log")["n"] == 6
        antes = json.dumps(app.sesion.estado)
        with pytest.raises(ErrorJuego):
            await c.ejecutar("/corregir fue doble matanza")
        assert json.dumps(app.sesion.estado) == antes
    asyncio.run(m())


@pytest.mark.parametrize("dicho,comando", [
    ("Jonrón de Pérez.", "/evento hr perez"), ("anota un ponche", "/evento k"), ("robo de base", "/evento robo"),
    ("Doble matanza", "/evento dp"), ("saluda a Doña Tata", "/saludo Doña Tata"), ("marcador 3 a 2", "/marcador 3 a 2"),
    ("después del corte di que hay rifa", "/luego corte hay rifa"), ("¿Qué dice la regla sobre lluvia?", "/regla lluvia"),
    ("di que esto está bueno", "/di esto está bueno"), ("pausa", "/pausa"), ("me duele la cabeza", None)])
def test_voz_a_comando(dicho, comando):
    assert desde_voz(dicho, Beisbol()) == comando


def test_historial_sobrevive_al_traspaso(app):
    db = app.db
    j = db.uno("SELECT * FROM jugador_equipo_historial WHERE fecha_baja IS NULL LIMIT 1")
    for sql in ("DELETE FROM jugador_equipo_historial WHERE id=?", "UPDATE jugador_equipo_historial SET equipo_id=2 WHERE id=?"):
        with pytest.raises(sqlite3.IntegrityError):
            db.ejecutar(sql, j["id"])
    with pytest.raises(sqlite3.IntegrityError):         # dos equipos vigentes en la misma liga
        db.insertar("jugador_equipo_historial", jugador_id=j["jugador_id"], liga_id=j["liga_id"], equipo_id=2, fecha_alta="2026-05-01")
    with pytest.raises(sqlite3.IntegrityError):
        db.ejecutar("DELETE FROM jugadores WHERE id=?", j["jugador_id"])


# ── anti-alucinación ──
def test_numeros_en_palabras():
    assert numeros("trescientos doce y treinta y dos, un hit, 007") == {"312", "32", "7"}
    assert numeros("en la quinta entrada") == {"5"} and numeros("corre a primera") == set()


HECHOS = "Bateador: Luis Mateo, número 24. Promedio de .312 con 20 hits en 64 turnos. Marcador: Toros 3, Leones 2."


@pytest.mark.parametrize("texto,pasa", [
    ("¡Viene Luis Mateo con trescientos doce de promedio!", True), ("¡Esto está más bueno que un sancocho!", True),
    ("Mateo lleva 25 hits", False), ("Mateo batea cuatrocientos", False), ("Mateo viene en racha", False),
    ("Ese récord no se rompe", False), ("Le batea duro a Pedro Martínez", False), ("Según el artículo 24 del reglamento", False),
    ("Es su quinto jonrón", False)])
def test_verificador(texto, pasa):
    assert (not verificar(texto, HECHOS)) == pasa


def test_tacto():
    assert ofensivo("Ese umpire está ciego") and not ofensivo("Con todo respeto al umpire")


def test_para_voz_no_daña_telefonos():
    assert para_voz("Van 3-2, promedio .312") == "Van 3 a 2, promedio 312"
    assert para_voz("Llame al 809-555-1234") == "Llame al 809-555-1234"
    assert para_voz("por diez (10) carreras") == "por diez carreras"


def test_ia_mentirosa_no_llega_al_aire(app):
    class Falsa:
        configurado, ultimo_error, usos = True, "", {}
        def disponible(self, *_): return True
        async def pedir(self, *a, **k): return "¡Mateo conecta su jonrón número 48 y rompe el récord!"
    app.narrador.llm = Falsa()
    asyncio.run(app.narrador.saludo("Doña Tata"))
    assert "48" not in app.turnos.cola[-1].texto and "Doña Tata" in app.turnos.cola[-1].texto
    assert "sin respaldo" in app.narrador.rechazos[0]["motivo"]


# ── reglamento ──
def test_reglas(app):
    liga = app.sesion.juego["liga_id"]
    b = lambda q: (reglas.buscar(app.db, liga, q) or [{"articulo": None}])[0]["articulo"]
    assert b("¿qué pasa si llueve? lluvia") == "Artículo 5" and b("diferencia de carreras") == "Artículo 2"
    assert b("artículo 4") == "Artículo 4" and b("criptomonedas") is None
    t = app.narrador.senalar("protesta")
    dicho = app.turnos.cola[-1].texto
    assert t["articulo"] in dicho and "Ramón Encarnación" in dicho and "antes del siguiente lanzamiento" in dicho
    with pytest.raises(ValueError):
        app.narrador.senalar("criptomonedas")


def test_reglas_pdf_docx():
    import io
    from docx import Document
    d = Document()
    d.add_paragraph("Regla 5.09 Out por regla")
    d.add_paragraph("El bateador es out cuando ocurra tal cosa.")
    b = io.BytesIO(); d.save(b)
    t = reglas.trocear(reglas.extraer("x.docx", b.getvalue()))
    assert t[0]["articulo"] == "Regla 5.09" and "bateador" in t[0]["texto"]
    with pytest.raises(ValueError):
        reglas.extraer("x.exe", b"")

"""Liga ficticia para ensayar. Todos los nombres y números son inventados."""
from __future__ import annotations

import json

from . import config
from .cerebro import reglas
from .db import Base
from .sesion import hoy

REGLAMENTO = """# Reglamento de la Liga de Ensayo (ejemplo ficticio)

Artículo 1. Duración del juego
Los juegos serán de siete (7) entradas. Si hay empate se jugarán entradas adicionales.

Artículo 2. Nocaut
El juego terminará por nocaut cuando un equipo aventaje al otro por diez (10) o más carreras al completarse la quinta entrada.

Artículo 3. Tiempo de espera
Se concederán quince (15) minutos de espera al equipo que no esté completo a la hora fijada. Vencido ese plazo se confiscará el juego.

Artículo 4. Protestas
Toda protesta deberá anunciarse al umpire principal en el momento de la jugada y antes del siguiente lanzamiento. Las decisiones de apreciación no se protestan.

Artículo 5. Lluvia
Un juego suspendido por lluvia será oficial si se completaron cinco (5) entradas.

Artículo 6. Refuerzos
Cada equipo podrá inscribir hasta tres (3) refuerzos antes de la segunda vuelta. El refuerzo debe estar inscrito cuarenta y ocho (48) horas antes de jugar.
"""
EQUIPOS = [
    ("Guaraguaos de la Loma", "GUA", "#0f6b4f", [
        ("7", "Yoel Cabrera", "Jardinero central"), ("2", "Wander Peralta", "Segunda base"), ("24", "Luis Mateo", "Jardinero derecho"),
        ("33", "Rafael Quezada", "Primera base"), ("10", "Junior Batista", "Tercera base"), ("15", "Elvis Tavárez", "Receptor"),
        ("5", "Kelvin Rosario", "Campo corto"), ("18", "Miguel Santana", "Jardinero izquierdo"), ("44", "Domingo Reyes", "Designado"),
        ("21", "Francis Ureña", "Lanzador")]),
    ("Marlines del Sur", "MAR", "#a8321f", [
        ("1", "Héctor Lora", "Campo corto"), ("9", "Starlin Medina", "Jardinero central"), ("27", "Víctor Abreu", "Tercera base"),
        ("40", "Nelson Guerrero", "Primera base"), ("12", "Ángel Florián", "Receptor"), ("8", "Jhonny Paredes", "Jardinero derecho"),
        ("3", "Emilio Castro", "Segunda base"), ("16", "Randy Marte", "Jardinero izquierdo"), ("20", "Óscar Valdez", "Designado"),
        ("35", "Pedro Luis Arias", "Lanzador")]),
]


def cargar(db: Base | None = None) -> int:
    db = db or Base(config.DATOS / "narrador.db")
    f = db.uno("SELECT id FROM ligas WHERE nombre='Liga de Ensayo'")
    if f:
        print("La liga de ejemplo ya estaba cargada.")
        return db.uno("SELECT id FROM juegos WHERE liga_id=? ORDER BY id DESC LIMIT 1", f["id"])["id"]
    with db.transaccion():
        liga = db.insertar("ligas", nombre="Liga de Ensayo", deporte="softbol", pais="República Dominicana", descripcion="Datos ficticios para ensayar",
                           reglas_json=json.dumps({"entradas": 7, "nocaut": [{"desde": 5, "diferencia": 10}]}))
        pasada = db.insertar("temporadas", liga_id=liga, nombre="Temporada anterior", activa=0)
        temp = db.insertar("temporadas", liga_id=liga, nombre="Temporada actual", activa=1)
        ids, roster = [], []
        for i, (nombre, abr, color, jugadores) in enumerate(EQUIPOS):
            e = db.insertar("equipos", liga_id=liga, nombre=nombre, abreviatura=abr, color=color)
            ids.append(e)
            for orden, (num, jug, pos) in enumerate(jugadores, 1):
                j = db.insertar("jugadores", nombre=jug, posicion=pos)
                db.insertar("jugador_equipo_historial", jugador_id=j, liga_id=liga, equipo_id=e, temporada_id=temp, numero=num, fecha_alta="2026-01-15")
                roster.append(("vl"[i], j, orden if orden <= 9 else None, pos, num))
                if orden <= 9:
                    vb, h = 40 + 3 * orden + 5 * i, 11 + (orden * 5 + i * 3) % 12
                    db.insertar("estadisticas_previas", jugador_id=j, temporada_id=temp, equipo_id=e, fuente="ejemplo",
                                datos_json=json.dumps({"vb": vb, "h": h, "hr": (orden * 7 + i) % 5, "ci": 6 + orden}))
        # Un jugador con pasado en el otro equipo, para ver el historial
        mateo = db.uno("SELECT id FROM jugadores WHERE nombre='Luis Mateo'")["id"]
        db.insertar("jugador_equipo_historial", jugador_id=mateo, liga_id=liga, equipo_id=ids[1], temporada_id=pasada, numero="11",
                    fecha_alta="2025-01-20", fecha_baja="2025-12-10", tipo="alta", notas="Traspaso al terminar la temporada")
        db.insertar("estadisticas_previas", jugador_id=mateo, temporada_id=pasada, equipo_id=ids[1], datos_json=json.dumps({"vb": 71, "h": 22, "hr": 4, "ci": 17}), fuente="ejemplo")
        ump = db.insertar("personal", liga_id=liga, nombre="Ramón Encarnación", rol="umpire")
        ano = db.insertar("personal", liga_id=liga, nombre="Carmen Pichardo", rol="anotador")
        for p, t in (("Colmado El Buen Precio", "Colmado El Buen Precio: frío, fiado y al doblar de la esquina. Llame y se lo llevan."),
                     ("Ferretería La Tuerca", "Ferretería La Tuerca, donde siempre aparece la pieza que usted anda buscando.")):
            db.insertar("comerciales", liga_id=liga, patrocinador=p, texto=t)
        juego = db.insertar("juegos", liga_id=liga, temporada_id=temp, deporte="softbol", visitante_id=ids[0], local_id=ids[1], fecha=hoy(), estadio="Estadio de Ensayo")
        for lado, j, orden, pos, num in roster:
            db.insertar("alineaciones", juego_id=juego, lado=lado, jugador_id=j, orden=orden, posicion=pos, numero=num)
        db.insertar("juego_personal", juego_id=juego, personal_id=ump, funcion="principal")
        db.insertar("juego_personal", juego_id=juego, personal_id=ano, funcion="anotador")
    reglas.cargar(db, liga, "Reglamento de ejemplo", "reglamento-ejemplo.md", REGLAMENTO.encode())
    print("Liga de ejemplo lista: Guaraguaos de la Loma contra Marlines del Sur.")
    return juego

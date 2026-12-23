"""El narrador principal. Cada jugada sale en dos golpes:
  1) grito inmediato con plantilla y datos confirmados (no espera a ninguna IA)
  2) comentario con sabor generado por la IA, que pasa por el verificador antes de sonar
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import random
import re
import time

from ..db import Base
from ..deportes import Resultado
from . import fichas, plantillas as P, reglas
from .llm import LLM
from .turnos import Turnos
from .verificador import ofensivo, plano, verificar

log = logging.getLogger("narrador")
MAYORES = {"hr", "k", "h2", "h3", "dp", "error", "robo", "clave", "clavada", "p3", "tapon"}
EUFORIA = {"hr", "h3", "dp", "clave", "clavada", "p3"}

SISTEMA = """Usted es {ia}, narrador deportivo dominicano de {deporte}. Lleva la voz principal de la transmisión.
Estilo: caribeño, sabroso, con ritmo de radio, respetuoso con jugadores, árbitros y público. Español dominicano natural, sin groserías.
REGLAS OBLIGATORIAS:
- Use únicamente los HECHOS que recibe. No agregue cifras, rachas, récords, fechas ni nombres que no estén ahí.
- Si no hay datos, haga un comentario de puro humor o ambiente, sin números.
- Puede inventar el chiste o la metáfora; nunca el dato.
- Responda solo con lo que se dirá al aire: sin comillas, sin emojis, sin acotaciones. Máximo {frases}."""


class Narrador:
    def __init__(self, db: Base, sesion, llm: LLM, turnos: Turnos, emitir=None):
        self.db, self.sesion, self.llm, self.turnos = db, sesion, llm, turnos
        self.emitir = emitir or (lambda *_: None)
        self.perdidas: list[str] = []       # jugadas ocurridas mientras el público veía anuncios
        self.charla: list[str] = []         # últimas frases de ambos, para responder con contexto
        self.rechazos: list[dict] = []      # lo que el verificador no dejó salir (visible en el panel)
        self._tareas: set[asyncio.Task] = set()

    # ── contexto ──
    def hechos(self, *extra: str) -> str:
        s = self.sesion
        lineas = [f"Juego: {s.equipo('v')} (visitante) contra {s.equipo('l')} (local), {s.juego['liga']}.",
                  f"Marcador: {s.marcador_texto()}.", f"Situación: {s.situacion()}."]
        if s.juego["estadio"]:
            lineas.append(f"Estadio: {s.juego['estadio']}.")
        b, l = s.bateador(), s.lanzador()
        if b:
            lineas.append(f"Bateador en turno: {b['nombre']}. Conteo: {s.estado['bolas']} bolas y {s.estado['strikes']} strikes.")
        if l:
            lineas.append(f"Lanzador: {l['nombre']}.")
        humano = self.db.ajuste("nombre_humano")
        if humano:
            lineas.append(f"Compañero de cabina: {humano}.")
        return "\n".join(lineas + [e for e in extra if e])

    def _sistema(self, frases: str = "2 frases cortas") -> str:
        return SISTEMA.format(ia=self.db.ajuste("nombre_ia"), deporte=self.sesion.deporte.nombre.lower(), frases=frases)

    async def _generar(self, tarea: str, hechos: str, respaldo: str, *, frases="2 frases cortas", espera=5.0) -> tuple[str, str]:
        """Devuelve (texto, origen). Si la IA inventa algo, sale el respaldo."""
        texto = await self.llm.pedir(self._sistema(frases), f"HECHOS:\n{hechos}\n\nTAREA: {tarea}", espera=espera)
        if texto:
            texto = texto.strip().strip('"«»')
            problemas = verificar(texto, hechos + "\n" + str(self.db.ajuste("nombre_ia")))
            if ofensivo(texto):
                problemas.append("tono ofensivo")
            if not problemas and len(texto) < 600:
                return texto, "ia"
            self.rechazos = [{"texto": texto, "motivo": "; ".join(problemas) or "muy largo"}, *self.rechazos][:20]
            self.emitir("rechazo", self.rechazos[0])
        return respaldo, "plantilla"

    def _fondo(self, coro) -> None:
        t = asyncio.create_task(coro)
        self._tareas.add(t)
        t.add_done_callback(self._tareas.discard)
        t.add_done_callback(lambda t: t.cancelled() or not t.exception() or log.error("Tarea del narrador", exc_info=t.exception()))

    @property
    def en_pausa_comercial(self) -> bool:
        return self.turnos.papel_aire in ("comercial", "pausa")

    # ── jugadas ──
    def en_evento(self, r: Resultado, ev: dict) -> None:
        s = self.sesion
        campos = self._campos(r, ev)
        if r.tipo in P.CONTEO:
            e = s.estado
            conteo = self._conteo(e["bolas"], e["strikes"])
            if not self.en_pausa_comercial and not self.turnos.cola:
                self.turnos.aire(P.llenar(P.CONTEO[r.tipo], conteo=conteo), "conteo")
            return
        grito = P.llenar(P.JUGADA.get(r.tipo, ["{equipo} en acción."]), **campos)
        if r.puntos and r.tipo not in ("tl", "p2", "rebote"):
            grito += f" {s.marcador_texto()}."
        if self.en_pausa_comercial:
            self.perdidas.append(grito)
            return
        if r.tipo == "fin_periodo":
            pass
        else:
            self.turnos.aire(grito, "jugada", emocion="euforia" if r.tipo in EUFORIA else "normal")
        if r.tipo in MAYORES:
            self._fondo(self._comentar(r.tipo, grito, campos))
        if r.tipo in ("tiempo", "cambio_lanzador"):
            self.disparar("pausa", "corte")
        if r.cambio_periodo:
            self.turnos.aire((P.llenar(P.TRANSICION, marcador=s.marcador_texto(), situacion=self._situacion())), "transicion")
            self.disparar("entrada", "corte")
        if r.cambio_turno or r.cambio_periodo:
            self._fondo(self.presentar_turno())

    def _situacion(self) -> str:
        t = self.sesion.situacion()
        return t[0].lower() + t[1:]

    @staticmethod
    def _conteo(b: int, k: int) -> str:
        n = ["cero", "una", "dos", "tres"]
        return f"{n[b].capitalize()} {'mala' if b == 1 else 'malas'}, {n[k]} {'buena' if k == 1 else 'buenas'}"

    def _campos(self, r: Resultado, ev: dict) -> dict:
        s = self.sesion
        generico = "el corredor" if r.tipo in ("robo", "cogido") else "el bateador" if s.deporte.usa_orden else ""
        lado = ev["lado"] if r.tipo != "error" else r.lado
        if r.tipo == "carrera" and r.lado_puntos:
            lado = r.lado_puntos
        return {"jugador": s.nombre(ev["jugador_id"], generico), "equipo": s.equipo(lado),
                "rival": s.equipo("l" if lado == "v" else "v"), "lanzador": s.nombre(ev.get("lanzador_id")),
                "marcador": s.marcador_texto(), "situacion": self._situacion()}

    async def _comentar(self, tipo: str, grito: str, campos: dict) -> None:
        chiste = self._remate(tipo) if self.db.ajuste("chistes") else None
        if chiste is None and random.random() < 0.5:
            return                          # en enfriamiento: a veces es mejor dejar respirar la jugada
        h, momento = self.hechos(f"Acaba de pasar: {grito}"), self._momento()
        tono = "con un remate jocoso y original" if chiste else "con emoción, sin chiste"
        texto, origen = await self._generar(f"Comente la jugada que acaba de pasar, {tono}. No la repita textualmente.",
                                            h, chiste or "", espera=4)
        if texto and momento == self._momento():        # si hubo otra jugada o una corrección, ya no aplica
            self.turnos.aire(texto, "comentario", origen=origen)

    def _momento(self) -> tuple:
        e = self.sesion.ultimo_evento()
        return self.turnos.epoca, e and e["id"]

    def _remate(self, tipo: str) -> str | None:
        """Elige un remate no usado en este juego y respeta el enfriamiento por tipo de jugada."""
        jid = self.sesion.juego["id"]
        ultimo = self.db.uno("SELECT MAX(creado) AS t FROM remates_usados WHERE juego_id=? AND tipo=?", jid, tipo)["t"]
        if ultimo and time.time() - ultimo < float(self.db.ajuste("enfriamiento_remate")):
            return None
        usados = {f["huella"] for f in self.db.todos("SELECT huella FROM remates_usados WHERE juego_id=?", jid)}
        opciones = [(t, h) for t in P.REMATES.get(tipo, []) + P.REMATES["general"]
                    if (h := hashlib.sha1(t.encode()).hexdigest()[:12]) not in usados]
        propios = [o for o in opciones if o[0] in P.REMATES.get(tipo, [])]
        if not opciones:
            return None
        texto, huella = random.choice(propios or opciones)
        self.db.insertar("remates_usados", juego_id=jid, tipo=tipo, huella=huella, creado=time.time())
        return texto

    async def presentar_turno(self) -> None:
        s = self.sesion
        b = s.bateador()
        if not b or self.en_pausa_comercial:
            return
        ficha = fichas.hechos_jugador(self.db, b["jugador_id"], s.juego, s.equipo(b["lado"]), b["numero"])
        dato = random.choice(ficha[1:]) if len(ficha) > 1 else ""
        num = f", el número {b['numero']}" if b["numero"] else ""
        respaldo = f"Viene al bate {b['nombre']}{num}. {dato}"
        texto, origen = await self._generar(
            "Presente al bateador que entra a consumir turno, tejiendo UN solo dato de su ficha de forma natural.",
            self.hechos("Ficha del bateador: " + " ".join(ficha)), respaldo, espera=3.5)
        actual = s.bateador()
        if actual and actual["jugador_id"] == b["jugador_id"]:      # pudo cambiar mientras se generaba
            self.turnos.aire(texto, "turno", origen=origen)

    # ── momentos ──
    def apertura(self) -> None:
        s = self.sesion
        self.turnos.aire(P.llenar(P.APERTURA, visitante=s.equipo("v"), local=s.equipo("l")), "transicion", emocion="euforia")
        self._fondo(self.presentar_turno())

    def cierre(self) -> None:
        self.turnos.purgar("turno", "relleno", "conteo")
        self.turnos.aire((P.llenar(P.CIERRE, marcador=self.sesion.marcador_texto())), "transicion", emocion="euforia")

    async def relleno(self) -> None:
        """Iniciativa del narrador principal cuando el aire se queda callado."""
        s = self.sesion
        b = s.bateador()
        ficha = fichas.hechos_jugador(self.db, b["jugador_id"], s.juego, s.equipo(b["lado"]), b["numero"]) if b else []
        notas = [f["texto"] for f in self.db.todos(
            "SELECT texto FROM apuntes WHERE juego_id=? AND tipo IN ('nota','dato') AND estado<>'archivado' ORDER BY RANDOM() LIMIT 1", s.juego["id"])]
        momento = self._momento()
        idea = random.choice(["Ambiente el momento del juego", "Converse un poquito con el público", "Repase cómo va el partido",
                              "Lance una pregunta ligera a su compañero de cabina" if self.db.ajuste("nombre_humano") else "Repase la situación"])
        respaldo = P.llenar(P.RELLENO, marcador=s.marcador_texto(), situacion=self._situacion())
        texto, origen = await self._generar(f"{idea}. No repita lo ya dicho.", self.hechos(
            "Ficha: " + " ".join(ficha) if ficha else "", "Apunte del productor: " + notas[0] if notas else "",
            "Ya se dijo: " + " / ".join(self.charla[-4:]) if self.charla else ""), respaldo, espera=4)
        if momento == self._momento():
            self.turnos.aire(texto, "relleno", origen=origen)

    def disparar(self, *disparadores: str) -> int:
        """Suelta lo que el director dejó para «luego»."""
        s = self.sesion
        marcas = ",".join("?" * len(disparadores))
        filas = self.db.todos(f"SELECT * FROM directrices WHERE juego_id=? AND estado='pendiente' AND disparador IN ({marcas}) ORDER BY id",
                              s.juego["id"], *disparadores)
        for f in filas:
            self.db.actualizar("directrices", f["id"], estado="dicha")
            if f["literal"]:
                self.turnos.aire(f["texto"], "directriz", origen="literal")
            else:
                self._fondo(self._directriz(f["texto"]))
        if filas:
            self.emitir("directrices", None)
        return len(filas)

    async def _directriz(self, texto: str) -> None:
        """Una instrucción («saluda al alcalde») no se puede leer tal cual: hay que convertirla en frase de aire."""
        p = plano(texto)
        if m := re.match(r"salud\w*(?: a| para)?(l)? ", p):
            return await self.saludo(("el " if m[1] else "") + texto[m.end():])
        if m := re.match(r"(?:lee|pon|haz)?\s*(?:el |un )?(?:comercial|anuncio)(?: de(?:l)?)?\s*", p):
            if m.end():
                self.comercial(texto[m.end():].strip() or None)
                return
        m = re.match(r"(?:di|diga|dile|menciona|recuerda|recuerdale|anuncia|avisa|informa)\w*(?: al publico| a la gente)? que ", p)
        limpio = texto[m.end():] if m else texto
        es_orden = not m and re.match(r"(?:habla|menciona|recuerda|pregunta|comenta|agradece|felicita|cuenta|invita|promociona|explica|di|haz|pon)\w* ", p)
        dicho, origen = await self._generar(f"El productor le pidió esto; dígalo al aire con sus palabras, sin agregar datos: {texto}",
                                            self.hechos(f"Mensaje del productor: {texto}"), "" if es_orden else P.pulir(limpio))
        if dicho:
            self.turnos.aire(dicho, "directriz", origen=origen)
        else:
            self.turnos.intercom(f"No pude redactar esta instrucción sin la IA, dígala usted o use /di: {texto}")

    async def saludo(self, a_quien: str) -> None:
        texto, origen = await self._generar(f"Mande un saludo cálido y breve al aire para: {a_quien}",
                                            self.hechos(f"Saludo solicitado para: {a_quien}"),
                                            f"Y un saludo bien especial para {a_quien}. ¡Gracias por estar con nosotros!")
        self.turnos.aire(texto, "saludo", origen=origen)

    def comercial(self, patrocinador: str | None = None) -> str:
        s = self.sesion
        filas = self.db.todos("""SELECT c.*, (SELECT COUNT(*) FROM comerciales_emitidos e WHERE e.comercial_id=c.id AND e.juego_id IS ?) AS veces
            FROM comerciales c WHERE activo=1 AND (liga_id IS NULL OR liga_id=?) ORDER BY veces, id""",
                              s.juego["id"] if s.juego else None, s.juego["liga_id"] if s.juego else 0)
        if patrocinador:
            filas = [f for f in filas if patrocinador.lower() in f["patrocinador"].lower()]
        if not filas:
            raise ValueError("No hay comerciales activos" + (f" de {patrocinador}" if patrocinador else ""))
        c = filas[0]
        jid = s.juego["id"] if s.juego else None
        self.turnos.aire(c["texto"], "comercial", origen="literal",     # el texto pagado se lee tal cual
                         al_empezar=lambda: self.db.insertar("comerciales_emitidos", comercial_id=c["id"], juego_id=jid))
        return c["patrocinador"]

    async def chiste(self) -> None:
        texto, origen = await self._generar("Cuente un comentario jocoso, corto y original sobre el ambiente del juego. Sin cifras.",
                                            self.hechos(), self._remate("general") or "¡Esto está sabroso, mi gente!")
        self.turnos.aire(texto, "comentario", origen=origen)

    # ── reglamento ──
    def arbitro(self) -> str:
        f = self.db.uno("""SELECT p.nombre, p.rol FROM juego_personal jp JOIN personal p ON p.id=jp.personal_id
            WHERE jp.juego_id=? AND p.rol IN ('umpire','arbitro') ORDER BY jp.funcion='principal' DESC LIMIT 1""", self.sesion.juego["id"])
        return f"{'el umpire' if f['rol'] == 'umpire' else 'el árbitro'} {f['nombre']}" if f else "el cuerpo arbitral"

    def senalar(self, consulta: str) -> dict:
        """Señalamiento diplomático. El artículo y la cita salen del documento; aquí no redacta la IA."""
        s = self.sesion
        encontrados = [t for t in reglas.buscar(self.db, s.juego["liga_id"], consulta) if t["articulo"]]
        if not encontrados:
            raise ValueError("No encontré un artículo sobre eso en el reglamento cargado. No diré nada al aire")
        t = encontrados[0]
        quien = self.arbitro()
        texto = P.llenar(P.DIPLOMATICO, arbitro=quien, articulo=t["articulo"], cita=f"«{reglas.cita_corta(t)}»")
        self.turnos.aire(texto[0].upper() + texto[1:], "regla", origen="literal", emocion="calma")
        return t

    # ── conversación con el co-narrador ──
    async def responder(self, dicho: str) -> None:
        previo = " / ".join(self.charla[-4:])
        self.charla = [*self.charla, f"Compañero: {dicho}"][-8:]
        hechos = self.hechos(f"Conversación reciente: {previo}" if previo else "", f"Su compañero acaba de decir: {dicho}")
        texto, origen = await self._generar("Respóndale a su compañero de cabina: complemente, bromee o debata con respeto. "
                                            "Luego devuélvale el hilo al juego.", hechos, "", espera=5)
        if texto:
            self.charla.append(f"Yo: {texto}")
            self.turnos.aire(texto, "respuesta", origen=origen)

    # ── pausas comerciales ──
    def en_cambio_escena(self, antes: str, ahora: str) -> None:
        self.turnos.papel_aire = ahora
        fuera = ("comercial", "pausa")
        if antes in fuera and ahora not in fuera and self.sesion.juego:
            if self.perdidas:
                resumen = " ".join(self.perdidas[-3:])
                self.turnos.aire((f"¡Volvemos! Y durante la pausa pasó esto: {resumen}"), "transicion", emocion="euforia")
                self.perdidas = []
            self.disparar("regreso", "corte")
